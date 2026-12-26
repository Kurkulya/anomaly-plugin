"""The "Eval spend" section of the digest: the list-price dollars of the paid bench sessions of one calendar
month, told by their scratch folder, against the `eval_month_usd` cap (default 75). And the check the bench
commands make against that cap before their first run."""
import contextlib
import io
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from anomaly_loop import constants, digest, eval_spend, metrics, paths
from anomaly_loop.records import RecordError
from tests.fixtures import (assistant, context, denied_writes, metrics_row, write_jsonl, write_metrics_rows,
                            write_text)
from tests.test_digest import DigestCase

RUN = '/tmp/anomaly-bench-ab12cd34'
SKILL = r'C:\Users\u\AppData\Local\Temp\anomaly-bench-skill-a_b_0123'
REPLAY = '/private/var/T/anomaly-replay-zz999999/repo'
NOON = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)


def session(name, folder, dollars, day='2026-12-05', unpriced=0, **fields):
    """A metrics row of one session in `folder`; dollars None writes no cost_usd, `unpriced` counts calls on a
    model with no price row."""
    if dollars is not None:
        calls = {'some-model': unpriced} if unpriced else {}
        fields['cost_usd'] = {'total': dollars, 'unpriced_calls_by_model': calls}
    return metrics_row(name, day, cwd=folder, **fields)


def spend_row(dollars, name='spent', day='2026-12-05', folder=RUN, **fields):
    """An eval session row that a refresh of the metrics keeps: it holds every core field of a row."""
    return session(name, folder, dollars, day=day, wall_min=30.0, **fields)


def write_eval_transcript(projects):
    """The transcript of one eval session of December 2026, dearer than one dollar, that no metrics row holds."""
    write_jsonl(projects / 'scratch' / 'unmeasured.jsonl', [assistant(
        '2026-12-05T10:00:00.000Z', 'unmeasured', model='claude-opus-5-5', inp=1_000_000, out=1000, cwd=RUN)])


def spends_in_first_run(runner, home):
    """`runner`, whose first run puts the eval spend of `home` over the default cap."""
    run = runner.run

    def spending(**kwargs):
        if not runner.calls:
            write_metrics_rows(home, [spend_row(82.40)])
        return run(**kwargs)

    runner.run = spending
    return runner


def refusal(command, amount, cap='75.00'):
    return (f'{command}: the eval cap of December 2026 is used up ({amount} of ${cap}); '
            'add --over-cap to run anyway')


class EvalSpendSectionTest(DigestCase):
    def section(self, rows, now=NOON):
        """The lines of the Eval spend block of the whole digest over these metrics rows; [] without the block."""
        write_metrics_rows(self.home, rows)
        return self.printed(now)

    def printed(self, now=NOON):
        lines = digest.render(context(self.home, now=now, today=now.date())) + ['']
        for start, line in enumerate(lines):
            if line.startswith('## Eval spend'):
                return lines[start:lines.index('', start)]
        return []

    def cap(self, value):
        write_text(self.home / 'profile.md', f'---\neval_month_usd: {value}\n---\n')

    def test_the_month_total_and_the_split_per_command_count_every_host_and_skip_a_broken_line(self):
        write_metrics_rows(self.home, [
            session('p', REPLAY, 11.52), session('s', SKILL, 9.77, host='antigravity'),
            session('r1', RUN, 50.0), session('r2', RUN, 2.86), session('old', RUN, 74.15, day='2026-11-30')])
        path = self.home / 'metrics.jsonl'
        write_text(path, '{broken\n' + path.read_text(encoding='utf-8'))
        self.assertEqual(self.printed(), [
            '## Eval spend: December 2026',
            '- $74.15 of $75.00 (99%) · bench run 52.86 · bench skill 9.77 · bench replay 11.52',
            '- last month: $74.15'])

    def test_a_spend_equal_to_or_above_the_cap_says_over_the_cap(self):
        others = [session('s', SKILL, 9.77), session('p', REPLAY, 11.52)]
        for rows, line in (
                ([session('r', RUN, 61.11), *others],
                 '- $82.40 of $75.00 (110%), over the cap · bench run 61.11 · bench skill 9.77 · bench replay 11.52'),
                ([session('r', RUN, 75.0)], '- $75.00 of $75.00 (100%), over the cap · bench run 75.00'),
                ([session('r', RUN, 74.99)], '- $74.99 of $75.00 (100%) · bench run 74.99'),
                ([session('r', RUN, 74.996)], '- $75.00 of $75.00 (100%), over the cap · bench run 75.00'),
                ([session('r', RUN, 61.11), *others, session('a', RUN, None), session('b', SKILL, None)],
                 '- at least $82.40 of $75.00 (110%), over the cap · bench run 61.11 · bench skill 9.77 '
                 '· bench replay 11.52 · 2 runs without a price')):
            with self.subTest(line=line):
                self.assertEqual(self.section(rows)[1:2], [line])

    def test_a_missing_price_makes_the_amount_at_least_and_counts_the_runs_and_keeps_their_known_dollars(self):
        rows = [session('r1', RUN, 40.0), session('r2', RUN, 12.86, unpriced=2),
                session('s', SKILL, 9.77), session('p', REPLAY, 11.52)]
        line = '- at least $74.15 of $75.00 (99%) · bench run 52.86 · bench skill 9.77 · bench replay 11.52'
        for more, ending in (([], ' · 1 run without a price'),
                             ([session('r3', RUN, None)], ' · 2 runs without a price')):
            with self.subTest(ending=ending):
                self.assertEqual(self.section(rows + more)[1:2], [line + ending])

    def test_the_last_month_line_shows_its_amount_at_least_or_none(self):
        now_rows = [session('r', RUN, 1.0)]
        for before, line in (
                ([session('o', RUN, 74.15, day='2026-11-01')], '- last month: $74.15'),
                ([session('o', RUN, 74.15, day='2026-11-01'), session('u', SKILL, None, day='2026-11-30')],
                 '- last month: at least $74.15'),
                ([session('o', RUN, 74.15, day='2026-10-31')], '- last month: none')):
            with self.subTest(line=line):
                self.assertEqual(self.section(now_rows + before)[2:], [line])

    def test_in_january_the_last_month_is_december_of_the_year_before(self):
        rows = [session('o', RUN, 3.0, day='2026-12-10'), session('r', RUN, 1.5, day='2027-01-02')]
        self.assertEqual(self.section(rows, now=datetime(2027, 1, 5, 12, tzinfo=timezone.utc)), [
            '## Eval spend: January 2027', '- $1.50 of $75.00 (2%) · bench run 1.50', '- last month: $3.00'])

    def test_with_eval_sessions_only_in_earlier_months_the_spend_is_zero_without_a_split(self):
        self.assertEqual(self.section([session('o', RUN, 9.0, day='2026-09-05')]), [
            '## Eval spend: December 2026', '- $0.00 of $75.00 (0%)', '- last month: none'])

    def test_only_a_scratch_folder_of_a_bench_command_counts_and_without_one_there_is_no_section(self):
        others = ('/w', '/tmp/anomaly-bench-notes', '/tmp/anomaly-bench-abcdefghi', '/tmp/anomaly-bench-ABCD1234',
                  '/tmp/anomaly-replay-abcd-123', '/tmp/my-anomaly-bench-abcd1234')
        rows = [session(f'x{number}', folder, 5.0) for number, folder in enumerate(others)]
        rows += [session('no-start', RUN, 5.0, first_ts=None), session('no-folder', None, 5.0)]
        self.assertEqual(self.section(rows), [])
        self.assertEqual(self.section(rows + [session('r', RUN, 1.0)])[1:],
                         ['- $1.00 of $75.00 (1%) · bench run 1.00', '- last month: none'])

    def test_a_session_at_23_30_local_on_the_last_day_counts_for_that_month(self):
        west = timezone(timedelta(hours=-11))
        late = session('r', RUN, 2.0, first_ts='2027-01-01T10:30:00.000Z', last_ts='2027-01-01T11:30:00.000Z')
        self.assertEqual(self.section([late], now=datetime(2026, 12, 31, 23, 45, tzinfo=west))[:2], [
            '## Eval spend: December 2026', '- $2.00 of $75.00 (3%) · bench run 2.00'])

    def test_the_cap_is_the_profile_value_and_dollars_have_a_comma_for_thousands(self):
        self.cap('1500')
        rows = [session('r', RUN, 600.10), session('s', SKILL, 474.05),
                session('a', RUN, 600.10, day='2026-11-05'), session('b', SKILL, 474.05, day='2026-11-05')]
        self.assertEqual(self.section(rows)[1:], [
            '- $1,074.15 of $1,500.00 (72%) · bench run 600.10 · bench skill 474.05', '- last month: $1,074.15'])

    def test_a_refused_profile_value_still_prints_the_section_with_the_default_cap(self):
        for value in ('0', '12.5', 'abc'):
            with self.subTest(value=value):
                self.cap(value)
                self.assertEqual(self.section([session('r', RUN, 1.0)])[1:2],
                                 ['- $1.00 of $75.00 (1%) · bench run 1.00'])


class CheckCapTest(unittest.TestCase):
    """`check_cap` over a scratch home, data folder and transcript folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home, self.data, self.projects = self.root / 'home', self.root / 'data', self.root / 'projects'
        self.home.mkdir()
        self.projects.mkdir()

    def check(self, command='bench run', projects=None):
        """(the refusal of one check, None when the call may go on; what it printed on standard error)."""
        out, err, refused = io.StringIO(), io.StringIO(), None
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                self.assertIsNone(eval_spend.check_cap(
                    command, home=self.home, data=self.data, host_name='claude', now=NOON, over_cap=False,
                    environ={paths.PROJECTS_ENV: str(projects or self.projects)}))
            except RecordError as error:
                refused = str(error)
        self.assertEqual(out.getvalue(), '')
        return refused, err.getvalue()

    def cap(self, value):
        write_text(self.home / 'profile.md', f'---\neval_month_usd: {value}\n---\n')

    def test_a_spend_of_this_month_at_or_above_the_cap_of_the_home_is_refused_and_below_it_may_go_on(self):
        split = [spend_row(61.11), spend_row(21.29, 'other', folder=SKILL, host='antigravity')]
        for command, rows, amount in (
                ('bench run', [spend_row(75.0)], '$75.00'),
                ('bench run', [spend_row(74.99)], None),
                ('bench run', [spend_row(74.996)], '$75.00'),
                ('bench skill', split, '$82.40'),
                ('bench replay', [*split, spend_row(None, 'unpriced')], 'at least $82.40'),
                ('bench run', [spend_row(82.40, day='2026-11-30')], None)):
            with self.subTest(command=command, amount=amount):
                write_metrics_rows(self.home, rows)
                path = self.home / 'metrics.jsonl'
                write_text(path, '{broken\n' + path.read_text(encoding='utf-8'))
                self.assertEqual(self.check(command), (amount and refusal(command, amount), ''))
        self.cap('100')
        write_metrics_rows(self.home, split)
        self.assertEqual(self.check(), (None, ''))

    def test_an_eval_session_that_only_the_transcripts_hold_counts_after_a_quiet_refresh(self):
        self.cap('1')
        write_eval_transcript(self.projects)
        refused, err = self.check()
        self.assertIn('the eval cap of December 2026 is used up', refused or '')
        self.assertEqual(err, '')

    def refreshed_with(self, unreadable):
        """A refresh of the metrics that could not read `unreadable` sessions."""
        result = {'unreadable': [(f'broken{number}', 'ValueError') for number in range(unreadable)]}
        return mock.patch.object(metrics, 'refresh', return_value=(result, None, None))

    def test_a_call_that_goes_on_says_on_one_line_why_the_amount_can_be_too_low(self):
        unpriced = [spend_row(None, 'u1'), spend_row(1.0, 'u2', unpriced=1)]
        for unreadable, rows, gaps in (
                (2, [spend_row(1.0)], '2 sessions not readable'),
                (1, [spend_row(1.0)], '1 session not readable'),
                (0, unpriced, '2 runs without a price'),
                (2, unpriced[:1], '2 sessions not readable, 1 run without a price'),
                (0, [spend_row(1.0), spend_row(None, 'old', day='2026-11-30')], None)):
            with self.subTest(gaps=gaps):
                write_metrics_rows(self.home, rows)
                line = f'eval spend: {gaps}; the amount can be too low\n' if gaps else ''
                with self.refreshed_with(unreadable):
                    self.assertEqual(self.check(), (None, line))

    def test_a_refused_call_does_not_say_that_the_amount_can_be_too_low(self):
        write_metrics_rows(self.home, [spend_row(82.40), spend_row(None, 'unpriced')])
        with self.refreshed_with(2):
            self.assertEqual(self.check(), (refusal('bench run', 'at least $82.40'), ''))

    def test_after_a_failed_refresh_a_missing_price_is_still_said_on_its_own_line(self):
        write_metrics_rows(self.home, [spend_row(None, 'unpriced')])
        self.assertEqual(self.check(projects=self.root / 'none'), (None, (
            'eval spend: not refreshed (the transcript folder is missing); using the last known numbers\n'
            'eval spend: 1 run without a price; the amount can be too low\n')))

    def assert_old_rows_judged(self, reason, **check):
        line = f'eval spend: not refreshed ({reason}); using the last known numbers\n'
        for dollars, refused in ((82.40, refusal('bench run', '$82.40')), (1.0, None)):
            with self.subTest(reason=reason, dollars=dollars):
                write_metrics_rows(self.home, [spend_row(dollars)])
                self.assertEqual(self.check(**check), (refused, line))

    def test_a_held_metrics_lock_is_said_and_the_known_rows_are_checked(self):
        write_text(self.home / 'metrics.lock', 'another-run')
        with mock.patch.object(constants, 'METRICS_LOCK_WAIT_SECONDS', 0.05):
            self.assert_old_rows_judged('another run holds the metrics lock')

    def test_a_read_only_home_is_said_on_native_windows_too_and_the_known_rows_are_checked(self):
        for platform in ('linux', 'win32'):
            with self.subTest(platform=platform), denied_writes(self.home, platform=platform):
                self.assert_old_rows_judged('the home is read-only')

    def test_a_missing_transcript_folder_is_said_and_the_known_rows_are_checked(self):
        self.assert_old_rows_judged('the transcript folder is missing', projects=self.root / 'none')

    def test_any_other_error_of_the_refresh_is_said_with_its_text_and_the_known_rows_are_checked(self):
        with mock.patch.object(metrics, 'scan', side_effect=RuntimeError('the scan broke')):
            self.assert_old_rows_judged('the scan broke')

    def test_an_error_of_the_lock_that_is_no_denial_is_said_with_its_text_and_the_known_rows_are_checked(self):
        with mock.patch.object(metrics, 'file_lock', side_effect=OSError(2, 'missing')):
            self.assert_old_rows_judged('[Errno 2] missing')

    def test_a_metrics_file_that_is_not_utf_8_text_refuses_the_call_with_that_error(self):
        path = self.home / 'metrics.jsonl'
        path.write_bytes(b'\xff\xfe\n')
        refused, _ = self.check()
        self.assertEqual(refused, f'{path}: not UTF-8 text')


if __name__ == '__main__':
    unittest.main()
