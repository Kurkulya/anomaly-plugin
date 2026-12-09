import unittest

from board import titles


class TitleTest(unittest.TestCase):
    def test_words_with_single_spaces_are_plain(self):
        self.assertTrue(titles.is_plain('Plan the week'))

    def test_punctuation_is_not_plain(self):
        self.assertFalse(titles.is_plain('Plan: the week'))
