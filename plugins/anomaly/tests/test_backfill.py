"""`backfill`: it rebuilds the `work-units.jsonl` rows that a sandboxed `worklog add`, `build close` or
`review close` could not write, from the session transcripts (ADR-0061)."""
import json
import os
import shlex
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest import mock

from anomaly_loop import constants, denied as denied_route, files, lens, metrics, records, records_lines
from anomaly_loop.hosts.claude import backfill, backfill_repair, backfill_rows
from tests.fixtures import (NOW, SID, GitFixture, assistant, observed, posix_terminal, result, run_cli, ts,
                            write_jsonl)

DENIED = "anomaly: [Errno 30] Read-only file system: '/home/u/anomaly/work-units.jsonl'"
OTHER_SID = '22222222-aaaa-bbbb-cccc-000000000002'
LOCAL_FORMAT = '%Y-%m-%d %H:%M'


def local(minute, hour=10, day=1):
    """The local `date` and `ended` text of the transcript time ts(minute, hour=hour, day=day)."""
    when = datetime.fromisoformat(ts(minute, hour=hour, day=day).replace('Z', '+00:00')).astimezone()
    return when.strftime('%Y-%m-%d'), when.strftime(LOCAL_FORMAT)


def later(minute, second=0):
    """A transcript time after any `since` a run sets, so a call at it is not skipped as older."""
    return f'2999-01-01T10:{minute:02d}:{second:02d}.000Z'


def call(when, call_id, command, **extra):
    """An assistant entry that runs one Bash command."""
    return assistant(when, 'm-' + call_id, tools=[(call_id, 'Bash', {'command': command})], sessionId=SID, **extra)


def worklog_add(feature='demo', stage='build', session=SID, ticket=None):
    parts = ['anomaly worklog add', f'--feature {feature}', f'--stage {stage}']
    if session:
        parts.append(f'--session {session}')
    if ticket:
        parts.append(f'--ticket {ticket}')
    return ' '.join(parts)


def denied(when, call_id, text=DENIED):
    return result(when, call_id, text, is_error=True)


def stopped(bundle, step, text=DENIED):
    """The result text of a close bundle that a denied write stopped at `step`: the denied line, then the stop line."""
    return f'{text}\nanomaly: {bundle} stopped at {step} (exit 2)'


class BackfillCase(unittest.TestCase):
    # The first run stores its time as `since` and skips a call older than it (D-1). The calls of ts() are of
    # October 2026, so a run is on a clock before them, except in the one test that proves the skip.
    BEFORE_ALL_CALLS = datetime(2026, 9, 1, tzinfo=timezone.utc)

    def setUp(self):
        self.now = self.BEFORE_ALL_CALLS
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.projects = self.root / 'projects'
        self.proj = self.projects / 'C--Work-demo'
        self.home = self.root / 'home'

    def session(self, entries, sid=SID):
        write_jsonl(self.proj / f'{sid}.jsonl', entries)

    def subagent(self, name, entries, sid=SID):
        write_jsonl(self.proj / sid / 'subagents' / f'{name}.jsonl', entries)

    def backfill(self, *extra):
        return run_cli('backfill', '--quiet', '--home', str(self.home), '--data', str(self.root / 'data'),
                       *extra, environ={'ANOMALY_PROJECTS': str(self.projects)}, now=self.now)

    def run_ok(self, *extra):
        code, out, err = self.backfill(*extra)
        self.assertEqual((code, out, err), (0, '', ''))

    def rows(self):
        path = self.home / constants.WORK_UNITS_FILE
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]


class RebuildTest(BackfillCase):
    def test_a_denied_call_of_each_kind_is_rebuilt_as_one_row_with_its_call_id(self):
        """AC-1: feature, ticket, mode, stage, session, local date and ended, and `call`; no started and no
        doc_bytes. The `python "<root>/scripts/anomaly.py"` form is matched like `anomaly` (D-24)."""
        self.session([
            call(ts(1), 'c-add', 'python "/p/scripts/anomaly.py" worklog add --feature demo --stage review '
                 f'--session {OTHER_SID} --ticket 04 --mode delta --fix-rounds 2 --changed-lines=140'),
            denied(ts(2), 'c-add'),
            call(ts(3), 'c-build', 'anomaly build close tickets/05-x.md --feature demo --session '
                 f'{OTHER_SID} --branch feat/x --ticket 05 --fix-rounds 0'),
            denied(ts(4), 'c-build', stopped('build close', 'lens tally add',
                                             "anomaly: [Errno 13] Permission denied: '/h/lens-tally.jsonl'")),
            call(ts(5, hour=23), 'c-review', 'anomaly review close --feature demo --session '
                 f'{OTHER_SID} --mode ticket --ticket 06'),
            denied(ts(6, hour=23), 'c-review', stopped('review close', 'worklog add')),
        ])
        self.run_ok()
        day, _ = local(1)
        build_day, build_ended = local(3)
        review_day, review_ended = local(5, hour=23)
        by_call = {row['call']: row for row in self.rows()}
        self.assertEqual(sorted(by_call), ['c-add', 'c-build', 'c-review'])
        self.assertEqual(by_call['c-add'], {'feature': 'demo', 'stage': 'review', 'session': OTHER_SID, 'date': day,
                                            'ended': local(1)[1], 'ticket': '04', 'mode': 'delta',
                                            'fix_rounds': 2, 'changed_lines': 140, 'call': 'c-add'})
        self.assertEqual(by_call['c-build'], {'feature': 'demo', 'stage': 'build', 'session': OTHER_SID,
                                              'date': build_day, 'ended': build_ended, 'ticket': '05',
                                              'fix_rounds': 0, 'call': 'c-build'})
        self.assertEqual(by_call['c-review'], {'feature': 'demo', 'stage': 'review', 'session': OTHER_SID,
                                               'date': review_day, 'ended': review_ended, 'ticket': '06',
                                               'mode': 'ticket', 'call': 'c-review'})

    def test_the_session_is_the_entrys_session_id_when_the_call_has_no_session_option(self):
        """AC-1."""
        self.session([call(ts(1), 'c-1', worklog_add(session=None)), denied(ts(2), 'c-1')])
        self.run_ok()
        self.assertEqual([row['session'] for row in self.rows()], [SID])

    def test_a_denied_worklog_add_with_a_lenses_option_is_rebuilt_with_the_lenses_field(self):
        """AC-1: build_row keeps the `--lenses` value of the denied call."""
        self.session([call(ts(1), 'c-1', worklog_add(stage='review') + ' --lenses security=org-sec'),
                      denied(ts(2), 'c-1')])
        self.run_ok()
        self.assertEqual([row.get('lenses') for row in self.rows()], ['security=org-sec'])

    def test_a_count_that_does_not_parse_is_left_out_of_the_rebuilt_row_and_the_other_count_stays(self):
        """The command is read before the shell expands it, so `"$n"` can have been a number when it ran."""
        self.session([
            call(ts(1), 'c-1', worklog_add(ticket='01') + ' --fix-rounds "$n" --changed-lines 140'),
            denied(ts(2), 'c-1'),
            call(ts(3), 'c-2', worklog_add(ticket='02') + ' --fix-rounds 2 --changed-lines=-1'), denied(ts(4), 'c-2')])
        self.run_ok()
        self.assertEqual({row['call']: (row.get('fix_rounds'), row.get('changed_lines')) for row in self.rows()},
                         {'c-1': (None, 140), 'c-2': (2, None)})

    def test_each_denied_errno_of_the_set_1_13_30_is_rebuilt(self):
        """D-10 Amended."""
        entries = []
        for number, (errno, tail) in enumerate(((1, 'Operation not permitted'), (13, 'Permission denied'),
                                                (30, 'Read-only file system')), start=1):
            entries += [call(ts(number), f'c-{errno}', worklog_add(ticket=f'0{number}')),
                        denied(ts(number, second=30), f'c-{errno}',
                               f"anomaly: [Errno {errno}] {tail}: '/h/work-units.jsonl'")]
        self.session(entries)
        self.run_ok()
        self.assertEqual(sorted(row['call'] for row in self.rows()), ['c-1', 'c-13', 'c-30'])

    def test_a_call_result_with_a_work_unit_line_is_not_rebuilt(self):
        """AC-2."""
        self.session([call(ts(1), 'c-1', worklog_add()), result(ts(2), 'c-1', 'work unit: demo build'),
                      call(ts(3), 'c-2', worklog_add(ticket='02')),
                      result(ts(4), 'c-2', f'work unit: demo build\n{DENIED}', is_error=True)])
        self.run_ok()
        self.assertEqual(self.rows(), [])

    def test_a_failed_bundle_result_in_the_tool_order_is_denied_and_its_row_is_rebuilt(self):
        """ADR-0061: a failed Bash result is `Exit code N`, then stderr (the denied and stop lines), then stdout (what
        the bundle printed before it stopped), so the lines after the stop line do not hide the denial."""
        text = ('Exit code 2\n' + stopped('build close', 'worklog add', "anomaly: [Errno 30] Read-only file system: '/h/work-units.jsonl'")
                + '\nticket result: merged 05\ntally: model_pick accepted 1, rejected 0\n')
        self.assertTrue(backfill_rows.is_denied_result(text))
        self.session([call(ts(1), 'c-b', 'anomaly build close tickets/05-x.md --feature demo --session '
                           f'{OTHER_SID} --branch feat/x --ticket 05'), denied(ts(2), 'c-b', text)])
        self.run_ok()
        self.assertEqual([row['call'] for row in self.rows()], ['c-b'])

    def test_only_the_last_anomaly_line_of_a_result_not_counting_a_bundle_stop_line_makes_a_call_denied(self):
        """ADR-0061: a denied line quoted earlier in the result (a `cat` of a log) is not a denied write."""
        usage = 'anomaly: worklog add: --ticket is for stages build, review'
        for text, expected in ((DENIED, True), (stopped('build close', 'worklog add'), True),
                               (f'{DENIED}\n{usage}', False), (f'{DENIED}\n{usage}\n', False),
                               (f'{DENIED}\n{stopped("build close", "worklog add")}\n', True)):
            with self.subTest(text=text):
                self.assertEqual(backfill_rows.is_denied_result(text), expected)
        self.session([call(ts(1), 'c-1', worklog_add()), denied(ts(2), 'c-1', f'{DENIED}\n{usage}')])
        self.run_ok()
        self.assertEqual(self.rows(), [])

    def test_a_failed_call_that_is_not_a_denied_write_is_not_rebuilt_and_not_counted(self):
        """AC-5: a usage error, and an errno outside 1, 13, 30."""
        self.session([call(ts(1), 'c-1', worklog_add()),
                      denied(ts(2), 'c-1', 'anomaly: worklog add: --ticket is for stages build, review'),
                      call(ts(3), 'c-2', worklog_add(ticket='02')),
                      denied(ts(4), 'c-2', "anomaly: [Errno 2] No such file or directory: '/h/work-units.jsonl'")])
        self.run_ok()
        self.assertEqual(self.rows(), [])

    def test_a_denied_close_stopped_at_a_ticket_write_gives_no_row(self):
        """A close bundle that stopped at `ticket result` or `ticket reviewed` wrote no ticket line: its row would say
        merged or reviewed with no line in the ticket. Only a stop at `worklog add` or `lens tally add` is rebuilt."""
        self.session([
            call(ts(1), 'c-build', f'anomaly build close tickets/05-x.md --feature demo --session {SID} '
                 '--branch feat/x --ticket 05'),
            denied(ts(2), 'c-build', stopped('build close', 'ticket result')),
            call(ts(3), 'c-review', f'anomaly review close --feature demo --session {SID} --ticket 06 '
                 '--reviewed tickets/06-x.md abc1234'),
            denied(ts(4), 'c-review', stopped('review close', 'ticket reviewed')),
        ])
        self.run_ok()
        self.assertEqual(self.rows(), [])


class DedupeTest(BackfillCase):
    def test_denied_bare_adds_of_one_feature_stage_ticket_and_session_yield_one_row(self):
        """AC-3: conduct retries the add on a report error."""
        self.session([call(ts(1), 'c-1', worklog_add(ticket='03')), denied(ts(2), 'c-1'),
                      call(ts(3), 'c-2', worklog_add(ticket='03')), denied(ts(4), 'c-2'),
                      call(ts(5), 'c-3', worklog_add(ticket='04')), denied(ts(6), 'c-3')])
        self.run_ok()
        self.assertEqual(sorted(row['ticket'] for row in self.rows()), ['03', '04'])

    def test_two_denied_review_close_calls_of_one_ticket_in_one_session_yield_two_rows(self):
        """AC-3 (D-31): two review rounds."""
        close = f'anomaly review close --feature demo --session {SID} --mode ticket --ticket 03'
        self.session([call(ts(1), 'c-1', close), denied(ts(2), 'c-1', stopped('review close', 'worklog add')),
                      call(ts(3), 'c-2', close), denied(ts(4), 'c-2', stopped('review close', 'worklog add'))])
        self.run_ok()
        self.assertEqual(sorted(row['call'] for row in self.rows()), ['c-1', 'c-2'])

    def test_a_denied_bare_add_matching_a_home_row_without_a_call_field_adds_no_row(self):
        """AC-3 (D-10): the dedupe runs against the rows already in home, not only within one run."""
        self.home.mkdir(parents=True)
        (self.home / constants.WORK_UNITS_FILE).write_text(json.dumps(
            {'feature': 'demo', 'stage': 'build', 'session': SID, 'date': local(1)[0], 'ended': local(1)[1],
             'ticket': '03'}) + '\n', encoding='utf-8')
        self.session([call(ts(1), 'c-1', worklog_add(ticket='03')), denied(ts(2), 'c-1')])
        self.run_ok()
        self.assertEqual([row.get('call') for row in self.rows()], [None])

    def test_two_denied_calls_on_two_lines_of_one_bash_command_yield_two_rows_with_their_own_options(self):
        """AC-13 (D-7): the lines split at the newline; the result holds only denied lines."""
        self.session([call(later(1), 'c-1', worklog_add(ticket='03') + '\n' + worklog_add(ticket='04')),
                      denied(later(2), 'c-1')])
        self.run_ok()
        self.assertEqual(sorted(row['ticket'] for row in self.rows()), ['03', '04'])

    def test_a_comment_at_the_end_of_a_line_does_not_merge_the_next_line_into_its_command(self):
        """AC-13 (D-7): a `# comment` ends at the newline, which still splits the commands."""
        self.session([call(later(1), 'c-1', worklog_add(ticket='03') + '  # first\n' + worklog_add(ticket='04')),
                      denied(later(2), 'c-1')])
        self.run_ok()
        self.assertEqual(sorted(row['ticket'] for row in self.rows()), ['03', '04'])

    def test_a_quoted_value_that_starts_with_a_hash_is_not_a_comment_and_keeps_the_options_after_it(self):
        """AC-13 (D-7): only an unquoted `#` starts a comment."""
        self.session([call(later(1), 'c-1', worklog_add() + ' --note "#5" --ticket 03'), denied(later(2), 'c-1')])
        self.run_ok()
        self.assertEqual([row.get('ticket') for row in self.rows()], ['03'])

    def test_a_value_with_an_escaped_quote_that_only_the_posix_pass_reads_keeps_its_call(self):
        """AC-13 (D-7): the second, quote-keeping pass does not read a backslash escape; the call is still rebuilt."""
        self.session([call(later(1), 'c-1', worklog_add() + ' --note "a \\"" --ticket 03'), denied(later(2), 'c-1')])
        self.run_ok()
        self.assertEqual([row.get('ticket') for row in self.rows()], ['03'])

    def test_a_run_after_a_run_adds_no_row_for_a_call_id_already_in_home(self):
        """D-31: a later run skips every id already in home."""
        self.session([call(ts(1), 'c-1', f'anomaly review close --feature demo --session {SID} --ticket 03'),
                      denied(ts(2), 'c-1', stopped('review close', 'worklog add'))])
        self.run_ok()
        self.run_ok()
        self.assertEqual([row['call'] for row in self.rows()], ['c-1'])


class LensTallyTest(BackfillCase):
    """A close bundle denied at `lens tally add`, or at the `worklog add` before it, loses its tally lines (they go
    to the data folder); backfill writes them as `lens tally add` would, from the call's own arguments."""

    def tally(self):
        path = self.root / 'data' / constants.LENS_TALLY_FILE
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]

    def review_close(self, call_id='c-r', step='worklog add', items=('code:2:1', 'plan:1:0:0:1'), unit=False):
        """A denied review close; `unit` adds the `work unit:` line that a `worklog add` that ran first printed."""
        args = ' '.join(f'--item {item}' for item in items)
        text = ('work unit: demo review\n' if unit else '') + stopped('review close', step)
        return [call(ts(1), call_id, f'anomaly review close --feature demo --session {OTHER_SID} --ticket 03 {args}'),
                denied(ts(2), call_id, text)]

    def lenses(self):
        path = self.home / constants.LENSES_FILE
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []

    def test_the_rebuilt_tally_of_a_session_is_summed_into_homes_lens_file_and_a_rerun_leaves_it_unchanged(self):
        self.session(self.review_close(items=('code:2:1',)))
        self.run_ok()
        self.assertEqual([(line['session_id'], line['lens'], line['accepted'], line['rejected'])
                          for line in self.lenses()], [(OTHER_SID, 'code', 2, 1)])
        stored = (self.home / constants.LENSES_FILE).read_bytes()
        (self.root / 'data' / constants.BACKFILL_STAMPS_FILE).unlink()
        self.run_ok()
        self.assertEqual((self.home / constants.LENSES_FILE).read_bytes(), stored)

    def test_a_build_close_denied_at_its_second_tally_step_rebuilds_only_the_pick_whose_tally_line_is_not_in_the_result(self):
        close = (f'anomaly build close tickets/05-x.md --feature demo --session {OTHER_SID} --branch feat/x '
                 '--model-pick-accepted 1 --model-pick-rejected 0 --model-pick-wide-accepted 2 '
                 '--model-pick-wide-rejected 1')
        text = 'tally: model_pick accepted 1, rejected 0\n' + stopped('build close', 'lens tally add')
        self.session([call(ts(1), 'c-b1', close), denied(ts(2), 'c-b1', text)])
        self.run_ok()
        self.assertEqual([line['lens'] for line in self.tally()], ['model_pick_wide'])

    def test_a_stored_name_with_a_backslash_or_more_than_one_part_is_not_a_path_to_commit(self):
        for name in ('anomalies/..\\..\\x.md', 'anomalies/sub/x.md', '../x.md', 'anomalies/x.txt'):
            with self.subTest(name):
                self.assertIsNone(backfill.leftover_path(self.home, name))
        self.assertEqual(backfill.leftover_path(self.home, 'anomalies/x.md'), self.home / 'anomalies' / 'x.md')

    def test_a_denied_review_close_with_two_items_gives_both_lens_tallies_and_a_rerun_adds_nothing(self):
        self.session(self.review_close())
        self.run_ok()
        expected = [{'session': OTHER_SID, 'lens': 'code', 'accepted': 2, 'rejected': 1, 'call': 'c-r',
                     'review': 'demo#03'},
                    {'session': OTHER_SID, 'lens': 'plan', 'accepted': 1, 'rejected': 0, 'serious': 1,
                     'revised': 0, 'call': 'c-r', 'review': 'demo#03'}]
        self.assertEqual(self.tally(), expected)
        (self.root / 'data' / constants.BACKFILL_STAMPS_FILE).unlink()   # a run that reads the transcript again
        self.run_ok()
        self.assertEqual(self.tally(), expected)

    def test_a_denied_review_close_with_item_and_severity_flags_rebuilds_the_line_with_the_key_and_a_rerun_adds_nothing(self):
        """AC-12 (D-6, D-11): the repeated --severity flags of the call give the `severity` key of its lens."""
        flags = '--item code:2:1 --severity code:first:1,0,1,0,0 --severity code:fix:0,1,0,0,0'
        self.session([call(ts(1), 'c-r', f'anomaly review close --feature demo --session {OTHER_SID} --ticket 03 {flags}'),
                      denied(ts(2), 'c-r', stopped('review close', 'worklog add'))])
        self.run_ok()
        expected = [{'session': OTHER_SID, 'lens': 'code', 'accepted': 2, 'rejected': 1, 'call': 'c-r',
                     'review': 'demo#03', 'severity': {'first': [1, 0, 1, 0, 0], 'fix': [0, 1, 0, 0, 0]}}]
        self.assertEqual(self.tally(), expected)
        (self.root / 'data' / constants.BACKFILL_STAMPS_FILE).unlink()
        self.run_ok()
        self.assertEqual(self.tally(), expected)

    def test_a_denied_review_close_with_a_wrong_sum_or_an_unparsed_severity_flag_rebuilds_the_counts_without_the_key(self):
        """D-19, D-22: the call never becomes a failed record over its severity key."""
        for flag in ('code:first:1,0,0,0,0', 'code:first:1,0,1'):   # a wrong sum; a flag that does not parse
            with self.subTest(flag=flag):
                self.tmp.cleanup()
                self.setUp()
                self.session([call(ts(1), 'c-r', f'anomaly review close --feature demo --session {OTHER_SID} '
                                                 f'--ticket 03 --item code:2:1 --severity {flag}'),
                              denied(ts(2), 'c-r', stopped('review close', 'worklog add'))])
                self.run_ok()
                self.assertEqual(self.tally(), [{'session': OTHER_SID, 'lens': 'code', 'accepted': 2, 'rejected': 1,
                                                 'call': 'c-r', 'review': 'demo#03'}])
                code, out, err = run_cli('backfill', '--status', '--home', str(self.home),
                                         environ={'ANOMALY_PROJECTS': str(self.projects)})
                self.assertNotIn('failed records', out)

    def test_lens_tally_add_and_the_backfill_both_write_their_lines_through_lens_append_tally(self):
        """P1-11 AC3: `lens.append_tally(data, lines)` is the one writer of the tally file; the backfill lines
        still carry `call`, the `lens tally add` lines do not."""
        data = self.root / 'data'
        self.session(self.review_close(items=('code:2:1',)))
        with mock.patch.object(lens, 'append_tally', wraps=lens.append_tally) as writer:
            self.run_ok()
            backfilled = [list(c.args[1]) for c in writer.call_args_list]
            self.assertEqual([c.args[0] for c in writer.call_args_list], [data])
            writer.reset_mock()
            code, out, err = run_cli('lens', 'tally', 'add', '--session', SID, '--lens', 'plan', '--accepted', '1',
                                     '--rejected', '0', '--home', str(self.home), '--data', str(data))
            self.assertEqual((code, err), (0, ''))
            added = [list(c.args[1]) for c in writer.call_args_list]
            self.assertEqual([c.args[0] for c in writer.call_args_list], [data])
        self.assertEqual(backfilled, [[{'session': OTHER_SID, 'lens': 'code', 'accepted': 2, 'rejected': 1,
                                        'call': 'c-r', 'review': 'demo#03'}]])
        self.assertEqual(added, [[{'session': SID, 'lens': 'plan', 'accepted': 1, 'rejected': 0}]])
        self.assertEqual(self.tally(), backfilled[0] + added[0])

    def test_a_bad_line_in_the_tally_file_fails_only_its_session_and_the_run_goes_on(self):
        path = self.root / 'data' / constants.LENS_TALLY_FILE
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'session': OTHER_SID, 'lens': 'bad lens', 'accepted': 1, 'rejected': 0}) + '\n',
                        encoding='utf-8')
        self.session([call(ts(1), 'c-a', f'anomaly review close --feature demo --session {OTHER_SID} --item code:1:0'),
                      denied(ts(2), 'c-a', stopped('review close', 'worklog add')),
                      call(ts(3), 'c-b', f'anomaly review close --feature demo --session {SID} --item code:2:0'),
                      denied(ts(4), 'c-b', stopped('review close', 'worklog add'))])
        code, out, err = self.backfill()
        self.assertEqual(code, 0)
        self.assertEqual([(line['session_id'], line['accepted']) for line in self.lenses()], [(SID, 2)])
        code, out, err = run_cli('backfill', '--status', '--home', str(self.home),
                                 environ={'ANOMALY_PROJECTS': str(self.projects)})
        self.assertIn('backfill: 1 failed records not rebuilt', out)

    def test_a_review_close_denied_at_lens_tally_add_gives_its_tallies_too(self):
        """Its result holds `work unit:` (the worklog add ran first): the call is still seen, its row exists already
        so none is added and none counts as failed."""
        self.session(self.review_close(step='lens tally add', items=('code:1:1',), unit=True))
        self.run_ok()
        self.assertEqual([(line['lens'], line['accepted'], line['rejected']) for line in self.tally()],
                         [('code', 1, 1)])
        self.assertEqual(self.rows(), [])
        code, out, err = run_cli('backfill', '--status', '--home', str(self.home),
                                 environ={'ANOMALY_PROJECTS': str(self.projects)})
        self.assertEqual((code, out, err), (0, '', ''))

    def test_a_denied_delta_review_close_with_of_and_no_ticket_gives_a_tally_marked_feature_and_the_of_value(self):
        """AC-21, D-44."""
        close = (f'anomaly review close --feature demo --session {OTHER_SID} --mode delta --of spec --item plan:1:0')
        self.session([call(ts(1), 'c-d', close), denied(ts(2), 'c-d', stopped('review close', 'lens tally add'))])
        self.run_ok()
        self.assertEqual([(line['lens'], line.get('review')) for line in self.tally()], [('plan', 'demo:spec')])

    def test_a_build_close_denied_at_lens_tally_add_gives_its_model_pick_tallies_and_one_denied_at_worklog_add_none(self):
        """`build close` runs `lens tally add` before `worklog add`: a stop at `worklog add` means the tally was written."""
        close = (f'anomaly build close tickets/05-x.md --feature demo --session {OTHER_SID} --branch feat/x '
                 '--ticket 05 --model-pick-accepted 1 --model-pick-rejected 0 --model-pick-wide-accepted 2 '
                 '--model-pick-wide-rejected 1')
        self.session([call(ts(1), 'c-b1', close), denied(ts(2), 'c-b1', stopped('build close', 'lens tally add')),
                      call(ts(3), 'c-b2', close), denied(ts(4), 'c-b2', stopped('build close', 'worklog add'))])
        self.run_ok()
        self.assertEqual([(line['lens'], line['accepted'], line['rejected'], line['call'], line.get('review'))
                          for line in self.tally()],
                         [('model_pick', 1, 0, 'c-b1', 'demo#05'), ('model_pick_wide', 2, 1, 'c-b1', 'demo#05')])

    def test_a_close_with_a_lens_that_is_not_known_writes_no_tally_but_keeps_its_row_and_counts_one_failed_record(self):
        self.session(self.review_close(items=('code:1:0', 'nosuchlens:1:0')))
        self.run_ok()
        self.assertEqual(self.tally(), [])
        self.assertEqual([row['call'] for row in self.rows()], ['c-r'])
        code, out, err = run_cli('backfill', '--status', '--home', str(self.home),
                                 environ={'ANOMALY_PROJECTS': str(self.projects)})
        self.assertEqual((code, out.splitlines(), err),
                         (0, ['backfilled: 1 rows from sandboxed sessions',
                              'backfill: 1 failed records not rebuilt'], ''))

    def test_a_failed_commit_of_a_rebuilt_tally_is_added_to_the_output_lines(self):
        repo = GitFixture(self.root / 'repo')
        self.home = repo.root / 'anomaly-home'
        repo.write('README.md', 'x\n')
        repo.commit(['README.md'], 'chore: start', datetime(2026, 10, 1).date())
        (repo.root / '.git' / 'index.lock').write_text('', encoding='utf-8')
        self.session(self.review_close(items=('code:2:1',)))
        failures, lines = [], []
        backfill.rebuilt_tallies(self.projects, self.home, self.root / 'data', NOW.date(), failures=failures,
                                 lines=lines)
        self.assertEqual([line.startswith('commit: failed') for line in failures], [True])
        self.assertEqual(lines, [('err', failures[0])])


BATCH_PATH = '/scratch/batch.json'


def write_call(when, call_id, path, content):
    """An assistant entry that runs the Write tool."""
    return assistant(when, 'm-' + call_id, tools=[(call_id, 'Write', {'file_path': path, 'content': content})],
                     sessionId=SID)


def batch_text(*sightings, **batch):
    return json.dumps({'sightings': list(sightings), **batch})


def apply_call(path=BATCH_PATH, form='anomaly'):
    prefix = 'anomaly' if form == 'anomaly' else 'python "/p/scripts/anomaly.py"'
    if '\\' in path and '"' not in path:   # a bare Windows path would lose its backslashes; a quoted one stays
        path = shlex.quote(path)
    return f'{prefix} observe apply --file {path}'


class ObserveBatchTest(BackfillCase):
    def denied_apply(self, content, path=BATCH_PATH, form='anomaly'):
        """A Write of `content` to `path`, then a denied `observe apply --file path`."""
        return [write_call(ts(1), 'w-1', path, content), result(ts(1, second=30), 'w-1', 'written'),
                call(ts(2), 'a-1', apply_call(path, form)), denied(ts(3), 'a-1')]

    def anomaly(self, signature='slow-check'):
        return records.read_anomaly(records.anomaly_path(self.home, signature))

    def home_files(self):
        if not self.home.exists():
            return []
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob('*')
                      if p.is_file() and p.name != constants.BACKFILL_STATUS_FILE)

    def test_the_content_of_the_last_write_before_a_denied_observe_apply_is_recorded_in_both_call_forms(self):
        """AC-6, D-11, D-24: the earlier Write, and a Write to another path, are not the batch."""
        for form in ('anomaly', 'python'):
            with self.subTest(form=form):
                self.tmp.cleanup()
                self.setUp()
                self.session([
                    write_call(ts(0), 'w-0', BATCH_PATH, batch_text(observed('first-draft'))),
                    write_call(ts(0, second=10), 'w-x', '/scratch/other.json', batch_text(observed('other-file'))),
                    *self.denied_apply(batch_text(observed('slow-check')), form=form)])
                code, _, _ = self.backfill()
                self.assertEqual(code, 0)
                self.assertEqual(self.anomaly().sightings[0].split(' · ')[2], SID)
                self.assertEqual(sorted(p.stem for p in (self.home / constants.ANOMALIES_DIR).glob('*.md')),
                                 ['slow-check'])

    def test_a_saved_batch_with_a_new_problem_and_no_effort_is_rebuilt_whole_with_a_blank_effort(self):
        sighting = {key: value for key, value in observed().items() if key != 'effort'}
        self.session(self.denied_apply(batch_text(
            sighting, lenses=[{'session': SID, 'lens': 'plan', 'accepted': 1, 'rejected': 0}],
            kind={'session': SID, 'kind': 'build'})))
        self.run_ok()
        self.assertEqual(self.anomaly().effort, '')
        self.assertEqual([(line['session_id'], line['lens'], line['accepted'])
                          for line in records_lines.load_lenses(self.home)], [(SID, 'plan', 1)])
        self.assertEqual(records_lines.load_session_kinds(self.home)[SID]['kind'], 'build')

    def test_a_write_after_the_denied_call_is_not_the_batch(self):
        """AC-6: only a Write before the call counts."""
        self.session([*self.denied_apply(batch_text(observed('slow-check'))),
                      write_call(ts(4), 'w-2', BATCH_PATH, batch_text(observed('late-draft')))])
        self.backfill()
        self.assertEqual(sorted(p.stem for p in (self.home / constants.ANOMALIES_DIR).glob('*.md')),
                         ['slow-check'])

    def test_a_batch_the_checks_refuse_writes_nothing(self):
        """AC-7: an unknown key (parse_batch), a new problem without a fix, and a lens line with a smaller
        count than the stored one next to a valid sighting."""
        stored = records_lines.lens_record(SID, '2026-10-01', 'security', 3, 1)
        cases = {
            'unknown key': (batch_text(observed('slow-check', bogus=1)), None),
            'no fix': (batch_text(observed('slow-check', fix='')), None),
            'smaller lens': (batch_text(observed('slow-check'), lenses=[
                {'session': SID, 'lens': 'security', 'accepted': 1, 'rejected': 0}]), stored),
        }
        for name, (content, seeded) in cases.items():
            with self.subTest(name):
                self.tmp.cleanup()
                self.setUp()
                if seeded:
                    records_lines.append_lens(self.home, seeded)
                before = self.home_files()
                lens_before = (self.home / constants.LENSES_FILE).read_bytes() if seeded else None
                self.session(self.denied_apply(content))
                code, _, _ = self.backfill()
                self.assertEqual(code, 0)
                self.assertEqual(self.home_files(), before)
                if seeded:
                    self.assertEqual((self.home / constants.LENSES_FILE).read_bytes(), lens_before)

    def test_a_denied_observe_apply_with_no_earlier_write_to_its_file_path_writes_nothing(self):
        """AC-8: no Write at all, and a Write only to another path."""
        cases = {'no write': [],
                 'other path': [write_call(ts(0), 'w-0', '/scratch/other.json', batch_text(observed()))]}
        for name, before in cases.items():
            with self.subTest(name):
                self.tmp.cleanup()
                self.setUp()
                self.session([*before, call(ts(2), 'a-1', apply_call()), denied(ts(3), 'a-1')])
                code, _, _ = self.backfill()
                self.assertEqual(code, 0)
                self.assertEqual(self.home_files(), [])

    def test_a_denied_observe_apply_with_lower_is_never_replayed_and_is_not_a_failed_batch(self):
        """A denied `--lower` apply gives the user exit 2; a replay without `--lower` would refuse the smaller count."""
        self.session([write_call(ts(1), 'w-1', BATCH_PATH, batch_text(observed())),
                      call(ts(2), 'a-1', f'{apply_call()} --lower'), denied(ts(3), 'a-1')])
        code, _, _ = self.backfill()
        self.assertEqual(code, 0)
        self.assertEqual(self.home_files(), [])
        stored = json.loads((self.home / constants.BACKFILL_STATUS_FILE).read_text(encoding='utf-8'))
        self.assertEqual(stored.get('failed', []), [])

    def test_a_saved_batch_line_of_a_plain_apply_after_a_lower_apply_in_one_bash_call_replays_that_batch(self):
        """A `--lower` call prints no saved line, so the line of the second call is the first one printed."""
        path_a, path_b = '/scratch/a.json', '/scratch/b.json'
        command = f'{apply_call(path_a)} --lower && {apply_call(path_b)}'
        self.session([write_call(ts(1), 'w-a', path_a, batch_text(observed('slow-check'))),
                      write_call(ts(1, second=10), 'w-b', path_b, batch_text(observed('other-check'))),
                      call(ts(2), 'a-1', command),
                      result(ts(3), 'a-1', saved('observe batch', path_b))])
        code, _, _ = self.backfill()
        self.assertEqual(code, 0)
        self.assertTrue(records.anomaly_path(self.home, 'other-check').exists())
        self.assertFalse(records.anomaly_path(self.home, 'slow-check').exists())

    def test_a_batch_whose_sighting_is_already_recorded_for_its_session_records_none_twice(self):
        """AC-9: once recorded by the real `observe apply`, once by an earlier backfill run."""
        content = batch_text(observed('slow-check'))
        data = self.root / 'batch.json'
        data.write_text(content, encoding='utf-8')
        code, _, _ = run_cli('observe', 'apply', '--home', str(self.home), '--file', str(data))
        self.assertEqual(code, 0)
        self.session(self.denied_apply(content))
        self.run_ok()
        self.run_ok()
        found = self.anomaly()
        self.assertEqual((found.occurrences, len(found.sightings)), (1, 1))

    def test_a_batch_already_applied_by_its_call_id_is_not_applied_again_when_its_transcript_changes(self):
        """AC-14 (D-11): the problem file is removed between the runs, so only the kept call id can stop a second
        apply."""
        entries = [write_call(later(0), 'w-1', BATCH_PATH, batch_text(observed('slow-check'))),
                   result(later(0, 30), 'w-1', 'written'),
                   call(later(2), 'a-1', apply_call()), denied(later(3), 'a-1')]
        self.session(entries)
        self.run_ok()
        self.assertEqual(self.anomaly().occurrences, 1)
        shutil.rmtree(self.home / constants.ANOMALIES_DIR)
        self.session([*entries, assistant(later(9), 'm-extra')])
        self.run_ok()
        self.assertEqual(list((self.home / constants.ANOMALIES_DIR).glob('*.md')), [])

    def test_rebuilt_batches_counts_a_refused_batch_and_a_missing_write_as_not_rebuilt(self):
        """AC-7, AC-8: (applied, not rebuilt)."""
        self.session([
            write_call(ts(0), 'w-1', '/scratch/good.json', batch_text(observed('slow-check'))),
            call(ts(1), 'a-1', apply_call('/scratch/good.json')), denied(ts(2), 'a-1'),
            write_call(ts(3), 'w-2', '/scratch/bad.json', batch_text(observed('other-check', bogus=1))),
            call(ts(4), 'a-2', apply_call('/scratch/bad.json')), denied(ts(5), 'a-2'),
            call(ts(6), 'a-3', apply_call('/scratch/none.json')), denied(ts(7), 'a-3')])
        self.assertEqual(backfill.rebuilt_batches(self.projects, self.home, datetime(2026, 12, 4).date()), (1, 2))

    def test_a_relative_file_path_is_taken_from_the_cwd_of_the_call(self):
        """AC-6: `--file batch.json` names the Write to `<cwd>/batch.json`."""
        self.session([write_call(ts(1), 'w-1', '/w/batch.json', batch_text(observed('slow-check'))),
                      call(ts(2), 'a-1', apply_call('batch.json'), cwd='/w'), denied(ts(3), 'a-1')])
        self.run_ok()
        self.assertEqual(self.anomaly().sightings[0].split(' · ')[2], SID)

    def test_a_windows_file_path_is_matched_as_written_or_taken_from_a_windows_cwd(self):
        """AC-6: an absolute `C:\\` path is not joined to the cwd; a relative one joins a `C:\\` cwd."""
        windows = r'C:\w\batch.json'
        cases = {'absolute': (f'"{windows}"', '/w'), 'relative': ('batch.json', r'C:\w')}
        for name, (file_arg, cwd) in cases.items():
            with self.subTest(name):
                self.tmp.cleanup()
                self.setUp()
                self.session([write_call(ts(1), 'w-1', windows, batch_text(observed('slow-check'))),
                              call(ts(2), 'a-1', apply_call(file_arg), cwd=cwd), denied(ts(3), 'a-1')])
                self.run_ok()
                self.assertEqual(self.anomaly().sightings[0].split(' · ')[2], SID)

    def test_a_windows_drive_path_is_matched_with_slashes_and_letter_case_ignored(self):
        """AC-6: `--file C:/w/batch.json` names the Write to `c:\\w\\batch.json`."""
        self.session([write_call(ts(1), 'w-1', r'c:\w\batch.json', batch_text(observed('slow-check'))),
                      call(ts(2), 'a-1', apply_call('C:/w/batch.json')), denied(ts(3), 'a-1')])
        self.run_ok()
        self.assertEqual(self.anomaly().sightings[0].split(' · ')[2], SID)

    def test_a_failed_batch_commit_is_named_on_stderr_under_quiet_and_the_exit_stays_0(self):
        """D-2: the batch stays written and the failure has an owner."""
        repo = GitFixture(self.root / 'repo')
        self.home = repo.root / 'anomaly-home'
        repo.write('README.md', 'x\n')
        repo.commit(['README.md'], 'chore: start', datetime(2026, 10, 1).date())
        (repo.root / '.git' / 'index.lock').write_text('', encoding='utf-8')
        self.session(self.denied_apply(batch_text(observed('slow-check'))))
        code, out, err = self.backfill()
        self.assertEqual((code, out), (0, ''))
        self.assertIn('commit: failed', err)
        self.assertEqual(self.anomaly().occurrences, 1)


class SubagentTest(BackfillCase):
    def test_a_denied_call_in_a_subagent_file_is_rebuilt_and_a_result_written_twice_yields_one_row(self):
        """AC-4."""
        self.session([assistant(ts(0), 'm0')])
        entries = [call(ts(1), 'c-sub', worklog_add(ticket='07')), denied(ts(2), 'c-sub'),
                   denied(ts(2), 'c-sub')]
        self.subagent('agent-a1', entries)
        self.run_ok()
        self.assertEqual([(row['call'], row['ticket'], row['session']) for row in self.rows()],
                         [('c-sub', '07', SID)])


class CommitTest(BackfillCase):
    def test_only_the_work_units_file_is_committed_when_home_is_a_git_repository(self):
        """AC-11 (D-2): foreign edits in the repository stay out of the commit."""
        repo = GitFixture(self.root / 'repo')
        self.home = repo.root / 'anomaly-home'
        repo.write('README.md', 'x\n')
        repo.write('anomaly-home/anomalies/older.md', 'an older anomaly\n')
        repo.commit(['README.md', 'anomaly-home/anomalies/older.md'], 'chore: start', datetime(2026, 10, 1).date())
        repo.write('README.md', 'edited elsewhere\n')
        repo.write('anomaly-home/anomalies/older.md', 'edited in home\n')
        before = repo.git('rev-parse', 'HEAD').strip()
        self.session([call(ts(1), 'c-1', worklog_add()), denied(ts(2), 'c-1')])
        self.assertEqual(self.backfill()[0], 0)
        self.assertNotEqual(repo.git('rev-parse', 'HEAD').strip(), before)
        self.assertEqual(sorted(repo.git('show', '--name-only', '--format=', 'HEAD~1').split()),
                         ['anomaly-home/work-units.jsonl'])
        self.assertEqual(sorted(repo.git('show', '--name-only', '--format=', 'HEAD').split()),
                         ['anomaly-home/backfill-status.json'])
        self.assertEqual(sorted(repo.status()), [' M README.md', ' M anomaly-home/anomalies/older.md'])

    def test_a_failed_commit_is_named_on_stderr_under_quiet_and_the_exit_stays_0(self):
        """D-2: the rows stay written and the failure has an owner; observe and worklog exit 0 on it too."""
        repo = GitFixture(self.root / 'repo')
        self.home = repo.root / 'anomaly-home'
        repo.write('README.md', 'x\n')
        repo.commit(['README.md'], 'chore: start', datetime(2026, 10, 1).date())
        (repo.root / '.git' / 'index.lock').write_text('', encoding='utf-8')
        self.session([call(ts(1), 'c-1', worklog_add()), denied(ts(2), 'c-1')])
        code, out, err = self.backfill()
        self.assertEqual((code, out), (0, ''))
        self.assertIn('commit: failed', err)
        self.assertEqual([row['call'] for row in self.rows()], ['c-1'])


class RepairSessionsTest(BackfillCase):
    """AC-3 to AC-5 (D-13, D-24, D-26, D-31, D-45): `backfill --repair-sessions` moves the work-unit rows stored
    under a random session id to the session of the transcript that holds the call with that `--session`."""
    RANDOM_SUB, RANDOM_OTHER, RANDOM_NONE, RANDOM_TWO = 'rand-sub', 'rand-other', 'rand-none', 'rand-two'

    def repair(self, *extra):
        return run_cli('backfill', '--repair-sessions', '--home', str(self.home), '--data', str(self.root / 'data'),
                       *extra, environ={'ANOMALY_PROJECTS': str(self.projects)}, now=self.now)

    def home_files(self):
        return {str(path.relative_to(self.home)): path.read_bytes()
                for path in sorted(self.home.rglob('*')) if path.is_file()}

    def commits(self, repo):
        return int(repo.git('rev-list', '--count', 'HEAD').strip())

    def test_a_dry_run_changes_no_file_and_a_write_moves_only_the_rows_one_session_holds_and_a_rerun_changes_nothing(self):
        repo = GitFixture(self.root / 'repo')
        self.home = repo.root / 'anomaly-home'
        row = '{"feature": "demo",  "stage": "build", "session": "%s", "date": "2026-10-01", "ended": "2026-10-01 10:00"}\n'
        lines = [row % sid for sid in (SID, self.RANDOM_SUB, self.RANDOM_OTHER, self.RANDOM_NONE, self.RANDOM_TWO)]
        work_units = ''.join(lines)
        lenses = '{"session": "%s",  "lens": "code"}\n' % self.RANDOM_SUB
        repo.write('anomaly-home/' + constants.WORK_UNITS_FILE, work_units)
        repo.write('anomaly-home/' + constants.LENSES_FILE, lenses)
        repo.commit(['anomaly-home/' + constants.WORK_UNITS_FILE, 'anomaly-home/' + constants.LENSES_FILE],
                    'chore: start', datetime(2026, 10, 1).date())
        # SID holds its own row, the id of its subagent and the id two sessions hold; OTHER_SID holds its own id and
        # the id two sessions hold.
        self.session([call(ts(1), 'c-1', worklog_add(session=self.RANDOM_TWO))])
        self.subagent('agent-1', [call(ts(2), 'c-2', worklog_add(session=self.RANDOM_SUB))])
        self.session([call(ts(3), 'c-3', worklog_add(session=self.RANDOM_OTHER)),
                      call(ts(4), 'c-4', worklog_add(session=self.RANDOM_TWO))], sid=OTHER_SID)
        before, head, count = self.home_files(), repo.git('rev-parse', 'HEAD'), self.commits(repo)

        code, out, err = self.repair()
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(out.splitlines(), ['repair: 4 work-unit rows under unknown session ids; 2 can be mapped, '
                                            '2 cannot be mapped (dry run, nothing written)'])
        self.assertEqual((self.home_files(), repo.git('rev-parse', 'HEAD')), (before, head))

        code, out, err = self.repair('--write')
        self.assertEqual((code, err), (0, ''))
        prefix, separator, backup = out.strip().partition('; backup: ')
        self.assertEqual((prefix, separator), ('repair: 2 work-unit rows moved to their session '
                                                '(delete the backup once the repair looks right)', '; backup: '))
        self.assertEqual(Path(backup).read_bytes(), work_units.encode('utf-8'))
        moved = [json.loads(line) for line in (self.home / constants.WORK_UNITS_FILE).read_text('utf-8').splitlines()]
        self.assertEqual([item['session'] for item in moved],
                         [SID, SID, OTHER_SID, self.RANDOM_NONE, self.RANDOM_TWO])
        written = (self.home / constants.WORK_UNITS_FILE).read_bytes().splitlines(keepends=True)
        for index in (0, 3, 4):
            self.assertEqual(written[index], lines[index].encode('utf-8'))
        self.assertEqual(self.commits(repo), count + 1)
        self.assertEqual((self.home / constants.LENSES_FILE).read_text('utf-8'), lenses)

        after, head, count = self.home_files(), repo.git('rev-parse', 'HEAD'), self.commits(repo)
        code, out, err = self.repair('--write')
        self.assertEqual((code, out, err), (0, 'repair: nothing to repair\n', ''))
        self.assertEqual((self.home_files(), repo.git('rev-parse', 'HEAD')), (after, head))


class RepairEdgesTest(BackfillCase):
    """The edges of `backfill --repair-sessions` (ADR-0081): the lock, no file, the option check, a byte order mark,
    the backup name and a row appended while the run works."""
    repair = RepairSessionsTest.repair
    home_files = RepairSessionsTest.home_files
    ROW = '{"feature":"demo","stage":"build","session":"%s","date":"2026-10-01","ended":"2026-10-01 10:00"}\n'

    def rows_file(self, text):
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / constants.WORK_UNITS_FILE).write_bytes(text.encode('utf-8'))

    def test_a_row_whose_holding_transcript_stem_is_no_valid_session_id_is_not_moved_and_cannot_be_mapped(self):
        self.session([call(ts(1), 'c-1', worklog_add(session='rand-a'))], sid='bad session')
        self.session([call(ts(2), 'c-2', worklog_add(session='rand-b'))])
        self.rows_file((self.ROW % 'rand-a') + (self.ROW % 'rand-b'))
        code, out, err = self.repair()
        self.assertEqual((code, err), (0, ''))
        self.assertIn('2 work-unit rows under unknown session ids; 1 can be mapped, 1 cannot be mapped', out)
        self.repair('--write')
        moved = [json.loads(line)['session'] for line in (self.home / constants.WORK_UNITS_FILE).read_text('utf-8').splitlines()]
        self.assertEqual(moved, ['rand-a', SID])

    def test_a_write_that_finds_the_lock_held_says_so_exits_0_and_changes_no_file(self):
        self.session([call(ts(1), 'c-1', worklog_add(session='rand-a'))])
        self.rows_file(self.ROW % 'rand-a')
        (self.home / 'backfill.lock').write_text('another run', encoding='utf-8')
        before = self.home_files()
        with mock.patch.object(constants, 'METRICS_LOCK_WAIT_SECONDS', 0.2):
            code, out, err = self.repair('--write')
        self.assertEqual((code, err), (0, ''))
        self.assertTrue(out.startswith('backfill: skipped, another run holds '), out)
        self.assertEqual(self.home_files(), before)

    def test_with_no_work_units_file_the_repair_has_nothing_to_repair_and_writes_no_file(self):
        self.session([call(ts(1), 'c-1', worklog_add(session='rand-a'))])
        for extra in ((), ('--write',)):
            with self.subTest(extra=extra):
                self.assertEqual(self.repair(*extra), (0, 'repair: nothing to repair\n', ''))
                self.assertEqual(self.home_files() if self.home.exists() else {}, {})

    def test_write_without_repair_sessions_is_a_usage_error(self):
        code, out, err = run_cli('backfill', '--write', '--home', str(self.home), now=self.now)
        self.assertEqual((code, out), (2, ''))
        self.assertIn('--write needs --repair-sessions', err)

    def test_a_row_led_by_a_byte_order_mark_is_moved_and_keeps_its_mark_and_the_backup_is_named_by_the_clock(self):
        self.session([call(ts(1), 'c-1', worklog_add(session='rand-a'))])
        text = '\ufeff' + self.ROW % 'rand-a'
        self.rows_file(text)
        code, out, err = self.repair('--write')
        self.assertEqual((code, err), (0, ''))
        written = (self.home / constants.WORK_UNITS_FILE).read_bytes()
        self.assertTrue(written.startswith('\ufeff'.encode('utf-8')))
        self.assertEqual(json.loads(written.decode('utf-8-sig'))['session'], SID)
        backup = Path(out.strip().partition('; backup: ')[2])
        self.assertEqual(backup.name, f'{constants.WORK_UNITS_FILE}.20260901-000000.bak')
        self.assertEqual(backup.read_bytes(), text.encode('utf-8'))

    def test_a_row_appended_while_the_run_works_is_kept_and_planned_too(self):
        self.session([call(ts(1), 'c-1', worklog_add(session='rand-a')),
                      call(ts(2), 'c-2', worklog_add(session='rand-late'))])
        self.rows_file(self.ROW % 'rand-a')
        real, appended = backfill_repair.repair_plan, []

        def plan_then_append(sessions, home):
            plan = real(sessions, home)
            if not appended:
                appended.append(True)
                with open(self.home / constants.WORK_UNITS_FILE, 'a', encoding='utf-8', newline='') as handle:
                    handle.write(self.ROW % 'rand-late')
            return plan

        with mock.patch.object(backfill_repair, 'repair_plan', plan_then_append):
            code, out, err = self.repair('--write')
        self.assertEqual((code, err), (0, ''))
        self.assertTrue(out.startswith('repair: 2 work-unit rows moved to their session (delete the backup once the repair looks right); backup: '), out)
        self.assertEqual([row['session'] for row in self.rows()], [SID, SID])
        backup = Path(out.strip().partition('; backup: ')[2])
        self.assertEqual(backup.read_text('utf-8').count('rand-late'), 1)

    def test_a_row_appended_after_the_plan_is_made_again_stops_the_write_with_exit_2_and_changes_nothing_else(self):
        self.session([call(ts(1), 'c-1', worklog_add(session='rand-a'))])
        self.rows_file(self.ROW % 'rand-a')
        real, appended = backfill_repair.repair_plan, []

        def plan_then_append(sessions, home):
            plan = real(sessions, home)
            if len(appended) < 2:   # the first append makes the run plan again, the second comes after that plan
                appended.append(True)
                with open(self.home / constants.WORK_UNITS_FILE, 'a', encoding='utf-8', newline='') as handle:
                    handle.write(self.ROW % f'rand-late-{len(appended)}')
            return plan

        with mock.patch.object(backfill_repair, 'repair_plan', plan_then_append):
            code, out, err = self.repair('--write')
        self.assertEqual((code, out), (2, ''))
        self.assertIn('changed while the repair ran', err)
        self.assertEqual([row['session'] for row in self.rows()], ['rand-a', 'rand-late-1', 'rand-late-2'])
        self.assertEqual(sorted(self.home_files()), [constants.WORK_UNITS_FILE])

    def test_a_file_that_loses_its_mappable_rows_while_the_run_works_has_nothing_to_repair_and_no_backup(self):
        self.session([call(ts(1), 'c-1', worklog_add(session='rand-a'))])
        repo = GitFixture(self.root / 'repo')
        self.home = repo.root / 'anomaly-home'
        repo.write('anomaly-home/' + constants.WORK_UNITS_FILE, self.ROW % 'rand-a')
        repo.commit(['anomaly-home/' + constants.WORK_UNITS_FILE], 'chore: start', datetime(2026, 10, 1).date())
        head = repo.git('rev-parse', 'HEAD')
        real, rewritten = backfill_repair.repair_plan, []

        def plan_then_rewrite(sessions, home):
            plan = real(sessions, home)
            if not rewritten:
                rewritten.append(True)
                (self.home / constants.WORK_UNITS_FILE).write_text(self.ROW % 'rand-none', encoding='utf-8', newline='')
            return plan

        with mock.patch.object(backfill_repair, 'repair_plan', plan_then_rewrite):
            code, out, err = self.repair('--write')
        self.assertEqual((code, out, err), (0, 'repair: nothing to repair\n', ''))
        self.assertEqual([p.name for p in self.home.iterdir() if p.name.endswith('.bak')], [])
        self.assertEqual(repo.git('rev-parse', 'HEAD'), head)


class LockTest(BackfillCase):
    def test_a_run_that_finds_the_lock_held_exits_0_and_writes_nothing(self):
        """AC-13: the lock is `backfill.lock` in home, by the pattern of `metrics.lock`; the wait is patched small."""
        self.session([call(ts(1), 'c-1', worklog_add()), denied(ts(2), 'c-1')])
        self.home.mkdir(parents=True)
        (self.home / 'backfill.lock').write_text('another run', encoding='utf-8')
        with mock.patch.object(constants, 'METRICS_LOCK_WAIT_SECONDS', 0.2):
            code, _, _ = self.backfill()
        self.assertEqual(code, 0)
        self.assertEqual(self.rows(), [])
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ['backfill.lock'])

    def test_a_run_touches_its_lock_file_after_each_transcript(self):
        """AC-15 (D-12): `os.utime` on the lock, so a run past the stale age keeps it."""
        self.session([call(later(1), 'c-1', worklog_add()), denied(later(2), 'c-1')])
        self.session([call(later(1), 'c-2', worklog_add(ticket='02')), denied(later(2), 'c-2')], sid=OTHER_SID)
        with mock.patch('os.utime', wraps=os.utime) as touched:
            self.run_ok()
        locks = [args for args, _ in touched.call_args_list if Path(str(args[0])).name == 'backfill.lock']
        self.assertGreaterEqual(len(locks), 2)


class StatusTest(BackfillCase):
    """AC-12, AC-14 to AC-17, AC-29, AC-30: the status `backfill` keeps in home and `backfill --status` prints
    (D-33, D-38). The tests read it through the CLI output, not through the file."""
    BACKFILLED = 'backfilled: {} rows from sandboxed sessions'
    NOT_REBUILT = 'backfill: {} failed records not rebuilt'
    FAILED = 'backfill: last run failed: '
    denied_apply = ObserveBatchTest.denied_apply

    def status(self, *extra):
        return run_cli('backfill', '--status', '--home', str(self.home), '--data', str(self.root / 'data'), *extra,
                       environ={'ANOMALY_PROJECTS': str(self.projects)})

    def status_lines(self):
        code, out, err = self.status()
        self.assertEqual((code, err), (0, ''))
        return out.splitlines()

    def rebuilt_call(self, call_id='c-ok', minute=1, ticket='01'):
        """A denied `worklog add` that is rebuilt."""
        return [call(ts(minute), call_id, worklog_add(ticket=ticket)), denied(ts(minute, second=30), call_id)]

    def bad_call(self, call_id='c-bad', minute=3):
        """A denied `worklog add` whose --session value is not an identifier: it cannot be rebuilt."""
        return [call(ts(minute), call_id, worklog_add(session='a/b')), denied(ts(minute, second=30), call_id)]

    def use_repo_home(self):
        repo = GitFixture(self.root / 'repo')
        self.home = repo.root / 'anomaly-home'
        repo.write('README.md', 'x\n')
        repo.commit(['README.md'], 'chore: start', datetime(2026, 10, 1).date())
        return repo

    def test_with_nothing_failed_the_status_prints_nothing(self):
        """AC-14."""
        self.session([call(ts(1), 'c-1', worklog_add()), result(ts(2), 'c-1', 'work unit: demo build')])
        self.run_ok()
        self.assertEqual(self.status(), (0, '', ''))

    def test_rebuilt_rows_and_batches_are_the_n_of_the_backfilled_line_over_every_transcript_on_disk(self):
        """AC-15, AC-14: a row and a batch make n = 2, in two transcripts; a second run, which skips the row
        already in home, keeps n = 2."""
        self.session(self.rebuilt_call())
        self.session(self.denied_apply(batch_text(observed('slow-check'))), sid=OTHER_SID)
        self.run_ok()
        self.assertEqual(self.status_lines(), [self.BACKFILLED.format(2)])
        self.run_ok()
        self.assertEqual(self.status_lines(), [self.BACKFILLED.format(2)])

    def count_reads(self):
        """Run backfill and return how many transcript reads it made."""
        with mock.patch('anomaly_loop.metrics.iter_entries', wraps=metrics.iter_entries) as reads:
            self.run_ok()
        return reads.call_count

    def test_a_call_id_found_in_two_transcripts_counts_once_in_the_sum_whichever_of_them_is_read_again(self):
        """The id is kept per transcript, so a run that reads only the second one does not count it twice."""
        self.session(self.rebuilt_call())
        self.subagent('agent-a1', self.rebuilt_call())
        self.run_ok()
        self.assertEqual(self.status_lines(), [self.BACKFILLED.format(1)])
        self.subagent('agent-a1', [*self.rebuilt_call(), assistant(ts(9), 'm-extra')])
        self.run_ok()
        self.assertEqual(self.status_lines(), [self.BACKFILLED.format(1)])
        self.session([*self.rebuilt_call(), assistant(ts(9), 'm-extra')])
        self.run_ok()
        self.assertEqual(self.status_lines(), [self.BACKFILLED.format(1)])

    def test_a_transcript_unchanged_since_the_last_good_run_is_not_read_and_a_grown_one_is(self):
        """Size and mtime per transcript are kept in the status; the counts of a skipped transcript are kept."""
        self.session(self.rebuilt_call())
        self.session(self.bad_call(), sid=OTHER_SID)
        self.assertGreater(self.count_reads(), 0)
        self.assertEqual(self.count_reads(), 0)
        self.assertEqual(self.status_lines(), [self.BACKFILLED.format(1), self.NOT_REBUILT.format(1)])
        self.session([*self.rebuilt_call(), *self.rebuilt_call('c-two', minute=5, ticket='02')])
        self.assertGreater(self.count_reads(), 0)
        self.assertEqual([row['call'] for row in self.rows()], ['c-ok', 'c-two'])
        self.assertEqual(self.status_lines(), [self.BACKFILLED.format(2), self.NOT_REBUILT.format(1)])

    def test_the_first_run_stores_a_since_time_and_no_run_rebuilds_a_denied_call_older_than_it(self):
        """AC-12 (D-1): the old call is skipped on the first run and a later one; the since time stays."""
        self.now = NOW
        entries = [*self.rebuilt_call('c-old', ticket='01'),
                   call(later(1), 'c-new', worklog_add(ticket='02')), denied(later(2), 'c-new')]
        self.session(entries)
        self.run_ok()
        since = json.loads((self.home / constants.BACKFILL_STATUS_FILE).read_text(encoding='utf-8')).get('since')
        self.assertIsNotNone(since)
        self.assertEqual([row['call'] for row in self.rows()], ['c-new'])
        self.session([*entries, assistant(ts(9), 'm-extra')])
        self.run_ok()
        stored = json.loads((self.home / constants.BACKFILL_STATUS_FILE).read_text(encoding='utf-8'))
        self.assertEqual(stored.get('since'), since)
        self.assertEqual([row['call'] for row in self.rows()], ['c-new'])

    def test_a_denied_call_at_exactly_the_since_time_is_rebuilt_and_one_a_second_earlier_is_not(self):
        """The since rule is `called < since_epoch` in `anomaly_loop/hosts/claude/backfill_rows.py`: the first run
        sets `since` to the clock, here NOW; the edge call is kept, the earlier one skipped."""
        self.now = NOW
        at_since = ts(0, hour=12, day=4)
        before = ts(59, second=59, hour=11, day=4)
        self.session([call(before, 'c-before', worklog_add(ticket='01')), denied(before, 'c-before'),
                      call(at_since, 'c-at', worklog_add(ticket='02')), denied(at_since, 'c-at')])
        self.run_ok()
        self.assertEqual([row['call'] for row in self.rows()], ['c-at'])

    def test_a_first_run_that_fails_keeps_its_since_time_so_the_next_run_on_a_later_clock_rebuilds_the_calls_between(self):
        """AC-12 (D-1): every writer of the status keeps the since time of the first run."""
        self.session(self.rebuilt_call())
        self.home.mkdir(parents=True)
        (self.home / constants.WORK_UNITS_FILE).write_bytes(b'\xff\xfe\n')
        self.assertEqual(self.backfill()[0], 2)
        (self.home / constants.WORK_UNITS_FILE).unlink()
        self.now = NOW
        self.run_ok()
        self.assertEqual([row['call'] for row in self.rows()], ['c-ok'])

    def test_the_stamps_of_one_home_do_not_skip_transcripts_for_another_home_with_the_same_data_folder(self):
        self.session(self.rebuilt_call())
        self.run_ok()
        self.home = self.root / 'other-home'
        self.run_ok()
        self.assertEqual([row['call'] for row in self.rows()], ['c-ok'])

    def test_a_grown_transcript_with_nothing_new_makes_no_commit_in_home(self):
        """The stamps live in the data folder, not in the committed status file."""
        repo = self.use_repo_home()
        self.session(self.rebuilt_call())
        self.run_ok()
        head = repo.git('rev-parse', 'HEAD')
        self.session([*self.rebuilt_call(), assistant(ts(9), 'm-extra')])
        self.run_ok()
        self.assertEqual(repo.git('rev-parse', 'HEAD'), head)
        self.assertNotIn('size', (self.home / constants.BACKFILL_STATUS_FILE).read_text(encoding='utf-8'))

    def test_a_transcript_that_vanishes_between_the_two_listings_does_not_stop_the_run_and_the_status_is_written(self):
        """The stamps come from the first listing; the readers list again, so a transcript deleted in between has no entry."""
        self.session(self.rebuilt_call())
        self.session(self.rebuilt_call('c-two', minute=5, ticket='02'), sid=OTHER_SID)
        listing = backfill_rows.transcript_paths
        listings = []

        def vanishing(projects):
            paths = listing(projects)
            listings.append(paths)
            return paths if len(listings) == 1 else [path for path in paths if OTHER_SID not in path.name]

        with mock.patch.object(backfill_rows, 'transcript_paths', vanishing):
            self.run_ok()
        self.assertGreater(len(listings), 1)
        self.assertEqual([row['call'] for row in self.rows()], ['c-ok'])
        self.assertTrue((self.home / constants.BACKFILL_STATUS_FILE).exists())

    def test_a_failed_run_does_not_advance_the_saved_position_of_a_transcript_it_did_not_finish(self):
        self.session(self.rebuilt_call())
        self.run_ok()
        good = (self.home / constants.WORK_UNITS_FILE).read_bytes()
        self.session([*self.rebuilt_call(), *self.rebuilt_call('c-two', minute=5, ticket='02')])
        (self.home / constants.WORK_UNITS_FILE).write_bytes(b'\xff\xfe\n')
        self.assertEqual(self.backfill()[0], 2)
        (self.home / constants.WORK_UNITS_FILE).write_bytes(good)
        self.run_ok()
        self.assertEqual([row['call'] for row in self.rows()], ['c-ok', 'c-two'])

    def test_a_batch_that_records_nothing_new_still_counts_as_rebuilt(self):
        """Amended on AC-16 (ticket 03 feature review): the batch of a second run is already recorded."""
        self.session(self.denied_apply(batch_text(observed('slow-check'))))
        self.run_ok()
        self.run_ok()
        self.assertEqual(self.status_lines(), [self.BACKFILLED.format(1)])

    def test_records_that_could_not_be_rebuilt_are_the_m_of_the_not_rebuilt_line(self):
        """AC-16: a call with a bad --session value and a refused batch make m = 2, and stay 2 on a second run."""
        self.session([*self.bad_call(), *self.denied_apply(batch_text(observed('slow-check', bogus=1)))])
        self.run_ok()
        self.assertEqual(self.status_lines(), [self.NOT_REBUILT.format(2)])
        self.run_ok()
        self.assertEqual(self.status_lines(), [self.NOT_REBUILT.format(2)])

    def test_with_n_rebuilt_and_m_not_the_backfilled_line_comes_first(self):
        """AC-29."""
        self.session([*self.rebuilt_call(), *self.bad_call()])
        self.run_ok()
        self.assertEqual(self.status_lines(), [self.BACKFILLED.format(1), self.NOT_REBUILT.format(1)])

    def test_a_failed_commit_makes_the_status_one_last_run_failed_line_with_a_one_line_reason(self):
        """AC-17: the work-units commit, and the commit of a batch."""
        cases = {'work units': self.rebuilt_call(),
                 'batch': self.denied_apply(batch_text(observed('slow-check')))}
        for name, entries in cases.items():
            with self.subTest(name):
                self.tmp.cleanup()
                self.setUp()
                repo = self.use_repo_home()
                (repo.root / '.git' / 'index.lock').write_text('', encoding='utf-8')
                self.session(entries)
                self.assertEqual(self.backfill()[0], 0)
                lines = self.status_lines()
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith(self.FAILED), lines)
                self.assertTrue(lines[0][len(self.FAILED):].strip(), lines)
                self.assertTrue(lines[0].startswith(self.FAILED + 'commit failed'), lines)
                self.assertNotIn(self.root.name, lines[0])

    def test_a_record_error_naming_a_file_is_kept_without_the_path(self):
        """The status is committed in home and holds no absolute path: a work-units file that is not UTF-8."""
        self.session(self.rebuilt_call())
        self.home.mkdir(parents=True)
        (self.home / constants.WORK_UNITS_FILE).write_bytes(b'\xff\xfe\n')
        code, _, _ = self.backfill()
        self.assertEqual(code, 2)
        lines = self.status_lines()
        self.assertEqual(lines, [self.FAILED + 'not UTF-8 text'])

    def test_a_second_run_over_the_same_transcripts_writes_no_record_no_status_change_and_no_commit(self):
        """AC-12: a row, a batch and a not rebuilt call; the second run is on a later day, when
        an applied batch would rewrite INDEX.md with that day's date."""
        repo = self.use_repo_home()
        self.session([*self.rebuilt_call(), *self.bad_call(), *self.denied_apply(batch_text(observed('slow-check')))])
        first = datetime(2026, 9, 30, 12).astimezone()
        later = datetime(2026, 12, 6, 12).astimezone()
        environ = {'ANOMALY_PROJECTS': str(self.projects)}
        extra = ('--home', str(self.home), '--data', str(self.root / 'data'))
        self.assertEqual(run_cli('backfill', '--quiet', *extra, environ=environ, now=first), (0, '', ''))
        self.assertEqual(repo.status(), [])
        head = repo.git('rev-parse', 'HEAD')
        files = {p: p.read_bytes() for p in self.home.rglob('*') if p.is_file()}
        self.assertEqual(run_cli('backfill', '--quiet', *extra, environ=environ, now=later), (0, '', ''))
        self.assertEqual(repo.git('rev-parse', 'HEAD'), head)
        self.assertEqual(repo.status(), [])
        self.assertEqual({p: p.read_bytes() for p in self.home.rglob('*') if p.is_file()}, files)

    def test_a_denied_seen_mark_write_prints_the_status_then_the_terminal_line_and_exits_0(self):
        """AC-30 (D-34, D-38): the status lines come first; the line repeats the command as it was typed."""
        self.session([*self.rebuilt_call(), *self.bad_call()])
        self.run_ok()
        argv = ['backfill', '--status', '--home', self.home.as_posix(), '--data', (self.root / 'data').as_posix()]
        for number in (1, 13, 30):
            with self.subTest(errno=number), posix_terminal(), \
                    mock.patch('pathlib.Path.write_bytes', side_effect=OSError(number, 'no')):
                code, out, err = run_cli(*argv, environ={'ANOMALY_PROJECTS': str(self.projects)})
                line = denied_route.line(argv)
            self.assertEqual((code, err), (0, ''))
            self.assertEqual(out.splitlines(), [self.BACKFILLED.format(1), self.NOT_REBUILT.format(1), line])

    def test_a_denied_lock_file_still_prints_the_status_lines_before_the_terminal_line(self):
        """A read-only home: the lock cannot be created, and the lines of the first read are not lost."""
        self.session([*self.rebuilt_call(), *self.bad_call()])
        self.run_ok()
        argv = ['backfill', '--status', '--home', self.home.as_posix(), '--data', (self.root / 'data').as_posix()]
        real_open = os.open

        def deny_lock(path, *args, **kwargs):
            if str(path).endswith(backfill.LOCK_FILE):
                raise OSError(30, 'Read-only file system')
            return real_open(path, *args, **kwargs)

        with posix_terminal(), mock.patch('os.open', side_effect=deny_lock):
            code, out, err = run_cli(*argv, environ={'ANOMALY_PROJECTS': str(self.projects)})
            line = denied_route.line(argv)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(out.splitlines(), [self.BACKFILLED.format(1), self.NOT_REBUILT.format(1), line])

    def test_a_run_that_raises_is_kept_as_the_last_run_failed_line_and_a_later_good_run_clears_it(self):
        """AC-17 (D-6): a missing transcript folder; the previous counts stay."""
        self.session(self.rebuilt_call())
        self.run_ok()
        code, _, err = run_cli('backfill', '--quiet', '--home', str(self.home), '--projects', str(self.root / 'none'),
                               environ={})
        self.assertEqual(code, 2)
        self.assertIn('transcript folder not found', err)
        lines = self.status_lines()
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith(self.FAILED + 'transcript folder not found'), lines)
        self.assertNotIn(self.root.name, lines[0])
        self.run_ok()
        self.assertEqual(self.status_lines(), [self.BACKFILLED.format(1)])

    def test_a_denied_write_of_the_failure_does_not_mask_the_error(self):
        """A write of the failure that is itself denied: the original error is still raised."""
        with mock.patch('pathlib.Path.write_bytes', side_effect=OSError(30, 'Read-only file system')):
            code, _, err = run_cli('backfill', '--quiet', '--home', str(self.home),
                                   '--projects', str(self.root / 'none'), environ={})
        self.assertEqual(code, 2)
        self.assertIn('transcript folder not found', err)

    def test_an_os_error_in_the_run_is_kept_with_its_strerror_and_not_its_filename(self):
        """The failure is stored inside the lock; the reason of an OSError holds no path."""
        self.session(self.rebuilt_call())
        secret = str(self.root / 'secret-file')
        with mock.patch('anomaly_loop.hosts.claude.backfill_rows.rebuilt_rows', side_effect=OSError(5, 'Input/output error', secret)):
            code, _, err = self.backfill()
        self.assertEqual(code, 2)
        lines = self.status_lines()
        self.assertEqual(lines, [self.FAILED + 'Input/output error'])

    def test_an_os_error_while_taking_the_lock_is_kept_with_its_strerror_and_not_its_filename(self):
        self.session(self.rebuilt_call())
        secret = str(self.root / 'secret-file')
        with mock.patch('anomaly_loop.files.file_lock', side_effect=OSError(5, 'Input/output error', secret)):
            code, _, _ = self.backfill()
        self.assertEqual(code, 2)
        self.assertEqual(self.status_lines(), [self.FAILED + 'Input/output error'])

    def test_a_status_call_that_finds_the_lock_held_prints_the_lines_and_the_running_line_and_writes_nothing(self):
        """The seen mark is a read-modify-write, so it takes the lock of a run: held, it prints the status lines,
        then the running line, and exits 0."""
        self.session(self.bad_call())
        self.run_ok()
        stored = (self.home / constants.BACKFILL_STATUS_FILE).read_bytes()
        (self.home / 'backfill.lock').write_text('another run', encoding='utf-8')
        self.assertEqual(self.status(), (0, self.NOT_REBUILT.format(1) + '\nbackfill: a backfill is running\n', ''))
        self.assertEqual((self.home / constants.BACKFILL_STATUS_FILE).read_bytes(), stored)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [constants.BACKFILL_STATUS_FILE, 'backfill.lock'])

    def test_a_not_rebuilt_batch_is_stored_by_its_path_inside_the_projects_folder(self):
        """The status holds no absolute path, and the key does not change with the projects folder."""
        self.session(self.denied_apply(batch_text(observed('slow-check', bogus=1))))
        self.run_ok()
        stored = (self.home / constants.BACKFILL_STATUS_FILE).read_text(encoding='utf-8')
        self.assertIn(f'C--Work-demo/{SID}.jsonl#0', stored)
        self.assertNotIn(self.root.name, stored)

    def test_the_key_of_a_batch_is_the_forward_slash_path_inside_the_projects_folder_on_both_systems(self):
        cases = ((PurePosixPath('/home/u/.claude/projects'), PurePosixPath('/home/u/.claude/projects/p-demo/s.jsonl')),
                 (PureWindowsPath('C:/Users/u/.claude/projects'),
                  PureWindowsPath('C:/Users/u/.claude/projects/p-demo/s.jsonl')))
        for projects, path in cases:
            with self.subTest(type(path).__name__):
                self.assertEqual(backfill.batch_key(projects, path, 2), 'p-demo/s.jsonl#2')

    def test_a_denied_read_of_the_status_takes_the_terminal_route(self):
        """The Amended line on AC-30: the read is in the handler, so it gets the line and exit 0."""
        self.session(self.rebuilt_call())
        self.run_ok()
        argv = ['backfill', '--status', '--home', self.home.as_posix(), '--data', (self.root / 'data').as_posix()]
        with posix_terminal(), mock.patch('pathlib.Path.read_text', side_effect=OSError(13, 'no')):
            code, out, err = run_cli(*argv, environ={'ANOMALY_PROJECTS': str(self.projects)})
            line = denied_route.line(argv)
        self.assertEqual((code, out.splitlines(), err), (0, [line], ''))

    def test_a_rows_commit_that_failed_is_retried_by_a_run_with_no_new_work_and_the_failure_clears(self):
        """Each run first commits the work-units file it left uncommitted; the failure clears after that commit."""
        repo = self.use_repo_home()
        lock = repo.root / '.git' / 'index.lock'
        lock.write_text('', encoding='utf-8')
        self.session(self.rebuilt_call())
        self.assertEqual(self.backfill()[0], 0)
        self.assertTrue(self.status_lines()[0].startswith(self.FAILED + 'commit failed'))
        lock.unlink()
        self.run_ok()
        self.assertEqual(repo.status(), [])
        self.assertEqual(self.status_lines(), [self.BACKFILLED.format(1)])

    def test_the_files_of_an_observe_batch_whose_commit_failed_are_committed_by_a_run_with_no_new_work(self):
        """The anomaly, the index and the lens file of a batch stay out of every later commit unless a run commits
        them; an unrelated edit in the same folder stays out."""
        repo = self.use_repo_home()
        repo.write('anomaly-home/notes.md', 'a note\n')
        repo.commit(['anomaly-home/notes.md'], 'chore: note', datetime(2026, 10, 1).date())
        repo.write('anomaly-home/notes.md', 'edited in home\n')
        lock = repo.root / '.git' / 'index.lock'
        lock.write_text('', encoding='utf-8')
        self.session(self.denied_apply(batch_text(observed('slow-check'),
                                                  lenses=[{'session': SID, 'lens': 'plan', 'accepted': 1,
                                                           'rejected': 0}])))
        code, out, err = self.backfill()
        self.assertIn('commit: failed', err)
        self.assertIn('?? anomaly-home/anomalies/slow-check.md', repo.status())
        lock.unlink()
        self.run_ok()
        self.assertEqual(repo.status(), [' M anomaly-home/notes.md'])

    def test_the_failure_stays_while_the_retried_commit_still_fails(self):
        repo = self.use_repo_home()
        (repo.root / '.git' / 'index.lock').write_text('', encoding='utf-8')
        self.session(self.rebuilt_call())
        self.assertEqual(self.backfill()[0], 0)
        code, out, err = self.backfill()
        self.assertEqual((code, out), (0, ''))
        self.assertIn('commit: failed', err)
        self.assertTrue(self.status_lines()[0].startswith(self.FAILED + 'commit failed'))

    def test_a_run_that_raises_still_prints_the_lines_it_gathered_before_the_error_line(self):
        """The failed `since` commit is named on stderr, then the error line follows, with exit 2."""
        repo = self.use_repo_home()
        (repo.root / '.git' / 'index.lock').write_text('', encoding='utf-8')
        self.session(self.rebuilt_call())
        with mock.patch('anomaly_loop.hosts.claude.backfill_rows.rebuilt_rows', side_effect=OSError(5, 'Input/output error')):
            code, _, err = self.backfill()
        self.assertEqual(code, 2)
        self.assertIn('commit: failed', err)
        self.assertTrue(err.splitlines()[-1].startswith('anomaly:'))

    def test_a_status_commit_that_failed_is_retried_by_the_next_run(self):
        """The status file is committed when it is written or still modified: here the second run writes nothing."""
        repo = self.use_repo_home()
        lock = repo.root / '.git' / 'index.lock'
        lock.write_text('', encoding='utf-8')
        self.session(self.bad_call())
        self.assertEqual(self.backfill()[0], 0)
        self.assertNotEqual(repo.status(), [])
        lock.unlink()
        self.run_ok()
        self.assertEqual(repo.status(), [])


def saved(kind, payload):
    """The `saved later: <kind> <payload>` line of a denied record write, built with the prefix of denied.py."""
    return f'{denied_route.SAVED_LATER}{kind} {payload if isinstance(payload, str) else files.dump(payload)}'


def unit_record(ticket='05', **changes):
    values = dict(feature='demo', stage='build', session=OTHER_SID, day='2026-10-01', started='2026-10-01 09:00',
                  ended='2026-10-01 09:30', doc_bytes=1234, ticket=ticket)
    values.update(changes)
    return records_lines.work_unit_record(values.pop('feature'), values.pop('stage'), values.pop('session'),
                                          values.pop('day'), **values)


def unit_add(ticket='05'):
    """The `worklog add` call whose saved-later line is unit_record(ticket)."""
    return worklog_add(session=OTHER_SID, ticket=ticket)


class SavedLaterTest(BackfillCase):
    """AC-9 to AC-15 (D-1, D-2, D-5): backfill rebuilds from the `saved later:` lines of a Bash result, with
    is_error true or false, only when the Bash command of the result holds the matching `anomaly` call."""
    tally = LensTallyTest.tally
    lenses = LensTallyTest.lenses
    denied_apply = ObserveBatchTest.denied_apply
    anomaly = ObserveBatchTest.anomaly
    home_files = ObserveBatchTest.home_files
    TALLY_CALL = f'anomaly lens tally add --session {OTHER_SID} --lens code --accepted 2 --rejected 1'
    SUM_CALL = f'anomaly lens tally sum --session {OTHER_SID}'
    CODE_LINE = {'session': OTHER_SID, 'lens': 'code', 'accepted': 2, 'rejected': 1}
    PLAN_LINE = {'session': OTHER_SID, 'lens': 'plan', 'accepted': 1, 'rejected': 0}

    def status_out(self):
        code, out, err = run_cli('backfill', '--status', '--home', str(self.home), '--data', str(self.root / 'data'),
                                 environ={'ANOMALY_PROJECTS': str(self.projects)})
        self.assertEqual((code, err), (0, ''))
        return out

    def rerun(self):
        """A run that reads the transcripts again."""
        (self.root / 'data' / constants.BACKFILL_STAMPS_FILE).unlink()
        self.run_ok()

    def applied_batch(self, is_error=False, path=BATCH_PATH):
        """A Write of a batch to `path`, then an `observe apply --file path` whose result is the saved-later line."""
        return [write_call(ts(1), 'w-1', path, batch_text(observed('slow-check'))),
                result(ts(1, second=30), 'w-1', 'written'),
                call(ts(2), 'a-1', apply_call(path)),
                result(ts(3), 'a-1', saved('observe batch', path), is_error=is_error)]

    def unshown(self):
        stored = json.loads((self.home / constants.BACKFILL_STATUS_FILE).read_text(encoding='utf-8'))
        return stored.get('unshown')

    def test_the_status_unshown_counts_rows_and_batches_of_both_match_rules_not_tally_lines_and_is_added_once_per_record(self):
        """AC-19, AC-18 (D-6, D-8): a saved-later row, an `[Errno N]` row and a batch make 3; a tally line and a
        sum line add nothing; a second run adds nothing; a run with one new record adds 1."""
        lens.append_tally(self.root / 'data', [self.CODE_LINE])
        self.session([call(ts(1), 'c-1', unit_add()), result(ts(2), 'c-1', saved('work unit', unit_record())),
                      call(ts(3), 'c-t', self.TALLY_CALL), result(ts(4), 'c-t', saved('lens tally', self.CODE_LINE)),
                      call(ts(5), 'c-s', self.SUM_CALL), result(ts(6), 'c-s', saved('lens sum', OTHER_SID)),
                      call(ts(7), 'c-old', unit_add(ticket='02')), denied(ts(8), 'c-old'),
                      *self.applied_batch()])
        self.run_ok()
        self.assertEqual(self.unshown(), 3)
        self.rerun()
        self.assertEqual(self.unshown(), 3)
        self.session([call(ts(1), 'c-new', unit_add(ticket='03')),
                      result(ts(2), 'c-new', saved('work unit', unit_record(ticket='03')))], sid=OTHER_SID)
        self.run_ok()
        self.assertEqual(self.unshown(), 4)

    def test_a_work_unit_line_gives_its_row_with_a_call_id_for_each_command_kind_and_each_is_error(self):
        """AC-9: the row has the fields of the line (started, ended and doc_bytes too) and `call`."""
        commands = ((unit_add(), 'build'),
                    (f'anomaly build close tickets/05-x.md --feature demo --session {OTHER_SID} --ticket 05', 'build'),
                    (f'anomaly review close --feature demo --session {OTHER_SID} --ticket 05', 'review'))
        for command, stage in commands:
            for is_error in (False, True):
                with self.subTest(command=command, is_error=is_error):
                    self.tmp.cleanup()
                    self.setUp()
                    record = unit_record(stage=stage)
                    self.session([call(ts(1), 'c-1', command),
                                  result(ts(2), 'c-1', saved('work unit', record), is_error=is_error)])
                    self.run_ok()
                    self.assertEqual(self.rows(), [{**record, 'call': 'c-1'}])

    def test_a_work_unit_line_with_a_lenses_field_rebuilds_its_row_with_it(self):
        """AC-1: the saved-later row keeps the `lenses` field of the line."""
        record = {**unit_record(stage='review'), 'lenses': 'code=org-code,security=org-sec'}
        command = f'anomaly review close --feature demo --session {OTHER_SID} --ticket 05'
        self.session([call(ts(1), 'c-1', command), result(ts(2), 'c-1', saved('work unit', record))])
        self.run_ok()
        self.assertEqual(self.rows(), [{**record, 'call': 'c-1'}])

    def test_a_work_unit_line_with_fix_rounds_and_changed_lines_rebuilds_its_row_with_both(self):
        record = {**unit_record(), 'fix_rounds': 0, 'changed_lines': 140}
        command = f'anomaly build close tickets/05-x.md --feature demo --session {OTHER_SID} --ticket 05'
        self.session([call(ts(1), 'c-1', command), result(ts(2), 'c-1', saved('work unit', record))])
        self.run_ok()
        self.assertEqual(self.rows(), [{**record, 'call': 'c-1'}])

    def test_each_lens_tally_line_gives_a_tally_line_with_the_call_id_and_the_session_is_summed(self):
        """AC-10: one `saved later: lens tally` line per lens, with is_error true or false."""
        for is_error in (False, True):
            with self.subTest(is_error=is_error):
                self.tmp.cleanup()
                self.setUp()
                text = saved('lens tally', self.CODE_LINE) + '\n' + saved('lens tally', self.PLAN_LINE)
                self.session([call(ts(1), 'c-t', self.TALLY_CALL), result(ts(2), 'c-t', text, is_error=is_error)])
                self.run_ok()
                self.assertEqual(self.tally(), [{**self.CODE_LINE, 'call': 'c-t'}, {**self.PLAN_LINE, 'call': 'c-t'}])
                self.assertEqual([(line['session_id'], line['lens'], line['accepted'], line['rejected'])
                                  for line in self.lenses()],
                                 [(OTHER_SID, 'code', 2, 1), (OTHER_SID, 'plan', 1, 0)])

    def test_a_saved_tally_line_with_a_well_formed_severity_key_rebuilds_with_it(self):
        """AC-12 (D-6, D-22): the key of the `saved later: lens tally` payload is on the rebuilt line."""
        line = {**self.CODE_LINE, 'severity': {'first': [1, 0, 1, 0, 0], 'fix': [0, 1, 0, 0, 0]}}
        self.session([call(ts(1), 'c-t', self.TALLY_CALL), result(ts(2), 'c-t', saved('lens tally', line))])
        self.run_ok()
        self.assertEqual(self.tally(), [{**line, 'call': 'c-t'}])
        self.rerun()
        self.assertEqual(self.tally(), [{**line, 'call': 'c-t'}])

    def test_a_saved_tally_line_with_a_malformed_or_wrong_sum_severity_key_rebuilds_its_counts_without_the_key(self):
        """AC-13 (D-19, D-22): the bad key is dropped, the counts stay, and the call is no failed record."""
        bad = {'wrong sum': {'first': [1, 0, 0, 0, 0], 'fix': [0, 0, 0, 0, 0]},
               'one round': {'first': [1, 0, 1, 0, 1]},
               'four counts': {'first': [1, 0, 1, 0], 'fix': [0, 1, 0, 0, 0]},
               'not a map': 'high'}
        for name, key in bad.items():
            with self.subTest(name):
                self.tmp.cleanup()
                self.setUp()
                self.session([call(ts(1), 'c-t', self.TALLY_CALL),
                              result(ts(2), 'c-t', saved('lens tally', {**self.CODE_LINE, 'severity': key}))])
                self.run_ok()
                self.assertEqual(self.tally(), [{**self.CODE_LINE, 'call': 'c-t'}])
                self.assertEqual([(line['lens'], line['accepted'], line['rejected']) for line in self.lenses()],
                                 [('code', 2, 1)])
                self.assertNotIn('failed records', self.status_out())

    def test_a_saved_tally_line_that_holds_a_review_mark_keeps_it_on_the_rebuilt_line(self):
        """AC-21: the payload `lens tally add` printed holds `review`; the rebuilt line carries it."""
        line = {**self.CODE_LINE, 'review': 'demo#03'}
        self.session([call(ts(1), 'c-t', self.TALLY_CALL), result(ts(2), 'c-t', saved('lens tally', line))])
        self.run_ok()
        self.assertEqual(self.tally(), [{**line, 'call': 'c-t'}])

    def test_saved_tally_lines_that_hold_different_review_marks_are_a_failed_record_and_write_nothing(self):
        """AC-21: the lines of one call name two reviews, so no tally is rebuilt."""
        text = '\n'.join([saved('lens tally', {**self.CODE_LINE, 'review': 'demo#03'}),
                          saved('lens tally', {**self.PLAN_LINE, 'review': 'demo#04'})])
        self.session([call(ts(1), 'c-t', self.TALLY_CALL), result(ts(2), 'c-t', text)])
        self.run_ok()
        self.assertEqual((self.tally(), self.lenses()), ([], []))
        self.assertIn('backfill: 1 failed records not rebuilt', self.status_out())

    def test_a_lens_sum_line_sums_its_session_bare_into_homes_lens_file(self):
        """AC-10: the session is printed bare, not JSON-quoted; its tally lines are already in the data folder."""
        lens.append_tally(self.root / 'data', [self.CODE_LINE])
        self.session([call(ts(1), 'c-s', self.SUM_CALL), result(ts(2), 'c-s', saved('lens sum', OTHER_SID))])
        self.run_ok()
        self.assertEqual([(line['session_id'], line['lens'], line['accepted']) for line in self.lenses()],
                         [(OTHER_SID, 'code', 2)])

    def test_an_observe_batch_line_applies_the_last_write_to_its_path_through_the_apply_checks(self):
        """AC-11: with is_error true or false; an earlier draft to the path is not the batch."""
        for is_error in (False, True):
            with self.subTest(is_error=is_error):
                self.tmp.cleanup()
                self.setUp()
                self.session([write_call(ts(0), 'w-0', BATCH_PATH, batch_text(observed('first-draft'))),
                              *self.applied_batch(is_error=is_error)])
                self.run_ok()
                self.assertEqual(sorted(p.stem for p in (self.home / constants.ANOMALIES_DIR).glob('*.md')),
                                 ['slow-check'])
                self.assertEqual(self.anomaly().sightings[0].split(' · ')[2], SID)

    def test_a_saved_later_line_in_a_result_with_no_matching_anomaly_call_is_not_rebuilt(self):
        """AC-12: a `cat` of an old log shows such lines again."""
        lines = '\n'.join([saved('work unit', unit_record()), saved('lens tally', self.CODE_LINE),
                           saved('lens sum', OTHER_SID), saved('observe batch', BATCH_PATH)])
        for is_error in (False, True):
            with self.subTest(is_error=is_error):
                self.tmp.cleanup()
                self.setUp()
                self.session([write_call(ts(0), 'w-0', BATCH_PATH, batch_text(observed('slow-check'))),
                              call(ts(1), 'c-cat', 'cat some.log'), result(ts(2), 'c-cat', lines, is_error=is_error)])
                self.run_ok()
                self.assertEqual((self.rows(), self.tally(), self.lenses(), self.home_files()), ([], [], [], []))

    def test_a_second_run_adds_no_row_tally_line_or_batch_twice(self):
        """AC-13: the transcripts are read again; rows, tally lines, lens file and sighting count stay as they were."""
        self.session([call(ts(1), 'c-1', unit_add()), result(ts(2), 'c-1', saved('work unit', unit_record())),
                      call(ts(3), 'c-t', self.TALLY_CALL), result(ts(4), 'c-t', saved('lens tally', self.CODE_LINE)),
                      *self.applied_batch()])
        self.run_ok()
        stored = (self.rows(), self.tally(), self.lenses())
        self.assertEqual((len(stored[0]), len(stored[1]), self.anomaly().occurrences), (1, 1, 1))
        self.rerun()
        self.assertEqual((self.rows(), self.tally(), self.lenses()), stored)
        self.assertEqual(self.anomaly().occurrences, 1)

    def test_a_saved_later_line_that_does_not_parse_or_fails_the_record_checks_is_a_failed_record(self):
        """AC-14: nothing is written and the status counts one failed record."""
        prefix = denied_route.SAVED_LATER
        cases = {
            'work unit, JSON that does not parse': (unit_add(),f'{prefix}work unit {{"feature": "demo"'),
            'work unit, record check': (unit_add(), saved('work unit', {**unit_record(), 'date': '2026-13-45'})),
            'lens tally, JSON that does not parse': (self.TALLY_CALL, f'{prefix}lens tally {{"session": '),
            'lens tally, unknown lens': (self.TALLY_CALL, saved('lens tally', {**self.CODE_LINE, 'lens': 'nosuch'})),
        }
        for name, (command, text) in cases.items():
            with self.subTest(name):
                self.tmp.cleanup()
                self.setUp()
                self.session([call(ts(1), 'c-bad', command), result(ts(2), 'c-bad', text)])
                self.run_ok()
                self.assertEqual((self.rows(), self.tally(), self.lenses()), ([], [], []))
                self.assertIn('backfill: 1 failed records not rebuilt', self.status_out())

    def test_an_observe_batch_the_checks_refuse_is_a_failed_record_and_writes_nothing(self):
        """AC-14."""
        self.session([write_call(ts(1), 'w-1', BATCH_PATH, batch_text(observed('slow-check', bogus=1))),
                      call(ts(2), 'a-1', apply_call()), result(ts(3), 'a-1', saved('observe batch', BATCH_PATH))])
        self.run_ok()
        self.assertEqual(self.home_files(), [])
        self.assertIn('backfill: 1 failed records not rebuilt', self.status_out())

    def test_the_several_calls_of_one_bash_command_get_part_ids_for_their_saved_later_lines(self):
        """AC-9 (part_id): the first call keeps the tool_use id, the next is `<id>#2`."""
        first, second = unit_record(ticket='03'), unit_record(ticket='04')
        self.session([call(ts(1), 'c-1', unit_add(ticket='03') + '\n' + unit_add(ticket='04')),
                      result(ts(2), 'c-1', saved('work unit', first) + '\n' + saved('work unit', second))])
        self.run_ok()
        self.assertEqual(self.rows(), [{**first, 'call': 'c-1'}, {**second, 'call': 'c-1#2'}])

    def test_a_call_that_both_rules_match_is_rebuilt_once_under_one_call_id(self):
        """D-2, D-5: a result with the saved-later line and a last `anomaly: [Errno N]` line."""
        self.session([call(ts(1), 'c-1', unit_add()),
                      denied(ts(2), 'c-1', saved('work unit', unit_record()) + '\n' + DENIED)])
        self.run_ok()
        self.assertEqual(self.rows(), [{**unit_record(), 'call': 'c-1'}])

    def test_a_close_bundle_with_a_work_unit_line_and_a_lens_tally_line_gives_the_row_and_the_tally_and_sums_the_session(self):
        """AC-9, AC-10: a `review close` result holds both lines; both go to the one call id."""
        record = unit_record(stage='review')
        text = saved('work unit', record) + '\n' + saved('lens tally', self.CODE_LINE)
        self.session([call(ts(1), 'c-1', f'anomaly review close --feature demo --session {OTHER_SID} --ticket 05 '
                                         '--item code:2:1'),
                      result(ts(2), 'c-1', text)])
        self.run_ok()
        self.assertEqual(self.rows(), [{**record, 'call': 'c-1'}])
        self.assertEqual(self.tally(), [{**self.CODE_LINE, 'call': 'c-1'}])
        self.assertEqual([(line['session_id'], line['lens'], line['accepted'], line['rejected'])
                          for line in self.lenses()], [(OTHER_SID, 'code', 2, 1)])

    def test_a_batch_path_through_a_symlinked_folder_is_found_by_the_path_as_written(self):
        """ADR-0076: the saved-later line keeps the link, and the Write was made to the same path."""
        self.session(self.applied_batch(path='/scratch/link/batch.json'))
        self.run_ok()
        self.assertEqual(self.anomaly().occurrences, 1)

    def test_a_saved_batch_path_that_is_not_the_files_of_the_call_is_not_applied_and_counts_as_failed(self):
        """A result text must not point the apply at another Write of the transcript."""
        other = '/scratch/other.json'
        self.session([write_call(ts(1), 'w-1', other, batch_text(observed('slow-check'))),
                      result(ts(1, second=30), 'w-1', 'written'),
                      call(ts(2), 'a-1', apply_call()), result(ts(3), 'a-1', saved('observe batch', other))])
        self.run_ok()
        self.assertEqual(self.home_files(), [])
        self.assertIn('backfill: 1 failed records not rebuilt', self.status_out())

    def test_a_bare_file_name_matches_a_saved_path_in_the_data_folder_and_no_other_folder(self):
        """paths.resolve_input sends a bare name that is no file in the working folder to the data folder."""
        for name, rebuilt in (('data folder', True), ('another folder', False)):
            with self.subTest(name):
                self.tmp.cleanup()
                self.setUp()
                saved_path = str(self.root / 'data' / 'batch.json') if rebuilt else '/elsewhere/batch.json'
                self.session([write_call(ts(1), 'w-1', saved_path, batch_text(observed('slow-check'))),
                              result(ts(1, second=30), 'w-1', 'written'),
                              call(ts(2), 'a-1', apply_call('batch.json'), cwd='/w'),
                              result(ts(3), 'a-1', saved('observe batch', saved_path))])
                self.run_ok()
                self.assertEqual(self.home_files() != [], rebuilt)
                self.assertEqual('backfill: 1 failed records not rebuilt' in self.status_out(), not rebuilt)

    def test_a_saved_work_unit_line_in_a_result_that_shows_the_written_row_adds_no_row(self):
        """The call succeeded (`work unit:` line); a saved-later line in its output is only text."""
        self.session([call(ts(1), 'c-1', unit_add()),
                      result(ts(2), 'c-1', 'work unit: demo build\n' + saved('work unit', unit_record()))])
        self.run_ok()
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.status_out(), '')

    def test_a_saved_work_unit_row_that_differs_from_the_call_options_is_not_written_and_counts_as_failed(self):
        """The row of the line must have the feature, stage, ticket and session of its call."""
        cases = {'feature': unit_record(feature='other'), 'stage': unit_record(stage='review'),
                 'ticket': unit_record(ticket='06'), 'session': unit_record(session=SID)}
        for name, record in cases.items():
            with self.subTest(name):
                self.tmp.cleanup()
                self.setUp()
                self.session([call(ts(1), 'c-1', unit_add()), result(ts(2), 'c-1', saved('work unit', record))])
                self.run_ok()
                self.assertEqual(self.rows(), [])
                self.assertIn('backfill: 1 failed records not rebuilt', self.status_out())

    def test_a_lens_sum_line_for_a_session_with_no_tally_runs_is_a_failed_record(self):
        """The CLI refuses a sum with no runs; so does backfill, instead of dropping the session."""
        self.session([call(ts(1), 'c-s', self.SUM_CALL), result(ts(2), 'c-s', saved('lens sum', OTHER_SID))])
        self.run_ok()
        self.assertEqual(self.lenses(), [])
        self.assertIn('backfill: 1 failed records not rebuilt', self.status_out())

    def test_a_second_apply_of_an_already_recorded_batch_does_not_raise_unshown(self):
        """Two calls apply the same batch: the second records nothing, so only one record is unshown."""
        self.session([*self.applied_batch(), call(ts(4), 'a-2', apply_call()),
                      result(ts(5), 'a-2', saved('observe batch', BATCH_PATH))])
        self.run_ok()
        self.assertEqual(self.anomaly().occurrences, 1)
        self.assertEqual(self.unshown(), 1)

    def test_the_lens_batch_file_of_lens_tally_sum_is_rebuilt_from_the_tally_lines_of_its_session(self):
        """The batch has no Write: `lens tally sum` wrote it. Backfill sums the session's tally lines instead."""
        lens.append_tally(self.root / 'data', [self.CODE_LINE])
        path = str(self.root / 'data' / constants.LENS_BATCH_FILE.format(session=OTHER_SID))
        self.session([call(ts(1), 's-1', self.SUM_CALL), result(ts(2), 's-1', path),
                      call(ts(3), 'a-1', apply_call(path)), result(ts(4), 'a-1', saved('observe batch', path))])
        self.run_ok()
        self.assertEqual([(line['session_id'], line['lens'], line['accepted'], line['rejected'])
                          for line in self.lenses()], [(OTHER_SID, 'code', 2, 1)])
        self.assertNotIn('failed', self.status_out())


if __name__ == '__main__':
    unittest.main()
