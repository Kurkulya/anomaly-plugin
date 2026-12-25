import tempfile
import unittest
from pathlib import Path

from support import run

PLAN = '1240\t0.5\tvase\n1000\t2\tbowl, cup\n'


class TimeCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.plan = Path(folder.name) / 'plan.txt'

    def test_each_firing_has_its_hours_in_the_order_of_the_plan(self):
        self.plan.write_text(PLAN, encoding='utf-8')
        self.assertEqual(run('time', str(self.plan)), (0, 'Firing 1: 12.9 h\nFiring 2: 12.0 h\n', ''))

    def test_a_line_that_is_not_a_firing_is_refused_with_its_number(self):
        self.plan.write_text('1000\t2\tcup\n1240\thot\tvase\n', encoding='utf-8')
        self.assertEqual(run('time', str(self.plan)),
                         (2, '', 'kiln: line 2 is not a firing: 1240\thot\tvase\n'))

    def test_a_missing_plan_is_refused(self):
        code, out, err = run('time', str(self.plan))
        self.assertEqual((code, out), (2, ''))
        self.assertTrue(err.startswith('kiln: '), err)
