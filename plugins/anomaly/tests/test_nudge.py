import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from anomaly_loop import constants, nudge, paths, records, upgrade
from anomaly_loop.hosts.claude import backfill, hooks
from tests.fixtures import (NOW, SID, GitFixture, assistant, context, metrics_row, posix_terminal, result, run_cli,
                            ts, write_anomaly_with, write_build_skills_profile, write_jsonl, write_metrics_rows,
                            bulk_problems, context_of, problem_record)

HOOKS_FILE = Path(__file__).resolve().parents[1] / 'hooks' / 'hooks.json'
PLUGIN_FILE = Path(__file__).resolve().parents[1] / '.claude-plugin' / 'plugin.json'
MONDAY, TUESDAY, NEXT_WEEK = date(2026, 10, 5), date(2026, 10, 6), date(2026, 10, 12)
REVIEW = 'Say "calibrate" to review.'
READ_RULE = ('Open files in the plugin folder with Read, cat or head, never sed: '
             'some policy hooks block other commands there.')


class NudgeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        nobody = self.root / 'nobody'
        nobody.mkdir()
        user_dirs = mock.patch.dict(os.environ, {'HOME': str(nobody), 'USERPROFILE': str(nobody)})
        user_dirs.start()
        self.addCleanup(user_dirs.stop)
        self.home = self.root / 'home'
        write_build_skills_profile(self.home)
        self.data = self.root / 'data'
        self.marker = self.data / constants.NUDGE_MARKER_FILE
        self.version_marker = self.data / constants.LAST_SEEN_VERSION_FILE
        self.data.mkdir()
        self.version_marker.write_text(upgrade.VERSION + '\n', encoding='utf-8')   # AC-18: no upgrade notice

    def add(self, signature, impact, occurrences, **fields):
        return write_anomaly_with(self.home, signature, impact=impact, occurrences=occurrences, **fields)

    def due(self, signature, check_by, result='', batch=''):
        experiment = records.Experiment(expect='faster', metric='active minutes', guard='rework',
                                        check_by=check_by, result=result, batch=batch)
        return write_anomaly_with(self.home, signature, status='fixed', fixed_by='a change',
                                  experiment=experiment)

    def line(self, today):
        return nudge.nudge_line(context(self.home, today=today), self.marker)


class NudgeLineTest(NudgeCase):
    def test_nudge_fires_once_per_week_and_only_above_threshold(self):
        self.add('small', 1, 3)
        self.assertIsNone(self.line(MONDAY))
        self.add('big', 2, 2)
        self.assertIsNone(self.line(TUESDAY))
        text = self.line(NEXT_WEEK)
        self.assertIn('1 open problem', text)
        self.assertIn('top: big (4)', text)

    def test_the_line_counts_problems_names_the_top_one_and_says_what_to_do(self):
        self.add('big', 2, 2)
        self.add('bigger', 3, 2)
        self.assertEqual(self.line(MONDAY),
                         f'anomaly: 2 open problems with score >= 4 (top: bigger (6)). {REVIEW}')

    def test_the_threshold_is_the_constant(self):
        self.add('edge', 1, constants.NUDGE_MIN_SCORE)
        self.assertIn('1 open problem', self.line(MONDAY))

    def test_only_open_or_reopened_problems_count(self):
        self.add('fixed-one', 3, 3, status='fixed')
        self.add('dropped', 3, 3, status='wontfix')
        self.add('a-win', 3, 3, kind='win', proposed_fix='')
        self.assertIsNone(self.line(MONDAY))
        self.add('back', 2, 2, status='reopened')
        self.assertIn('top: back (4)', self.line(NEXT_WEEK))

    def test_a_due_experiment_nudges_even_without_a_hot_problem(self):
        self.due('slow-fix', '2026-10-05')
        self.assertEqual(self.line(MONDAY), f'anomaly: 1 experiment due. {REVIEW}')

    def test_problems_and_due_experiments_share_one_line(self):
        self.add('big', 2, 2)
        self.due('slow-fix', '2026-10-01')
        self.due('slow-fix-two', '2026-09-01')
        text = self.line(MONDAY)
        self.assertEqual(text, f'anomaly: 1 open problem with score >= 4 (top: big (4)); 2 experiments due. '
                               f'{REVIEW}')
        self.assertNotIn('\n', text)

    def test_a_due_batch_experiment_counts_once_whatever_its_number_of_members(self):
        for n in range(5):
            self.due(f'member-{n}', '2026-10-01', batch='batch-one')
        self.due('alone', '2026-10-01')
        self.assertEqual(self.line(MONDAY), f'anomaly: 2 experiments due. {REVIEW}')

    def test_an_experiment_due_by_its_sessions_nudges_through_the_shared_due_rule(self):
        experiment = records.Experiment(expect='faster', metric='active minutes', guard='rework sightings',
                                        kind='build', check_by='2026-11-01')
        write_anomaly_with(self.home, 'slow-fix', status='fixed', fixed_by='2026-09-28 · abc1234',
                           experiment=experiment)
        days = [date(2026, 9, 29) + timedelta(days=n % 6) for n in range(19)]
        write_metrics_rows(self.home, [metrics_row(f's{n}', day, skills=['implement']) for n, day in enumerate(days)])
        self.assertIsNone(self.line(MONDAY))
        days.append(date(2026, 10, 3))
        write_metrics_rows(self.home, [metrics_row(f's{n}', day, skills=['implement']) for n, day in enumerate(days)])
        self.assertEqual(self.line(NEXT_WEEK), f'anomaly: 1 experiment due. {REVIEW}')

    def test_an_experiment_not_yet_due_or_already_judged_does_not_nudge(self):
        self.due('later', '2026-10-06')
        self.due('judged', '2026-09-01', result='keep')
        self.assertIsNone(self.line(MONDAY))

    def test_the_week_is_marked_even_when_there_was_nothing_to_say(self):
        self.assertIsNone(self.line(MONDAY))
        self.assertEqual(self.marker.read_text(encoding='utf-8').strip(), '2026-W41')

    def test_a_week_that_spans_two_years_is_one_week(self):
        self.add('big', 2, 2)
        self.assertIsNotNone(self.line(date(2026, 12, 31)))
        self.assertIsNone(self.line(date(2027, 1, 3)))
        self.assertIsNotNone(self.line(date(2027, 1, 4)))
        self.assertEqual(self.marker.read_text(encoding='utf-8').strip(), '2027-W01')

    def test_an_unreadable_marker_is_the_same_as_none(self):
        self.add('big', 2, 2)
        self.marker.parent.mkdir(parents=True, exist_ok=True)
        self.marker.write_bytes(b'\xff\xfe not a week')
        self.assertIsNotNone(self.line(MONDAY))
        self.assertIsNone(self.line(TUESDAY))

    def test_above_the_limit_the_line_names_the_excess_once_a_week(self):
        ctx = context_of(self.home, bulk_problems(163), today=MONDAY)
        self.assertEqual(nudge.nudge_line(ctx, self.marker),
                         f'anomaly: 163 open problems, 13 over the limit of 150. {REVIEW}')
        self.assertIsNone(nudge.nudge_line(context_of(self.home, bulk_problems(163), today=TUESDAY), self.marker))

    def test_above_the_limit_the_excess_comes_before_todays_parts(self):
        experiment = records.Experiment(expect='faster', metric='active minutes', guard='rework',
                                        check_by='2026-10-01')
        found = bulk_problems(149) + [problem_record('big', impact=2, occurrences=2),
                                      problem_record('back', status='reopened'),
                                      problem_record('slow-fix', status='fixed', fixed_by='a change',
                                                     experiment=experiment),
                                      problem_record('a-win', kind='win', proposed_fix='')]
        self.assertEqual(nudge.summary_line(context_of(self.home, found, today=MONDAY)),
                         'anomaly: 151 open problems, 1 over the limit of 150; 1 open problem with score >= 4 '
                         f'(top: big (4)); 1 experiment due. {REVIEW}')

    def test_at_the_limit_the_line_is_unchanged(self):
        closed = [problem_record('dropped', status='wontfix'), problem_record('a-win', kind='win', proposed_fix='')]
        self.assertIsNone(nudge.summary_line(context_of(self.home, bulk_problems(150) + closed, today=MONDAY)))
        hot = bulk_problems(149) + [problem_record('big', impact=2, occurrences=2)] + closed
        self.assertEqual(nudge.summary_line(context_of(self.home, hot, today=MONDAY)),
                         f'anomaly: 1 open problem with score >= 4 (top: big (4)). {REVIEW}')


PINNED_VERSION = '0.2.0'
PINNED_TABLE = {'0.1.0': 'first-entry', '0.2.0': 'pinned-entry'}
PINNED_HEAD = f'anomaly: updated to {PINNED_VERSION}. Changes since 0.1.0: pinned-entry.'


def pinned_table():
    """A fixed version and table, so the expected notice text does not change with each release."""
    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch.object(upgrade, 'VERSION', PINNED_VERSION))
    stack.enter_context(mock.patch.object(upgrade, 'VERSION_TABLE', PINNED_TABLE))
    return stack


class UpgradeNoticeTest(unittest.TestCase):
    """AC-15 to AC-19, AC-23 (D-12, D-29): the marker logic and the notice text as pure functions."""
    TABLE = {'0.1.0': 'first-entry', '0.1.5': 'second-entry', '0.2.0': 'third-entry', '0.3.0': 'fourth-entry'}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.marker = Path(tmp.name) / constants.LAST_SEEN_VERSION_FILE

    def claim(self, has_profile=True):
        return upgrade.claim_version(self.marker, has_profile)

    def held(self):
        return self.marker.read_text(encoding='utf-8').strip()

    def test_an_older_last_seen_version_is_returned_and_the_marker_then_holds_the_version(self):
        """AC-15."""
        self.marker.write_text('0.1.5\n', encoding='utf-8')
        self.assertEqual(self.claim(), '0.1.5')
        self.assertEqual(self.held(), upgrade.VERSION)

    def test_no_marker_with_a_profile_reports_changes_since_0_1_0_and_joins_the_newer_entries_oldest_first(self):
        """AC-16, D-29."""
        with mock.patch.object(upgrade, 'VERSION', '0.3.0'), mock.patch.object(upgrade, 'VERSION_TABLE', self.TABLE):
            last_seen = self.claim()
            self.assertEqual(last_seen, '0.1.0')
            text = upgrade.notice_line(last_seen, 0)
        self.assertTrue(text.startswith('anomaly: updated to 0.3.0. Changes since 0.1.0: '), text)
        self.assertNotIn('first-entry', text)
        positions = [text.index(entry) for entry in ('second-entry', 'third-entry', 'fourth-entry')]
        self.assertEqual(positions, sorted(positions))

    def test_the_changes_stop_at_the_version_and_start_after_the_last_seen_one(self):
        """D-29: entries newer than the last seen version up to VERSION."""
        with mock.patch.object(upgrade, 'VERSION', '0.2.0'), mock.patch.object(upgrade, 'VERSION_TABLE', self.TABLE):
            text = upgrade.notice_line('0.1.5', 0)
        self.assertIn('third-entry', text)
        for left_out in ('first-entry', 'second-entry', 'fourth-entry'):
            self.assertNotIn(left_out, text)

    def test_no_marker_and_no_profile_returns_nothing_and_saves_the_marker(self):
        """AC-17."""
        self.assertIsNone(self.claim(has_profile=False))
        self.assertEqual(self.held(), upgrade.VERSION)

    def test_the_same_version_returns_nothing_and_a_newer_one_returns_nothing_and_is_replaced(self):
        """AC-18, D-29."""
        self.marker.write_text(upgrade.VERSION, encoding='utf-8')
        self.assertIsNone(self.claim())
        self.assertEqual(self.held(), upgrade.VERSION)
        self.marker.write_text('99.0.0', encoding='utf-8')
        self.assertIsNone(self.claim())
        self.assertEqual(self.held(), upgrade.VERSION)

    def test_the_tail_counts_the_problems_says_none_found_or_is_absent_with_only_hook_only_findings(self):
        """AC-19."""
        head = PINNED_HEAD
        cases = {
            'one': ((1, ()), f'{head} 1 problem on this install: run "anomaly doctor".'),
            'many': ((3, ()), f'{head} 3 problems on this install: run "anomaly doctor".'),
            'none': ((0, ()), f'{head} No problems found on this install.'),
            'hook-only': ((0, ('first.', 'second.')), f'{head} first. second.'),
            'problems and hook-only': ((1, ('first.',)), f'{head} 1 problem on this install: run "anomaly doctor". first.'),
        }
        for name, ((problems, hook_only), expected) in cases.items():
            with self.subTest(name), pinned_table():
                self.assertEqual(upgrade.notice_line('0.1.0', problems, hook_only), expected)

    def test_an_unreadable_marker_or_one_that_is_not_a_version_counts_as_no_marker(self):
        """AC-23, D-29."""
        for name, content in {'unreadable': b'\xff\xfe', 'not a version': b'garbage\n', 'two parts': b'0.2\n'}.items():
            with self.subTest(name):
                self.marker.write_bytes(content)
                self.assertEqual(self.claim(), '0.1.0')
                self.assertEqual(self.held(), upgrade.VERSION)
                self.marker.write_bytes(content)
                self.assertIsNone(self.claim(has_profile=False))

    def test_a_marker_that_cannot_be_written_still_returns_the_last_seen_version(self):
        """AC-23, D-29: a folder in the marker's place cannot be read as a version or written."""
        self.marker.mkdir()
        self.assertEqual(self.claim(), '0.1.0')
        self.assertTrue(self.marker.is_dir())


class NudgeCommandTest(NudgeCase):
    def run_nudge(self, now=NOW):
        return run_cli('nudge', '--home', str(self.home), '--data', str(self.data), now=now)

    def test_it_prints_one_json_line_for_the_user_only_and_not_a_second_time_that_week(self):
        self.add('big', 2, 2)
        code, out, err = self.run_nudge()
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(len(out.splitlines()), 1)
        self.assertEqual(json.loads(out),
                         {'systemMessage': f'anomaly: 1 open problem with score >= 4 (top: big (4)). {REVIEW}'})
        self.assertEqual(self.run_nudge(), (0, '', ''))

    def test_it_prints_nothing_when_nothing_needs_the_user(self):
        self.add('small', 1, 1)
        self.assertEqual(self.run_nudge(), (0, '', ''))

    def test_it_uses_the_home_and_data_folders_from_the_environment(self):
        self.add('big', 2, 2)
        environ = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.home), 'ANOMALY_DATA': str(self.data)}
        code, out, _ = run_cli('nudge', environ=environ, now=NOW)
        self.assertEqual(code, 0)
        self.assertIn('systemMessage', json.loads(out))
        self.assertTrue(self.marker.is_file())

    def test_a_new_iso_week_nudges_again(self):
        self.add('big', 2, 2)
        self.run_nudge()
        later = datetime(2026, 10, 12, 9, tzinfo=timezone.utc)
        self.assertIn('systemMessage', json.loads(self.run_nudge(later)[1]))

    def test_without_a_data_folder_it_uses_os_cache_outside_home(self):
        self.add('big', 2, 2)
        cache_root = self.root / 'cache'
        environ = {'LOCALAPPDATA': str(cache_root), 'XDG_CACHE_HOME': str(cache_root)}
        expected_data = cache_root / 'anomaly' / 'data' if sys.platform == 'win32' else cache_root / 'anomaly'
        code, out, err = run_cli('nudge', '--home', str(self.home), environ=environ, now=NOW)
        self.assertEqual((code, err), (0, ''))
        self.assertIn('systemMessage', json.loads(out))
        self.assertTrue((expected_data / constants.NUDGE_MARKER_FILE).is_file())
        self.assertFalse((self.home / constants.NUDGE_MARKER_FILE).exists())

    def test_a_broken_anomaly_file_is_reported_once_a_week_not_at_every_startup(self):
        broken = self.home / 'anomalies' / 'broken.md'
        broken.parent.mkdir(parents=True)
        broken.write_bytes(b'\xff\xfe not text')
        code, out, err = self.run_nudge()
        self.assertEqual((code, out), (2, ''))
        self.assertTrue(err.startswith('anomaly: '))
        self.assertEqual(self.run_nudge(), (0, '', ''))

    def test_the_command_counts_sessions_from_the_metrics_file(self):
        experiment = records.Experiment(expect='faster', metric='active minutes', guard='rework sightings',
                                        kind='build', check_by='2026-11-01')
        write_anomaly_with(self.home, 'slow-fix', status='fixed', fixed_by='2026-09-20 · abc1234',
                           experiment=experiment)
        write_metrics_rows(self.home, [metrics_row(f's{n}', f'2026-09-{21 + n % 5}', skills=['implement'])
                                       for n in range(20)])
        code, out, _ = self.run_nudge()
        self.assertEqual(json.loads(out), {'systemMessage': f'anomaly: 1 experiment due. {REVIEW}'})

    def test_it_never_writes_into_home(self):
        self.add('big', 2, 2)
        before = sorted(p.name for p in self.home.rglob('*'))
        self.run_nudge()
        self.assertEqual(sorted(p.name for p in self.home.rglob('*')), before)

    def test_on_claude_nudge_injects_session_id_from_hook_stdin_alongside_system_message(self):
        """AC-11, D-7: on Claude, SessionStart stdin JSON injects `anomaly session: <uuid>` alongside systemMessage."""
        self.add('big', 2, 2)
        with mock.patch('sys.stdin', io.StringIO(json.dumps({'session_id': SID}))):
            code, out, err = run_cli('nudge', '--home', str(self.home), '--data', str(self.data),
                                     '--host', 'claude', now=NOW)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(len(out.splitlines()), 1, out)
        payload = json.loads(out)
        self.assertIn('systemMessage', payload)
        self.assertIn('1 open problem', payload['systemMessage'])
        hook_out = payload.get('hookSpecificOutput')
        self.assertIsInstance(hook_out, dict, payload)
        self.assertEqual(hook_out.get('hookEventName'), 'SessionStart')
        self.assertIn(f'anomaly session: {SID}', hook_out.get('additionalContext', ''))

    def test_on_claude_session_id_is_injected_even_without_nudge_and_skipped_on_non_claude_hosts(self):
        """AC-11, D-7: SessionStart injects session id even when no weekly nudge fires; empty stdin and non-Claude hosts emit no SessionStart hook output."""
        self.add('small', 1, 1)
        with mock.patch('sys.stdin', io.StringIO(json.dumps({'session_id': SID}))):
            code, out, err = run_cli('nudge', '--home', str(self.home), '--data', str(self.data),
                                     '--host', 'claude', now=NOW)
        self.assertEqual((code, err), (0, ''))
        payload = json.loads(out)
        self.assertNotIn('systemMessage', payload)
        hook_out = payload.get('hookSpecificOutput')
        self.assertIsInstance(hook_out, dict, payload)
        self.assertEqual(hook_out.get('hookEventName'), 'SessionStart')
        self.assertIn(f'anomaly session: {SID}', hook_out.get('additionalContext', ''))

        with mock.patch('sys.stdin', io.StringIO('')):
            self.assertEqual(run_cli('nudge', '--home', str(self.home), '--data', str(self.data),
                                     '--host', 'claude', now=NOW), (0, '', ''))

        for host in ('antigravity', 'generic'):
            with self.subTest(host=host), mock.patch('sys.stdin', io.StringIO(json.dumps({'session_id': SID}))):
                code, out, err = run_cli('nudge', '--home', str(self.home), '--data', str(self.data),
                                         '--host', host, now=NOW)
                self.assertEqual((code, out, err), (0, '', ''))

    def test_subagent_note_prints_the_read_rule_on_claude_and_nothing_on_a_host_without_hooks(self):
        code, out, err = run_cli('subagent-note', '--host', 'claude', now=NOW)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(json.loads(out), {'hookSpecificOutput': {'hookEventName': 'SubagentStart',
                                                                  'additionalContext': READ_RULE}})
        for host in ('antigravity', 'generic'):
            with self.subTest(host=host):
                self.assertEqual(run_cli('subagent-note', '--host', host, now=NOW), (0, '', ''))

    def test_on_claude_a_resume_adds_the_session_title_beside_the_session_context(self):
        """AC-19, D-32: source `resume` adds `sessionTitle` to the output that holds `anomaly session:`; `startup` does not."""
        name = 'u · interview'
        transcript = self.root / f'{SID}.jsonl'
        write_jsonl(transcript, [
            assistant(ts(1), 'm-1', tools=[('c-1', 'Bash', {'command': 'anomaly worklog start --feature u'})]),
            result(ts(2), 'c-1', f'asking: a\n{constants.SESSION_NAME_PREFIX}{name}\n')])
        for source, expected in (('resume', name), ('startup', None)):
            hook_input = {'session_id': SID, 'source': source, 'transcript_path': str(transcript)}
            with self.subTest(source=source), mock.patch('sys.stdin', io.StringIO(json.dumps(hook_input))):
                code, out, err = run_cli('nudge', '--home', str(self.home), '--data', str(self.data),
                                         '--host', 'claude', now=NOW)
                self.assertEqual((code, err), (0, ''))
                hook_out = json.loads(out)['hookSpecificOutput']
                self.assertEqual(hook_out['hookEventName'], 'SessionStart')
                self.assertEqual(hook_out['additionalContext'], f'anomaly session: {SID}\n{READ_RULE}')
                self.assertEqual(hook_out.get('sessionTitle'), expected)
        hook_input = {'source': 'resume', 'transcript_path': str(transcript)}
        with self.subTest(session_id=None), mock.patch('sys.stdin', io.StringIO(json.dumps(hook_input))):
            code, out, err = run_cli('nudge', '--home', str(self.home), '--data', str(self.data),
                                     '--host', 'claude', now=NOW)
            self.assertEqual((code, err), (0, ''))
            self.assertEqual(json.loads(out)['hookSpecificOutput'], {'hookEventName': 'SessionStart', 'sessionTitle': name})

    def test_on_claude_a_malformed_transcript_record_keeps_the_session_context(self):
        """D-32: a transcript record the title rule cannot read prints no `sessionTitle`, and `anomaly session:` stays."""
        transcript = self.root / f'{SID}.jsonl'
        write_jsonl(transcript, [
            assistant(ts(1), 'm-1', tools=[('c-1', 'Bash', {'command': 'anomaly worklog start --feature u'})]),
            result(ts(2), [], f'{constants.SESSION_NAME_PREFIX}u · interview\n')])
        hook_input = {'session_id': SID, 'source': 'resume', 'transcript_path': str(transcript)}
        with mock.patch('sys.stdin', io.StringIO(json.dumps(hook_input))):
            code, out, err = run_cli('nudge', '--home', str(self.home), '--data', str(self.data),
                                     '--host', 'claude', now=NOW)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(json.loads(out)['hookSpecificOutput'],
                         {'hookEventName': 'SessionStart',
                          'additionalContext': f'anomaly session: {SID}\n{READ_RULE}'})

    def test_parse_session_id_rejects_invalid_values_and_deep_json(self):
        from anomaly_loop.hosts.claude import hooks as claude_hooks
        self.assertEqual(claude_hooks.parse_session_id(json.dumps({'session_id': SID})), SID)
        self.assertEqual(claude_hooks.parse_session_id(json.dumps({'session_id': 'a._:-9'})), 'a._:-9')
        for bad in ('', ' ', 'has space', 'line1\nline2', 'trailing\n', '-leading-dash', 'x' * 81, 'bad/char', 'a;b'):
            with self.subTest(session_id=bad):
                self.assertIsNone(claude_hooks.parse_session_id(json.dumps({'session_id': bad})))
        self.assertIsNone(claude_hooks.parse_session_id('[' * 2000 + ']' * 2000))

    def test_the_claude_hooks_drop_the_backfill_line_on_clear_and_compact_only(self):
        """ADR-0073: a clear or compact source drops it; startup, resume, no source, empty and bad JSON keep it."""
        for source in ('clear', 'compact'):
            with self.subTest(source=source):
                self.assertFalse(hooks.HOOKS.keeps_backfill_line(json.dumps({'source': source})))
        for text in (json.dumps({'source': 'startup'}), json.dumps({'source': 'resume'}), json.dumps({'source': 3}),
                     '{}', '[]', '', 'not json', '[' * 2000 + ']' * 2000):
            with self.subTest(stdin=text[:20]):
                self.assertTrue(hooks.HOOKS.keeps_backfill_line(text))

    def test_read_stdin_handles_idle_pipe_and_piped_session_id_json(self):
        r_fd, w_fd = os.pipe()
        try:
            with os.fdopen(r_fd, 'r', encoding='utf-8') as reader:
                self.assertEqual(nudge._read_stdin(reader), '')
        finally:
            os.close(w_fd)

        r_fd, w_fd = os.pipe()
        with os.fdopen(w_fd, 'w', encoding='utf-8') as writer:
            writer.write(json.dumps({'session_id': SID}))
        with os.fdopen(r_fd, 'r', encoding='utf-8') as reader:
            with mock.patch('sys.stdin', reader):
                code, out, err = run_cli('nudge', '--home', str(self.home), '--data', str(self.data),
                                         '--host', 'claude', now=NOW)
        self.assertEqual((code, err), (0, ''))
        payload = json.loads(out)
        self.assertEqual(payload['hookSpecificOutput']['additionalContext'], f'anomaly session: {SID}\n{READ_RULE}')

    DOCTOR_LINES = [f'version: {upgrade.VERSION}', 'fix: one', 'fix: two', 'not checked: the home option']
    NOTICE = f'{PINNED_HEAD} 2 problems on this install: run "anomaly doctor".'

    def test_a_new_version_prints_the_notice_with_the_count_of_fix_lines_and_saves_the_marker(self):
        """AC-15: the whole systemMessage once; only the fix: lines of doctor are counted."""
        self.version_marker.write_text('0.1.0\n', encoding='utf-8')
        with pinned_table(), mock.patch.object(upgrade, 'doctor_lines', return_value=self.DOCTOR_LINES):
            code, out, err = self.run_nudge()
            self.assertEqual((code, err), (0, ''))
            self.assertEqual(json.loads(out), {'systemMessage': self.NOTICE})
            self.assertEqual(self.version_marker.read_text(encoding='utf-8').strip(), PINNED_VERSION)
            self.assertEqual(self.run_nudge(), (0, '', ''))

    def test_a_marker_that_cannot_be_written_still_prints_the_notice_and_exits_0(self):
        """AC-23: a folder in the marker's place."""
        self.version_marker.unlink()
        self.version_marker.mkdir()
        with pinned_table(), mock.patch.object(upgrade, 'doctor_lines', return_value=self.DOCTOR_LINES):
            code, out, err = self.run_nudge()
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(json.loads(out), {'systemMessage': self.NOTICE})

    def test_no_marker_and_no_profile_prints_nothing_and_saves_the_marker(self):
        """AC-17, D-12: a fresh install."""
        self.version_marker.unlink()
        (self.home / 'profile.md').unlink()
        with mock.patch.object(upgrade, 'doctor_lines', return_value=self.DOCTOR_LINES):
            self.assertEqual(self.run_nudge(), (0, '', ''))
        self.assertEqual(self.version_marker.read_text(encoding='utf-8').strip(), upgrade.VERSION)

    def test_a_host_without_hooks_prints_no_notice_and_saves_no_marker(self):
        """AC-24, D-19."""
        self.version_marker.unlink()
        with mock.patch.object(upgrade, 'doctor_lines', return_value=self.DOCTOR_LINES):
            result = run_cli('nudge', '--home', str(self.home), '--data', str(self.data), '--host', 'codex', now=NOW)
        self.assertEqual(result, (0, '', ''))
        self.assertFalse(self.version_marker.exists())

    def hook_only_run(self, **changes):
        """A Claude `nudge` run whose plugin home option names `self.home` while a temp default home holds a
        record, and `CLAUDE_PLUGIN_DATA` names a temp old data folder holding a file; no doctor problem.
        Returns (output, the three sentences of AC-20, home split first)."""
        default_home = self.root / 'fake-user' / '.claude' / 'anomaly'
        default_home.mkdir(parents=True)
        (default_home / constants.WORK_UNITS_FILE).write_text('{}\n', encoding='utf-8')
        old_data = self.root / 'old-data'
        old_data.mkdir()
        (old_data / 'marker').write_text('x', encoding='utf-8')
        environ = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.home), 'CLAUDE_PLUGIN_DATA': str(old_data), **changes}
        sentences = (
            f'The plugin home option is {self.home} but skills use {default_home}: '
            f'set ANOMALY_HOME={self.home} in the env block of Claude Code settings.',
            f'Old data folder {old_data} is no longer read: delete it when you like.',
            f'{default_home} also holds anomaly records (written by v0.2.0 skills): '
            f'move them to {self.home} by hand if you want them counted.',
        )
        with mock.patch.dict(os.environ, {'HOME': str(self.root / 'fake-user'), 'USERPROFILE': str(self.root / 'fake-user')}), \
                mock.patch('sys.stdin', io.StringIO('')), \
                mock.patch.object(upgrade, 'doctor_lines', return_value=[f'version: {upgrade.VERSION}']):
            result = run_cli('nudge', '--data', str(self.data), '--host', 'claude', environ=environ, now=NOW)
        return result, sentences

    def test_the_notice_adds_the_hook_only_sentences_after_its_head_with_no_count_tail(self):
        """AC-20, D-21: home split (no export), old data folder and stray records; D-21: no tail."""
        self.version_marker.write_text('0.1.0\n', encoding='utf-8')
        with pinned_table():
            (code, out, err), sentences = self.hook_only_run()
        self.assertEqual((code, err), (0, ''))
        message = json.loads(out)['systemMessage']
        head = PINNED_HEAD
        self.assertTrue(message.startswith(head))
        self.assertNotIn('problem', message)
        positions = [message.find(sentence) for sentence in sentences]
        self.assertNotIn(-1, positions)
        self.assertEqual(positions, sorted(positions))
        self.assertGreater(positions[0], len(head))

    def test_the_home_split_sentence_is_absent_when_the_hook_wrote_the_export(self):
        """AC-20: the hook wrote an export, so only the other two sentences remain."""
        self.version_marker.write_text('0.1.0\n', encoding='utf-8')
        env_file = self.root / 'env.sh'
        (code, out, err), sentences = self.hook_only_run(CLAUDE_ENV_FILE=str(env_file))
        self.assertTrue(env_file.is_file())
        self.assertEqual((code, err), (0, ''))
        message = json.loads(out)['systemMessage']
        self.assertNotIn('The plugin home option is', message)
        self.assertIn(sentences[1], message)
        self.assertIn(sentences[2], message)

    def test_a_start_on_the_same_version_prints_neither_the_stray_records_nor_the_old_data_folder_sentence(self):
        """AC-21: no marker change, so no notice and so no hook-only sentence."""
        self.assertEqual(self.hook_only_run()[0], (0, '', ''))


class BenchStaleLineTest(NudgeCase):
    """The `bench stale` line (p2-16 ticket 06, AC-23, AC-24): the plugin folder's agent files and the profile's models
    are compared with the last row of `bench-runs.jsonl` in home."""
    CALL = '2026-11-30T09:00:00+00:00'
    STALE = 'bench stale: {agent} ({reason}) since 2026-11-30; run anomaly bench run'

    def setUp(self):
        super().setUp()
        self.plugin = self.root / 'plugin'
        self.profile(review_code='opus high', review='sonnet')

    def profile(self, **roles):
        lines = ''.join(f'  {role}: {model}\n' for role, model in roles.items())
        (self.home / 'profile.md').write_text(f'---\nbuild_skills: implement\nmodels:\n{lines}---\n', encoding='utf-8')

    def agent(self, name, text='first'):
        path = self.plugin / 'agents' / f'{name}.md'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def row(self, agent, sha, model='opus', effort='high', call=CALL, **changes):
        return {'call': call, 'host': 'claude', 'set': agent, 'agent': agent, 'model': model, 'effort': effort,
                'agent_sha': sha, 'capped': False, 'crashed': False, **changes}

    def history(self, *rows):
        write_jsonl(self.home / constants.BENCH_RUNS_FILE, rows)

    def run_nudge(self, now=NOW):
        return run_cli('nudge', '--home', str(self.home), '--data', str(self.data), '--plugin-root', str(self.plugin),
                       now=now)

    def message(self, now=NOW):
        code, out, err = self.run_nudge(now)
        self.assertEqual((code, err), (0, ''))
        return json.loads(out)['systemMessage'] if out else ''

    def test_a_changed_agent_file_prints_the_line_with_the_date_of_the_last_uncapped_call_one_line_per_agent_sorted(self):
        old = self.agent('code', 'first')
        docs_old = self.agent('docs', 'first')
        self.agent('code', 'second')
        self.agent('docs', 'second')
        self.history(self.row('docs', docs_old, model='sonnet', effort=None),
                     self.row('code', old),
                     self.row('code', 'other-sha', call='2026-12-05T09:00:00+00:00', capped=True))
        self.assertEqual(self.message(),
                         ' '.join(self.STALE.format(agent=agent, reason='agent file changed') for agent in ('code', 'docs')))

    def test_a_changed_model_word_or_effort_word_prints_the_model_changed_line(self):
        sha = self.agent('code')
        self.history(self.row('code', sha, model='sonnet'))
        self.assertEqual(self.message(), self.STALE.format(agent='code', reason='model changed'))
        self.history(self.row('code', sha, effort='low'))
        self.assertEqual(self.message(NOW + timedelta(days=7)),self.STALE.format(agent='code', reason='model changed'))

    def test_a_changed_file_and_a_changed_model_print_one_line_with_both_reasons(self):
        self.agent('code', 'second')
        self.history(self.row('code', 'old-sha', model='sonnet'))
        self.assertEqual(self.message(), self.STALE.format(agent='code', reason='agent file and model changed'))

    def test_an_unchanged_agent_and_an_agent_with_no_row_print_nothing(self):
        sha = self.agent('code')
        self.agent('docs')
        self.history(self.row('code', sha))
        self.assertEqual(self.run_nudge(), (0, '', ''))

    def test_the_line_shows_once_per_iso_week_and_again_in_the_next_one(self):
        self.agent('code', 'second')
        self.history(self.row('code', 'old-sha'))
        line = self.STALE.format(agent='code', reason='agent file changed')
        self.assertEqual(self.message(), line)
        self.assertEqual(self.run_nudge(), (0, '', ''))
        self.assertEqual(self.message(NOW + timedelta(days=7)), line)

    def test_a_start_after_the_line_showed_this_week_does_not_read_the_history(self):
        self.agent('code', 'second')
        self.history(self.row('code', 'old-sha'))
        self.assertIn('bench stale', self.message())
        with mock.patch.object(nudge.bench_history, 'last_rows', side_effect=AssertionError('history read')):
            self.assertEqual(self.run_nudge(), (0, '', ''))

    def test_a_history_that_cannot_be_read_gives_no_stale_line_and_the_rest_of_the_nudge_goes_on(self):
        self.agent('code', 'second')
        self.add('big', 2, 2)
        self.history(self.row('code', 'old-sha'))
        with (self.home / constants.BENCH_RUNS_FILE).open('ab') as history:
            history.write(b'\xff\n')   # not UTF-8: files.load_lines raises RecordError
        text = self.message()
        self.assertIn('1 open problem', text)
        self.assertNotIn('bench stale', text)

    def test_a_row_of_another_host_is_ignored_and_a_row_of_the_nudge_host_counts(self):
        old = self.agent('code', 'first')
        self.agent('code', 'second')
        self.history(self.row('code', old, host='codex'))
        self.assertEqual(self.run_nudge(), (0, '', ''))
        self.history(self.row('code', old),
                     self.row('code', 'second-sha', host='codex', call='2026-12-05T09:00:00+00:00'))
        self.assertEqual(self.message(NOW + timedelta(days=7)),
                         self.STALE.format(agent='code', reason='agent file changed'))

    def test_holdout_rows_in_the_history_change_the_stale_line_of_no_agent(self):
        later = '2026-12-05T09:00:00+00:00'
        code = self.agent('code')
        docs = self.agent('docs')
        self.agent('feature')
        dev = (self.row('code', 'old-sha'), self.row('docs', docs, model='sonnet', effort=None))
        line = self.STALE.format(agent='code', reason='agent file changed')
        self.history(*dev)
        self.assertEqual(self.message(), line)
        self.history(*dev,
                     self.row('code', code, call=later, holdout=True),
                     self.row('docs', 'old-sha', model='sonnet', effort=None, call=later, holdout=True),
                     self.row('feature', 'old-sha', call=later, holdout=True))
        self.assertEqual(self.message(NOW + timedelta(days=7)), line)

    def test_a_repo_override_of_models_in_the_current_folder_is_ignored(self):
        sha = self.agent('code')
        self.history(self.row('code', sha))
        work = self.root / 'work'
        work.mkdir()
        (self.home / 'repos').mkdir()
        (self.home / 'repos' / 'work.md').write_text('---\nmodels:\n  review_code: sonnet\n---\n', encoding='utf-8')
        previous = Path.cwd()
        os.chdir(work)
        self.addCleanup(os.chdir, previous)
        self.assertEqual(self.run_nudge(), (0, '', ''))

    def test_a_bad_models_value_compares_as_its_host_default_so_an_agent_on_the_default_has_no_model_line(self):
        sha = self.agent('code')
        self.profile(review_code='opus bogus')
        self.history(self.row('code', sha, model='opus', effort=None))
        self.assertEqual(self.run_nudge(), (0, '', ''))
        self.agent('code', 'second')
        self.assertEqual(self.message(NOW + timedelta(days=7)),
                         self.STALE.format(agent='code', reason='agent file changed'))

    def test_a_row_whose_agent_is_not_a_file_name_is_skipped_and_never_reads_outside_the_agents_folder(self):
        (self.plugin / 'agents').mkdir(parents=True)
        (self.plugin / 'x.md').write_text('outside the agents folder', encoding='utf-8')
        self.history(self.row('../x', 'old-sha'))
        self.assertEqual(self.run_nudge(), (0, '', ''))

    def test_an_agent_with_a_row_and_no_file_in_the_plugin_folder_prints_nothing(self):
        self.agent('docs')
        self.history(self.row('code', 'old-sha'))
        self.assertEqual(self.run_nudge(), (0, '', ''))

    def test_the_line_shows_with_no_problem_at_the_score_gate_even_after_the_week_was_claimed_by_a_quiet_start(self):
        sha = self.agent('code')
        self.history(self.row('code', sha))
        self.assertEqual(self.run_nudge(), (0, '', ''))
        self.agent('code', 'edited in the middle of the week')
        self.assertEqual(self.message(), self.STALE.format(agent='code', reason='agent file changed'))


class HomeExportTest(NudgeCase):
    """The Claude `nudge` hook run exports the option home into CLAUDE_ENV_FILE (smooth-upgrade AC-11 to AC-13)."""

    def setUp(self):
        super().setUp()
        self.env_file = self.root / 'env.sh'
        self.option_home = self.root / "my 'odd home"
        write_build_skills_profile(self.option_home)

    def run_claude(self, environ, *extra, host='claude'):
        with mock.patch('sys.stdin', io.StringIO('')):
            return run_cli('nudge', '--data', str(self.data), '--host', host, *extra, environ=environ, now=NOW)

    def environ(self, **changes):
        base = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.option_home), 'CLAUDE_ENV_FILE': str(self.env_file)}
        return {key: value for key, value in {**base, **changes}.items() if value is not None}

    def test_it_appends_the_quoted_option_home_to_the_env_file(self):
        """AC-11: a path with a space and a `'` survives the shell quoting; earlier lines stay."""
        self.env_file.write_text('export EARLIER=1\n')
        code, _, err = self.run_claude(self.environ())
        self.assertEqual((code, err), (0, ''))
        lines = self.env_file.read_text().splitlines()
        self.assertEqual(lines[0], 'export EARLIER=1')
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(shlex.split(lines[1]), ['export', f'ANOMALY_HOME={self.option_home}'])

    def test_it_appends_nothing_when_a_condition_is_not_met(self):
        """AC-12: ANOMALY_HOME set, option unset, option an unfilled placeholder, CLAUDE_ENV_FILE unset."""
        cases = {
            'ANOMALY_HOME set': (self.environ(ANOMALY_HOME=str(self.option_home)), ()),
            'option unset': (self.environ(CLAUDE_PLUGIN_OPTION_HOME=None), ('--home', str(self.option_home))),
            'option placeholder': (self.environ(CLAUDE_PLUGIN_OPTION_HOME='${user_config.home}'),
                                   ('--home', str(self.option_home))),
            'env file unset': (self.environ(CLAUDE_ENV_FILE=None), ()),
        }
        for name, (environ, extra) in cases.items():
            with self.subTest(name):
                self.env_file.unlink(missing_ok=True)
                self.run_claude(environ, *extra)
                self.assertFalse(self.env_file.exists() and self.env_file.read_text())
        with self.subTest('host is not claude'):
            self.env_file.unlink(missing_ok=True)
            self.run_claude(self.environ(), host='antigravity')
            self.assertFalse(self.env_file.exists() and self.env_file.read_text())

    def test_it_starts_the_export_on_its_own_line_after_a_file_without_a_final_newline(self):
        """A last line another hook left without `\\n` does not join the export line."""
        self.env_file.write_text('export EARLIER=1')
        self.run_claude(self.environ())
        lines = self.env_file.read_text().splitlines()
        self.assertEqual(lines[0], 'export EARLIER=1')
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(shlex.split(lines[1]), ['export', f'ANOMALY_HOME={self.option_home}'])

    def test_an_option_home_that_utf8_cannot_encode_changes_neither_the_output_nor_the_exit_code(self):
        """AC-13: a surrogate escape in the option home fails the write; the nudge line still prints, exit 0."""
        home = self.root / 'bad\udcffhome'
        write_anomaly_with(home, 'big', impact=2, occurrences=2)
        code, out, _ = self.run_claude(self.environ(CLAUDE_PLUGIN_OPTION_HOME=str(home)))
        self.assertEqual(code, 0)
        self.assertIn('1 open problem', json.loads(out)['systemMessage'])
        self.assertFalse(self.env_file.exists() and self.env_file.read_text())

    def test_an_unwritable_env_file_changes_neither_the_output_nor_the_exit_code(self):
        """AC-13: the env file sits in a folder that does not exist; the nudge line still prints, exit 0."""
        write_anomaly_with(self.option_home, 'big', impact=2, occurrences=2)
        missing = self.root / 'no-such-folder' / 'env.sh'
        code, out, _ = self.run_claude(self.environ(CLAUDE_ENV_FILE=str(missing)))
        self.assertEqual(code, 0)
        self.assertIn('1 open problem', json.loads(out)['systemMessage'])
        self.assertFalse(missing.exists())


class HookOnlyFindingsTest(NudgeCase):
    """The hook-only sentences of the upgrade notice each show only under their conditions (smooth-upgrade AC-20)."""

    def test_each_hook_only_sentence_has_its_only_when_conditions(self):
        """AC-20: one negative case per condition; the full-notice case is in `NudgeCommandTest`."""
        fake_users = {}
        for name, record in (('user', True), ('bare-user', False)):
            default_home = self.root / name / '.claude' / 'anomaly'
            default_home.mkdir(parents=True)
            if record:
                (default_home / constants.WORK_UNITS_FILE).write_text('{}\n', encoding='utf-8')
            fake_users[name] = default_home
        old_data = self.root / 'old-data'
        old_data.mkdir()
        (old_data / 'marker').write_text('x', encoding='utf-8')
        no_file = self.root / 'no-file'
        no_file.mkdir()
        full = (
            f'The plugin home option is {self.home} but skills use {fake_users["user"]}: '
            f'set ANOMALY_HOME={self.home} in the env block of Claude Code settings.',
            f'Old data folder {old_data} is no longer read: delete it when you like.',
            f'{fake_users["user"]} also holds anomaly records (written by v0.2.0 skills): '
            f'move them to {self.home} by hand if you want them counted.',
        )
        base = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.home), 'CLAUDE_PLUGIN_DATA': str(old_data)}
        cases = {
            'all three': ({}, 'user', (0, 1, 2)),
            'ANOMALY_HOME is set': ({'ANOMALY_HOME': str(self.home)}, 'user', (1, 2)),
            'ANOMALY_HOME is the default home': ({'ANOMALY_HOME': str(fake_users['user'])}, 'user', (1,)),
            'ANOMALY_HOME is a custom home and the option is unset':
                ({'ANOMALY_HOME': str(self.home), 'CLAUDE_PLUGIN_OPTION_HOME': None}, 'user', (1, 2)),
            'the option is the default home': ({'CLAUDE_PLUGIN_OPTION_HOME': str(fake_users['user'])}, 'user', (1,)),
            'the option is an unfilled placeholder': ({'CLAUDE_PLUGIN_OPTION_HOME': '${user_config.home}'}, 'user', (1,)),
            'the old folder is the data folder in use': ({'CLAUDE_PLUGIN_DATA': str(self.data)}, 'user', (0, 2)),
            'the old folder holds no file': ({'CLAUDE_PLUGIN_DATA': str(no_file)}, 'user', (0, 2)),
            'the default home holds no record': ({}, 'bare-user', (0, 1)),
        }
        for name, (changes, user, shown) in cases.items():
            with self.subTest(name):
                environ = {key: value for key, value in {**base, **changes}.items() if value is not None}
                fake = str(self.root / user)
                with mock.patch.dict(os.environ, {'HOME': fake, 'USERPROFILE': fake}):
                    home, source = paths.home_with_source(None, environ)
                    found = hooks.hook_only_findings(environ, home, source, False, self.data)
                expected = tuple(full[index].replace(str(fake_users['user']), str(fake_users[user])) for index in shown)
                self.assertEqual(found, expected)
        with self.subTest('a check that raises OSError'), \
                mock.patch.dict(os.environ, {'HOME': str(self.root / 'user'), 'USERPROFILE': str(self.root / 'user')}), \
                mock.patch.object(hooks, '_old_data_folder', side_effect=OSError):
            home, source = paths.home_with_source(None, base)
            self.assertEqual(hooks.hook_only_findings(base, home, source, False, self.data), (full[0], full[2]))


class BackfillLineTest(NudgeCase):
    """AC-14 to AC-17, AC-30, AC-31 (D-33, D-34, D-36): the line from the status `backfill` keeps in home,
    printed at every session start, before the weekly line."""
    NOT_REBUILT = 'anomaly: backfill found {} failed records it could not rebuild — run backfill --status'
    # backfill stores its first run's clock as `since` and skips older calls; the calls of ts() are of October 2026.
    BEFORE_ALL_CALLS = datetime(2026, 9, 1, tzinfo=timezone.utc)

    def setUp(self):
        super().setUp()
        self.projects = self.root / 'projects'
        self.calls = 0

    def transcript(self, *sessions, name=SID):
        """Write one denied `worklog add` per entry of `sessions` (its --session value) to the transcript file
        `name` and run `backfill`."""
        entries = []
        for session in sessions:
            self.calls += 1
            call_id, minute = f'c-{self.calls}', self.calls
            command = f'anomaly worklog add --feature demo --stage build --ticket 0{minute} --session {session}'
            entries += [assistant(ts(minute), 'm-' + call_id, tools=[(call_id, 'Bash', {'command': command})],
                                  sessionId=SID),
                        result(ts(minute, second=30), call_id, "anomaly: [Errno 30] Read-only file system: '/h/w'",
                               is_error=True)]
        write_jsonl(self.projects / 'C--Work-demo' / f'{name}.jsonl', entries)
        self.assertEqual(self.backfill()[0], 0)

    def backfill(self, *extra):
        return run_cli('backfill', '--quiet', '--home', str(self.home), '--data', str(self.data), *extra,
                       environ={'ANOMALY_PROJECTS': str(self.projects)}, now=self.BEFORE_ALL_CALLS)

    def run_nudge(self):
        return run_cli('nudge', '--home', str(self.home), '--data', str(self.data), now=NOW)

    def message(self):
        code, out, err = self.run_nudge()
        self.assertEqual((code, err), (0, ''))
        return json.loads(out)['systemMessage'] if out else None

    def seen(self):
        code, out, err = run_cli('backfill', '--status', '--home', self.home.as_posix(), '--data', self.data.as_posix(),
                                 environ={'ANOMALY_PROJECTS': str(self.projects)}, now=NOW)   # forward slashes: a backslash is not pasteable (denied.pasteable)
        self.assertEqual((code, err), (0, ''))
        return out

    SAVED = 'anomaly: backfill saved 3 records from sandboxed sessions'
    SAVED_SESSIONS = (SID, 'bbbb0000-aaaa-bbbb-cccc-000000000002', 'cccc0000-aaaa-bbbb-cccc-000000000003')

    def test_three_rebuilt_rows_print_the_saved_line_once(self):
        """AC-16, AC-18 (D-6): the saved line, then no saved text at the next start."""
        self.transcript(*self.SAVED_SESSIONS)
        self.assertEqual(self.message(), self.SAVED)
        self.assertIsNone(self.message())

    def test_saved_and_failed_records_print_one_line_and_the_next_start_prints_the_failed_line_alone(self):
        """AC-17, AC-18 (D-6): both counts in one line; the saved count is shown once, the failed line keeps its rule."""
        self.transcript(*self.SAVED_SESSIONS, 'a/b', 'c/d')
        self.assertEqual(self.message(), f'{self.SAVED}; 2 failed records it could not rebuild — run backfill --status')
        self.assertEqual(self.message(), self.NOT_REBUILT.format(2))

    def test_a_start_while_the_backfill_lock_is_held_does_not_lose_the_saved_count(self):
        """D-6, ticket 04 'What to build': the mark that the count was shown never overwrites a running backfill's
        count; only the next start after the lock is released is asserted."""
        self.transcript(*self.SAVED_SESSIONS)
        lock = self.home / backfill.LOCK_FILE
        lock.write_text('another run', encoding='utf-8')
        self.run_nudge()
        lock.unlink()
        self.assertEqual(self.message(), self.SAVED)

    def test_a_denied_mark_keeps_the_printed_saved_line_and_shows_it_again_at_the_next_start(self):
        """D-6: a home that cannot be written for the mark leaves the line printed and the exit code 0."""
        self.transcript(*self.SAVED_SESSIONS)
        with mock.patch('anomaly_loop.hosts.claude.backfill.mark_shown',
                        side_effect=OSError(30, 'Read-only file system')):
            self.assertEqual(self.message(), self.SAVED)
        self.assertEqual(self.message(), self.SAVED)

    def test_the_saved_count_is_kept_while_the_last_run_failed_and_shows_after_a_good_run(self):
        """D-6: the failed-run line does not mark the saved count as shown."""
        self.transcript(*self.SAVED_SESSIONS)
        backfill.keep_failure(self.home, OSError(5, 'Input/output error'))
        self.assertEqual(self.message(), 'anomaly: backfill failed: Input/output error')
        self.assertEqual(self.backfill()[0], 0)
        self.assertEqual(self.message(), self.SAVED)

    def test_records_not_rebuilt_print_the_line_at_every_start_until_backfill_status_is_run(self):
        """AC-16, AC-30: the weekly marker does not limit it; the seen mark stops it; a new failure prints again."""
        self.transcript('a/b', 'c/d')
        self.assertEqual(self.message(), self.NOT_REBUILT.format(2))
        self.assertEqual(self.message(), self.NOT_REBUILT.format(2))
        self.assertIn('backfill: 2 failed records not rebuilt', self.seen())
        self.assertIsNone(self.message())
        self.transcript('a/b', 'c/d', 'e/f')
        self.assertTrue(self.message().startswith('anomaly: backfill found '), 'a new failure prints again')

    def test_after_the_seen_mark_the_line_counts_only_the_new_failures(self):
        """The nudge count is the failures not yet seen; `backfill --status` still prints the full count."""
        self.transcript('a/b', 'c/d')
        self.seen()
        self.transcript('e/f', name='other')
        self.assertEqual(self.message(), self.NOT_REBUILT.format(1))
        self.assertIn('backfill: 3 failed records not rebuilt', self.seen())

    def test_a_denied_seen_mark_write_leaves_the_line_printing(self):
        """AC-30: the status command exits 0 and the nudge keeps printing."""
        self.transcript('a/b')
        with posix_terminal(), mock.patch('pathlib.Path.write_bytes', side_effect=OSError(30, 'Read-only file system')):
            out = self.seen()
        self.assertIn('run in your own terminal: ', out)
        self.assertEqual(self.message(), self.NOT_REBUILT.format(1))

    def test_a_failed_run_prints_the_failed_line_with_a_one_line_reason(self):
        """AC-17."""
        repo = GitFixture(self.root / 'repo')
        self.home = repo.root / 'anomaly-home'
        write_build_skills_profile(self.home)
        repo.write('README.md', 'x\n')
        repo.commit(['README.md'], 'chore: start', datetime(2026, 10, 1).date())
        (repo.root / '.git' / 'index.lock').write_text('', encoding='utf-8')
        self.transcript(SID)
        text = self.message()
        self.assertTrue(text.startswith('anomaly: backfill failed: '), text)
        self.assertTrue(text[len('anomaly: backfill failed: '):].strip())
        self.assertEqual(len(text.splitlines()), 1)

    def test_a_run_that_raises_prints_the_failed_line(self):
        """AC-17: a missing transcript folder."""
        code, _, _ = run_cli('backfill', '--quiet', '--home', str(self.home), '--data', str(self.data),
                             '--projects', str(self.root / 'none'), environ={}, now=NOW)
        self.assertEqual(code, 2)
        self.assertTrue(self.message().startswith('anomaly: backfill failed: transcript folder not found'))

    def test_a_new_failure_prints_the_line_again_when_the_count_does_not_rise(self):
        """D-34: the seen failures are kept by id; the old two are gone and two others fail."""
        self.transcript('a/b', 'c/d')
        self.seen()
        self.assertIsNone(self.message())
        self.transcript('e/f', 'g/h')
        self.assertEqual(self.message(), self.NOT_REBUILT.format(2))

    def test_a_denied_read_of_the_status_prints_the_weekly_line_alone_or_nothing(self):
        """No AC covers it (ticket 04 fix round 2, D-38): the read of the status file raises; the nudge still exits 0."""
        self.add('big', 2, 2)
        with mock.patch('anomaly_loop.hosts.claude.backfill.load_status', side_effect=OSError(13, 'Permission denied')):
            self.assertEqual(self.message(), f'anomaly: 1 open problem with score >= 4 (top: big (4)). {REVIEW}')
            self.assertIsNone(self.message())

    def test_the_backfill_line_comes_first_then_one_space_then_the_weekly_line(self):
        """AC-31 (D-36): the weekly line is once a week, the backfill line stays."""
        self.add('big', 2, 2)
        self.transcript('a/b')
        self.assertEqual(self.message(), f'{self.NOT_REBUILT.format(1)} '
                                         f'anomaly: 1 open problem with score >= 4 (top: big (4)). {REVIEW}')
        self.assertEqual(self.message(), self.NOT_REBUILT.format(1))

    def test_the_backfill_line_then_the_upgrade_notice_then_the_weekly_line_one_space_apart(self):
        """AC-22 (D-30)."""
        self.add('big', 2, 2)
        self.transcript('a/b')
        self.version_marker.write_text('0.1.0\n', encoding='utf-8')
        notice = f'{PINNED_HEAD} 1 problem on this install: run "anomaly doctor".'
        with pinned_table(), mock.patch.object(upgrade, 'doctor_lines', return_value=['fix: one']):
            self.assertEqual(self.message(), f'{self.NOT_REBUILT.format(1)} {notice} '
                                             f'anomaly: 1 open problem with score >= 4 (top: big (4)). {REVIEW}')

    def test_a_clear_or_compact_start_leaves_the_backfill_line_out_and_keeps_the_weekly_line(self):
        """ADR-0073: the nudge group also runs on clear and compact; the backfill line stays on startup and resume."""
        self.add('big', 2, 2)
        self.transcript('a/b')
        weekly = f'anomaly: 1 open problem with score >= 4 (top: big (4)). {REVIEW}'
        backfill = f'{self.NOT_REBUILT.format(1)} {weekly}'
        for source, expected in (('clear', weekly), ('compact', weekly), ('startup', backfill), ('resume', backfill)):
            self.marker.unlink(missing_ok=True)   # each source starts with the weekly line due
            with self.subTest(source=source), mock.patch('sys.stdin', io.StringIO(json.dumps({'source': source}))):
                self.assertEqual(self.message(), expected)


class HookFileTest(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(HOOKS_FILE.read_text(encoding='utf-8'))

    def test_a_nudge_only_group_runs_on_clear_and_compact_too_while_measure_and_backfill_stay_on_startup_and_resume(self):
        """AC-1 (adhoc), AC-20, AC-11, D-7: the nudge group matches startup|resume|clear|compact so ANOMALY_HOME and the session id return after /clear and compact; measure, backfill and raised collect stay async on startup|resume; PreToolUse guards subagent Bash."""
        groups = self.config['hooks']['SessionStart']
        self.assertEqual(sorted(self.config['hooks']),
                         ['PreToolUse', 'SessionStart', 'SubagentStart', 'UserPromptSubmit'])
        self.assertIn('measure', self.config['description'])
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0]['matcher'], 'startup|resume|clear|compact')
        nudge_handlers = groups[0]['hooks']
        self.assertEqual(len(nudge_handlers), 1)
        self.assertEqual(nudge_handlers[0]['type'], 'command')
        self.assertEqual(nudge_handlers[0]['args'], ['${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py', 'nudge'])
        self.assertNotIn('async', nudge_handlers[0])
        self.assertEqual(groups[1]['matcher'], 'startup|resume')
        background = groups[1]['hooks']
        self.assertEqual([h['args'][1:] for h in background], [['measure', '--quiet'], ['backfill', '--quiet'], ['raised', 'collect', '--quiet']])
        self.assertTrue(all(h['type'] == 'command' and h['async'] is True for h in background))
        checks = self.config['hooks']['PreToolUse']
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]['matcher'], 'Bash')
        self.assertEqual(len(checks[0]['hooks']), 1)
        self.assertEqual(checks[0]['hooks'][0]['type'], 'command')

    def test_the_subagent_note_hook_matches_only_anomaly_agents(self):
        notes = self.config['hooks']['SubagentStart']
        self.assertEqual(len(notes), 1)
        for agent_type, matches in (('anomaly:test-writer', True), ('general-purpose', False),
                                    ('other-anomaly:reviewer', False)):
            with self.subTest(agent_type=agent_type):
                self.assertEqual(bool(re.search(notes[0]['matcher'], agent_type)), matches)
        self.assertEqual(len(notes[0]['hooks']), 1)
        note = notes[0]['hooks'][0]
        self.assertEqual((note['type'], note['command']), ('command', 'python'))
        self.assertEqual(note['args'], ['${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py', 'subagent-note'])
        self.assertNotIn('async', note)

    def test_the_commands_run_the_plugin_script_without_a_shell_and_without_user_config(self):
        handler = self.config['hooks']['SessionStart'][0]['hooks'][0]
        self.assertEqual(handler['command'], 'python')
        self.assertEqual(handler['args'], ['${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py', 'nudge'])
        self.assertLessEqual(handler['timeout'], 30)
        self.assertNotIn('async', handler)
        measure = self.config['hooks']['SessionStart'][1]['hooks'][0]
        self.assertEqual(measure['type'], 'command')
        self.assertEqual(measure['command'], 'python')
        self.assertEqual(measure['args'], ['${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py', 'measure', '--quiet'])
        self.assertIs(measure['async'], True)
        backfill = self.config['hooks']['SessionStart'][1]['hooks'][1]
        self.assertEqual(backfill['type'], 'command')
        self.assertEqual(backfill['command'], 'python')
        self.assertEqual(backfill['args'], ['${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py', 'backfill', '--quiet'])
        self.assertIs(backfill['async'], True)
        check = self.config['hooks']['PreToolUse'][0]['hooks'][0]
        self.assertEqual(check['command'], 'python')
        self.assertEqual(check['args'], ['${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py', 'check', 'subagent-bash'])
        self.assertLessEqual(check['timeout'], 30)
        titles = self.config['hooks']['UserPromptSubmit']
        self.assertEqual(len(titles), 1)
        self.assertEqual(len(titles[0]['hooks']), 1)
        title = titles[0]['hooks'][0]
        self.assertEqual((title['type'], title['command']), ('command', 'python'))
        self.assertEqual(title['args'], ['${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py', 'session-name'])
        self.assertEqual(title['timeout'], 10)
        self.assertNotIn('async', title)
        self.assertNotIn('user_config', json.dumps(self.config))

    def test_the_manifest_leaves_the_default_hooks_location_alone(self):
        manifest = json.loads(PLUGIN_FILE.read_text(encoding='utf-8'))
        self.assertNotIn('hooks', manifest)


if __name__ == '__main__':
    unittest.main()
