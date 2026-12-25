import unittest

from support import run


class ShowCheck(unittest.TestCase):
    def test_departures_are_listed_earliest_first(self):
        self.assertEqual(run('show', 'Birch Point'),
                         (0, '07:50  Aster Quay\n09:30  Gull Island\n18:00  Aster Quay\n', ''))

    def test_an_unknown_stop_is_refused(self):
        self.assertEqual(run('show', 'Elm Pier'), (2, '', 'ferry: no stop named Elm Pier\n'))
