"""Tests for Claude settings scanning under `hosts/claude/settings_scan.py` and host delegation in `scans.py` (AC-11)."""
import importlib
import json
import tempfile
import unittest
from pathlib import Path

from anomaly_loop import scans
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


if __name__ == '__main__':
    unittest.main()
