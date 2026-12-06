"""Opt-in integration with an installed, bootstrapped, unmodified Hermes.

Run through `hermes --run-module unittest discover -s tests -v` with
WAYPOINT_NATIVE_TEST=1. No context-shaped doubles or core monkeypatches.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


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
        self.plugin = self.home / 'plugins' / 'hermes-waypoint'
        self.plugin.mkdir(parents=True)
        # Copy only declared product inputs, never ignored files, caches,
        # credentials or the retained recovery helpers from the checkout.
        for name in ('__init__.py', 'plugin.yaml', 'mission.py', 'board_store.py'):
            shutil.copyfile(ROOT / name, self.plugin / name)
        shutil.copytree(ROOT / 'skills', self.plugin / 'skills')
        (self.home / 'config.yaml').write_text(
            'plugins:\n  enabled: [hermes-waypoint]\n', encoding='utf-8')
        self.path = self.root / 'mission-knowledge.sqlite3'
        token = set_hermes_home_override(self.home)
        self.addCleanup(reset_hermes_home_override, token)
        self.manager = PluginManager(scope_key=str(self.home))
        self.addCleanup(self.manager.unload)

    def discover(self, mode):
        from hermes_cli.plugins import save_plugin_setting
        save_plugin_setting('hermes-waypoint', ('binding',), dict(
            mode=mode, store=str(self.path), actor='bound-investigator'))
        # Poisoned ambient values must not leak into any native registration.
        with patch.dict(os.environ, {
            'ADAPTIVE_MODE': 'adaptive', 'ADAPTIVE_STORE': '/must-not-use/mission-knowledge.sqlite3',
            'ADAPTIVE_PROFILE': 'wrong-global-actor',
        }):
            self.manager.discover_and_load()
        matches = [p for p in self.manager.list_plugins()
                   if p['key'] == 'hermes-waypoint']
        self.assertEqual(len(matches), 1, self.manager.list_plugins())
        plugin = matches[0]
        self.assertTrue(plugin['enabled'], plugin)
        self.assertIsNone(plugin['error'], plugin)
        self.assertEqual(plugin['source'], 'user')
        self.assertEqual((plugin['hooks'], plugin['middleware'], plugin['commands']), (0, 0, 0))
        return plugin

    def call(self, **arguments):
        return json.loads(self.registry.dispatch('mission_knowledge', arguments))

    def test_native_direct_and_managed_have_no_tool_or_domain_state(self):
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

    def test_native_installer_disabled_enable_disable_and_profile_multiplex(self):
        from hermes_cli import plugins_cmd
        from hermes_cli.plugins import PluginManager, save_plugin_setting
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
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
            '__init__.py', 'plugin.yaml', 'mission.py', 'board_store.py',
            'LICENSE', 'NOTICE.md', 'README.md', 'OPERATIONS.md',
            'skills/adaptive-exploration/SKILL.md',
            'tests/test_mission.py', 'tests/test_native_plugin.py',
            'tests/test_continuation.py', 'tests/Dockerfile',
            'scripts/verify.sh', 'scripts/verify-docker.sh', '.github/workflows/tests.yml',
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
                self.assertEqual(candidate['version'], '0.1.0-alpha.1')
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
        store.pause('shared', actor='operator', reason='New owner decision required')
        for home in homes:
            reply = json.loads(self.registry.dispatch('mission_knowledge', dict(
                action='append', mission='shared', kind='assumption', text='Not yet'), scope=str(home)))
            self.assertFalse(reply['ok'], reply)
        store.resume('shared', actor='operator', reason='Approved remaining window', seconds=60)
        before = store.export_markdown('shared')
        for home, manager in zip(homes, managers):
            token = set_hermes_home_override(home)
            try:
                manager.unload()
                manager.discover_and_load()
                reply = json.loads(self.registry.dispatch('mission_knowledge', dict(
                    action='page', mission='shared'), scope=str(home)))
                self.assertTrue(reply['ok'], reply)
                self.assertEqual(reply['result']['total'], 2)
                plugins_cmd.cmd_disable('hermes-waypoint')
                manager.unload()
                manager.discover_and_load()
                self.assertIsNone(self.registry.get_entry('mission_knowledge', scope=str(home)))
                self.assertIsNone(manager.find_plugin_skill('hermes-waypoint:adaptive-exploration'))
                self.assertFalse(any(p.name in {'kanban.db', 'state.db'} for p in home.rglob('*')))
            finally:
                reset_hermes_home_override(token)
        self.assertEqual(store.export_markdown('shared'), before)
