"""Tests for the roadmap table reader (`anomaly_loop.roadmap.read_rows`) and `roadmap check`.
Two layers, one per behaviour: the cell and column rules are proved on the reader alone with file text, and the
command is proved through the CLI against a temporary git repository (the missing file, the main checkout from a
linked worktree, the summary line, the problem lines, the warning lines, the `can start:` line and the `--graph`
diagram)."""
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

    def unit(self, name, *labels):
        """A work unit folder; with labels, its `mr.md` has one line for each."""
        folder = self.repo.root / '.anomaly' / name
        folder.mkdir(parents=True, exist_ok=True)
        if labels:
            write_text(folder / 'mr.md', ''.join(f'{label}: 0123abc feat/{name}\n' for label in labels))

    def check_lines(self):
        """(exit code, output lines) of `check`, the warning lines sorted: their order among themselves is free."""
        code, out, err = self.check()
        self.assertEqual(err, '', out)
        lines = out.splitlines()
        at = [index for index, line in enumerate(lines) if line.startswith('warning: ')]
        if at:
            lines[at[0]:at[-1] + 1] = sorted(lines[at[0]:at[-1] + 1])
        return code, lines


class RoadmapCheckTest(CheckCase):
    def test_a_missing_roadmap_file_prints_one_line_and_exits_0(self):
        self.assertEqual(self.check(), (0, NO_ROADMAP, ''))

    def test_a_roadmap_with_no_problem_prints_the_summary_and_exits_0(self):
        self.roadmap('# Roadmap\n\n' + HEADER + '| A-1 | One | — | done | — |\n| A-2 | Two | A-1 | planned | — |\n')
        self.assertEqual(self.check(), (0, 'can start: A-2\nroadmap check: 2 rows, 0 problems, 0 warnings\n', ''))

    def test_a_linked_worktree_reads_the_roadmap_of_the_main_checkout(self):
        """The worktree has no `.anomaly/roadmap.md` of its own (the folder is git-excluded); the main checkout's
        file has two rows, and its finished unit that no row names gives the warning."""
        self.repo.write('README', 'x\n')
        self.repo.commit(['README'], 'init', date(2026, 10, 1))
        self.unit('u-lost', 'Ready')
        self.roadmap(HEADER + '| A-1 | One | — | done | — |\n| A-2 | Two | A-1 | planned | — |\n')
        linked = self.repo.root.parent / 'linked'
        self.repo.git('worktree', 'add', '-q', str(linked), '-b', 'side')
        self.assertFalse((linked / ROADMAP_FILE).exists())
        self.assertEqual(self.check(linked), (0, (
            'warning: unit u-lost is finished, but no roadmap row names it\n'
            'can start: A-2\n'
            'roadmap check: 2 rows, 0 problems, 1 warnings\n'), ''))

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

    def test_a_line_under_a_table_that_does_not_start_with_a_pipe_is_one_problem(self):
        """The rows under it are cut off too: one problem for the cut, on the first cut line."""
        self.roadmap(HEADER + (
            '| Ka | One | — | idea | — |\n'
            'Kb | Two | — | idea | — |\n'
            '| Kc | Three | — | idea | — |\n'
        ))
        self.assertEqual(self.check(), (1, (
            f'{ROADMAP_FILE}:4: the line under the table does not start with |, so it and the rows below it are not '
            'read\n'
            'roadmap check: 1 rows, 1 problems, 0 warnings\n'), ''))

    def test_a_block_start_directly_under_a_table_ends_it(self):
        for start in ('   ## Next', '#', '- item', '* item', '+ item', '1. item', '12) item', '> quote', '---', '***',
                      '___', '<!-- note -->', '<br>', '</p>', '<?x?>'):
            with self.subTest(start=start):
                self.roadmap(HEADER + f'| Ka | One | — | idea | — |\n{start}\n\n' + HEADER
                             + '| Kb | Two | — | idea | — |\n')
                self.assertEqual(self.check(),
                                 (0, 'can start: Ka, Kb\nroadmap check: 2 rows, 0 problems, 0 warnings\n', ''))
        self.roadmap(HEADER + '| Ka | One | — | idea | — |\n#1 | Two | — | idea | — |\n')
        found, summary = self.problems()
        self.assertEqual((sorted(found), summary), ([4], 'roadmap check: 1 rows, 1 problems, 0 warnings'))
        self.assertIn('does not start with |', found[4])

    def test_rows_cut_off_from_their_table_are_one_problem_whatever_stands_between(self):
        for between in ('\n', '## Next\n', '```\ncode\n```\n', '\n<!-- note -->\n', '\nProse.\n\n'):
            with self.subTest(between=between):
                self.roadmap(HEADER + '| Ka | One | — | idea | — |\n' + between
                             + '| Kb | Two | — | idea | — |\n| Kc | Three | — | idea | — |\n')
                self.assertEqual(self.check(), (1, (
                    f'{ROADMAP_FILE}:{4 + between.count(chr(10))}: the row is cut off from the table above, so it and '
                    'the rows below it are not read\n'
                    'roadmap check: 1 rows, 1 problems, 0 warnings\n'), ''))

    def test_prose_a_second_table_and_a_unit_table_after_a_blank_line_are_valid(self):
        self.roadmap(HEADER + '| Ka | One | — | idea | — |\n\nProse.\n\n' + HEADER + '| Kb | Two | — | idea | — |\n'
                     '\n' + HEADER + '| Kc | Three | — | idea | — |\n\n| Work | Unit |\n| no alignment row | u-x |\n')
        self.assertEqual(self.check(), (0, 'can start: Ka, Kb, Kc\nroadmap check: 3 rows, 0 problems, 0 warnings\n',
                                        ''))

    def test_a_table_in_a_fenced_code_block_is_not_read(self):
        """Both fence marks, one indented; a fence directly under a table ends it; `~~~` does not close a backtick
        fence; the line numbers after the blocks stay right."""
        fenced = HEADER + '| Kx | Example | — | idea | — |\n'
        self.roadmap(HEADER + '| Ka | One | — | idea | — |\n'                                   # 1 to 3
                     f'```md\n~~~\n{fenced}```\n\n   ~~~\n{fenced}   ~~~\n\n'                   # 4 to 16
                     + HEADER + '| Kb | Two | — | started | — |\n')                             # 17 to 19
        self.assertEqual(self.check(), (1, (
            f"{ROADMAP_FILE}:19: status 'started' is not one of idea, planned, in-unit, done, dropped\n"
            'roadmap check: 2 rows, 1 problems, 0 warnings\n'), ''))

    def test_a_table_or_row_in_an_html_comment_is_not_read(self):
        kx = '| Kx | Old | — | idea | — |\n'
        self.roadmap(HEADER + '| Ka | One | — | idea | — |\n'                   # 1 to 3
                     f'<!--\n{kx}-->\n\n  <!-- old\n{HEADER}{kx}end -->\n\n'    # 4 to 13
                     + HEADER + '| Kb | Two | — | started | — |\n')             # 14 to 16
        self.assertEqual(self.check(), (1, (
            f"{ROADMAP_FILE}:16: status 'started' is not one of idea, planned, in-unit, done, dropped\n"
            'roadmap check: 2 rows, 1 problems, 0 warnings\n'), ''))

    def test_a_comment_never_closed_hides_no_table_and_what_opens_first_wins(self):
        table = HEADER + '| Ka | One | — | idea | — |\n'
        for text in ('<!-- never\n\n' + table,
                     '```\n<!--\n```\n' + table + '\n-->\n',
                     '<!--\n```\n-->\n' + table + '\n```\n'):
            with self.subTest(text=text):
                self.roadmap(text)
                self.assertEqual(self.check(), (0, 'can start: Ka\nroadmap check: 1 rows, 0 problems, 0 warnings\n', ''))

    def test_a_fence_that_is_never_closed_hides_no_table(self):
        """A shorter fence after it still counts."""
        self.roadmap('````\n\n```\n' + HEADER + '| Kx | Example | — | idea | — |\n```\n\n' + HEADER
                     + '| Ka | One | — | idea | — |\n')
        self.assertEqual(self.check(), (0, 'can start: Ka\nroadmap check: 1 rows, 0 problems, 0 warnings\n', ''))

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

    def test_control_characters_of_the_file_print_as_question_marks(self):
        linked = HEADER + '| K\x1ba | One\x07 | — | planned | — |\n| Kb | Two | K\x1ba | planned | — |\n'
        self.roadmap(linked)
        self.assertEqual(self.check(), (0, 'can start: K?a\nroadmap check: 2 rows, 0 problems, 0 warnings\n', ''))
        self.assertEqual(sorted(self.diagram()[0].values()), ['K?a: One?', 'Kb: Two'])
        self.roadmap(linked + '| Kc | Three | — | \x1b[2J | — |\n')
        self.assertIn("status '?[2J' is not", self.problems()[0][5])

    def test_graph_labels_write_a_hash_as_its_code_after_the_cut(self):
        """A `#quot;` in the text stays text, and the cut counts a `#` as one character."""
        self.roadmap(HEADER + (
            '| #1 | a #quot; "b" | — | idea | — |\n'
            f'| Kl | {"x" * 39}#yy | #1 | idea | — |\n'
        ))
        self.assertEqual(sorted(self.diagram()[0].values()),
                         ['#35;1: a #35;quot; #quot;b#quot;', f'Kl: {"x" * 39}#35;…'])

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

    def test_a_finished_unit_that_no_unit_cell_names_is_a_warning(self):
        """Finished is a `Ready` or a `Merged` line. A `Unit` cell of any table names a unit, a table with no `ID`
        column or no alignment row included; a title or plain text does not. `adhoc` is not a unit."""
        self.unit('u-ready', 'Ready')
        self.unit('u-merged', 'Merged')
        self.unit('u-prose', 'Ready')
        self.unit('u-row', 'Ready')
        self.unit('u-listed', 'Merged')
        self.unit('adhoc', 'Ready')
        self.unit('u-gated', 'MR', 'Reviewed', 'Verified')
        self.unit('u-bare')
        self.unit('u-unaligned', 'Ready')
        self.roadmap('Prose about u-prose.\n\n' + HEADER + '| Ka | u-prose | — | done | u-row |\n\n'
                     '| Work | Unit |\n|---|---|\n| outside the rows | `.anomaly/u-listed/` |\n\n'
                     '| Work | Unit |\n| no alignment row | u-unaligned |\n')
        self.assertEqual(self.check_lines(), (0, [
            'warning: unit u-merged is finished, but no roadmap row names it',
            'warning: unit u-prose is finished, but no roadmap row names it',
            'warning: unit u-ready is finished, but no roadmap row names it',
            'can start: none',
            'roadmap check: 1 rows, 0 problems, 3 warnings']))

    def test_an_in_unit_row_whose_units_are_all_finished_is_a_warning(self):
        """No line for a row with no unit, with one unit that is not finished or has no folder, or with another
        status."""
        for name in ('u-one', 'u-two', 'u-three', 'u-four', 'u-five', 'u-done', 'u-planned'):
            self.unit(name, 'Ready' if name != 'u-three' else 'Merged')
        self.unit('u-open')
        self.roadmap(HEADER + (
            '| Ka | One | — | in-unit | u-one |\n'
            '| Kb | Two | — | in-unit | u-two, u-three |\n'
            '| Kc | Some | — | in-unit | u-four, u-open |\n'
            '| Kd | None | — | in-unit | — |\n'
            '| Ke | Open | — | in-unit | u-open |\n'
            '| Kf | Gone | — | in-unit | u-gone |\n'
            '| Kg | Half | — | in-unit | u-five, u-gone |\n'
            '| Kh | Done | — | done | u-done |\n'
            '| Ki | Planned | — | planned | u-planned |\n'
        ))
        self.assertEqual(self.check_lines(), (0, [
            'warning: Ka is in-unit, but its unit is finished',
            'warning: Kb is in-unit, but its units are finished',
            'can start: Ki',
            'roadmap check: 9 rows, 0 problems, 2 warnings']))

    def test_warnings_follow_the_problem_lines_and_keep_the_exit_code(self):
        self.unit('u-lost', 'Ready')
        self.unit('u-one', 'Ready')
        self.roadmap(HEADER + '| Ka | One | — | in-unit | u-one |\n| Kb | Two | — | started | — |\n')
        self.assertEqual(self.check_lines(), (1, [
            f"{ROADMAP_FILE}:4: status 'started' is not one of idea, planned, in-unit, done, dropped",
            'warning: Ka is in-unit, but its unit is finished',
            'warning: unit u-lost is finished, but no roadmap row names it',
            'roadmap check: 2 rows, 1 problems, 2 warnings']))

    def test_an_mr_file_that_cannot_be_read_is_a_warning_and_the_check_goes_on(self):
        """The file is not UTF-8. One such unit is in an `in-unit` row, one is in no row; a finished unit comes
        after both."""
        for name in ('u-a-row', 'u-b-lost'):
            self.unit(name)
            (self.repo.root / '.anomaly' / name / 'mr.md').write_bytes(b'\xff\xfe\n')
        self.unit('u-c-lost', 'Ready')
        self.roadmap(HEADER + '| Ka | One | — | in-unit | u-a-row |\n')
        self.assertEqual(self.check_lines(), (0, [
            'warning: unit u-a-row: mr.md cannot be read',
            'warning: unit u-b-lost: mr.md cannot be read',
            'warning: unit u-c-lost is finished, but no roadmap row names it',
            'can start: none',
            'roadmap check: 1 rows, 0 problems, 3 warnings']))

    def test_graph_prints_no_warning_line_with_or_without_a_problem(self):
        self.unit('u-lost', 'Ready')
        linked = HEADER + '| Ka | One | — | planned | — |\n| Kb | Two | Ka | planned | — |\n'
        self.roadmap(linked)
        self.assertIn('warning: unit u-lost is finished, but no roadmap row names it', self.check_lines()[1])
        self.diagram()
        self.roadmap(linked + '| Kc | Three | — | started | — |\n')
        code, out, err = self.check(flags=('--graph',))
        self.assertEqual((code, err), (1, ''), out)
        self.assertNotIn('warning: ', out)
        self.assertTrue(out.endswith('roadmap check: 3 rows, 1 problems, 1 warnings\n'), out)


if __name__ == '__main__':
    unittest.main()
