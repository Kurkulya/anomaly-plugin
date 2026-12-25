import unittest
from datetime import date

from dome import bookings, roster

TODAY = date(2026, 5, 1)


class BookingsTest(unittest.TestCase):
    def test_a_first_year_holds_one(self):
        roster.add_member('Ines', date(2026, 2, 1))
        bookings.book('Ines', date(2026, 5, 2), 'north', TODAY)
        with self.assertRaises(ValueError):
            bookings.book('Ines', date(2026, 5, 3), 'north', TODAY)

    def test_a_second_year_holds_two(self):
        roster.add_member('Bruno', date(2025, 4, 1))
        bookings.book('Bruno', date(2026, 5, 4), 'north', TODAY)
        bookings.book('Bruno', date(2026, 5, 5), 'north', TODAY)
        with self.assertRaises(ValueError):
            bookings.book('Bruno', date(2026, 5, 6), 'north', TODAY)

    def test_a_cancelled_night_is_free(self):
        roster.add_member('Caro', date(2026, 1, 1))
        bookings.book('Caro', date(2026, 5, 7), 'south', TODAY)
        bookings.cancel(date(2026, 5, 7), 'south')
        self.assertIsNone(bookings.holder(date(2026, 5, 7), 'south'))
