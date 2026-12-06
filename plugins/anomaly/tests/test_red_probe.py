import unittest


class RedProbeTest(unittest.TestCase):
    def test_fails_on_purpose(self):
        self.fail("P1-03 probe: this PR must not be mergeable")
