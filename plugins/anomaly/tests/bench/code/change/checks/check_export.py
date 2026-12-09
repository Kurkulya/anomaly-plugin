import os
import tempfile
import unittest

from board import export


class ExportTest(unittest.TestCase):
    def write(self, text):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, 'tasks.csv')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)
        return path

    def test_the_titles_of_an_export_are_read(self):
        self.assertEqual(export.read_titles(self.write('id,title\n1,Plan\n2,Ship\n')), ['Plan', 'Ship'])

    def test_a_file_that_is_not_an_export_is_refused(self):
        with self.assertRaises(ValueError):
            export.read_titles(self.write('name,owner\n'))

    def test_a_line_without_a_comma_is_skipped(self):
        self.assertEqual(export.read_titles(self.write('id,title\n1,Plan\nnote\n')), ['Plan'])
