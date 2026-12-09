import unittest

from board import store, watchers


class WatchersTest(unittest.TestCase):
    def test_the_watchers_of_a_task_are_listed_in_its_workspace(self):
        store.add_task('w1', 'v1', 'Review the plan', watchers=['Ana', 'Bo'])
        self.assertEqual(watchers.watchers_of('w1', 'v1'), ['Ana', 'Bo'])

    def test_the_watchers_of_a_task_are_not_listed_in_another_workspace(self):
        store.add_task('w1', 'v2', 'Review the budget', watchers=['Ana'])
        self.assertEqual(watchers.watchers_of('w2', 'v2'), [])
