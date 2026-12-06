"""Tests for Claude settings scanning under `hosts/claude/settings_scan.py` and host delegation in `scans.py` (AC-11),
and the console cache source of `scans`: `~/.claude/remote-settings.json` among the settings files, read by deny_rules."""
import ast
import importlib
import json
import tempfile
import unittest
from pathlib import Path

from anomaly_loop import scans
from anomaly_loop.scans import deny_rules, settings_files
from tests.fixtures import write_text

CLEAR_SERVER = 'mcp__ccd_session_mgmt'
CLEAR_TOOL = f'{CLEAR_SERVER}__clear_session'


class ClaudeSettingsScanTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.user_home = self.root / 'user'
        self.repo = self.root / 'repo'
        self.repo.mkdir()

    def test_claude_settings_scan_owns_settings_files_deny_allow_and_clear_rule(self):
        """AC-11: hosts/claude/settings_scan.py owns Claude ~/.claude/settings*.json scanning and clear_rule lookup."""
        settings_scan = importlib.import_module('anomaly_loop.hosts.claude.settings_scan')
        config_dir = self.root / 'claude-cfg'
        write_text(config_dir / 'settings.json', json.dumps({'permissions': {'deny': ['Bash(rm -rf *)']}}))
        files = settings_scan.settings_files({'CLAUDE_CONFIG_DIR': str(config_dir)}, 'linux', self.user_home)
        self.assertIn(config_dir / 'settings.json', files)
        self.assertEqual(settings_scan.deny_rules(files), ['Bash(rm -rf *)'])

        self.assertEqual(settings_scan.clear_rule(self.repo), {'clear_rule': 'missing'})
        write_text(
            self.repo / '.claude' / 'settings.local.json',
            json.dumps({'permissions': {'allow': ['Bash(ls)', CLEAR_TOOL]}}),
        )
        rules = settings_scan.local_allow_rules(self.repo)
        self.assertEqual(rules, ['Bash(ls)', CLEAR_TOOL])
        self.assertTrue(settings_scan.allows_mcp_tool(rules, CLEAR_SERVER, CLEAR_TOOL))
        self.assertFalse(settings_scan.allows_mcp_tool(['mcp__*', '*'], CLEAR_SERVER, CLEAR_TOOL))
        self.assertEqual(settings_scan.clear_rule(self.repo), {})

    def test_deny_rules_ignores_non_list_deny_and_collapses_repeated_stars(self):
        settings_scan = importlib.import_module('anomaly_loop.hosts.claude.settings_scan')
        bad_str = self.root / 'str-deny.json'
        bad_dict = self.root / 'dict-deny.json'
        good = self.root / 'good.json'
        write_text(bad_str, json.dumps({'permissions': {'deny': 'Bash(rm -rf *)'}}))
        write_text(bad_dict, json.dumps({'permissions': {'deny': {'Bash(rm)': True}}}))
        write_text(good, json.dumps({'permissions': {'deny': ['Bash(node *-e*)']}}))
        self.assertEqual(settings_scan.deny_rules([bad_str, bad_dict, good]), ['Bash(node *-e*)'])

        stars = '*' * 40
        self.assertTrue(settings_scan.allows_mcp_tool([f'{CLEAR_SERVER}__{stars}session'], CLEAR_SERVER, CLEAR_TOOL))
        self.assertFalse(settings_scan.allows_mcp_tool([f'{CLEAR_SERVER}__{stars}nope'], CLEAR_SERVER, CLEAR_TOOL))
        regex = settings_scan.deny_regex(f'Bash(node {stars}-e{stars})')
        self.assertIsNotNone(regex)
        self.assertTrue(regex.fullmatch('node --flag -e "x"'))
        self.assertFalse(regex.fullmatch('node ' + 'a' * 100))

    def test_scans_delegates_settings_scanning_through_active_host(self):
        """AC-11: scans.py delegates Claude settings lookup to hosts/claude/settings_scan.py; non-Claude hosts scan none."""
        config_dir = self.root / 'claude-cfg'
        write_text(config_dir / 'settings.json', json.dumps({'permissions': {'deny': ['Bash(rm -rf *)']}}))
        claude_files = scans.settings_files({'CLAUDE_CONFIG_DIR': str(config_dir), 'ANOMALY_HOST': 'claude'},
                                            'linux', self.user_home)
        self.assertIn(config_dir / 'settings.json', claude_files)
        for host in ('antigravity', 'generic'):
            with self.subTest(host=host):
                found = scans.settings_files({'CLAUDE_CONFIG_DIR': str(config_dir), 'ANOMALY_HOST': host},
                                             'linux', self.user_home)
                self.assertEqual(found, [])
        scans_src = Path(scans.__file__).read_text(encoding='utf-8')
        self.assertNotIn('MANAGED_DIRS', scans_src)
        self.assertNotIn('settings.local.json', scans_src)

    def test_scans_has_no_top_level_claude_settings_scan_import_and_forwards_default_host(self):
        """Fix 3: no top-level settings_scan import in scans.py, and _active_scanner forwards default_host."""
        scans_src = Path(scans.__file__).read_text(encoding='utf-8')
        tree = ast.parse(scans_src)
        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom):
                self.assertNotIn('settings_scan', stmt.module or '')
                self.assertNotIn('settings_scan', [alias.name for alias in stmt.names])
            elif isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    self.assertNotIn('settings_scan', alias.name)

        config_dir = self.root / 'claude-cfg'
        write_text(config_dir / 'settings.json', json.dumps({'permissions': {'deny': ['Bash(rm -rf *)']}}))
        env = {'CLAUDE_CONFIG_DIR': str(config_dir)}
        self.assertEqual(scans.settings_files(env, 'linux', self.user_home, default_host='antigravity'), [])
        self.assertEqual(scans.clear_rule(self.repo, environ={}, default_host='antigravity'), {})
        self.assertIn(config_dir / 'settings.json',
                      scans.settings_files({**env, 'ANOMALY_HOST': 'claude'}, 'linux', self.user_home,
                                           default_host='antigravity'))
        self.assertIsNone(scans._active_scanner({}, default_host='codex'))


class ConsoleCacheTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.user = Path(tmp.name)
        self.cache = self.user / '.claude' / 'remote-settings.json'

    def files(self):
        return settings_files({}, 'linux', self.user)

    def test_the_console_cache_is_a_settings_source_and_its_deny_rules_are_read(self):
        self.cache.parent.mkdir()
        self.cache.write_text(json.dumps({'permissions': {'deny': ['Bash(npm test)']}}), encoding='utf-8')
        self.assertIn(self.cache, self.files())
        self.assertIn('Bash(npm test)', deny_rules([self.cache]))
        self.assertIn('Bash(npm test)', deny_rules(self.files()))

    def test_a_missing_console_cache_is_a_source_that_adds_no_rule(self):
        self.assertIn(self.cache, self.files())
        self.assertEqual(deny_rules([self.cache]), [])

    def test_an_unparsable_console_cache_is_a_source_that_adds_no_rule(self):
        self.cache.parent.mkdir()
        self.cache.write_text('{not json', encoding='utf-8')
        self.assertIn(self.cache, self.files())
        self.assertEqual(deny_rules([self.cache]), [])


if __name__ == '__main__':
    unittest.main()
