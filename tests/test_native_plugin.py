"""Opt-in integration with an installed, bootstrapped, unmodified Hermes.

Run through `hermes --run-module unittest discover -s tests -v` with
WAYPOINT_NATIVE_TEST=1. No context-shaped doubles or core monkeypatches.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager, nullcontext, redirect_stdout
from dataclasses import replace
import hashlib
from importlib import import_module
from inspect import getclosurevars
from io import StringIO
import json
import threading
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]

# Stock Hermes v1.1.1 reads its own command allowlist from the live config once,
# when an ordinary frozen worker first imports approval/gate.py. Waypoint neither
# causes nor can prevent it. This is the call chain observed on that exact commit,
# innermost first. Any other open, on any release, fails the managed-worker tests.
ALLOWLIST_READ_COMMIT = '4f19896848cf7d09d934ec99c12f1c2e6c7de6ec'
ALLOWLIST_READ = (
    ('hermes_cli/config_backend.py', 293, 'read_path'),
    ('hermes_cli/config_backend.py', 331, 'read_user_doc'),
    ('hermes_cli/config_backend.py', 537, 'read_config_doc'),
    ('hermes_cli/config_strict_read.py', 60, 'require_readable_strict_config'),
    ('approval/gate.py', 677, '_worker_live_config'),
    ('approval/gate.py', 693, '_read_permanent_allowlist'),
    ('approval/gate.py', 719, 'load_permanent_allowlist'),
    ('approval/gate.py', 2000, '<module>'),
    ('tools/browser_use_cli.py', 45, '<module>'),
)
ALLOWLIST_IMPORT = (
    ('tools/registry.py', 144, 'discover_builtin_tools'),
    ('tools/schemas.py', 32, '<module>'),
    ('run_agent.py', 104, '<module>'),
)
IMPORT_MACHINERY = {'<frozen importlib._bootstrap>', '<frozen importlib._bootstrap_external>'}


def allowlist_read_stack(hermes_root):
    """The complete accepted stack. None marks a line number the Hermes commit does not fix."""
    harness = str(Path(__file__).resolve())
    return [*((str(hermes_root / file), line, name) for file, line, name in ALLOWLIST_READ),
            (import_module.__code__.co_filename, None, 'import_module'),
            *((str(hermes_root / file), line, name) for file, line, name in ALLOWLIST_IMPORT),
            *((harness, None, name) for name in
              ('session_agent', '_probe_registered_tool', '_managed_session_probe', '<module>'))]


def is_allowlist_read(opened, hermes_root):
    expected = allowlist_read_stack(hermes_root)
    return ((opened['phase'], opened['mode'], opened['flags']) == ('bootstrap', 'r', os.O_RDONLY | os.O_CLOEXEC)
            and len(opened['stack']) == len(expected)
            and all((file, name) == (known_file, known_name) and known_line in (None, line)
                    for (file, line, name), (known_file, known_line, known_name) in zip(opened['stack'], expected)))


def unexpected_config_opens(opens, *, hermes_root, hermes_commit, restricted):
    accepted = (len(opens) == 1 and not restricted and hermes_commit == ALLOWLIST_READ_COMMIT
                and is_allowlist_read(opens[0], hermes_root))
    return [] if accepted else opens


def stock_commit(root):
    """Return the checkout's commit, or None unless its tracked files are verifiably unmodified."""
    def git(*args):
        return subprocess.check_output(['git', '--no-optional-locks', '-C', str(root), *args],
                                       stderr=subprocess.DEVNULL, text=True).strip()
    try:
        return None if git('status', '--porcelain', '--untracked-files=no') else git('rev-parse', 'HEAD')
    except (OSError, subprocess.CalledProcessError):
        return None


class ConfigOpenExceptionTests(unittest.TestCase):
    hermes = Path('/stock/hermes')

    def allowlist_read(self, **changes):
        stack = [[file, line or 1, name] for file, line, name in allowlist_read_stack(self.hermes)]
        return dict(phase='bootstrap', mode='r', flags=os.O_RDONLY | os.O_CLOEXEC, stack=stack) | changes

    def assert_refused(self, *opens, commit=ALLOWLIST_READ_COMMIT, restricted=False):
        opens = list(opens)
        self.assertEqual(unexpected_config_opens(opens, hermes_root=self.hermes, hermes_commit=commit,
                                                 restricted=restricted), opens)

    def test_only_one_stock_allowlist_read_is_accepted(self):
        read = self.allowlist_read()
        for opens in ([], [read]):
            self.assertEqual(unexpected_config_opens(opens, hermes_root=self.hermes, restricted=False,
                                                     hermes_commit=ALLOWLIST_READ_COMMIT), [])
        self.assert_refused(read, read)
        self.assert_refused(read, self.allowlist_read(phase='dispatch'))
        self.assert_refused(read, restricted=True)
        for commit in (None, '', ALLOWLIST_READ_COMMIT[:12], 'a6a705983d77be85fa50121eb5f7768f4f6c321d'):
            with self.subTest(commit=commit):
                self.assert_refused(read, commit=commit)

    def test_other_phases_and_write_capable_opens_are_refused(self):
        for changes in (dict(phase='discovery'), dict(phase='dispatch'), dict(phase=None),
                        dict(mode='r+', flags=os.O_RDWR | os.O_CLOEXEC),
                        dict(mode='w', flags=os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_CLOEXEC),
                        dict(flags=os.O_RDWR | os.O_CLOEXEC), dict(flags=os.O_CREAT | os.O_CLOEXEC),
                        dict(mode='r+'), dict(mode=None)):
            with self.subTest(**changes):
                self.assert_refused(self.allowlist_read(**changes))

    def test_other_callers_are_refused(self):
        stack = self.allowlist_read()['stack']
        product = ['/home/plugins/hermes-waypoint/guided.py', 82, 'read_settings']
        for index, (file, line, name) in enumerate(stack):
            before, after = stack[:index], stack[index + 1:]
            changed = dict(missing=[], other_file=[[f'/copy{file}', line, name]],
                           other_function=[[file, line, f'{name}_other']],
                           waypoint_caller=[product, [file, line, name]])
            if file.startswith(f'{self.hermes}/'):
                changed['other_line'] = [[file, line + 1, name]]
            for change, frames in changed.items():
                with self.subTest(change=change, frame=name, index=index):
                    self.assert_refused(self.allowlist_read(stack=[*before, *frames, *after]))
        self.assert_refused(self.allowlist_read(stack=[*stack, product]))
        self.assert_refused(self.allowlist_read(stack=[product, *stack[-4:]]))
        self.assert_refused(self.allowlist_read(stack=[]))

    def test_only_an_unmodified_checkout_identifies_its_commit(self):
        with tempfile.TemporaryDirectory(prefix='waypoint-stock-') as temporary:
            root = Path(temporary)
            self.assertIsNone(stock_commit(root / 'missing'))
            self.assertIsNone(stock_commit(root))
            tracked = root / 'tracked'
            tracked.write_text('stock', encoding='utf-8')
            git = ['git', '-C', str(root), '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid']
            for command in (['init', '-q'], ['add', 'tracked'], ['commit', '-q', '-m', 'stock']):
                subprocess.run([*git, *command], check=True, capture_output=True)
            head = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
            self.assertEqual(stock_commit(root), head)
            tracked.write_text('modified', encoding='utf-8')
            self.assertIsNone(stock_commit(root))


@unittest.skipUnless(os.environ.get('WAYPOINT_NATIVE_TEST') == '1',
                     'requires explicit installed-Hermes native test invocation')
class NativePluginTests(unittest.TestCase):
    def setUp(self):
        # Import only after the real launcher's dependency bootstrap. Keep its
        # home/security/delegation environment intact; scope only discovery.
        from hermes_constants import (
            reset_hermes_home_override, set_hermes_home_override,
        )
        from hermes_cli.plugins import PluginManager
        from tools.registry import registry

        self.registry = registry
        temporary = tempfile.TemporaryDirectory(prefix='waypoint-native-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / 'isolated-home'
        self.path = self.root / 'mission-knowledge.sqlite3'
        self.copy_plugin(self.home)
        token = set_hermes_home_override(self.home)
        self.addCleanup(reset_hermes_home_override, token)
        self.manager = PluginManager(scope_key=str(self.home))
        self.addCleanup(self.manager.unload)

    def copy_plugin(self, home, *, enabled=True):
        plugin = home / 'plugins' / 'hermes-waypoint'
        plugin.mkdir(parents=True)
        # Copy only declared product inputs, never ignored files, caches,
        # credentials or the retained recovery helpers from the checkout.
        for name in ('__init__.py', 'plugin.yaml', 'mission.py', 'board_store.py', 'guided.py', 'participation.py'):
            shutil.copyfile(ROOT / name, plugin / name)
        shutil.copytree(ROOT / 'skills', plugin / 'skills')
        selected = '[hermes-waypoint]' if enabled else '[]'
        (home / 'config.yaml').write_text(f'plugins:\n  enabled: {selected}\n', encoding='utf-8')

    def discover(self, mode, *, manager=None, actor='bound-investigator'):
        from hermes_cli.plugins import save_plugin_setting
        if manager is None:
            manager = self.manager
        save_plugin_setting('hermes-waypoint', ('binding',), dict(
            mode=mode, store=str(self.path), actor=actor))
        # Poisoned ambient values must not leak into any native registration.
        with patch.dict(os.environ, {
            'ADAPTIVE_MODE': 'adaptive', 'ADAPTIVE_STORE': '/must-not-use/mission-knowledge.sqlite3',
            'ADAPTIVE_PROFILE': 'wrong-global-actor',
        }):
            manager.discover_and_load()
        matches = [p for p in manager.list_plugins()
                   if p['key'] == 'hermes-waypoint']
        self.assertEqual(len(matches), 1, manager.list_plugins())
        plugin = matches[0]
        self.assertTrue(plugin['enabled'], plugin)
        self.assertIsNone(plugin['error'], plugin)
        self.assertEqual(plugin['source'], 'user')
        self.assertEqual((plugin['hooks'], plugin['middleware']), (0, 0))
        return plugin

    def call(self, **arguments):
        return json.loads(self.registry.dispatch('mission_knowledge', arguments))

    def readiness_profiles(self):
        from hermes_cli.plugins import PluginManager
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override

        self.assertEqual(self.discover('adaptive')['tools'], 1)
        peer = self.root / 'peer-home'
        self.copy_plugin(peer)
        manager = PluginManager(scope_key=str(peer))
        self.addCleanup(manager.unload)
        token = set_hermes_home_override(peer)
        try:
            self.assertEqual(self.discover('adaptive', manager=manager, actor='peer-investigator')['tools'], 1)
        finally:
            reset_hermes_home_override(token)

        clock = SimpleNamespace(now=1_800_000_000.0)
        # Advance only Waypoint's clock in each loaded scope, not Hermes's clock.
        for home in (self.home, peer):
            source = home / 'plugins' / 'hermes-waypoint' / 'board_store.py'
            modules = [module for module in tuple(sys.modules.values())
                       if getattr(module, '__file__', None) == str(source)]
            self.assertEqual(len(modules), 1, source)
            board_store, = modules
            self.enterContext(patch.object(board_store, 'time', SimpleNamespace(time=lambda: clock.now)))
        return peer, clock, board_store.Store.initialize(self.path)

    def scoped_call(self, home, **arguments):
        return json.loads(self.registry.dispatch('mission_knowledge', arguments, scope=str(home)))

    def scoped_result(self, home, **arguments):
        reply = self.scoped_call(home, **arguments)
        self.assertTrue(reply['ok'], reply)
        return reply['result']

    def test_native_direct_and_managed_have_no_tool_or_domain_state(self):
        self.manager.discover_and_load()
        self.assertIsNone(self.registry.get_entry('mission_knowledge'))
        self.manager.unload()
        for mode in ('direct', 'managed'):
            with self.subTest(mode=mode):
                plugin = self.discover(mode)
                self.assertEqual(plugin['tools'], 0)
                self.assertEqual(self.registry.get_definitions({'mission_knowledge'}), [])
                self.assertFalse(self.path.exists())
                self.manager.unload()

    def test_native_discovery_registered_dispatch_and_reload(self):
        environment = dict(os.environ, ADAPTIVE_STORE=str(self.path), ADAPTIVE_PROFILE='operator')
        for arguments in (
            ['--action', 'initialize'],
            ['--action', 'create', '--mission', 'native-regression', '--payload',
             json.dumps(dict(origin='synthetic native test', goal='Retain observations',
                             acceptance='Read through registered tool'))],
            ['--action', 'create', '--mission', 'other-mission', '--payload',
             json.dumps(dict(origin='synthetic native test', goal='Isolation',
                             acceptance='No cross-mission records'))],
        ):
            result = subprocess.run([sys.executable, '-B', str(ROOT / 'mission.py'),
                                     'adaptive', *arguments], env=environment,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
        plugin = self.discover('adaptive')
        self.assertEqual(plugin['tools'], 1)
        definitions = self.registry.get_definitions({'mission_knowledge'})
        self.assertEqual(len(definitions), 1)
        schema = definitions[0]['function']
        self.assertEqual(schema['name'], 'mission_knowledge')
        self.assertNotIn('actor', schema['parameters']['properties'])
        self.assertNotIn('store_path', schema['parameters']['properties'])
        self.assertFalse(schema['parameters']['additionalProperties'])
        actions = schema['parameters']['properties']['action']['enum']
        self.assertIn('check', actions)
        handler = self.registry.get_entry('mission_knowledge').handler
        for request in (
            dict(action='check', mission='native-regression', actor='operator'),
            dict(action='check', mission='native-regression', store_path=str(self.path)),
            dict(action='check', mission='native-regression', scope=str(self.home)),
            dict(action='check', mission='Private invalid ID'),
            dict(action='check'),
        ):
            self.assertEqual(json.loads(handler(request)), dict(ok=False, error='invalid mission check request'))
        for action in ('initialize', 'create', 'pause', 'resume', 'cancel', 'backup'):
            self.assertNotIn(action, actions)
            self.assertEqual(json.loads(handler(dict(action=action, mission='native-regression'))),
                             dict(ok=False, error='unsupported action'))

        # Registration captures operator bindings once; later environment changes
        # must not redirect this tool's writes or impersonate the mission owner.
        with patch.dict(os.environ, {'ADAPTIVE_PROFILE': 'operator',
                                     'ADAPTIVE_STORE': str(self.root / 'unused' / self.path.name)}):
            source = 'https://example.invalid/parser-log'
            reply = self.call(action='append', mission='native-regression', kind='evidence',
                              text=f'Failure persists without cache. Log: {source}', polarity='negative')
            self.assertTrue(reply['ok'], reply)
            record_id = reply['result']
            denied = self.call(action='append', mission='native-regression', kind='hint',
                               text='Not the operator')
            self.assertFalse(denied['ok'], denied)
        detail = self.call(action='detail', mission='native-regression', record_id=record_id)
        self.assertTrue(detail['ok'], detail)
        self.assertEqual(detail['result']['author'], 'bound-investigator')
        self.assertEqual(detail['result']['polarity'], 'negative')
        self.assertIn(source, detail['result']['text'])
        linked = self.call(action='append', mission='native-regression', kind='fact',
                           text='Cache is unnecessary to reproduce the failure', refs=[record_id])
        self.assertTrue(linked['ok'], linked)
        linked_detail = self.call(action='detail', mission='native-regression', record_id=linked['result'])
        self.assertTrue(linked_detail['ok'], linked_detail)
        self.assertEqual(linked_detail['result']['refs'], [record_id])

        native_task = 'example/t_12345678'
        for mission, extra, expected, hidden in (
            ('native-regression', dict(refs=[source]), ('refs', 'record IDs', 'text'), source),
            ('native-regression', dict(native_task=native_task), ('native_task', 'intent', 'text'), native_task),
            ('other-mission', dict(refs=[record_id]), ('cross-mission',), record_id),
        ):
            with self.subTest(mission=mission, expected=expected):
                before = self.call(action='status', mission=mission)['result']
                rejected = self.call(action='append', mission=mission, kind='evidence',
                                     text='Synthetic rejected append', **extra)
                self.assertFalse(rejected['ok'], rejected)
                for fragment in expected:
                    self.assertIn(fragment, rejected['error'])
                self.assertNotIn(hidden, rejected['error'])
                after = self.call(action='status', mission=mission)['result']
                for field in ('steps_used', 'records', 'reservations'):
                    self.assertEqual(after[field], before[field])
        foreign = self.call(action='detail', mission='other-mission', record_id=record_id)
        self.assertFalse(foreign['ok'], foreign)
        status = self.call(action='status', mission='native-regression')['result']
        self.assertEqual((status['steps_used'], status['records'], status['reservations']), (2, 2, 0))
        self.assertEqual(self.call(action='page', mission='other-mission')['result']['total'], 0)
        self.assertFalse((self.root / 'unused').exists())

        self.manager.unload()
        self.assertIsNone(self.registry.get_entry('mission_knowledge'))
        self.discover('adaptive')
        page = self.call(action='page', mission='native-regression')
        self.assertTrue(page['ok'], page)
        self.assertEqual(page['result']['total'], 2)
        self.assertEqual(page['result']['records'][0]['id'], record_id)
        # Native discovery is not permission to initialize a native task/session DB.
        self.assertFalse(any(p.name in {'kanban.db', 'state.db'} for p in self.home.rglob('*')))

    def test_native_hot_journal_recovers_on_public_read(self):
        from board_store import Store

        mission = 'hot-journal'
        store = Store.initialize(self.path)
        store.create(mission, actor='operator', origin='Synthetic native test',
                     goal='Keep the committed goal', acceptance='Recover the committed record', steps=12)
        self.discover('adaptive')

        def public(action, **fields):
            reply = self.call(action=action, mission=mission, **fields)
            self.assertTrue(reply['ok'], reply)
            return reply['result']

        committed_text = 'Committed observation before the crash'
        committed = public('append', kind='evidence', text=committed_text)
        status = public('status')
        self.assertEqual((status['goal'], status['step_budget'], status['steps_used'], status['records']),
                         ('Keep the committed goal', 12, 1, 1))
        page = public('page')
        result = subprocess.run([sys.executable, '-B', '-c', """
import os
import sqlite3
import sys

db = sqlite3.connect(sys.argv[1])
assert db.execute('PRAGMA journal_mode=DELETE').fetchone() == ('delete',)
db.execute('PRAGMA cache_size=4')
db.execute('PRAGMA cache_spill=ON')
db.execute('BEGIN IMMEDIATE')
mission = sys.argv[2]
db.execute("UPDATE missions SET goal='Uncommitted goal', step_budget=99, steps_used=98 WHERE id=?",
           (mission,))
db.executemany(
    "INSERT INTO records (mission,id,seq,author,kind,text,refs,polarity,created) "
    "VALUES (?,?,?,'crashed-writer','evidence',?,'[]','unknown',0)",
    ((mission, f'r_{index:032x}', index + 1, 'Uncommitted observation ' * 64)
     for index in range(32)),
)
os._exit(0)
""", str(self.path), mission], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        journal = self.path.with_name(self.path.name + '-journal')
        self.assertTrue(journal.is_file())
        self.assertGreater(journal.stat().st_size, 512)
        with journal.open('rb') as stream:
            header = stream.read(12)
        self.assertEqual(header[:8], bytes.fromhex('d9d505f920a163d7'))
        self.assertGreater(int.from_bytes(header[8:], 'big'), 0)

        uncommitted = self.path.read_bytes(), journal.read_bytes()
        self.assertEqual(public('check'), dict(state='store unavailable'))
        self.assertEqual((self.path.read_bytes(), journal.read_bytes()), uncommitted)
        self.assertEqual(public('status'), status)
        self.assertFalse(journal.exists(), 'the first ordinary read must recover the DELETE-mode journal')
        self.assertEqual(public('page'), page)
        self.assertEqual(public('detail', record_id=committed)['text'], committed_text)
        appended = public('append', kind='fact', text='Observation after recovery', refs=[committed])
        self.assertEqual([row['id'] for row in public('page')['records']], [committed, appended])
        self.assertEqual(public('status'), dict(status, steps_used=2, records=2))

    def test_native_batched_detail(self):
        from board_store import Store

        store = Store.initialize(self.path)
        for mission in ('local', 'foreign'):
            store.create(mission, actor='operator', origin='Synthetic native test',
                         goal='Read full records', acceptance='Exact IDs stay mission scoped')
        self.discover('adaptive')
        schema = self.registry.get_definitions({'mission_knowledge'})[0]['function']
        self.assertIn('record_ids', schema['parameters']['properties'])

        full_text = 'Synthetic assumption with a caveat. ' * 8
        target = store.append('local', actor='operator', kind='assumption', text=full_text)
        correction = store.append('local', actor='operator', kind='supersession',
                                  text='Revised assumption', refs=[target])
        other_ids = [store.append('local', actor='operator', kind='evidence', text=text)
                     for text in ('First observation', 'Second observation', 'Third observation')]
        foreign = store.append('foreign', actor='operator', kind='evidence', text='Foreign observation')
        ordered = [other_ids[1], correction, target, other_ids[0]]
        request = dict(action='detail', mission='local')
        before = self.path.read_bytes()
        singletons = []
        for record_id in ordered:
            reply = self.call(**request, record_id=record_id)
            self.assertTrue(reply['ok'], reply)
            self.assertEqual(reply['result']['id'], record_id)
            singletons.append(reply['result'])
        self.assertEqual(singletons[1]['refs'], [target])
        self.assertEqual(singletons[2]['text'], full_text)
        self.assertEqual(singletons[2]['correction_links'], dict(
            links=[dict(id=correction, kind='supersession')], total=1, omitted=0))
        self.assertEqual(singletons[0]['correction_links'], dict(links=[], total=0, omitted=0))
        expected = dict(ok=True, result=dict(records=singletons))
        self.assertEqual(self.call(**request, record_ids=ordered), expected)
        self.assertEqual(self.call(**request, record_ids=[target]),
                         dict(ok=True, result=dict(records=[singletons[2]])))
        self.assertEqual(self.path.read_bytes(), before)

        store.pause('local', actor='operator', reason='Synthetic pause')
        before = self.path.read_bytes()
        self.assertEqual(self.call(**request, record_ids=ordered), expected)
        unknown = 'r_' + '0' * 32
        malformed = 'synthetic malformed ID'
        for fields, message in (
            (dict(record_ids=target), 'array'),
            (dict(record_ids=[target, []]), 'invalid record ID'),
            (dict(record_id=target, record_ids=ordered), 'mutually exclusive'),
            (dict(record_ids=[]), 'array'),
            (dict(record_ids=[target, target]), 'duplicate record ID'),
            (dict(record_ids=[target, correction, *other_ids]), 'array'),
            (dict(record_ids=[target, malformed]), 'invalid record ID'),
            (dict(record_ids=[target, foreign]), 'unknown or cross-mission'),
            (dict(record_ids=[target, unknown]), 'unknown or cross-mission'),
        ):
            with self.subTest(message=message, fields=fields):
                reply = self.call(**request, **fields)
                self.assertFalse(reply['ok'], reply)
                self.assertNotIn('result', reply)
                self.assertIn(message, reply['error'])
                for value in (target, foreign, unknown, malformed):
                    self.assertNotIn(value, reply['error'])
        reply = self.call(action='page', mission='local', record_ids=ordered)
        self.assertFalse(reply['ok'], reply)
        self.assertNotIn('result', reply)
        self.assertIn('unknown request fields', reply['error'])
        self.assertEqual(self.path.read_bytes(), before)

    def test_native_page_and_detail_direct_correction_links(self):
        from board_store import Store

        store = Store.initialize(self.path)
        for mission in ('local', 'foreign'):
            store.create(mission, actor='operator', origin='Synthetic native test',
                         goal='Browse evidence', acceptance='Direct links stay mission scoped')
        self.discover('adaptive')

        def append(kind, text, refs=(), mission='local'):
            reply = self.call(action='append', mission=mission, kind=kind, text=text, refs=list(refs))
            self.assertTrue(reply['ok'], reply)
            return reply['result']

        first = append('assumption', 'Earlier assumption')
        evidence = append('evidence', 'Synthetic observation')
        full_text = (
            'The parser does not require a cache. The offline run reached the same parser stage '
            'with cache access disabled, so cache availability is not a prerequisite for that stage. '
            'Source: https://example.invalid/stale-citation'
        )
        target = append('assumption', full_text, [evidence])
        last = append('assumption', 'Later assumption')
        failed_text = 'Cache bypass did not resolve the issue. Log: https://example.invalid/cache-bypass'
        failed = store.append('local', actor='peer-observer', kind='evidence',
                              text=failed_text, polarity='negative', refs=[target])
        append('fact', 'Non-correction reference', [evidence, target])
        pointers = []
        for kind in ('challenge', 'supersession', 'supersession', 'challenge'):
            refs = [target, evidence, failed] if kind == 'challenge' else [target]
            correction = append(kind, 'Direct reference', refs)
            pointers.append(dict(id=correction, kind=kind))
        citation_fix = ('Citation only: use https://example.invalid/parser-run instead. '
                        'The cache finding still stands.')
        supersession_id = append('supersession', citation_fix, [target])
        pointers.append(dict(id=supersession_id, kind='supersession'))
        append('supersession', 'Indirect reference', [pointers[-1]['id']])
        append('supersession', 'Unrelated local reference', [first])
        foreign = append('assumption', 'Foreign assumption', mission='foreign')
        append('supersession', 'Foreign correction', [foreign], mission='foreign')

        head = self.call(action='page', mission='local', kind='assumption', limit=1)
        self.assertTrue(head['ok'], head)
        self.assertEqual(head['result']['next_offset'], 1)
        self.assertEqual([record['id'] for record in head['result']['records']], [first])

        reply = self.call(action='page', mission='local', kind='assumption',
                          offset=head['result']['next_offset'], limit=2)
        self.assertTrue(reply['ok'], reply)
        page = reply['result']
        self.assertEqual({key: page[key] for key in ('total', 'offset', 'returned', 'omitted', 'next_offset')},
                         dict(total=3, offset=1, returned=2, omitted=1, next_offset=None))
        row, untouched = page['records']
        self.assertEqual([row['id'], untouched['id']], [target, last])
        self.assertEqual(row['correction_links'], dict(links=list(reversed(pointers[1:])), total=5, omitted=1))
        self.assertEqual(untouched['correction_links'], dict(links=[], total=0, omitted=0))
        self.assertEqual(row['refs'], [evidence])
        self.assertEqual(row['text'], full_text[:160])
        self.assertEqual(row['text_omitted_chars'], len(full_text) - 160)
        evidence_page = self.call(action='page', mission='local', kind='evidence')
        self.assertTrue(evidence_page['ok'], evidence_page)
        self.assertEqual(evidence_page['result']['records'][0]['correction_links'],
                         dict(links=[pointers[3], pointers[0]], total=2, omitted=0))

        # A recipient with only the target ID can read what actually changed
        # and retrieve supporting negative evidence without browsing pages.
        store.pause('local', actor='operator', reason='Synthetic pause')
        before = self.path.read_bytes()
        request = dict(action='detail', mission='local')
        detail = self.call(**request, record_id=target)
        self.assertTrue(detail['ok'], detail)
        self.assertEqual(detail['result'], {
            **{key: value for key, value in row.items() if key != 'text_omitted_chars'},
            'text': full_text,
        })
        links = detail['result']['correction_links']['links']
        followup = self.call(**request, record_ids=[link['id'] for link in links[:2]])
        self.assertTrue(followup['ok'], followup)
        supersession, challenge = followup['result']['records']
        self.assertEqual(supersession['id'], supersession_id)
        self.assertEqual(supersession['refs'], [target])
        self.assertEqual(supersession['text'], citation_fix)
        self.assertEqual(challenge['id'], pointers[3]['id'])
        self.assertEqual(challenge['refs'], [target, evidence, failed])
        support = self.call(**request, record_ids=challenge['refs'][1:])
        self.assertTrue(support['ok'], support)
        original, failed_approach = support['result']['records']
        self.assertEqual(original['id'], evidence)
        self.assertEqual(failed_approach['id'], failed)
        self.assertEqual(failed_approach['text'], failed_text)
        self.assertEqual(failed_approach['author'], 'peer-observer')
        self.assertEqual(failed_approach['refs'], [target])
        self.assertEqual(failed_approach['polarity'], 'negative')
        self.assertEqual(self.path.read_bytes(), before)

    def test_native_peer_intent_readiness_and_evidence_links(self):
        peer, clock, store = self.readiness_profiles()
        for mission in ('shared', 'foreign'):
            store.create(mission, actor='operator', origin='Synthetic native test',
                         goal='Compare investigation attempts', acceptance='Read peer contributions')

        def shared(home, action, **fields):
            return self.scoped_result(home, action=action, mission='shared', **fields)

        full_text = 'Check the parser without caching. ' * 8
        held, fresh, elapsed, filed = [
            shared(home, 'append', kind='intent', text=content)
            for home, content in ((self.home, 'Long investigation'), (peer, 'New investigation'),
                                  (peer, 'Short investigation'), (self.home, full_text))
        ]
        active_lease = shared(self.home, 'reserve', intent=held, ttl=60)
        short_lease = shared(peer, 'reserve', intent=elapsed, ttl=5)
        attempt = shared(peer, 'reserve', intent=filed, ttl=60)
        unrelated = shared(self.home, 'append', kind='evidence', text='Unrelated negative result',
                           polarity='negative')
        negative = shared(peer, 'finish', intent=filed, token=attempt['token'],
                          text='The failure persists without caching.', polarity='negative')
        manual = shared(self.home, 'append', kind='evidence', text='A separate negative observation',
                        polarity='negative', refs=[filed])
        other_links = [dict(id=shared(peer, 'append', kind='evidence', text='Follow-up observation',
                                     polarity=polarity, refs=[filed]), polarity=polarity)
                       for polarity in ('unknown', 'positive', 'unknown')]
        shared(peer, 'append', kind='evidence', text='Indirect reference', polarity='negative', refs=[negative])
        supersession = shared(self.home, 'append', kind='supersession',
                              text='Non-evidence reference', refs=[filed])
        challenge = shared(peer, 'append', kind='challenge',
                           text='Question the filed intent', refs=[filed, manual])
        foreign = self.scoped_result(peer, action='append', mission='foreign', kind='intent', text='Other mission')
        foreign_evidence = self.scoped_result(self.home, action='append', mission='foreign', kind='evidence',
                                              text='Foreign negative result', polarity='negative', refs=[foreign])

        clock.now = short_lease['expires']
        before = self.path.read_bytes()
        status = shared(peer, 'status')
        self.assertEqual((status['steps_used'], status['records'], status['reservations']), (16, 13, 3))
        head = shared(peer, 'page', kind='intent', limit=2)
        self.assertEqual(head['next_offset'], 2)
        tail = shared(peer, 'page', kind='intent', offset=head['next_offset'], limit=2)
        self.assertEqual({key: value for key, value in tail.items() if key != 'records'},
                         dict(total=4, offset=2, returned=2, omitted=2, next_offset=None))
        rows = head['records'] + tail['records']
        self.assertEqual([row['id'] for row in rows], [held, fresh, elapsed, filed])
        unfiltered = shared(peer, 'page', limit=5)['records']
        self.assertEqual(unfiltered[:4], rows)
        self.assertEqual(unfiltered[4]['id'], unrelated)
        self.assertNotIn('readiness', unfiltered[4])
        self.assertEqual(tail['records'][-1]['text'], full_text[:160])
        self.assertEqual(tail['records'][-1]['text_omitted_chars'], len(full_text) - 160)
        evidence_slice = shared(peer, 'page', kind='evidence', offset=3, limit=3)['records']
        self.assertEqual([row['id'] for row in evidence_slice], [link['id'] for link in other_links])
        foreign_page = self.scoped_result(peer, action='page', mission='foreign', kind='intent')
        self.assertEqual([row['id'] for row in foreign_page['records']], [foreign])
        history = shared(peer, 'export').splitlines()
        with self.subTest(view='reservation history'):
            self.assertIn(f'{held} / bound-investigator / expires {active_lease["expires"]} / held', history)
            self.assertIn(f'{elapsed} / peer-investigator / expires {short_lease["expires"]} / elapsed', history)
            self.assertIn(f'{filed} / peer-investigator / expires {attempt["expires"]} / filed', history)
        empty = dict(links=[], total=0, omitted=0)
        expected_readiness = dict(zip((held, fresh, elapsed, filed), (
            dict(state='held', author='bound-investigator', expires=active_lease['expires'],
                 filed_attempts=0, evidence_links=empty),
            dict(state='available', filed_attempts=0, evidence_links=empty),
            dict(state='available', filed_attempts=0, evidence_links=empty),
            dict(state='available', filed_attempts=1, evidence_links=dict(
                links=[dict(id=manual, polarity='negative'), dict(id=negative, polarity='negative'),
                       *reversed(other_links[-2:])], total=5, omitted=1)),
        )))
        for row in rows:
            with self.subTest(view='intent readiness', intent=row['id']):
                self.assertEqual(row.get('readiness'), expected_readiness[row['id']])
                self.assertIs(type(row['readiness']['filed_attempts']), int)
        with self.subTest(view='scalar detail readiness'):
            filed_detail = shared(peer, 'detail', record_id=filed)
            self.assertEqual(filed_detail['text'], full_text)
            self.assertEqual(filed_detail.get('readiness'), expected_readiness[filed])
            self.assertEqual(filed_detail['readiness'], rows[-1]['readiness'])
            pointer = filed_detail['readiness']['evidence_links']['links'][1]
            self.assertEqual(pointer, dict(id=negative, polarity='negative'))
            evidence = shared(peer, 'detail', record_id=pointer['id'])
            self.assertEqual((evidence['polarity'], evidence['refs'], evidence['text']),
                             ('negative', [filed], 'The failure persists without caching.'))
            self.assertNotIn('readiness', evidence)
        ordered = [filed, negative, held, elapsed]
        batch = shared(peer, 'detail', record_ids=ordered)['records']
        with self.subTest(view='batch detail readiness'):
            self.assertEqual([row['id'] for row in batch], ordered)
            self.assertEqual(batch[0]['text'], full_text)
            self.assertEqual(batch[1], shared(peer, 'detail', record_id=negative))
            self.assertNotIn('readiness', batch[1])
            for row in (batch[0], *batch[2:]):
                self.assertEqual(row.get('readiness'), expected_readiness[row['id']])
                self.assertNotIn('token', row)
        with self.subTest(view='detail correction links'):
            self.assertEqual(batch[0].get('correction_links'), dict(
                links=[dict(id=challenge, kind='challenge'), dict(id=supersession, kind='supersession')],
                total=2, omitted=0))
        with self.subTest(view='other mission'):
            self.assertEqual(foreign_page['records'][0].get('readiness'), dict(
                state='available', filed_attempts=0,
                evidence_links=dict(links=[dict(id=foreign_evidence, polarity='negative')], total=1, omitted=0)))
        self.assertEqual(self.scoped_call(peer, action='detail', mission='shared', record_id=foreign),
                         dict(ok=False, error='unknown or cross-mission reference'))
        self.assertEqual(shared(peer, 'status'), status)
        self.assertEqual(self.path.read_bytes(), before)

        stale = self.scoped_call(peer, action='finish', mission='shared', intent=elapsed,
                                 token=short_lease['token'], text='Too late to file')
        self.assertEqual(stale, dict(ok=False, error='stale or foreign reservation'))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(shared(self.home, 'reserve', intent=elapsed)['author'], 'bound-investigator')
        self.assertEqual(shared(self.home, 'reserve', intent=filed)['author'], 'bound-investigator')

    def test_native_intent_readiness_when_mission_blocks_mutation(self):
        peer, clock, store = self.readiness_profiles()
        for mission, reason in (
            ('deadline', 'time budget exhausted'), ('exhausted', 'step budget exhausted'),
            ('paused', 'mission paused'), ('cancelled', 'mission cancelled'),
        ):
            with self.subTest(mission=mission):
                store.create(mission, actor='operator', origin='Synthetic native test',
                             goal='Read a blocked intent', acceptance='Keep mission history',
                             steps=2 if mission == 'exhausted' else 10, seconds=20)
                intent = self.scoped_result(self.home, action='append', mission=mission,
                                            kind='intent', text='Check the failure path')
                lease = self.scoped_result(peer, action='reserve', mission=mission, intent=intent, ttl=60)
                if mission == 'deadline':
                    clock.now = self.scoped_result(peer, action='status', mission=mission)['deadline']
                    self.assertEqual(clock.now, lease['expires'])
                elif mission == 'paused':
                    store.pause(mission, actor='operator', reason='Operator review')
                elif mission == 'cancelled':
                    store.cancel(mission, actor='operator', reason='Investigation ended')

                before = self.path.read_bytes()
                self.assertEqual(self.scoped_result(peer, action='check', mission=mission),
                                 dict(state='readable', writable=False, reason=reason))
                status = self.scoped_result(peer, action='status', mission=mission)
                self.assertEqual((status['steps_used'], status['records'], status['reservations']), (2, 1, 1))
                self.assertEqual(status['time_expired'], mission == 'deadline')
                page = self.scoped_result(peer, action='page', mission=mission, kind='intent')
                detail = self.scoped_result(peer, action='detail', mission=mission, record_id=intent)
                if mission == 'exhausted':
                    history = self.scoped_result(peer, action='export', mission=mission).splitlines()
                    self.assertIn(f'{intent} / peer-investigator / expires {lease["expires"]} / inactive', history)
                denied = self.scoped_call(peer, action='reserve', mission=mission, intent=intent)
                self.assertEqual(denied, dict(ok=False, error=reason))
                self.assertEqual(self.scoped_result(peer, action='status', mission=mission), status)
                self.assertEqual(self.path.read_bytes(), before)
                row, = page['records']
                self.assertEqual(row['id'], intent)
                self.assertEqual(row.get('readiness'), dict(
                    state='unavailable', reason=reason, filed_attempts=0,
                    evidence_links=dict(links=[], total=0, omitted=0)))
                self.assertEqual(detail.get('readiness'), row['readiness'])

    def test_native_investigation_guide(self):
        peer, clock, store = self.readiness_profiles()
        for mission in ('guide', 'foreign'):
            store.create(mission, actor='operator', origin='Synthetic', goal='Find parser cause',
                         acceptance='Explain the failure', steps=100, seconds=600)

        def call(action, **fields):
            return self.scoped_result(peer, action=action, mission='guide', **fields)

        old = call('append', kind='intent', text='Investigate old supported lead')
        support = call('append', kind='evidence', text='Old supporting observation', refs=[old], polarity='positive')
        clock.now += 100
        held = call('append', kind='intent', text='Investigate disputed lead')
        lease = call('reserve', intent=held, ttl=60)
        observation = call('append', kind='evidence', text='Contrary observation', refs=[held], polarity='negative')
        challenge = call('append', kind='challenge', text='Question this lead', refs=[held, observation])
        newer = call('append', kind='intent', text='Recent untested lead')
        attempt = call('reserve', intent=newer, ttl=30)
        failed = call('finish', intent=newer, token=attempt['token'], text='Only this method failed', polarity='negative')
        recent_evidence = call('append', kind='evidence', text='Recent result evidence', polarity='positive')
        recent_fact = call('append', kind='fact', text='Recent conclusion', refs=[recent_evidence])
        recent_challenge = call('append', kind='challenge', text='Question the recent conclusion',
                                refs=[recent_fact, recent_evidence, observation])
        noise = call('append', kind='evidence', text='Uncorrected noise', polarity='positive')
        cite = call('append', kind='supersession', text='Citation only', refs=[support])
        material = call('append', kind='supersession', text='Changed conclusion', refs=[old])
        foreign = self.scoped_result(peer, action='append', mission='foreign', kind='intent', text='Foreign')
        status = call('status')
        before = self.path.read_bytes()
        guide = call('guide')
        self.assertEqual(guide['goal'], status['goal'])
        entries = {entry['id']: entry for entry in guide['items']}
        self.assertIn(old, entries)
        self.assertIn(held, entries)
        self.assertIn(newer, entries)
        self.assertIn(challenge, entries)
        self.assertIn(failed, entries)
        self.assertEqual(entries[failed]['polarity'], 'negative')
        self.assertIn('method', entries[failed]['reason'])
        self.assertEqual(entries[support]['polarity'], 'positive')
        self.assertIn('not verdicts', entries[support]['reason'])
        self.assertEqual(entries[recent_evidence]['polarity'], 'positive')
        self.assertIn(recent_challenge, entries[recent_evidence]['pointers'])
        self.assertNotIn(noise, entries)
        self.assertEqual([item['kind'] for item in guide['items'][:3]], ['intent'] * 3)
        self.assertIn(recent_fact, entries)
        self.assertIn(recent_challenge, entries[recent_fact]['pointers'])
        self.assertIn('not a settled verdict', entries[recent_fact]['reason'])
        self.assertNotIn(foreign, entries)
        self.assertIn(support, entries[old]['pointers'])
        self.assertIn(material, entries[old]['pointers'])
        self.assertEqual(entries[held]['readiness']['state'], 'held')
        self.assertEqual(entries[held]['readiness']['author'], 'peer-investigator')
        self.assertIn(challenge, entries[held]['pointers'])
        self.assertIn(failed, entries[newer]['pointers'])
        page = call('page', kind='intent', limit=20)
        by_id = {row['id']: row for row in page['records']}
        for identity in (old, held, newer):
            detail = call('detail', record_id=identity)
            self.assertEqual(entries[identity]['readiness'], detail['readiness'])
            self.assertEqual(detail['readiness'], by_id[identity]['readiness'])
        self.assertIn('positive', entries[old]['reason'])
        self.assertIn('negative', entries[newer]['reason'])
        self.assertIn('corrections', entries[old]['reason'])
        self.assertIn('Coordinate', entries[held]['reason'])
        one = call('guide', limit=1)
        self.assertEqual(one['next_offset'], 1)
        self.assertEqual(one['omitted'], one['total'] - 1)
        self.assertEqual(call('guide', offset=one['next_offset'], limit=1)['items'][0], guide['items'][1])
        for pointer in (support, challenge, failed, cite, material):
            self.assertEqual(call('detail', record_id=pointer)['id'], pointer)
        self.assertEqual(call('status'), status)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertNotIn(lease['token'], json.dumps(guide))
        clock.now = lease['expires']
        expired = {entry['id']: entry for entry in call('guide')['items']}
        self.assertEqual(expired[held]['readiness']['state'], 'available')
        store.pause('guide', actor='operator', reason='Review')
        stopped = call('guide')
        self.assertEqual(stopped['reason'], 'mission paused')
        self.assertTrue(all(item.get('readiness', {}).get('state') != 'available'
                            for item in stopped['items']))

    def test_native_guide_independent_signals(self):
        peer, clock, store = self.readiness_profiles()
        store.create('signals', actor='operator', origin='Synthetic', goal='Compare leads',
                     acceptance='Inspect observations', steps=50, seconds=600)
        def call(action, **fields):
            return self.scoped_result(peer, action=action, mission='signals', **fields)
        intent = call('append', kind='intent', text='Investigate')
        def entry():
            return next(item for item in call('guide')['items'] if item['id'] == intent)
        initial = entry()
        clock.now += 30
        self.assertEqual(entry(), initial)  # Passage of time alone is not a verdict.
        positive = call('append', kind='evidence', text='Support', refs=[intent], polarity='positive')
        supported = entry()
        self.assertIn('positive', supported['reason'])
        self.assertIn(positive, supported['pointers'])
        negative = call('append', kind='evidence', text='One method failed', refs=[intent], polarity='negative')
        mixed = entry()
        self.assertIn('positive', mixed['reason'])
        self.assertIn('negative', mixed['reason'])
        self.assertIn(negative, mixed['pointers'])
        citation = call('append', kind='supersession', text='Citation changed only', refs=[intent])
        corrected = entry()
        self.assertIn(citation, corrected['pointers'])
        self.assertIn('scope is not classified', corrected['reason'])
        self.assertIn('positive', corrected['reason'])
        material = call('append', kind='supersession', text='Conclusion changed materially', refs=[intent])
        revised = entry()
        self.assertIn(material, revised['pointers'])
        self.assertIn('scope is not classified', revised['reason'])
        self.assertIn('positive', revised['reason'])
        self.assertEqual(call('detail', record_id=citation)['text'], 'Citation changed only')
        self.assertEqual(call('detail', record_id=material)['text'], 'Conclusion changed materially')
        lease = call('reserve', intent=intent, ttl=10)
        self.assertEqual(entry()['readiness']['state'], 'held')
        clock.now = lease['expires']
        self.assertEqual(entry()['readiness']['state'], 'available')

    def test_native_guide_empty_and_stopped(self):
        peer, clock, store = self.readiness_profiles()
        for mission, reason in (('paused', 'mission paused'), ('cancelled', 'mission cancelled'),
                                ('expired', 'time budget exhausted'), ('exhausted', 'step budget exhausted')):
            store.create(mission, actor='operator', origin='Synthetic', goal='Inspect evidence',
                         acceptance='Read safely', steps=1 if mission == 'exhausted' else 10, seconds=20)
            def call(action, **fields):
                return self.scoped_result(peer, action=action, mission=mission, **fields)
            self.assertEqual(call('guide')['items'], [])
            intent = call('append', kind='intent', text='Check this avenue')
            if mission == 'paused':
                store.pause(mission, actor='operator', reason='Review')
            elif mission == 'cancelled':
                store.cancel(mission, actor='operator', reason='Finished')
            elif mission == 'expired':
                clock.now = call('status')['deadline']
            before = self.path.read_bytes()
            status = call('status')
            guide = call('guide')
            self.assertEqual(guide['reason'], reason)
            self.assertEqual(guide['items'][0]['id'], intent)
            self.assertEqual(guide['items'][0]['readiness']['state'], 'unavailable')
            self.assertEqual(call('status'), status)
            self.assertEqual(self.path.read_bytes(), before)

    def test_native_guide_accounts_for_records_it_does_not_list(self):
        peer, _, store = self.readiness_profiles()
        for mission in ('handoff', 'foreign'):
            store.create(mission, actor='operator', origin='Synthetic', goal='Find parser cause',
                         acceptance='Explain the failure', steps=100, seconds=600)

        def call(action, **fields):
            return self.scoped_result(peer, action=action, mission='handoff', **fields)

        self.scoped_result(peer, action='append', mission='foreign', kind='evidence', text='Foreign finding')
        empty = call('guide')
        self.assertEqual((empty['items'], empty['total'], empty['unlisted']),
                         ([], 0, dict(links=[], total=0, omitted=0)))

        # Unlinked records still make no lead, but the reply no longer looks like an empty mission.
        finding = call('append', kind='evidence', text='Parser 2 passes with cache off', polarity='positive')
        fact = call('append', kind='fact', text='Cache matters', refs=[finding])
        unlinked = call('guide')
        self.assertEqual((unlinked['items'], unlinked['total']), ([], 0))
        self.assertEqual(unlinked['unlisted'], dict(total=2, omitted=0, links=[
            dict(id=fact, kind='fact'), dict(id=finding, kind='evidence', polarity='positive')]))

        lead = call('append', kind='intent', text='Bisect the cache')
        support = [call('append', kind='evidence', text=f'Run {number}', refs=[lead], polarity='positive')
                   for number in range(6)]
        corrections = [call('append', kind='supersession', text=f'Citation {number}', refs=[lead])
                       for number in range(5)]
        guide = call('guide')
        item = guide['items'][0]
        self.assertEqual((item['id'], item['corrections_omitted'], item['readiness']['evidence_links']['omitted']),
                         (lead, 1, 2))
        # Evidence cut from the lead's links is unlisted. Cut corrections are guide items already.
        self.assertEqual([link['id'] for link in guide['unlisted']['links']], [support[1], support[0], fact, finding])
        self.assertLessEqual(set(corrections), {entry['id'] for entry in guide['items']})

        call('append', kind='challenge', text='Cache claim disputed', refs=[fact, finding])
        before = self.path.read_bytes()
        reached, offset = set(), 0
        while offset is not None:
            page = call('guide', offset=offset, limit=3)
            for entry in page['items']:
                reached.update([entry['id'], *entry['pointers']])
            # The whole guide decides what is unlisted, not the page being read.
            self.assertEqual([link['id'] for link in page['unlisted']['links']], [support[1], support[0]])
            offset = page['next_offset']
        self.assertTrue(reached.isdisjoint(support[:2]))
        recorded = {row['id'] for row in call('page', limit=20)['records']}
        self.assertEqual(reached | set(support[:2]), recorded)
        self.assertEqual(self.path.read_bytes(), before)

        notes = [call('append', kind='assumption', text=f'Note {number}') for number in range(20)]
        store.pause('handoff', actor='operator', reason='Review')
        crowded = call('guide', limit=1)['unlisted']
        self.assertEqual((crowded['total'], crowded['omitted']), (22, 2))
        self.assertEqual([link['id'] for link in crowded['links']], notes[::-1])

    def test_native_check_unavailable_store(self):
        from hermes_cli.config import read_user_config_raw, unset_config_value
        from hermes_cli.plugins import save_plugin_setting
        from board_store import Store

        self.discover('adaptive')
        self.assertEqual(self.scoped_result(self.home, action='check', mission='shared'),
                         dict(state='store missing'))
        self.assertFalse(self.path.exists())
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE private_fixture (secret TEXT)")
        db.close()
        before = self.path.read_bytes()
        self.assertEqual(self.scoped_result(self.home, action='check', mission='shared'),
                         dict(state='store unavailable'))
        self.assertEqual(self.path.read_bytes(), before)
        broken = self.root / 'broken' / self.path.name
        broken.parent.mkdir()
        Store.initialize(broken)
        with sqlite3.connect(broken) as db:
            db.execute("DROP TABLE missions")
        db.close()
        save_plugin_setting('hermes-waypoint', ('binding',), dict(
            mode='adaptive', store=str(broken), actor='bound-investigator'))
        self.manager.unload()
        self.manager.discover_and_load()
        before = broken.read_bytes()
        self.assertEqual(self.scoped_result(self.home, action='check', mission='shared'),
                         dict(state='store unavailable'))
        self.assertEqual(broken.read_bytes(), before)
        config_path = self.home / 'config.yaml'
        for binding in (
            {},
            dict(mode='managed', store=str(broken), actor='bound-investigator'),
            dict(mode='adaptive', store=str(broken)),
        ):
            with self.subTest(binding=binding):
                # The native writer merges dictionaries; each case needs a replacement.
                unset_config_value('plugins.entries.hermes-waypoint.settings.binding')
                save_plugin_setting('hermes-waypoint', ('binding',), binding)
                entries = read_user_config_raw(config_path)['plugins']['entries']
                self.assertEqual(entries['hermes-waypoint']['settings']['binding'], binding)
                saved_config = config_path.read_bytes()
                self.assertEqual(self.scoped_result(self.home, action='check', mission='shared'),
                                 dict(state='binding unverified'))
                self.assertEqual(config_path.read_bytes(), saved_config)
                self.assertEqual(broken.read_bytes(), before)

    def test_native_guided_participation_from_fresh_profiles(self):
        from hermes_cli.plugins import PluginManager
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
        from board_store import Store

        base = self.root / '.hermes'
        base.mkdir()
        env = {**os.environ, 'HOME': str(self.root), 'HERMES_HOME': str(base),
               'TMPDIR': str(self.root), 'XDG_CACHE_HOME': str(self.root / 'cache'),
               'PYTHONDONTWRITEBYTECODE': '1'}

        def cli(*args, success=True):
            result = subprocess.run([sys.executable, '-m', 'hermes_cli.main', *args], env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
            return (result.stderr + result.stdout).strip()

        def profile(name):
            cli('profile', 'create', name, '--no-alias', '--no-credentials')
            config = Path(cli('-p', name, 'config', 'path').splitlines()[-1])
            self.assertTrue(config.is_relative_to(self.root))
            # Guided participation starts after installation and enablement;
            # the separate native installer test covers dependency admission.
            self.copy_plugin(config.parent)
            return config

        def bind(name, path, actor):
            cli('-p', name, 'config', 'set', 'plugins.entries.hermes-waypoint.settings.binding',
                json.dumps(dict(mode='adaptive', store=str(path), actor=actor)))

        def scoped(home, call, *args, **kwargs):
            token = set_hermes_home_override(home)
            try:
                return call(*args, **kwargs)
            finally:
                reset_hermes_home_override(token)

        def discover(home):
            manager = PluginManager(scope_key=str(home))
            self.addCleanup(manager.unload)
            scoped(home, manager.discover_and_load)
            return manager

        def make_store(path):
            store = Store.initialize(path)
            store.create('shared', actor=owner, origin='Fixture origin',
                         goal='Private fixture goal', acceptance='Fixture acceptance')
            return store

        owner, peer = 'guided-owner', 'guided-peer'
        owner_home = profile(owner).parent
        config = profile(peer)
        home = config.parent
        receipt = home / 'waypoint-participation.json'
        lock = receipt.with_suffix('.lock')

        def operator(*args, **kwargs):
            return cli('-p', peer, 'waypoint', *args, **kwargs)

        def dispatch(**args):
            return scoped(home, self.scoped_call, home, **args)

        store = make_store(self.path)
        alternate = self.root / 'second' / self.path.name
        alternate.parent.mkdir()
        other_id = make_store(alternate).append('shared', actor=owner, kind='evidence', text='Different finding')
        bind(owner, self.path, owner)
        discover(owner_home)

        def invite(finding):
            record = scoped(owner_home, self.scoped_result, owner_home, action='append',
                            mission='shared', kind='evidence', text=finding)
            output = cli('-p', owner, 'waypoint', 'invite', 'shared', record)
            token, = [line for line in output.splitlines() if line.startswith('wp1.')]
            return record, token

        evidence, token = invite('Exact owner finding')
        second_id, other_token = invite('Second owner finding')
        self.assertNotEqual(evidence, other_id)
        sibling_mission = store.create('sibling-mission', actor=owner, origin='Fixture origin',
                                       goal='Keep sibling evidence separate', acceptance='Fixture acceptance')
        sibling_id = store.append(sibling_mission, actor=owner, kind='evidence', text='Sibling mission finding')
        join = ('--store', str(self.path), '--actor', peer)
        stores_before = self.path.read_bytes(), alternate.read_bytes()

        empty = discover(home)
        self.assertIsNone(self.registry.get_entry('mission_knowledge', scope=str(home)))
        empty.unload()
        config_bytes = config.read_bytes()
        wrong = operator('join', token, '--store', str(alternate), '--actor', peer, success=False)
        self.assertIn('store selection mismatch', wrong)
        missing = operator('join', token.replace(evidence, other_id), *join, success=False)
        self.assertIn('target missing or stale', missing)
        preview = operator('join', token, *join)
        self.assertIn(evidence, preview)
        self.assertEqual(config.read_bytes(), config_bytes)
        self.assertFalse(receipt.exists())
        self.assertFalse(lock.exists())

        bind(peer, alternate, peer)
        bound_bytes = config.read_bytes()
        declined = operator('join', token, *join, '--confirm', success=False)
        self.assertEqual(config.read_bytes(), bound_bytes)
        self.assertFalse(receipt.exists())
        self.assertFalse(lock.exists())
        for output in (token, preview, wrong, missing, declined):
            for hidden in (str(self.path), str(alternate), owner, peer, other_id,
                           'Exact owner finding', 'Different finding', 'Private fixture goal'):
                self.assertNotIn(hidden, output)
        config.write_bytes(config_bytes)

        operator('join', token, *join, '--confirm')
        receipt_bytes = receipt.read_bytes()
        self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
        operator('join', token, *join, '--confirm')
        operator('join', other_token, *join, '--confirm', success=False)
        self.assertEqual(receipt.read_bytes(), receipt_bytes)
        self.assertEqual(config.read_bytes(), config_bytes)
        self.assertEqual((self.path.read_bytes(), alternate.read_bytes()), stores_before)

        loaded = discover(home)
        self.assertIsNotNone(self.registry.get_entry('mission_knowledge', scope=str(home)))
        self.assertFalse(dispatch(action='status', mission='different')['ok'])
        found = dispatch(action='detail', mission='shared', record_id=evidence)['result']
        self.assertEqual((found['id'], found['author'], found['text']),
                         (evidence, owner, 'Exact owner finding'))
        sibling_detail = dispatch(action='detail', mission=sibling_mission, record_id=sibling_id)
        self.assertEqual(sibling_detail, dict(ok=False, error='guided mission mismatch'))
        self.assertEqual(self.path.read_bytes(), stores_before[0])

        # A same-slug database can take over the original filename after join.
        # The anchor must be checked inside the registered operation, even for a write.
        saved_store = self.path.with_suffix('.saved')
        self.path.rename(saved_store)
        try:
            shutil.copyfile(alternate, self.path)
            self.assertEqual(dispatch(action='check', mission='shared')['result']['state'],
                             'invitation target missing or stale')
            rejected = dispatch(action='append', mission='shared', kind='evidence', text='Wrong store')
            self.assertEqual(rejected, dict(ok=False, error='invitation target missing or stale'))
            self.assertEqual(self.path.read_bytes(), stores_before[1])
        finally:
            saved_store.replace(self.path)

        loaded.unload()
        store.pause('shared', actor=owner, reason='Owner paused the trial')
        continuation = operator('continue')
        for value in ('hermes', '"check"', '"detail"', '"shared"', evidence):
            self.assertIn(value, continuation)
        self.assertNotIn(str(home), continuation)
        loaded = discover(home)
        self.assertFalse(dispatch(action='check', mission='shared')['result']['writable'])
        self.assertEqual(dispatch(action='detail', mission='shared', record_id=evidence)['result'], found)

        operator('leave', token)
        self.assertFalse(receipt.exists())
        self.assertFalse(dispatch(action='detail', mission='shared', record_id=evidence)['ok'])
        self.assertEqual(dispatch(action='check', mission='shared')['result']['state'],
                         'guided registration stale or unverified')
        operator('join', token, *join, '--confirm')
        self.assertNotEqual(receipt.read_bytes(), receipt_bytes)
        self.assertFalse(dispatch(action='detail', mission='shared', record_id=evidence)['ok'])
        operator('leave', token)
        operator('join', other_token, *join, '--confirm')
        operator('leave', token, success=False)
        self.assertIn(second_id, operator('continue'))
        loaded.unload()
        loaded = discover(home)
        self.assertEqual(dispatch(action='detail', mission='shared', record_id=second_id)['result']['id'], second_id)

        bind(peer, alternate, 'new-manual-actor')
        bound_bytes = config.read_bytes()
        self.assertFalse(dispatch(action='detail', mission='shared', record_id=second_id)['ok'])
        operator('continue', success=False)
        operator('leave', other_token)
        self.assertFalse(receipt.exists())
        self.assertEqual(config.read_bytes(), bound_bytes)
        loaded.unload()
        manual = discover(home)
        self.assertEqual(dispatch(action='detail', mission='shared', record_id=other_id)['result']['id'], other_id)
        manual.unload()
        config.write_bytes(config_bytes)
        discover(home)
        self.assertIsNone(self.registry.get_entry('mission_knowledge', scope=str(home)))
        operator('continue', success=False)

    def open_session_store(self):
        from persistence_assembly import open_persistence, profile_scope
        persistence = open_persistence(profile_scope(home=self.home))
        self.addCleanup(persistence.close)
        return persistence

    @staticmethod
    def session_agent(persistence, sid, *, create=True, **metadata) -> Any:
        from persistence.conversation.sessions import NewSession
        from run_agent import AIAgent
        if create:
            persistence.sessions.create(NewSession(session_id=sid, source='cli', **metadata))
        # Mirror native constructor wiring so dispatch resolves lineage without a model client.
        agent = AIAgent.__new__(AIAgent)
        agent.session_id = sid
        agent._session_db = agent.persistence = persistence
        agent.valid_tool_names = {'mission_knowledge'}
        agent.quiet_mode = False
        return agent

    def session_dispatch(self, agent, action, *, mission='shared', sequential=False, turn_session=None, **args):
        from agent.runtime_scope import bind_profile_scope, bind_turn
        from agent.tool_executor import _resolve_sequential_dispatch, _ToolCallRef
        from hermes_scope import Fence

        request = dict(action=action, mission=mission, **args)
        turn = nullcontext() if turn_session is None else bind_turn(turn_session, 'fixture-turn', Fence(1, 1))
        with bind_profile_scope(self.home, hydrate_secrets=False), turn:
            if sequential:
                ref = _ToolCallRef('mission_knowledge', request, 'not-a-session-id', 'fixture-call', [])
                reply = _resolve_sequential_dispatch(agent, ref, []).execute(request)
            else:
                reply = agent._invoke_tool('mission_knowledge', request, 'not-a-session-id')
        return json.loads(reply)

    def make_session_mission(self, path, owner):
        from board_store import Store
        store = Store.initialize(path)
        store.create('shared', actor=owner, origin='fixture', goal='retain evidence',
                     acceptance='check exact record', seconds=1800)
        record = store.append('shared', actor=owner, kind='evidence', text=f'{owner} seed')
        return store, record

    def session_mode(self):
        from hermes_cli.plugins import get_plugin_manager, save_plugin_setting
        save_plugin_setting('hermes-waypoint', ('participation',), 'session')
        persistence = self.open_session_store()
        # CLI discovery and the executor's lazy hook delivery both use this
        # profile's cached manager. A second manager can replace the scoped
        # tool entry while leaving the first manager's CLI closure intact.
        self.session_manager = get_plugin_manager()
        self.assertEqual(self.session_manager.scope_key, str(self.home))
        self.addCleanup(self.session_manager.unload)
        self.session_manager.discover_and_load()
        self.assertIsNotNone(self.registry.get_entry('mission_knowledge', scope=str(self.home)),
                             self.session_manager.list_plugins())
        return persistence

    def session_command(self, *argv):
        # Exercise the discovered parser and handler without a subprocess startup race.
        from agent.runtime_scope import bind_profile_scope
        command = self.session_manager._cli_commands['waypoint']
        parser = ArgumentParser(prog='waypoint')
        command['setup_fn'](parser)
        args = parser.parse_args(('session', *argv))
        with bind_profile_scope(self.home, hydrate_secrets=False):
            return command['handler_fn'](args)

    def session_command_output(self, *argv):
        with redirect_stdout(StringIO()) as output:
            self.session_command(*argv)
        return output.getvalue()

    def assert_session_command_denied(self, *argv, error):
        with redirect_stdout(StringIO()) as output, self.assertRaises(SystemExit) as denied:
            self.session_command(*argv)
        self.assertEqual(str(denied.exception), error)
        self.assertEqual(output.getvalue(), '')

    def selection_args(self, agent, path, actor):
        return ('select', agent.session_id, 'shared', '--store', str(path), '--actor', actor)

    def selected_session(self, persistence, sid, store, actor):
        agent = self.session_agent(persistence, sid)
        self.session_command(*self.selection_args(agent, store.path, actor), '--confirm')
        return agent

    def selected_session_fixture(self):
        persistence = self.session_mode()
        store, record = self.make_session_mission(self.path, 'owner-a')
        agent = self.selected_session(persistence, 'waypoint-native-selected', store, 'owner-a')
        return persistence, store, record, agent

    def managed_session_probe(self, agent, *requests, frozen=None, **worker):
        observed = self.run_managed_session_probe(agent, *requests, frozen=frozen, **worker)
        # Identify the runtime only when there is an open to judge; none is always fine.
        root = self.hermes_root()
        commit = stock_commit(root) if observed['config_opens'] else None
        restricted = bool(worker.get('safe_mode') or worker.get('ignore_user_config'))
        self.assertEqual(unexpected_config_opens(observed['config_opens'], hermes_root=root, hermes_commit=commit,
                                                 restricted=restricted), [], observed)
        return observed

    def hermes_root(self):
        import hermes_cli
        return Path(hermes_cli.__file__).resolve().parents[1]

    def run_managed_session_probe(self, agent, *requests, frozen=None, **worker):
        from hermes_cli.config import read_user_config_raw

        payload = dict(config=read_user_config_raw() if frozen is None else frozen,
                       session_id=agent.session_id, turn_session=agent.session_id,
                       requests=requests, mission_path=str(self.path)) | worker
        result = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), '--managed-session-probe'],
                                input=json.dumps(payload), env=dict(os.environ, HERMES_HOME=str(self.home)),
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_native_managed_worker_audit_catches_waypoint_config_reads(self):
        *_, agent = self.selected_session_fixture()
        # Fault this fixture's Waypoint copy, not Hermes: read the live config on load and on dispatch.
        plugin, config = self.home / 'plugins/hermes-waypoint/__init__.py', str(self.home / 'config.yaml')
        with plugin.open('a', encoding='utf-8') as stream:
            stream.write(f'\n\nopen({config!r}).close()\nserve = _run\n\n\n'
                         f'def _run(app, params):\n    open({config!r}).close()\n    return serve(app, params)\n')
        observed = self.run_managed_session_probe(agent, dict(action='check', mission='shared'))
        self.assertEqual(observed['replies'], [dict(ok=True, result=dict(state='readable', writable=True))])
        opens = observed['config_opens']
        product = [opened for opened in opens if opened['stack'][0][0] == str(plugin)]
        self.assertEqual([(opened['phase'], opened['stack'][0][2]) for opened in product],
                         [('discovery', '<module>'), ('dispatch', '_run')], observed)
        # Only import machinery is left out of a recorded stack.
        self.assertTrue(all(Path(file).is_file() for opened in opens for file, _, _ in opened['stack']), observed)
        for refused in (opens, *([opened] for opened in product)):
            self.assertEqual(unexpected_config_opens(refused, hermes_root=self.hermes_root(), restricted=False,
                                                     hermes_commit=ALLOWLIST_READ_COMMIT), refused)

    def assert_managed_session_denied(self, agent, record, *, error, **worker):
        before = self.selection_snapshot()
        observed = self.managed_session_probe(
            agent, dict(action='check', mission='shared'), dict(action='guide', mission='shared'),
            dict(action='detail', mission='shared', record_id=record), **worker)
        self.assertTrue(observed['registered'], observed)
        self.assertEqual(observed['replies'], [dict(ok=False, error=error)] * 3)
        self.assertEqual(observed['mission_connections'], 0)
        self.assertEqual(self.selection_snapshot(), before)

    def test_native_managed_worker_reads_frozen_selected_session(self):
        from hermes_cli.config import read_user_config_raw

        _, store, record, agent = self.selected_session_fixture()
        frozen = read_user_config_raw()
        # The saved profile setting no longer agrees with the admitted turn.
        saved = read_user_config_raw()
        saved['plugins']['entries']['hermes-waypoint']['settings']['participation'] = 'profile'
        (self.home / 'config.yaml').write_text(json.dumps(saved), encoding='utf-8')
        store.create('foreign', actor='owner-a', origin='fixture', goal='keep separate', acceptance='not disclosed')
        foreign = store.append('foreign', actor='owner-a', kind='evidence', text='foreign evidence')
        before = self.selection_snapshot()
        observed = self.managed_session_probe(
            agent, dict(action='check', mission='shared'), dict(action='detail', mission='shared', record_id=record),
            dict(action='detail', mission='foreign', record_id=foreign),
            dict(action='append', mission='shared', kind='evidence', text='must not be saved'), frozen=frozen)
        self.assertTrue(observed['registered'], observed)
        check, detail, mismatch, append = observed['replies']
        self.assertEqual(check, dict(ok=True, result=dict(state='readable', writable=True)))
        self.assertTrue(detail['ok'], detail)
        self.assertEqual((detail['result']['id'], detail['result']['text']), (record, 'owner-a seed'))
        self.assertEqual(mismatch, dict(ok=False, error='session mission mismatch'))
        self.assertEqual(append, dict(ok=False, error='local config unverified'))
        self.assertGreater(observed['mission_connections'], 0)  # Calibrate the denied-case observer.
        self.assertEqual(self.selection_snapshot(), before)

    def test_native_managed_worker_discovers_evidence_from_mission_id(self):
        _, store, _, agent = self.selected_session_fixture()
        lead = store.append('shared', actor='owner-a', kind='intent', text='Bisect the parser')
        finding = store.append('shared', actor='owner-a', kind='evidence', text='Parser 2 fails', refs=[lead])
        store.reserve('shared', lead, actor='owner-a', ttl=300)
        store.create('foreign', actor='owner-a', origin='fixture', goal='keep separate', acceptance='not disclosed')
        store.append('foreign', actor='owner-a', kind='intent', text='foreign lead')
        before = self.selection_snapshot()

        # The worker is given the mission ID only; the detail IDs come from its own guide reply.
        observed = self.managed_session_probe(agent, dict(action='guide', mission='shared', limit=1),
                                              follow_guide=True)
        guide, detail = observed['replies']
        self.assertTrue(guide['ok'], guide)
        item, = guide['result']['items']
        self.assertEqual((item['id'], item['readiness']['state'], item['pointers']), (lead, 'held', [finding]))
        self.assertTrue(detail['ok'], detail)
        self.assertEqual([row['text'] for row in detail['result']['records']], ['Parser 2 fails'])

        refused = [dict(action='changes'), dict(action='changes', since='start'), dict(action='page'),
                   dict(action='status'), dict(action='export'),
                   dict(action='append', kind='evidence', text='must not be saved'),
                   dict(action='reserve', intent=lead),
                   dict(action='finish', intent=lead, token='0' * 32, text='must not be saved')]
        observed = self.managed_session_probe(agent, dict(action='guide', mission='foreign'),
                                              *(dict(request, mission='shared') for request in refused))
        self.assertEqual(observed['replies'], [dict(ok=False, error='session mission mismatch')]
                         + [dict(ok=False, error='local config unverified')] * len(refused))
        self.assertEqual(observed['mission_connections'], 0)
        # Whole-file equality covers records, spent steps, holds and grants.
        self.assertEqual(self.selection_snapshot(), before)

    def test_native_managed_worker_reads_a_handoff_from_mission_id(self):
        from board_store import Store

        persistence, store, seed, agent = self.selected_session_fixture()

        def add(kind, text, *refs, **fields):
            return store.append('shared', actor='owner-a', kind=kind, text=text, refs=refs, **fields)

        lead = add('intent', 'Does the cache cause the failure?')
        support = add('evidence', 'Parser 2 fails with cache on. Log A', lead, polarity='positive')
        citation = add('supersession', 'Log A moved to log B. The observation is unchanged.', support)
        failed = add('evidence', 'Clearing the cache once did not help. Not tested with cache off.', lead,
                     polarity='negative')
        claim = add('fact', 'The cache is the only cause', support)
        challenge = add('challenge', 'One clear does not isolate the cache', claim, failed)
        unlinked = add('evidence', 'Parser 1 passes with cache on', polarity='positive')
        hold = store.reserve('shared', lead, actor='owner-a', ttl=300)
        # A same-named mission in another store has nothing recorded, so nothing to hand off.
        alternate = self.root / 'empty' / self.path.name
        alternate.parent.mkdir()
        empty = Store.initialize(alternate)
        empty.create('shared', actor='owner-b', origin='fixture', goal='nothing yet', acceptance='none')
        newcomer = self.selected_session(persistence, 'waypoint-native-empty', empty, 'owner-b')
        before = self.selection_snapshot(), alternate.read_bytes()

        # Mission ID only: every later ID comes from the worker's own guide replies.
        observed = self.managed_session_probe(agent, dict(action='guide', mission='shared', limit=2),
                                              read_handoff=True)
        self.assertTrue(all(reply['ok'] for reply in observed['replies']), observed)
        results = [reply['result'] for reply in observed['replies']]
        pages = [result for result in results if 'items' in result]
        records = {row['id']: row for result in results for row in result.get('records', ())}
        self.assertGreater(len(pages), 1)
        self.assertEqual(set(records), {seed, lead, support, citation, failed, claim, challenge, unlinked})
        # The guide names the unlinked finding only as unlisted; its text comes from detail.
        self.assertEqual([link['id'] for link in pages[0]['unlisted']['links']], [unlinked, seed])
        self.assertEqual(records[unlinked]['text'], 'Parser 1 passes with cache on')
        # A citation-only correction points back to a finding that still reads as recorded.
        self.assertEqual(records[support]['correction_links']['links'], [dict(id=citation, kind='supersession')])
        self.assertEqual((records[citation]['refs'], records[support]['polarity']), ([support], 'positive'))
        # The dispute names its target and evidence, and no later record answers it.
        self.assertEqual(records[claim]['correction_links']['links'], [dict(id=challenge, kind='challenge')])
        self.assertEqual(records[challenge]['refs'], [claim, failed])
        self.assertEqual(records[challenge]['correction_links']['total'], 0)
        self.assertEqual(records[failed]['polarity'], 'negative')
        readiness = records[lead]['readiness']
        self.assertEqual((readiness['state'], readiness['author'], readiness['expires']),
                         ('held', 'owner-a', hold['expires']))
        self.assertNotIn(hold['token'], json.dumps(observed['replies']))

        observed = self.managed_session_probe(newcomer, dict(action='guide', mission='shared'), read_handoff=True)
        reply, = observed['replies']
        self.assertEqual((reply['result']['total'], reply['result']['unlisted']),
                         (0, dict(links=[], total=0, omitted=0)))
        self.assertEqual((self.selection_snapshot(), alternate.read_bytes()), before)

    def test_native_managed_worker_refuses_rotated_and_forked_sessions(self):
        persistence, _, record, agent = self.selected_session_fixture()
        identity = 'missing, conflicting or stale Hermes session identity'
        self.assert_managed_session_denied(agent, record, turn_origin='plugin_fork:fixture', error=identity)
        # Positive control: the same selection still serves an ordinary worker.
        observed = self.managed_session_probe(agent, dict(action='guide', mission='shared'))
        self.assertTrue(observed['replies'][0]['ok'], observed)

        persistence.sessions.end(agent.session_id, 'compression')
        rotated = self.session_agent(persistence, 'waypoint-native-rotated-worker', parent_session_id=agent.session_id)
        self.assert_managed_session_denied(agent, record, error=identity)
        self.assert_managed_session_denied(rotated, record, error='no Waypoint selection for this session')

    def test_session_checkpoint_carries_to_a_later_authorized_session(self):
        persistence, store, _, earlier = self.selected_session_fixture()
        claim = store.append('shared', actor='owner-a', kind='assumption', text='Cache causes the failure')
        baseline = self.session_dispatch(earlier, 'changes')
        self.assertTrue(baseline['ok'], baseline)
        checkpoint = baseline['result']['checkpoint']
        self.assertEqual(checkpoint, claim)
        persistence.sessions.end(earlier.session_id, 'agent_close')
        negative = store.append('shared', actor='owner-a', kind='evidence', text='Still fails', polarity='negative')
        challenge = store.append('shared', actor='owner-a', kind='challenge', text='Claim disputed',
                                 refs=[claim, negative])

        later = self.session_agent(persistence, 'waypoint-native-later')
        # Knowing a checkpoint is not permission to read the mission.
        self.assertEqual(self.session_dispatch(later, 'changes', since=checkpoint),
                         dict(ok=False, error='no Waypoint selection for this session'))
        self.session_command(*self.selection_args(later, store.path, 'owner-a'), '--confirm')
        before = self.selection_snapshot()
        reply = self.session_dispatch(later, 'changes', since=checkpoint)
        self.assertTrue(reply['ok'], reply)
        self.assertEqual([item['id'] for item in reply['result']['changes']], [negative, challenge])
        target = reply['result']['changes'][1]['refs'][0]
        self.assertEqual(target, dict(id=claim, kind='assumption', before_checkpoint=True))
        detail = self.session_dispatch(later, 'detail', record_id=target['id'])
        self.assertEqual(detail['result']['correction_links']['links'], [dict(id=challenge, kind='challenge')])
        self.assertEqual(self.selection_snapshot(), before)

    def test_native_managed_worker_refuses_unavailable_config_backend(self):
        _, _, record, agent = self.selected_session_fixture()
        self.assert_managed_session_denied(agent, record, unavailable_backend=True, error='local config unverified')

    def test_native_managed_worker_does_not_inherit_or_restore_selections(self):
        from hermes_cli.plugins import save_plugin_setting

        persistence, store, record, agent = self.selected_session_fixture()
        # Even a valid dormant binding to this same store grants no worker access.
        save_plugin_setting('hermes-waypoint', ('binding',), dict(mode='adaptive', store=str(self.path), actor='owner-a'))
        missing = self.session_agent(persistence, 'waypoint-native-unselected-worker')
        retired = self.selected_session(persistence, 'waypoint-native-retired-worker', store, 'owner-a')
        leave_ref = json.loads(self.session_receipt(retired).read_bytes())['generation']
        self.session_command('leave', retired.session_id, leave_ref)
        self.assert_managed_session_denied(missing, record, error='no Waypoint selection for this session')
        self.assert_managed_session_denied(retired, record, error='session selection retired; use a fresh Hermes session')
        self.assert_managed_session_denied(agent, record, turn_session=missing.session_id,
                                           error='missing, conflicting or stale Hermes session identity')

    def test_native_restricted_worker_cannot_read_selected_session(self):
        _, _, record, agent = self.selected_session_fixture()
        # Same valid settings, selection and turn as the ordinary control. Ignore-only
        # can reach the registered handler; safe mode is stopped by native discovery.
        self.assert_managed_session_denied(agent, record, ignore_user_config=True, error='local config unverified')
        safe = self.managed_session_probe(agent, dict(action='guide', mission='shared'),
                                          dict(action='detail', mission='shared', record_id=record),
                                          safe_mode=True, ignore_user_config=True)
        self.assertEqual(safe, dict(registered=False, replies=[], config_opens=[], mission_connections=0))

    def test_native_frozen_session_requires_verified_turn_and_settings(self):
        from hermes_cli.config import read_user_config_raw

        _, _, record, agent = self.selected_session_fixture()
        self.assert_managed_session_denied(agent, record, turn_session=None, error='local config unverified')
        frozen = read_user_config_raw()
        entry = frozen['plugins']['entries']['hermes-waypoint']
        # Native registration accepts the legacy subtree. Serving must not treat it as settings.
        entry['config'] = entry.pop('settings')
        self.assert_managed_session_denied(agent, record, frozen=frozen, error='session participation is not enabled')

    def registered_participation(self):
        # Bind test hooks to the actual production closures, not a module
        # found by filename (which does not identify a loaded instance).
        handler = self.session_manager._cli_commands['waypoint']['handler_fn']
        sessions = getclosurevars(handler).nonlocals['sessions']
        entry = self.registry.get_entry('mission_knowledge', scope=str(self.home))
        route = getclosurevars(entry.handler).nonlocals['route']
        self.assertIs(getclosurevars(route).nonlocals['sessions'], sessions)
        module = sys.modules[type(sessions).__module__]
        self.assertIs(module.Sessions, type(sessions))
        self.assertIs(vars(module), type(sessions).native_session.__globals__)
        return module

    def registered_store_type(self, participation):
        return participation.selected_store.__globals__['Store']

    def session_receipt(self, agent):
        digest = hashlib.sha256(agent.session_id.encode()).hexdigest()
        return self.home / f'waypoint-session-{digest}.json'

    def selection_snapshot(self):
        paths = [self.home / 'config.yaml', *self.home.glob('waypoint-session-*'),
                 *self.root.glob(f'{self.path.name}*')]
        return {path: path.read_bytes() for path in paths}

    def assert_session_detail(self, agent, record, *, text='owner-a seed', **context):
        reply = self.session_dispatch(agent, 'detail', record_id=record, **context)
        self.assertTrue(reply.get('ok'), reply)
        self.assertEqual((reply['result']['id'], reply['result']['text']), (record, text))

    def assert_session_denied(self, agent, record, *, error, lookup=None, **context):
        requests: tuple[tuple[str, dict[str, Any]], ...] = (
            ('detail', dict(record_id=record)),
            ('append', dict(kind='evidence', text='must not be saved')),
        )
        for action, params in requests:
            with self.subTest(action=action):
                with self.expect_profile_lookup(lookup):
                    reply = self.session_dispatch(agent, action, **context, **params)
                self.assertEqual(reply, dict(ok=False, error=error))

    @contextmanager
    def expect_profile_lookup(self, lookup):
        if lookup is not None:
            lookup.reset_mock()
        yield
        if lookup is not None:
            lookup.assert_called_once_with(self.home)

    def test_session_guide_isolated_between_same_named_missions(self):
        persistence = self.session_mode()
        first, first_record = self.make_session_mission(self.path, 'owner-a')
        alternate = self.root / 'second' / self.path.name
        alternate.parent.mkdir()
        second, second_record = self.make_session_mission(alternate, 'owner-b')
        first_negative = first.append('shared', actor='owner-a', kind='evidence',
                                      text='First method failed', polarity='negative')
        second_negative = second.append('shared', actor='owner-b', kind='evidence',
                                        text='Second method failed', polarity='negative')
        a = self.selected_session(persistence, 'guide-session-a', first, 'owner-a')
        b = self.selected_session(persistence, 'guide-session-b', second, 'owner-b')
        unselected = self.session_agent(persistence, 'guide-session-unselected')
        before = (first.path.read_bytes(), second.path.read_bytes())
        for agent, expected, foreign in ((a, first_negative, second_negative),
                                         (b, second_negative, first_negative),
                                         (a, first_negative, second_negative)):
            reply = self.session_dispatch(agent, 'guide')
            self.assertTrue(reply['ok'], reply)
            items = {item['id']: item for item in reply['result']['items']}
            self.assertIn(expected, items)
            self.assertNotIn(foreign, items)
            self.assertEqual(items[expected]['polarity'], 'negative')
            detail = self.session_dispatch(agent, 'detail', record_id=expected)
            self.assertTrue(detail['ok'], detail)
            self.assertEqual(detail['result']['id'], expected)
        self.assertFalse(self.session_dispatch(unselected, 'guide')['ok'])
        self.assert_session_detail(a, first_record)
        self.assert_session_detail(b, second_record, text='owner-b seed')
        self.assertEqual((first.path.read_bytes(), second.path.read_bytes()), before)

    def test_session_refuses_plugin_fork_with_parent_identity(self):
        from agent.plugin_session_fork import _TURN_ORIGIN
        _, _, record, parent = self.selected_session_fixture()
        self.assert_session_detail(parent, record)
        before = self.selection_snapshot()

        # Set only the same context var the native fork worker binds. The real
        # executor still resolves the parent's physical and conversation IDs.
        token = _TURN_ORIGIN.set('plugin_fork:fixture-other-plugin')
        try:
            self.assert_session_denied(parent, record, error='missing, conflicting or stale Hermes session identity')
        finally:
            _TURN_ORIGIN.reset(token)
        self.assertEqual(self.selection_snapshot(), before)
        self.assert_session_detail(parent, record)

    def test_session_refuses_conflicting_native_turn_scope(self):
        persistence, _, record, agent = self.selected_session_fixture()
        other = self.session_agent(persistence, 'waypoint-native-other-turn')
        self.assert_session_detail(agent, record, turn_session=agent.session_id)
        before = self.selection_snapshot()

        # Keep the executor and its conversation ID unchanged; only the bound turn differs.
        self.assert_session_denied(agent, record, turn_session=other.session_id,
                                   error='missing, conflicting or stale Hermes session identity')
        self.assertEqual(self.selection_snapshot(), before)
        self.assert_session_detail(agent, record, turn_session=agent.session_id)

    def test_session_refuses_reused_id_with_different_start_time(self):
        from agent.prompt_cache_scope import conversation_id
        persistence, _, record, original = self.selected_session_fixture()
        self.assert_session_detail(original, record)
        sid = original.session_id
        row = persistence.sessions.get(sid)
        self.assertEqual(json.loads(self.session_receipt(original).read_bytes())['started'], row.started_at)

        # Change only the incarnation on the actual native row. Native deletion
        # can add a tombstone; that would not isolate the start-time comparison.
        with closing(sqlite3.connect(self.home / 'state.db', timeout=5)) as db, db:
            updated = db.execute('UPDATE sessions SET started_at = ? WHERE id = ?', (row.started_at + 1, sid))
            self.assertEqual(updated.rowcount, 1)
        self.assertEqual(persistence.sessions.get(sid), replace(row, started_at=row.started_at + 1))
        reused = self.session_agent(persistence, sid, create=False)
        self.assertEqual((reused.session_id, conversation_id(reused)), (sid, sid))
        before = self.selection_snapshot()
        self.assert_session_denied(reused, record, error='missing, conflicting or stale Hermes session identity')
        self.assertEqual(self.selection_snapshot(), before)

    def test_session_storage_lookup_outages_are_not_stale_identity(self):
        persistence, store, record, agent = self.selected_session_fixture()
        sid = agent.session_id
        selection = self.selection_args(agent, store.path, 'owner-a')
        generation = json.loads(self.session_receipt(agent).read_bytes())['generation']
        reference = f'Session {sid}; leave reference: {generation}'
        participation = self.registered_participation()
        mission_store = self.registered_store_type(participation)
        with patch.object(mission_store, '_db', autospec=True, side_effect=mission_store._db) as mission_access:
            # Calibrate the same tripwire with healthy requests on both routes.
            self.assert_session_detail(agent, record)
            mission_access.assert_called()
            mission_access.reset_mock()
            normal = self.session_command_output('continue', sid)
            mission_access.assert_called()
            self.assertEqual(normal.splitlines()[0], reference)
            self.assertIn('Mission check:', normal)
            self.assertIn(record, self.session_command_output('invite', sid, record))
            before = self.selection_snapshot()

            for failure in (OSError, sqlite3.OperationalError):
                with self.subTest(failure=failure.__name__):
                    mission_access.reset_mock()
                    self.assert_session_outage(participation, failure, agent, record, selection, reference)
                    mission_access.assert_not_called()
                    self.assertEqual(self.selection_snapshot(), before)

        self.assert_session_detail(agent, record)
        self.assertEqual(self.session_command_output('continue', sid), normal)
        persistence.sessions.set_archived(sid, True, notify=False)
        self.assertTrue(persistence.sessions.get(sid).archived)
        identity = 'missing, conflicting or stale Hermes session identity'
        self.assert_session_denied(agent, record, error=identity)
        self.assert_session_command_denied(*selection, error=identity)
        self.assertEqual(self.session_command_output('continue', sid).splitlines(), [
            reference, 'Hermes session is stale. Select the intended store in the current session, '
                       'or leave this selection.',
        ])
        self.assertEqual(self.selection_snapshot(), before)

    def assert_session_outage(self, participation, failure, agent, record, selection, reference):
        sid = agent.session_id
        unavailable = 'Hermes session storage unavailable'
        with patch.object(participation, '_open_native_reader',
                          side_effect=failure('/private/state.db diagnostic')) as lookup:
            self.assert_session_denied(agent, record, error=unavailable, lookup=lookup)
            with self.expect_profile_lookup(lookup):
                continued = self.session_command_output('continue', sid)
            self.assertEqual(continued.splitlines(), [
                reference, f'{unavailable}. Check native session storage for this profile and retry.',
            ])
            for command in (selection, (*selection, '--confirm'), ('invite', sid, record)):
                with self.subTest(command=command[0], confirm='--confirm' in command), self.expect_profile_lookup(lookup):
                    self.assert_session_command_denied(*command, error=unavailable)

    def assert_contender_waiting(self, observed, contender):
        try:
            event = observed.get(timeout=10)
        except Empty:
            self.fail('contender neither reached the lock witness nor finished')
        if event == 'finished' or contender.done():
            # Surface an original assertion/exception, not a witness timeout.
            self.fail(f'contender returned before holder release: {contender.result(timeout=0)!r}')
        self.assertEqual(event, 'contended')

    def session_contention(self, participation, receipt, *, holder, pause_at, contender):
        import fcntl
        receipt_lock = participation.receipt_lock
        entered, release = threading.Event(), threading.Event()
        observed = Queue()
        target, name = pause_at
        work = getattr(target, name)

        def pause(*args, **kwargs):
            entered.set()
            if not release.wait(30):
                raise AssertionError('test did not release the admitted operation')
            return work(*args, **kwargs)

        @contextmanager
        def witness(path, *, exclusive=True, create=False):
            self.assertEqual(path, receipt)
            self.assertIs(exclusive, True, 'contender must request the exclusive receipt lock')
            # Independent open file description. A nonblocking kernel refusal
            # is positive evidence of contention, not an elapsed-time guess.
            with path.with_suffix('.lock').open('rb') as fd:
                with self.assertRaises(BlockingIOError, msg='exclusive lock acquired while holder was paused'):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            observed.put('contended')
            with receipt_lock(path, exclusive=exclusive, create=create):
                self.assertTrue(release.is_set(), 'production lock acquired before holder release')
                yield

        with patch.object(target, name, pause), ExitStack() as hooks, ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(holder)
            try:
                self.assertTrue(entered.wait(10), 'holder did not reach the admitted operation')
                before = self.selection_snapshot()
                hooks.enter_context(patch.object(participation, 'receipt_lock', witness))
                second = pool.submit(contender)
                second.add_done_callback(lambda _: observed.put('finished'))
                self.assert_contender_waiting(observed, second)
                self.assertEqual(self.selection_snapshot(), before, 'selection or store changed while holder was paused')
            finally:
                release.set()
            return first.result(timeout=10), second.result(timeout=10)

    def test_session_confirm_serializes_different_valid_selections(self):
        persistence = self.session_mode()
        agent = self.session_agent(persistence, 'waypoint-native-contested')
        alternate = self.root / 'independent' / self.path.name
        alternate.parent.mkdir()
        _, seed_a = self.make_session_mission(self.path, 'owner-a')
        _, seed_b = self.make_session_mission(alternate, 'owner-b')
        first = self.selection_args(agent, self.path, 'owner-a')
        second = self.selection_args(agent, alternate, 'owner-b')
        receipt = self.session_receipt(agent)
        for args in (first, second):
            self.assertIn('Preview session', self.session_command_output(*args))
            self.assertFalse(receipt.exists())

        def confirm_second():
            with self.assertRaises(SystemExit) as rejected:
                self.session_command(*second, '--confirm')
            return str(rejected.exception)

        # First has read the empty selection and validated its candidate, but
        # has not published yet. The second must contend within that interval.
        participation = self.registered_participation()
        winner, conflict = self.session_contention(participation, receipt, pause_at=(participation.Sessions, 'publish'),
            holder=lambda: self.session_command(*first, '--confirm'), contender=confirm_second)
        self.assertIsNone(winner)
        self.assertEqual(conflict, 'different selection saved for this session')
        saved = json.loads(receipt.read_bytes())
        self.assertEqual((saved['store'], saved['actor']), (str(self.path), 'owner-a'))
        self.assert_session_detail(agent, seed_a)
        self.assertEqual(self.session_dispatch(agent, 'detail', record_id=seed_b),
                         dict(ok=False, error='unknown or cross-mission reference'))

    def test_session_leave_waits_for_admitted_dispatch(self):
        persistence, store, record, agent = self.selected_session_fixture()
        alternate = self.root / 'independent' / self.path.name
        alternate.parent.mkdir()
        other_store, other_record = self.make_session_mission(alternate, 'owner-b')
        other = self.selected_session(persistence, 'waypoint-native-other', other_store, 'owner-b')
        self.assert_session_detail(agent, record)
        self.assert_session_detail(other, other_record, text='owner-b seed')
        receipt = self.session_receipt(agent)
        generation = json.loads(receipt.read_bytes())['generation']

        def append():
            return self.session_dispatch(agent, 'append', kind='evidence', text='admitted before leave')

        # Pause in the real store operation, after dispatch has admitted the call.
        participation = self.registered_participation()
        loaded_store = self.registered_store_type(participation)
        appended, left = self.session_contention(participation, receipt, pause_at=(loaded_store, 'append'), holder=append,
            contender=lambda: self.session_command('leave', agent.session_id, generation))
        self.assertIsNone(left)
        self.assertTrue(appended.get('ok'), appended)
        self.assertEqual(store.detail('shared', appended['result'])['text'], 'admitted before leave')
        self.assert_session_denied(agent, record, error='session selection retired; use a fresh Hermes session')
        self.assertEqual(store.status('shared')['records'], 2)
        self.assert_session_detail(other, other_record, text='owner-b seed')

    def test_one_native_registration_serves_independent_sessions(self):
        from agent.prompt_cache_scope import conversation_id
        from hermes_cli.plugins import get_plugin_manager, save_plugin_setting

        def invoke_operator(*args):
            env = dict(os.environ, HOME=str(self.root), HERMES_HOME=str(self.home),
                       TMPDIR=str(self.root), PYTHONDONTWRITEBYTECODE='1')
            response = subprocess.run([sys.executable, '-m', 'hermes_cli.main', 'waypoint', *args],
                                      env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
            return response.returncode, response.stdout + response.stderr

        def operator(*args, success=True):
            code, output = invoke_operator(*args)
            self.assertEqual(code == 0, success, output)
            return output

        alternate = self.root / 'independent' / self.path.name
        alternate.parent.mkdir()
        first, seed_a = self.make_session_mission(self.path, 'owner-a')
        second, seed_b = self.make_session_mission(alternate, 'owner-b')
        first.create('sibling', actor='owner-a', origin='fixture', goal='other mission', acceptance='isolated')
        sibling = first.append('sibling', actor='owner-a', kind='evidence', text='sibling seed')
        token_b = f'wp1.shared.{seed_b}.{hashlib.sha256(os.fsencode(alternate.resolve())).hexdigest()}'
        destination = ('--store', str(alternate), '--actor', 'peer-b')
        operator('join', token_b, *destination, '--confirm')  # retained pre-session receipt
        legacy = self.home / 'waypoint-participation.json'
        original_receipt = legacy.read_bytes()
        save_plugin_setting('hermes-waypoint', ('binding',),
                            dict(mode='adaptive', store=str(self.path), actor='owner-a'))
        self.manager.discover_and_load()
        self.assertTrue(self.call(action='status', mission='shared')['ok'])
        save_plugin_setting('hermes-waypoint', ('participation',), 'session')
        stale_profile = self.call(action='detail', mission='shared', record_id=seed_a)
        self.assertEqual(stale_profile, dict(ok=False, error='stale Waypoint profile registration'))
        self.manager.unload()
        config = self.home / 'config.yaml'
        original_config = config.read_bytes()

        persistence = self.open_session_store()
        a, b, ordinary = (self.session_agent(persistence, f'waypoint-native-{label}')
                          for label in ('a', 'b', 'ordinary'))
        # Share the profile manager with lazy result hooks so they don't replace the entry.
        session_manager = get_plugin_manager()
        self.assertEqual(session_manager.scope_key, str(self.home))
        self.addCleanup(session_manager.unload)
        session_manager.discover_and_load()
        entry = self.registry.get_entry('mission_knowledge', scope=str(self.home))
        self.assertIsNotNone(entry, session_manager.list_plugins())
        definitions = self.registry.get_definitions({'mission_knowledge'})
        props = definitions[0]['function']['parameters']['properties']
        self.assertEqual(props['mission'], {'type': 'string'})
        self.assertTrue({'session_id', 'conversation_id', 'actor', 'store'}.isdisjoint(props))

        def result(agent, action, **args):
            reply = self.session_dispatch(agent, action, **args)
            self.assertTrue(reply.get('ok'), reply)
            return reply['result']

        def refuse(agent, action, *, reason, **args):
            reply = self.session_dispatch(agent, action, **args)
            self.assertFalse(reply.get('ok'), reply)
            self.assertIn(reason, reply['error'])
            self.assertNotIn('result', reply)

        self.assertIn('Preview', operator('session', 'adopt', a.session_id, '--mission', 'shared'))
        self.assertIn('session identity', operator('session', 'adopt', 'unknown-native-id', '--mission',
                                                   'shared', success=False))
        self.assertEqual(list(self.home.glob('waypoint-session-*')), [])
        operator('session', 'adopt', a.session_id, '--mission', 'shared', '--confirm')
        operator('session', 'join', b.session_id, token_b, *destination, '--confirm')
        self.assertIn(seed_a, operator('session', 'invite', a.session_id, seed_a))
        self.assertIn('different selection saved', operator('session', 'join', a.session_id, token_b,
                                                            *destination, '--confirm', success=False))
        self.assertEqual(result(a, 'detail', record_id=seed_a, sequential=True)['text'], 'owner-a seed')
        self.assertEqual(result(b, 'detail', record_id=seed_b)['text'], 'owner-b seed')
        snapshot = sorted(self.home.glob('waypoint-session-*'))
        refuse(ordinary, 'check', reason='no Waypoint selection')
        refuse(ordinary, 'append', kind='evidence', text='must not enroll', reason='no Waypoint selection')
        self.assertEqual(sorted(self.home.glob('waypoint-session-*')), snapshot)
        refuse(a, 'detail', mission='sibling', record_id=sibling, reason='session mission mismatch')
        refuse(a, 'detail', record_id=seed_b, reason='unknown or cross-mission reference')
        self.assertFalse(self.call(action='check', mission='shared').get('ok'))  # no agent metadata
        a._inherited_conversation_id = b.session_id  # Hermes sets this on delegated/forked agents
        refuse(a, 'check', reason='session identity')
        del a._inherited_conversation_id

        receipt = self.session_receipt(a)
        original = receipt.read_bytes()
        edited = json.loads(original)
        edited['actor'] = 'not-the-selected-actor'
        receipt.write_text(json.dumps(edited))
        refuse(a, 'append', kind='evidence', text='edited receipt', reason='selection unverified')
        receipt.write_bytes(original)

        # Leave the selected path intact but replace its SQLite file with the same-slug B store.
        original_store = self.path.with_suffix('.fixture-original')
        self.path.rename(original_store)
        try:
            shutil.copyfile(alternate, self.path)
            refuse(a, 'check', reason='selected store changed')
            refuse(a, 'append', kind='evidence', text='replacement', reason='selected store changed')
            self.assertEqual(self.path.read_bytes(), alternate.read_bytes())
        finally:
            original_store.replace(self.path)

        addition_a = result(a, 'append', kind='evidence', text='A contribution')
        addition_b = result(b, 'append', kind='evidence', text='B contribution', sequential=True)
        self.assertEqual((result(a, 'detail', record_id=addition_a)['author'],
                          result(b, 'detail', record_id=addition_b)['author']), ('owner-a', 'peer-b'))
        for store, seed, added in ((first, seed_a, addition_a), (second, seed_b, addition_b)):
            status = store.status('shared')
            self.assertEqual((status['records'], status['steps_used'], status['grants']), (2, 2, 1))
            self.assertEqual({row['id'] for row in store.page('shared')['records']}, {seed, added})

        persistence.sessions.end(a.session_id, 'agent_close')
        refuse(a, 'status', reason='session identity')
        first.pause('shared', actor='owner-a', reason='fixture interruption')
        paused = first.status('shared')
        continuation = operator('session', 'continue', a.session_id)
        self.assertIn('mission paused', continuation)
        generation = continuation.split('leave reference: ', 1)[1].splitlines()[0]
        persistence.sessions.reopen(a.session_id)
        a = self.session_agent(persistence, a.session_id, create=False)
        self.assertEqual(result(a, 'detail', record_id=addition_a)['text'], 'A contribution')
        refuse(a, 'append', kind='evidence', text='paused', reason='mission paused')
        operator('session', 'leave', b.session_id, generation, success=False)
        operator('session', 'leave', a.session_id, generation)
        refuse(a, 'export', reason='selection retired')
        operator('session', 'adopt', a.session_id, '--mission', 'shared', '--confirm', success=False)
        self.assertEqual(first.status('shared'), paused)

        self.assertEqual(result(b, 'detail', record_id=addition_b)['text'], 'B contribution')
        after_leave = result(b, 'append', kind='evidence', text='B after A left')
        self.assertEqual(second.detail('shared', after_leave)['text'], 'B after A left')
        self.assertEqual(second.status('shared')['steps_used'], 3)
        self.assertEqual(second.status('shared')['records'], 3)

        rejoin = self.session_agent(persistence, 'waypoint-native-resumed')
        operator('session', 'adopt', rejoin.session_id, '--guided', '--confirm')
        adopted = operator('session', 'continue', rejoin.session_id)
        self.assertIn(seed_b, adopted)
        operator('session', 'leave', rejoin.session_id, generation, success=False)
        self.assertEqual(result(rejoin, 'detail', record_id=seed_b)['text'], 'owner-b seed')

        # Model native compression's persisted parent/child relationship, without a model turn.
        persistence.sessions.end(rejoin.session_id, 'compression')
        rotated = self.session_agent(persistence, 'waypoint-native-rotated', parent_session_id=rejoin.session_id)
        refuse(rejoin, 'status', reason='session identity')
        refuse(rotated, 'check', reason='no Waypoint selection')
        stale = operator('session', 'continue', rejoin.session_id)
        self.assertIn('session is stale', stale)
        previous_reference = stale.split('leave reference: ', 1)[1].splitlines()[0]
        operator('session', 'adopt', rotated.session_id, '--guided', '--confirm')
        operator('session', 'leave', rejoin.session_id, previous_reference)
        self.assertEqual(result(rotated, 'detail', record_id=seed_b)['text'], 'owner-b seed')
        self.assertEqual((rotated.session_id, conversation_id(rotated)),
                         ('waypoint-native-rotated', rejoin.session_id))

        # Push only the loaded Waypoint clock past B's persisted deadline.
        store_source = self.home / 'plugins' / 'hermes-waypoint' / 'board_store.py'
        loaded_store, = [m for m in tuple(sys.modules.values()) if getattr(m, '__file__', None) == str(store_source)]
        expired_at = second.status('shared')['deadline'] + 1
        with patch.object(loaded_store, 'time', SimpleNamespace(time=lambda: expired_at)):
            self.assertEqual(result(b, 'check'), dict(state='readable', writable=False, reason='time budget exhausted'))
            self.assertEqual(result(b, 'detail', record_id=addition_b)['text'], 'B contribution')
            refuse(b, 'append', kind='evidence', text='expired', reason='time budget exhausted')
        self.assertEqual(second.status('shared')['steps_used'], 3)
        self.assertEqual(second.status('shared')['grants'], 1)
        self.assertIs(self.registry.get_entry('mission_knowledge', scope=str(self.home)), entry)
        self.assertEqual(config.read_bytes(), original_config)
        self.assertEqual(legacy.read_bytes(), original_receipt)

    def test_native_installer_disabled_enable_disable_and_profile_multiplex(self):
        from hermes_cli import plugins_cmd
        from hermes_cli.config import read_user_config_raw, unset_config_value
        from hermes_cli.plugins import PluginManager, save_plugin_setting
        from hermes_constants import (
            get_hermes_home, reset_hermes_home_override, set_hermes_home_override,
        )
        from hermes_cli.version_info import get_version_info
        from board_store import Store

        # This is the native install CLI handler, including clone, scan,
        # publication and selection. A local Git URL keeps execution offline;
        # it does not fake install by copying into plugins/.
        fixture = self.root / 'source' / 'hermes-waypoint'
        fixture.mkdir(parents=True)
        # Exercise the complete declared shipping tree, including native scan
        # of docs/verification inputs, without copying ignored recovery files.
        inputs = (
            '__init__.py', 'plugin.yaml', 'mission.py', 'board_store.py', 'guided.py', 'participation.py',
            'LICENSE', 'NOTICE.md', 'README.md', 'OPERATIONS.md',
            'SECURITY.md', 'RELEASE-NOTES.md',
            'skills/adaptive-exploration/SKILL.md',
            'tests/test_mission.py', 'tests/test_native_plugin.py',
            'tests/test_continuation.py', 'tests/Dockerfile',
            'scripts/verify.sh', 'scripts/verify-docker.sh', 'scripts/verify-quickstart.py',
            '.github/workflows/tests.yml',
        )
        for name in inputs:
            target = fixture / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        for args in (['init', '-q'], ['add', '.'],
                     ['-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                      'commit', '-qm', 'Selected candidate fixture']):
            subprocess.run(['git', '-C', str(fixture), *args], check=True,
                           capture_output=True, text=True, timeout=10)
        revision = subprocess.check_output(['git', '-C', str(fixture), 'rev-parse', 'HEAD'], text=True).strip()
        self.assertRegex(revision, r'^[a-f0-9]{40}$')
        self.assertRegex(get_version_info().base_version, r'^\d+\.\d+\.\d+')
        store = Store.initialize(self.path)
        store.create('shared', actor='operator', origin='Synthetic native alpha',
                     goal='Share deliberate evidence', acceptance='Separate homes and persistent history')
        homes = [self.root / 'profiles' / name for name in ('elara-fixture', 'kernel-fixture')]
        managers = []
        for home in homes:
            home.mkdir(parents=True)
            (home / 'config.yaml').write_text('plugins:\n  enabled: []\n', encoding='utf-8')
            token = set_hermes_home_override(home)
            try:
                plugins_cmd.cmd_install(fixture.as_uri(), ref=revision, enable=False, yes_deps=True)
                installed = home / 'plugins' / 'hermes-waypoint'
                self.assertTrue((installed / 'plugin.yaml').is_file())
                actual = subprocess.check_output(['git', '-C', str(installed), 'rev-parse', 'HEAD'], text=True).strip()
                self.assertEqual(actual, revision)
                manager = PluginManager(scope_key=str(home))
                self.addCleanup(manager.unload)
                manager.discover_and_load()
                candidate = next(p for p in manager.list_plugins() if p['key'] == 'hermes-waypoint')
                self.assertFalse(candidate['enabled'], candidate)
                self.assertIsNone(self.registry.get_entry('mission_knowledge', scope=str(home)))
                manager.unload()
                save_plugin_setting('hermes-waypoint', ('binding',), dict(
                    mode='adaptive', store=str(self.path), actor=home.name))
                plugins_cmd.cmd_enable('hermes-waypoint', allow_tool_override=False)
                manager.discover_and_load()
                candidate = next(p for p in manager.list_plugins() if p['key'] == 'hermes-waypoint')
                self.assertTrue(candidate['enabled'], candidate)
                self.assertIsNone(candidate['error'], candidate)
                self.assertEqual(candidate['version'], '0.1.0-alpha.5')
                self.assertIsNotNone(manager.find_plugin_skill('hermes-waypoint:adaptive-exploration'))
                managers.append(manager)
            finally:
                reset_hermes_home_override(token)
        # Both registrations coexist while the ambient active home is neither.
        # The real registry chooses scope; each closure retains its own binding.
        barrier = threading.Barrier(2)

        def contribute(home):
            barrier.wait(timeout=10)
            return json.loads(self.registry.dispatch('mission_knowledge', dict(
                action='append', mission='shared', kind='evidence',
                text=f'{home.name} excluded a cause', polarity='negative'), scope=str(home)))

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(contribute, homes))
        self.assertTrue(all(reply['ok'] for reply in replies), replies)
        self.assertEqual({row['author'] for row in store.page('shared')['records']}, {h.name for h in homes})
        self.assertEqual(store.status('shared')['steps_used'], 2)
        owner, peer = homes
        alternate_path = self.root / 'alternate' / self.path.name
        alternate_path.parent.mkdir()
        alternate = Store.initialize(alternate_path)
        alternate.create('alternate-mission', actor='operator', origin='Fixture invitation',
                         goal='Private alternate goal', acceptance='Read in the intended scope')
        foreign_id = alternate.append('alternate-mission', actor='operator', kind='evidence',
                                      text='Private alternate evidence')
        peer_manager = managers[1]

        def save_peer_binding(path):
            token = set_hermes_home_override(peer)
            try:
                save_plugin_setting('hermes-waypoint', ('binding',), dict(
                    mode='adaptive', store=str(path), actor=peer.name))
            finally:
                reset_hermes_home_override(token)

        def reload_peer():
            token = set_hermes_home_override(peer)
            try:
                peer_manager.discover_and_load(force=True)
            finally:
                reset_hermes_home_override(token)

        store_bytes = self.path.read_bytes()
        alternate_bytes = alternate_path.read_bytes()
        self.assertEqual(self.scoped_result(peer, action='check', mission='shared'),
                         dict(state='readable', writable=True))
        save_peer_binding(alternate_path)
        self.assertEqual(self.scoped_call(peer, action='status', mission='alternate-mission'),
                         dict(ok=False, error='unknown mission'))
        # A normal effective-config load would move this legacy backup when
        # reading the just-changed config. An explicit check must not do that.
        backup = peer / 'config.yaml.bak.123'
        backup.write_bytes(b'synthetic legacy backup')
        config_path = peer / 'config.yaml'
        saved_config = config_path.read_bytes()
        for mission in ('shared', 'alternate-mission'):
            # The positive old-store witness and the real new-store target
            # must both be hidden by the binding mismatch.
            result = self.scoped_result(peer, action='check', mission=mission)
            self.assertEqual(result, dict(state='binding mismatch'))
            for hidden in (str(self.path), str(alternate_path), peer.name, foreign_id,
                           'Private alternate evidence', 'Private alternate goal', mission):
                self.assertNotIn(hidden, json.dumps(result))
        self.assertEqual(backup.read_bytes(), b'synthetic legacy backup')
        self.assertEqual(config_path.read_bytes(), saved_config)
        config_path.write_text('plugins: [invalid', encoding='utf-8')
        self.assertEqual(self.scoped_result(peer, action='check', mission='shared'),
                         dict(state='binding unverified'))
        config_path.write_bytes(saved_config)
        self.assertEqual(get_hermes_home(), self.home)
        self.assertEqual(self.scoped_result(owner, action='check', mission='shared'),
                         dict(state='readable', writable=True))
        reload_peer()
        self.assertEqual(self.scoped_result(peer, action='check', mission='shared'),
                         dict(state='mission missing'))
        self.assertEqual(self.scoped_result(peer, action='check', mission='alternate-mission'),
                         dict(state='readable', writable=True))
        self.assertEqual(self.path.read_bytes(), store_bytes)
        self.assertEqual(alternate_path.read_bytes(), alternate_bytes)

        save_peer_binding(self.path)
        reload_peer()
        peer_finding = dict(action='detail', mission='shared', record_id=replies[0]['result'])
        finding = self.scoped_result(peer, **peer_finding)
        self.assertEqual((finding['author'], finding['text'], finding['polarity']),
                         (owner.name, f'{owner.name} excluded a cause', 'negative'))
        store.pause('shared', actor='operator', reason='New owner decision required')
        self.assertEqual(self.scoped_result(peer, action='check', mission='shared'),
                         dict(state='readable', writable=False, reason='mission paused'))
        self.assertEqual(self.scoped_result(peer, **peer_finding), finding)
        for home in homes:
            reply = json.loads(self.registry.dispatch('mission_knowledge', dict(
                action='append', mission='shared', kind='assumption', text='Not yet'), scope=str(home)))
            self.assertFalse(reply['ok'], reply)
        store.resume('shared', actor='operator', reason='Approved remaining window', seconds=60)
        reload_peer()
        self.assertEqual(self.scoped_result(peer, **peer_finding), finding)
        self.assertEqual(self.scoped_result(peer, action='check', mission='shared'),
                         dict(state='readable', writable=True))
        self.scoped_result(peer, action='append', mission='shared', kind='assumption',
                           text='Continue with remaining allowance')
        self.assertEqual(store.status('shared')['steps_used'], 3)
        before = store.export_markdown('shared')
        before_bytes = self.path.read_bytes()
        for home, manager in zip(homes, managers):
            token = set_hermes_home_override(home)
            try:
                manager.unload()
                manager.discover_and_load()
                reply = json.loads(self.registry.dispatch('mission_knowledge', dict(
                    action='page', mission='shared'), scope=str(home)))
                self.assertTrue(reply['ok'], reply)
                self.assertEqual(reply['result']['total'], 3)
                plugins_cmd.cmd_disable('hermes-waypoint')
                unset_config_value('plugins.entries.hermes-waypoint.settings.binding')
                entries = read_user_config_raw()['plugins'].get('entries', {})
                entry = entries.get('hermes-waypoint', {})
                self.assertNotIn('binding', entry.get('settings', {}))
                manager.discover_and_load(force=True)
                candidate = next(p for p in manager.list_plugins() if p['key'] == 'hermes-waypoint')
                self.assertFalse(candidate['enabled'], candidate)
                self.assertIsNone(self.registry.get_entry('mission_knowledge', scope=str(home)))
                for request in (peer_finding, dict(action='check', mission='shared'),
                                dict(action='append', mission='shared', kind='evidence', text='After leave')):
                    self.assertIn('Unknown tool:', self.scoped_call(home, **request)['error'])
                self.assertIsNone(manager.find_plugin_skill('hermes-waypoint:adaptive-exploration'))
                self.assertFalse(any(p.name in {'kanban.db', 'state.db'} for p in home.rglob('*')))
            finally:
                reset_hermes_home_override(token)
        self.assertEqual(store.export_markdown('shared'), before)
        self.assertEqual(self.path.read_bytes(), before_bytes)


def _managed_session_probe(config, session_id, turn_session, requests, mission_path,
                           safe_mode=False, ignore_user_config=False, **probe):
    # Match the child's bootstrap order; no Hermes config, agent or plugin runtime
    # is imported by this module's top level before the native admission policy binds.
    from agent.managed_worker import bind_worker_policy

    bind_worker_policy(dict(policy=dict(config_json=json.dumps(config)), safe_mode=safe_mode,
                            ignore_user_config=ignore_user_config))
    from hermes_constants import get_hermes_home
    from hermes_scope import LOCAL_OWNER, LOCAL_TENANT, Fence, Scope, push_state

    home = get_hermes_home()
    scope = Scope(LOCAL_TENANT, str(home), LOCAL_OWNER)
    if turn_session is not None:
        scope = scope.for_turn(turn_session, 'fixture-turn', Fence(1, 1))
    with push_state(scope=scope):
        return _probe_registered_tool(home, session_id, requests, Path(mission_path).as_uri(), **probe)


def _probe_registered_tool(home, session_id, requests, mission_uri, *, unavailable_backend=False,
                           turn_origin=None, follow_guide=False, read_handoff=False):
    observed = dict(registered=False, replies=[], config_opens=[], mission_connections=0)
    config_path = str(home / 'config.yaml')
    phase = 'discovery'

    def audit(event, args):
        if event == 'open' and args[0] in (config_path, os.fsencode(config_path)):
            # Name the caller, innermost first: the reader may be Hermes, not Waypoint.
            frame, stack = sys._getframe(1), []
            while frame is not None:
                code = frame.f_code
                if code.co_filename not in IMPORT_MACHINERY:
                    stack.append((code.co_filename, frame.f_lineno, code.co_name))
                frame = frame.f_back
            observed['config_opens'].append(dict(phase=phase, mode=args[1], flags=args[2], stack=stack))
        if event == 'sqlite3.connect' and str(args[0]).partition('?')[0] == mission_uri:
            observed['mission_connections'] += 1

    # Observe attempts as well as successful opens, from discovery through dispatch.
    sys.addaudithook(audit)
    from hermes_cli.plugins import get_plugin_manager
    from persistence_assembly import open_persistence, profile_scope
    from tools.registry import registry

    manager = get_plugin_manager()
    manager.discover_and_load()
    observed['registered'] = registry.get_entry('mission_knowledge', scope=str(home)) is not None
    if observed['registered']:
        with closing(open_persistence(profile_scope(home=home))) as persistence:
            phase = 'bootstrap'
            agent = NativePluginTests.session_agent(persistence, session_id, create=False)
            phase = 'dispatch'

            def invoke(request):
                return json.loads(agent._invoke_tool('mission_knowledge', request, 'fixture-call'))

            if turn_origin is not None:
                from agent.plugin_session_fork import _TURN_ORIGIN
                _TURN_ORIGIN.set(turn_origin)
            # Leave bootstrap and registration healthy; fault only the runtime lookup.
            backend = (patch.dict(os.environ, HERMES_CONFIG_BACKEND='waypoint-test-unavailable')
                       if unavailable_backend else nullcontext())
            with backend:
                observed['replies'] = [invoke(request) for request in requests]
                if follow_guide and observed['replies'][-1]['ok']:
                    item = observed['replies'][-1]['result']['items'][0]
                    observed['replies'].append(invoke(dict(action='detail', mission=requests[-1]['mission'],
                                                           record_ids=item['pointers'])))
                if read_handoff:
                    observed['replies'].extend(_read_handoff(invoke, requests[-1], observed['replies'][-1]))
    return observed


def _read_handoff(invoke, request, reply):
    """Follow the bundled skill: page the guide, then read every ID it names, four at a time."""
    replies, found = [], {}
    while reply['ok']:
        guide = reply['result']
        for item in guide['items']:
            found.update(dict.fromkeys([item['id'], *item['pointers']]))
        found.update(dict.fromkeys(link['id'] for link in guide['unlisted']['links']))
        if guide['next_offset'] is None:
            break
        reply = invoke(dict(request, offset=guide['next_offset']))
        replies.append(reply)
    identities = list(found)
    replies.extend(invoke(dict(action='detail', mission=request['mission'], record_ids=identities[start:start + 4]))
                   for start in range(0, len(identities), 4))
    return replies


if __name__ == '__main__' and sys.argv[1:] == ['--managed-session-probe']:
    with redirect_stdout(sys.stderr):
        worker_observation = _managed_session_probe(**json.load(sys.stdin))
    print(json.dumps(worker_observation))
