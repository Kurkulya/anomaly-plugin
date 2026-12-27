"""Tests for `held add` and `held close` (review-economy ticket 02): one finding line per call in `<folder>/held.md`,
the CLI in-process over a temporary folder, nothing written on a refusal. The refusals mirror those of `mr finish`
for `finish.md` (the privacy check, the symlink and hard link refusals, no line twice)."""
import os
import tempfile
import unittest
from pathlib import Path

from anomaly_loop import held
from tests.fixtures import assert_cli_error, run_cli, write_text

PRIVACY_PROBLEMS = ('write to jane.doe@example.com', 'see https://example.com/report?id=5')   # an email, a URL with a query
PROBLEM = 'the retry loop never stops'
FIX = 'cap the loop at three tries'
LINE = f'- 02 · Low · errors · fix · src/retry.py:41 — {PROBLEM} — fix: {FIX}'
OTHER = '- 03 · Nit · naming · fix · src/names.py:7 — a vague name — fix: rename it'
ASK = 'the owner picks the retry limit'


class HeldCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / '.anomaly' / 'unit'
        write_text(self.folder / 'stories.md', '# A unit\n')
        self.held_file = self.folder / 'held.md'
        self.plain = self.root / 'plain'   # a folder that exists and is no work unit
        self.plain.mkdir()

    def lines(self):
        return self.held_file.read_text(encoding='utf-8').splitlines()


class HeldAddTest(HeldCase):
    def add(self, *, target=None, ticket='02', severity='Low', lens='errors', at='src/retry.py:41', problem=PROBLEM,
            fix=FIX, kind='fix', ask=None):
        options = [] if kind is None else ['--kind', kind]
        if ask is not None:
            options += ['--ask', ask]
        return run_cli('held', 'add', str(target or self.folder), '--ticket', ticket, '--severity', severity,
                       '--lens', lens, '--at', at, '--problem', problem, '--fix', fix, *options)

    def test_add_creates_the_file_and_appends_the_line_in_the_fixed_shape(self):
        """AC-7, AC-1 and D-23: the kind stands after the lens."""
        self.assertFalse(self.held_file.exists())
        code, out, err = self.add()
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [LINE])
        code, out, err = self.add(ticket='03', severity='Nit', lens='naming', at='src/names.py:7',
                                  problem='a vague name', fix='rename it')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [LINE, OTHER])

    def test_a_missing_or_unknown_kind_is_refused_naming_the_option_and_writes_nothing(self):
        """AC-1."""
        for kind in (None, 'maybe', 'Fix', ''):
            with self.subTest(kind=kind):
                assert_cli_error(self, self.add(kind=kind), '--kind')
                self.assertFalse(self.held_file.exists())

    def test_kind_ask_takes_its_reason_at_the_end_of_the_line_and_the_two_wrong_pairings_are_refused(self):
        """AC-2, D-23, D-29."""
        code, out, err = self.add(kind='ask', ask=ASK)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [LINE.replace(' · fix · ', ' · ask · ') + f' — ask: {ASK}'])
        self.held_file.unlink()
        for change in (dict(kind='ask'), dict(kind='fix', ask=ASK)):
            with self.subTest(change=change):
                assert_cli_error(self, self.add(**change), '--ask')
                self.assertFalse(self.held_file.exists())

    def test_a_severity_other_than_low_or_nit_is_refused_naming_it_and_writes_nothing(self):
        """AC-8."""
        for severity in ('High', 'low'):
            with self.subTest(severity=severity):
                assert_cli_error(self, self.add(severity=severity), severity)
                self.assertFalse(self.held_file.exists())

    def test_a_medium_is_taken_only_with_kind_ask(self):
        """AC-3, D-12."""
        assert_cli_error(self, self.add(severity='Medium'), 'Medium', 'ask')
        self.assertFalse(self.held_file.exists())
        code, out, err = self.add(severity='Medium', kind='ask', ask=ASK)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [LINE.replace('Low', 'Medium').replace(' · fix · ', ' · ask · ') + f' — ask: {ASK}'])

    def test_the_ticket_finish_is_taken_beside_a_two_digit_number(self):
        """AC-31 (the held add half), D-41."""
        code, out, err = self.add(ticket='finish', kind='ask', ask=ASK)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [LINE.replace('- 02 ', '- finish ').replace(' · fix · ', ' · ask · ') + f' — ask: {ASK}'])

    def test_a_ticket_that_is_not_two_digits_is_refused_naming_the_option_and_writes_nothing(self):
        """AC-8."""
        for ticket in ('5', '123', 'ab', '0x'):
            with self.subTest(ticket=ticket):
                assert_cli_error(self, self.add(ticket=ticket), '--ticket', ticket)
                self.assertFalse(self.held_file.exists())

    def test_a_missing_folder_is_refused_naming_it_and_writes_nothing(self):
        """AC-8."""
        missing = self.root / 'missing'
        assert_cli_error(self, self.add(target=missing), str(missing))
        self.assertFalse(missing.exists())

    def test_a_line_the_file_already_holds_is_refused_and_the_file_is_unchanged(self):
        """AC-8."""
        self.assertEqual(self.add()[0], 0)
        before = self.held_file.read_bytes()
        assert_cli_error(self, self.add(), PROBLEM)
        self.assertEqual(self.held_file.read_bytes(), before)

    def test_text_with_a_privacy_problem_is_refused_naming_its_option_and_writes_nothing(self):
        """AC-8 (D-39)."""
        cases = (('--problem', dict(problem=PRIVACY_PROBLEMS[0])), ('--fix', dict(fix=PRIVACY_PROBLEMS[1])),
                 ('--ask', dict(kind='ask', ask=PRIVACY_PROBLEMS[0])))
        for option, change in cases:
            with self.subTest(option=option):
                assert_cli_error(self, self.add(**change), option)
                self.assertFalse(self.held_file.exists())

    def test_every_one_line_option_is_checked_for_privacy_and_writes_nothing(self):
        """AC-8 (D-39): the options beside --problem and --fix."""
        for option in ('ticket', 'lens', 'at'):
            with self.subTest(option=option):
                assert_cli_error(self, self.add(**{option: PRIVACY_PROBLEMS[0]}), f'--{option}')
                self.assertFalse(self.held_file.exists())

    def test_a_line_that_ends_in_an_ending_is_refused_naming_it_and_writes_nothing(self):
        """AC-8, and the Amended decision line (Q3): `held close` would refuse that line."""
        for ending in ('open: later', 'dropped: not worth it', 'fixed abc1234', 'accepted: fine', 'later: me, 2026-12-20 redo'):
            with self.subTest(ending=ending):
                assert_cli_error(self, self.add(fix=f'x · {ending}'), ending)
                self.assertFalse(self.held_file.exists())

    def test_a_closed_line_cannot_be_added_again_as_an_open_line(self):
        """AC-8."""
        self.assertEqual(self.add()[0], 0)
        self.assertEqual(run_cli('held', 'close', str(self.folder), '1', '--fixed', 'abc1234')[0], 0)
        before = self.held_file.read_bytes()
        assert_cli_error(self, self.add(), PROBLEM)
        self.assertEqual(self.held_file.read_bytes(), before)

    def test_a_folder_that_is_no_work_unit_is_refused_naming_it_and_writes_nothing(self):
        """AC-8."""
        assert_cli_error(self, self.add(target=self.plain), 'anomaly: held add: ', str(self.plain))
        self.assertFalse((self.plain / 'held.md').exists())

    def test_a_held_file_that_is_a_symbolic_link_is_refused_and_its_target_is_left_alone(self):
        """AC-8 (D-39)."""
        outside = self.root / 'outside.md'
        write_text(outside, OTHER + '\n')
        try:
            os.symlink(outside, self.held_file)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'cannot make a symlink here: {error}')
        assert_cli_error(self, self.add(), 'held.md')
        self.assertEqual(outside.read_text(encoding='utf-8'), OTHER + '\n')

    def test_a_held_file_with_a_second_hard_link_is_refused_and_left_as_it_was(self):
        """AC-8 (D-39)."""
        write_text(self.held_file, OTHER + '\n')
        try:
            os.link(self.held_file, self.root / 'second.md')
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'cannot make a hard link here: {error}')
        assert_cli_error(self, self.add(), 'held.md')
        self.assertEqual(self.held_file.read_bytes(), (OTHER + '\n').encode())


class HeldCloseTest(HeldCase):
    def setUp(self):
        super().setUp()
        write_text(self.held_file, LINE + '\n' + OTHER + '\n')

    def close(self, number, *options):
        return run_cli('held', 'close', str(self.folder), str(number), *options)

    def test_close_ends_the_nth_line_with_fixed_dropped_accepted_or_later(self):
        """AC-12, AC-19, D-20."""
        code, out, err = self.close(1, '--fixed', 'abc1234')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [f'{LINE} · fixed abc1234', OTHER])
        code, out, err = self.close(2, '--dropped', 'not worth it')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [f'{LINE} · fixed abc1234', f'{OTHER} · dropped: not worth it'])
        for option, ending in (('--accepted', 'accepted: the owner agrees'), ('--later', 'later: me, 2026-12-20 redo it')):
            with self.subTest(option=option):
                write_text(self.held_file, LINE + '\n' + OTHER + '\n')
                code, out, err = self.close(2, option, ending.split(': ', 1)[1])
                self.assertEqual((code, err), (0, ''), out)
                self.assertEqual(self.lines(), [LINE, f'{OTHER} · {ending}'])

    def test_open_is_no_longer_an_option_and_writes_nothing(self):
        """AC-19."""
        before = self.held_file.read_bytes()
        assert_cli_error(self, self.close(1, '--open', 'needs a decision'), '--open')
        self.assertEqual(self.held_file.read_bytes(), before)

    def test_an_old_open_ending_is_replaced_once_and_any_other_ending_is_refused(self):
        """AC-20, D-24."""
        write_text(self.held_file, f'{LINE} · open: needs a decision\n{OTHER}\n')
        code, out, err = self.close(1, '--accepted', 'the owner agrees')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [f'{LINE} · accepted: the owner agrees', OTHER])
        before = self.held_file.read_bytes()
        assert_cli_error(self, self.close(1, '--dropped', 'changed my mind'), 'already has an ending')
        self.assertEqual(self.held_file.read_bytes(), before)
        write_text(self.held_file, f'{LINE} · open: needs a decision\n')
        self.assertEqual(self.close(1, '--fixed', 'abc1234')[0], 0)
        self.assertEqual(self.lines(), [f'{LINE} · fixed abc1234'])

    def test_a_number_with_no_line_is_refused_naming_it_and_writes_nothing(self):
        """AC-13."""
        before = self.held_file.read_bytes()
        for number in (0, 3):
            with self.subTest(number=number):
                assert_cli_error(self, self.close(number, '--fixed', 'abc1234'), str(number))
                self.assertEqual(self.held_file.read_bytes(), before)

    def test_a_blank_line_is_refused_but_an_odd_shaped_line_can_be_closed(self):
        """AC-13: a blank line is no finding; a line of another shape is listed raw by mr body, so it must stay closable."""
        write_text(self.held_file, LINE + '\n\nnote: odd shape\n')
        before = self.held_file.read_bytes()
        assert_cli_error(self, self.close(2, '--dropped', 'blank'), 'line 2')
        self.assertEqual(self.held_file.read_bytes(), before)
        self.assertEqual(self.close(3, '--dropped', 'not a finding')[0], 0)
        self.assertEqual(self.lines(), [LINE, '', 'note: odd shape · dropped: not a finding'])

    def test_fixed_replaces_an_accepted_or_later_ending(self):
        for ending in ('accepted: the owner agrees', 'later: me, 2026-12-20 redo it'):
            with self.subTest(ending=ending):
                write_text(self.held_file, f'{LINE} · {ending}\n{OTHER}\n')
                code, out, err = self.close(1, '--fixed', 'abc1234')
                self.assertEqual((code, err), (0, ''), out)
                self.assertEqual(self.lines(), [f'{LINE} · fixed abc1234', OTHER])

    def test_a_line_that_already_has_an_ending_is_refused_and_writes_nothing(self):
        """AC-13."""
        answers = (('--dropped', 'changed my mind'), ('--accepted', 'the owner agrees'),
                   ('--later', 'me, 2026-12-20 redo it'))
        every = (('--fixed', 'def4567'), *answers)
        cases = (('accepted: fine', answers), ('later: me, 2026-12-20 redo it', answers),
                 ('fixed abc1234', every), ('dropped: not worth it', every))
        for ending, refused in cases:
            write_text(self.held_file, f'{LINE} · {ending}\n{OTHER}\n')
            before = self.held_file.read_bytes()
            for options in refused:
                with self.subTest(ending=ending, options=options):
                    assert_cli_error(self, self.close(1, *options), 'already has an ending')
                    self.assertEqual(self.held_file.read_bytes(), before)

    def test_a_spaced_fixed_value_is_an_ending_too_and_a_second_close_is_refused(self):
        """AC-13."""
        write_text(self.held_file, LINE + '\n')
        self.assertEqual(self.close(1, '--fixed', 'abc 123')[0], 0)
        before = self.held_file.read_bytes()
        for options in (('--dropped', 'changed my mind'), ('--fixed', 'def4567')):
            with self.subTest(options=options):
                assert_cli_error(self, self.close(1, *options))
                self.assertEqual(self.held_file.read_bytes(), before)

    def test_a_missing_folder_is_refused_naming_it(self):
        """AC-13."""
        missing = self.root / 'missing'
        assert_cli_error(self, run_cli('held', 'close', str(missing), '1', '--fixed', 'abc1234'), str(missing))
        self.assertFalse(missing.exists())

    def test_a_folder_that_is_no_work_unit_is_refused_naming_it(self):
        """AC-13."""
        write_text(self.plain / 'held.md', LINE + '\n')
        assert_cli_error(self, run_cli('held', 'close', str(self.plain), '1', '--fixed', 'abc1234'),
                         'anomaly: held close: ', str(self.plain))
        self.assertEqual((self.plain / 'held.md').read_text(encoding='utf-8'), LINE + '\n')

    def test_a_reason_with_a_privacy_problem_is_refused_naming_its_option_and_writes_nothing(self):
        """AC-13 (D-39)."""
        before = self.held_file.read_bytes()
        for option in ('--fixed', '--dropped', '--accepted', '--later'):
            with self.subTest(option=option):
                assert_cli_error(self, self.close(1, option, PRIVACY_PROBLEMS[0]), option)
                self.assertEqual(self.held_file.read_bytes(), before)

    def test_a_held_file_that_is_a_symbolic_link_is_refused_and_its_target_is_left_alone(self):
        """AC-13 (D-39)."""
        outside = self.root / 'outside.md'
        write_text(outside, LINE + '\n')
        self.held_file.unlink()
        try:
            os.symlink(outside, self.held_file)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'cannot make a symlink here: {error}')
        assert_cli_error(self, self.close(1, '--fixed', 'abc1234'), 'held.md')
        self.assertEqual(outside.read_text(encoding='utf-8'), LINE + '\n')

    def test_a_planted_temporary_file_that_is_a_symbolic_link_is_not_followed(self):
        """AC-13 (D-39)."""
        outside = self.root / 'outside.md'
        write_text(outside, 'keep\n')
        try:
            os.symlink(outside, self.held_file.with_name('held.md.tmp'))
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'cannot make a symlink here: {error}')
        code, out, err = self.close(1, '--fixed', 'abc1234')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [f'{LINE} · fixed abc1234', OTHER])
        self.assertEqual(outside.read_text(encoding='utf-8'), 'keep\n')

    def test_none_or_more_than_one_of_the_four_options_is_refused_and_writes_nothing(self):
        """AC-13, AC-19."""
        before = self.held_file.read_bytes()
        cases = ((), ('--fixed', 'abc1234', '--dropped', 'no'), ('--dropped', 'no', '--accepted', 'yes'),
                 ('--accepted', 'yes', '--later', 'me, 2026-12-20 redo'),
                 ('--fixed', 'abc1234', '--dropped', 'no', '--accepted', 'yes', '--later', 'me, 2026-12-20 redo'))
        for options in cases:
            with self.subTest(options=options):
                assert_cli_error(self, self.close(1, *options))
                self.assertEqual(self.held_file.read_bytes(), before)


class OpenFindingsTest(unittest.TestCase):
    def test_lines_with_no_answer_are_open_and_accepted_or_later_lines_are_not(self):
        """D-24: a Medium ask line and a kind-less old line with no ending are open; accepted and later end a line."""
        medium = '- 01 · Medium · errors · ask · src/a.py:3 — the limit is unclear — fix: pick one — ask: the owner picks'
        old = '- 02 · Low · naming · src/b.py:9 — a vague name — fix: rename it'
        accepted = f'{LINE} · accepted: the owner keeps it'
        later = f'{OTHER} · later: me, 2026-12-20 redo'
        lines = [(body, '\n') for body in (medium, old, accepted, later)]
        self.assertEqual(held.open_findings(lines), [('01', 'the limit is unclear'), ('02', 'a vague name')])

    def test_an_answered_odd_line_with_a_blank_text_is_not_listed(self):
        """A line of another shape with no text before its ending gives nothing, as open_findings gives nothing."""
        lines = [('  · accepted: x', '\n'), ('- odd line · accepted: y', '\n')]
        self.assertEqual(held.answered_findings(lines), [(None, 'odd line', 'accepted: y')])


if __name__ == '__main__':
    unittest.main()
