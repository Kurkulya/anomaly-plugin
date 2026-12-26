import unittest

from dome import intake, roster


class IntakeTest(unittest.TestCase):
    def test_each_line_adds_a_member(self):
        names = intake.import_members('Gus, 2024-03-01\n\nHana,2025-07-15\n')
        self.assertEqual(names, ['Gus', 'Hana'])
        self.assertEqual(roster.get_member('Hana')['name'], 'Hana')

    def test_a_bad_line_adds_nobody(self):
        with self.assertRaises(ValueError):
            intake.import_members('Ivo,2024-03-01\nJuno\n')
        self.assertIsNone(roster.get_member('Ivo'))

    def test_two_commas_add_nobody(self):
        with self.assertRaises(ValueError):
            intake.import_members('Tea,2024-03-01\nUma,2024-03-01,x\n')
        self.assertIsNone(roster.get_member('Tea'))
