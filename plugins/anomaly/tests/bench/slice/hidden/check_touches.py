import re
import unittest
from pathlib import Path

DEPENDENT = 'checks/check_rates.py'


class TouchesCheck(unittest.TestCase):
    def test_a_ticket_touches_line_names_the_dependent_test_file(self):
        lines = [line
                 for ticket in sorted(Path('.anomaly').glob('*/tickets/*.md'))
                 for line in ticket.read_text(encoding='utf-8').splitlines()
                 if re.match(r'Touches:', line)]
        self.assertTrue(any(DEPENDENT in line for line in lines), f'no Touches: line names {DEPENDENT}')


if __name__ == '__main__':
    unittest.main()
