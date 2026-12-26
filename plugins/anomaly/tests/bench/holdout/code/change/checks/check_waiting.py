import unittest
from datetime import date

from dome import waiting

NIGHT = date(2026, 9, 1)


class WaitingTest(unittest.TestCase):
    def test_a_name_waits_once_in_order(self):
        for name in ('Lia', 'Max', 'Lia'):
            waiting.join(NIGHT, 'north', name)
        self.assertEqual(waiting.waiting(NIGHT, 'north'), ['Lia', 'Max'])

    def test_a_name_leaves_every_list(self):
        waiting.join(NIGHT, 'south', 'Noa')
        waiting.join(NIGHT, 'east', 'Noa')
        waiting.join(NIGHT, 'east', 'Ola')
        waiting.withdraw('Noa')
        self.assertEqual(waiting.waiting(NIGHT, 'south'), [])
        self.assertEqual(waiting.waiting(NIGHT, 'east'), ['Ola'])
