"""Tests for the roadmap table reader (`anomaly_loop.roadmap.read_rows`) and `roadmap check`.
Two layers, one per behaviour: the cell and column rules are proved on the reader alone with file text, and the
command is proved through the CLI against a temporary git repository (the missing file, the main checkout from a
linked worktree, the summary line, the problem lines, the `can start:` line and the `--graph` diagram)."""
import re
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

    def check(self, repo=None, flags=()):
        return run_cli('roadmap', 'check', '--repo', str(repo or self.repo.root), *flags)

    def problems(self):
        """Run `check` on a roadmap that has problems: ({line number: text} of the problem lines, the last line).
        Fails unless the exit code is 1 and every line before the last is a problem line of its own line number."""
        code, out, err = self.check()
        self.assertEqual((code, err), (1, ''), out)
        *lines, summary = out.splitlines()
        found = {}
        for line in lines:
            match = re.fullmatch(rf'{re.escape(ROADMAP_FILE)}:(\d+): (.+)', line)
            self.assertIsNotNone(match, out)
            self.assertNotIn(int(match[1]), found, out)
            found[int(match[1])] = match[2]
        return found, summary

    def assert_cycle(self, text, cycle):
        """The problem text holds the IDs of `cycle` next to each other in cycle order, from any of its rows and in
        either direction."""
        named = re.findall(r'\bK[a-z]\b', text)
        turns = [way[i:] + way[:i] for way in (cycle, cycle[::-1]) for i in range(len(cycle))]
        self.assertTrue(any(named[i:i + len(turn)] == turn for turn in turns for i in range(len(named))), text)

    def diagram(self):
        """Run `check --graph` and read the diagram: ({node ID: label}, [(from, to)], {node ID: [class names]}),
        with the arrows and the classes by node ID, not yet by row."""
        code, out, err = self.check(flags=('--graph',))
        self.assertEqual((code, err), (0, ''), out)
        first, *lines = out.splitlines()
        self.assertEqual(first.strip(), 'graph LR', out)
        labels, arrows, classes = {}, [], {}
        node = r'\b(n\d+)[\[({>]+"([^"]*)"[\])}]+'
        for line in filter(str.strip, lines):
            self.assertRegex(line, r'^\s*(n\d+|class |classDef )', out)
            labels.update(re.findall(node, line))
            bare = re.sub(node, r'\1', line)
            arrows += re.findall(r'\b(n\d+)(?::::[\w-]+)?\s*(?:-->|==>|-\.->)\s*(?:\|[^|]*\|\s*)?(n\d+)', bare)
            for name, kind in re.findall(r'\b(n\d+):::([\w-]+)', bare):
                classes.setdefault(name, []).append(kind)
            statement = re.match(r'\s*class\s+(n\d+(?:\s*,\s*n\d+)*)\s+([\w-]+)', bare)
            for name in re.findall(r'n\d+', statement[1]) if statement else ():
                classes.setdefault(name, []).append(statement[2])
        return labels, arrows, classes


class RoadmapCheckTest(CheckCase):
    def test_a_missing_roadmap_file_prints_one_line_and_exits_0(self):
        self.assertEqual(self.check(), (0, NO_ROADMAP, ''))

    def test_a_roadmap_with_no_problem_prints_the_summary_and_exits_0(self):
        self.roadmap('# Roadmap\n\n' + HEADER + '| A-1 | One | — | done | — |\n| A-2 | Two | A-1 | planned | — |\n')
        self.assertEqual(self.check(), (0, 'can start: A-2\nroadmap check: 2 rows, 0 problems, 0 warnings\n', ''))

    def test_a_linked_worktree_reads_the_roadmap_of_the_main_checkout(self):
        """The worktree has no `.anomaly/roadmap.md` of its own (the folder is git-excluded); the main checkout's
        file has two rows."""
        self.repo.write('README', 'x\n')
        self.repo.commit(['README'], 'init', date(2026, 10, 1))
        self.roadmap(HEADER + '| A-1 | One | — | done | — |\n| A-2 | Two | A-1 | planned | — |\n')
        linked = self.repo.root.parent / 'linked'
        self.repo.git('worktree', 'add', '-q', str(linked), '-b', 'side')
        self.assertFalse((linked / ROADMAP_FILE).exists())
        self.assertEqual(self.check(linked),
                         (0, 'can start: A-2\nroadmap check: 2 rows, 0 problems, 0 warnings\n', ''))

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

    def test_an_unknown_id_a_duplicate_id_and_an_empty_id_are_a_problem_each(self):
        """Lines: 3 and 4 good rows, 5 an ID with no row, 6 and 7 the ID of line 4 again, 8 and 9 an empty ID."""
        self.roadmap(HEADER + (
            '| Ka | One | — | done | — |\n'
            '| Kb | Two | — | done | — |\n'
            '| Kc | Three | Kb, Kz | idea | — |\n'
            '| Kb | Four | — | idea | — |\n'
            '| Kb | Five | — | idea | — |\n'
            '| — | Six | — | idea | — |\n'
            '|  | Seven | — | idea | — |\n'
        ))
        found, summary = self.problems()
        self.assertEqual(sorted(found), [5, 6, 7, 8, 9], found)
        self.assertEqual(summary, 'roadmap check: 7 rows, 5 problems, 0 warnings')
        for line in (6, 7):
            self.assertRegex(found[line], r'\b4\b')
        self.assertNotRegex(found[9], r'\b8\b')

    def test_each_separate_cycle_and_a_self_dependency_give_one_line_with_the_path(self):
        """Lines 3 to 6 a cycle of four rows, 7 a row that depends on itself, 8 a row that only waits for a cycle,
        9 and 10 a cycle of two rows."""
        self.roadmap(HEADER + (
            '| Ka | One | Kb | idea | — |\n'
            '| Kb | Two | Kc | idea | — |\n'
            '| Kc | Three | Kd | idea | — |\n'
            '| Kd | Four | Ka | idea | — |\n'
            '| Ks | Self | Ks | idea | — |\n'
            '| Kw | Waits | Ka | idea | — |\n'
            '| Ke | Five | Kf | idea | — |\n'
            '| Kf | Six | Ke | idea | — |\n'
        ))
        found, summary = self.problems()
        self.assertEqual(sorted(found), [3, 7, 9], found)
        self.assertEqual(summary, 'roadmap check: 8 rows, 3 problems, 0 warnings')
        self.assert_cycle(found[3], ['Ka', 'Kb', 'Kc', 'Kd'])
        self.assert_cycle(found[7], ['Ks'])
        self.assert_cycle(found[9], ['Ke', 'Kf'])

    def test_cycles_that_share_a_row_leave_no_row_out(self):
        """`Kb` is in a cycle with `Ka` and in one with `Kc`: the line of `Ka` cannot name `Kc`, so `Kc` has its
        own."""
        self.roadmap(HEADER + (
            '| Ka | One | Kb | idea | — |\n'
            '| Kb | Two | Ka, Kc | idea | — |\n'
            '| Kc | Three | Kb | idea | — |\n'
        ))
        found, summary = self.problems()
        self.assertEqual(sorted(found), [3, 5], found)
        self.assertEqual(summary, 'roadmap check: 3 rows, 2 problems, 0 warnings')
        self.assert_cycle(found[3], ['Ka', 'Kb'])
        self.assert_cycle(found[5], ['Kb', 'Kc'])

    def test_the_can_start_line_lists_the_open_unblocked_rows_in_file_order_or_none(self):
        """A row can start when it is `idea` or `planned` and each row it depends on is `done` or `dropped`."""
        self.roadmap(HEADER + (
            '| Kq | One | — | planned | — |\n'
            '| Kz | Done | — | done | — |\n'
            '| Ky | Dropped | — | dropped | — |\n'
            '| Kb | Two | Kz, Ky | idea | — |\n'
            '| Kc | Three | Kz, Kq | planned | — |\n'
            '| Kd | Four | — | in-unit | — |\n'
        ))
        self.assertEqual(self.check(), (0, 'can start: Kq, Kb\nroadmap check: 6 rows, 0 problems, 0 warnings\n', ''))
        self.roadmap(HEADER + '| Ka | One | — | in-unit | — |\n| Kb | Two | Ka | planned | — |\n')
        self.assertEqual(self.check(), (0, 'can start: none\nroadmap check: 2 rows, 0 problems, 0 warnings\n', ''))

    def test_graph_draws_the_linked_open_rows_with_arrows_to_the_waiting_row_and_a_class_per_kind(self):
        """`Ka` and `Kb` can start, `Ku` is in a unit, `Kc` and `Kd` wait. Left out: a done row, a dropped row, an
        open row with no link and an open row whose only link is to a dropped row."""
        self.roadmap(HEADER + (
            '| Ka | One | — | planned | — |\n'
            '| Kb | Two | Kz | idea | — |\n'
            '| Kc | Three | Ka | planned | — |\n'
            '| Ku | Four | Ka | in-unit | — |\n'
            '| Kd | Five | Kb, Kz | planned | — |\n'
            '| Kz | Six | — | done | — |\n'
            '| Kl | Seven | — | planned | — |\n'
            '| Kx | Eight | Ka | dropped | — |\n'
            '| Ky | Nine | Kx | planned | — |\n'
        ))
        labels, arrows, classes = self.diagram()
        titles = {'Ka': 'One', 'Kb': 'Two', 'Kc': 'Three', 'Ku': 'Four', 'Kd': 'Five'}
        rows = {node: label[:2] for node, label in labels.items()}
        self.assertEqual(sorted(rows.values()), sorted(titles), labels)
        for label in labels.values():
            self.assertTrue(label.endswith(titles[label[:2]]), label)
        self.assertEqual(sorted((rows.get(a), rows.get(b)) for a, b in arrows),
                         [('Ka', 'Kc'), ('Ka', 'Ku'), ('Kb', 'Kd')])
        kinds = {rows.get(node): names for node, names in classes.items()}
        self.assertEqual(sorted(kinds, key=str), sorted(titles), classes)
        self.assertTrue(all(len(names) == 1 for names in kinds.values()), classes)
        self.assertEqual(kinds['Ka'], kinds['Kb'])
        self.assertEqual(kinds['Kc'], kinds['Kd'])
        self.assertEqual(len({kinds[row][0] for row in ('Ka', 'Kc', 'Ku')}), 3, classes)

    def test_graph_labels_escape_quotes_drop_backticks_cut_long_titles_and_show_a_bare_id(self):
        """The cut is at 40 characters of the title as written, before a quote is replaced; a title of exactly 40
        is whole."""
        self.roadmap(HEADER + (
            '| K"`q | Say "hi" to `it` | — | idea | — |\n'
            f'| Kl | a"{"b" * 38}cccc | K"`q | idea | — |\n'
            f'| Ke | {"d" * 40} | Kl | idea | — |\n'
            '| Kn | — | Ke | idea | — |\n'
        ))
        labels = sorted(self.diagram()[0].values())
        self.assertEqual(len(labels), 4, labels)
        quoted, exact, long, bare = (next((label for label in labels if label.startswith(start)), '')
                                     for start in ('K#quot;q', 'Ke', 'Kl', 'Kn'))
        self.assertTrue(quoted.endswith('Say #quot;hi#quot; to it'), labels)
        self.assertNotIn('`', quoted)
        self.assertTrue(long.endswith(f'a#quot;{"b" * 38}…'), labels)
        self.assertTrue(exact.endswith('d' * 40), labels)
        self.assertEqual(bare, 'Kn', labels)

    def test_graph_with_no_link_between_open_rows_says_so(self):
        self.roadmap(HEADER + '| Ka | One | — | done | — |\n| Kb | Two | Ka | planned | — |\n'
                              '| Kc | Three | — | idea | — |\n')
        self.assertEqual(self.check(flags=('--graph',)), (0, 'roadmap graph: no open row has a link\n', ''))

    def test_graph_with_a_problem_prints_the_problem_and_summary_lines_and_no_diagram(self):
        self.roadmap(HEADER + '| Ka | One | — | idea | — |\n| Kb | Two | Ka | planned | — |\n'
                              '| Kc | Three | — | started | — |\n')
        self.assertEqual(self.check(flags=('--graph',)), (1, (
            f"{ROADMAP_FILE}:5: status 'started' is not one of idea, planned, in-unit, done, dropped\n"
            'roadmap check: 3 rows, 1 problems, 0 warnings\n'), ''))


if __name__ == '__main__':
    unittest.main()
