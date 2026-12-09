import unittest

from board import comments


class CommentTest(unittest.TestCase):
    def test_a_comment_is_listed_with_its_task(self):
        comments.add_comment('w1', 't1', 'looks good')
        self.assertEqual(comments.comments_of('w1', 't1'), ['looks good'])
