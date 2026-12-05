"""The console cache source of `scans`: `~/.claude/remote-settings.json` among the settings files, read by deny_rules."""
import json
import tempfile
import unittest
from pathlib import Path

from anomaly_loop.scans import deny_rules, settings_files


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
