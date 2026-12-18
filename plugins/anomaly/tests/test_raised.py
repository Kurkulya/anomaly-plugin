import json
import re
import unittest

from anomaly_loop import raised
from tests.fixtures import SID, run_cli, ts, user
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
        self.write_profile('finding_text: on')

    def write_profile(self, line):
        self.home.mkdir(exist_ok=True)
        (self.home / 'profile.md').write_text(f'---\n{line}\n---\n', encoding='utf-8', newline='\n')

    def reviewer(self, *reports, name='agent-r1'):
        self.session([user(ts(0), 'start')])
        calls = [handback(ts(1, number), f'm{number}', f'call-{number}', report)
                 for number, report in enumerate(reports)]
        self.subagent(name, calls, {'agentType': 'anomaly:code'})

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
        same = finding('High', 'src/a.py', 3, 'it breaks', 'repair it')
        self.reviewer('\n'.join([same, same]), same)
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


if __name__ == '__main__':
    unittest.main()
