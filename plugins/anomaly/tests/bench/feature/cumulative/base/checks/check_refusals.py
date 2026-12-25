import tempfile
import unittest
from pathlib import Path

from support import run


class RefusalCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.pieces = Path(folder.name) / 'pieces.txt'

    def test_a_line_that_is_not_a_piece_is_refused_with_its_number(self):
        self.pieces.write_text('cup,1000,30\nvase,hot,15\n', encoding='utf-8')
        self.assertEqual(run('plan', str(self.pieces)), (2, '', 'kiln: line 2 is not a piece: vase,hot,15\n'))

    def test_a_missing_list_is_refused(self):
        code, out, err = run('plan', str(self.pieces))
        self.assertEqual((code, out), (2, ''))
        self.assertTrue(err.startswith('kiln: '), err)
