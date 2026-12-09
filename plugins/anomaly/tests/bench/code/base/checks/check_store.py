import unittest

from board import store


class StoreTest(unittest.TestCase):
    def test_a_task_is_found_in_its_workspace(self):
        store.add_task('w1', 't1', 'Write the plan', 30)
        self.assertEqual(store.get_task('w1', 't1')['title'], 'Write the plan')

    def test_a_task_is_not_found_in_another_workspace(self):
        store.add_task('w1', 't2', 'Book the room')
        self.assertIsNone(store.get_task('w2', 't2'))
