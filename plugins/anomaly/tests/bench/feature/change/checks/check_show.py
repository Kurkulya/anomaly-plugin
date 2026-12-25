import unittest

from support import run

HEADER = 'Departures from Birch Point\n'
MORNING = '07:50  Aster Quay    25 min\n'
LATE_MORNING = '09:30  Gull Island   1 h 15 min\n'
EVENING = '18:00  Aster Quay    25 min\n'


class ShowCheck(unittest.TestCase):
    def test_departures_are_listed_earliest_first_under_the_stop_name(self):
        self.assertEqual(run('show', 'Birch Point'), (0, HEADER + MORNING + LATE_MORNING + EVENING, ''))

    def test_from_keeps_a_sailing_at_that_time_and_later_ones(self):
        self.assertEqual(run('show', 'Birch Point', '--from', '09:30'), (0, HEADER + LATE_MORNING + EVENING, ''))

    def test_from_and_to_together_keep_only_what_both_allow(self):
        self.assertEqual(run('show', 'Birch Point', '--from', '09:30', '--to', 'Aster Quay'), (0, HEADER + EVENING, ''))

    def test_the_stop_name_is_printed_when_no_departure_follows(self):
        self.assertEqual(run('show', 'Birch Point', '--from', '23:00'), (0, HEADER, ''))

    def test_reverse_lists_the_latest_departure_first(self):
        self.assertEqual(run('show', 'Birch Point', '--reverse'), (0, HEADER + EVENING + LATE_MORNING + MORNING, ''))

    def test_a_time_that_cannot_be_read_is_refused(self):
        self.assertEqual(run('show', 'Birch Point', '--from', 'noon'), (2, '', 'ferry: not a time: noon\n'))

    def test_an_unknown_stop_is_refused(self):
        self.assertEqual(run('show', 'Elm Pier'), (2, '', 'ferry: no stop named Elm Pier\n'))
