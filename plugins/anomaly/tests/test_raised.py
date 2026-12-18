import json
import os
import re
import shutil
import time
import unittest
from datetime import datetime
from unittest import mock

from anomaly_loop import constants, files, raised
from anomaly_loop.constants import TICKET_TIME_FORMAT
from anomaly_loop.metrics import parse_ts
from tests.fixtures import SID, assert_cli_error, metrics_row, run_cli, ts, user, write_metrics_rows, write_text
from tests.test_metrics import Base
from tests.test_raised_reports import handback

KEYS = {'id', 'session', 'date', 'lens', 'severity', 'round', 'path', 'line', 'problem', 'fix', 'state',
        'unit', 'ticket', 'outcome'}


def finding(severity, path, line, problem, fix, state='observed'):
    return f'- [{severity}] {path}:{line} — {problem} — fix: {fix} — {state}'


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
        return {(row['severity'], row['path']): row['outcome'] for row in self.rows()}

    def collect(self, host='claude'):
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

    def test_a_full_shape_line_is_a_row_with_its_round_and_the_output_holds_counts_only(self):
        self.reviewer('\n'.join([finding('High', 'src/a.py', 3, 'it breaks', 'repair it'),
                                 finding('Low', 'src/b.py', 9, 'a typo', 'fix the typo', 'unverified')]),
                      finding('Medium', 'src/a.py', 5, 'still wrong', 'repair again'))
        out = self.collect()
        rows = self.rows()
        self.assertEqual([set(row) for row in rows], [KEYS] * 3)
        self.assertEqual([row['round'] for row in rows], [1, 1, 2])
        self.assertEqual([(row['severity'], row['path'], row['line'], row['state']) for row in rows],
                         [('High', 'src/a.py', 3, 'observed'), ('Low', 'src/b.py', 9, 'unverified'),
                          ('Medium', 'src/a.py', 5, 'observed')])
        self.assertEqual((rows[0]['problem'], rows[0]['fix'], rows[0]['session']),
                         ('it breaks', 'repair it', SID))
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
        self.assertEqual([row['line'] for row in self.rows()], [3])
        self.assertEqual((self.count(out, 'unparsed'), self.count(out, 'refused')), (1, 0))

    def test_a_line_the_privacy_check_refuses_adds_no_row_and_is_counted(self):
        self.reviewer('\n'.join([finding('High', 'src/a.py', 3, 'it breaks', 'repair it'),
                                 finding('High', 'src/a.py', 4, 'mail bob@example.com about it', 'repair it')]))
        out = self.collect()
        self.assertEqual([row['line'] for row in self.rows()], [3])
        self.assertNotIn('example.com', (self.home / 'raised-findings.jsonl').read_text(encoding='utf-8'))
        self.assertEqual((self.count(out, 'unparsed'), self.count(out, 'refused')), (0, 1))

    def test_with_finding_text_off_or_unset_nothing_is_stored_and_the_host_check_does_not_run(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        for line in ('finding_text: off', ''):
            for host in ('claude', 'antigravity'):
                with self.subTest(line=line, host=host):
                    self.write_profile(line)
                    out = self.collect(host=host)
                    self.assertEqual(out.strip(), raised.OFF_LINE)
                    self.assertFalse((self.home / 'raised-findings.jsonl').exists())

    def test_the_same_unit_lens_place_and_problem_give_one_row_and_a_second_unit_keeps_its_own(self):
        first = finding('High', 'src/a.py', 3, 'it breaks', 'repair it')
        other = finding('High', 'src/a.py', 3, 'it also leaks', 'repair it')
        for unit, name in (('alpha', 'agent-ra'), ('beta', 'agent-rb')):
            self.reviewer('\n'.join([first, first, other]), first, name=name, prompt=self.ticket_prompt(unit))
        self.collect()
        self.assertEqual([(row['unit'], row['problem'], row['round']) for row in self.rows()],
                         [('alpha', 'it breaks', 1), ('alpha', 'it also leaks', 1),
                          ('beta', 'it breaks', 1), ('beta', 'it also leaks', 1)])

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
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        self.work_units(self.stage_row('alpha', 'review', '08:00', '09:50', '01'),
                        self.stage_row('beta', 'review', '08:00', '09:57', '02'))
        out = self.collect()
        self.assertEqual(self.mapping(), [('', '')])
        self.assertEqual(self.count(out, 'rows added'), 1)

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
        self.assertEqual(sorted(row['path'] for row in self.rows()), ['src/a.py', 'src/b.py', 'src/c.py'])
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

    def test_a_run_that_finds_the_lock_held_skips_with_one_line_exits_0_and_writes_nothing(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        lock = self.home / 'raised.lock'
        lock.write_text('another run', encoding='utf-8')
        with mock.patch.object(constants, 'METRICS_LOCK_WAIT_SECONDS', 0.2):
            code, out, err = self.collect_with()
            quiet = self.collect_with('--quiet')
        self.assertEqual((code, out.splitlines(), err), (0, [f'raised collect: skipped, another run holds {lock}'], ''))
        self.assertEqual(quiet, (0, '', ''))
        self.assertFalse((self.home / 'raised-findings.jsonl').exists())
        self.assertFalse((self.home / 'raised-scan.json').exists())
        self.assertEqual(lock.read_text(encoding='utf-8'), 'another run')

    def test_a_read_only_home_skips_with_one_line_exits_0_and_writes_nothing(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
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
        skip = 'raised collect: skipped, home is read-only; the session-start hook collects'
        self.assertEqual((code, out.splitlines(), err), (0, [skip], ''))
        self.assertEqual(quiet, (0, '', ''))
        self.assertEqual(after, before)

    def test_quiet_prints_no_line_at_all_whatever_the_run_does(self):
        self.reviewer(finding('High', 'src/a.py', 3, 'it breaks', 'repair it'))
        self.assertEqual(self.collect_with('--quiet'), (0, '', ''))
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.collect_with('--quiet', host='antigravity'), (0, '', ''))
        self.write_profile('finding_text: off')
        self.assertEqual(self.collect_with('--quiet'), (0, '', ''))

    CAUSES = ('docs-stale', 'weak-test', 'unstated-behaviour', 'duplicate', 'untrue-name', 'failure-path',
              'unvalidated-input', 'untested-branch', 'race-order', 'unbounded-work', 'missing-guard', 'data-safety',
              'unclear-text', 'layout', 'wrong-result', 'rule-broken', 'other')
    ORIGINS = ('review', 'spec', 'slice', 'convention', 'test', 'implement')

    def seed(self, *ids):
        files.write_lines(self.home / 'raised-findings.jsonl', [files.dump({'id': one}) for one in ids])

    def in_project(self):
        self.repo.mkdir(parents=True, exist_ok=True)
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

    def test_with_finding_text_off_label_prints_the_off_line_first_and_exits_0_whatever_else_is_wrong(self):
        self.in_project()
        self.read_only_home()
        for line in ('finding_text: off', ''):
            with self.subTest(line=line):
                os.chmod(self.home, 0o755)
                self.write_profile(line)
                os.chmod(self.home, 0o555)
                code, out, err = run_cli('raised', 'label', '--file', str(self.root / 'missing.txt'),
                                         '--model', 'sonnet', '--home', str(self.home))
                self.assertEqual((code, out.strip(), err), (0, raised.OFF_LINE, ''))
        os.chmod(self.home, 0o755)
        self.assertFalse(self.pending().exists())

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
        self.pending_with(files.dump(model), files.dump({**model, 'model': 'opus'}), hand)
        out = self.collect()
        self.assertEqual((self.count(out, 'pending labels moved'), self.count(out, 'pending labels repeated')), (1, 2))
        self.assertEqual(len(self.stored('cause', 'f2')), 1)
        self.assertEqual(len(self.stored('cause', 'f1')), 1)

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


if __name__ == '__main__':
    unittest.main()
