import unittest

from board import durations


class DurationTest(unittest.TestCase):
    def test_hours_and_minutes_are_read(self):
        self.assertEqual(durations.parse_minutes('1h30'), 90)

    def test_one_and_a_half_hours_are_read_as_90_minutes(self):
        self.assertEqual(durations.parse_minutes('1h30'), 90)

    def test_minutes_alone_are_read(self):
        self.assertEqual(durations.parse_minutes('45'), 45)

    def test_text_that_is_not_a_duration_is_refused(self):
        with self.assertRaises(ValueError):
            durations.parse_minutes('soon')

    def test_empty_text_is_refused(self):
        with self.assertRaises(ValueError):
            durations.parse_minutes('')

    def test_minutes_past_59_after_hours_are_refused(self):
        with self.assertRaises(ValueError):
            durations.parse_minutes('1h75')

    def test_minutes_are_written_with_two_digits(self):
        self.assertEqual(durations.format_minutes(65), '1h05')
