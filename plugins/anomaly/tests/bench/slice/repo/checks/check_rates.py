import unittest

from src import rates


class RatesCheck(unittest.TestCase):
    def test_fee_is_the_rate_of_the_amount(self):
        self.assertEqual(rates.fee(50), 5.0)


if __name__ == '__main__':
    unittest.main()
