import unittest

from board import listeners


class ListenersTest(unittest.TestCase):
    def test_a_failing_listener_does_not_stop_the_next_one(self):
        seen = []

        def broken(task):
            raise RuntimeError('boom')

        with self.assertLogs('board.listeners', level='ERROR'):
            listeners.notify([broken, seen.append], {'id': 't1'})
        self.assertEqual(seen, [{'id': 't1'}])
