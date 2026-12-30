import contextlib
import hashlib
import json
import os
import re
import shutil
import time
import unittest
from datetime import datetime
from unittest import mock

from anomaly_loop import constants, files, raised_label
from anomaly_loop.constants import TICKET_TIME_FORMAT
from anomaly_loop.records import parse_ts
from tests.fixtures import SID, assert_cli_error, metrics_row, run_cli, ts, user, write_metrics_rows, write_text
from tests.test_metrics import Base
from tests.test_raised_reports import handback

KEYS = {'id', 'session', 'date', 'lens', 'severity', 'round', 'state', 'unit', 'ticket', 'outcome', 'cause',
        'file_kind', 'place', 'repeat'}
TEXT_KEYS = ('path', 'line', 'problem', 'fix')


def finding(severity, path, line, problem, fix, state='observed'):
    return f'- [{severity}] {path}:{line} — {problem} — fix: {fix} — {state}'


def fingerprint(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


class Stop(BaseException):
    """A run that ends in the middle of its writes; no handler of the command catches it."""


class RaisedCollectTest(Base):
    def setUp(self):
        super().setUp()
        self.home = self.root / 'home'
        self.repo = self.root / 'repo'
        self.write_profile('finding_text: on')

    def write_profile(self, line):
        self.home.mkdir(exist_ok=True)
        (self.home / 'profile.md').write_text(f'---\n{line}\n---\n', encoding='utf-8', newline='\n')

    def reviewer(self, *reports, name='agent-r1', prompt=None, minute=1):
        self.session([user(ts(0), 'start')])
        calls = [handback(ts(minute, number), f'm{number}', f'call-{number}', report)
                 for number, report in enumerate(reports)]
        meta = {'agentType': 'anomaly:code'}
        if prompt is not None:
            runner = f'run-{name}'
            self.subagent(f'agent-{runner}', [user(ts(0, 30), prompt)], {'agentType': 'general-purpose'})
            meta['parentAgentId'] = runner
        self.subagent(name, calls, meta)

    def ticket_prompt(self, unit, number='04'):
        return f'Ticket: {self.repo}/.anomaly/{unit}/tickets/{number}-work.md'

    def write_unit(self, unit, **lines):
        for name, body in lines.items():
            write_text(self.repo / '.anomaly' / unit / f'{name}.md', '\n'.join(body) + '\n')

    def know_session(self, cwd=None):
        write_metrics_rows(self.home, [metrics_row(SID, '2026-10-01', cwd=str(cwd or self.repo))])

    def work_units(self, *rows):
        files.write_lines(self.home / 'work-units.jsonl', [files.dump(row) for row in rows])

    def local_time(self, clock):
        """The local clock text of `clock` (HH:MM) on the day the transcript stamps of `ts` use, read as UTC."""
        moment = datetime.fromtimestamp(parse_ts(f'2026-10-01T{clock}:00Z'))
        return moment.strftime(TICKET_TIME_FORMAT)

    def stage_row(self, feature, stage, started, ended, ticket='', session=SID):
        return {'feature': feature, 'stage': stage, 'session': session, 'ticket': ticket,
                'started': self.local_time(started), 'ended': self.local_time(ended)}

    def mapping(self):
        return [(row['unit'], row['ticket']) for row in self.rows()]

    def outcomes(self):
        texts = self.texts()
        return {(row['severity'], texts[row['id']]['path']): row['outcome'] for row in self.rows()}

    def text_rows(self):
        path = self.home / 'raised-text.jsonl'
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]

    def texts(self):
        return {row['id']: row for row in self.text_rows()}

    def stored_files(self):
        return [self.bytes_of(self.home / name) for name in ('raised-findings.jsonl', 'raised-text.jsonl')]

    @contextlib.contextmanager
    def stopped_at_the_neutral_write(self):
        """The command run inside stops where it would write `raised-findings.jsonl`."""
        def stop_there(real):
            def call(path, *args, **kwargs):
                if os.path.basename(path) == 'raised-findings.jsonl':
                    raise Stop
                return real(path, *args, **kwargs)
            return call

        with mock.patch.object(files, 'write_text', stop_there(files.write_text)), \
                mock.patch.object(files, 'append_lines', stop_there(files.append_lines)), self.assertRaises(Stop):
            yield

    def collect(self, host='claude'):
        self.projects.mkdir(parents=True, exist_ok=True)
        code, out, err = run_cli('raised', 'collect', '--host', host, '--home', str(self.home),
                                 '--projects', str(self.projects))
        self.assertEqual((code, err), (0, ''))
        return out

    def rows(self):
        path = self.home / 'raised-findings.jsonl'
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]

    def count(self, out, label):
        return int(re.search(rf'{label}\D*(\d+)', out)[1])

    def test_a_host_without_a_transcript_importer_is_skipped_with_one_line_and_nothing_is_written(self):
        self.reviewer(finding('High', 'a.py', 3, 'it breaks', 'repair it'))
        out = self.collect(host='antigravity')
        self.assertEqual(out.strip(), 'raised collect: skipped, host antigravity has no transcript importer')
        self.assertFalse((self.home / 'raised-findings.jsonl').exists())

    def test_a_full_shape_line_is_a_neutral_row_and_a_text_row_with_its_round_and_the_output_holds_counts_only(self):
        self.reviewer('\n'.join([finding('High', 'src/a.py', 3, 'it breaks', 'repair it'),
                                 finding('Low', 'src/b.py', 9, 'a typo', 'fix the typo', 'unverified')]),
                      finding('Medium', 'src/a.py', 5, 'still wrong', 'repair again'))
        out = self.collect()
        rows = self.rows()
        self.assertEqual([set(row) for row in rows], [KEYS] * 3)
        self.assertEqual([row['round'] for row in rows], [1, 1, 2])
        self.assertEqual([(row['severity'], row['state'], row['cause'], row['file_kind']) for row in rows],
                         [('High', 'observed', '', 'source'), ('Low', 'unverified', '', 'source'),
                          ('Medium', 'observed', '', 'source')])
        self.assertEqual([(row['place'], row['repeat']) for row in rows],
                         [(fingerprint(at), fingerprint(f'{at}:{problem}')) for at, problem in
                          (('src/a.py:3', 'it breaks'), ('src/b.py:9', 'a typo'), ('src/a.py:5', 'still wrong'))])
        self.assertEqual(self.text_rows(),
                         [{'id': row['id'], 'path': path, 'line': line, 'problem': problem, 'fix': fix}
                          for row, (path, line, problem, fix) in zip(rows, (
                              ('src/a.py', 3, 'it breaks', 'repair it'), ('src/b.py', 9, 'a typo', 'fix the typo'),
                              ('src/a.py', 5, 'still wrong', 'repair again')))])
        self.assertEqual(rows[0]['session'], SID)
        self.assertEqual({(row['unit'], row['ticket'], row['outcome']) for row in rows}, {('', '', 'unknown')})
        self.assertEqual([self.count(out, label) for label in
                          ('transcripts read', 'rows added', 'unparsed', 'refused', 'pending labels moved')],
                         [1, 3, 0, 0, 0])
        self.assertNotIn('it breaks', out)

    def test_a_second_collect_of_the_same_transcript_gives_the_same_ids_and_adds_no_row(self):
        self.reviewer('\n'.join([finding('High', 'src/a.py', 3, 'it breaks', 'repair it'),
                                 finding('High', 'src/a.py', 4, 'it breaks', 'repair it')]),
                      finding('High', 'src/a.py', 5, 'it breaks', 'repair it'))
        self.collect()
        first = [row['id'] for row in self.rows()]
        self.assertEqual(len(set(first)), 3)
        out = self.collect()
        self.assertEqual([row['id'] for row in self.rows()], first)
        self.assertEqual(self.count(out, 'rows added'), 0)

    def test_a_line_that_looks_like_a_finding_but_breaks_the_shape_adds_no_row_and_is_counted(self):
        self.reviewer('\n'.join([finding('High', 'src/a.py', 3, 'it breaks', 'repair it'),
                                 '- [High] **src/a.py:4** — bold path — fix: none — observed']))
        out = self.collect()
        self.assertEqual([row['place'] for row in self.rows()], [fingerprint('src/a.py:3')])
        self.assertEqual((self.count(out, 'unparsed'), self.count(out, 'refused')), (1, 0))

    def test_a_line_the_privacy_check_refuses_gets_a_neutral_row_and_no_text_row_and_is_counted(self):
        self.reviewer('\n'.join([finding('High', 'src/a.py', 3, 'it breaks', 'repair it'),
                                 finding('High', 'src/a.py', 4, 'mail bob@example.com about it', 'repair it')]))
        out = self.collect()
        rows = self.rows()
        self.assertEqual([row['place'] for row in rows], [fingerprint('src/a.py:3'), fingerprint('src/a.py:4')])
        self.assertEqual([row['id'] for row in self.text_rows()], [rows[0]['id']])
        for stored in self.stored_files():
            self.assertNotIn(b'example.com', stored)
        self.assertEqual([self.count(out, label) for label in ('rows added', 'unparsed', 'refused')], [2, 0, 1])

    def test_a_lone_surrogate_in_a_report_line_is_stored_as_a_replacement_character_in_both_files(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it \ud83d breaks', 'repair it'))
        out = self.collect()
        self.assertIn('rows added: 1', out.splitlines())
        self.assertEqual([row['repeat'] for row in self.rows()], [fingerprint('src/a.py:3:it ? breaks')])
        self.assertEqual([row['problem'] for row in self.text_rows()], ['it ? breaks'])

    def test_the_cause_at_the_end_of_a_line_is_stored_and_a_missing_or_unknown_one_is_empty(self):
        lines = [finding('High', 'src/a.py', number, 'it breaks', 'repair it') for number in (1, 2, 3)]
        self.reviewer('\n'.join([f'{lines[0]} · cause: weak-test', lines[1], f'{lines[2]} · cause: not-a-cause']))
        out = self.collect()
        self.assertEqual([row['cause'] for row in self.rows()], ['weak-test', '', ''])
        self.assertEqual((self.count(out, 'rows added'), self.count(out, 'unparsed')), (3, 0))

    def test_the_file_kind_of_a_row_comes_from_its_path(self):
        kinds = {
            'test': ('test/a.py', 'src/tests/a.py', 'src/__tests__/a.ts', 'spec/a.rb', 'lib/specs/a.rb',
                     'e2e/login.ts', 'src/test_a.py', 'src/a_test.go', 'src/a.test.ts', 'src/a.spec.ts',
                     'tests/notes.md', 'e2e/data.json', 'Tests/A.py', 'src/TEST_A.PY', r'src\tests\a.py'),
            'docs': ('a.md', 'docs/a.mdx', 'a.rst', 'a.txt', 'a.adoc', 'README.MD'),
            'other': ('Makefile', 'a.json', 'a.jsonl', 'a.yaml', 'a.yml', 'a.toml', 'a.ini', 'a.cfg', 'a.lock',
                      'a.xml', 'a.csv', 'a.svg', 'A.JSON'),
            'source': ('src/a.py', 'docs/a.py', 'src/latest/a.py', 'src/testing/a.py', 'src/contest.py', 'src/test.py'),
        }
        cases = [(path, kind) for kind, paths_of_kind in kinds.items() for path in paths_of_kind]
        self.reviewer('\n'.join(finding('Low', path, 1, 'a problem', 'x') for path, _ in cases))
        self.collect()
        rows = self.rows()
        self.assertEqual(len(rows), len(cases))
        for (path, kind), row in zip(cases, rows):
            with self.subTest(path=path):
                self.assertEqual(row.get('file_kind'), kind)

    def test_a_run_that_stops_after_the_text_write_loses_and_doubles_nothing_on_the_next_run(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        self.projects.mkdir(parents=True, exist_ok=True)
        with self.stopped_at_the_neutral_write():
            self.collect()
        self.assertEqual([row['problem'] for row in self.text_rows()], ['it breaks'])
        self.assertFalse((self.home / 'raised-scan.json').exists())
        self.collect()
        self.assertEqual([row['id'] for row in self.text_rows()], [row['id'] for row in self.rows()])
        self.assertEqual(len(self.rows()), 1)

    def test_a_stored_row_with_no_text_gets_none_when_its_transcript_is_read_again(self):
        first = finding('High', 'src/a.py', 3, 'it breaks', 'repair it')
        self.reviewer(first)
        self.collect()
        (self.home / 'raised-text.jsonl').unlink(missing_ok=True)
        self.reviewer(first, finding('Low', 'src/b.py', 9, 'a typo', 'fix the typo'))
        self.collect()
        self.assertEqual([row['problem'] for row in self.text_rows()], ['a typo'])
        self.assertEqual(len(self.rows()), 2)

    def test_the_first_collect_splits_each_old_row_into_a_neutral_and_a_text_row_once(self):
        old = [self.raised_row('a', path='tests/a.py', outcome='held'),
               self.raised_row('b', line=9, state='unverified', outcome='fixed', unit='', ticket='')]
        for line in ('finding_text: on', 'finding_text: off'):
            with self.subTest(line):
                self.write_profile(line)
                (self.home / 'raised-text.jsonl').unlink(missing_ok=True)
                self.write_old(*old)
                self.home_labels(self.label_row('a', 'cause', by='hand'), self.label_row('b', 'origin'))
                labels = self.bytes_of(self.home / 'finding-labels.jsonl')
                out = self.collect()
                self.assertIn('rows added: 0', out.splitlines())
                self.assertEqual(self.rows(), [
                    {**{key: value for key, value in row.items() if key not in TEXT_KEYS}, 'cause': '',
                     'file_kind': kind, 'place': fingerprint(at), 'repeat': fingerprint(f'{at}:{row["problem"]}')}
                    for row, kind, at in zip(old, ('test', 'source'), ('tests/a.py:3', 'src/a.py:9'))])
                self.assertEqual(self.text_rows(), [{key: row[key] for key in ('id', *TEXT_KEYS)} for row in old])
                self.assertEqual(self.bytes_of(self.home / 'finding-labels.jsonl'), labels)
                split = self.stored_files()
                self.collect()
                self.assertEqual(self.stored_files(), split)

    def test_an_old_row_added_after_the_split_is_split_at_the_next_run(self):
        self.write_old(self.raised_row('a'))
        self.collect()
        with (self.home / 'raised-findings.jsonl').open('a', encoding='utf-8', newline='\n') as handle:
            handle.write(files.dump(self.raised_row('b', line=9)) + '\n')
        self.collect()
        self.assertEqual([set(row) for row in self.rows()], [KEYS] * 2)
        self.assertEqual([(row['id'], row['problem']) for row in self.text_rows()],
                         [('a', 'problem of a'), ('b', 'problem of b')])

    def test_a_split_that_stops_after_the_text_write_ends_on_the_next_run_with_nothing_lost_or_doubled(self):
        self.write_old(self.raised_row('a'), self.raised_row('b', line=9))
        before = self.bytes_of(self.home / 'raised-findings.jsonl')
        self.projects.mkdir(parents=True, exist_ok=True)
        with self.stopped_at_the_neutral_write():
            self.collect()
        self.assertEqual([row['id'] for row in self.text_rows()], ['a', 'b'])
        self.assertEqual(self.bytes_of(self.home / 'raised-findings.jsonl'), before)
        self.collect()
        self.assertEqual([row['id'] for row in self.text_rows()], ['a', 'b'])
        self.assertEqual([(row['id'], set(row)) for row in self.rows()], [('a', KEYS), ('b', KEYS)])

    def test_a_torn_last_line_of_the_text_file_takes_no_text_of_the_split_with_it(self):
        old = [self.raised_row('a'), self.raised_row('b', line=9)]
        self.write_old(*old)
        texts = [{key: row[key] for key in ('id', *TEXT_KEYS)} for row in old]
        path = self.home / 'raised-text.jsonl'
        path.write_text(files.dump(texts[0]) + '\n' + files.dump(texts[1])[:20], encoding='utf-8', newline='\n')
        self.collect()
        self.assertEqual(files.load_lines(path), texts)

    def test_a_text_file_that_cannot_be_read_stops_the_run_and_both_files_stay_as_they_were(self):
        self.write_old(self.raised_row('a'))
        path = self.home / 'raised-text.jsonl'
        files.write_lines(path, [files.dump({'id': 'kept'})])
        before = self.stored_files()
        self.projects.mkdir(parents=True, exist_ok=True)
        os.chmod(path, 0o200)   # write-only: the write probe of the command passes
        try:
            if os.access(path, os.R_OK):
                self.skipTest('this system lets a write-only file be read')
            result = self.collect_with()
        finally:
            os.chmod(path, 0o644)
        assert_cli_error(self, result, 'raised-text.jsonl')
        self.assertEqual(self.stored_files(), before)

    def test_a_torn_last_line_of_the_findings_file_takes_no_new_finding_with_it(self):
        path = self.home / 'raised-findings.jsonl'
        kept = files.dump(self.neutral(self.raised_row('a')))
        path.write_text(kept + '\n' + kept[:20], encoding='utf-8', newline='\n')
        self.reviewer(finding('High', 'src/b.py', 9, 'it breaks', 'repair it'))
        self.collect()
        self.assertEqual([row['severity'] for row in files.load_lines(path)], ['High', 'High'])

    def test_a_findings_file_that_cannot_be_read_stops_the_run_and_is_not_overwritten(self):
        path = self.home / 'raised-findings.jsonl'
        files.write_lines(path, [files.dump(self.neutral(self.raised_row('a')))])
        before = path.read_bytes()
        self.reviewer(finding('High', 'src/b.py', 9, 'it breaks', 'repair it'))
        os.chmod(path, 0o200)   # write-only: the write probe of the command passes
        try:
            if os.access(path, os.R_OK):
                self.skipTest('this system lets a write-only file be read')
            result = self.collect_with()
        finally:
            os.chmod(path, 0o644)
        assert_cli_error(self, result, 'raised-findings.jsonl')
        self.assertEqual(path.read_bytes(), before)

    def test_a_host_without_a_transcript_importer_still_splits_the_old_rows(self):
        self.write_old(self.raised_row('a'))
        out = self.collect(host='antigravity')
        self.assertEqual(out.strip(), 'raised collect: skipped, host antigravity has no transcript importer')
        self.assertEqual([(row['id'], set(row)) for row in self.rows()], [('a', KEYS)])
        self.assertEqual([(row['id'], row['problem']) for row in self.text_rows()], [('a', 'problem of a')])

    def home_files(self):
        return {path.name: path.read_bytes() for path in self.home.iterdir() if path.is_file()}

    def assert_no_text_in_home(self, *fragments):
        for name, content in self.home_files().items():
            if name != 'profile.md':
                for fragment in fragments:
                    self.assertNotIn(fragment.encode('utf-8'), content, name)

    def unreadable_profile(self):
        """A profile that says `on` but is not UTF-8, so it cannot be read."""
        self.home.mkdir(exist_ok=True)
        (self.home / 'profile.md').write_bytes(b'---\nfinding_text: on\n---\n\xff\n')

    def test_with_finding_text_off_unset_or_unreadable_collect_stores_neutral_rows_and_no_finding_text(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        for line in ('finding_text: off', '', None):
            with self.subTest(line=line):
                self.unreadable_profile() if line is None else self.write_profile(line)
                (self.home / 'raised-findings.jsonl').unlink(missing_ok=True)
                (self.home / 'raised-scan.json').unlink(missing_ok=True)
                out = self.collect()
                self.assertIn('rows added: 1', out.splitlines())
                self.assertEqual([set(row) for row in self.rows()], [KEYS])
                self.assertFalse((self.home / 'raised-text.jsonl').exists())
                self.assert_no_text_in_home('it breaks', 'repair it', 'src/a.py')

    def test_a_key_turned_off_while_collect_waits_for_the_lock_stores_no_text(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        self.write_profile('finding_text: on')
        take_lock = files.file_lock

        def turned_off_during_the_wait(path, wait, stale):
            self.write_profile('finding_text: off')
            return take_lock(path, wait, stale)

        with mock.patch.object(files, 'file_lock', turned_off_during_the_wait):
            out = self.collect()
        self.assertIn('rows added: 1', out.splitlines())
        self.assertEqual([set(row) for row in self.rows()], [KEYS])
        self.assertFalse((self.home / 'raised-text.jsonl').exists())
        self.assert_no_text_in_home('it breaks', 'repair it', 'src/a.py')

    def test_the_same_unit_lens_place_and_problem_give_one_row_and_a_second_unit_keeps_its_own(self):
        first = finding('High', 'src/a.py', 3, 'it breaks', 'repair it')
        other = finding('High', 'src/a.py', 3, 'it also leaks', 'repair it')
        for unit, name in (('alpha', 'agent-ra'), ('beta', 'agent-rb')):
            self.reviewer('\n'.join([first, first, other]), first, name=name, prompt=self.ticket_prompt(unit))
        self.collect()
        self.reviewer(first, name='agent-rc', prompt=self.ticket_prompt('alpha'))
        self.assertEqual(self.count(self.collect(), 'rows added'), 0)
        texts = self.texts()
        self.assertEqual([(row['unit'], texts[row['id']]['problem'], row['round']) for row in self.rows()],
                         [('alpha', 'it breaks', 1), ('alpha', 'it also leaks', 1),
                          ('beta', 'it breaks', 1), ('beta', 'it also leaks', 1)])

    def test_a_line_that_repeats_a_row_stored_before_the_update_adds_no_row(self):
        self.write_old(self.raised_row('a', unit='alpha', problem='it breaks'))
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'), prompt=self.ticket_prompt('alpha'))
        self.assertEqual(self.count(self.collect(), 'rows added'), 0)
        self.assertEqual([(row['id'], row.get('repeat')) for row in self.rows()],
                         [('a', fingerprint('src/a.py:3:it breaks'))])

    def test_a_runner_prompt_with_a_ticket_path_gives_the_unit_and_ticket_before_any_other_rule(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'), prompt=self.ticket_prompt('alpha', '04'))
        self.work_units(self.stage_row('beta', 'review', '09:00', '10:30', '02'))
        self.collect()
        self.assertEqual(self.mapping(), [('alpha', '04')])

    def test_a_windows_runner_prompt_with_backslashes_gives_the_unit_and_ticket(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'),
                      prompt=r'Ticket: C:\work\repo\.anomaly\alpha\tickets\04-work.md')
        self.collect()
        self.assertEqual(self.mapping(), [('alpha', '04')])

    def test_a_held_line_of_the_finish_ticket_gives_held(self):
        self.write_unit('alpha', held=['- finish · Nit · code · ask · src/c.py:5 — words — fix: do it'])
        self.know_session()
        self.reviewer(finding('Nit', 'src/c.py', 5, 'it leaks', 'plug it'), prompt=self.ticket_prompt('alpha'))
        self.collect()
        self.assertEqual(self.outcomes(), {('Nit', 'src/c.py'): 'held'})

    def test_a_review_row_of_the_session_whose_window_holds_the_reviewer_start_gives_unit_and_ticket(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        self.work_units(self.stage_row('alpha', 'review', '09:00', '09:30', '01'),
                        self.stage_row('beta', 'review', '09:50', '10:00', '02'),
                        self.stage_row('gamma', 'build', '09:55', '10:10', '03'),
                        self.stage_row('delta', 'review', '10:00', '10:05', '05', session='other'))
        self.collect()
        self.assertEqual(self.mapping(), [('beta', '02')])

    @unittest.skipUnless(hasattr(time, 'tzset'), 'no tzset on this platform')
    def test_the_review_window_is_compared_in_local_time_in_a_zone_that_is_not_utc(self):
        self.addCleanup(time.tzset)
        zone = mock.patch.dict(os.environ, {'TZ': 'JST-9'})
        zone.start()
        self.addCleanup(zone.stop)
        time.tzset()
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        self.work_units(self.stage_row('alpha', 'review', '09:00', '09:30', '01'),
                        self.stage_row('beta', 'review', '09:50', '10:00', '02'))
        self.collect()
        self.assertEqual(self.mapping(), [('beta', '02')])

    def test_a_session_with_one_unit_and_no_window_match_gives_the_unit_and_no_ticket(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        self.work_units(self.stage_row('alpha', 'review', '08:00', '08:30', '01'),
                        self.stage_row('alpha', 'build', '08:30', '08:50', '02'),
                        self.stage_row('zeta', 'review', '10:00', '10:05', '05', session='other'))
        self.collect()
        self.assertEqual(self.mapping(), [('alpha', '')])

    def test_a_session_that_no_rule_maps_still_gets_its_row_with_unit_and_ticket_empty(self):
        same = finding('High', 'src/a.py', 3, 'it breaks', 'repair it')
        self.reviewer(same, same)   # two identical lines with no unit stay two rows
        self.work_units(self.stage_row('alpha', 'review', '08:00', '09:50', '01'),
                        self.stage_row('beta', 'review', '08:00', '09:57', '02'))
        out = self.collect()
        self.assertEqual(self.mapping(), [('', ''), ('', '')])
        self.assertEqual(self.count(out, 'rows added'), 2)

    def test_outcome_comes_from_the_rejected_findings_and_held_lines_by_lens_severity_and_place(self):
        self.write_unit('alpha',
                        rejected=['- 04 · Low · code · src/a.py:3 — noise words — why: not a bug'],
                        findings=['- 04 · Medium · code · src/b.py:4 — reworded problem',
                                  '- 04 · Low · code · src/e.py:7 — other severity',
                                  '- 04 · Low · security · src/f.py:8 — other lens'],
                        held=['- 04 · Medium · code · fix · src/c.py:5 — other words — fix: do it'])
        self.know_session()
        self.reviewer('\n'.join([finding('Low', 'src/a.py', 3, 'it is noisy', 'drop it'),
                                 finding('Medium', 'src/b.py', 4, 'it breaks', 'repair it'),
                                 finding('Medium', 'src/c.py', 5, 'it leaks', 'plug it'),
                                 finding('Low', 'src/d.py', 6, 'no line for it', 'x'),
                                 finding('Nit', 'src/e.py', 7, 'severity differs', 'x'),
                                 finding('Low', 'src/f.py', 8, 'lens differs', 'x')]),
                      prompt=self.ticket_prompt('alpha'))
        self.collect()
        self.assertEqual([row['outcome'] for row in self.rows()],
                         ['rejected', 'fixed', 'held', 'unknown', 'unknown', 'unknown'])

    def test_a_session_with_no_metrics_row_gets_unknown_even_when_its_unit_folder_holds_a_line(self):
        self.write_unit('alpha', rejected=['- 04 · Low · code · src/a.py:3 — noise — why: not a bug'])
        self.reviewer(finding('Low', 'src/a.py', 3, 'it is noisy', 'drop it'), prompt=self.ticket_prompt('alpha'))
        self.collect()
        self.assertEqual(self.outcomes(), {('Low', 'src/a.py'): 'unknown'})

    def test_a_rejected_line_of_the_finish_ticket_gives_rejected(self):
        self.write_unit('alpha', rejected=['- finish · Low · code · src/a.py:3 — n — why: w'])
        self.know_session()
        self.reviewer(finding('Low', 'src/a.py', 3, 'it is noisy', 'drop it'), prompt=self.ticket_prompt('alpha'))
        self.collect()
        self.assertEqual(self.outcomes(), {('Low', 'src/a.py'): 'rejected'})

    def test_a_unit_folder_that_is_not_on_disk_gives_unknown(self):
        self.write_unit('alpha', rejected=['- 04 · Low · code · src/a.py:3 — noise — why: not a bug'])
        self.know_session(cwd=self.root / 'elsewhere')
        self.reviewer(finding('Low', 'src/a.py', 3, 'it is noisy', 'drop it'), prompt=self.ticket_prompt('alpha'))
        self.collect()
        self.assertEqual(self.outcomes(), {('Low', 'src/a.py'): 'unknown'})

    def inferred(self, status='done', findings=('- 04 · Medium · code · src/x.py:1 — a fixed one',), rejected=None):
        shutil.rmtree(self.repo, ignore_errors=True)
        (self.home / 'raised-findings.jsonl').unlink(missing_ok=True)
        (self.home / 'raised-scan.json').unlink(missing_ok=True)
        self.write_unit('alpha', **{name: body for name, body in (('findings', findings), ('rejected', rejected))
                                    if body is not None})
        write_text(self.repo / '.anomaly' / 'alpha' / 'tickets' / '04-work.md', f'# 04: Work\nStatus: {status}\n')
        self.know_session()
        self.reviewer('\n'.join(finding(severity, f'src/{severity}.py', 1, 'a problem', 'x')
                                for severity in ('Blocker', 'High', 'Medium', 'Low', 'Nit')),
                      prompt=self.ticket_prompt('alpha'))
        self.collect()
        return {row['severity']: row['outcome'] for row in self.rows()}

    def test_an_unmatched_medium_low_or_nit_of_a_done_ticket_with_a_findings_line_is_rejected(self):
        self.assertEqual(self.inferred(), {'Blocker': 'unknown', 'High': 'unknown', 'Medium': 'rejected',
                                           'Low': 'rejected', 'Nit': 'rejected'})

    def test_no_rejected_is_inferred_without_a_done_ticket_a_findings_line_of_it_or_with_a_rejected_file(self):
        unknown = dict.fromkeys(('Blocker', 'High', 'Medium', 'Low', 'Nit'), 'unknown')
        cases = {'ticket not done': dict(status='in-progress'),
                 'no findings.md': dict(findings=None),
                 'no findings line of the ticket': dict(findings=('- 03 · Medium · code · src/x.py:1 — other',)),
                 'a rejected.md exists': dict(rejected=('- 04 · Low · code · src/y.py:2 — n — why: w',))}
        for label, case in cases.items():
            with self.subTest(label):
                self.assertEqual(self.inferred(**case), unknown)

    def test_a_later_collect_raises_unknown_once_and_a_gone_unit_folder_keeps_the_outcome(self):
        self.know_session()
        self.reviewer('\n'.join([finding('Medium', 'src/a.py', 1, 'one', 'x'), finding('Low', 'src/b.py', 2, 'two', 'x')]),
                      prompt=self.ticket_prompt('alpha'))
        self.write_unit('alpha', notes=['nothing yet'])
        self.collect()
        before = self.rows()
        self.assertEqual([row['outcome'] for row in before], ['unknown', 'unknown'])
        self.assertEqual([row.get('place') for row in before], [fingerprint('src/a.py:1'), fingerprint('src/b.py:2')])
        (self.home / 'raised-text.jsonl').unlink(missing_ok=True)   # the later runs have only the fingerprint
        self.write_unit('alpha', findings=['- 04 · Medium · code · src/a.py:1 — done'])
        out = self.collect()
        self.assertEqual(self.count(out, 'rows added'), 0)
        self.assertEqual([row['outcome'] for row in self.rows()], ['fixed', 'unknown'])
        self.write_unit('alpha', rejected=['- 04 · Medium · code · src/a.py:1 — n — why: w',
                                           '- 04 · Low · code · src/b.py:2 — n — why: w'])
        self.collect()
        self.assertEqual([row['outcome'] for row in self.rows()], ['fixed', 'rejected'])
        (self.repo / '.anomaly' / 'alpha' / 'rejected.md').unlink()
        self.write_unit('alpha', held=['- 04 · Low · code · fix · src/b.py:2 — n — fix: f'])
        self.collect()
        self.assertEqual([row['outcome'] for row in self.rows()], ['fixed', 'rejected'])
        shutil.rmtree(self.repo / '.anomaly' / 'alpha')
        self.collect()
        after = self.rows()
        self.assertEqual([row['outcome'] for row in after], ['fixed', 'rejected'])
        self.assertEqual([{**row, 'outcome': ''} for row in after], [{**row, 'outcome': ''} for row in before])

    def collect_with(self, *extra, host='claude'):
        return run_cli('raised', 'collect', '--host', host, '--home', str(self.home),
                       '--projects', str(self.projects), *extra)

    def test_a_rerun_reads_no_unchanged_transcript_and_a_changed_one_is_read_again_without_a_double_row(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        self.reviewer(finding('High', 'src/c.py', 5, 'it leaks', 'close it'), name='agent-r2')
        first = self.collect()
        self.assertEqual((self.count(first, 'transcripts read'), self.count(first, 'rows added')), (2, 2))
        second = self.collect()
        self.assertEqual((self.count(second, 'transcripts read'), self.count(second, 'rows added')), (0, 0))
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'),
                      finding('Low', 'src/b.py', 9, 'a typo', 'fix the typo'))
        third = self.collect()
        self.assertEqual((self.count(third, 'transcripts read'), self.count(third, 'rows added')), (1, 1))
        self.assertEqual(sorted(row['path'] for row in self.text_rows()), ['src/a.py', 'src/b.py', 'src/c.py'])
        fourth = self.collect()
        self.assertEqual((self.count(fourth, 'transcripts read'), self.count(fourth, 'rows added')), (0, 0))
        self.assertEqual(len(self.rows()), 3)

    def test_the_lock_is_held_from_reading_the_stored_rows_to_the_end_of_the_write(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        lock = self.home / 'raised.lock'
        seen = []
        load, write, append = files.load_lines, files.write_lines, files.append_lines

        def watch(real):
            def call(path, *args, **kwargs):
                if os.path.basename(path) in ('raised-findings.jsonl', 'raised-scan.json'):
                    seen.append(lock.exists())
                return real(path, *args, **kwargs)
            return call

        with mock.patch.object(files, 'load_lines', watch(load)), mock.patch.object(files, 'write_lines', watch(write)), \
                mock.patch.object(files, 'append_lines', watch(append)):
            self.collect()
        self.assertGreaterEqual(len(seen), 2)
        self.assertTrue(all(seen), seen)
        self.assertFalse(lock.exists())

    def test_a_run_that_finds_the_lock_held_writes_and_splits_nothing_and_the_next_run_splits(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        lock = self.home / 'raised.lock'
        for line in ('finding_text: on', 'finding_text: off'):
            with self.subTest(line):
                self.write_profile(line)
                (self.home / 'raised-findings.jsonl').unlink(missing_ok=True)
                (self.home / 'raised-text.jsonl').unlink(missing_ok=True)
                (self.home / 'raised-scan.json').unlink(missing_ok=True)
                self.write_old(self.raised_row('old', line=9))
                before = self.stored_files()
                lock.write_text('another run', encoding='utf-8')
                with mock.patch.object(constants, 'METRICS_LOCK_WAIT_SECONDS', 0.2):
                    code, out, err = self.collect_with()
                    quiet = self.collect_with('--quiet')
                self.assertEqual((code, out.splitlines(), err),
                                 (0, [f'raised collect: skipped, another run holds {lock}'], ''))
                self.assertEqual(quiet, (0, '', ''))
                self.assertEqual(self.stored_files(), before)
                self.assertFalse((self.home / 'raised-scan.json').exists())
                self.assertEqual(lock.read_text(encoding='utf-8'), 'another run')
                lock.unlink()
                self.collect()
                self.assertEqual(set(self.rows()[0]), KEYS)

    def test_a_read_only_home_writes_and_splits_nothing_and_the_next_run_splits(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        skip = 'raised collect: skipped, home is read-only; the session-start hook collects'
        for line in ('finding_text: on', 'finding_text: off'):
            with self.subTest(line):
                self.write_profile(line)
                (self.home / 'raised-text.jsonl').unlink(missing_ok=True)
                (self.home / 'raised-scan.json').unlink(missing_ok=True)
                self.write_old(self.raised_row('old', line=9))
                stored = self.stored_files()
                before = sorted(p.name for p in self.home.iterdir())
                os.chmod(self.home, 0o555)
                try:
                    if os.access(self.home, os.W_OK):
                        self.skipTest('this system lets a read-only folder be written')
                    code, out, err = self.collect_with()
                    quiet = self.collect_with('--quiet')
                    after = sorted(p.name for p in self.home.iterdir())
                finally:
                    os.chmod(self.home, 0o755)
                self.assertEqual((code, out.splitlines(), err), (0, [skip], ''))
                self.assertEqual(quiet, (0, '', ''))
                self.assertEqual(after, before)
                self.assertEqual(self.stored_files(), stored)
                self.collect()
                self.assertEqual(set(self.rows()[0]), KEYS)

    def test_quiet_prints_no_line_at_all_whatever_the_run_does(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        self.assertEqual(self.collect_with('--quiet'), (0, '', ''))
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.collect_with('--quiet', host='antigravity'), (0, '', ''))
        self.write_profile('finding_text: off')
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'),
                      finding('Low', 'src/b.py', 9, 'a typo', 'fix the typo'))
        self.assertEqual(self.collect_with('--quiet'), (0, '', ''))
        self.assertEqual(len(self.rows()), 2)

    CAUSES = ('docs-stale', 'weak-test', 'unstated-behaviour', 'duplicate', 'untrue-name', 'failure-path',
              'unvalidated-input', 'untested-branch', 'race-order', 'unbounded-work', 'missing-guard', 'data-safety',
              'unclear-text', 'layout', 'wrong-result', 'rule-broken', 'other')
    ORIGINS = ('review', 'spec', 'slice', 'convention', 'test', 'implement')

    def seed(self, *ids):
        files.write_lines(self.home / 'raised-findings.jsonl', [files.dump({'id': one}) for one in ids])

    def in_project(self):
        (self.repo / '.anomaly').mkdir(parents=True, exist_ok=True)
        before = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, before)

    def label(self, lines, *extra, model='sonnet'):
        path = self.root / 'labels.txt'
        path.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
        return run_cli('raised', 'label', '--file', str(path), '--model', model, '--home', str(self.home), *extra)

    def stored(self, kind, one, path=None):
        path = path or self.home / 'finding-labels.jsonl'
        if not path.exists():
            return []
        rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
        return [row for row in rows if row.get('id') == one and kind in row.values()]

    def bytes_of(self, path):
        return path.read_bytes() if path.exists() else b''

    def read_only_home(self):
        before = os.stat(self.home).st_mode
        os.chmod(self.home, 0o555)
        self.addCleanup(lambda: self.home.exists() and os.chmod(self.home, before))
        if os.access(self.home, os.W_OK):
            self.skipTest('this system lets a read-only folder be written')

    def pending(self):
        return self.repo / '.anomaly' / 'raised' / 'pending-labels.jsonl'

    def test_label_stores_the_good_lines_as_model_rows_and_counts_every_line_it_skips(self):
        self.seed('f1', 'f2')
        code, out, err = self.label([
            'f1 · cause: weak-test · sure',
            'f1 · origin: spec · unsure · the brief says so · alt: slice',
            'f2 · cause: not-a-cause · sure',
            'f9 · cause: layout · sure',
            'a line with no shape at all',
            'f2 · origin: spec · sure · mail bob@example.com · alt: none',
            'f2 · origin: test · sure · the first half of an evidence',
            'which goes on in a second line · alt: none',
            'f2 · origin: brief · sure · evidence · alt: none'])
        self.assertEqual((code, err), (0, ''))
        self.assertEqual((self.count(out, 'stored'), self.count(out, 'skipped')), (2, 7))
        text = (self.home / 'finding-labels.jsonl').read_text(encoding='utf-8')
        self.assertEqual(len(text.splitlines()), 2)
        self.assertNotIn('example.com', text)
        (cause,), (origin,) = self.stored('cause', 'f1'), self.stored('origin', 'f1')
        self.assertTrue({'weak-test', 'model', 'sonnet'} <= set(cause.values()), cause)
        self.assertTrue({'spec', 'model', 'sonnet', 'the brief says so', 'slice'} <= set(origin.values()), origin)
        self.assertEqual(self.stored('cause', 'f2') + self.stored('origin', 'f2'), [])

    def test_the_lists_hold_the_17_causes_and_the_6_origins_and_nothing_else(self):
        causes = [f'c{number}' for number in range(len(self.CAUSES))]
        origins = [f'o{number}' for number in range(len(self.ORIGINS) + 1)]
        self.seed(*causes, *origins)
        lines = [f'{one} · cause: {value} · sure' for one, value in zip(causes, self.CAUSES)]
        lines += [f'{one} · origin: {value} · sure · evidence · alt: none' for one, value in zip(origins, self.ORIGINS)]
        lines.append(f'{origins[-1]} · origin: brief · sure · evidence · alt: none')
        code, out, err = self.label(lines)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual((self.count(out, 'stored'), self.count(out, 'skipped')), (len(self.CAUSES) + 6, 1))

    def test_a_second_model_label_is_skipped_and_only_relabel_other_replaces_a_cause_of_other(self):
        self.seed('f1', 'f2')
        self.label(['f1 · cause: weak-test · sure', 'f2 · cause: other · unsure'])
        path = self.home / 'finding-labels.jsonl'
        before = self.bytes_of(path)
        out = self.label(['f1 · cause: layout · sure', 'f2 · cause: layout · sure'], model='opus')[1]
        self.assertEqual((self.count(out, 'stored'), self.count(out, 'skipped')), (0, 2))
        self.assertEqual(self.bytes_of(path), before)
        out = self.label(['f1 · cause: layout · sure', 'f2 · cause: layout · sure'], '--relabel-other', model='opus')[1]
        self.assertEqual((self.count(out, 'stored'), self.count(out, 'skipped')), (1, 1))
        self.assertEqual([set(row.values()) >= {'weak-test'} for row in self.stored('cause', 'f1')], [True])
        (replaced,) = self.stored('cause', 'f2')
        self.assertTrue({'layout', 'opus'} <= set(replaced.values()) and 'other' not in replaced.values(), replaced)

    def test_a_label_row_already_stored_is_never_changed_when_more_rows_are_appended(self):
        self.seed('f1', 'f2')
        self.label(['f1 · cause: weak-test · sure'])
        path = self.home / 'finding-labels.jsonl'
        first = self.bytes_of(path)
        self.label(['f2 · cause: layout · sure'])
        after = self.bytes_of(path)
        self.assertTrue(after.startswith(first) and after.endswith(b'\n'))
        self.assertEqual(len(after.splitlines()), 2)

    def test_a_read_only_home_gets_the_rows_in_the_pending_file_which_collect_then_moves_home(self):
        self.seed('f1', 'f2')
        self.in_project()
        self.read_only_home()
        code, out, err = self.label(['f1 · cause: weak-test · sure', 'f2 · cause: layout · sure'])
        os.chmod(self.home, 0o755)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual((self.count(out, 'stored'), self.count(out, 'skipped')), (2, 0))
        self.assertIn(str(self.pending()), out)
        self.assertFalse((self.home / 'finding-labels.jsonl').exists())
        self.assertEqual(len(self.stored('cause', 'f1', self.pending())), 1)
        with self.pending().open('a', encoding='utf-8', newline='\n') as handle:
            handle.write('not a label row\n')
        self.know_session()
        out = self.collect()
        self.assertEqual(self.count(out, 'pending labels moved'), 2)
        self.assertRegex(out, r'(?i)(invalid|left)\D*1|1\D*(invalid|left)')
        self.assertEqual(len(self.stored('cause', 'f1')) + len(self.stored('cause', 'f2')), 2)
        self.assertEqual(self.pending().read_text(encoding='utf-8').splitlines(), ['not a label row'])

    def test_label_with_the_pending_lock_held_after_the_wait_is_refused_and_writes_nothing(self):
        self.seed('f1')
        self.in_project()
        lock = self.repo / '.anomaly' / 'raised' / 'pending.lock'
        lock.parent.mkdir(parents=True)
        lock.write_text('another run', encoding='utf-8')
        self.read_only_home()
        with mock.patch.object(constants, 'METRICS_LOCK_WAIT_SECONDS', 0.2):
            result = self.label(['f1 · cause: weak-test · sure'])
        os.chmod(self.home, 0o755)
        assert_cli_error(self, result, str(lock))
        self.assertFalse(self.pending().exists())
        self.assertFalse((self.home / 'finding-labels.jsonl').exists())
        self.assertEqual(lock.read_text(encoding='utf-8'), 'another run')

    def test_collect_leaves_a_project_whose_pending_lock_is_held_counts_it_and_goes_on(self):
        self.seed('f1')
        self.know_session()
        self.pending().parent.mkdir(parents=True)
        row = files.dump({'id': 'f1', 'kind': 'cause', 'value': 'layout', 'by': 'model', 'model': 'sonnet'})
        files.write_lines(self.pending(), [row])
        lock = self.pending().with_name('pending.lock')
        lock.write_text('another run', encoding='utf-8')
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        with mock.patch.object(constants, 'METRICS_LOCK_WAIT_SECONDS', 0.2):
            code, out, err = self.collect_with()
        self.assertEqual((code, err), (0, ''))
        self.assertEqual((self.count(out, 'pending labels moved'), self.count(out, 'rows added')), (0, 1))
        self.assertRegex(out, r'(?i)(held|locked|skipped)\D*1|1\D*(held|locked|skipped)')
        self.assertEqual(self.pending().read_text(encoding='utf-8').splitlines(), [row])
        self.assertFalse((self.home / 'finding-labels.jsonl').exists())

    def test_with_finding_text_off_batch_and_hand_sample_print_the_off_line_first_and_exit_0_whatever_else_is_wrong(self):
        self.in_project()
        taken_file, taken_folder = self.root / 'taken.txt', self.root / 'taken'
        write_text(taken_file, 'kept\n')
        write_text(taken_folder / 'old.txt', 'kept\n')
        commands = {'batch cause': ('batch', 'cause', '--out', str(taken_file), '--limit', '0'),
                    'batch origin': ('batch', 'origin', '--out', str(taken_folder), '--limit', 'x'),
                    'hand-sample': ('hand-sample',)}
        write_text(self.hand_file(), 'kept\n')
        self.read_only_home()
        for line in ('finding_text: off', ''):
            for name, argv in commands.items():
                with self.subTest(line=line, command=name):
                    os.chmod(self.home, 0o755)
                    self.write_profile(line)
                    os.chmod(self.home, 0o555)
                    code, out, err = run_cli('raised', *argv, '--home', str(self.home))
                    self.assertEqual((code, out.strip(), err), (0, raised_label.OFF_LINE, ''))
        os.chmod(self.home, 0o755)
        self.assertFalse(self.pending().exists())
        self.assertEqual(self.hand_file().read_text(encoding='utf-8'), 'kept\n')
        self.assertEqual((taken_file.read_text(encoding='utf-8'), [path.name for path in taken_folder.iterdir()]),
                         ('kept\n', ['old.txt']))

    def test_with_finding_text_off_or_unset_label_hand_apply_and_report_run(self):
        self.in_project()
        for line in ('finding_text: off', ''):
            with self.subTest(line=line):
                self.write_profile(line)
                (self.home / 'finding-labels.jsonl').unlink(missing_ok=True)
                self.seed('f1', 'f2')
                self.assertEqual(self.label(['f1 · cause: weak-test · sure']), (0, 'labels stored: 1\nlines skipped: 0\n', ''))
                write_text(self.hand_file(), '## f2\ncause: layout\norigin: spec\n')
                self.assertEqual(run_cli('raised', 'hand-apply', '--home', str(self.home)),
                                 (0, 'labels stored: 2\nskipped: 0\n', ''))
                code, out, err = run_cli('raised', 'report', '--home', str(self.home))
                self.assertEqual((code, err), (0, ''))
                self.assertIn('rows: 2', out.splitlines())

    def test_label_with_the_home_lock_held_after_the_wait_is_refused_and_writes_nothing(self):
        self.seed('f1')
        lock = self.home / 'raised.lock'
        lock.write_text('another run', encoding='utf-8')
        with mock.patch.object(constants, 'METRICS_LOCK_WAIT_SECONDS', 0.2):
            result = self.label(['f1 · cause: weak-test · sure'])
        assert_cli_error(self, result, str(lock))
        self.assertFalse((self.home / 'finding-labels.jsonl').exists())
        self.assertEqual(lock.read_text(encoding='utf-8'), 'another run')

    def pending_with(self, *rows):
        self.pending().parent.mkdir(parents=True)
        files.write_lines(self.pending(), list(rows))
        self.know_session()

    def test_collect_drops_a_pending_model_row_whose_id_and_kind_home_already_labels_and_counts_it(self):
        self.seed('f1')
        self.label(['f1 · cause: weak-test · sure'])
        path = self.home / 'finding-labels.jsonl'
        before = self.bytes_of(path)
        self.pending_with(files.dump({'id': 'f1', 'kind': 'cause', 'value': 'layout', 'by': 'model', 'model': 'opus'}))
        out = self.collect()
        self.assertEqual((self.count(out, 'pending labels moved'), self.count(out, 'pending labels repeated')), (0, 1))
        self.assertEqual(self.bytes_of(path), before)
        self.assertEqual(self.pending().read_text(encoding='utf-8'), '')

    def test_collect_moves_one_of_two_pending_model_rows_of_one_id_and_kind_and_never_repeats_a_hand_row(self):
        model = {'id': 'f2', 'kind': 'cause', 'value': 'layout', 'by': 'model', 'model': 'sonnet'}
        hand = files.dump({'id': 'f1', 'kind': 'cause', 'value': 'layout', 'by': 'hand'})
        self.seed('f1', 'f2')
        files.write_lines(self.home / 'finding-labels.jsonl', [hand])
        twin = files.dump({'id': 'f2', 'kind': 'origin', 'value': 'spec', 'by': 'hand'})
        self.pending_with(files.dump(model), files.dump({**model, 'model': 'opus'}), hand, twin, twin)
        out = self.collect()
        self.assertEqual((self.count(out, 'pending labels moved'), self.count(out, 'pending labels repeated')), (2, 3))
        self.assertEqual(len(self.stored('cause', 'f2')), 1)
        self.assertEqual(len(self.stored('cause', 'f1')), 1)
        self.assertEqual(len(self.stored('origin', 'f2')), 1)

    def test_collect_keeps_and_counts_each_pending_line_that_breaks_a_rule_of_a_label_row(self):
        good = {'id': 'f1', 'kind': 'cause', 'value': 'layout', 'by': 'model', 'model': 'sonnet'}
        bad = [{**good, 'value': 'brief'}, {**good, 'by': 'bot'}, {**good, 'extra': 'x'},
               {**good, 'kind': 'origin', 'value': 'spec', 'evidence': 'mail bob@example.com'}, {**good, 'model': 7}]
        self.seed('f1')
        self.pending_with(*[files.dump(row) for row in bad])
        out = self.collect()
        self.assertEqual((self.count(out, 'pending labels moved'), self.count(out, 'pending lines invalid')), (0, 5))
        self.assertEqual(len(self.pending().read_text(encoding='utf-8').splitlines()), 5)
        self.assertFalse((self.home / 'finding-labels.jsonl').exists())

    def raised_row(self, one, **fields):
        return {'id': one, 'session': SID, 'date': '2026-10-01', 'lens': 'code', 'severity': 'High', 'round': 1,
                'path': 'src/a.py', 'line': 3, 'problem': f'problem of {one}', 'fix': f'fix of {one}',
                'state': 'observed', 'unit': 'u', 'ticket': '04', 'outcome': 'unknown', **fields}

    def write_old(self, *rows):
        """Store `rows` of `raised_row` as they are: the old shape, with the text in the row."""
        files.write_lines(self.home / 'raised-findings.jsonl', [files.dump(row) for row in rows])

    def store_rows(self, *rows, causes=None):
        """Store `rows` of `raised_row` split: the neutral row in one file, its text by id in the other. `causes` maps
        an id to the cause its reviewer gave."""
        self.write_old(*[self.neutral(row, (causes or {}).get(row['id'], '')) for row in rows])
        files.write_lines(self.home / 'raised-text.jsonl',
                          [files.dump({key: row[key] for key in ('id', *TEXT_KEYS)}) for row in rows])

    def neutral(self, row, cause=''):
        """The neutral row of a `raised_row` whose path is a source file."""
        at = f'{row["path"]}:{row["line"]}'
        return {**{key: value for key, value in row.items() if key not in TEXT_KEYS}, 'cause': cause,
                'file_kind': 'source', 'place': fingerprint(at), 'repeat': fingerprint(f'{at}:{row["problem"]}')}

    def ticket_file(self, number, text, unit='u', folder=None):
        write_text((folder or self.repo) / '.anomaly' / unit / 'tickets' / f'{number}-work.md', text)

    def label_row(self, one, kind, by='model'):
        value = 'weak-test' if kind == 'cause' else 'spec'
        return files.dump({'id': one, 'kind': kind, 'value': value, 'by': by, **({'model': 'sonnet'} if by == 'model' else {})})

    def home_labels(self, *rows):
        files.write_lines(self.home / 'finding-labels.jsonl', list(rows))

    def pending_labels(self, *rows):
        self.pending().parent.mkdir(parents=True, exist_ok=True)
        files.write_lines(self.pending(), list(rows))

    def batch(self, kind, *extra, target=None):
        target = target or (self.root / ('batch.txt' if kind == 'cause' else 'packets'))
        return run_cli('raised', 'batch', kind, '--out', str(target), *extra, '--home', str(self.home))

    def cause_rows(self, path):
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.startswith('{')]

    def packets(self, folder):
        return [path.read_text(encoding='utf-8') for path in sorted(folder.iterdir()) if path.name != 'rules.md']

    def batch_ready(self):
        self.in_project()
        self.know_session()

    def test_a_cause_batch_leaves_out_a_model_label_and_an_unlabelled_reviewer_cause_below_a_header_of_the_causes(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a', lens='docs', severity='Low', round=2), self.raised_row('b'),
                        self.raised_row('c'), self.raised_row('d'), self.raised_row('e'),
                        causes={'d': 'layout', 'e': 'layout'})
        self.home_labels(self.label_row('b', 'cause'), self.label_row('c', 'origin'),
                         self.label_row('e', 'cause', by='hand'))
        code, out, err = self.batch('cause')
        self.assertEqual((code, err), (0, ''))
        path = self.root / 'batch.txt'
        text = path.read_text(encoding='utf-8')
        header = text.partition('\n{')[0]
        for cause, meaning in constants.RAISED_CAUSES.items():
            self.assertIn(cause, header)
            self.assertIn(meaning, header)
        rows = sorted(self.cause_rows(path), key=lambda row: row['id'])
        self.assertEqual([row['id'] for row in rows], ['a', 'c', 'e'])
        self.assertTrue({'id', 'lens', 'severity', 'round', 'at', 'problem', 'fix'} <= set(rows[0]), rows[0])
        self.assertEqual({key: rows[0][key] for key in ('lens', 'severity', 'round', 'at', 'problem', 'fix')},
                         {'lens': 'docs', 'severity': 'Low', 'round': 2, 'at': 'src/a.py:3',
                          'problem': 'problem of a', 'fix': 'fix of a'})

    def test_a_cause_batch_holds_a_row_that_is_not_split_yet_and_still_holds_its_own_text(self):
        self.batch_ready()
        self.write_old(self.raised_row('a'))
        code, out, err = self.batch('cause')
        self.assertEqual((code, out.strip(), err), (0, '1', ''))
        self.assertEqual([row['problem'] for row in self.cause_rows(self.root / 'batch.txt')], ['problem of a'])

    def test_a_cause_batch_holds_100_rows_and_a_limit_caps_it(self):
        self.batch_ready()
        ids = [f'r{number:03d}' for number in range(101)]
        self.store_rows(*[self.raised_row(one) for one in ids])
        self.assertEqual(self.batch('cause')[0], 0)
        batch = [row['id'] for row in self.cause_rows(self.root / 'batch.txt')]
        self.assertEqual((len(batch), len(set(batch) & set(ids))), (100, 100))
        self.assertEqual(self.batch('cause', '--limit', '3', target=self.root / 'three.txt')[0], 0)
        self.assertEqual([row['id'] for row in self.cause_rows(self.root / 'three.txt')], batch[:3])

    def test_a_cause_batch_is_drawn_from_the_whole_file_and_is_the_same_whatever_the_file_order(self):
        self.batch_ready()
        rows = [self.raised_row(f'{part}{number:02d}') for part in ('early', 'late') for number in range(50)]
        batches = []
        for name, stored in (('one.txt', rows), ('two.txt', rows[::-1])):
            self.store_rows(*stored)
            self.assertEqual(self.batch('cause', '--limit', '20', target=self.root / name)[0], 0)
            batches.append([row['id'] for row in self.cause_rows(self.root / name)])
        for part in ('early', 'late'):
            self.assertGreaterEqual(sum(one.startswith(part) for one in batches[0]), 5, batches[0])
        self.assertEqual(batches[0], batches[1])

    def test_batch_and_hand_sample_read_the_text_by_id_and_pass_over_an_id_with_no_text(self):
        self.batch_ready()
        self.ticket_file('04', 'Ticket four\n')
        self.store_rows(self.raised_row('idaaa'), self.raised_row('idbare'), self.raised_row('idccc', line=9))
        texts = self.text_rows()
        files.write_lines(self.home / 'raised-text.jsonl',
                          [files.dump(row) for row in texts[::-1] if row['id'] != 'idbare'])
        self.assertEqual(self.batch('cause')[0], 0)
        batch = self.cause_rows(self.root / 'batch.txt')
        self.assertEqual(sorted((row['id'], row['at'], row['problem']) for row in batch),
                         [('idaaa', 'src/a.py:3', 'problem of idaaa'), ('idccc', 'src/a.py:9', 'problem of idccc')])
        self.assertEqual(self.batch('origin')[0], 0)
        (packet,) = self.packets(self.root / 'packets')
        self.assertIn('src/a.py:9 — problem of idccc — fix: fix of idccc', packet)
        self.assertNotIn('idbare', packet)
        code, out, err = self.hand_run('hand-sample')
        self.assertEqual((code, out.strip(), err), (0, '2', ''))
        self.assertNotIn('idbare', self.hand_file().read_text(encoding='utf-8'))

    def test_an_origin_batch_holds_5_packets_and_a_limit_caps_it(self):
        self.batch_ready()
        numbers = [f'{number:02d}' for number in range(1, 7)]
        self.store_rows(*[self.raised_row(f'r{number}', ticket=number) for number in numbers])
        for number in numbers:
            self.ticket_file(number, f'Ticket {number}\n')
        self.assertEqual(self.batch('origin')[0], 0)
        self.assertEqual(len(self.packets(self.root / 'packets')), 5)
        self.assertEqual(self.batch('origin', '--limit', '2', target=self.root / 'two')[0], 0)
        self.assertEqual(len(self.packets(self.root / 'two')), 2)

    def test_an_origin_packet_holds_the_ticket_text_and_each_row_without_an_origin_label_with_a_reviewer_cause_or_not(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a', lens='docs', severity='Low', round=2), self.raised_row('b'),
                        self.raised_row('c', path='src/c.py', line=9), self.raised_row('d', ticket='05'),
                        self.raised_row('e', ticket='06'), causes={'a': 'layout', 'd': 'layout'})
        self.home_labels(self.label_row('b', 'origin'), self.label_row('c', 'cause'), self.label_row('e', 'origin'))
        text = 'Ticket four\nline two\n'
        self.ticket_file('04', text)
        self.ticket_file('05', 'Ticket five\n')
        self.ticket_file('06', 'Ticket six\n')
        self.assertEqual(self.batch('origin')[0], 0)
        folder = self.root / 'packets'
        rules = (folder / 'rules.md').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r'^\d\. `(\w+)`', rules, re.M), list(constants.RAISED_ORIGINS))
        self.assertIsNotNone(raised_label.parse_label('f1 · origin: spec · sure · AC-1 · alt: none'))
        self.assertIn('<finding id> · origin: <value> · <sure|unsure> · <evidence> · alt: <value|none>', rules)
        packets = self.packets(folder)
        self.assertEqual(len(packets), 2)
        four = next(packet for packet in packets if 'Ticket four' in packet)
        five = next(packet for packet in packets if 'Ticket five' in packet)
        self.assertIn(text, four)
        self.assertIn('a · docs · Low · r2 · src/a.py:3 — problem of a — fix: fix of a', four)
        self.assertIn('c · code · High · r1 · src/c.py:9 — problem of c — fix: fix of c', four)
        self.assertNotIn('problem of b', four)
        self.assertIn('d · code · High · r1 · src/a.py:3 — problem of d — fix: fix of d', five)
        self.assertNotIn('problem of a', five)

    def test_the_ticket_file_is_found_in_the_cwd_first_folder_of_the_metrics_row_of_the_session(self):
        self.in_project()
        elsewhere = self.root / 'elsewhere'
        write_metrics_rows(self.home, [metrics_row(SID, '2026-10-01', cwd=str(elsewhere))])
        self.store_rows(self.raised_row('a'), self.raised_row('b', session='no-metrics-row', unit='v'))
        self.ticket_file('04', 'Found here\n', folder=elsewhere)
        self.ticket_file('04', 'Hidden\n', unit='v', folder=elsewhere)
        self.assertEqual(self.batch('origin')[0], 0)
        packets = self.packets(self.root / 'packets')
        self.assertEqual(len(packets), 1)
        self.assertIn('Found here', packets[0])
        self.assertNotIn('Hidden', packets[0])

    def test_an_origin_batch_writes_into_an_existing_empty_folder(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a'))
        self.ticket_file('04', 'Ticket four\n')
        folder = self.root / 'packets'
        folder.mkdir()
        self.assertEqual(self.batch('origin')[0], 0)
        self.assertTrue((folder / 'rules.md').is_file())
        self.assertEqual(len(self.packets(folder)), 1)

    def test_a_row_whose_ticket_is_not_a_number_gives_no_packet(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a'), self.raised_row('b', ticket='*'))
        self.ticket_file('04', 'Ticket four\n')
        self.assertEqual(self.batch('origin')[0], 0)
        packets = self.packets(self.root / 'packets')
        self.assertEqual(len(packets), 1)
        self.assertNotIn('problem of b', packets[0])

    def test_a_row_with_no_ticket_or_no_ticket_file_gives_no_packet(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a'), self.raised_row('b', ticket='05'),
                        self.raised_row('c', unit='', ticket=''))
        self.ticket_file('04', 'Ticket four\n')
        self.assertEqual(self.batch('origin')[0], 0)
        packets = self.packets(self.root / 'packets')
        self.assertEqual(len(packets), 1)
        self.assertIn('Ticket four', packets[0])
        self.assertNotIn('problem of b', packets[0])
        self.assertNotIn('problem of c', packets[0])

    def test_a_ticket_file_that_cannot_be_read_gives_no_packet_and_is_counted(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a'), self.raised_row('b', ticket='05'), self.raised_row('c', ticket='06'))
        self.ticket_file('04', 'Ticket four\n')
        (self.repo / '.anomaly' / 'u' / 'tickets' / '05-work.md').mkdir(parents=True)
        (self.repo / '.anomaly' / 'u' / 'tickets' / '06-work.md').mkdir(parents=True)
        code, out, err = self.batch('origin')
        self.assertEqual((code, err), (0, ''))
        packets = self.packets(self.root / 'packets')
        self.assertEqual(len(packets), 1)
        self.assertIn('Ticket four', packets[0])
        self.assertRegex(out, r'(?i)(unreadable|unread|skipped)\D*2|2\D*(unreadable|unread|skipped)')

    def test_a_cause_batch_puts_the_rows_with_a_hand_cause_label_first(self):
        self.batch_ready()
        self.store_rows(*[self.raised_row(one) for one in 'abcd'])
        self.home_labels(self.label_row('b', 'cause', by='hand'), self.label_row('c', 'origin', by='hand'),
                         self.label_row('d', 'cause', by='hand'))
        self.assertEqual(self.batch('cause')[0], 0)
        batch = [row['id'] for row in self.cause_rows(self.root / 'batch.txt')]
        self.assertEqual((set(batch[:2]), set(batch[2:])), ({'b', 'd'}, {'a', 'c'}))

    def test_an_origin_batch_gives_a_ticket_the_same_place_however_many_findings_it_has(self):
        self.batch_ready()
        numbers = [f'{number:02d}' for number in range(1, 9)]
        rows = [self.raised_row(f'r{number}', ticket=number) for number in numbers]
        for number in numbers:
            self.ticket_file(number, f'Ticket {number}\n')
        def order(name):
            self.assertEqual(self.batch('origin', '--limit', '8', target=self.root / name)[0], 0)
            return [re.search(r'Ticket (\d\d)', packet)[1] for packet in self.packets(self.root / name)]
        self.store_rows(*rows)
        before = order('one')
        self.assertEqual(sorted(before), numbers)
        self.store_rows(*rows, *[self.raised_row(f'more{number}', ticket=before[-1]) for number in range(30)])
        self.assertEqual(order('many'), before)

    def test_an_origin_batch_puts_the_ticket_of_a_row_with_a_hand_origin_label_first(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a'), self.raised_row('b', ticket='05'), self.raised_row('c', ticket='06'))
        self.home_labels(self.label_row('a', 'cause', by='hand'), self.label_row('c', 'origin', by='hand'))
        for number, name in (('04', 'four'), ('05', 'five'), ('06', 'six')):
            self.ticket_file(number, f'Ticket {name}\n')
        self.assertEqual(self.batch('origin', '--limit', '1')[0], 0)
        packets = self.packets(self.root / 'packets')
        self.assertEqual(len(packets), 1)
        self.assertIn('Ticket six', packets[0])

    def test_a_cause_batch_leaves_out_a_row_with_a_model_cause_label_in_the_pending_file(self):
        self.batch_ready()
        self.store_rows(*[self.raised_row(one) for one in 'abc'])
        self.pending_labels(self.label_row('a', 'cause'), self.label_row('b', 'origin'))
        self.assertEqual(self.batch('cause')[0], 0)
        self.assertEqual(sorted(row['id'] for row in self.cause_rows(self.root / 'batch.txt')), ['b', 'c'])

    def test_an_origin_batch_leaves_out_a_row_with_a_model_origin_label_in_the_pending_file(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a'), self.raised_row('b', ticket='05'))
        self.pending_labels(self.label_row('a', 'origin'), self.label_row('b', 'cause'))
        self.ticket_file('04', 'Ticket four\n')
        self.ticket_file('05', 'Ticket five\n')
        self.assertEqual(self.batch('origin')[0], 0)
        packets = self.packets(self.root / 'packets')
        self.assertEqual(len(packets), 1)
        self.assertIn('Ticket five', packets[0])

    def test_batch_refuses_a_limit_that_is_not_a_whole_number_of_1_or_more_an_out_file_and_an_out_folder_with_files(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a'))
        self.ticket_file('04', 'Ticket four\n')
        for kind in ('cause', 'origin'):
            self.assertEqual(self.batch(kind, target=self.root / f'{kind}-ok')[0], 0)
            for limit in ('0', '-1', 'abc', '1.5'):
                with self.subTest(kind=kind, limit=limit):
                    target = self.root / f'{kind}-{limit}'
                    code, out, err = self.batch(kind, '--limit', limit, target=target)
                    self.assertEqual((code, out), (2, ''))
                    self.assertNotIn('Traceback', err)
                    self.assertFalse(target.exists())
        taken = self.root / 'taken.txt'
        write_text(taken, 'kept\n')
        full = self.root / 'full'
        write_text(full / 'old.txt', 'kept\n')
        for kind, target in (('cause', taken), ('origin', taken), ('origin', full)):
            with self.subTest(kind=kind, target=target.name):
                code, out, err = self.batch(kind, target=target)
                self.assertEqual((code, out), (2, ''))
                self.assertNotIn('Traceback', err)
        self.assertEqual(taken.read_text(encoding='utf-8'), 'kept\n')
        self.assertEqual([path.name for path in full.iterdir()], ['old.txt'])

    def test_batch_with_nothing_to_label_prints_0_and_writes_nothing(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a'), self.raised_row('b', ticket='05'))
        self.home_labels(self.label_row('a', 'cause'), self.label_row('b', 'cause'))
        self.assertEqual(self.batch('cause'), (0, '0\n', ''))
        self.assertFalse((self.root / 'batch.txt').exists())
        self.assertEqual(self.batch('origin'), (0, '0\n', ''))
        self.assertFalse((self.root / 'packets').exists())

    def hand_file(self):
        return self.repo / '.anomaly' / 'raised' / 'hand-labels.md'

    def hand_run(self, command):
        return run_cli('raised', command, '--home', str(self.home))

    def hand_ready(self, *ids, **fields):
        self.batch_ready()
        self.store_rows(*[self.raised_row(one, **fields) for one in ids])
        self.ticket_file('04', 'Ticket four\n')

    def hand_sample(self, *ids, **fields):
        self.hand_ready(*ids, **fields)
        code, out, err = self.hand_run('hand-sample')
        self.assertEqual((code, err), (0, ''))
        return self.hand_file().read_text(encoding='utf-8')

    def fill(self, text, one, cause='', origin=''):
        """`text` with the empty `cause:` and `origin:` lines of the block of `one` (the first lines of that name after
        its id) given the values; an empty value leaves the line empty."""
        for field, value in (('origin', origin), ('cause', cause)):
            found = re.compile(rf'(?m)^(.*\b{field}:)[ \t]*$').search(text, text.index(one))
            text = text[:found.end(1)] + (f' {value}' if value else '') + text[found.end(1):]
        return text

    def hand_rows(self, path=None):
        path = path or self.home / 'finding-labels.jsonl'
        if not path.exists():
            return []
        rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
        return sorted((row['id'], row['kind'], row['value'], row['by']) for row in rows if row.get('by') == 'hand')

    def test_hand_sample_writes_a_block_of_each_field_for_a_row_with_a_ticket_file_and_no_hand_label(self):
        self.batch_ready()
        self.ticket_file('04', 'Ticket four\n')
        self.store_rows(
            self.raised_row('idaaa', lens='docs', severity='Low', round=7, path='src/q.py', line=42,
                            problem='the first odd thing'),
            self.raised_row('idbbb', ticket='05', problem='no ticket file'),
            self.raised_row('idccc', ticket='', problem='no ticket at all'),
            self.raised_row('idddd', problem='labelled by hand'))
        self.home_labels(self.label_row('idddd', 'cause', by='hand'), self.label_row('idddd', 'origin', by='hand'))
        code, out, err = self.hand_run('hand-sample')
        self.assertEqual((code, err), (0, ''))
        self.assertRegex(out, r'(?<!\d)1(?!\d)')
        text = self.hand_file().read_text(encoding='utf-8')
        for fact in ('idaaa', 'docs', 'Low', '7', 'src/q.py:42', '04-work.md', 'the first odd thing'):
            self.assertIn(fact, text)
        for gone in ('idbbb', 'idccc', 'idddd'):
            self.assertNotIn(gone, text)
        self.assertEqual(len(re.findall(r'(?m)^.*\bcause:[ \t]*$', text)), 1)
        self.assertEqual(len(re.findall(r'(?m)^.*\borigin:[ \t]*$', text)), 1)

    def test_hand_sample_holds_30_rows_at_most(self):
        ids = [f'id{number:03d}' for number in range(31)]
        self.hand_ready(*ids)
        code, out, err = self.hand_run('hand-sample')
        self.assertEqual((code, err), (0, ''))
        self.assertRegex(out, r'(?<!\d)30(?!\d)')
        text = self.hand_file().read_text(encoding='utf-8')
        self.assertEqual(sum(one in text for one in ids), 30)
        self.assertEqual(len(re.findall(r'(?m)^.*\bcause:[ \t]*$', text)), 30)

    def test_hand_sample_is_drawn_from_the_whole_file(self):
        text = self.hand_sample(*[f'{part}{number:02d}' for part in ('early', 'late') for number in range(50)])
        for part in ('early', 'late'):
            self.assertGreaterEqual(len(set(re.findall(rf'{part}\d\d', text))), 8, text)

    def test_hand_sample_takes_the_findings_with_a_reviewer_cause_first_each_group_in_hash_order_and_writes_no_cause(self):
        def by_hash(names):
            return sorted(names, key=lambda name: hashlib.sha256(name.encode('utf-8')).hexdigest())

        ids = [f'id{number:03d}' for number in range(40)]
        named = by_hash(ids)[-5:]   # the last of the hash order: a plain sample of 30 holds none of them
        self.batch_ready()
        self.store_rows(*[self.raised_row(one) for one in ids], causes=dict.fromkeys(named, 'race-order'))
        self.ticket_file('04', 'Ticket four\n')
        code, out, err = self.hand_run('hand-sample')
        self.assertEqual((code, out.strip(), err), (0, '30', ''))
        blocks = re.split(r'(?m)^## ', self.hand_file().read_text(encoding='utf-8'))[1:]
        self.assertEqual([block.split('\n')[0] for block in blocks],
                         named + by_hash(set(ids) - set(named))[:25])
        for block in blocks:
            self.assertRegex(block, r'(?m)^cause:[ \t]*$')
            self.assertNotIn('race-order', block)

    def test_hand_sample_refuses_when_the_file_exists_and_with_no_row_prints_0_and_writes_no_file(self):
        self.hand_sample('idaaa')
        before = self.hand_file().read_bytes()
        assert_cli_error(self, self.hand_run('hand-sample'), str(self.hand_file()))
        self.assertEqual(self.hand_file().read_bytes(), before)
        self.hand_file().unlink()
        self.store_rows(self.raised_row('idaaa', ticket='05'))
        code, out, err = self.hand_run('hand-sample')
        self.assertEqual((code, out.strip(), err), (0, '0', ''))
        self.assertFalse(self.hand_file().exists())

    def test_hand_apply_stores_a_hand_cause_and_origin_for_a_full_block_and_skips_and_counts_a_half_filled_one(self):
        text = self.hand_sample('idaaa', 'idbbb', 'idccc')
        text = self.fill(text, 'idaaa', 'weak-test', 'spec')
        text = self.fill(text, 'idbbb', 'layout', '')
        unknown = '\n## idzzz\ncause: layout\norigin: test\n'   # a filled block of an id that is no stored finding
        write_text(self.hand_file(), 'cause: layout\n' + text + unknown)   # a field line above the first block is no block's
        code, out, err = self.hand_run('hand-apply')
        self.assertEqual((code, err), (0, ''))
        self.assertRegex(out, r'(?i)skipped\D*3|3\D*skipped')
        self.assertEqual(self.hand_rows(), [('idaaa', 'cause', 'weak-test', 'hand'), ('idaaa', 'origin', 'spec', 'hand')])

    def test_hand_apply_refuses_the_whole_file_naming_the_block_and_a_value_outside_the_lists(self):
        text = self.hand_sample('idaaa', 'idbbb')
        good = self.fill(text, 'idaaa', 'weak-test', 'spec')
        for cause, origin, bad in (('brief-x', 'spec', 'brief-x'), ('layout', 'layout', 'layout'),
                                   ('spec', 'spec', 'spec')):
            with self.subTest(cause=cause, origin=origin):
                write_text(self.hand_file(), self.fill(good, 'idbbb', cause, origin))
                result = self.hand_run('hand-apply')
                assert_cli_error(self, result, 'idbbb', bad)
                self.assertNotIn('idaaa', result[2])
                self.assertEqual(self.hand_rows(), [])
                self.assertFalse((self.home / 'finding-labels.jsonl').exists())
        for second, bad in (('brief-x', 'brief-x'), ('weak-test', 'twice')):
            with self.subTest(second=second):
                twice = self.fill(good, 'idbbb', 'layout', 'test').replace('cause: layout', f'cause: layout\ncause: {second}')
                write_text(self.hand_file(), twice)
                result = self.hand_run('hand-apply')
                assert_cli_error(self, result, 'idbbb', bad)
                self.assertEqual(self.hand_rows(), [])

    def test_hand_sample_leaves_out_a_row_whose_session_has_no_folder_or_whose_ticket_is_no_number_of_two_digits(self):
        self.batch_ready()
        self.ticket_file('04', 'Ticket four\n')
        self.store_rows(self.raised_row('idaaa'), self.raised_row('idbbb', session='other'),
                        self.raised_row('idccc', ticket='4'), self.raised_row('idddd', ticket='*'))
        code, out, err = self.hand_run('hand-sample')
        self.assertEqual((code, out.strip(), err), (0, '1', ''))
        text = self.hand_file().read_text(encoding='utf-8')
        self.assertIn('idaaa', text)
        for gone in ('idbbb', 'idccc', 'idddd'):
            self.assertNotIn(gone, text)

    def test_hand_apply_stores_nothing_for_a_kind_that_has_a_hand_label_and_a_second_apply_adds_no_row(self):
        text = self.hand_sample('idaaa')
        self.home_labels(self.label_row('idaaa', 'cause', by='hand'))
        write_text(self.hand_file(), self.fill(text, 'idaaa', 'layout', 'test'))
        code, out, err = self.hand_run('hand-apply')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.hand_rows(), [('idaaa', 'cause', 'weak-test', 'hand'), ('idaaa', 'origin', 'test', 'hand')])
        path = self.home / 'finding-labels.jsonl'
        before = self.bytes_of(path)
        code, out, err = self.hand_run('hand-apply')
        self.assertEqual((code, err), (0, ''))
        self.assertRegex(out, r'(?i)skipped\D*[1-9]|[1-9]\D*skipped')
        self.assertEqual(self.bytes_of(path), before)

    def test_hand_apply_with_a_read_only_home_puts_the_hand_rows_in_the_pending_file_once(self):
        text = self.hand_sample('idaaa')
        write_text(self.hand_file(), self.fill(text, 'idaaa', 'race-order', 'slice'))
        self.read_only_home()
        code, out, err = self.hand_run('hand-apply')
        self.assertEqual((code, err), (0, ''))
        before = self.bytes_of(self.pending())
        code, out, err = self.hand_run('hand-apply')
        os.chmod(self.home, 0o755)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.hand_rows(self.pending()),
                         [('idaaa', 'cause', 'race-order', 'hand'), ('idaaa', 'origin', 'slice', 'hand')])
        self.assertEqual(self.bytes_of(self.pending()), before)
        self.assertFalse((self.home / 'finding-labels.jsonl').exists())

    def test_hand_apply_with_the_pending_lock_held_after_the_wait_is_refused_and_writes_nothing(self):
        text = self.hand_sample('idaaa')
        write_text(self.hand_file(), self.fill(text, 'idaaa', 'race-order', 'slice'))
        lock = self.repo / '.anomaly' / 'raised' / 'pending.lock'
        lock.write_text('another run', encoding='utf-8')
        self.read_only_home()
        with mock.patch.object(constants, 'METRICS_LOCK_WAIT_SECONDS', 0.2):
            result = self.hand_run('hand-apply')
        os.chmod(self.home, 0o755)
        assert_cli_error(self, result, str(lock))
        self.assertFalse(self.pending().exists())
        self.assertFalse((self.home / 'finding-labels.jsonl').exists())
        self.assertEqual(lock.read_text(encoding='utf-8'), 'another run')

    def test_hand_apply_with_a_writable_home_skips_a_kind_that_waits_as_a_hand_row_in_the_pending_file(self):
        text = self.hand_sample('idaaa', 'idbbb')
        broken = files.dump({'id': 'idbbb', 'kind': 'cause', 'value': 'no-such-cause', 'by': 'hand'})
        self.pending_labels(self.label_row('idaaa', 'cause', by='hand'), broken)   # a broken pending row blocks nothing
        text = self.fill(self.fill(text, 'idaaa', 'race-order', 'slice'), 'idbbb', 'layout', 'test')
        write_text(self.hand_file(), text)
        code, out, err = self.hand_run('hand-apply')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.hand_rows(), [('idaaa', 'origin', 'slice', 'hand'), ('idbbb', 'cause', 'layout', 'hand'),
                                            ('idbbb', 'origin', 'test', 'hand')])

    def test_hand_apply_with_a_writable_home_and_the_pending_lock_held_after_the_wait_is_refused_and_writes_nothing(self):
        text = self.hand_sample('idaaa')
        write_text(self.hand_file(), self.fill(text, 'idaaa', 'race-order', 'slice'))
        lock = self.repo / '.anomaly' / 'raised' / 'pending.lock'
        lock.write_text('another run', encoding='utf-8')
        with mock.patch.object(constants, 'METRICS_LOCK_WAIT_SECONDS', 0.2):
            result = self.hand_run('hand-apply')
        assert_cli_error(self, result, str(lock))
        self.assertFalse((self.home / 'finding-labels.jsonl').exists())

    def test_hand_apply_with_a_read_only_home_skips_a_kind_that_home_has_as_a_hand_label(self):
        text = self.hand_sample('idaaa')
        self.home_labels(self.label_row('idaaa', 'cause', by='hand'))
        write_text(self.hand_file(), self.fill(text, 'idaaa', 'race-order', 'slice'))
        self.read_only_home()
        code, out, err = self.hand_run('hand-apply')
        os.chmod(self.home, 0o755)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.hand_rows(self.pending()), [('idaaa', 'origin', 'slice', 'hand')])

    LINK_LINE = 'a link, not a proof: tokens and dollars are unit averages'

    def report(self):
        code, out, err = run_cli('raised', 'report', '--home', str(self.home))
        self.assertEqual((code, err), (0, ''))
        return out

    def figure(self, out, label):
        """The first whole number after `label` at the start of a line of the report; 0 when no line starts so."""
        found = re.search(rf'^{re.escape(label)}[^\d\n]*(\d+)', out, re.M)
        return int(found[1]) if found else 0

    def label_of(self, one, kind, value, by):
        return files.dump({'id': one, 'kind': kind, 'value': value, 'by': by, **({'model': 'sonnet'} if by == 'model' else {})})

    def test_the_report_with_no_stored_row_prints_one_line_and_exits_0_whether_the_file_is_missing_or_empty(self):
        self.batch_ready()
        for state in ('missing', 'empty'):
            with self.subTest(state=state):
                if state == 'empty':
                    self.store_rows()
                code, out, err = run_cli('raised', 'report', '--home', str(self.home))
                self.assertEqual((code, out.strip(), err), (0, 'raised report: no rows', ''))
        self.home_labels(self.label_of('a', 'cause', 'layout', 'hand'))
        self.assertEqual(self.report().strip(), 'raised report: no rows')

    def test_the_report_counts_rows_by_lens_severity_round_and_outcome(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a', lens='code', severity='High', round=1, outcome='fixed'),
                        self.raised_row('b', lens='code', severity='Low', round=1, outcome='held'),
                        self.raised_row('c', lens='docs', severity='Medium', round=2, outcome='rejected'),
                        self.raised_row('d', lens='docs', severity='High', round=3, outcome='unknown'),
                        self.raised_row('e', lens='test', severity='Nit', round=1, outcome='fixed'))
        out = self.report()
        self.assertEqual(self.figure(out, 'rows'), 5)
        self.assertEqual([self.figure(out, f'lens {name}') for name in ('code', 'docs', 'test')], [2, 2, 1])
        self.assertEqual([self.figure(out, f'severity {name}') for name in ('High', 'Medium', 'Low', 'Nit')],
                         [2, 1, 1, 1])
        self.assertEqual((self.figure(out, 'round 1'), self.figure(out, 'round later')), (3, 2))
        self.assertEqual([self.figure(out, f'outcome {name}') for name in ('fixed', 'held', 'rejected', 'unknown')],
                         [2, 1, 1, 1])

    def test_the_report_reads_every_stored_row_with_no_cap(self):
        self.batch_ready()
        self.store_rows(*[self.raised_row(f'r{number}') for number in range(130)])
        out = self.report()
        self.assertEqual((self.figure(out, 'rows'), self.figure(out, 'lens code')), (130, 130))

    def test_the_report_counts_causes_the_share_of_other_origins_and_the_rows_that_can_and_cannot_get_an_origin(self):
        self.batch_ready()
        self.ticket_file('04', '# 04: work\nStatus: done\n')
        self.store_rows(self.raised_row('a'), self.raised_row('b'), self.raised_row('c'),
                        self.raised_row('d', ticket=''), self.raised_row('e', ticket=''),
                        self.raised_row('f', ticket='05'), self.raised_row('g'))
        self.home_labels(self.label_of('a', 'cause', 'weak-test', 'model'), self.label_of('a', 'origin', 'spec', 'model'),
                         self.label_of('b', 'cause', 'other', 'model'), self.label_of('b', 'origin', 'spec', 'model'),
                         self.label_of('c', 'cause', 'other', 'model'), self.label_of('d', 'cause', 'layout', 'model'))
        out = self.report()
        self.assertEqual([self.figure(out, f'cause {name}') for name in ('weak-test', 'other', 'layout')], [1, 2, 1])
        self.assertEqual(self.figure(out, 'other share'), 50)
        self.assertEqual(self.figure(out, 'no cause label'), 3)
        self.assertEqual((self.figure(out, 'origin spec'), self.figure(out, 'origin test')), (2, 0))
        self.assertEqual((self.figure(out, 'can get origin'), self.figure(out, 'cannot get origin')), (4, 3))

    def test_a_hand_label_beats_a_reviewer_cause_which_beats_a_model_label_whatever_order_or_file_and_no_key_is_none(self):
        self.batch_ready()
        self.ticket_file('04', '# 04: work\nStatus: done\n')
        self.store_rows(*[self.raised_row(one) for one in 'abcdefg'],
                        causes={'a': 'race-order', 'c': 'race-order', 'd': 'race-order', 'e': 'race-order'})
        stored = self.rows()
        # `f` and `g` are rows not split yet: they have no `cause` key
        self.write_old(*stored[:5], self.raised_row('f'), self.raised_row('g'))
        self.home_labels(self.label_of('d', 'cause', 'layout', 'model'), self.label_of('f', 'cause', 'other', 'model'),
                         self.label_of('a', 'cause', 'layout', 'model'), self.label_of('a', 'cause', 'weak-test', 'hand'),
                         self.label_of('b', 'cause', 'weak-test', 'hand'), self.label_of('b', 'cause', 'layout', 'model'),
                         self.label_of('c', 'cause', 'layout', 'model'),
                         self.label_of('a', 'origin', 'spec', 'model'), self.label_of('a', 'origin', 'test', 'hand'),
                         self.label_of('b', 'origin', 'test', 'hand'), self.label_of('b', 'origin', 'spec', 'model'),
                         self.label_of('c', 'origin', 'spec', 'model'))
        self.pending_labels(self.label_of('c', 'cause', 'duplicate', 'hand'), self.label_of('c', 'origin', 'slice', 'hand'))
        out = self.report()
        self.assertEqual([self.figure(out, f'cause {name}')
                          for name in ('weak-test', 'duplicate', 'race-order', 'other', 'layout')], [2, 1, 2, 1, 0])
        self.assertEqual(self.figure(out, 'no cause label'), 1)
        self.assertEqual([self.figure(out, f'origin {name}') for name in ('test', 'slice', 'spec')], [2, 1, 0])

    def test_a_pending_label_row_counts_only_when_home_holds_none_of_its_id_kind_and_giver(self):
        self.batch_ready()
        self.store_rows(self.raised_row('p1'), self.raised_row('p2'), self.raised_row('p3'))
        self.home_labels(self.label_of('p1', 'cause', 'weak-test', 'model'), self.label_of('p3', 'cause', 'layout', 'model'))
        self.pending_labels(self.label_of('p1', 'cause', 'layout', 'model'), self.label_of('p2', 'cause', 'layout', 'model'),
                            self.label_of('p3', 'cause', 'duplicate', 'hand'))
        out = self.report()
        self.assertEqual([self.figure(out, f'cause {name}') for name in ('weak-test', 'layout', 'duplicate')], [1, 1, 1])
        self.assertEqual(self.figure(out, 'no cause label'), 0)

    def test_the_report_prints_the_agreement_with_the_hand_and_labels_unchecked_for_each_giver_and_kind_apart(self):
        self.batch_ready()
        ids = [f'r{number:02d}' for number in range(30)]
        reviewer_line, agent_line = 'cause, reviewer: labels unchecked', 'cause, label agent: labels unchecked'
        origin_line = 'origin: labels unchecked'

        # (both, agree) of the reviewer, the label agent and the origins; None for a giver that named no cause
        scenarios = (((30, 23), (30, 24), (30, 24), [reviewer_line]),
                     ((30, 24), (30, 23), (30, 23), [agent_line, origin_line]),
                     ((29, 29), (30, 30), (30, 30), [reviewer_line]),
                     ((30, 30), (29, 29), (29, 29), [agent_line, origin_line]),
                     (None, None, (30, 30), []))
        for reviewer, agent, origin, unchecked in scenarios:
            with self.subTest(reviewer=reviewer, agent=agent, origin=origin):
                causes = {}
                if reviewer:
                    causes = {one: 'weak-test' if number < reviewer[1] else 'layout'
                              for number, one in enumerate(ids[:reviewer[0]])}
                self.store_rows(*[self.raised_row(one) for one in ids], causes=causes)
                rows = [self.label_of(one, 'cause', 'weak-test', 'hand') for one in ids]
                if agent:
                    rows += [self.label_of(one, 'cause', 'weak-test' if number < agent[1] else 'layout', 'model')
                             for number, one in enumerate(ids[:agent[0]])]
                for number, one in enumerate(ids[:origin[0]]):
                    rows += [self.label_of(one, 'origin', 'spec', 'hand'),
                             self.label_of(one, 'origin', 'spec' if number < origin[1] else 'test', 'model')]
                self.home_labels(*rows)
                out = self.report()
                expected = [f'agreement cause, {name} and hand: both {both}, agree {agree}'
                            for name, (both, agree) in (('reviewer', reviewer or (0, 0)), ('label agent', agent or (0, 0)))]
                expected.append(f'agreement origin: both {origin[0]}, agree {origin[1]}')
                self.assertEqual(re.findall(r'(?m)^agreement .*$', out), expected)
                self.assertEqual(sorted(re.findall(r'(?m)^.*labels unchecked$', out)), sorted(unchecked), out)

    def test_the_report_counts_the_causes_each_giver_named_above_the_agreement_lines(self):
        self.batch_ready()
        self.store_rows(*[self.raised_row(one) for one in 'abcde'],
                        causes={'a': 'layout', 'b': 'layout', 'c': 'layout'})
        self.home_labels(*[self.label_of(one, 'cause', 'weak-test', 'model') for one in 'abde'],
                         *[self.label_of(one, 'cause', 'duplicate', 'hand') for one in 'ae'],
                         self.label_of('d', 'origin', 'spec', 'hand'))
        out = self.report()
        line = 'causes given by: reviewer 3, label agent 4, hand 2'
        self.assertIn(line, out.splitlines())
        self.assertLess(out.index(line), out.index('agreement cause'))

    def test_the_report_names_forget_text_and_the_count_only_when_text_is_stored_and_finding_text_is_not_on(self):
        self.batch_ready()
        a, b, c = (self.raised_row(one) for one in 'abc')
        self.store_rows(a, b)
        self.write_old(self.neutral(a), b, c)   # `b` has its text in the row and in the text file, `c` in the row only
        line = 'text stored: 3 findings; remove it with: anomaly raised forget-text --write'
        for key in ('finding_text: off', ''):
            with self.subTest(key=key):
                self.write_profile(key)
                self.assertIn(line, self.report().splitlines())
        self.write_profile('finding_text: on')
        self.assertNotIn('text stored', self.report())
        self.write_profile('finding_text: off')
        (self.home / 'raised-text.jsonl').unlink()
        self.write_old(self.neutral(a))
        self.assertNotIn('text stored', self.report())

    def test_the_report_names_stored_texts_after_the_no_rows_line_and_0_of_them_for_a_leftover_tmp_file_alone(self):
        self.batch_ready()
        self.write_profile('finding_text: off')
        line = 'text stored: {} findings; remove it with: anomaly raised forget-text --write'
        row = self.raised_row('a')
        self.store_rows(row, self.raised_row('b'))
        (self.home / 'raised-findings.jsonl').unlink()
        self.assertEqual(self.report().splitlines(), ['raised report: no rows', line.format(2)])
        (self.home / 'raised-text.jsonl').unlink()
        self.write_old(self.neutral(row))
        for name in ('raised-text.jsonl.tmp', 'raised-findings.jsonl.tmp'):
            with self.subTest(name):
                write_text(self.home / name, files.dump(row) + '\n')
                self.assertIn(line.format(0), self.report().splitlines())
                (self.home / name).unlink()

    def test_the_report_prints_every_count_when_the_text_file_cannot_be_read(self):
        self.batch_ready()
        self.write_profile('finding_text: off')
        self.store_rows(self.raised_row('a'))
        (self.home / 'raised-text.jsonl').write_bytes(b'\xff\n')
        lines = self.report().splitlines()
        self.assertIn('rows: 1', lines)
        self.assertRegex(lines[-1], r'^text stored: unknown, it could not be read: .*raised-text\.jsonl')

    def test_the_report_prints_per_cause_and_origin_the_tickets_with_median_rounds_highs_minutes_tokens_and_dollars(self):
        self.in_project()
        units = {'u': ('su', 900, 0.9), 'v': ('sv', 500, 0.5), 'w': ('sw', 9000, 9.0)}
        write_metrics_rows(self.home, [metrics_row(session, '2026-10-01', weighted=weighted, cwd=str(self.repo),
                                                   cost_usd={'total': dollars})
                                       for session, weighted, dollars in units.values()])
        tickets = (('u', '01', 1, 0, ('10:00', '10:10')), ('u', '02', 2, 2, ('11:00', '11:20')),
                   ('u', '03', 9, 7, ('12:00', '13:00')), ('v', '01', 4, 1, ('10:00', '11:30')),
                   ('w', '01', 6, 3, ('10:00', '10:30')))
        for unit, number, high, rounds, _ in tickets:
            self.ticket_file(number, f'# {number}: work\nStatus: done\nMetrics: started 2026-10-01 09:00 · High {high} · '
                                     f'fix rounds {rounds}\n', unit=unit)
        self.work_units(*[self.stage_row(unit, 'build', *span, ticket=number, session=units[unit][0])
                          for unit, number, _, _, span in tickets])
        self.store_rows(self.raised_row('a1', session='su', unit='u', ticket='01'),
                        self.raised_row('a2', session='su', unit='u', ticket='01'),
                        self.raised_row('b', session='su', unit='u', ticket='02'),
                        self.raised_row('c', session='su', unit='u', ticket='03'),
                        self.raised_row('d', session='sv', unit='v', ticket='01'),
                        self.raised_row('e', session='sw', unit='w', ticket='01'),
                        self.raised_row('f', session='su', unit='u', ticket='01'))
        self.home_labels(*[self.label_of(one, 'cause', 'weak-test', 'model') for one in ('a1', 'a2', 'b', 'c', 'd', 'e')],
                         self.label_of('f', 'cause', 'layout', 'model'),
                         self.label_of('a1', 'origin', 'spec', 'model'), self.label_of('b', 'origin', 'spec', 'model'))
        out = self.report()

        def line(header):
            return re.search(rf'^{re.escape(header)}[^\n]*', out, re.M)[0]

        def stat(header, label):
            return float(re.search(rf'{label}[^\d\n]*?([\d,]*\.?\d+)', line(header))[1].replace(',', ''))

        for header, count, rounds, high, minutes, tokens, dollars in (
                ('tickets cause weak-test', 5, 2, 4, 30, 500, 0.5), ('tickets cause layout', 1, 0, 1, 10, 300, 0.3),
                ('tickets origin spec', 2, 1, 1.5, 15, 300, 0.3)):
            with self.subTest(header):
                self.assertEqual(self.figure(out, header), count)
                self.assertEqual([stat(header, label) for label in ('fix rounds', 'High', 'minutes', 'tokens', 'dollars')],
                                 [rounds, high, minutes, tokens, dollars])
        self.assertEqual(out.count(self.LINK_LINE), 1)

    def test_the_report_prints_once_the_subagent_seconds_per_type_summed_over_the_sessions_that_hold_a_row(self):
        self.in_project()
        seconds = {'s1': {'anomaly:code': 100, 'general-purpose': 40}, 's2': {'anomaly:code': 50},
                   's3': {'anomaly:code': 1000}}
        write_metrics_rows(self.home, [metrics_row(session, '2026-10-01', cwd=str(self.repo),
                                                   subagents={'seconds_by_type': by_type})
                                       for session, by_type in seconds.items()] +
                           [metrics_row('s4', '2026-10-01', cwd=str(self.repo))])
        self.store_rows(self.raised_row('a', session='s1'), self.raised_row('b', session='s1'),
                        self.raised_row('c', session='s2'), self.raised_row('d', session='s4'))
        out = self.report()
        self.assertEqual([self.figure(out, f'subagent seconds {name}') for name in ('anomaly:code', 'general-purpose')],
                         [150, 40])
        self.assertEqual(len(re.findall(r'^subagent seconds anomaly:code', out, re.M)), 1)

    def test_the_report_counts_no_label_row_that_breaks_the_rules_of_a_label_row(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a'), self.raised_row('b'), self.raised_row('c'))
        self.home_labels(self.label_of('a', 'cause', 'layout', 'model'), self.label_of('b', 'cause', 'no-such-cause', 'model'),
                         self.label_of('c', 'cause', 'layout', 'robot'), 'not json')
        out = self.report()
        self.assertEqual((self.figure(out, 'cause layout'), self.figure(out, 'no cause label')), (1, 2))

    def test_a_build_line_with_no_start_gives_no_minutes_and_a_ticket_file_that_cannot_be_read_gives_no_counts(self):
        self.batch_ready()
        self.ticket_file('04', '# 04: work\nStatus: done\nMetrics: started 2026-10-01 09:00 · High 2 · fix rounds 1\n')
        self.ticket_file('06', '')
        (self.repo / '.anomaly' / 'u' / 'tickets' / '06-work.md').write_bytes(b'\xff\xfe\x00bad')
        self.work_units({'feature': 'u', 'stage': 'build', 'session': SID, 'ticket': '04', 'started': '', 'ended': ''})
        self.store_rows(self.raised_row('a'), self.raised_row('c', ticket='06'))
        self.home_labels(self.label_of('a', 'cause', 'layout', 'model'), self.label_of('c', 'cause', 'duplicate', 'model'))
        out = self.report()
        self.assertRegex(out, r'(?m)^tickets cause layout: 1 · fix rounds 1 · High 2 · minutes none · ')
        self.assertRegex(out, r'(?m)^tickets cause duplicate: 1 · fix rounds none · High none · ')

    def test_a_label_of_an_id_with_no_stored_row_changes_no_agreement_and_no_ticket_line_means_no_link_line(self):
        self.batch_ready()
        self.store_rows(self.raised_row('a'))
        self.home_labels(self.label_of('ghost', 'cause', 'layout', 'hand'), self.label_of('ghost', 'cause', 'layout', 'model'))
        out = self.report()
        self.assertEqual(re.findall(r'(?m)^agreement cause.*$', out),
                         ['agreement cause, reviewer and hand: both 0, agree 0',
                          'agreement cause, label agent and hand: both 0, agree 0'])
        self.assertNotIn(self.LINK_LINE, out)

    def test_a_pending_model_row_is_left_out_when_home_holds_a_model_row_of_its_id_and_kind_that_is_not_valid(self):
        self.batch_ready()
        self.store_rows(self.raised_row('x'))
        self.home_labels(self.label_of('x', 'cause', 'no-such-cause', 'model'))
        self.pending_labels(self.label_of('x', 'cause', 'layout', 'model'))
        out = self.report()
        self.assertEqual((self.figure(out, 'cause layout'), self.figure(out, 'no cause label')), (0, 1))

    def test_a_ticket_with_no_file_no_counts_or_no_build_line_and_a_unit_with_no_work_unit_line_print_none_for_that_value(self):
        self.batch_ready()
        self.ticket_file('04', '# 04: work\nStatus: done\nMetrics: started 2026-10-01 09:00\n')
        self.store_rows(self.raised_row('a'), self.raised_row('b', ticket='05'))
        self.home_labels(self.label_of('a', 'cause', 'layout', 'model'), self.label_of('b', 'cause', 'duplicate', 'model'))
        out = self.report()
        for cause in ('layout', 'duplicate'):
            with self.subTest(cause):
                self.assertEqual(self.figure(out, f'tickets cause {cause}'), 1)
                self.assertRegex(out, rf'(?m)^tickets cause {cause}: 1 · fix rounds none · High none · minutes none · '
                                      r'tokens none · dollars none$')

    def test_a_home_label_row_that_breaks_the_rules_of_a_label_row_counts_as_no_label_in_batch_label_and_hand_sample(self):
        self.batch_ready()
        self.ticket_file('04', 'Ticket four\n')
        self.store_rows(self.raised_row('a'))
        self.home_labels(*[files.dump({'id': 'a', 'kind': 'cause', 'value': 'no-such-cause', 'by': by,
                                       **({'model': 'sonnet'} if by == 'model' else {})}) for by in ('model', 'hand')])
        self.assertEqual(self.batch('cause')[1], '1\n')
        self.assertEqual(self.count(self.label(['a · cause: layout · sure'])[1], 'stored'), 1)
        self.assertEqual(self.hand_run('hand-sample')[1].strip(), '1')
        write_text(self.hand_file(), self.fill(self.hand_file().read_text(encoding='utf-8'), 'a', 'layout', 'spec'))
        self.assertEqual(self.hand_run('hand-apply')[0], 0)
        good = [row for row in self.hand_rows() if row[2] in ('layout', 'spec')]
        self.assertEqual(good, [('a', 'cause', 'layout', 'hand'), ('a', 'origin', 'spec', 'hand')])

    def test_a_home_label_row_that_breaks_the_rules_does_not_block_a_pending_label_under_a_read_only_home(self):
        self.seed('f1')
        self.in_project()
        self.home_labels(files.dump({'id': 'f1', 'kind': 'cause', 'value': 'no-such-cause', 'by': 'model',
                                     'model': 'sonnet'}))
        self.read_only_home()
        out = self.label(['f1 · cause: layout · sure'])[1]
        os.chmod(self.home, 0o755)
        self.assertEqual(self.count(out, 'stored'), 1)

    def test_collect_leaves_a_pending_hand_row_of_an_id_that_is_no_stored_finding_in_the_pending_file_and_counts_it(self):
        planted = files.dump({'id': 'ghost', 'kind': 'cause', 'value': 'layout', 'by': 'hand'})
        self.seed('f1')
        self.pending_with(files.dump({'id': 'f1', 'kind': 'cause', 'value': 'layout', 'by': 'hand'}), planted)
        out = self.collect()
        self.assertEqual((self.count(out, 'pending labels moved'), self.count(out, 'pending lines invalid')), (1, 1))
        self.assertEqual(self.stored('cause', 'ghost'), [])
        self.assertEqual(self.pending().read_text(encoding='utf-8').splitlines(), [planted])

    def test_collect_with_a_missing_transcript_folder_is_refused_naming_it_and_exits_2(self):
        missing = self.root / 'nowhere'
        result = run_cli('raised', 'collect', '--host', 'claude', '--home', str(self.home), '--projects', str(missing))
        assert_cli_error(self, result, f'transcript folder not found: {missing}')

    def test_collect_quiet_with_a_missing_transcript_folder_prints_nothing_and_still_moves_the_pending_rows(self):
        self.seed('f1')
        self.pending_with(files.dump({'id': 'f1', 'kind': 'cause', 'value': 'layout', 'by': 'hand'}))
        result = run_cli('raised', 'collect', '--host', 'claude', '--home', str(self.home),
                         '--projects', str(self.root / 'nowhere'), '--quiet')
        self.assertEqual(result, (0, '', ''))
        self.assertEqual(len(self.stored('cause', 'f1')), 1)

    def test_label_to_the_pending_file_from_a_folder_with_no_anomaly_folder_is_refused_and_writes_nothing(self):
        self.seed('f1')
        bare = self.root / 'bare'
        bare.mkdir()
        before = os.getcwd()
        os.chdir(bare)
        self.addCleanup(os.chdir, before)
        self.read_only_home()
        result = self.label(['f1 · cause: weak-test · sure'])
        os.chmod(self.home, 0o755)
        assert_cli_error(self, result, 'no .anomaly folder')
        self.assertEqual(list(bare.iterdir()), [])

    def test_the_report_goes_on_without_the_ticket_cost_and_seconds_lines_when_the_metrics_file_cannot_be_read(self):
        self.batch_ready()
        self.ticket_file('04', '# 04: work\nStatus: done\n')
        self.store_rows(self.raised_row('a'))
        self.home_labels(self.label_of('a', 'cause', 'layout', 'model'))
        write_text(self.home / 'metrics.jsonl', 'not json\n')
        out = self.report()
        self.assertEqual(self.figure(out, 'rows'), 1)
        self.assertNotIn('tickets cause', out)
        self.assertNotIn('subagent seconds', out)

    def test_the_dollars_of_a_tickets_line_say_how_many_units_have_no_full_price(self):
        self.in_project()
        write_metrics_rows(self.home, [metrics_row('su', '2026-10-01', weighted=900, cwd=str(self.repo), cost_usd={'total': 0.9}),
                                       metrics_row('sv', '2026-10-01', weighted=500, cwd=str(self.repo))])
        for unit in ('u', 'v'):
            self.ticket_file('01', '# 01: work\nStatus: done\n', unit=unit)
        self.work_units(*[self.stage_row(unit, 'build', '10:00', '10:10', ticket='01', session=session)
                          for unit, session in (('u', 'su'), ('v', 'sv'))])
        self.store_rows(self.raised_row('a', session='su', unit='u', ticket='01'),
                        self.raised_row('b', session='sv', unit='v', ticket='01'))
        self.home_labels(self.label_of('a', 'cause', 'layout', 'model'), self.label_of('b', 'cause', 'layout', 'model'))
        out = self.report()
        self.assertRegex(out, r'(?m)^tickets cause layout: 2 · .* · dollars [\d.,]+ \(1 of 2 units without a full price\)$')

    def forget(self, *extra):
        return run_cli('raised', 'forget-text', *extra, '--home', str(self.home))

    def store_text_to_forget(self):
        """Split rows `a` and `b`, the row `c` not split yet, and the two files a stopped write leaves."""
        a, b, c = (self.raised_row(one, line=line) for one, line in (('a', 3), ('b', 4), ('c', 5)))
        self.store_rows(a, b)
        with (self.home / 'raised-findings.jsonl').open('a', encoding='utf-8', newline='\n') as handle:
            handle.write(files.dump(c) + '\n')
        for name in ('raised-text.jsonl.tmp', 'raised-findings.jsonl.tmp'):
            write_text(self.home / name, files.dump(a) + '\n')
        return a, b, c

    def test_forget_text_counts_the_texts_and_those_with_no_cause_from_any_giver_and_changes_no_file(self):
        self.write_profile('finding_text: off')
        # no cause: `a` (split) and `e` (not split yet); a reviewer cause: `b`; a label cause: `c` model, `d` hand;
        # `f` has no text, so it is in neither number
        a, c, d = self.raised_row('a'), self.raised_row('c'), self.raised_row('d')
        b = self.raised_row('b')
        self.store_rows(a, b, c, d)
        self.write_old(self.neutral(a), self.neutral(b, 'weak-test'), self.neutral(c), self.neutral(d),
                       self.neutral(self.raised_row('f')), self.raised_row('e'))
        self.home_labels(self.label_row('a', 'origin'), self.label_row('c', 'cause'),
                         self.label_row('d', 'cause', by='hand'))
        before = self.home_files()
        self.assertEqual(self.forget(), (0, 'forget-text: 5 texts stored; 2 of these findings have no cause from any '
                                            'giver; run again with --write to remove them\n', ''))
        self.assertEqual(self.home_files(), before)

    def test_forget_text_with_no_stored_text_says_so_with_and_without_write(self):
        self.write_profile('finding_text: off')
        nothing = (0, 'forget-text: no text stored\n', '')
        self.assertEqual((self.forget(), self.forget('--write')), (nothing, nothing))
        self.write_old(self.neutral(self.raised_row('a')))
        before = self.home_files()
        self.assertEqual((self.forget(), self.forget('--write')), (nothing, nothing))
        self.assertEqual(self.home_files(), before)

    def test_forget_text_sees_the_text_of_a_leftover_tmp_file_alone_and_write_removes_it(self):
        self.write_profile('finding_text: off')
        row = self.raised_row('a')
        self.write_old(self.neutral(row))
        for name in ('raised-text.jsonl.tmp', 'raised-findings.jsonl.tmp'):
            with self.subTest(name):
                write_text(self.home / name, files.dump(row) + '\n')
                before = self.home_files()
                code, out, err = self.forget()
                self.assertEqual((code, err), (0, ''))
                self.assertNotIn('no text stored', out)
                self.assertEqual(self.home_files(), before)
                code, out, err = self.forget('--write')
                self.assertEqual((code, err), (0, ''))
                self.assertFalse((self.home / name).exists())
                self.assertEqual(self.rows(), [self.neutral(row)])

    def test_forget_text_write_removes_a_findings_line_that_is_no_json_object_and_keeps_the_rows(self):
        self.write_profile('finding_text: off')
        row = self.raised_row('a')
        self.write_old(self.neutral(row))
        with (self.home / 'raised-findings.jsonl').open('a', encoding='utf-8', newline='\n') as handle:
            handle.write(files.dump(row)[:-1])
        self.assertEqual(self.forget('--write'), (0, 'forget-text: removed 0 texts\n', ''))
        self.assertEqual(self.rows(), [self.neutral(row)])
        self.assert_no_text_in_home('problem of', 'fix of', 'src/a.py')

    def test_forget_text_write_removes_all_text_keeps_rows_and_labels_and_a_second_run_finds_none(self):
        self.write_profile('')
        a, b, c = self.store_text_to_forget()
        self.home_labels(self.label_row('a', 'cause'), self.label_row('c', 'origin', by='hand'))
        write_text(self.home / 'finding-labels.jsonl.tmp', 'left alone\n')
        labels = (self.home / 'finding-labels.jsonl', self.home / 'finding-labels.jsonl.tmp')
        before = [self.bytes_of(path) for path in labels]
        self.assertEqual(self.forget('--write'), (0, 'forget-text: removed 3 texts\n', ''))
        self.assertEqual(self.rows(), [self.neutral(row) for row in (a, b, c)])
        self.assertEqual([self.bytes_of(path) for path in labels], before)
        self.assert_no_text_in_home('problem of', 'fix of', 'src/a.py')
        for name in ('raised-text.jsonl.tmp', 'raised-findings.jsonl.tmp'):
            self.assertFalse((self.home / name).exists(), name)
        self.assertEqual(self.forget('--write'), (0, 'forget-text: no text stored\n', ''))

    def test_forget_text_write_never_writes_the_text_of_an_unsplit_row_to_the_text_file(self):
        self.write_profile('finding_text: off')
        row = self.raised_row('a')
        self.write_old(row)
        written = []

        def watch(real):
            def call(path, data, *args, **kwargs):
                if os.path.basename(path).startswith('raised-text.jsonl'):
                    written.append(str(data))
                return real(path, data, *args, **kwargs)
            return call

        names = ('write_text', 'write_text_single_link', 'append_lines', 'append_single_link')
        with mock.patch.multiple(files, **{name: watch(getattr(files, name)) for name in names}):
            self.assertEqual(self.forget('--write'), (0, 'forget-text: removed 1 texts\n', ''))
        self.assertEqual([data for data in written if 'problem of' in data], [])
        self.assertEqual(self.rows(), [self.neutral(row)])

    def test_forget_text_is_refused_while_finding_text_is_on_with_and_without_write(self):
        self.store_text_to_forget()
        before = self.home_files()
        for extra in ((), ('--write',)):
            with self.subTest(extra=extra):
                result = self.forget(*extra)
                assert_cli_error(self, result, 'finding_text')
                self.assertRegex(result[2], r'\boff\b')
                self.assertEqual(self.home_files(), before)

    def test_a_key_turned_on_while_forget_text_waits_for_the_lock_removes_nothing(self):
        self.write_profile('finding_text: off')
        self.store_text_to_forget()
        before = self.stored_files()
        take_lock = files.file_lock

        def turned_on_during_the_wait(path, wait, stale):
            self.write_profile('finding_text: on')
            return take_lock(path, wait, stale)

        with mock.patch.object(files, 'file_lock', turned_on_during_the_wait):
            result = self.forget('--write')
        assert_cli_error(self, result, 'finding_text')
        self.assertEqual(self.stored_files(), before)

    def test_forget_text_runs_with_a_profile_that_cannot_be_read(self):
        self.unreadable_profile()
        self.store_rows(self.raised_row('a'))
        self.assertEqual(self.forget(), (0, 'forget-text: 1 texts stored; 1 of these findings have no cause from any '
                                            'giver; run again with --write to remove them\n', ''))
        self.assertEqual(self.forget('--write'), (0, 'forget-text: removed 1 texts\n', ''))
        self.assert_no_text_in_home('problem of', 'fix of', 'src/a.py')

    def test_forget_text_write_with_the_home_lock_held_after_the_wait_is_refused_and_removes_nothing(self):
        self.write_profile('finding_text: off')
        self.store_text_to_forget()
        lock = self.home / 'raised.lock'
        lock.write_text('another run', encoding='utf-8')
        before = self.home_files()
        with mock.patch.object(constants, 'METRICS_LOCK_WAIT_SECONDS', 0.2):
            result = self.forget('--write')
        assert_cli_error(self, result, str(lock))
        self.assertEqual(self.home_files(), before)

    def test_forget_text_write_on_a_home_that_cannot_be_written_is_refused_and_removes_nothing(self):
        self.write_profile('finding_text: off')
        self.store_text_to_forget()
        before = self.home_files()
        self.read_only_home()
        result = self.forget('--write')
        os.chmod(self.home, 0o755)
        assert_cli_error(self, result, str(self.home / 'raised'))
        self.assertEqual(self.home_files(), before)


if __name__ == '__main__':
    unittest.main()
