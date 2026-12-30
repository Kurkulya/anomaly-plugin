"""Tests for `conduct` helpers (`wave_counts`, `wave_lines`, and `conduct next <work unit folder> --json`).
The fixture unit is a folder `.anomaly/<unit>/` with tickets, and the test home holds `work-units.jsonl` and
`metrics.jsonl` as the worklog tests build them (the unit folder's name is the work unit name)."""
import contextlib
import io
import json
import re
import shutil
import unittest
from datetime import date

from anomaly_loop import cli, conduct, files, frontier, unit_report
from tests import test_progress, test_worklog
from tests.fixtures import assert_cli_error, run_cli, write_text
from tests.test_check import slice_ticket
from tests.test_frontier import stories_text, without_line

LABELS = ('done', 'failed', 'open', 'next', 'cost', 'conflict fixes')

# The JSON of `conduct next <unit folder> --json [--context <k>]` (ticket 03): the field names and values the
# tests read. A start is `{schema, action: start, reason, tickets: [{ticket, reason}]}`; a question is
# `{schema, action: ask_user, stop, reason}`; the other actions hold `schema`, `action` and `reason` (`finish` may
# add `ready`); every object may end with `clear_rule: missing`.
SCHEMA, ACTION, REASON = 'schema', 'action', 'reason'
TICKETS, TICKET, STOP = 'tickets', 'ticket', 'stop'
IN_PROGRESS = 'in_progress'   # the `stop` of a question about a ticket that is already running
START, WAIT, FRESH_SESSION, ASK_USER, FINISH = 'start', 'wait', 'fresh_session', 'ask_user', 'finish'
DONE, AT = 'done', 'at'   # the action of a unit whose MR is ready on the current tip (D-56); the time field of `fresh_session` (D-67)
READY, STALE = 'ready', 'stale'   # the field of a `finish` whose `Ready:` line is not its branch's tip, and its value (D-56, Amended)
REPORT, REPORT_ERROR = 'report', 'report_error'   # the stop report of `conduct next` and its error text (AC-9, AC-10)
MERGED_LINE = 'merged_line'   # the field `--merged <NN>` adds, after the report fields and before `clear_rule`
CLEAR_RULE, MISSING = 'clear_rule', 'missing'   # the last key of every object when no allow entry matches the clear tool (D-6, D-13)
CLEAR_TOOL = 'mcp__ccd_session_mgmt__clear_session'
CLEAR_SERVER = 'mcp__ccd_session_mgmt'
FRESH_LINE = '2026-10-24 12:30 conduct: fresh session\n'   # the line `log add <unit> --stage conduct 'fresh session'` writes
FRESH_AT = '2026-10-24 12:30'
CONTEXT_LIMIT = 300000   # at this many tokens or more the context stop applies (D-7)


def has_count(line, number):
    """True when `number` stands alone in `line` as a whole number."""
    return re.search(rf'(?<![\d.]){number}(?![\d.])', line) is not None


class WaveReportTest(test_worklog.ReportCase):
    def unit(self, tickets):
        """The folder of the fixture unit; `tickets` maps a file stem (`02-bravo`) to its text."""
        folder = self.root / '.anomaly' / self.UNIT
        write_text(folder / 'stories.md', stories_text(1))
        for stem, text in tickets.items():
            write_text(folder / 'tickets' / f'{stem}.md', text)
        return folder

    def wave_tickets(self):
        """One ticket of each kind: done, in progress with no Result line, startable, blocked by the running one."""
        return {
            '01-alpha': slice_ticket('01', status='done'),
            '02-bravo': slice_ticket('02', blocked='01', status='in-progress'),
            '03-charlie': slice_ticket('03', blocked='01'),
            '04-delta': slice_ticket('04', blocked='02'),
        }

    def wave_lines_of(self, folder):
        return conduct.wave_lines(folder, self.home)

    def cost_of_report(self):
        return unit_report.cost_line(unit_report.read_report(self.home, self.UNIT))

    def test_wave_lines_builds_six_lines_labelled_done_failed_open_next_cost_conflict_fixes_with_the_counts(self):
        """Alpha is done; bravo is in progress with no Result line, so failed; charlie can start; delta waits. With no
        log.md no merged ticket needed a conflict fix."""
        self.write_files()
        lines = self.wave_lines_of(self.unit(self.wave_tickets()))
        self.assertEqual(len(lines), 6, lines)
        for line, label in zip(lines, LABELS):
            self.assertTrue(line.startswith(label), (label, line))
        done, failed, opened, following, _, conflicts = lines
        self.assertEqual(conflicts, 'conflict fixes: 0 of 1 merged tickets')
        self.assertTrue(has_count(done, 1), done)
        self.assertTrue(has_count(failed, 1) and 'bravo' in failed, failed)
        self.assertTrue(has_count(opened, 2) and 'charlie' in opened and 'delta' in opened, opened)
        self.assertNotIn('bravo', opened)
        self.assertTrue('charlie' in following, following)
        for other in ('alpha', 'bravo', 'delta'):
            self.assertNotIn(other, following)

    def test_wave_counts_returns_done_failed_open_and_next_as_data(self):
        """D-21: `conduct.wave_counts(tickets, entries)` takes what `frontier.read(folder)` returns and returns a
        dict: `done` the number of done tickets, `failed`, `open` and `next` lists of `NN-slug` stems in ticket
        order. Alpha is done; bravo runs with no Result line; charlie can start; delta waits for bravo."""
        tickets, entries = frontier.read(self.unit(self.wave_tickets()))
        self.assertEqual(conduct.wave_counts(tickets, entries),
                         {'done': 1, 'failed': ['02-bravo'], 'open': ['03-charlie', '04-delta'],
                          'next': ['03-charlie']})

    def test_an_in_progress_ticket_with_a_result_line_is_open_and_not_failed(self):
        """Failed is in progress with no Result line; with one the ticket stays in open."""
        self.write_files()
        tickets = self.wave_tickets()
        tickets['02-bravo'] = slice_ticket('02', blocked='01', status='in-progress', body='Result: branch · sha\n')
        lines = self.wave_lines_of(self.unit(tickets))
        done, failed, opened = lines[:3]
        self.assertTrue(has_count(failed, 0) and 'bravo' not in failed, failed)
        self.assertTrue(has_count(opened, 3) and 'bravo' in opened, opened)
        self.assertTrue(has_count(done, 1), done)

    def test_a_unit_with_no_startable_ticket_says_none_for_next(self):
        """Bravo runs and charlie waits for it, so nothing can start and next names no ticket."""
        self.write_files()
        tickets = self.wave_tickets()
        del tickets['04-delta']
        tickets['03-charlie'] = slice_ticket('03', blocked='02')
        lines = self.wave_lines_of(self.unit(tickets))
        self.assertEqual(len(lines), 6, lines)
        self.assertTrue('none' in lines[3] and not any(name in lines[3] for name in ('alpha', 'bravo', 'charlie')),
                        lines[3])

    def test_the_cost_line_is_unit_report_cost_line_for_the_unit_and_home(self):
        self.write_files()
        lines = self.wave_lines_of(self.unit(self.wave_tickets()))
        self.assertEqual(lines[4], self.cost_of_report())

    def test_a_unit_with_no_measured_session_still_builds_six_lines_and_its_cost_line(self):
        self.write_files([self.line('build', 'sess-delta', '16:12', started='16:02', ticket='01')], weighted={})
        folder = self.unit({'01-alpha': slice_ticket('01', status='done'), '02-bravo': slice_ticket('02', blocked='01')})
        lines = self.wave_lines_of(folder)
        self.assertEqual(len(lines), 6, lines)
        for line, label in zip(lines, LABELS):
            self.assertTrue(line.startswith(label), (label, line))
        self.assertTrue(has_count(lines[1], 0), lines[1])
        self.assertEqual(lines[4], self.cost_of_report())

    def test_a_unit_with_no_work_unit_line_raises_no_unit_lines_naming_the_unit(self):
        with self.assertRaises(unit_report.NoUnitLines) as caught:
            self.wave_lines_of(self.unit(self.wave_tickets()))
        self.assertIn(self.UNIT, str(caught.exception))

    def test_a_ticket_without_a_blocked_by_line_raises_record_error_naming_the_ticket(self):
        self.write_files()
        tickets = self.wave_tickets()
        tickets['03-charlie'] = without_line(tickets['03-charlie'], 'Blocked by')
        with self.assertRaises(files.RecordError) as caught:
            self.wave_lines_of(self.unit(tickets))
        self.assertIn('03-charlie', str(caught.exception))


def touching(number, line, **kwargs):
    """A startable ticket (or the kind `kwargs` give) whose `Touches:` line is `line`, written as in a real
    ticket: paths in backticks or bare, notes in brackets that hold commas and backticks, `X and Y (note)`."""
    return slice_ticket(number, body=f'Touches: {line}\n', **kwargs)


class RegistryTest(unittest.TestCase):
    def test_conduct_is_registered_with_only_the_next_action_and_status_is_refused(self):
        """AC-1 (D-9): `conduct status` is removed."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(['conduct', '--help'], environ={})
        with self.subTest('help'):
            self.assertEqual(sorted(re.findall(r'^ {4}([\w-]+)\s{2,}\S', out.getvalue(), re.M)), ['next'])
        with self.subTest('refused'):
            assert_cli_error(self, run_cli('conduct', 'status', '.'), 'invalid choice', 'status')


class ConductNextTest(test_progress.ProgressCase):
    """`conduct next <unit folder> --json` (AC-18 to AC-22): the unit is the folder."""

    def independent_wave(self):
        """Alpha is done, bravo and delta can start and touch different files, charlie waits for bravo."""
        return {
            '01-alpha': slice_ticket('01', status='done'),
            '02-bravo': touching('02', '`src/bravo.py` (`register`, new `next` action, readers, reused)'),
            '03-charlie': touching('03', '`src/charlie.py`', blocked='02'),
            '04-delta': touching('04', 'src/delta.py and src/more.py (`parse`, new `next` action, readers, reused)'),
        }

    def run_next(self, *extra):
        return run_cli('conduct', 'next', str(self.folder), '--json', '--home', str(self.home), *extra)

    def decision(self, *extra):
        """The parsed JSON object of a clean run: one line on stdout, nothing on stderr."""
        code, out, err = self.run_next(*extra)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(len(out.splitlines()), 1, out)
        return json.loads(out)

    def assert_keys(self, found, *keys, after_report=()):
        """The object's keys are `keys`, then `report`, then `after_report`, then `clear_rule` last, with the value
        `missing` (the test repo has no allow entry for the clear tool unless the test writes one)."""
        self.assertEqual(list(found), [*keys, REPORT, *after_report, CLEAR_RULE], found)
        self.assertEqual(found[CLEAR_RULE], MISSING)

    def write_allow(self, *entries):
        """The repo's `.claude/settings.local.json` with these `permissions.allow` entries."""
        write_text(self.repo.root / '.claude' / 'settings.local.json', json.dumps({'permissions': {'allow': list(entries)}}))

    def write_profile(self, *lines):
        write_text(self.home / 'profile.md', '\n'.join(['---', *lines, '---', '']))

    def write_user_stops(self, **stops):
        self.write_profile('user_stops:', *(f'  {name}: {value}' for name, value in stops.items()))

    def apart(self, number, **kwargs):
        """A ticket that touches its own file, so it shares nothing with another."""
        return touching(number, f'`src/part{number}.py`', **kwargs)

    def only_these(self, tickets):
        """Replace the unit's tickets with `tickets`."""
        shutil.rmtree(self.folder / 'tickets', ignore_errors=True)
        self.unit(tickets)

    def started(self, *extra):
        """The ticket names of a `start`, in the order printed."""
        found = self.decision(*extra)
        self.assertEqual(found[ACTION], START, found)
        return [entry[TICKET] for entry in found[TICKETS]]

    def commit_on(self, branch, name):
        """A new commit on `branch` (made the current branch, born by this call when new); returns its id."""
        self.repo.git('symbolic-ref', 'HEAD', f'refs/heads/{branch}')
        self.repo.write(f'{name}.txt', f'{name}\n')
        return self.repo.commit([f'{name}.txt'], f'chore: {name}', date(2026, 10, 1))

    def all_done(self):
        """Two done tickets."""
        self.unit({'01-alpha': slice_ticket('01', status='done'), '02-bravo': slice_ticket('02', status='done')})

    def write_ready(self, sha, branch=None):
        """The unit's mr.md as `mr put` and `mr ready` leave it: the `MR:` line, and a `Ready: <sha> <branch>` line
        when given a sha (with no branch, the line holds only the sha)."""
        write_text(self.folder / 'mr.md', 'MR: https://example.invalid/group/project/-/merge_requests/7\n'
                   + (f'Ready: {" ".join(filter(None, (sha, branch)))}\n' if sha else ''))

    def setUp(self):
        super().setUp()
        self.write_files()

    def test_it_prints_one_json_object_with_schema_2_an_action_and_a_reason(self):
        """AC-18."""
        self.unit(self.independent_wave())
        found = self.decision()
        self.assertEqual(found[SCHEMA], 2)
        self.assertEqual(found[ACTION], START)
        self.assertTrue(found[REASON], found)

    def test_the_report_field_holds_the_six_wave_lines(self):
        """With nothing running, the lines are the ones `conduct.wave_lines` builds for the same unit and home."""
        self.unit(self.wave_tickets())
        found = self.decision()
        self.assertEqual(found[SCHEMA], 2)
        expected = conduct.wave_lines(self.folder, self.home)
        self.assertEqual(len(expected), 6, expected)
        self.assertEqual(found[REPORT], expected)

    def test_in_the_report_a_running_ticket_is_open_and_a_stopped_one_failed_and_neither_is_next(self):
        """Alpha is done. A ticket `--running` names counts under open, under failed when `--stopped` names it too,
        whatever its status; an in-progress ticket that is not named keeps counting as failed."""
        both = '03-charlie, 04-delta'
        for label, bravo, extra, failed, opened, following in (
                ('nothing running', '', (), '1 (02-bravo)', f'2 ({both})', both),
                ('a running one', '', ('--running', '02'), '0', f'3 (02-bravo, {both})', both),
                ('running before it is in progress', '', ('--running', '02,03'), '0', f'3 (02-bravo, {both})',
                 '04-delta'),
                ('another one running', '', ('--running', '03'), '1 (02-bravo)', f'2 ({both})', '04-delta'),
                ('a stopped one', '', ('--running', '02', '--stopped', '02'), '1 (02-bravo)', f'2 ({both})', both),
                ('a stopped one with a Result line', 'Result: branch · sha\n', ('--running', '02', '--stopped', '02'),
                 '1 (02-bravo)', f'2 ({both})', both),
                ('stopped before it is in progress', '', ('--running', '02,03', '--stopped', '03'), '1 (03-charlie)',
                 '2 (02-bravo, 04-delta)', '04-delta')):
            with self.subTest(label):
                self.only_these({'01-alpha': self.apart('01', status='done'),
                                 '02-bravo': slice_ticket('02', status='in-progress',
                                                          body=f'Touches: `src/part02.py`\n{bravo}'),
                                 '03-charlie': self.apart('03'), '04-delta': self.apart('04')})
                self.assertEqual(self.decision(*extra)[REPORT][:4],
                                 ['done: 1', f'failed: {failed}', f'open: {opened}', f'next: {following}'])

    def test_the_last_report_line_counts_the_done_tickets_with_a_conduct_conflict_line_once_each(self):
        """A line of a ticket that is not done, a `build` line and a conduct line with more text do not count."""
        self.unit({'01-alpha': self.apart('01', status='done'), '02-bravo': self.apart('02', status='done'),
                   '03-charlie': self.apart('03', status='done'), '04-delta': self.apart('04')})
        counted = ('2026-10-01 09:00 conduct: conflict 01-alpha\n'
                   '2026-10-01 10:00 conduct: conflict 01-alpha\n'
                   '2026-10-01 11:00 conduct: conflict 04-delta\n'
                   '2026-10-01 12:00 build: conflict 02-bravo\n'
                   '2026-10-01 13:00 conduct: conflict 03-charlie again\n')
        for label, text, number in (('no log.md', None, 0), ('one ticket', counted, 1),
                                    ('two tickets', counted + '2026-10-01 14:00 conduct: conflict 02-bravo\n', 2)):
            with self.subTest(label):
                if text is not None:
                    write_text(self.folder / 'log.md', text)
                self.assertEqual(self.decision()[REPORT][5], f'conflict fixes: {number} of 3 merged tickets')

    def test_merged_adds_the_merged_line_with_the_done_count_the_running_and_the_started_tickets(self):
        """`running` is in ticket order, holds a stopped ticket and no done one; `started` is in the order of the
        action's tickets (the longest chain first); an empty part is left out."""
        done, run = {'status': 'done'}, {'status': 'in-progress'}
        two_running = {'01-alpha': done, '02-bravo': run, '03-charlie': run, '04-delta': {'blocked': '02'}}
        for label, tickets, merged, extra, action, line in (
                ('running and started', {'01-alpha': done, '02-bravo': run, '03-charlie': {}, '04-delta': {},
                                         '05-echo': {'blocked': '04'}},
                 '01', ('--running', '02'), START, 'merged 01-alpha · 1/5 done · running 02 · started 04, 03'),
                ('only running', two_running, '01', ('--running', '03,02'), WAIT,
                 'merged 01-alpha · 1/4 done · running 02, 03'),
                ('a stopped one', two_running, '01', ('--running', '02,03', '--stopped', '03'), WAIT,
                 'merged 01-alpha · 1/4 done · running 02, 03'),
                ('every running one stopped', two_running, '01', ('--running', '02,03', '--stopped', '02,03'), ASK_USER,
                 'merged 01-alpha · 1/4 done · running 02, 03'),
                ('only started', {'01-alpha': done, '02-bravo': done, '03-charlie': {}}, '02', (), START,
                 'merged 02-bravo · 2/3 done · started 03'),
                ('a finished unit', {'01-alpha': done, '02-bravo': done}, '02', (), FINISH,
                 'merged 02-bravo · 2/2 done'),
                ('a question', {'01-alpha': done, '02-bravo': {'status': 'ready-for-human'}}, '01', (), ASK_USER,
                 'merged 01-alpha · 1/2 done'),
                ('done tickets named as running', {'01-alpha': done, '02-bravo': done, '03-charlie': run,
                                                   '04-delta': {'blocked': '03'}},
                 '01', ('--running', '01,02,03'), WAIT, 'merged 01-alpha · 2/4 done · running 03')):
            with self.subTest(label):
                self.only_these({stem: self.apart(stem[:2], **kwargs) for stem, kwargs in tickets.items()})
                found = self.decision('--merged', merged, *extra)
                self.assertEqual((found[ACTION], found.get(MERGED_LINE)), (action, line), found)

    def test_the_merged_line_says_conflict_fixed_only_for_a_conduct_conflict_line_of_that_ticket(self):
        self.unit({'01-alpha': self.apart('01', status='done'), '02-bravo': self.apart('02', status='done'),
                   '03-charlie': self.apart('03')})
        for label, text, mark in (
                ('its line', 'conduct: conflict 02-bravo', ' (conflict fixed)'),
                ('the line of another ticket', 'conduct: conflict 01-alpha', ''),
                ('a build line', 'build: conflict 02-bravo', ''),
                ('a conduct line with more text', 'conduct: conflict 02-bravo again', '')):
            with self.subTest(label):
                write_text(self.folder / 'log.md', f'2026-10-01 09:00 {text}\n')
                self.assertEqual(self.decision('--merged', '02').get(MERGED_LINE),
                                 f'merged 02-bravo{mark} · 2/3 done · started 03')

    def test_a_merged_value_that_is_not_the_number_of_a_done_ticket_exits_2_naming_it(self):
        """The check comes before any step, a red tip included."""
        self.unit({'01-alpha': self.apart('01', status='done'), '02-bravo': self.apart('02', status='done'),
                   '03-charlie': self.apart('03', status='in-progress')})
        self.assertIn(MERGED_LINE, self.decision('--merged', '01'))   # the option itself is read
        for label, extra, value in (('not done', (), '03'), ('no ticket file', (), '97'), ('one digit', (), '7'),
                                    ('not a number', (), 'x'), ('two numbers', (), '01,02'), ('empty', (), ''),
                                    ('not done, with a red tip', ('--red',), '03')):
            with self.subTest(label):
                result = self.run_next('--merged', value, *extra)
                assert_cli_error(self, result, '--merged', value)
                self.assertNotIn('unrecognized', result[2])
                self.assertEqual(result[1], '')

    def test_two_blockers_with_no_reasons_hold_a_ticket_until_both_are_done(self):
        for status, startable in (('ready-for-agent', ['03-charlie']), ('done', ['02-bravo'])):
            with self.subTest(third=status):
                self.unit({'01-alpha': slice_ticket('01', status='done'),
                           '02-bravo': slice_ticket('02', blocked='01, 03'),
                           '03-charlie': slice_ticket('03', status=status)})
                found = self.decision()
                self.assertEqual([entry[TICKET] for entry in found[TICKETS]], startable)

    def test_a_unit_with_no_worklog_line_still_prints_its_step_with_report_null_and_the_error(self):
        """AC-10: the step is the start of the unit; the worklog is empty, so no report can be read."""
        self.write_files([])
        self.unit(self.independent_wave())
        found = self.decision()
        self.assertEqual((found[SCHEMA], found[ACTION]), (2, START))
        self.assertIsNone(found[REPORT])
        self.assertEqual(found[REPORT_ERROR], 'no lines for work unit')

    def test_a_home_file_that_is_not_utf8_still_prints_the_step_with_report_null_and_the_error_naming_it(self):
        """Amended 2026-10-28 (D-29, option A): each of the two home files in turn; the exit code is 0 and the error text names the file."""
        for name in ('work-units.jsonl', 'metrics.jsonl'):
            with self.subTest(file=name):
                self.write_files()
                self.unit(self.independent_wave())
                (self.home / name).write_bytes(b'\xff\xfe\n')
                found = self.decision()
                self.assertEqual((found[SCHEMA], found[ACTION]), (2, START))
                self.assertIsNone(found[REPORT])
                self.assertIn(name, found[REPORT_ERROR])

    def test_a_log_md_that_is_not_utf8_gives_report_null_and_with_merged_exits_2_naming_it(self):
        """With `--context` the step does not read log.md, so only the report and the merged line can."""
        self.unit({'01-alpha': self.apart('01', status='done'), '02-bravo': self.apart('02')})
        (self.folder / 'log.md').write_bytes(b'\xff\xfe\n')
        found = self.decision('--context', '1')
        self.assertEqual(found[ACTION], START)
        self.assertIsNone(found[REPORT])
        self.assertIn('log.md', found[REPORT_ERROR])
        result = self.run_next('--context', '1', '--merged', '01')
        assert_cli_error(self, result, 'log.md')
        self.assertEqual(result[1], '')

    def test_a_unit_whose_tickets_are_all_done_gives_finish_with_a_reason(self):
        """AC-18: the frontier says the unit is finished."""
        self.unit({'01-alpha': slice_ticket('01', status='done'), '02-bravo': slice_ticket('02', status='done')})
        found = self.decision()
        self.assertEqual((found[SCHEMA], found[ACTION]), (2, FINISH))
        self.assertTrue(found[REASON], found)

    def test_start_holds_the_startable_tickets_each_with_a_reason_and_no_mode_or_pick(self):
        """ADR-0109: only the startable tickets are listed (bravo, delta). The ledger holds an owner that neither
        ticket touches."""
        write_text(self.folder / 'seams.md', '- other seam · src/other.py (`other`) · replaces nothing (ticket 01)\n')
        self.unit(self.independent_wave())
        found = self.decision()
        self.assertEqual((found[SCHEMA], found[ACTION]), (2, START))
        self.assert_keys(found, SCHEMA, ACTION, REASON, TICKETS)
        self.assertEqual(sorted(entry[TICKET] for entry in found[TICKETS]), ['02-bravo', '04-delta'])
        for entry in found[TICKETS]:
            self.assertEqual(list(entry), [TICKET, REASON])
            self.assertTrue(entry[REASON], found)

    def test_start_holds_at_most_the_ticket_limit_minus_the_running_tickets(self):
        """The limit is 4 unless the profile key `parallel_tickets` sets it; which of the ready tickets start is not
        pinned here."""
        ready = [f'0{number}-part' for number in range(2, 9)]
        self.unit({'01-alpha': self.apart('01', status='in-progress'),
                   **{stem: self.apart(stem[:2]) for stem in ready},
                   '09-blocked': self.apart('09', blocked='01')})
        for limit, count in ((None, 3), ('2', 1), ('7', 6)):
            with self.subTest(limit=limit):
                self.write_profile(*([f'parallel_tickets: {limit}'] if limit else []))
                names = self.started('--running', '01')
                self.assertEqual(len(set(names)), count, names)
                self.assertEqual(len(names), count, names)
                self.assertLessEqual(set(names), set(ready))
        with self.subTest('nothing running'):
            (self.folder / 'tickets' / '01-alpha.md').write_text(self.apart('01', status='done'), encoding='utf-8')
            self.write_profile()
            self.assertEqual(len(self.started()), 4)

    def test_with_fewer_places_than_ready_tickets_the_longest_unfinished_chain_behind_starts_first(self):
        """The length of the chain of unfinished tickets behind a ticket decides, not their number; a tie takes the
        lower number. In the last case the blocked tickets hold a blocker cycle and the command still ends."""
        for label, limit, tickets, chosen in (
                ('a higher number with the longer chain', 1,
                 {'01': {}, '02': {}, '03': {'blocked': '02'}}, ['02']),
                ('a tie', 1, {'01': {}, '02': {}, '03': {'blocked': '02'}, '04': {'blocked': '01'}}, ['01']),
                ('a chain of two against three directly behind', 1,
                 {'01': {}, '02': {}, '03': {'blocked': '02'}, '04': {'blocked': '03'},
                  '05': {'blocked': '01'}, '06': {'blocked': '01'}, '07': {'blocked': '01'}}, ['02']),
                ('a done ticket behind', 1,
                 {'01': {}, '02': {}, '03': {'blocked': '01', 'status': 'done'}, '04': {'blocked': '02'}}, ['02']),
                ('two places', 2,
                 {'01': {}, '02': {}, '03': {}, '04': {'blocked': '02'}, '05': {'blocked': '03'},
                  '06': {'blocked': '05'}}, ['02', '03']),
                ('a blocker cycle behind', 1,
                 {'01': {}, '02': {'blocked': '01, 03'}, '03': {'blocked': '02'}}, ['01'])):
            with self.subTest(label):
                self.write_profile(f'parallel_tickets: {limit}')
                self.only_these({f'{number}-part': self.apart(number, **kwargs) for number, kwargs in tickets.items()})
                self.assertEqual(sorted(self.started()), [f'{number}-part' for number in chosen])

    def test_inline_or_a_host_with_no_nested_agents_makes_the_ticket_limit_1(self):
        """`parallel_tickets` is 4 in the profile."""
        self.write_profile('parallel_tickets: 4')
        ready = {'01-alpha': self.apart('01'), '02-bravo': self.apart('02'), '03-charlie': self.apart('03')}
        for extra, count in ((('--host', 'claude'), 3), (('--inline',), 1), (('--host', 'codex'), 1),
                             (('--host', 'antigravity'), 1), (('--host', 'generic'), 1)):
            with self.subTest(extra=extra):
                self.only_these(ready)
                self.assertEqual(len(self.started(*extra)), count)
                if count == 1:
                    found = self.decision('--running', '01', *extra)
                    self.assertEqual(found[ACTION], WAIT, found)
                    self.assertIn('no free place', found[REASON])

    def test_a_named_ticket_counts_as_running_until_it_is_done(self):
        """A named ticket takes a place and is not started again, before its status is `in-progress` too; a named
        done ticket takes none, and a number given twice counts once."""
        self.write_profile('parallel_tickets: 2')
        others = {'03-charlie': self.apart('03'), '04-delta': self.apart('04'), '05-echo': self.apart('05')}
        for label, status, running, count in (('not yet in progress', 'ready-for-agent', '02', 1),
                                              ('in progress', 'in-progress', '02', 1),
                                              ('named twice', 'ready-for-agent', '02,02', 1),
                                              ('a done ticket', 'ready-for-agent', '01', 2),
                                              ('done and running', 'in-progress', '01,02', 1)):
            with self.subTest(label):
                self.unit({'01-alpha': self.apart('01', status='done'),
                           '02-bravo': self.apart('02', status=status), **others})
                names = self.started('--running', running)
                self.assertEqual(len(names), count, names)
                if '02' in running:
                    self.assertNotIn('02-bravo', names)
                self.assertNotIn('01-alpha', names)

    def test_a_running_number_with_no_ticket_file_exits_2_naming_it(self):
        self.unit({'01-alpha': self.apart('01'), '02-bravo': self.apart('02')})
        self.assertEqual(self.started('--running', '01'), ['02-bravo'])   # the option itself is read
        result = self.run_next('--running', '01,97')
        assert_cli_error(self, result, '97')
        self.assertEqual(result[1], '')
        for value in ('1', '01,,02'):
            with self.subTest(value):
                result = self.run_next('--running', value)
                assert_cli_error(self, result, '(NN)')
                self.assertEqual(result[1], '')

    def test_a_named_ticket_that_waits_for_a_person_is_still_running_beside_a_ready_line_on_the_tip(self):
        """A named ticket runs until it is `done`, so the unit is not finished."""
        branch = f'feat/{self.UNIT}'
        tip = self.commit_on(branch, 'tip')
        self.unit({'01-alpha': self.apart('01', status='needs-info')})
        self.write_ready(tip, branch)
        self.assertEqual(self.decision('--running', '01')[ACTION], WAIT)

    def test_two_tickets_that_list_the_same_file_are_both_in_one_start(self):
        """ADR-0109: a shared file that is no owner file of a seam line does not hold a ticket back."""
        write_text(self.folder / 'seams.md', self.SEAM_LINE)
        self.unit({'01-alpha': touching('01', 'src/alpha.py and src/shared.py (`load`, new `fetch` helper)'),
                   '02-bravo': touching('02', '`src/bravo.py` (`parse`), `src/shared.py`')})
        self.assertEqual(sorted(self.started()), ['01-alpha', '02-bravo'])

    SEAM_LINE = ('- the seam · `src/core/seam.py` (`parse`), `src/core/other.py` (`load`) · '
                 'replaces a copy (ticket 01)\n')   # one ledger line with two owner files

    def test_a_ticket_that_shares_a_seam_line_with_a_chosen_or_running_ticket_is_left_out(self):
        """The rule is per seam line: the same owner file, or two owner files of one line. Which of the two ready
        tickets is chosen is not pinned here."""
        write_text(self.folder / 'seams.md', self.SEAM_LINE)
        for label, second in (('the same owner file', '`src/core/seam.py`'),
                              ('two owner files of one line', '`src/core/other.py` (`load`, reused)')):
            for status in ('ready-for-agent', 'in-progress'):
                with self.subTest(label, first=status):
                    self.unit({'01-alpha': touching('01', '`src/core/seam.py`', status=status),
                               '02-bravo': touching('02', second), '03-charlie': self.apart('03')})
                    if status == 'in-progress':
                        self.assertEqual(self.started('--running', '01'), ['03-charlie'])
                        continue
                    names = self.started()
                    self.assertEqual(len(names), 2, names)
                    self.assertIn('03-charlie', names)

    def test_a_ticket_with_no_touched_path_starts_only_alone(self):
        """Nothing is known of its files. With a no-path ticket beside another ready one, either may start, not both."""
        done = {'01-alpha': self.apart('01', status='done')}
        with self.subTest('the only ready one'):
            self.only_these({**done, '02-bravo': slice_ticket('02')})
            self.assertEqual(self.started(), ['02-bravo'])
        for label, other in (('beside a chosen ticket', self.apart('03')), ('two of them', slice_ticket('03'))):
            with self.subTest(label):
                self.only_these({**done, '02-bravo': slice_ticket('02'), '03-charlie': other})
                names = self.started()
                self.assertIn(names, (['02-bravo'], ['03-charlie']))
        with self.subTest('beside a running ticket'):
            self.only_these({'01-alpha': self.apart('01', status='in-progress'), '02-bravo': slice_ticket('02'),
                             '03-charlie': self.apart('03')})
            self.assertEqual(self.started('--running', '01'), ['03-charlie'])

    def test_with_a_running_ticket_and_nothing_to_start_it_gives_wait_naming_every_cause(self):
        """ADR-0109: ticket 01 runs in each case. `words` are what the reason must name."""
        running = self.apart('01', status='in-progress')
        seam_running = touching('01', '`src/core/seam.py`', status='in-progress')
        for label, tickets, limit, words in (
                ('no free place', {'02-bravo': self.apart('02')}, '1', ('no free place',)),
                ('open blockers', {'02-bravo': self.apart('02', blocked='01')}, None, ('02-bravo', 'blocked by')),
                ('a shared helper', {'01-alpha': seam_running, '02-bravo': touching('02', '`src/core/other.py`')},
                 None, ('the seam',)),
                ('a ready ticket with no path', {'02-bravo': slice_ticket('02')}, None, ('Touches:', '02-bravo')),
                ('a running ticket with no path',
                 {'01-alpha': slice_ticket('01', status='in-progress'), '02-bravo': self.apart('02')},
                 None, ('Touches:', '01-alpha')),
                ('a person', {'02-bravo': self.apart('02', status='ready-for-human')}, None,
                 ('02-bravo', 'waits for a person')),
                ('nothing left', {'02-bravo': self.apart('02', status='done')}, None, ('no ticket left to start',)),
                ('named before it is in progress', {'01-alpha': self.apart('01')}, None, ('no ticket left to start',)),
                ('two causes', {'02-bravo': self.apart('02', blocked='01'),
                                '03-charlie': self.apart('03', status='ready-for-human')},
                 None, ('02-bravo', 'blocked by', '03-charlie', 'waits for a person'))):
            with self.subTest(label):
                write_text(self.folder / 'seams.md', self.SEAM_LINE)
                self.write_profile(*([f'parallel_tickets: {limit}'] if limit else []))
                self.only_these({'01-alpha': running, **tickets})
                found = self.decision('--running', '01')
                self.assertEqual((found[SCHEMA], found[ACTION]), (2, WAIT), found)
                self.assert_keys(found, SCHEMA, ACTION, REASON)
                for word in words:
                    self.assertIn(word, found[REASON])
        with self.subTest('a stopped ticket beside open blockers'):
            self.write_profile()
            self.only_these({'01-alpha': running, '02-bravo': self.apart('02', status='in-progress'),
                             '03-charlie': self.apart('03', blocked='01')})
            found = self.decision('--running', '01,02', '--stopped', '02')
            self.assertEqual((found[SCHEMA], found[ACTION]), (2, WAIT), found)
            self.assert_keys(found, SCHEMA, ACTION, REASON)
            for word in ('02-bravo', 'stopped', '03-charlie', 'blocked by'):
                self.assertIn(word, found[REASON])

    def test_a_short_path_and_its_long_form_or_a_folder_and_a_file_in_it_are_one_seam_owner(self):
        """A short path matches its long form (a `/`-bounded suffix) and a folder matches a file under it, in either
        order, against a seam owner, so only one ticket of each pair starts."""
        write_text(self.folder / 'seams.md', '- the seam · `plugins/x/loop/ports.py` (`load`), `src/other.py` (`run`), '
                                             '`plugins/x/skills/build/SKILL.md` (`build`) · '
                                             'replaces a copy (ticket 01)\n')
        for label, first, second in (
                ('short and long', '`loop/ports.py`', '`plugins/x/loop/ports.py`'),
                ('folder and file', '`plugins/x/skills/build/`', '`plugins/x/skills/build/SKILL.md`'),
                ('file and folder', '`plugins/x/skills/build/SKILL.md`', '`plugins/x/skills/build/`'),
                ('short touch of a long owner', '`loop/ports.py`', '`src/other.py`'),
                ('folder touch of a file owner', '`plugins/x/loop/`', '`src/other.py`')):
            with self.subTest(label):
                self.unit({'01-alpha': touching('01', first), '02-bravo': touching('02', second),
                           '03-charlie': self.apart('03')})
                names = self.started()
                self.assertEqual(len(names), 2, names)
                self.assertIn('03-charlie', names)

    def test_a_context_of_300000_gives_fresh_session_and_below_it_the_action_of_the_state(self):
        """AC-20: the same unit gives `start` at 0 and 299999 and `fresh_session` at 300000 and above; with no
        `--context` it gives the state's action."""
        self.unit(self.independent_wave())
        self.assertEqual(self.decision()[ACTION], START)
        for value, action in (('0', START), (str(CONTEXT_LIMIT - 1), START), (str(CONTEXT_LIMIT), FRESH_SESSION),
                              (str(CONTEXT_LIMIT + 1), FRESH_SESSION)):
            with self.subTest(context=value):
                found = self.decision('--context', value)
                self.assertEqual((found[SCHEMA], found[ACTION]), (2, action))
                self.assertTrue(found[REASON], found)

    def test_a_ticket_in_progress_gives_ask_user_naming_it_whether_or_not_another_can_start(self):
        """`stop` is `in_progress`; the reason names the ticket; it comes before the start and, with nothing else
        startable, before the frontier stop. A red tip and the context limit at 300000 come before it, and it comes
        before the stopped tickets."""
        self.unit({'01-alpha': slice_ticket('01', status='done'),
                   '02-bravo': slice_ticket('02', blocked='01', status='in-progress'),
                   '03-charlie': touching('03', 'src/c.py', blocked='01')})
        for startable in (True, False):
            with self.subTest(startable=startable):
                if not startable:
                    write_text(self.folder / 'tickets' / '03-charlie.md', slice_ticket('03', blocked='02'))
                found = self.decision()
                self.assertEqual((found[SCHEMA], found[ACTION], found[STOP]), (2, ASK_USER, IN_PROGRESS))
                self.assertIn('02-bravo', found[REASON])
                self.assertNotIn('03-charlie', found[REASON])
                self.assert_keys(found, SCHEMA, ACTION, STOP, REASON)
        self.assertEqual(self.decision('--context', str(CONTEXT_LIMIT))[ACTION], FRESH_SESSION)

    def test_every_ticket_in_progress_is_named(self):
        """AC-18 (Amended)."""
        self.unit({'01-alpha': slice_ticket('01', status='in-progress'), '02-bravo': slice_ticket('02', status='in-progress')})
        found = self.decision()
        self.assertEqual(found[STOP], IN_PROGRESS)
        self.assertTrue('01-alpha' in found[REASON] and '02-bravo' in found[REASON], found)
        with self.subTest('one of them is this conduct\'s own'):
            found = self.decision('--running', '01')
            self.assertEqual((found[ACTION], found[STOP]), (ASK_USER, IN_PROGRESS), found)
            self.assertIn('02-bravo', found[REASON])
            self.assertNotIn('01-alpha', found[REASON])

    def test_a_blocked_or_waiting_unit_with_nothing_running_gives_ask_user_with_the_frontier_stop(self):
        """AC-18 (D-48): alpha is done, bravo waits for a person; nothing starts, nothing runs, the unit is not
        finished."""
        self.unit({'01-alpha': slice_ticket('01', status='done'),
                   '02-bravo': slice_ticket('02', blocked='01', status='ready-for-human')})
        found = self.decision()
        self.assertEqual((found[SCHEMA], found[ACTION], found[STOP]), (2, ASK_USER, 'frontier'))
        self.assertIn('02-bravo', found[REASON])
        self.assert_keys(found, SCHEMA, ACTION, STOP, REASON)

    def test_with_the_other_tickets_waiting_for_a_person_a_ready_line_on_the_tip_gives_done(self):
        """D-56 Amended 2026-10-24: `done` is checked before the frontier question when every ticket left waits for a
        person; a ticket whose status is not ready for an agent for another reason (a typo) still asks."""
        branch = f'feat/{self.UNIT}'
        tip = self.commit_on(branch, 'tip')
        for status, action in (('ready-for-human', DONE), ('wontfix', DONE), ('ready-for-agnet', ASK_USER)):
            with self.subTest(status):
                self.unit({'01-alpha': slice_ticket('01', status='done'),
                           '02-bravo': slice_ticket('02', blocked='01', status=status)})
                self.write_ready(tip, branch)
                found = self.decision()
                self.assertEqual((found[ACTION], found.get(STOP)), (action, None if action == DONE else 'frontier'))

    def test_with_only_waiting_tickets_left_a_stale_ready_line_adds_ready_stale_to_the_frontier_question(self):
        """D-56 Amended 2026-10-24: the same field as on `finish`, so a driver ends there too; no line, no field."""
        branch = f'feat/{self.UNIT}'
        older = self.commit_on(branch, 'one')
        self.commit_on(branch, 'two')
        self.unit({'01-alpha': slice_ticket('01', status='done'),
                   '02-bravo': slice_ticket('02', blocked='01', status='ready-for-human')})
        for label, sha, ready in (('a moved tip', older, STALE), ('no line', None, None)):
            with self.subTest(label):
                self.write_ready(sha, branch)
                found = self.decision()
                self.assertEqual((found[ACTION], found[STOP], found.get(READY)), (ASK_USER, 'frontier', ready))

    def test_the_keys_of_each_action_are_pinned(self):
        """As ADR-0025 does for `progress`: a change adds fields at the end, so a test fails on one. `--merged` adds
        `merged_line` after the report fields, `report_error` included."""
        self.unit(self.independent_wave())
        self.assert_keys(self.decision(), SCHEMA, ACTION, REASON, TICKETS)
        self.assert_keys(self.decision('--merged', '01'), SCHEMA, ACTION, REASON, TICKETS, after_report=(MERGED_LINE,))
        self.write_files([])
        self.assert_keys(self.decision('--merged', '01'), SCHEMA, ACTION, REASON, TICKETS,
                         after_report=(REPORT_ERROR, MERGED_LINE))
        self.write_files()
        self.assert_keys(self.decision('--context', str(CONTEXT_LIMIT)), SCHEMA, ACTION, REASON)
        self.write_user_stops(context_stop='ask')
        self.assert_keys(self.decision('--context', str(CONTEXT_LIMIT)), SCHEMA, ACTION, STOP, REASON)
        self.unit({'01-alpha': slice_ticket('01', status='done'), '02-bravo': slice_ticket('02', status='done')})
        for stem in ('03-charlie', '04-delta'):
            (self.folder / 'tickets' / f'{stem}.md').unlink()
        self.assert_keys(self.decision(), SCHEMA, ACTION, REASON)
        branch = f'feat/{self.UNIT}'
        self.write_ready('0' * 40, branch)
        found = self.decision()
        self.assertEqual(found[ACTION], FINISH)
        self.assert_keys(found, SCHEMA, ACTION, REASON, READY)
        self.write_ready(self.commit_on(branch, 'tip'), branch)
        found = self.decision()
        self.assertEqual(found[ACTION], DONE)
        self.assert_keys(found, SCHEMA, ACTION, REASON)

    def test_an_allow_entry_for_the_clear_tool_removes_clear_rule_and_a_wider_pattern_does_not(self):
        """AC-7, AC-8 (D-12): the tool name, the server name and a `*` after the `mcp__ccd_session_mgmt__` prefix
        match, wherever they stand in the list; `mcp__*` and `*` match nothing, so the key stays."""
        self.unit(self.independent_wave())
        for entry, matches in ((CLEAR_TOOL, True), (CLEAR_SERVER, True), (f'{CLEAR_SERVER}__*', True),
                               (f'{CLEAR_SERVER}__list_*', False), ('mcp__*', False), ('*', False)):
            with self.subTest(entry):
                self.write_allow('Bash(ls)', entry, 'Read')
                found = self.decision()
                if matches:
                    self.assertEqual(list(found), [SCHEMA, ACTION, REASON, TICKETS, REPORT])
                else:
                    self.assert_keys(found, SCHEMA, ACTION, REASON, TICKETS)

    def test_a_missing_unreadable_or_non_json_settings_file_or_one_with_no_allow_list_gives_clear_rule_missing(self):
        """AC-9: each counts as no matching entry; the object is printed and the exit code is 0 (`decision` checks
        both). An unreadable file is a directory at the file's path; a file nested too deep for the JSON reader is
        not JSON."""
        self.unit(self.independent_wave())
        settings = self.repo.root / '.claude' / 'settings.local.json'
        for label, text in (('no file', None), ('not JSON', 'not json {'), ('nested too deep', '[' * 5000), ('empty object', '{}'),
                            ('no allow key', json.dumps({'permissions': {'deny': [CLEAR_TOOL]}})),
                            ('allow is not a list', json.dumps({'permissions': {'allow': CLEAR_TOOL}})),
                            ('unreadable', settings)):
            with self.subTest(label):
                shutil.rmtree(settings.parent, ignore_errors=True)
                if text is settings:
                    settings.mkdir(parents=True)
                elif text is not None:
                    write_text(settings, text)
                self.assert_keys(self.decision(), SCHEMA, ACTION, REASON, TICKETS)

    def test_with_every_ticket_done_it_gives_done_when_the_ready_line_names_the_tip_of_its_branch(self):
        """AC-56 (D-56, Amended): the branch is the one the `Ready:` line names, read as its local tip while HEAD is on
        another branch. `done` only on the tip; a `Ready:` line of an older commit (the tip moved), an mr.md with no
        such line and no mr.md at all give `finish`, with `ready: stale` only for the older commit."""
        self.all_done()
        branch = f'work/{self.UNIT}'
        self.commit_on('main', 'base')
        older = self.commit_on(branch, 'one')
        tip = self.commit_on(branch, 'two')
        self.repo.git('checkout', '-q', 'main')   # a tip read from HEAD would be the base commit
        for label, sha, action, ready in (('the tip', tip, DONE, None), ('an older commit', older, FINISH, STALE),
                                          ('no line', None, FINISH, None)):
            with self.subTest(label):
                self.write_ready(sha, branch)
                found = self.decision()
                self.assertEqual((found[SCHEMA], found[ACTION], found.get(READY)), (2, action, ready))
                self.assertTrue(found[REASON], found)
        with self.subTest('no mr.md'):
            (self.folder / 'mr.md').unlink()
            found = self.decision()
            self.assertEqual((found[ACTION], found.get(READY)), (FINISH, None))

    def test_a_ready_line_with_a_missing_branch_or_no_branch_gives_finish(self):
        """AC-56 (D-56, Amended): the line names a branch that does not exist (`ready: stale`), or holds only the sha
        of the tip, which is no line (mr_state.ready_of), so no `ready` field."""
        self.all_done()
        tip = self.commit_on(f'feat/{self.UNIT}', 'tip')
        for label, branch, ready in (('a missing branch', 'feat/gone', STALE), ('no branch', None, None)):
            with self.subTest(label):
                self.write_ready(tip, branch)
                found = self.decision()
                self.assertEqual((found[ACTION], found.get(READY)), (FINISH, ready))

    def test_a_merged_record_gives_done_though_the_ready_branch_is_gone(self):
        """AC-30 (D-26, Amended): every ticket done and a `Merged:` line in mr.md give `done` ahead of the `Ready:`
        check, so the branch `mr cleanup` deleted no longer reads as stale; the same mr.md without it is `ready: stale`."""
        self.all_done()
        tip = self.commit_on('main', 'base')
        self.write_ready(tip, 'feat/gone')
        found = self.decision()
        self.assertEqual((found[ACTION], found.get(READY)), (FINISH, STALE))
        with (self.folder / 'mr.md').open('a', encoding='utf-8', newline='\n') as handle:
            handle.write(f'Merged: {tip} feat/gone\n')
        found = self.decision()
        self.assertEqual((found[ACTION], found.get(READY)), (DONE, None))

    def test_a_merged_record_of_another_ready_value_is_read_through_the_branch_tip(self):
        """AC-30 (Amended, cumulative review): a reopened unit has a new `Ready:` value, so the old `Merged:` line no
        longer gives `done`; the `Ready:` line is read as before, here a missing branch, `ready: stale`."""
        self.all_done()
        tip = self.commit_on('main', 'base')
        self.write_ready(tip, 'feat/reopened')
        with (self.folder / 'mr.md').open('a', encoding='utf-8', newline='\n') as handle:
            handle.write(f'Merged: {tip} feat/gone\n')
        found = self.decision()
        self.assertEqual((found[ACTION], found.get(READY)), (FINISH, STALE))

    def test_a_newest_fresh_session_line_comes_before_a_ticket_in_progress(self):
        """D-67: the order of Next step, the line beside the context stop and before the `in_progress` question."""
        self.unit(self.wave_tickets())
        write_text(self.folder / 'log.md', FRESH_LINE)
        found = self.decision()
        self.assertEqual((found[ACTION], found[AT]), (FRESH_SESSION, FRESH_AT))

    def test_with_no_context_a_newest_log_line_fresh_session_gives_fresh_session_with_its_time(self):
        """D-67: the line is the conduct line `fresh session`, the newest of log.md; `at` is its time."""
        self.unit(self.independent_wave())
        write_text(self.folder / 'log.md', '2026-10-24 11:00 build: started\n' + FRESH_LINE)
        found = self.decision()
        self.assertEqual((found[SCHEMA], found[ACTION], found[AT]), (2, FRESH_SESSION, FRESH_AT))
        self.assert_keys(found, SCHEMA, ACTION, REASON, AT)
        self.assertTrue(found[REASON], found)

    def test_with_a_context_below_the_limit_the_fresh_session_line_is_ignored(self):
        """D-67: the figure of `--context` decides; the log line counts only without one."""
        self.unit(self.independent_wave())
        write_text(self.folder / 'log.md', FRESH_LINE)
        for value in ('0', str(CONTEXT_LIMIT - 1)):
            with self.subTest(context=value):
                found = self.decision('--context', value)
                self.assertEqual(found[ACTION], START)
                self.assertNotIn(AT, found)

    def test_a_fresh_session_line_that_is_not_the_newest_log_line_gives_no_fresh_session(self):
        """D-67: a later line of another stage, a later conduct line of other text and a `fresh session` text of
        another stage all leave the state's action."""
        self.unit(self.independent_wave())
        for label, text in (('a later build line', FRESH_LINE + '2026-10-24 12:40 build: started\n'),
                            ('a later conduct line', FRESH_LINE + '2026-10-24 12:40 conduct: wave 2: 02-bravo\n'),
                            ('another stage', '2026-10-24 12:40 build: fresh session\n')):
            with self.subTest(label):
                write_text(self.folder / 'log.md', text)
                found = self.decision()
                self.assertEqual(found[ACTION], START)
                self.assertNotIn(AT, found)

    def test_with_no_context_the_fresh_session_line_wins_over_context_stop_set_to_ask(self):
        """D-67: `context_stop: ask` applies only to a `--context` figure; the log line gives `fresh_session`."""
        self.write_user_stops(context_stop='ask')
        self.unit(self.independent_wave())
        write_text(self.folder / 'log.md', FRESH_LINE)
        found = self.decision()
        self.assertEqual((found[ACTION], found[AT]), (FRESH_SESSION, FRESH_AT))

    def test_at_the_context_limit_a_running_ticket_that_is_not_stopped_gives_wait_naming_the_limit(self):
        """A named ticket that is neither done nor stopped is waited for; else the context stop applies as with
        nothing running. Below the limit the ready ticket starts."""
        over = str(CONTEXT_LIMIT + 1)
        for stops in ('auto', 'ask'):
            self.write_user_stops(context_stop=stops)
            limit_action = (FRESH_SESSION, None) if stops == 'auto' else (ASK_USER, 'context_stop')
            for label, status, extra, waits in (
                    ('one running', 'in-progress', ('--running', '02'), True),
                    ('named before it is in progress', 'ready-for-agent', ('--running', '02'), True),
                    ('one of two stopped', 'in-progress', ('--running', '02,03', '--stopped', '02'), True),
                    ('one running beside one not named', 'in-progress', ('--running', '02'), True),
                    ('every running one stopped', 'in-progress', ('--running', '02,03', '--stopped', '02,03'), False),
                    ('the named one done', 'done', ('--running', '02'), False)):
                with self.subTest(label, context_stop=stops):
                    other = 'in-progress' if '02,03' in extra or 'not named' in label else 'ready-for-agent'
                    self.only_these({'02-bravo': self.apart('02', status=status),
                                     '03-charlie': self.apart('03', status=other),
                                     '04-delta': self.apart('04')})
                    found = self.decision('--context', over, *extra)
                    if waits:
                        self.assertEqual(found[ACTION], WAIT, found)
                        self.assertIn(str(CONTEXT_LIMIT), found[REASON])
                        self.assert_keys(found, SCHEMA, ACTION, REASON)
                        self.assertEqual(self.decision('--context', str(CONTEXT_LIMIT), *extra)[ACTION], WAIT)
                    else:
                        self.assertEqual((found[ACTION], found.get(STOP)), limit_action, found)
        with self.subTest('below the limit'):
            self.only_these({'02-bravo': self.apart('02', status='in-progress'), '04-delta': self.apart('04')})
            self.assertEqual(self.started('--running', '02', '--context', str(CONTEXT_LIMIT - 1)), ['04-delta'])

    def test_a_red_tip_asks_the_user_before_every_other_check(self):
        """With a running ticket too: it cannot merge on a red tip, so a wait would never end."""
        running = {'01-alpha': self.apart('01', status='in-progress'), '02-bravo': self.apart('02')}
        done = {'01-alpha': self.apart('01', status='done'), '02-bravo': self.apart('02', status='done')}
        unnamed = {'01-alpha': self.apart('01', status='in-progress'),
                   '02-bravo': self.apart('02', status='in-progress')}
        for label, tickets, extra, log_text in (
                ('nothing running', {'01-alpha': self.apart('01')}, (), ''),
                ('a running ticket', running, ('--running', '01'), ''),
                ('over a stopped ticket', running, ('--running', '01', '--stopped', '01'), ''),
                ('every ticket done', done, (), ''),
                ('over the context limit', running, ('--context', str(CONTEXT_LIMIT)), ''),
                ('over the limit with a running ticket', running,
                 ('--running', '01', '--context', str(CONTEXT_LIMIT)), ''),
                ('over a ticket in progress that is not named', unnamed, ('--running', '01'), ''),
                ('over the fresh session line', running, ('--running', '01'), FRESH_LINE)):
            with self.subTest(label):
                self.only_these(tickets)
                write_text(self.folder / 'log.md', log_text)
                found = self.decision('--red', *extra)
                self.assertEqual((found[SCHEMA], found[ACTION], found.get(STOP)), (2, ASK_USER, 'red_tip'), found)
                self.assertTrue(found[REASON], found)
                self.assert_keys(found, SCHEMA, ACTION, STOP, REASON)

    def test_a_ticket_in_progress_that_is_not_named_comes_before_the_stopped_tickets(self):
        self.only_these({'01-alpha': self.apart('01', status='in-progress'),
                         '02-bravo': self.apart('02', status='in-progress')})
        found = self.decision('--running', '01', '--stopped', '01')
        self.assertEqual((found[ACTION], found.get(STOP)), (ASK_USER, IN_PROGRESS), found)
        self.assertIn('02-bravo', found[REASON])

    def test_a_stopped_ticket_starts_nothing_and_asks_once_no_other_running_ticket_goes_on(self):
        """A ticket is ready and places are free. `wait` while another running ticket goes on, else the question;
        only a stopped ticket is called stopped."""
        ready = {'03-charlie': self.apart('03')}
        both = {'01-alpha': self.apart('01', status='in-progress'), '02-bravo': self.apart('02', status='in-progress')}
        with self.subTest('another one goes on'):
            self.only_these({**both, **ready})
            self.assertEqual(self.started('--running', '01,02'), ['03-charlie'])   # without the stop it starts
            found = self.decision('--running', '01,02', '--stopped', '02')
            self.assertEqual(found[ACTION], WAIT, found)
            self.assert_keys(found, SCHEMA, ACTION, REASON)
            said = [part for part in found[REASON].split(';') if 'stopped' in part]
            self.assertTrue(any('02-bravo' in part for part in said), found)
            self.assertFalse(any('01-alpha' in part for part in said), found)
        done_other = {'01-alpha': self.apart('01', status='done'), '02-bravo': self.apart('02', status='in-progress')}
        for label, tickets, running, stopped, named, not_named in (
                ('every running one stopped', both, '01,02', '01,02', ('01-alpha', '02-bravo'), ()),
                ('the only running one', {'02-bravo': both['02-bravo']}, '02', '02', ('02-bravo',), ()),
                ('the other one is done', done_other, '01,02', '02', ('02-bravo',), ('01-alpha',))):
            with self.subTest(label):
                self.only_these({**tickets, **ready})
                found = self.decision('--running', running, '--stopped', stopped)
                self.assertEqual((found[ACTION], found.get(STOP)), (ASK_USER, 'stopped'), found)
                self.assert_keys(found, SCHEMA, ACTION, STOP, REASON)
                for stem in named:
                    self.assertIn(stem, found[REASON])
                for stem in not_named:
                    self.assertNotIn(stem, found[REASON])

    def test_a_stopped_number_that_is_not_running_or_is_no_ticket_number_exits_2(self):
        self.only_these({'01-alpha': self.apart('01', status='in-progress'), '02-bravo': self.apart('02')})
        self.assertEqual(self.decision('--running', '01', '--stopped', '01')[ACTION], ASK_USER)   # the option is read
        for label, extra, fragment in (
                ('not in --running', ('--running', '01', '--stopped', '02'), '02'),
                ('no --running', ('--stopped', '01'), '01'),
                ('with a red tip', ('--red', '--running', '01', '--stopped', '02'), '02'),
                ('one digit', ('--running', '01', '--stopped', '1'), '(NN)'),
                ('an empty number', ('--running', '01', '--stopped', '01,,02'), '(NN)')):
            with self.subTest(label):
                result = self.run_next(*extra)
                assert_cli_error(self, result, fragment)
                self.assertNotIn('unrecognized', result[2])
                self.assertEqual(result[1], '')

    def test_an_unfilled_home_placeholder_prints_its_notice_on_stderr_and_leaves_stdout_one_json_line(self):
        """The notice `cli.main` prints on stdout for other commands would break the JSON line."""
        self.unit(self.independent_wave())
        code, out, err = run_cli('conduct', 'next', str(self.folder), '--json', '--home', '${user_config.home}',
                                 environ={'CLAUDE_PLUGIN_OPTION_HOME': str(self.home)})
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)[ACTION], START)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertTrue(err.startswith('home: '), err)

    def test_context_stop_set_to_ask_gives_ask_user_naming_that_stop_at_300000_and_not_below(self):
        """AC-21: at 300000 the automatic `fresh_session` becomes the question; at 299999 the stop does not apply."""
        self.write_user_stops(context_stop='ask')
        self.unit(self.independent_wave())
        found = self.decision('--context', str(CONTEXT_LIMIT))
        self.assertEqual((found[SCHEMA], found[ACTION], found[STOP]), (2, ASK_USER, 'context_stop'))
        self.assertTrue(found[REASON], found)
        self.assertEqual(self.decision('--context', str(CONTEXT_LIMIT - 1))[ACTION], START)

    def test_an_unknown_unit_exits_2_naming_it(self):
        """AC-22."""
        self.unit(self.independent_wave())
        missing = self.folder.parent / 'no-such-unit'
        result = run_cli('conduct', 'next', str(missing), '--json', '--home', str(self.home))
        assert_cli_error(self, result, 'no-such-unit')
        self.assertEqual(result[1], '')

    def test_a_context_that_is_not_a_whole_number_of_0_or_more_exits_2(self):
        """AC-22."""
        self.unit(self.independent_wave())
        self.assertEqual(self.run_next('--context', '0')[0], 0)   # the command itself runs; only the value is refused
        for value in ('-1', 'abc', '1.5'):
            with self.subTest(context=value):
                result = self.run_next('--context', value)
                assert_cli_error(self, result)
                self.assertEqual(result[1], '')

    def test_a_bad_user_stops_value_in_the_profile_exits_2_instead_of_running_auto(self):
        """D-20 (Amended): `ports.resolve` only lists the problem; `conduct next` refuses it as `ports` does."""
        self.write_user_stops(context_stop='maybe')
        self.unit(self.independent_wave())
        result = self.run_next()
        assert_cli_error(self, result, 'context_stop')
        self.assertEqual(result[1], '')

    def test_on_non_claude_hosts_clear_rule_is_omitted_and_ports_uses_active_host(self):
        """AC-11: non-Claude hosts omit Claude clear_rule without scanning .claude/settings.local.json and resolve ports for the active host."""
        self.unit(self.independent_wave())
        for host in ('antigravity', 'generic'):
            with self.subTest(host=host):
                found = self.decision('--host', host)
                self.assertEqual(found[ACTION], START)
                self.assertNotIn(CLEAR_RULE, found)

        # Profile has an invalid Claude model but valid Antigravity model: conduct next --host antigravity must succeed.
        write_text(
            self.home / 'profile.md',
            '---\nmodels.claude:\n  implement: sonnet turbo\nmodels.antigravity:\n  implement: pro\n---\n',
        )
        found = self.decision('--host', 'antigravity')
        self.assertEqual(found[ACTION], START)
        self.assertNotIn(CLEAR_RULE, found)


if __name__ == '__main__':
    unittest.main()
