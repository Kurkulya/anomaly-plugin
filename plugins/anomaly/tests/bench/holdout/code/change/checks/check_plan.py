import tempfile
import unittest
from pathlib import Path

from dome import plan


class PlanTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, 'targets.txt')
        self.path.write_text('M42;Orion;4.0\nM31;Andromeda;3.4\n', encoding='utf-8')

    def test_the_brightest_comes_first(self):
        codes = [target['code'] for target in plan.observing_plan(self.path, ['M42', 'M31'])]
        self.assertEqual(codes, ['M31', 'M42'])

    def test_an_unknown_code_is_refused(self):
        with self.assertRaises(ValueError):
            plan.observing_plan(self.path, ['M1'])
