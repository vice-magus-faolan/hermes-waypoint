"""Opt-in integration with an installed, bootstrapped, unmodified Hermes.

Run through `hermes --run-module unittest discover -s tests -v` with
WAYPOINT_NATIVE_TEST=1. No context-shaped doubles or core monkeypatches.
"""
import json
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
        (self.home / 'config.yaml').write_text(
            'plugins:\n  enabled: [hermes-waypoint]\n', encoding='utf-8')
        self.path = self.root / 'mission-knowledge.sqlite3'
        token = set_hermes_home_override(self.home)
        self.addCleanup(reset_hermes_home_override, token)
        self.manager = PluginManager(scope_key=str(self.home))
        self.addCleanup(self.manager.unload)

    def discover(self, mode):
        with patch.dict(os.environ, {
            'ADAPTIVE_MODE': mode, 'ADAPTIVE_STORE': str(self.path),
            'ADAPTIVE_PROFILE': 'bound-investigator',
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
            reply = self.call(action='append', mission='native-regression', kind='evidence',
                              text='Failure persists without cache', polarity='negative')
            self.assertTrue(reply['ok'], reply)
            record_id = reply['result']
            denied = self.call(action='append', mission='native-regression', kind='hint',
                               text='Not the operator')
            self.assertFalse(denied['ok'], denied)
        detail = self.call(action='detail', mission='native-regression', record_id=record_id)
        self.assertTrue(detail['ok'], detail)
        self.assertEqual(detail['result']['author'], 'bound-investigator')
        self.assertEqual(detail['result']['polarity'], 'negative')
        foreign = self.call(action='detail', mission='other-mission', record_id=record_id)
        self.assertFalse(foreign['ok'], foreign)
        self.assertEqual(self.call(action='status', mission='native-regression')['result']['steps_used'], 1)
        self.assertEqual(self.call(action='page', mission='other-mission')['result']['total'], 0)
        self.assertFalse((self.root / 'unused').exists())

        self.manager.unload()
        self.assertIsNone(self.registry.get_entry('mission_knowledge'))
        self.discover('adaptive')
        page = self.call(action='page', mission='native-regression')
        self.assertTrue(page['ok'], page)
        self.assertEqual(page['result']['total'], 1)
        self.assertEqual(page['result']['records'][0]['id'], record_id)
        # Native discovery is not permission to initialize a native task/session DB.
        self.assertFalse(any(p.name in {'kanban.db', 'state.db'} for p in self.home.rglob('*')))
