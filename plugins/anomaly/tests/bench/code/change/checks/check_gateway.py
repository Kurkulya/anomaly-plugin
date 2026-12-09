import unittest

from board import gateway


class GatewayTest(unittest.TestCase):
    def test_a_stored_task_is_fetched_from_its_workspace(self):
        gateway.put('w1', 'g1', 'Sort the backlog')
        self.assertEqual(gateway.fetch('w1', 'g1')['title'], 'Sort the backlog')

    def test_a_task_is_not_fetched_from_another_workspace(self):
        gateway.put('w1', 'g2', 'Sort the inbox')
        self.assertIsNone(gateway.fetch('w2', 'g2'))
