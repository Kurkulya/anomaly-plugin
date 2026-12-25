import tempfile
import unittest
from pathlib import Path

from dome import catalog


class CatalogTest(unittest.TestCase):
    def test_a_target_is_found_by_code(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'targets.txt')
            path.write_text('M31;Andromeda;3.4\n\nM42;Orion;4.0\n', encoding='utf-8')
            self.assertEqual(catalog.find_target(path, 'M42')['name'], 'Orion')
            self.assertIsNone(catalog.find_target(path, 'M1'))
