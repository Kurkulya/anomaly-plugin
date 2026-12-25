import unittest

from dome import events, recorder


class RecorderTest(unittest.TestCase):
    def test_events_of_the_action_only(self):
        seen = recorder.record(lambda: events.publish('first'))
        events.publish('later')
        self.assertEqual(seen, ['first'])
