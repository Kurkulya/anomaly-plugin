import unittest

from support import run


class DestinationCheck(unittest.TestCase):
    def test_to_keeps_only_the_departures_to_that_stop(self):
        self.assertEqual(run('show', 'Aster Quay', '--to', 'Birch Point'),
                         (0, 'Departures from Aster Quay\n'
                             '07:10  Birch Point   25 min\n'
                             '12:00  Birch Point   25 min\n', ''))
