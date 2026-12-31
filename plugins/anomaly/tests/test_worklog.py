"""`worklog start` and `worklog add` through the CLI, in-process: one JSON line `{feature, stage, session, date,
ended}` (plus `started`, `doc_bytes`, `ticket`, `mode` when they apply) appended to `<home>/work-units.jsonl`;
feature, stage and session are single tokens; when home is inside a git repository only that path is committed.
`worklog start` keeps a start record in the data folder, never in home, that the next `add` for the same key and
stage reads and consumes."""
import argparse
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from anomaly_loop import addenda, cli, constants, privacy, unit_report, worklog
from tests.fixtures import (NOW, SID, GitFixture, assert_cli_error, denied_writes, metrics_row, run_cli, value_in,
                            write_experiment_anomaly, write_metrics_rows, write_text)

TODAY = NOW.date().isoformat()
LATER = NOW.replace(day=9)
EARLIER = NOW.replace(hour=9, minute=30)
NO_START = 'warning: no start time'
ENDED = '2026-10-04 12:00'


class WorklogCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {'HOME': tmp.name, 'USERPROFILE': tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / 'home'
        self.data = self.root / 'data'

    @property
    def path(self):
        return self.home / 'work-units.jsonl'

    def add(self, feature='workflow-build', stage='build', session=SID, now=NOW, extra=(), data=True):
        where = ('--data', str(self.data)) if data else ()
        return run_cli('worklog', 'add', '--feature', feature, '--stage', stage, '--session', session,
                       '--home', str(self.home), *where, *extra, now=now)

    def add_ok(self, *args, warning=True, **kwargs):
        """The add must succeed, and its stdout holds the no-start warning exactly when `warning` is true
        (the default: no start record was made); stderr stays empty, like the warnings of `ticket`."""
        code, out, err = self.add(*args, **kwargs)
        self.assertEqual((code, err), (0, ''), out)
        lines = out.splitlines()
        self.assertEqual(lines.count(NO_START), 1 if warning else 0, out)
        return lines

    def start(self, key='workflow-build', stage='build', now=EARLIER, extra=()):
        return run_cli('worklog', 'start', key, stage, '--home', str(self.home), '--data', str(self.data),
                       *extra, now=now)

    def start_ok(self, *args, **kwargs):
        code, out, err = self.start(*args, **kwargs)
        self.assertEqual((code, err), (0, ''), out)
        return out.splitlines()

    def lines(self):
        return [json.loads(line) for line in self.path.read_bytes().decode('utf-8').splitlines()]


class RegistryTest(WorklogCase):
    def test_worklog_is_registered_with_the_add_name_and_start_actions_only(self):
        """AC-1 (D-9): `worklog report` is removed."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(['worklog', '--help'], environ={})
        with self.subTest('help'):
            self.assertEqual(sorted(re.findall(r'^ {4}([\w-]+)\s{2,}\S', out.getvalue(), re.M)),
                             ['add', 'name', 'start'])
        with self.subTest('refused'):
            assert_cli_error(self, run_cli('worklog', 'report', 'a-unit', '--home', str(self.home)),
                             'invalid choice', 'report')

    def test_a_missing_action_is_a_usage_error_on_one_line(self):
        assert_cli_error(self, run_cli('worklog', '--home', str(self.home)))

    def test_every_option_is_required(self):
        base = ['worklog', 'add', '--feature', 'a', '--stage', 'build', '--session', SID]
        for drop in ('--feature', '--stage', '--session'):
            with self.subTest(missing=drop):
                argv = list(base)
                at = argv.index(drop)
                del argv[at:at + 2]
                assert_cli_error(self, run_cli(*argv, '--home', str(self.home)), drop.lstrip('-'))
        self.assertFalse(self.home.exists())


class AddTest(WorklogCase):
    def test_one_line_with_feature_stage_session_the_clocks_date_and_the_end_time(self):
        out = self.add_ok('workflow-build', 'build')
        self.assertEqual(self.lines(), [dict(feature='workflow-build', stage='build', session=SID, date=TODAY,
                                             ended=ENDED)])
        self.assertEqual(out[0], 'work unit: workflow-build build')

    def test_the_date_is_the_injected_clocks_day(self):
        self.add_ok(now=LATER)
        self.assertEqual(self.lines()[0]['date'], LATER.date().isoformat())

    def test_every_run_appends_a_line_and_earlier_lines_stay_as_they_were(self):
        self.add_ok('workflow-build', 'build')
        first = self.path.read_bytes()
        self.add_ok('workflow-build', 'review')
        self.add_ok('2026-10-05-a-small-task', 'build')
        self.assertTrue(self.path.read_bytes().startswith(first))
        self.assertEqual([(row['feature'], row['stage']) for row in self.lines()],
                         [('workflow-build', 'build'), ('workflow-build', 'review'),
                          ('2026-10-05-a-small-task', 'build')])

    def test_the_file_uses_line_feeds_and_each_line_is_one_compact_object(self):
        self.add_ok()
        data = self.path.read_bytes()
        self.assertTrue(data.endswith(b'\n'))
        self.assertNotIn(b'\r', data)
        self.assertEqual(data.decode('utf-8').splitlines(),
                         [json.dumps(self.lines()[0], separators=(',', ':'))])

    def test_a_session_id_with_a_colon_is_a_single_token(self):
        self.add_ok('2026-10-05-fix-the-login', 'build', 'local_session:7')
        self.assertEqual(len(self.lines()), 1)

    def test_it_needs_no_data_folder_and_no_profile_and_then_has_no_start_to_read(self):
        self.add_ok(data=False)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ['work-units.jsonl'])
        self.assertNotIn('started', self.lines()[0])

    def test_a_data_folder_inside_home_is_refused_and_no_line_is_written(self):
        """The throwaway start record must stay out of home, so `add` refuses such a data folder too
        (its env var, ANOMALY_DATA, is read the same way)."""
        assert_cli_error(self, run_cli('worklog', 'add', '--feature', 'a', '--stage', 'build', '--session', SID,
                                       '--home', str(self.home), '--data', str(self.home / 'data')), 'home')
        environ = {'ANOMALY_DATA': str(self.home / 'data')}
        assert_cli_error(self, run_cli('worklog', 'add', '--feature', 'a', '--stage', 'build', '--session', SID,
                                       '--home', str(self.home), environ=environ), 'home')
        self.assertFalse(self.home.exists())

    def test_home_comes_from_the_environment_when_not_given(self):
        environ = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.home)}
        code, out, err = run_cli('worklog', 'add', '--feature', 'a', '--stage', 'build', '--session', SID,
                                 environ=environ)
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn(NO_START, out.splitlines())
        self.assertTrue(self.path.is_file())

    def test_a_value_that_is_not_one_token_is_refused_by_name_and_nothing_is_written(self):
        bad = ('two words', 'line\nbreak', 'a · b', 'x' * 81, '', 'a/b', '.hidden')
        for key in ('feature', 'stage', 'session'):
            for value in bad:
                with self.subTest(key=key, value=value):
                    assert_cli_error(self, self.add(**{key: value}), key)
        self.assertFalse(self.home.exists())


class DeniedAddTest(WorklogCase):
    """The calm route of `worklog add` under a denied home (calm-writes ticket 01, D-1, D-10, D-14)."""
    SAVED = 'saved later: work unit '

    def saved_lines(self, out):
        return [line for line in out.splitlines() if line.startswith('saved later: ')]

    def test_a_denied_home_write_prints_one_saved_later_line_with_the_record_and_writes_nothing(self):
        """AC-1: the home probe is denied (EACCES); the line holds the record, `doc_bytes` included with `--docs`."""
        write_text(self.root / 'docs' / 'spec.md', 'x' * 12)
        self.start_ok(now=EARLIER)
        before = (self.data / 'worklog-starts.jsonl').read_bytes()
        with denied_writes(self.home):
            code, out, err = self.add(extra=('--docs', str(self.root / 'docs')))
        self.assertEqual((code, err), (0, ''), out)
        self.assertNotIn('[Errno', out)
        saved = self.saved_lines(out)
        self.assertEqual(len(saved), 1, out)
        self.assertTrue(saved[0].startswith(self.SAVED), saved)
        record = json.loads(saved[0][len(self.SAVED):])
        self.assertEqual({key: record.get(key) for key in ('feature', 'stage', 'session', 'date', 'ended',
                                                           'doc_bytes')},
                         dict(feature='workflow-build', stage='build', session=SID, date=TODAY, ended=ENDED,
                              doc_bytes=12))
        self.assertFalse(self.path.exists())
        self.assertEqual((self.data / 'worklog-starts.jsonl').read_bytes(), before)   # no consumed marker

    def test_a_record_write_denied_after_the_probe_prints_the_saved_later_line_and_keeps_the_marker(self):
        """errno 1, 13 and 30: the probe passes, the marker is written, then the home write is denied: no `[Errno` line."""
        for number in (1, 13, 30):
            with self.subTest(errno=number):
                self.start_ok(now=EARLIER)
                with denied_writes(self.home, number=number, probe=False):
                    code, out, err = self.add()
                self.assertEqual((code, err), (0, ''), out)
                self.assertNotIn('[Errno', out)
                self.assertEqual(len(self.saved_lines(out)), 1, out)
                self.assertFalse(self.path.exists())
                rows = [json.loads(line) for line in (self.data / 'worklog-starts.jsonl').read_text(encoding='utf-8').splitlines()]
                self.assertIn('consumed', rows[-1])

    def test_another_errno_keeps_the_anomaly_line_and_exit_2(self):
        """AC-7: errno 2 is not a denied write."""
        with denied_writes(self.home, number=2):
            code, out, err = self.add()
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertEqual(self.saved_lines(out), [])

    def test_every_oserror_on_win32_keeps_the_anomaly_line_and_exit_2(self):
        """AC-7 (D-10): Windows has no sandbox."""
        for number in (1, 13, 30):
            with self.subTest(errno=number), denied_writes(self.home, number=number, platform='win32'):
                code, out, err = self.add()
                self.assertEqual(code, 2, (out, err))
                self.assertTrue(err.startswith('anomaly: '), err)
                self.assertEqual(self.saved_lines(out), [])

    def test_invalid_arguments_under_a_denied_home_keep_the_refusal_and_print_no_saved_later_line(self):
        """AC-8: a bad token and a `--docs` path that is not a folder."""
        with denied_writes(self.home):
            assert_cli_error(self, self.add(feature='two words'), 'feature')
            result = self.add(extra=('--docs', str(self.root / 'missing')))
            assert_cli_error(self, result, '--docs')
            self.assertEqual(self.saved_lines(result[1]), [])


class StartTest(WorklogCase):
    """AC-92: `worklog start <key> <stage>` stamps the CLI clock; `add` for the same key and stage reads it."""

    @property
    def records(self):
        return sorted(self.data.rglob('*'))

    ASKING = ("asking: before a decision, say what it is about from zero (which part, what it does today, what goes wrong) "
              "and why the user's call is needed; give the reason for your pick in the recommendation; "
              "name a better way when one exists; a fact request needs none.")

    def test_start_prints_the_start_line_then_the_asking_line_and_writes_only_in_the_data_folder(self):
        """AC-32, AC-7, AC-11: asking is right after `start:`, followed by fallback `session:` when no session env var is set, plus Claude start notes on default host."""
        out = self.start_ok('workflow-build', 'build')
        self.assertEqual(out[:3], ['start: workflow-build build 2026-10-04 09:30', self.ASKING,
                                   'session name: workflow-build · build'])
        self.assertRegex(out[3], r'^session: \S+$')
        privacy.check_file_token('worklog', 'session', out[3].split(' ', 1)[1])
        self.assertTrue(any('SubagentHandback' in line for line in out[4:]), out)
        self.assertTrue(any(path.is_file() for path in self.records))
        self.assertFalse(self.home.exists())

    def test_start_prints_the_session_name_line_right_after_asking_and_session_names_off_drops_it(self):
        """AC-4, AC-6: `<unit> · <stage>` after `asking:`; the profile key `session_names: off` prints no line."""
        out = self.start_ok('workflow-build', 'interview')
        self.assertEqual(out[1:3], [self.ASKING, 'session name: workflow-build · interview'])
        write_text(self.home / 'profile.md', '---\nsession_names: off\n---\n')
        out = self.start_ok('workflow-build', 'interview')
        self.assertFalse(any(line.startswith('session name:') for line in out), out)

    def name(self, ticket='03', unit='workflow-build'):
        return run_cli('worklog', 'name', unit, 'conduct', '--ticket', ticket, '--home', str(self.home),
                       '--data', str(self.data), now=EARLIER)

    def files(self):
        return {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}

    def test_name_prints_the_conduct_session_name_with_its_start_ticket_and_writes_no_file(self):
        """AC-8, D-3, D-16: `<unit> · conduct · from <NN>`, built from the seam constants."""
        before = self.files()
        code, out, err = self.name('03')
        self.assertEqual((code, err), (0, ''), out)
        sep = constants.SESSION_NAME_SEPARATOR
        self.assertEqual(out.splitlines(),
                         [f'{constants.SESSION_NAME_PREFIX}workflow-build{sep}conduct{sep}{constants.SESSION_NAME_FROM}03'])
        self.assertTrue(out.strip().endswith('· from 03'), out)
        self.assertEqual(self.files(), before)

    def name_of(self, stage, *ticket):
        return run_cli('worklog', 'name', 'workflow-build', stage, *ticket, '--home', str(self.home),
                       '--data', str(self.data), now=EARLIER)

    def test_name_prints_the_build_form_the_start_prints_for_a_build_ticket(self):
        """Amended 2026-12-07: build with --ticket is `<unit> · build · <NN>`, one owner with `worklog start`."""
        code, out, err = self.name_of('build', '--ticket', '03')
        self.assertEqual((code, err), (0, ''), out)
        sep = constants.SESSION_NAME_SEPARATOR
        self.assertEqual(out.splitlines(), [f'{constants.SESSION_NAME_PREFIX}workflow-build{sep}build{sep}03'])
        started = self.start_ok('workflow-build', 'build', extra=('--ticket', '03'))
        self.assertIn(out.strip(), started)

    def test_name_prints_the_bare_conduct_name_when_there_is_no_ticket(self):
        """Amended 2026-12-07: `--ticket` is optional; conduct without it is `<unit> · conduct`."""
        code, out, err = self.name_of('conduct')
        self.assertEqual((code, err), (0, ''), out)
        sep = constants.SESSION_NAME_SEPARATOR
        self.assertEqual(out.splitlines(), [f'{constants.SESSION_NAME_PREFIX}workflow-build{sep}conduct'])

    def test_name_exits_2_and_names_the_two_digit_form_when_ticket_is_not_two_digits(self):
        """AC-9."""
        for value in ('3', '003', 'ab', '3a'):
            with self.subTest(ticket=value):
                assert_cli_error(self, self.name(value), '--ticket', 'two-digit')

    def test_name_prints_nothing_with_session_names_off(self):
        """AC-9: the profile key `session_names: off`."""
        write_text(self.home / 'profile.md', '---\nsession_names: off\n---\n')
        code, out, err = self.name('03')
        self.assertEqual((code, out, err), (0, '', ''))

    def test_name_help_says_it_prints_the_session_name(self):
        """AC-10, D-16."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(['worklog', 'name', '--help'], environ={})
        self.assertRegex(out.getvalue().lower(), r'prints?\b[^.]*session name')

    def test_start_prints_claude_subagent_handback_and_waiting_notes_only_for_claude_conduct_and_build(self):
        """AC-11, D-5, D-7: Claude SubagentHandback/waiting: start notes come from hosts/claude/hooks.py and print only on claude for conduct/build/review."""
        import importlib
        importlib.import_module('anomaly_loop.hosts.claude.hooks')
        worklog_src = Path(worklog.__file__).read_text(encoding='utf-8')
        self.assertNotIn('SubagentHandback', worklog_src)

        build_out = '\n'.join(self.start_ok('workflow-build', 'build', extra=('--host', 'claude')))
        self.assertIn('SubagentHandback', build_out)
        conduct_out = '\n'.join(self.start_ok('workflow-build', 'conduct', extra=('--host', 'claude')))
        self.assertIn('waiting:', conduct_out)
        self.assertIn('EnterWorktree', conduct_out)
        self.assertIn('ExitWorktree', conduct_out)
        self.assertRegex(conduct_out, r'(?i)as a message')
        self.assertRegex(conduct_out, r'(?i)no news')
        observe_out = '\n'.join(self.start_ok('workflow-build', 'observe', extra=('--host', 'claude')))
        self.assertNotIn('SubagentHandback', observe_out)
        self.assertNotIn('waiting:', observe_out)

        for host in ('antigravity', 'generic'):
            for stage in ('build', 'conduct'):
                with self.subTest(host=host, stage=stage):
                    lines = self.start_ok('workflow-build', stage, extra=('--host', host))
                    self.assertEqual(len(lines), 4, lines)
                    joined = '\n'.join(lines)
                    self.assertNotIn('SubagentHandback', joined)
                    self.assertNotIn('waiting:', joined)
                    self.assertNotIn('EnterWorktree', joined)
                    self.assertNotIn('ExitWorktree', joined)

    def test_start_prints_the_addendum_of_the_skill_the_stage_names_after_its_start_line(self):
        """AC-11: the stage is the skill name; the header and the agent block are in test_addenda.py."""
        addenda.append_line(addenda.addendum_path(self.home, 'build'), 'Run the unit tests first.', 'slow-run',
                            '0a1b2c3d')
        write_experiment_anomaly(self.home, 'slow-run')
        out = self.start_ok('workflow-build', 'build')
        self.assertEqual(out[0], 'start: workflow-build build 2026-10-04 09:30')
        self.assertTrue(any('Run the unit tests first.' in line for line in out[1:]), out)

    def test_add_after_start_has_started_and_ended_and_no_warning(self):
        self.start_ok('workflow-build', 'build', now=EARLIER)
        self.add_ok('workflow-build', 'build', warning=False)
        row = self.lines()[0]
        self.assertEqual((row['started'], row['ended']), ('2026-10-04 09:30', ENDED))
        self.assertEqual(list(row), ['feature', 'stage', 'session', 'date', 'started', 'ended'])

    def test_a_light_path_key_without_md_is_stamped_by_start_and_read_by_add(self):
        self.start_ok('2026-10-05-a-small-task', 'build', now=EARLIER)
        self.add_ok('2026-10-05-a-small-task', 'build', warning=False)
        row = self.lines()[0]
        self.assertEqual((row['feature'], row['started']), ('2026-10-05-a-small-task', '2026-10-04 09:30'))

    def test_a_start_for_another_stage_or_another_key_is_not_read(self):
        self.start_ok('workflow-build', 'review')
        self.start_ok('other-feature', 'build')
        self.add_ok('workflow-build', 'build')
        self.assertNotIn('started', self.lines()[0])

    def test_add_consumes_the_record_so_a_second_add_warns_and_the_others_survive(self):
        self.start_ok('workflow-build', 'build', now=EARLIER)
        self.start_ok('other-feature', 'build', now=EARLIER.replace(hour=10))
        self.add_ok('workflow-build', 'build', warning=False)
        self.add_ok('workflow-build', 'build')
        self.add_ok('other-feature', 'build', warning=False)
        rows = self.lines()
        self.assertEqual([row.get('started') for row in rows], ['2026-10-04 09:30', None, '2026-10-04 10:30'])

    def test_a_second_start_for_the_same_key_and_stage_replaces_the_first(self):
        self.start_ok(now=EARLIER)
        self.start_ok(now=EARLIER.replace(hour=11))
        self.add_ok(warning=False)
        self.assertEqual(self.lines()[0]['started'], '2026-10-04 11:30')
        self.add_ok()
        self.assertNotIn('started', self.lines()[1])

    def run_start_failing(self, error, platform):
        """`worklog.run_start` with the data-folder write raising `error` and `sys.platform` as `platform`;
        returns (exit code, stdout lines)."""
        args = argparse.Namespace(home=str(self.home), data=str(self.data), key='workflow-build', stage='build',
                                  ticket=None, host=None, session=None, now=EARLIER)
        out = io.StringIO()
        with mock.patch('anomaly_loop.worklog.files.append_line', side_effect=error), \
                mock.patch('sys.platform', platform), contextlib.redirect_stdout(out):
            code = worklog.run_start(args, {})
        return code, out.getvalue().splitlines()

    def test_a_denied_data_write_on_posix_prints_the_not_recorded_line_then_asking_and_addenda_and_exits_0(self):
        """AC-3, AC-5 (D-23): errno 1, 13 and 30 (EPERM, EACCES, EROFS)."""
        addenda.append_line(addenda.addendum_path(self.home, 'build'), 'Run the unit tests first.', 'slow-run',
                            '0a1b2c3d')
        write_experiment_anomaly(self.home, 'slow-run')
        for number in (1, 13, 30):
            with self.subTest(errno=number):
                code, out = self.run_start_failing(OSError(number, 'denied'), 'linux')
                self.assertEqual(code, 0)
                self.assertEqual(out[:3], ['start: workflow-build build not recorded (data folder is read-only); '
                                           'this row gets no start time', self.ASKING,
                                           'session name: workflow-build · build'])
                self.assertTrue(any('Run the unit tests first.' in line for line in out[3:]), out)

    def test_a_denied_data_write_on_win32_raises_on_to_the_caller(self):
        """AC-5 (D-35): Windows has no sandbox, so errno 13 there is a real error."""
        with self.assertRaises(OSError):
            self.run_start_failing(OSError(13, 'denied'), 'win32')

    def test_another_oserror_raises_on_to_the_caller(self):
        """AC-5: errno 5 (EIO) is not a denied write."""
        with self.assertRaises(OSError):
            self.run_start_failing(OSError(5, 'io error'), 'linux')

    def start_file(self):
        return self.data / 'worklog-starts.jsonl'

    def start_rows(self):
        return [json.loads(line) for line in self.start_file().read_bytes().decode('utf-8').splitlines()]

    def test_the_start_file_is_append_only_add_writes_a_consumed_marker_after_the_start(self):
        self.start_ok('workflow-build', 'build', now=EARLIER)
        before = self.start_file().read_bytes()
        self.add_ok('workflow-build', 'build', warning=False)
        self.assertTrue(self.start_file().read_bytes().startswith(before))
        self.assertEqual(self.start_rows(), [
            dict(feature='workflow-build', stage='build', started='2026-10-04 09:30'),
            dict(feature='workflow-build', stage='build', consumed=ENDED)])

    def test_the_consumed_marker_is_written_before_the_home_line_so_a_failed_home_write_never_duplicates(self):
        """A failed home write loses the start (the marker is already there); the retry writes the line
        without `started` and warns. The durable file never gets the line twice."""
        self.start_ok()
        self.home.mkdir()
        self.path.mkdir()   # a folder where the file goes: the home append fails
        code, out, err = self.add()
        self.assertEqual(code, 2, (out, err))
        self.assertEqual([('consumed' in row) for row in self.start_rows()], [False, True])
        self.path.rmdir()
        self.add_ok(warning=True)
        self.assertEqual(len(self.lines()), 1)
        self.assertNotIn('started', self.lines()[0])

    def test_a_failed_marker_write_writes_no_home_line_and_keeps_the_start(self):
        self.start_ok()
        os.chmod(self.start_file(), 0o444)
        self.addCleanup(os.chmod, self.start_file(), 0o644)
        if os.access(self.start_file(), os.W_OK):
            self.skipTest('this system lets the start file be written although it is read-only')
        code, out, err = self.add()
        self.assertEqual(code, 2, (out, err))
        self.assertFalse(self.path.exists())
        os.chmod(self.start_file(), 0o644)
        self.add_ok(warning=False)
        self.assertEqual(self.lines()[0]['started'], '2026-10-04 09:30')

    def test_a_line_in_the_start_file_that_is_not_json_is_kept(self):
        self.data.mkdir()
        self.start_file().write_bytes(b'not json\n')
        self.start_ok()
        self.add_ok(warning=False)
        self.assertTrue(self.start_file().read_bytes().startswith(b'not json\n'))

    def test_a_start_after_a_consumed_marker_is_read_by_the_next_add(self):
        self.start_ok(now=EARLIER)
        self.add_ok(warning=False)
        self.start_ok(now=EARLIER.replace(hour=11))
        self.add_ok(warning=False)
        self.assertEqual([row['started'] for row in self.lines()], ['2026-10-04 09:30', '2026-10-04 11:30'])

    def test_a_start_with_a_ticket_is_read_only_by_an_add_with_the_same_ticket(self):
        self.start_ok(extra=('--ticket', '07'))
        self.add_ok(warning=True)
        self.add_ok(extra=('--ticket', '08'), warning=True)
        self.assertFalse(any('started' in row for row in self.lines()))
        self.add_ok(extra=('--ticket', '07'), warning=False)
        self.assertEqual(self.lines()[-1]['started'], '2026-10-04 09:30')

    def test_a_start_without_a_ticket_is_read_only_by_an_add_without_one(self):
        self.start_ok()
        self.add_ok(extra=('--ticket', '07'), warning=True)
        self.add_ok(warning=False)
        self.assertEqual(self.lines()[-1]['started'], '2026-10-04 09:30')

    def test_parallel_tickets_of_one_feature_each_read_their_own_start(self):
        self.start_ok(now=EARLIER, extra=('--ticket', '07'))
        self.start_ok(now=EARLIER.replace(hour=10), extra=('--ticket', '08'))
        self.add_ok(extra=('--ticket', '08'), warning=False)
        self.add_ok(extra=('--ticket', '07'), warning=False)
        self.assertEqual([(row['ticket'], row['started']) for row in self.lines()],
                         [('08', '2026-10-04 10:30'), ('07', '2026-10-04 09:30')])
        self.assertEqual([row.get('ticket') for row in self.start_rows()], ['07', '08', '08', '07'])

    def test_a_ticket_on_start_is_checked_like_add_and_only_for_build_and_review(self):
        for value in ('7', '007', 'ab', '07\n08', '', '٠٧'):
            with self.subTest(value=value):
                assert_cli_error(self, self.start(extra=('--ticket', value)), 'ticket')
        assert_cli_error(self, self.start(stage='ship', extra=('--ticket', '07')), 'ticket', 'build', 'review')
        self.assertFalse(self.data.exists())

    def test_a_refused_add_keeps_the_start_record(self):
        self.start_ok()
        assert_cli_error(self, self.add(extra=('--docs', str(self.root / 'no-such-folder'))), 'docs')
        self.add_ok(warning=False)
        self.assertEqual(self.lines()[0]['started'], '2026-10-04 09:30')

    def test_the_model_passes_no_time(self):
        for flag in ('--started', '--ended'):
            with self.subTest(flag=flag):
                assert_cli_error(self, self.add(extra=(flag, '2026-10-04 08:00')), flag.lstrip('-'))
        assert_cli_error(self, run_cli('worklog', 'start', 'a', 'build', '--at', '08:00', '--home', str(self.home),
                                       '--data', str(self.data)), '--at')
        self.assertFalse(self.path.exists())

    def test_start_uses_os_cache_by_default_and_refuses_data_inside_home(self):
        cache_root = self.root / 'cache'
        environ = {'LOCALAPPDATA': str(cache_root), 'XDG_CACHE_HOME': str(cache_root)}
        expected_data = cache_root / 'anomaly' / 'data' if sys.platform == 'win32' else cache_root / 'anomaly'
        code, out, err = run_cli('worklog', 'start', 'a', 'build', '--home', str(self.home),
                                 environ=environ, now=EARLIER)
        self.assertEqual((code, err), (0, ''), out)
        self.assertTrue((expected_data / 'worklog-starts.jsonl').is_file())
        assert_cli_error(self, run_cli('worklog', 'start', 'a', 'build', '--home', str(self.home),
                                       '--data', str(self.home / 'data')), 'home')
        self.assertFalse(self.home.exists())
        code, out, err = run_cli('worklog', 'add', '--feature', 'a', '--stage', 'build', '--session', SID,
                                 '--home', str(self.home), environ=environ, now=NOW)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines()[0]['started'], '2026-10-04 09:30')

    def test_start_needs_a_key_and_a_stage(self):
        assert_cli_error(self, run_cli('worklog', 'start', '--home', str(self.home), '--data', str(self.data)))
        assert_cli_error(self, run_cli('worklog', 'start', 'a', '--home', str(self.home), '--data', str(self.data)))

    def test_key_and_stage_are_single_tokens_like_add_requires(self):
        bad = ('two words', 'line\nbreak', 'a · b', 'x' * 81, '', 'a/b', '.hidden')
        for position, name in ((0, 'key'), (1, 'stage')):
            for value in bad:
                with self.subTest(name=name, value=value):
                    args = ['workflow-build', 'build']
                    args[position] = value
                    assert_cli_error(self, self.start(*args), name)
        self.assertFalse(self.data.exists())


class DocsTest(WorklogCase):
    """AC-91: `--docs <folder>` adds `doc_bytes`, summed in Python over every `.md` file below the folder."""

    def setUp(self):
        super().setUp()
        self.docs = self.root / 'docs'

    def put(self, name, data):
        path = self.docs / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def doc_bytes(self):
        self.add_ok(extra=('--docs', str(self.docs)))
        return self.lines()[-1]['doc_bytes']

    def test_the_total_covers_md_files_in_the_folder_and_every_sub_folder(self):
        self.put('spec.md', b'x' * 100)
        self.put('issues/01-a.md', b'y' * 20)
        self.put('issues/deeper/02-b.md', b'z' * 3)
        self.assertEqual(self.doc_bytes(), 123)

    def test_other_files_and_folders_named_like_md_are_not_counted(self):
        self.put('spec.md', b'x' * 10)
        self.put('notes.txt', b'y' * 500)
        self.put('seams.md.bak', b'y' * 500)
        self.put('data.json', b'y' * 500)
        (self.docs / 'folder.md').mkdir()
        self.assertEqual(self.doc_bytes(), 10)

    def test_a_symbolic_link_to_a_md_file_is_not_counted(self):
        target = self.root / 'outside.md'
        target.write_bytes(b'y' * 500)
        self.put('spec.md', b'x' * 10)
        try:
            os.symlink(target, self.docs / 'linked.md')
        except (OSError, NotImplementedError):
            self.skipTest('this system does not allow a symbolic link here')
        self.assertEqual(self.doc_bytes(), 10)

    def test_bytes_not_characters_and_line_endings_as_stored(self):
        self.put('a.md', 'é\r\n'.encode('utf-8'))
        self.assertEqual(self.doc_bytes(), 4)

    def test_an_empty_folder_counts_0(self):
        self.docs.mkdir()
        self.assertEqual(self.doc_bytes(), 0)

    def test_without_docs_the_line_has_no_doc_bytes(self):
        self.add_ok()
        self.assertNotIn('doc_bytes', self.lines()[0])

    def test_a_folder_that_does_not_exist_or_is_a_file_is_refused_and_nothing_is_written(self):
        self.put('a.md', b'x')
        for value in (self.root / 'missing', self.docs / 'a.md'):
            with self.subTest(value=value):
                assert_cli_error(self, self.add(extra=('--docs', str(value))), 'docs')
        self.assertFalse(self.home.exists())


class ReviewFieldsTest(WorklogCase):
    """AC-93: on stage review, `--ticket <NN>` and `--mode <mode>` (the modes of AC-45) go on the line."""

    def review(self, *extra, stage='review'):
        return self.add(stage=stage, extra=extra)

    def test_both_fields_go_on_the_line_after_ended(self):
        code, out, err = self.review('--ticket', '07', '--mode', 'delta')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines()[0], dict(feature='workflow-build', stage='review', session=SID, date=TODAY,
                                               ended=ENDED, ticket='07', mode='delta'))

    def test_each_field_is_optional_on_its_own(self):
        self.review('--ticket', '07')
        self.review('--mode', 'cumulative')
        self.review()
        rows = self.lines()
        self.assertEqual([(row.get('ticket'), row.get('mode')) for row in rows],
                         [('07', None), (None, 'cumulative'), (None, None)])

    def test_every_mode_of_ac_45_is_accepted(self):
        for mode in ('ticket', 'delta', 'cumulative', 'combined', 'rules'):
            with self.subTest(mode=mode):
                code, out, err = self.review('--mode', mode)
                self.assertEqual(code, 0, err)
        self.assertEqual([row['mode'] for row in self.lines()],
                         ['ticket', 'delta', 'cumulative', 'combined', 'rules'])

    def test_the_plan_gate_modes_spec_and_tickets_are_accepted_on_a_review_line(self):
        """Workflow-plan ticket 07, AC-14: the review skill's plan-gate modes go on the work-unit line."""
        for mode in ('spec', 'tickets'):
            with self.subTest(mode=mode):
                code, out, err = self.review('--mode', mode)
                self.assertEqual((code, err), (0, ''), out)
        self.assertEqual([row['mode'] for row in self.lines()], ['spec', 'tickets'])

    def test_a_mode_outside_the_list_is_refused_and_nothing_is_written(self):
        for mode in ('full', 'Delta', '', 'delta\ncumulative'):
            with self.subTest(mode=mode):
                assert_cli_error(self, self.review('--mode', mode), 'mode')
        self.assertFalse(self.home.exists())

    def test_a_ticket_that_is_not_two_digits_is_refused_and_nothing_is_written(self):
        for value in ('7', '007', 'ab', '0x', '07\n08', '', '-1', '٠٧'):
            with self.subTest(value=value):
                assert_cli_error(self, self.review('--ticket', value), 'worklog: --ticket')   # the text start gives
        self.assertFalse(self.home.exists())

    def test_the_mode_is_for_review_only_and_the_ticket_for_build_and_review(self):
        assert_cli_error(self, self.review('--mode', 'delta', stage='build'), 'mode', 'review')
        assert_cli_error(self, self.review('--ticket', '07', stage='ship'), 'ticket', 'build', 'review')
        self.assertFalse(self.home.exists())
        code, out, err = self.review('--ticket', '07', stage='build')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines()[0]['ticket'], '07')

    def test_a_review_round_can_carry_a_start_and_docs_too(self):
        self.start_ok('workflow-build', 'review', now=EARLIER, extra=('--ticket', '03'))
        self.docs = self.root / 'docs'
        self.docs.mkdir()
        (self.docs / 'a.md').write_bytes(b'12345')
        code, out, err = self.review('--ticket', '03', '--mode', 'ticket', '--docs', str(self.docs))
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines()[0], dict(feature='workflow-build', stage='review', session=SID, date=TODAY,
                                               started='2026-10-04 09:30', ended=ENDED, doc_bytes=5,
                                               ticket='03', mode='ticket'))


class AdditiveTest(WorklogCase):
    """AC-95: the new fields only add; an old line stays as it was and is never renamed."""

    OLD = '{"feature":"old-feature","stage":"build","session":"s0","date":"2026-09-01"}\n'

    def test_an_old_four_key_line_stays_byte_for_byte_before_the_new_one(self):
        self.home.mkdir()
        self.path.write_bytes(self.OLD.encode('utf-8'))
        self.add_ok()
        data = self.path.read_bytes().decode('utf-8')
        self.assertTrue(data.startswith(self.OLD))
        self.assertEqual(len(self.lines()), 2)


def number_in(text, number):
    """True when `number` stands alone in `text` (thousands commas and a trailing .0 allowed)."""
    plain = re.sub(r'(?<=\d),(?=\d{3}\b)', '', text)
    return re.search(rf'(?<![\d.]){number}(?:\.0+)?(?![\d.])', plain) is not None


class ReportCase(WorklogCase):
    """Shared fixture for `unit_report.read_report` / `unit_report.cost_line` (used by `conduct next`, `progress`, and
    `digest`).

    The fixture unit `track-f` has three merged tickets (a `build` line each: 01, 02, 03), a ticket that was only
    reviewed (04, so not merged), five sessions and three lines without a start. Session values: alpha 900,
    bravo 600, charlie 1200, echo 300 weighted tokens; delta has no metrics row. Build minutes: ticket 01 30,
    ticket 02 60, ticket 03 30 (the lines without a start add none), so 120 in all.
    """
    DAY = '2026-10-01'
    UNIT = 'track-f'
    WEIGHTED = {'sess-alpha': 900.0, 'sess-bravo': 600.0, 'sess-charlie': 1200.0, 'sess-echo': 300.0}

    def line(self, stage, session, ended, started=None, ticket=None, mode=None, doc_bytes=None, feature=None):
        """A work-unit line as `worklog add` writes it; `started` and `ended` are clock times of DAY."""
        row = {'feature': feature or self.UNIT, 'stage': stage, 'session': session, 'date': self.DAY}
        if started is not None:
            row['started'] = f'{self.DAY} {started}'
        row['ended'] = f'{self.DAY} {ended}'
        for key, value in (('doc_bytes', doc_bytes), ('ticket', ticket), ('mode', mode)):
            if value is not None:
                row[key] = value
        return row

    def unit_lines(self):
        return [
            self.line('build', 'sess-alpha', '10:40', started='10:10', ticket='01'),
            self.line('build', 'sess-alpha', '12:05', started='11:05', ticket='02'),
            self.line('review', 'sess-alpha', '12:16', started='12:06', ticket='01', mode='ticket'),
            self.line('build', 'sess-bravo', '15:40', started='15:10', ticket='03'),
            self.line('build', 'sess-charlie', '14:01', ticket='01'),
            self.line('build', 'sess-charlie', '14:06', ticket='03'),
            self.line('review', 'sess-charlie', '14:27', started='14:07', ticket='01', mode='delta', doc_bytes=4096),
            self.line('review', 'sess-delta', '16:12', started='16:02', ticket='04', mode='ticket'),
            self.line('build', 'sess-echo', '17:03', ticket='02'),
            self.line('build', 'sess-zulu', '09:30', started='09:00', ticket='01', feature='other-unit'),
        ]

    def write_files(self, lines=None, weighted=None):
        lines = self.unit_lines() if lines is None else lines
        weighted = self.WEIGHTED if weighted is None else weighted
        write_text(self.path, ''.join(json.dumps(row, separators=(',', ':')) + '\n' for row in lines))
        rows = [metrics_row(session, self.DAY, weighted=value) for session, value in weighted.items()]
        write_metrics_rows(self.home, rows + [metrics_row('sess-zulu', self.DAY, weighted=7777.0)])

    def read_unit(self, unit=None):
        return unit_report.read_report(self.home, unit or self.UNIT)


class ReportTest(ReportCase):
    def test_read_report_joins_the_unit_by_session_and_builds_one_cost_line(self):
        """Each session counts once however many lines it holds; merged tickets come from build lines only."""
        self.write_files()
        report = self.read_unit()
        self.assertEqual((report.unit, report.merged, len(report.held)), (self.UNIT, 3, 5))
        self.assertEqual(report.build_minutes, 120)
        self.assertEqual(report.spans.count(None), 3)
        cost = unit_report.cost_line(report)
        # 3000 in all (900 + 600 + 1200 + 300), 1000 per merged ticket, 120 minutes in all, 40 per ticket
        for number in (3000, 1000, 40):
            self.assertTrue(number_in(cost, number), (number, cost))
        self.assertNotIn('7777', cost)

    def test_a_session_without_a_metrics_row_is_left_out_of_the_sums_and_counted_as_unmeasured(self):
        self.write_files(weighted={key: value for key, value in self.WEIGHTED.items() if key != 'sess-echo'})
        report = self.read_unit()
        self.assertEqual(len(report.unmeasured), 2)
        cost = unit_report.cost_line(report)
        self.assertTrue(number_in(cost, 2700) and number_in(cost, 900), cost)

    def test_a_unit_with_no_lines_raises_no_unit_lines_naming_the_units_that_exist(self):
        self.write_files()
        with self.assertRaises(unit_report.NoUnitLines) as caught:
            self.read_unit('no-such-unit')
        self.assertIn(self.UNIT, str(caught.exception))
        self.assertIn('other-unit', str(caught.exception))

    def test_a_unit_with_no_merged_ticket_has_no_per_ticket_numbers_on_its_cost_line(self):
        self.write_files(self.unit_lines() + [
            self.line('interview', 'sess-alpha', '08:20', started='08:00', feature='review-only'),
            self.line('review', 'sess-alpha', '08:50', started='08:30', ticket='04', mode='ticket',
                      feature='review-only')])
        cost = unit_report.cost_line(self.read_unit('review-only'))
        self.assertIsNone(re.search(r'\bper\b.*ticket', cost, re.I))

    def test_a_build_line_without_a_ticket_is_the_one_merged_ticket_of_an_ad_hoc_unit(self):
        unit = 'a-small-task'
        self.write_files([
            self.line('build', 'sess-kilo', '09:52', started='09:05', feature=unit),
            self.line('review', 'sess-lima', '10:13', started='09:53', mode='ticket', feature=unit)],
            weighted={'sess-kilo': 1234.0, 'sess-lima': 800.0})
        report = self.read_unit(unit)
        self.assertTrue(report.adhoc)
        self.assertEqual((report.merged, len(report.held), report.build_minutes), (1, 2, 47))
        cost = unit_report.cost_line(report)
        self.assertEqual(cost.count('per merged ticket'), 4, cost)   # tokens, minutes, dollars, elapsed
        self.assertTrue(number_in(cost, 2034) and number_in(cost, 47), cost)


class ElapsedAndDollarsTest(ReportCase):
    """AC-9 to AC-12: the unit `span-unit` has four merged tickets (01 to 04), one build line each:
    01 09:00-10:00, 02 09:30-10:30 (overlaps 01), 03 10:50-11:20 (a 20 minute gap, kept), 04 13:20-14:00 (a 120
    minute gap with no build line open, taken out). Elapsed: 09:00 to 14:00 is 300, minus 120 is 180, so 45 per
    merged ticket; the summed build minutes are 190, so 47.5 per merged ticket. Sessions a, b, c, d hold one
    build line each; their list prices are 4.0, 3.0, 2.0 and 1.0 dollars (2.5 per merged ticket)."""
    SPAN = 'span-unit'
    PRICES = {'sess-a': 4.0, 'sess-b': 3.0, 'sess-c': 2.0, 'sess-d': 1.0}
    EXISTING = ('cost: weighted tokens 4,000, weighted tokens per merged ticket 1,000, '
                'minutes per merged ticket 47.5')

    def span_lines(self, extra=()):
        return [self.line('build', 'sess-a', '10:00', started='09:00', ticket='01', feature=self.SPAN),
                self.line('build', 'sess-b', '10:30', started='09:30', ticket='02', feature=self.SPAN),
                self.line('build', 'sess-c', '11:20', started='10:50', ticket='03', feature=self.SPAN),
                self.line('build', 'sess-d', '14:00', started='13:20', ticket='04', feature=self.SPAN),
                *extra]

    def write_span(self, lines, unpriced=(), unpriced_calls=(), unmeasured=()):
        """Sessions in `unpriced` have no cost_usd; those in `unpriced_calls` have one with a call on a model with no
        price row; those in `unmeasured` have no metrics row."""
        write_text(self.path, ''.join(json.dumps(row, separators=(',', ':')) + '\n' for row in lines))
        write_metrics_rows(self.home, [
            metrics_row(session, self.DAY, weighted=1000.0,
                        **({} if session in unpriced else {'cost_usd': {
                            'total': price, 'unpriced_calls_by_model': {'claude-opus-4-8': 1} if session in
                            unpriced_calls else {}}}))
            for session, price in self.PRICES.items() if session not in unmeasured])

    def test_elapsed_minutes_run_from_the_first_start_to_the_last_end_minus_the_gaps_over_30_minutes(self):
        """AC-9: 45 per merged ticket, not the 47.5 of the summed build minutes, which stay on the line."""
        self.write_span(self.span_lines())
        cost = unit_report.cost_line(self.read_unit(self.SPAN))
        self.assertTrue(value_in(cost, '45'), cost)
        self.assertTrue(value_in(cost, '47.5'), cost)

    def test_a_build_line_without_a_start_is_left_out_of_the_elapsed_span(self):
        """AC-10: a late line of ticket 01 with no start, ended 14:10 (10 minutes after the last real end),
        would make the span 310 minus 120 and the elapsed 47.5 if it counted."""
        self.write_span(self.span_lines([self.line('build', 'sess-a', '14:10', ticket='01', feature=self.SPAN)]))
        cost = unit_report.cost_line(self.read_unit(self.SPAN))
        self.assertTrue(value_in(cost, '45'), cost)

    def test_the_cost_line_adds_dollars_and_elapsed_minutes_per_merged_ticket_after_its_existing_parts(self):
        """AC-11"""
        self.write_span(self.span_lines())
        cost = unit_report.cost_line(self.read_unit(self.SPAN))
        self.assertTrue(cost.startswith(self.EXISTING), cost)
        added = cost[len(self.EXISTING):]
        self.assertTrue(value_in(added, '2.5'), cost)
        self.assertTrue(value_in(added, '45'), cost)

    def test_dollars_sum_only_the_priced_sessions_and_the_cost_line_names_the_sessions_without_a_price(self):
        """AC-12, AC-13 amended: b has no cost_usd and d a call with no price row, so a and c give 6.0 dollars, 1.5
        per merged ticket; with all four unpriced the dollars are none. A session with no metrics row (a) is
        without a price too, and the note counts every session of the unit: c and d give 0.75."""
        cases = {((), (), ()): '2.50',
                 (('sess-b',), ('sess-d',), ()): '1.50 (2 of 4 sessions without a price)',
                 (tuple(self.PRICES), (), ()): 'none (4 of 4 sessions without a price)',
                 (('sess-b',), (), ('sess-a',)): '0.75 (2 of 4 sessions without a price)'}
        for (unpriced, unpriced_calls, unmeasured), dollars in cases.items():
            with self.subTest(dollars=dollars):
                self.write_span(self.span_lines(), unpriced=unpriced, unpriced_calls=unpriced_calls,
                                unmeasured=unmeasured)
                cost = unit_report.cost_line(self.read_unit(self.SPAN))
                self.assertTrue(cost.endswith(f', list-price dollars per merged ticket {dollars}, '
                                              'elapsed minutes per merged ticket 45.0'), cost)


class CommitTest(WorklogCase):
    def setUp(self):
        super().setUp()
        self.repo = GitFixture(self.root / 'repo')
        self.home = self.repo.root / 'anomaly-home'
        self.repo.write('README.md', 'x\n')
        self.repo.write('anomaly-home/anomalies/older.md', 'an older anomaly\n')
        self.repo.commit(['README.md', 'anomaly-home/anomalies/older.md'], 'chore: start', NOW.date())

    def last_commit_files(self):
        return sorted(self.repo.git('show', '--name-only', '--format=', 'HEAD').split())

    def test_only_the_work_units_file_is_committed_and_foreign_edits_stay_out(self):
        self.repo.write('README.md', 'edited elsewhere\n')
        self.repo.write('anomaly-home/anomalies/older.md', 'edited in home\n')
        self.repo.write('anomaly-home/ideas/unrelated.md', 'draft\n')
        before = self.repo.git('rev-parse', 'HEAD').strip()
        out = self.add_ok('workflow-build', 'build')
        self.assertNotEqual(self.repo.git('rev-parse', 'HEAD').strip(), before)
        self.assertEqual(self.last_commit_files(), ['anomaly-home/work-units.jsonl'])
        self.assertEqual(sorted(self.repo.status()),
                         [' M README.md', ' M anomaly-home/anomalies/older.md', '?? anomaly-home/ideas/unrelated.md'])
        self.assertEqual(self.repo.git('log', '-1', '--format=%s').strip(),
                         'chore(anomaly): log work unit workflow-build build')
        commit = [line for line in out if line.startswith('commit: ')]
        self.assertEqual(len(commit), 1, out)
        self.assertEqual(commit[0], f'commit: {self.repo.git("rev-parse", "HEAD").strip()[:7]}')

    def test_start_commits_nothing_and_the_start_record_stays_out_of_home(self):
        before = self.repo.git('rev-parse', 'HEAD').strip()
        out = self.start_ok('workflow-build', 'build')
        self.assertEqual(self.repo.git('rev-parse', 'HEAD').strip(), before)
        self.assertEqual(self.repo.status(), [])
        self.assertFalse([line for line in out if line.startswith('commit')], out)

    def test_each_run_is_its_own_commit_of_the_same_path(self):
        self.add_ok('workflow-build', 'build')
        self.add_ok('workflow-build', 'review')
        self.assertEqual(self.repo.git('rev-list', '--count', 'HEAD').strip(), '3')
        self.assertEqual(self.last_commit_files(), ['anomaly-home/work-units.jsonl'])
        self.assertEqual(self.repo.status(), [])

    def test_a_home_outside_git_says_so_and_still_writes(self):
        self.home = self.root / 'plain-home'
        out = self.add_ok()
        self.assertIn('commit: none, home is not in a git repository', out)
        self.assertEqual(len(self.lines()), 1)

    def test_a_failing_commit_keeps_the_line_and_reports_one_line(self):
        hook = self.repo.root / '.git' / 'hooks' / 'pre-commit'
        hook.write_bytes(b'#!/bin/sh\nexit 1\n')
        hook.chmod(0o755)
        out = self.add_ok()
        self.assertEqual(len(self.lines()), 1)
        failed = [line for line in out if line.startswith('commit: failed')]
        self.assertEqual(len(failed), 1, out)


class SessionFallbackTest(WorklogCase):
    """AC-7, D-6: session fallback precedence on `worklog add` and fallback `session:` token on `worklog start`."""

    def test_worklog_add_falls_back_to_session_env_vars_when_omitted_or_unfilled(self):
        cases = (
            ('anomaly_env', (), {'ANOMALY_SESSION_ID': 'sess-anomaly', 'ANTIGRAVITY_CONVERSATION_ID': 'sess-ag',
                                 'CLAUDE_SESSION_ID': 'sess-claude'}, 'sess-anomaly'),
            ('antigravity_env', (), {'ANTIGRAVITY_CONVERSATION_ID': 'sess-ag', 'CLAUDE_SESSION_ID': 'sess-claude'},
             'sess-ag'),
            ('claude_env', (), {'CLAUDE_SESSION_ID': 'sess-claude'}, 'sess-claude'),
            ('unfilled_placeholder', ('--session', '${CLAUDE_SESSION_ID}'), {'ANTIGRAVITY_CONVERSATION_ID': 'sess-ag'},
             'sess-ag'),
        )
        for name, extra, environ, expected in cases:
            with self.subTest(case=name):
                code, out, err = run_cli('worklog', 'add', '--feature', 'feat-a', '--stage', 'build', *extra,
                                         '--home', str(self.home), '--data', str(self.data), environ=environ, now=NOW)
                self.assertEqual((code, err), (0, ''), out)
                self.assertEqual(self.lines()[-1]['session'], expected)

    def test_worklog_add_errors_cleanly_when_session_is_missing_or_unfilled_with_no_env(self):
        for case, extra in (('omitted', ()), ('unfilled', ('--session', '${CLAUDE_SESSION_ID}'))):
            with self.subTest(case=case):
                result = run_cli('worklog', 'add', '--feature', 'feat-a', '--stage', 'build', *extra,
                                 '--home', str(self.home), '--data', str(self.data), environ={})
                assert_cli_error(self, result, 'session')
        self.assertFalse(self.home.exists())

    def test_worklog_start_prints_fallback_session_token_only_when_no_session_env_is_set(self):
        code, out, err = run_cli('worklog', 'start', 'feat-a', 'build', '--home', str(self.home),
                                 '--data', str(self.data), environ={}, now=EARLIER)
        self.assertEqual((code, err), (0, ''), out)
        session_lines = [line for line in out.splitlines() if line.startswith('session: ')]
        self.assertEqual(len(session_lines), 1, out)
        token = session_lines[0].removeprefix('session: ')
        self.assertTrue(token)
        privacy.check_file_token('worklog', 'session', token)

        for env_key in ('ANOMALY_SESSION_ID', 'ANTIGRAVITY_CONVERSATION_ID', 'CLAUDE_SESSION_ID',
                        'CLAUDE_CODE_SESSION_ID'):
            with self.subTest(env_key=env_key):
                code, out, err = run_cli('worklog', 'start', 'feat-a', 'build', '--home', str(self.home),
                                         '--data', str(self.data), environ={env_key: SID}, now=EARLIER)
                self.assertEqual((code, err), (0, ''), out)
                self.assertFalse([line for line in out.splitlines() if line.startswith('session:')], out)

        for case, value, expected in (('given', SID, 0), ('empty', '', 1), ('unfilled', '${CLAUDE_SESSION_ID}', 1)):
            with self.subTest(option=case):
                code, out, err = run_cli('worklog', 'start', 'feat-a', 'build', '--session', value,
                                         '--home', str(self.home), '--data', str(self.data), environ={}, now=EARLIER)
                self.assertEqual((code, err), (0, ''), out)
                self.assertEqual(len([line for line in out.splitlines() if line.startswith('session: ')]), expected, out)

    def test_worklog_start_refuses_a_session_that_is_not_one_word_before_it_records_the_start(self):
        for value in ('two words', 'sess\nnext', '../other'):
            with self.subTest(value=value):
                result = run_cli('worklog', 'start', 'feat-a', 'build', '--session', value,
                                 '--home', str(self.home), '--data', str(self.data), environ={}, now=EARLIER)
                assert_cli_error(self, result, 'session')
                self.assertNotIn('unrecognized', result[2])
                self.assertEqual(result[1], '')
                self.assertFalse(self.data.exists())


class ReviewStartNotesTest(WorklogCase):
    """Ticket 08 (Amended 2026-12-01 approved decision): `worklog start <key> review` prints Claude's
    `SubagentHandback` host note on `--host claude` (`START_NOTES_BY_STAGE['review']`) and omits it on other hosts."""

    def test_worklog_start_review_prints_claude_subagent_handback_note_only_on_claude(self):
        from anomaly_loop.hosts.claude import hooks

        with self.subTest('START_NOTES_BY_STAGE maps review to BUILD_START_NOTES'):
            self.assertEqual(hooks.START_NOTES_BY_STAGE.get('review'), hooks.BUILD_START_NOTES)

        with self.subTest(host='claude'):
            claude_out = '\n'.join(self.start_ok('workflow-build', 'review', extra=('--host', 'claude')))
            self.assertIn('SubagentHandback', claude_out)

        for host in ('antigravity', 'generic'):
            with self.subTest(host=host):
                lines = self.start_ok('workflow-build', 'review', extra=('--host', host))
                self.assertEqual(len(lines), 4, lines)
                joined = '\n'.join(lines)
                self.assertNotIn('SubagentHandback', joined)
                self.assertNotIn('waiting:', joined)


class ReportHostIsolationTest(ReportCase):
    """Fix 1: `read_report` drops invalid-host rows and isolates `session_id` across hosts; callers pass active host."""

    def test_invalid_host_rows_are_always_dropped_by_read_report(self):
        lines = [self.line('build', 'sess-alpha', '10:40', started='10:10', ticket='01')]
        write_text(self.path, ''.join(json.dumps(row, separators=(',', ':')) + '\n' for row in lines))
        valid = metrics_row('sess-alpha', self.DAY, weighted=500.0, cost_usd={'total': 2.0})
        bad_blank = {**valid, 'host': '', 'weighted': 9000.0, 'cost_usd': {'total': 90.0}}
        bad_spaces = {**valid, 'host': '   ', 'weighted': 9000.0}
        bad_type = {**valid, 'host': 123, 'weighted': 9000.0}
        bad_none = {**valid, 'host': None, 'weighted': 9000.0}

        # Invalid-host rows placed after valid row must never overwrite or load when host=None or host='claude'.
        write_metrics_rows(self.home, [valid, bad_blank, bad_spaces, bad_type, bad_none])
        for host in (None, 'claude'):
            with self.subTest(host=host):
                report = unit_report.read_report(self.home, self.UNIT, host=host)
                self.assertEqual(report.weighted, 500.0)
                self.assertEqual(report.dollars, 2.0)
                self.assertEqual(report.unmeasured, [])

        # If only invalid-host rows exist for the session, it counts as unmeasured even when host=None.
        write_metrics_rows(self.home, [bad_blank, bad_spaces, bad_type, bad_none])
        report = unit_report.read_report(self.home, self.UNIT, host=None)
        self.assertEqual(report.weighted, 0.0)
        self.assertEqual(report.unmeasured, ['sess-alpha'])

    def test_cross_host_session_id_collision_is_isolated_by_read_report_and_callers(self):
        from anomaly_loop import conduct, progress
        from tests.test_check import slice_ticket

        lines = [self.line('build', 'shared-sess', '10:40', started='10:10', ticket='01')]
        write_text(self.path, ''.join(json.dumps(row, separators=(',', ':')) + '\n' for row in lines))
        claude_row = metrics_row('shared-sess', self.DAY, host='claude', weighted=111.0, cost_usd={'total': 1.0})
        ag_row = metrics_row('shared-sess', self.DAY, host='antigravity', weighted=222.0, cost_usd={'total': 4.0})
        write_metrics_rows(self.home, [claude_row, ag_row])

        self.assertEqual(unit_report.read_report(self.home, self.UNIT, host='claude').weighted, 111.0)
        self.assertEqual(unit_report.read_report(self.home, self.UNIT, host='antigravity').weighted, 222.0)
        codex_report = unit_report.read_report(self.home, self.UNIT, host='codex')
        self.assertEqual(codex_report.weighted, 0.0)
        self.assertEqual(codex_report.unmeasured, ['shared-sess'])

        repo = GitFixture(self.root / 'repo')
        unit_dir = repo.root / '.anomaly' / self.UNIT
        write_text(unit_dir / 'stories.md', '# Stories\n\n- AC-1: a\n')
        write_text(unit_dir / 'tickets' / '01-alpha.md', slice_ticket('01'))

        # Caller checks: --host, ANOMALY_HOST, live env, and profile.default_host
        cases = (
            ('cli_flag_antigravity', ('--host', 'antigravity'), {}, None, 222.0),
            ('env_anomaly_host', (), {'ANOMALY_HOST': 'antigravity'}, None, 222.0),
            ('live_env_antigravity', (), {'ANTIGRAVITY_AGENT': '1'}, None, 222.0),
            ('profile_default_host', (), {}, 'antigravity', 222.0),
            ('cli_flag_overrides_profile', ('--host', 'claude'), {}, 'antigravity', 111.0),
        )
        for label, extra, environ, default_host, expected in cases:
            with self.subTest(case=label):
                if default_host is None:
                    (self.home / 'profile.md').unlink(missing_ok=True)
                else:
                    write_text(self.home / 'profile.md', f'---\ndefault_host: {default_host}\n---\n')
                code, out, err = run_cli('conduct', 'next', str(unit_dir), '--json', '--home', str(self.home),
                                         *extra, environ=environ)
                self.assertEqual((code, err), (0, ''), out)
                cost_line = next(line for line in json.loads(out)['report'] if line.startswith('cost:'))
                self.assertTrue(value_in(cost_line, str(int(expected))), (label, cost_line))

                code, out, err = run_cli('progress', '--json', '--unit', self.UNIT, '--repo', str(repo.root),
                                         '--home', str(self.home), *extra, environ=environ)
                self.assertEqual((code, err), (0, ''), out)
                self.assertEqual(json.loads(out)['cost']['weighted_tokens'], expected)

        # Direct helper calls honor host/environ too
        (self.home / 'profile.md').unlink(missing_ok=True)
        self.assertEqual(progress.located_report(str(repo.root), self.UNIT, self.home,
                                                 host='antigravity')['cost']['weighted_tokens'], 222.0)
        lines = conduct.wave_lines(unit_dir, self.home, host='antigravity')
        self.assertTrue(value_in(next(line for line in lines if line.startswith('cost:')), '222'))


