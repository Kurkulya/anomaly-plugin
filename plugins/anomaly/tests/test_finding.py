"""Tests for `finding add` and `finding list` (unit-lessons): one fixed-finding line per call in
`<folder>/findings.md`, and a capped, ordered read of it. The CLI runs in-process over a temporary folder and a refused
call writes nothing. The refusals mirror those of `held add` (the privacy check, the symlink and hard link refusals,
no line twice)."""
import os
import tempfile
import unittest
from pathlib import Path

from tests.fixtures import assert_cli_error, run_cli, write_text

PRIVACY_PROBLEMS = ('write to jane.doe@example.com', 'see https://example.com/report?id=5')   # an email, a URL with a query
PROBLEM = 'the retry loop never stops'
LINE = f'- 02 · Low · errors · src/retry.py:41 — {PROBLEM}'
OTHER = '- 03 · Nit · naming · src/names.py:7 — a vague name'


def entry(ticket, severity, problem):
    return f'- {ticket} · {severity} · errors · src/a.py:3 — {problem}'


class FindingCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / '.anomaly' / 'unit'
        write_text(self.folder / 'stories.md', '# A unit\n')
        self.findings_file = self.folder / 'findings.md'
        self.plain = self.root / 'plain'   # a folder that exists and is no work unit
        self.plain.mkdir()

    def lines(self):
        return self.findings_file.read_text(encoding='utf-8').splitlines()


class FindingAddTest(FindingCase):
    def add(self, *, target=None, ticket='02', severity='Low', lens='errors', at='src/retry.py:41', problem=PROBLEM):
        return run_cli('finding', 'add', str(target or self.folder), '--ticket', ticket, '--severity', severity,
                       '--lens', lens, '--at', at, '--problem', problem)

    def test_add_creates_the_file_appends_the_line_in_the_fixed_shape_and_prints_the_path(self):
        self.assertFalse(self.findings_file.exists())
        code, out, err = self.add()
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn(str(self.findings_file), out)
        self.assertEqual(self.lines(), [LINE])
        code, out, err = self.add(ticket='03', severity='Nit', lens='naming', at='src/names.py:7', problem='a vague name')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [LINE, OTHER])

    def test_medium_is_taken(self):
        code, out, err = self.add(severity='Medium')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [LINE.replace('Low', 'Medium')])

    def test_a_severity_other_than_medium_low_or_nit_is_refused_naming_the_three_and_writes_nothing(self):
        for severity in ('Blocker', 'High', 'low', 'Critical', ''):
            with self.subTest(severity=severity):
                assert_cli_error(self, self.add(severity=severity), 'Medium', 'Low', 'Nit')
                self.assertFalse(self.findings_file.exists())

    def test_a_ticket_that_is_not_two_digits_or_is_finish_is_refused_naming_the_option_and_writes_nothing(self):
        for ticket in ('5', '123', 'ab', '0x', 'finish'):
            with self.subTest(ticket=ticket):
                assert_cli_error(self, self.add(ticket=ticket), '--ticket')
                self.assertFalse(self.findings_file.exists())

    def test_an_option_value_with_a_line_break_is_refused_naming_the_option_and_writes_nothing(self):
        for option in ('ticket', 'lens', 'at', 'problem'):
            with self.subTest(option=option):
                value = '0\n2' if option == 'ticket' else 'one\ntwo'
                assert_cli_error(self, self.add(**{option: value}), f'--{option}')
                self.assertFalse(self.findings_file.exists())

    def test_an_option_value_with_a_privacy_problem_is_refused_naming_the_option_and_writes_nothing(self):
        for option in ('ticket', 'lens', 'at', 'problem'):
            with self.subTest(option=option):
                assert_cli_error(self, self.add(**{option: PRIVACY_PROBLEMS[0]}), f'--{option}')
                self.assertFalse(self.findings_file.exists())
        assert_cli_error(self, self.add(problem=PRIVACY_PROBLEMS[1]), '--problem')
        self.assertFalse(self.findings_file.exists())

    def test_a_line_the_file_already_holds_is_refused_naming_its_problem_and_the_file_is_unchanged(self):
        self.assertEqual(self.add()[0], 0)
        before = self.findings_file.read_bytes()
        assert_cli_error(self, self.add(), PROBLEM)
        self.assertEqual(self.findings_file.read_bytes(), before)

    def test_the_same_problem_at_another_ticket_is_a_new_line(self):
        self.assertEqual(self.add()[0], 0)
        code, out, err = self.add(ticket='03')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [LINE, LINE.replace('- 02 ', '- 03 ')])

    def test_a_missing_folder_is_refused_naming_it_and_writes_nothing(self):
        missing = self.root / 'missing'
        assert_cli_error(self, self.add(target=missing), str(missing))
        self.assertFalse(missing.exists())

    def test_a_folder_that_is_no_work_unit_is_refused_naming_it_and_writes_nothing(self):
        assert_cli_error(self, self.add(target=self.plain), 'anomaly: finding add: ', str(self.plain))
        self.assertFalse((self.plain / 'findings.md').exists())

    def test_a_findings_file_that_is_a_symbolic_link_is_refused_and_its_target_is_left_alone(self):
        outside = self.root / 'outside.md'
        write_text(outside, OTHER + '\n')
        try:
            os.symlink(outside, self.findings_file)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'cannot make a symlink here: {error}')
        assert_cli_error(self, self.add(), 'findings.md')
        self.assertEqual(outside.read_text(encoding='utf-8'), OTHER + '\n')

    def test_a_new_line_starts_on_its_own_line_in_the_line_ending_of_a_file_with_no_final_newline(self):
        before_other = OTHER.replace('03', '04')
        for ending, findings_text in (('\n', OTHER), ('\r\n', OTHER + '\r\n' + before_other)):
            with self.subTest(ending=ending):
                self.findings_file.write_bytes(findings_text.encode())
                code, out, err = self.add()
                self.assertEqual((code, err), (0, ''), out)
                self.assertEqual(self.findings_file.read_bytes(), (findings_text + ending + LINE + ending).encode())

    def test_a_findings_file_with_a_second_hard_link_is_refused_and_left_as_it_was(self):
        write_text(self.findings_file, OTHER + '\n')
        try:
            os.link(self.findings_file, self.root / 'second.md')
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'cannot make a hard link here: {error}')
        assert_cli_error(self, self.add(), 'findings.md')
        self.assertEqual(self.findings_file.read_bytes(), (OTHER + '\n').encode())


class FindingListTest(FindingCase):
    def list(self, *options, target=None):
        return run_cli('finding', 'list', str(target or self.folder), *options)

    def test_list_prints_medium_first_then_low_and_nit_newest_first_capped_by_limit_and_skips_other_lines(self):
        low1, med1 = entry('01', 'Low', 'low one'), entry('01', 'Medium', 'medium one')
        nit1, med2, low2 = entry('02', 'Nit', 'nit one'), entry('02', 'Medium', 'medium two'), entry('03', 'Low', 'low two')
        write_text(self.findings_file, '\n'.join([low1, med1, 'a note by hand', nit1, med2, '', low2]) + '\n')
        expected = [med2, med1, low2, nit1, low1]
        for limit in (1, 2, 3, 4, 5, 15):
            with self.subTest(limit=limit):
                code, out, err = self.list('--limit', str(limit))
                self.assertEqual((code, err), (0, ''), out)
                self.assertEqual(out.splitlines(), expected[:limit])

    def test_list_prints_nothing_and_exits_0_when_the_file_is_missing_or_holds_no_line(self):
        code, out, err = self.list('--limit', '5')
        self.assertEqual((code, out, err), (0, '', ''))
        for text in ('', '\n', 'only a note\n'):
            with self.subTest(text=text):
                write_text(self.findings_file, text)
                code, out, err = self.list('--limit', '5')
                self.assertEqual((code, out, err), (0, '', ''))

    def test_a_missing_or_invalid_limit_is_refused_naming_it(self):
        write_text(self.findings_file, LINE + '\n')
        assert_cli_error(self, self.list(), '--limit')
        for limit in ('0', '-1', 'abc', '1.5', ''):
            with self.subTest(limit=limit):
                assert_cli_error(self, self.list('--limit', limit), '--limit')

    def test_a_missing_folder_is_refused_naming_it(self):
        missing = self.root / 'missing'
        assert_cli_error(self, self.list('--limit', '5', target=missing), str(missing))

    def test_a_folder_that_is_no_work_unit_is_refused_naming_it(self):
        write_text(self.plain / 'findings.md', LINE + '\n')
        assert_cli_error(self, self.list('--limit', '5', target=self.plain), 'anomaly: finding list: ', str(self.plain))


if __name__ == '__main__':
    unittest.main()
