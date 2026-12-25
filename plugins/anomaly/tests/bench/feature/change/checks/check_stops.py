import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class StopsCommandCheck(unittest.TestCase):
    def test_the_command_prints_each_stop_once_in_alphabetical_order(self):
        done = subprocess.run([sys.executable, '-m', 'ferry', 'stops'], cwd=ROOT, capture_output=True,
                              text=True, check=False)
        self.assertEqual((done.returncode, done.stdout, done.stderr),
                         (0, 'Aster Quay\nBirch Point\nDune Steps\nGull Island\n', ''))
