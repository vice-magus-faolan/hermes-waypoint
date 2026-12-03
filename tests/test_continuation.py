"""Operator lifecycle regressions through the public store and CLI."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from board_store import APPLICATION_ID, Refused, Store
from mission import Application


class ContinuationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='waypoint-continuation-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / 'mission-knowledge.sqlite3'
        self.store = Store.initialize(self.path)
        self.store.create('case', actor='owner', origin='Original approved goal',
                          goal='Find cause', acceptance='Retain negative evidence', steps=5)

    def append(self, kind, text):
        return self.store.append('case', actor='peer', kind=kind, text=text)

    def snapshot(self):
        with sqlite3.connect(self.path) as db:
            return {table: db.execute(f'SELECT * FROM {table} ORDER BY rowid').fetchall()
                    for table in ('missions', 'records', 'reservations', 'grants')}

    def cli(self, action, payload):
        return subprocess.run([sys.executable, '-B', str(ROOT / 'mission.py'), 'adaptive',
                               '--action', action, '--mission', 'case', '--payload', payload],
                              env=dict(os.environ, ADAPTIVE_STORE=str(self.path), ADAPTIVE_PROFILE='owner'),
                              capture_output=True, text=True, timeout=10)

    def test_pause_cli_resume_restart_preserves_history_and_fences_token(self):
        evidence = self.store.append('case', actor='peer', kind='evidence',
                                     text='Cache excluded', polarity='negative')
        intent = self.append('intent', 'Test parser')
        lease = self.store.reserve('case', intent, actor='peer')
        initial = self.snapshot()
        result = self.cli('pause', '{"reason":"Wait for legitimate new window"}')
        self.assertEqual(result.returncode, 0, result.stderr)
        with self.assertRaisesRegex(Refused, 'paused'):
            self.append('assumption', 'Not allowed yet')
        self.assertEqual(self.store.detail('case', evidence)['polarity'], 'negative')
        self.assertIn('paused', self.store.export_markdown('case'))
        result = self.cli('resume', '{"reason":"Owner approved remaining work","seconds":60,"additional_steps":2}')
        self.assertEqual(result.returncode, 0, result.stderr)
        restarted = Store(self.path)
        state = restarted.status('case')
        self.assertEqual((state['steps_used'], state['step_budget'], state['grants']), (3, 7, 2))
        after = self.snapshot()
        self.assertEqual(after['records'], initial['records'])
        self.assertEqual(after['grants'][:1], initial['grants'])
        self.assertEqual(after['reservations'][0][:6], initial['reservations'][0][:6])
        self.assertEqual(after['reservations'][0][-1], 'paused')
        self.assertEqual(state['origin'], 'Original approved goal')
        with self.assertRaisesRegex(Refused, 'stale'):
            restarted.finish('case', intent, actor='peer', token=lease['token'], text='Late')
        recovered = restarted.reserve('case', intent, actor='peer')
        restarted.finish('case', intent, actor='peer', token=recovered['token'], text='New permitted result')
        self.assertEqual(restarted.status('case')['steps_used'], 5)
        self.assertIn('Owner approved remaining work', restarted.export_markdown('case'))

    def test_refused_grants_have_no_logical_effect_and_model_cannot_resume(self):
        self.append('assumption', 'Retained')
        self.store.pause('case', actor='owner', reason='Wait')
        before = self.snapshot()
        for fields in (dict(actor='peer', reason='Pretend', seconds=60),
                       dict(actor='owner', reason='', seconds=60),
                       dict(actor='owner', reason='Invalid', seconds=0),
                       dict(actor='owner', reason='Invalid', seconds=3601),
                       dict(actor='owner', reason='Invalid', seconds=True),
                       dict(actor='owner', reason='Invalid', seconds=60, additional_steps=-1),
                       dict(actor='owner', reason='Too much', seconds=60, additional_steps=128)):
            with self.subTest(fields=fields), self.assertRaises(Refused):
                self.store.resume('case', **fields)
            self.assertEqual(self.snapshot(), before)
        app = Application(mode='adaptive', store_path=self.path, actor='owner')
        for action in ('resume', 'pause', 'create', 'cancel', 'backup'):
            with self.assertRaisesRegex(ValueError, 'unsupported action'):
                app.handle(dict(action=action, mission='case'))
        self.assertEqual(self.snapshot(), before)
        self.store.cancel('case', actor='owner', reason='Final stop')
        cancelled = self.snapshot()
        with self.assertRaisesRegex(Refused, 'cancelled'):
            self.store.resume('case', actor='owner', reason='Cannot revive', seconds=60)
        self.assertEqual(self.snapshot(), cancelled)

    def test_expired_window_reads_and_resume_with_remaining_or_new_steps(self):
        self.store.create('timed', actor='owner', origin='Original', goal='x', acceptance='x',
                          steps=2, seconds=1)
        intent = self.store.append('timed', actor='peer', kind='intent', text='Observe')
        lease = self.store.reserve('timed', intent, actor='peer')
        deadline = self.store.status('timed')['deadline']
        with patch('board_store.time.time', return_value=deadline):
            self.assertTrue(self.store.status('timed')['time_expired'])
            self.assertEqual(self.store.page('timed')['total'], 1)
            self.assertIn('Original', self.store.export_markdown('timed'))
            before = self.snapshot()
            with self.assertRaisesRegex(Refused, 'remaining steps'):
                self.store.resume('timed', actor='owner', reason='No allowance', seconds=60)
            self.assertEqual(self.snapshot(), before)
            self.store.resume('timed', actor='owner', reason='Two further mutations', seconds=60,
                              additional_steps=2)
            with self.assertRaisesRegex(Refused, 'stale'):
                self.store.finish('timed', intent, actor='peer', token=lease['token'], text='Late')
        self.assertEqual(self.store.status('timed')['steps_used'], 2)
        self.assertIn('expired', self.store.export_markdown('timed'))
        self.store.pause('timed', actor='owner', reason='Suspend again')
        self.store.resume('timed', actor='owner', reason='Remaining allowance only', seconds=30)
        self.assertEqual(self.store.status('timed')['step_budget'], 4)
        with self.assertRaisesRegex(Refused, 'still active'):
            self.store.resume('timed', actor='owner', reason='No silent extension', seconds=60)

    def test_foreign_and_legacy_databases_rejected_without_adoption(self):
        for version, application, message in ((0, 0, 'not a mission'),
                                               (0, APPLICATION_ID, 'unsupported store version')):
            directory = self.root / str(application)
            directory.mkdir()
            path = directory / 'mission-knowledge.sqlite3'
            with sqlite3.connect(path) as db:
                db.execute(f'PRAGMA application_id={application}')
                db.execute(f'PRAGMA user_version={version}')
                db.execute('CREATE TABLE sentinel(value)')
                db.execute("INSERT INTO sentinel VALUES('preserve')")
            before = path.read_bytes()
            for operation in (lambda: Store(path).status('case'),
                              lambda: Store(path).resume('case', actor='owner', reason='No', seconds=10)):
                with self.assertRaisesRegex(Refused, message):
                    operation()
                self.assertEqual(path.read_bytes(), before)
