import unittest

from board import estimates


class EstimateTest(unittest.TestCase):
    def test_a_quarter_is_added_to_the_estimate(self):
        self.assertEqual(estimates.padded(80), 100)

    def test_the_time_left_is_the_estimate_less_the_time_spent(self):
        self.assertEqual(estimates.remaining(60, 45), 15)

    def test_the_time_left_is_never_below_zero(self):
        self.assertEqual(estimates.remaining(30, 45), 0)
