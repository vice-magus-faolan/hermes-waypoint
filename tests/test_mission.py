"""Public domain-store tests. Synthetic actors are not named-model trials."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from board_store import MAX_TEXT, Refused, Store
from mission import Application

# Separate interpreters share only the explicitly bound knowledge store.
RESERVER = """
import json, os, sys, time
from pathlib import Path
from mission import Application
app = Application(mode='adaptive', store_path=os.environ['ADAPTIVE_STORE'], actor=os.environ['ADAPTIVE_PROFILE'])
print('ready', flush=True)
sys.stdin.readline()
try:
    result = app.handle(dict(action='reserve', mission='regression', intent=sys.argv[1], ttl=1))
    print(json.dumps({'won': True, **result}), flush=True)
except ValueError as error:
    print(json.dumps({'won': False, 'reason': str(error)}), flush=True)
"""


class MissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='adaptive-t_65a7bced-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'mission-knowledge.sqlite3'
        self.store = Store.initialize(self.path)
        self.store.create('regression', actor='operator', origin='synthetic regression',
                          goal='Find cause', acceptance='Disprove one cause; retain evidence')
        self.app = Application(mode='adaptive', store_path=self.path, actor='investigator')

    def add(self, kind, text, **fields):
        return self.app.handle(dict(action='append', mission='regression', kind=kind, text=text, **fields))

    def cli(self, home, *args):
        env = dict(os.environ, ADAPTIVE_STORE=str(self.path), ADAPTIVE_PROFILE=home.name,
                   HERMES_HOME=str(home), PYTHONDONTWRITEBYTECODE='1')
        return subprocess.run([sys.executable, '-B', str(ROOT / 'mission.py'), *args],
                              env=env, capture_output=True, text=True, timeout=10)

    def test_application_batched_detail(self):
        first = self.add('assumption', 'Cache causes failure')
        second = self.add('evidence', 'Failure persists without cache')
        request = dict(action='detail', mission='regression')
        expected = [self.app.handle(dict(request, record_id=record_id))
                    for record_id in (second, first)]
        self.assertEqual(self.app.handle(dict(request, record_ids=[second, first])),
                         {'records': expected})

        home = self.root / 'investigator'
        home.mkdir()
        for fields in (dict(record_id=None, record_ids=[first]),
                       dict(record_id=first, record_ids=None)):
            with self.subTest(fields=fields):
                with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
                    self.app.handle(dict(request, **fields))
                result = self.cli(home, 'adaptive', '--action', 'detail',
                                  '--mission', 'regression', '--payload', json.dumps(fields))
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('mutually exclusive', result.stderr)
                self.assertNotIn(first, result.stderr)
                self.assertEqual(result.stdout, '')

    def test_regression_negative_challenge_and_isolation(self):
        hypothesis = self.add('assumption', 'Cache causes failure')
        intent = self.add('intent', 'Test without cache', native_task='example/t_12345678')
        lease = self.store.reserve('regression', intent, actor='investigator')
        evidence = self.store.finish('regression', intent, actor='investigator', token=lease['token'],
                                     text='Failure persists with cache disabled', polarity='negative')
        challenge = self.add('challenge', 'Cache hypothesis disproven', refs=[hypothesis, evidence])
        fact = self.add('fact', 'Failure independent of cache', refs=[evidence])
        successor = self.add('supersession', 'Investigate parser instead', refs=[hypothesis, challenge])
        self.assertEqual(self.store.detail('regression', challenge)['refs'], [hypothesis, evidence])
        self.assertEqual(self.store.detail('regression', evidence)['polarity'], 'negative')
        self.assertEqual(self.store.detail('regression', successor)['author'], 'investigator')
        self.assertEqual(self.store.detail('regression', intent)['native_task'], 'example/t_12345678')
        self.store.create('foreign', actor='operator', origin='other', goal='other', acceptance='other')
        for action in (lambda: self.store.detail('foreign', evidence),
                       lambda: self.store.append('foreign', actor='other', kind='fact', text='leak', refs=[evidence])):
            with self.assertRaisesRegex(Refused, 'cross-mission'):
                action()
        self.assertEqual(self.store.page('foreign')['total'], 0)
        self.assertEqual(self.store.detail('regression', fact)['refs'], [evidence])

    def test_architecture_comparison_and_fresh_process_two_home_discovery(self):
        one, two = self.root / 'home-a', self.root / 'home-b'
        one.mkdir(); two.mkdir()
        (one / 'sentinel').write_text('profile-a')
        (two / 'sentinel').write_text('profile-b')
        evidence = self.add('evidence', 'Candidate A couples registration to poller; B uses explicit calls')
        self.add('fact', 'Prefer B for opt-in exploration', refs=[evidence])
        for home in (one, two):
            contribution = self.cli(home, 'adaptive', '--action', 'append', '--mission', 'regression',
                                    '--payload', json.dumps({'kind': 'evidence', 'text': f'{home.name} comparison result'}))
            self.assertEqual(contribution.returncode, 0, contribution.stderr)
        for home in (one, two):
            result = self.cli(home, 'adaptive', '--action', 'page', '--mission', 'regression')
            self.assertEqual(result.returncode, 0, result.stderr)
            page = json.loads(result.stdout)
            self.assertEqual(page['total'], 4)
            self.assertEqual(page['records'][0]['id'], evidence)
            self.assertEqual({row['author'] for row in page['records'][2:]}, {'home-a', 'home-b'})
            self.assertEqual(sorted(p.name for p in home.iterdir()), ['sentinel'])
        self.assertEqual((one / 'sentinel').read_text(), 'profile-a')
        self.assertEqual((two / 'sentinel').read_text(), 'profile-b')
        exported = self.cli(two, 'adaptive', '--action', 'export', '--mission', 'regression')
        self.assertEqual(exported.returncode, 0, exported.stderr)
        self.assertIn('Prefer B', exported.stdout)
        self.assertIn(evidence, exported.stdout)

    def test_independently_valid_process_contention_and_abandoned_recovery(self):
        intent = self.add('intent', 'Investigate once')
        processes = []
        for actor in ('actor-a', 'actor-b'):
            env = dict(os.environ, ADAPTIVE_STORE=str(self.path), ADAPTIVE_PROFILE=actor,
                       PYTHONDONTWRITEBYTECODE='1')
            process = subprocess.Popen([sys.executable, '-B', '-c', RESERVER, intent], cwd=ROOT,
                                       env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True)
            processes.append(process)
            self.addCleanup(lambda p=process: p.kill() if p.poll() is None else None)
        for process in processes:
            self.assertEqual(process.stdout.readline().strip(), 'ready')
        for process in processes:
            process.stdin.write('go\n'); process.stdin.flush()
        outcomes = []
        for process in processes:
            output, error = process.communicate(timeout=10)
            self.assertEqual(process.returncode, 0, error)
            outcomes.append(json.loads(output))
        self.assertEqual(sum(row['won'] for row in outcomes), 1)
        self.assertEqual([row['reason'] for row in outcomes if not row['won']], ['already reserved'])
        winner = next(row for row in outcomes if row['won'])
        # Winner has exited without filing: expiry, including same-holder expiry,
        # must reject its old token before and after a new holder recovers.
        time.sleep(max(0, winner['expires'] - time.time()) + 0.03)
        with self.assertRaisesRegex(Refused, 'stale'):
            self.store.finish('regression', intent, actor=winner['author'], token=winner['token'], text='late')
        recovered = self.store.reserve('regression', intent, actor='recoverer')
        with self.assertRaisesRegex(Refused, 'stale'):
            self.store.finish('regression', intent, actor=winner['author'], token=winner['token'], text='late')
        record = self.store.finish('regression', intent, actor='recoverer', token=recovered['token'],
                                   text='Recovered investigation', polarity='positive')
        self.assertEqual(self.store.detail('regression', record)['author'], 'recoverer')
        export = self.store.export_markdown('regression')
        self.assertIn('expired', export)
        self.assertIn('filed', export)
        self.assertEqual(self.store.status('regression')['reservations'], 2)
        # Both actors were otherwise eligible; the loser can reserve another intent.
        other = self.add('intent', 'Independent valid investigation')
        loser = next(actor for actor in ('actor-a', 'actor-b') if actor != winner['author'])
        self.assertEqual(self.store.reserve('regression', other, actor=loser)['author'], loser)

    def test_validation_atomicity_and_operator_binding(self):
        for fields in (dict(kind='fact', text='unsupported'),
                       dict(kind='evidence', text='x', refs=['r_' + '0' * 32]),
                       dict(kind='evidence', text='x', native_task='example/t_12345678'),
                       dict(kind='hint', text='pretend operator'),
                       dict(kind='evidence', text='x', refs=[[]]),
                       dict(kind='evidence', text='\x00'),
                       dict(kind='intent', text='x', native_task='bad')):
            with self.assertRaises(Refused):
                self.app.handle(dict(action='append', mission='regression', **fields))
        self.assertEqual(self.store.status('regression')['steps_used'], 0)
        for params in ([], dict(action='status', mission='regression', actor='operator'),
                       dict(action='status', mission='regression', store_path='elsewhere')):
            with self.assertRaises(ValueError):
                self.app.handle(params)
        self.store.append('regression', actor='operator', kind='hint', text='Check parser')
        # Unknown/native SQLite is never adopted or overwritten.
        with self.assertRaises(FileExistsError):
            Store.initialize(self.path)
        with self.assertRaises(Refused):
            Store(self.root / 'kanban.db')
        self.assertFalse((self.root / 'kanban.db').exists())

    def test_bounds_complete_export_and_consistent_backup(self):
        text = 'é' * MAX_TEXT
        evidence = self.add('evidence', text)
        with self.assertRaises(Refused):
            self.add('evidence', text + 'é')
        for number in range(22):
            self.add('assumption', f'Alternative {number}')
        page = self.store.page('regression', limit=20)
        self.assertEqual((page['total'], page['returned'], page['omitted'], page['next_offset']), (23, 20, 3, 20))
        self.assertEqual(page['records'][0]['text_omitted_chars'], 1840)
        following = self.store.page('regression', offset=20, limit=20)
        self.assertEqual((following['returned'], following['next_offset']), (3, None))
        self.assertEqual(self.store.detail('regression', evidence)['text'], text)
        self.assertEqual(self.store.page('regression', kind='evidence')['total'], 1)
        export = self.store.export_markdown('regression')
        self.assertIn(text, export)
        self.assertIn('Alternative 21', export)
        destination = self.root / 'backup'
        self.store.backup(destination)
        restored = self.root / 'restore'
        restored.mkdir()
        (restored / 'mission-knowledge.sqlite3').write_bytes(destination.read_bytes())
        self.assertEqual(Store(restored / 'mission-knowledge.sqlite3').export_markdown('regression'), export)
        with self.assertRaises(FileExistsError):
            self.store.backup(destination)

    def test_finite_steps_time_and_cancellation_preserve_history(self):
        self.store.create('small', actor='operator', origin='x', goal='x', acceptance='x', steps=1)
        record = self.store.append('small', actor='actor-a', kind='assumption', text='Unresolved')
        with self.assertRaisesRegex(Refused, 'step budget'):
            self.store.append('small', actor='actor-a', kind='assumption', text='Again')
        self.store.cancel('small', actor='operator', reason='Stop at cap')
        self.assertEqual(self.store.detail('small', record)['text'], 'Unresolved')
        intent = self.add('intent', 'Pending')
        lease = self.store.reserve('regression', intent, actor='actor-a')
        with self.assertRaises(Refused):
            self.store.cancel('regression', actor='actor-a', reason='Not owner')
        self.store.cancel('regression', actor='operator', reason='Human stop')
        with self.assertRaisesRegex(Refused, 'cancelled'):
            self.store.finish('regression', intent, actor='actor-a', token=lease['token'], text='late')
        self.assertIn('cancelled', self.store.export_markdown('regression'))
        with patch('board_store.time.time', return_value=1000):
            self.store.create('timed', actor='operator', origin='x', goal='x', acceptance='x', seconds=1)
        with patch('board_store.time.time', return_value=1001):
            with self.assertRaisesRegex(Refused, 'time budget'):
                self.store.append('timed', actor='actor-a', kind='assumption', text='late')
        self.assertEqual(self.store.page('timed')['total'], 0)

    def changes(self, **fields):
        return self.app.handle(dict(action='changes', mission='regression', **fields))

    def test_changes_first_use_empty_delta_and_empty_mission(self):
        empty = self.changes()
        self.assertEqual((empty['checkpoint'], empty['changes'], empty['remaining']), ('start', [], 0))
        first = self.add('evidence', 'First finding')
        # A checkpoint from an empty mission must not skip what came next.
        caught_up = self.changes(since=empty['checkpoint'])
        self.assertEqual([item['id'] for item in caught_up['changes']], [first])
        self.assertEqual(caught_up['checkpoint'], first)

        latest = self.add('assumption', 'Second record')
        before = self.path.read_bytes()
        baseline = self.changes()
        self.assertEqual((baseline['checkpoint'], baseline['changes'], baseline['recorded']), (latest, [], 2))
        self.assertIn('not listed', baseline['notice'])
        for _ in range(2):  # Reading is not a receipt and does not move anything.
            delta = self.changes(since=latest)
            self.assertEqual((delta['checkpoint'], delta['changes'], delta['remaining']), (latest, [], 0))
        self.assertEqual(self.path.read_bytes(), before)

    def test_changes_rejects_invalid_and_foreign_checkpoints(self):
        self.add('evidence', 'Local finding')
        self.store.create('foreign', actor='operator', origin='other', goal='other', acceptance='other')
        foreign = self.store.append('foreign', actor='other', kind='evidence', text='Foreign finding')
        messages = set()
        for since in ('', 'START', 'r_short', 'r_' + '0' * 32, foreign, 0, [], {}, 1_800_000_000.0):
            with self.subTest(since=since), self.assertRaises(Refused) as refused:
                self.changes(since=since)
            messages.add(str(refused.exception))
        # A foreign ID gets the same answer as one that exists nowhere.
        self.assertEqual(len(messages), 1, messages)
        for limit in (0, 21, True, '5'):
            with self.subTest(limit=limit), self.assertRaisesRegex(Refused, 'limit'):
                self.changes(since='start', limit=limit)
        with self.assertRaisesRegex(ValueError, 'unknown request fields'):
            self.changes(offset=1)

    def test_changes_pagination_with_interleaved_appends(self):
        self.add('evidence', 'Already read')
        checkpoint = self.changes()['checkpoint']
        # Equal timestamps cannot affect a cursor that follows append order.
        with patch('board_store.time.time', return_value=time.time()):
            expected = [self.add('assumption', f'Record {number}') for number in range(5)]
            seen, remaining = [], []
            while True:
                page = self.changes(since=checkpoint, limit=2)
                seen += [item['id'] for item in page['changes']]
                remaining.append(page['remaining'])
                checkpoint = page['checkpoint']
                if len(expected) < 8:
                    expected.append(self.add('assumption', f'Interleaved {len(expected)}'))
                elif not page['remaining']:
                    break
        self.assertEqual(seen, expected)
        self.assertEqual(remaining, [3, 2, 1, 0])

    def test_changes_shows_corrections_to_older_claims_and_current_leads(self):
        claim = self.add('assumption', 'Cache causes the failure')
        old_lead = self.add('intent', 'Compare parser versions')
        checkpoint = self.changes()['checkpoint']

        failed = self.add('evidence', 'Disabling the cache did not help. ' + 'x' * 200, polarity='negative')
        challenge = self.add('challenge', 'Cache claim looks wrong', refs=[claim, failed])
        successor = self.add('supersession', 'Look at the parser instead', refs=[claim])
        doubt = self.add('evidence', 'The cache was only partly disabled')
        rebuttal = self.add('challenge', 'The test did not isolate the cache', refs=[challenge, doubt])
        new_lead = self.add('intent', 'Bisect the parser')
        self.store.reserve('regression', new_lead, actor='investigator')
        status, before = self.store.status('regression'), self.path.read_bytes()

        delta = self.changes(since=checkpoint)
        items = {item['id']: item for item in delta['changes']}
        self.assertEqual(list(items), [failed, challenge, successor, doubt, rebuttal, new_lead])
        self.assertEqual((items[failed]['polarity'], items[failed]['text_omitted_chars']), ('negative', 74))
        self.assertIn('method actually tested', items[failed]['reason'])
        self.assertEqual(items[challenge]['refs'], [dict(id=claim, kind='assumption', before_checkpoint=True),
                                                    dict(id=failed, kind='evidence', before_checkpoint=False)])
        self.assertEqual(items[successor]['refs'], [dict(id=claim, kind='assumption', before_checkpoint=True)])
        self.assertIn('not a verdict', items[challenge]['reason'])
        self.assertEqual(items[challenge]['correction_links']['links'], [dict(id=rebuttal, kind='challenge')])
        self.assertEqual(self.store.detail('regression', items[challenge]['refs'][0]['id'])['text'],
                         'Cache causes the failure')
        # Readiness is current state, not something that happened since the checkpoint.
        self.assertNotIn('readiness', items[new_lead])
        leads = delta['current_leads']
        self.assertEqual([lead['id'] for lead in leads['items']], [old_lead, new_lead])
        self.assertEqual([lead['readiness']['state'] for lead in leads['items']], ['available', 'held'])
        # An older lead stays discoverable after everything has been read.
        self.assertEqual(self.changes(since=delta['checkpoint'])['current_leads']['items'][0]['id'], old_lead)
        self.assertEqual((self.store.status('regression'), self.path.read_bytes()), (status, before))

    def test_changes_bounds_current_leads_and_stays_readable_when_stopped(self):
        tried = self.add('intent', 'Already investigated')
        self.add('evidence', 'Result', refs=[tried])
        untried = [self.add('intent', f'Lead {number}') for number in range(6)]
        self.store.pause('regression', actor='operator', reason='Review')
        home = self.root / 'returning-reader'
        home.mkdir()
        result = self.cli(home, 'adaptive', '--action', 'changes', '--mission', 'regression',
                          '--payload', json.dumps(dict(since='start', limit=1)))
        self.assertEqual(result.returncode, 0, result.stderr)
        delta = json.loads(result.stdout)
        self.assertEqual(([item['id'] for item in delta['changes']], delta['remaining']), ([tried], 7))
        leads = delta['current_leads']
        self.assertEqual([lead['id'] for lead in leads['items']], untried[:5])  # Untried leads come first.
        self.assertEqual((leads['total'], leads['omitted'], leads['reason']), (7, 2, 'mission paused'))
        self.assertEqual({lead['readiness']['state'] for lead in leads['items']}, {'unavailable'})

    def test_direct_managed_no_state_or_registered_schema(self):
        for mode in ('direct', 'managed'):
            home = self.root / mode
            home.mkdir()
            result = self.cli(home, mode)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list(home.iterdir()), [])
            with self.assertRaises(ValueError):
                Application(mode=mode).handle(dict(action='status', mission='regression'))
        # Synthetic PluginContext-shaped collector tests adapter logic only.
        spec = importlib.util.spec_from_file_location('adaptive_test_plugin', ROOT / '__init__.py',
                                                     submodule_search_locations=[str(ROOT)])
        assert spec is not None and spec.loader is not None
        plugin = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = plugin
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(plugin)
        class Context:
            plugin_id = 'hermes-waypoint'

            def __init__(self):
                self.tools = []
                self.binding = {}
            def get_config(self, key, default=None): return self.binding if key == 'binding' else default
            def register_cli_command(self, **command): pass
            def register_tool(self, **tool): self.tools.append(tool)
            def register_skill(self, *args, **kwargs): pass
        ctx = Context()
        plugin.register(ctx)
        self.assertEqual(ctx.tools, [])
        ctx.binding = dict(mode='adaptive', store=str(self.path), actor='bound-actor')
        plugin.register(ctx)
        self.assertEqual(len(ctx.tools), 1)
        tool = ctx.tools[0]
        reply = json.loads(tool['handler'](dict(action='append', mission='regression',
                                               kind='assumption', text='Explicit only')))
        self.assertTrue(reply['ok'])
        self.assertEqual(self.store.detail('regression', reply['result'])['author'], 'bound-actor')
        denied = json.loads(tool['handler'](dict(action='status', mission='regression', actor='operator')))
        self.assertFalse(denied['ok'])

        # Registration succeeded, but the serving runtime lacks a diagnostic helper.
        before = self.path.read_bytes()
        for module in ('hermes_cli.config_backend', 'agent.safe_worker_policy'):
            with self.subTest(missing=module), patch.dict(sys.modules, {module: None}):
                reply = json.loads(tool['handler'](dict(action='check', mission='regression')))
                self.assertEqual(reply, dict(ok=True, result=dict(state='binding unverified')))
                self.assertEqual(self.path.read_bytes(), before)
