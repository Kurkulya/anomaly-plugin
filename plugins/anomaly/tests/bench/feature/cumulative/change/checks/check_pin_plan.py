"""Characterization check: what `kiln plan` prints for a list."""
import tempfile
import unittest
from pathlib import Path

from support import run


class PlanOutputCheck(unittest.TestCase):
    def test_the_printed_plan_of_a_list(self):
        with tempfile.TemporaryDirectory() as folder:
            pieces = Path(folder) / 'pieces.txt'
            pieces.write_text('vase,1240,15\nmug,1000,20\n\ncup,1000,30\n', encoding='utf-8')
            self.assertEqual(run('plan', str(pieces)),
                             (0, '1000 C, hold 30 min: mug, cup\n1240 C, hold 15 min: vase\n', ''))
