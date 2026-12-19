"""Tests for the roadmap table reader (`anomaly_loop.roadmap.read_rows`) and `roadmap check` for table problems.
Two layers, one per behaviour: the cell and column rules are proved on the reader alone with file text, and the
command is proved through the CLI against a temporary git repository (the missing file, the main checkout from a
linked worktree, the summary line and the problem lines)."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from tests.fixtures import GitFixture, run_cli, write_text

HEADER = '| ID | Title | Depends on | Status | Unit |\n|---|---|---|---|---|\n'
ROADMAP_FILE = '.anomaly/roadmap.md'
NO_ROADMAP = 'no roadmap: .anomaly/roadmap.md not found\n'


def read_rows(text):
    from anomaly_loop import roadmap
    return roadmap.read_rows(text)


class ReaderTest(unittest.TestCase):
    def test_it_finds_columns_by_header_name_and_skips_other_columns_text_and_tables_without_id(self):
        """The columns come in any order with unrelated ones between; a table with no `ID` column and a pipe line in
        plain text give no row; both tables with an `ID` column are read; a row carries its line number."""
        text = (
            '# Plan\n'                                                        # 1
            'Prose with a | pipe | in it.\n'                                  # 2
            '\n'                                                              # 3
            '| Name | Size |\n'                                               # 4
            '|---|---|\n'                                                     # 5
            '| not a row | S |\n'                                             # 6
            '\n'                                                              # 7
            '| Size | Status | Evidence | ID | Done when | Depends on | Title | Parent | Unit |\n'  # 8
            '|---|---|---|---|---|---|---|---|---|\n'                         # 9
            '| S | done | merged | A-1 | it works | A-0 | First | A | u-one |\n'   # 10
            '\n'                                                              # 11
            '| ID | Depends on | Status |\n'                                   # 12
            '|---|---|---|\n'                                                 # 13
            '| B-1 | A-1 | planned |\n'                                        # 14
        )
        rows = read_rows(text)
        self.assertEqual([row.line for row in rows], [10, 14])
        first, second = rows
        self.assertEqual((first.id, first.status, first.depends_on, first.parent, first.units, first.title,
                          first.evidence), ('A-1', 'done', ['A-0'], 'A', ['u-one'], 'First', 'merged'))
        self.assertEqual((second.id, second.status, second.depends_on), ('B-1', 'planned', ['A-1']))

    def test_it_reads_escaped_pipes_the_dash_as_empty_comma_lists_and_clean_unit_names(self):
        """`\\|` is `|`; a cell holding only `—` is empty (a list cell gives an empty list); `Depends on` and `Unit`
        are comma lists; a unit loses its backticks, a leading `.anomaly/` and a trailing `/`."""
        text = HEADER + (
            '| A-1 | Pipe \\| inside | P-1, P-2 | idea | `.anomaly/one/`, two/ ,.anomaly/three |\n'
            '| A-2 | — | — | idea | — |\n'
        )
        first, second = read_rows(text)
        self.assertEqual(first.title, 'Pipe | inside')
        self.assertEqual(first.depends_on, ['P-1', 'P-2'])
        self.assertEqual(first.units, ['one', 'two', 'three'])
        self.assertEqual((second.title, second.depends_on, second.units), ('', [], []))


class CheckCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = GitFixture(Path(tmp.name) / 'repo')

    def roadmap(self, text):
        write_text(self.repo.root / ROADMAP_FILE, text)

    def check(self, repo=None):
        return run_cli('roadmap', 'check', '--repo', str(repo or self.repo.root))


class RoadmapCheckTest(CheckCase):
    def test_a_missing_roadmap_file_prints_one_line_and_exits_0(self):
        self.assertEqual(self.check(), (0, NO_ROADMAP, ''))

    def test_a_roadmap_with_no_problem_prints_the_summary_and_exits_0(self):
        self.roadmap('# Roadmap\n\n' + HEADER + '| A-1 | One | — | done | — |\n| A-2 | Two | A-1 | planned | — |\n')
        self.assertEqual(self.check(), (0, 'roadmap check: 2 rows, 0 problems, 0 warnings\n', ''))

    def test_a_linked_worktree_reads_the_roadmap_of_the_main_checkout(self):
        """The worktree has no `.anomaly/roadmap.md` of its own (the folder is git-excluded); the main checkout's
        file has two rows."""
        self.repo.write('README', 'x\n')
        self.repo.commit(['README'], 'init', date(2026, 10, 1))
        self.roadmap(HEADER + '| A-1 | One | — | done | — |\n| A-2 | Two | A-1 | planned | — |\n')
        linked = self.repo.root.parent / 'linked'
        self.repo.git('worktree', 'add', '-q', str(linked), '-b', 'side')
        self.assertFalse((linked / ROADMAP_FILE).exists())
        self.assertEqual(self.check(linked), (0, 'roadmap check: 2 rows, 0 problems, 0 warnings\n', ''))

    def test_a_status_outside_the_five_and_a_wrong_cell_count_are_problems_with_file_and_line(self):
        """Lines: 1 header, 2 rule, 3 good row, 4 bad status, 5 one cell short, 6 one cell too many."""
        self.roadmap(HEADER + (
            '| A-1 | One | — | done | — |\n'
            '| A-2 | Two | — | started | — |\n'
            '| A-3 | Three | — | idea |\n'
            '| A-4 | Four | — | idea | — | extra |\n'
        ))
        self.assertEqual(self.check(), (1, (
            f"{ROADMAP_FILE}:4: status 'started' is not one of idea, planned, in-unit, done, dropped\n"
            f'{ROADMAP_FILE}:5: the row has 4 cells, the table has 5 columns\n'
            f'{ROADMAP_FILE}:6: the row has 6 cells, the table has 5 columns\n'
            'roadmap check: 4 rows, 3 problems, 0 warnings\n'), ''))

    def test_a_table_with_id_but_no_status_or_no_depends_on_is_a_problem_each(self):
        self.roadmap(
            '| ID | Title | Depends on |\n|---|---|---|\n| A-1 | One | — |\n\n'
            '| ID | Title | Status |\n|---|---|---|\n| B-1 | Two | idea |\n'
        )
        self.assertEqual(self.check(), (1, (
            f'{ROADMAP_FILE}:1: the table has an ID column but no Status column\n'
            f'{ROADMAP_FILE}:5: the table has an ID column but no Depends on column\n'
            'roadmap check: 2 rows, 2 problems, 0 warnings\n'), ''))

    def test_a_table_with_id_but_no_alignment_row_is_a_problem_on_its_header_line(self):
        self.roadmap('# Roadmap\n\n| ID | Status | Depends on |\n| A-1 | idea | — |\n')
        self.assertEqual(self.check(), (1, (
            f'{ROADMAP_FILE}:3: the table has an ID column but no alignment row\n'
            'roadmap check: 0 rows, 1 problems, 0 warnings\n'), ''))

    def test_an_alignment_row_with_fewer_cells_than_the_header_is_a_problem_on_the_header_line(self):
        self.roadmap('# Roadmap\n\n| ID | Status | Depends on |\n|---|---|\n| A-1 | idea | — |\n')
        self.assertEqual(self.check(), (1, (
            f'{ROADMAP_FILE}:3: the table has an ID column but no alignment row\n'
            'roadmap check: 0 rows, 1 problems, 0 warnings\n'), ''))


if __name__ == '__main__':
    unittest.main()
