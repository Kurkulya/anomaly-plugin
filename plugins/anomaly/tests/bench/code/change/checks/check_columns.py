import unittest

from board import columns


class ColumnsTest(unittest.TestCase):
    def test_a_column_anchor_is_built_from_its_position(self):
        self.assertEqual(columns.slug(3), 'col-3')
