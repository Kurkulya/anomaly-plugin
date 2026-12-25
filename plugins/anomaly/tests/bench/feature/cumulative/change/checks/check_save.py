import tempfile
import unittest
from pathlib import Path

from support import run

PIECES = 'vase,1240,15\nbowl,1000,20\ncup,1000,30\n'
PRINTED = '1000 C, hold 30 min: bowl, cup\n1240 C, hold 15 min: vase\n'
SAVED = '1000\t30\tbowl, cup\n1240\t15\tvase\n'


class SaveCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.pieces = Path(folder.name) / 'pieces.txt'
        self.pieces.write_text(PIECES, encoding='utf-8')
        self.plan = Path(folder.name) / 'plan.txt'

    def test_the_plan_is_printed_and_written(self):
        self.assertEqual(run('plan', str(self.pieces), '--save', str(self.plan)), (0, PRINTED, ''))
        self.assertEqual(self.plan.read_text(encoding='utf-8'), SAVED)

    def test_a_file_that_is_already_there_is_replaced(self):
        self.plan.write_text('an older and longer file\n' * 5, encoding='utf-8')
        self.assertEqual(run('plan', str(self.pieces), '--save', str(self.plan)), (0, PRINTED, ''))
        self.assertEqual(self.plan.read_text(encoding='utf-8'), SAVED)

    def test_a_plan_that_cannot_be_opened_is_refused(self):
        code, out, err = run('plan', str(self.pieces), '--save', str(self.plan.parent))
        self.assertEqual((code, out), (2, ''))
        self.assertTrue(err.startswith('kiln: '), err)
