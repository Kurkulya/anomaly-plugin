import unittest

from board import titles


class SlugTest(unittest.TestCase):
    def test_words_with_single_hyphens_are_a_slug(self):
        self.assertTrue(titles.is_slug('plan-the-week'))

    def test_a_space_is_not_a_slug(self):
        self.assertFalse(titles.is_slug('plan the week'))
