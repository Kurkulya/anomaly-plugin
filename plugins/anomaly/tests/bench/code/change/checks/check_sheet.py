import unittest

from board import sheet


class SheetTest(unittest.TestCase):
    def test_every_row_is_as_wide_as_the_frame(self):
        task = {'id': 't1', 'workspace_id': 'w1', 'title': 'A very long task title that cannot fit in the frame',
                'minutes': 90, 'assignee': {'name': 'Ana With A Long Name'}, 'labels': ['urgent', 'docs', 'ops']}
        rows = sheet.render_sheet(task).splitlines()
        self.assertEqual({len(row) for row in rows}, {sheet.WIDTH})
