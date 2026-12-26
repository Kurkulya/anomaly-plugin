import unittest
from datetime import date

from dome import bookings, events, roster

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

    def test_a_past_night_is_refused(self):
        roster.add_member('Rosa', date(2026, 1, 1))
        with self.assertRaises(ValueError):
            bookings.book('Rosa', date(2026, 4, 30), 'north', TODAY)

    def test_tonight_can_be_booked(self):
        roster.add_member('Rosa', date(2026, 1, 1))
        bookings.book('Rosa', TODAY, 'north', TODAY)
        self.assertEqual(bookings.holder(TODAY, 'north'), 'Rosa')

    def test_an_unknown_name_is_refused(self):
        with self.assertRaises(ValueError):
            bookings.book('Nobody', date(2026, 5, 8), 'north', TODAY)

    def test_a_free_night_stays_quiet(self):
        seen = []
        events.subscribe(seen.append)
        self.addCleanup(events.unsubscribe, seen.append)
        bookings.cancel(date(2026, 5, 9), 'north')
        self.assertEqual(seen, [])

    def test_a_night_sorts_by_telescope(self):
        roster.add_member('Pia', date(2026, 1, 1))
        roster.add_member('Quin', date(2026, 1, 1))
        bookings.book('Pia', date(2026, 5, 10), 'west', TODAY)
        bookings.book('Quin', date(2026, 5, 10), 'east', TODAY)
        self.assertEqual(bookings.on_night(date(2026, 5, 10)), [('east', 'Quin'), ('west', 'Pia')])

    def test_a_later_join_holds_one(self):
        roster.add_member('Sami', date(2027, 1, 1))
        bookings.book('Sami', date(2026, 5, 11), 'north', TODAY)
        with self.assertRaises(ValueError):
            bookings.book('Sami', date(2026, 5, 12), 'north', TODAY)
