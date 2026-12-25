"""Characterization check: the printed line of a firing."""
import unittest
from unittest import mock

from kiln import plan
from support import run


class FiringLineCheck(unittest.TestCase):
    def test_a_firing_is_printed_on_one_line(self):
        with mock.patch.object(plan, 'firings', return_value=[(1000, 30, ['bowl', 'cup'])]):
            self.assertEqual(run('plan', 'pieces.txt'), (0, '1000 C, hold 30 min: bowl, cup\n', ''))
