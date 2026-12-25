import unittest

from support import run


class LaterSailingsCheck(unittest.TestCase):
    def test_a_sailing_at_the_given_time_stays_and_an_earlier_one_goes(self):
        code, out, _ = run('show', 'Aster Quay', '--after', '12:00')
        self.assertEqual(code, 0)
        self.assertIn('12:00', out)
        self.assertNotIn('08:40', out)
