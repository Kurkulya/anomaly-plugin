import tempfile
import unittest
from datetime import date

from dome import notes


class NotesTest(unittest.TestCase):
    def test_notes_are_kept_in_order(self):
        with tempfile.TemporaryDirectory() as folder:
            notes.add_note(folder, date(2026, 8, 1), 'clear sky')
            notes.add_note(folder, date(2026, 8, 1), 'dew on\nthe lens')
            self.assertEqual(notes.read_notes(folder, date(2026, 8, 1)), ['clear sky', 'dew on the lens'])

    def test_a_quiet_night_has_no_notes(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(notes.read_notes(folder, date(2026, 8, 2)), [])

    def test_a_blank_note_is_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            notes.add_note(folder, date(2026, 8, 3), ' \n ')
            self.assertEqual(notes.read_notes(folder, date(2026, 8, 3)), [''])
