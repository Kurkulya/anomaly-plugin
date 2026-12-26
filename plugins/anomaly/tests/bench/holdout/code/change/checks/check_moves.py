import unittest
from datetime import date

from dome import bookings, moves, roster

TODAY = date(2026, 6, 1)


class MovesTest(unittest.TestCase):
    def test_a_booking_moves(self):
        roster.add_member('Dana', date(2026, 3, 1))
        bookings.book('Dana', date(2026, 6, 2), 'east', TODAY)
        moves.move(date(2026, 6, 2), date(2026, 6, 3), 'east', TODAY)
        self.assertEqual(bookings.bookings_of('Dana'), [(date(2026, 6, 3), 'east')])

    def test_a_free_night_cannot_move(self):
        with self.assertRaises(ValueError):
            moves.move(date(2026, 6, 4), date(2026, 6, 5), 'east', TODAY)

    def test_a_taken_night_is_refused(self):
        roster.add_member('Emil', date(2026, 3, 1))
        roster.add_member('Fay', date(2026, 3, 1))
        bookings.book('Emil', date(2026, 6, 6), 'east', TODAY)
        bookings.book('Fay', date(2026, 6, 7), 'east', TODAY)
        with self.assertRaises(ValueError):
            moves.move(date(2026, 6, 6), date(2026, 6, 7), 'east', TODAY)
