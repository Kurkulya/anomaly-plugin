import unittest

from board import grouping


class GroupingTest(unittest.TestCase):
    def test_minutes_are_added_per_person_and_a_task_nobody_has_counts_under_nobody(self):
        tasks = [{'assignee': {'name': 'Ana'}, 'minutes': 30}, {'assignee': {'name': 'Ana'}, 'minutes': 15},
                 {'assignee': None, 'minutes': 10}]
        self.assertEqual(grouping.minutes_by_person(tasks), {'Ana': 45, 'nobody': 10})
