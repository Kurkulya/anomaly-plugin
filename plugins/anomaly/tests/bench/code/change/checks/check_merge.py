import unittest

from board import merge


class MergeTest(unittest.TestCase):
    def test_a_label_on_both_tasks_is_listed_once(self):
        self.assertEqual(merge.merged_labels(['Urgent', 'Docs'], ['urgent', 'Ops']), ['Urgent', 'Docs', 'Ops'])
