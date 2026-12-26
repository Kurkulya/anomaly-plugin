import unittest
from datetime import date

from dome import bookings, roster, sheet


class SheetTest(unittest.TestCase):
    def test_a_sheet_lists_each_booking(self):
        roster.add_member('Kai', date(2026, 3, 1))
        bookings.book('Kai', date(2026, 7, 2), 'west', date(2026, 7, 1))
        self.assertEqual(sheet.render_night(date(2026, 7, 2)),
                         'Night of 2026-07-02\n  west: Kai\nClose the roof when you leave.')
