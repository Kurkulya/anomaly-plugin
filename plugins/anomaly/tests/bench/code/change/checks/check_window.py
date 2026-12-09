import unittest

from board import window


class WindowTest(unittest.TestCase):
    def test_a_page_past_the_end_is_empty(self):
        self.assertEqual(window.page_of([1, 2, 3], 5, 4), [])

    def test_a_partly_filled_page_counts_as_a_page(self):
        self.assertEqual(window.page_count(10, 4), 3)

    def test_an_exact_fit_adds_no_page(self):
        self.assertEqual(window.page_count(8, 4), 2)
