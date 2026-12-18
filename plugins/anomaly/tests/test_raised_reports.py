import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from anomaly_loop import hosts
from tests.fixtures import SID, assistant, ts, user
from tests.test_metrics import Base


def handback(when, msg_id, call_id, report):
    return assistant(when, msg_id, tools=[(call_id, 'SubagentHandback', {'message': report})])


def text_reply(when, msg_id, text):
    entry = assistant(when, msg_id)
    entry['message']['content'] = [{'type': 'text', 'text': text}]
    return entry


class ReviewerReportsTest(Base):
    def reports(self):
        return hosts.get_host('claude').transcript.reviewer_reports(self.projects)

    def test_reports_in_file_order_one_per_hand_back_call_id(self):
        self.session([user(ts(0), 'start')])
        self.subagent('agent-r1', [
            user(ts(1), 'Review the ticket.'),
            handback(ts(2), 'm1', 'call-1', 'first round'),
            handback(ts(2, 1), 'm1b', 'call-1', 'first round'),
            handback(ts(3), 'm2', 'call-2', 'delta round'),
        ], {'agentType': 'anomaly:code'})
        rows, skipped = self.reports()
        self.assertEqual(skipped, 0)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['reports'], ['first round', 'delta round'])
        self.assertEqual(row['session_id'], SID)
        self.assertEqual(row['agent_id'], 'agent-r1')
        self.assertEqual(row['agent_type'], 'anomaly:code')
        self.assertEqual(row['started'], ts(1))
        self.assertEqual(row['project_dir'], self.proj.name)
        self.assertIsNone(row['parent_prompt'])

    def test_transcript_without_hand_back_gives_last_assistant_text(self):
        self.session([user(ts(0), 'start')])
        self.subagent('agent-r1', [
            user(ts(1), 'Review the ticket.'),
            text_reply(ts(2), 'm1', 'early note'),
            text_reply(ts(3), 'm2', 'the report'),
        ], {'agentType': 'anomaly:security'})
        rows, _ = self.reports()
        self.assertEqual([r['reports'] for r in rows], [['the report']])

    def test_fallback_report_joins_the_entries_of_the_last_assistant_message(self):
        self.session([user(ts(0), 'start')])
        self.subagent('agent-r1', [
            user(ts(1), 'Review the ticket.'),
            text_reply(ts(2), 'm1', 'early note'),
            text_reply(ts(3), 'm2', 'part one'),
            text_reply(ts(3, 1), 'm2', 'part two'),
        ], {'agentType': 'anomaly:code'})
        rows, _ = self.reports()
        self.assertEqual([r['reports'] for r in rows], [['part one\npart two']])

    def test_hand_back_calls_without_an_id_are_separate_reports(self):
        self.session([user(ts(0), 'start')])
        self.subagent('agent-r1', [
            handback(ts(1), 'm1', None, 'one'),
            handback(ts(2), 'm2', None, 'two'),
        ], {'agentType': 'anomaly:code'})
        rows, _ = self.reports()
        self.assertEqual([r['reports'] for r in rows], [['one', 'two']])

    def test_only_the_hand_back_tool_makes_a_report(self):
        self.session([user(ts(0), 'start')])
        entry = assistant(ts(1), 'm1', tools=[('c1', 'NotAHandback', {'message': 'x'})])
        self.subagent('agent-r1', [entry], {'agentType': 'anomaly:code'})
        rows, _ = self.reports()
        self.assertEqual([r['reports'] for r in rows], [[]])

    def test_subagent_of_a_session_without_main_transcript_is_returned(self):
        self.subagent('agent-r1', [handback(ts(1), 'm1', 'c1', 'orphan')], {'agentType': 'anomaly:code'})
        rows, skipped = self.reports()
        self.assertEqual([(r['session_id'], r['reports']) for r in rows], [(SID, ['orphan'])])
        self.assertEqual(skipped, 0)

    def test_unreadable_transcript_is_skipped_and_counted(self):
        self.session([user(ts(0), 'start')])
        base = self.proj / SID / 'subagents'
        (base / 'agent-r1.jsonl').mkdir(parents=True)
        (base / 'agent-r1.meta.json').write_text('{"agentType": "anomaly:code"}', encoding='utf-8')
        rows, skipped = self.reports()
        self.assertEqual(rows, [])
        self.assertEqual(skipped, 1)

    def test_a_project_folder_that_cannot_be_listed_is_counted_and_the_others_are_still_read(self):
        self.session([user(ts(0), 'start')])
        self.subagent('agent-r1', [handback(ts(1), 'm1', 'c1', 'report')], {'agentType': 'anomaly:code'})
        bad = self.projects / 'unreadable'
        bad.mkdir()
        real = Path.iterdir

        def listing(folder):
            if folder == bad:
                raise PermissionError('denied')
            return real(folder)

        with mock.patch.object(Path, 'iterdir', listing):
            rows, skipped = self.reports()
        self.assertEqual(([r['reports'] for r in rows], skipped), ([['report']], 1))

    def test_missing_parent_transcript_gives_no_parent_prompt(self):
        self.session([user(ts(0), 'start')])
        self.subagent('agent-r1', [handback(ts(1), 'm1', 'c1', 'report')],
                      {'agentType': 'anomaly:code', 'parentAgentId': 'gone'})
        rows, skipped = self.reports()
        self.assertIsNone(rows[0]['parent_prompt'])
        self.assertEqual(skipped, 0)

    @unittest.skipIf(sys.platform == 'win32', 'chmod cannot make a file unreadable on Windows')
    @unittest.skipIf(hasattr(os, 'geteuid') and os.geteuid() == 0, 'root reads any file')
    def test_unreadable_parent_transcript_keeps_the_row(self):
        self.session([user(ts(0), 'start')])
        self.subagent('agent-run1', [user(ts(1), 'Ticket')], {'agentType': 'general-purpose'})
        self.subagent('agent-r1', [handback(ts(2), 'm1', 'c1', 'report')],
                      {'agentType': 'anomaly:code', 'parentAgentId': 'run1'})
        parent = self.proj / SID / 'subagents' / 'agent-run1.jsonl'
        parent.chmod(0)
        try:
            rows, skipped = self.reports()
        finally:
            parent.chmod(0o600)
        self.assertEqual([r['reports'] for r in rows], [['report']])
        self.assertIsNone(rows[0]['parent_prompt'])
        self.assertEqual(skipped, 0)

    def test_only_core_reviewer_agent_types(self):
        self.session([user(ts(0), 'start')])
        for name, kind in (('agent-a', 'anomaly:code'), ('agent-b', 'anomaly:feature'),
                           ('agent-c', 'anomaly:security'), ('agent-d', 'anomaly:plan'),
                           ('agent-e', 'Explore'), ('agent-f', 'anomaly:other')):
            self.subagent(name, [handback(ts(1), 'm1', 'c1', 'r')], {'agentType': kind})
        rows, skipped = self.reports()
        self.assertEqual(sorted(r['agent_type'] for r in rows),
                         ['anomaly:code', 'anomaly:feature', 'anomaly:plan', 'anomaly:security'])
        self.assertEqual(skipped, 0)

    def test_parent_agent_first_message_comes_with_the_transcript(self):
        self.session([user(ts(0), 'start')])
        self.subagent('agent-run1', [user(ts(1), 'Ticket: demo/tickets/01-x.md'), text_reply(ts(2), 'm1', 'ok')],
                      {'agentType': 'general-purpose'})
        self.subagent('agent-r1', [handback(ts(3), 'm2', 'c1', 'report')],
                      {'agentType': 'anomaly:code', 'parentAgentId': 'run1'})
        rows, _ = self.reports()
        self.assertEqual(rows[0]['parent_prompt'], 'Ticket: demo/tickets/01-x.md')

    def test_non_json_line_is_skipped(self):
        self.session([user(ts(0), 'start')])
        self.subagent('agent-r1', [handback(ts(1), 'm1', 'c1', 'kept')], {'agentType': 'anomaly:code'})
        path = self.proj / SID / 'subagents' / 'agent-r1.jsonl'
        path.write_text(path.read_text(encoding='utf-8') + '{not json\n', encoding='utf-8')
        rows, skipped = self.reports()
        self.assertEqual([r['reports'] for r in rows], [['kept']])
        self.assertEqual(skipped, 0)

    def test_transcript_without_readable_meta_is_skipped_and_counted(self):
        self.session([user(ts(0), 'start')])
        self.subagent('agent-r1', [handback(ts(1), 'm1', 'c1', 'no meta')])
        self.subagent('agent-r2', [handback(ts(1), 'm2', 'c2', 'bad meta')])
        (self.proj / SID / 'subagents' / 'agent-r2.meta.json').write_text('{oops', encoding='utf-8')
        self.subagent('agent-r3', [handback(ts(1), 'm3', 'c3', 'good')], {'agentType': 'anomaly:plan'})
        rows, skipped = self.reports()
        self.assertEqual([r['agent_id'] for r in rows], ['agent-r3'])
        self.assertEqual(skipped, 2)


if __name__ == '__main__':
    unittest.main()
