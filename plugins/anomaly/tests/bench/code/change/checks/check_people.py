import unittest

from board import people


class PeopleTest(unittest.TestCase):
    def test_the_name_of_the_assignee_is_read(self):
        self.assertEqual(people.assignee_name({'assignee': {'name': 'Ana'}}), 'Ana')

    def test_a_task_with_an_assignee_is_assigned(self):
        self.assertTrue(people.is_assigned({'assignee': {'name': 'Ana'}}))

    def test_a_task_with_no_assignee_is_not_assigned(self):
        self.assertFalse(people.is_assigned({'assignee': None}))
