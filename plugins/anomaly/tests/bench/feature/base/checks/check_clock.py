import unittest

from ferry import clock


class ClockCheck(unittest.TestCase):
    def test_a_time_written_hh_mm_is_kept(self):
        for text in ('00:00', '09:05', '23:59'):
            self.assertEqual(clock.parse_time(text), text)

    def test_any_other_text_is_refused(self):
        for text in ('9:05', '24:00', '12:60', 'noon', ''):
            with self.assertRaisesRegex(ValueError, 'not a time'):
                clock.parse_time(text)
