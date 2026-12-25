import unittest

from ferry import cli


class CrossingTextCheck(unittest.TestCase):
    def test_a_short_crossing_is_written_in_minutes(self):
        self.assertEqual(cli.crossing_text(25), '25 min')

    def test_a_long_crossing_is_written_in_hours_and_two_digit_minutes(self):
        self.assertEqual(cli.crossing_text(75), '1 h 15 min')
        self.assertEqual(cli.crossing_text(125), '2 h 05 min')
