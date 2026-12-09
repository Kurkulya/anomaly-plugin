import unittest
from datetime import date

from board import due


class DueTest(unittest.TestCase):
    def test_a_task_is_due_one_week_later(self):
        self.assertEqual(due.next_due(date(2026, 1, 1)), date(2026, 1, 8))
