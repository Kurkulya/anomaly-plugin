import unittest

from board import labels


class SlugTest(unittest.TestCase):
    def test_spaces_and_case_are_folded_into_dashes(self):
        self.assertEqual(labels.slug('  Needs   Review '), 'needs-review')


class ClipTest(unittest.TestCase):
    def test_a_short_label_is_kept(self):
        self.assertEqual(labels.clip('abc', 5), 'abc')

    def test_a_long_label_is_cut_with_three_dots(self):
        self.assertEqual(labels.clip('abcdefgh', 6), 'abc...')
