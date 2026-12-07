"""The Claude `UserPromptSubmit` hook rule of the session name (`session-name`, D-29, D-31, D-32): a pure function of
the hook input text and the transcript file it names."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from anomaly_loop import constants
from tests.fixtures import SID, assistant, result, run_cli, ts, write_jsonl

INTERVIEW = 'u · interview'
BUILD = 'u · build'
CONDUCT = 'u · conduct'
CONDUCT_FROM = f'{CONDUCT}{constants.SESSION_NAME_SEPARATOR}{constants.SESSION_NAME_FROM}03'
START = 'anomaly worklog start --feature u --stage interview'
OTHER_TITLE = 'a title the user typed'


def name_line(name):
    return f'{constants.SESSION_NAME_PREFIX}{name}'


def bash(number, command, text):
    """The Bash call `command` and its tool result `text`, as two transcript entries."""
    call_id = f'c-{number}'
    return [assistant(ts(number), f'm-{number}', tools=[(call_id, 'Bash', {'command': command})], sessionId=SID),
            result(ts(number, second=30), call_id, text)]


def started(number, name, command=START):
    """A call that prints the name line after its `asking:` line, as `worklog start` does (D-29)."""
    return bash(number, command, f'asking: nothing\n{name_line(name)}\n')


def custom_title(name):
    return {'type': 'custom-title', 'customTitle': name, 'sessionId': SID}


class SessionNameCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.transcript = self.root / f'{SID}.jsonl'

    def write(self, *groups):
        write_jsonl(self.transcript, [entry for group in groups for entry in group])

    def stdin(self, title=None, **extra):
        data = {'hook_event_name': 'UserPromptSubmit', 'session_id': SID, 'transcript_path': str(self.transcript),
                'prompt': 'go'}
        if title is not None:
            data['session_title'] = title
        data.update(extra)
        return json.dumps(data)

    def hook(self, stdin_text):
        from anomaly_loop.hosts.claude import session_name
        return session_name.hook_output(stdin_text)

    def printed(self, title):
        return {'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'sessionTitle': title}}


class WantedNameTest(SessionNameCase):
    def test_the_first_name_is_printed_for_any_other_or_missing_session_title(self):
        """AC-12: also over a title the app wrote (a `custom-title` record that is not the name)."""
        self.write([custom_title('first words of the prompt')], started(1, INTERVIEW))
        for title in (None, 'first words of the prompt', OTHER_TITLE):
            with self.subTest(session_title=title):
                self.assertEqual(self.hook(self.stdin(title)), self.printed(INTERVIEW))

    def test_it_prints_nothing_when_the_session_title_is_the_wanted_name(self):
        """AC-13."""
        self.write(started(1, INTERVIEW))
        self.assertIsNone(self.hook(self.stdin(INTERVIEW)))

    def test_a_later_line_of_another_stage_changes_nothing(self):
        """AC-14."""
        self.write(started(1, INTERVIEW), started(2, BUILD, 'anomaly build start x'))
        self.assertEqual(self.hook(self.stdin(None)), self.printed(INTERVIEW))
        self.assertIsNone(self.hook(self.stdin(INTERVIEW)))

    def test_conduct_adds_its_ticket_while_the_first_name_is_there_or_never_applied(self):
        """AC-15: first `u · conduct`, then `u · conduct · from 03`."""
        cases = (
            ('the first name is the title', CONDUCT, [custom_title(CONDUCT)]),
            ('no name was applied, no title', None, []),
            ('no name was applied, another title', OTHER_TITLE, [custom_title(OTHER_TITLE)]),
        )
        for label, title, records in cases:
            with self.subTest(label):
                self.write([*records], started(1, CONDUCT),
                           bash(2, 'anomaly worklog name --feature u', name_line(CONDUCT_FROM)))
                self.assertEqual(self.hook(self.stdin(title)), self.printed(CONDUCT_FROM))

    def test_conduct_leaves_a_rename_after_an_applied_name_and_the_applied_ticket_name(self):
        """AC-15: once either name was applied and the user renamed, nothing; the full name as title: nothing."""
        cases = (
            ('renamed after the first name', OTHER_TITLE, [custom_title(CONDUCT), custom_title(OTHER_TITLE)]),
            ('renamed after the ticket name', OTHER_TITLE, [custom_title(CONDUCT_FROM), custom_title(OTHER_TITLE)]),
            ('the ticket name is the title', CONDUCT_FROM, [custom_title(CONDUCT_FROM)]),
        )
        for label, title, records in cases:
            with self.subTest(label):
                self.write(records, started(1, CONDUCT),
                           bash(2, 'anomaly worklog name --feature u', name_line(CONDUCT_FROM)))
                self.assertIsNone(self.hook(self.stdin(title)))


class SourceOfNamesTest(SessionNameCase):
    def test_a_name_line_in_a_subagent_transcript_has_no_effect(self):
        """AC-16: the hook reads only the file at `transcript_path`."""
        write_jsonl(self.root / SID / 'subagents' / 'agent-1.jsonl', started(1, BUILD, 'anomaly build start x'))
        self.write([custom_title(OTHER_TITLE)], bash(2, 'ls', 'one file\n'))
        self.assertIsNone(self.hook(self.stdin(OTHER_TITLE)))
        self.write(started(1, INTERVIEW))
        self.assertEqual(self.hook(self.stdin(OTHER_TITLE)), self.printed(INTERVIEW))

    def test_each_of_the_four_start_and_name_calls_counts_in_both_cli_forms(self):
        """AC-17: `worklog start`, `worklog name`, `build start` and `review start`, `anomaly` and `anomaly.py`."""
        commands = ('anomaly worklog start --feature u --stage build', 'anomaly worklog name --feature u',
                    'anomaly build start tickets/01-x.md', 'anomaly review start --feature u',
                    'python "/p/scripts/anomaly.py" review start --feature u')
        for command in commands:
            with self.subTest(command):
                self.write(bash(1, command, f'asking: a\n{name_line(BUILD)}\n'))
                self.assertEqual(self.hook(self.stdin(None)), self.printed(BUILD))

    def test_a_tool_result_with_an_unhashable_tool_use_id_is_skipped(self):
        """AC-18: a `tool_use_id` that is a list does not stop a later naming call."""
        bad = {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': ['x'], 'content': 'y'}]}}
        self.write([bad], bash(1, START, f'asking: a\n{name_line(BUILD)}\n'))
        self.assertEqual(self.hook(self.stdin(None)), self.printed(BUILD))

    def test_a_name_line_of_another_command_or_inside_a_longer_line_has_no_effect(self):
        """AC-17: a `cat` or `grep` of the docs, a partial line, and a counted call's name after them."""
        for label, command, text in (
                ('cat of the docs', 'cat docs/reference.md', f'x\n{name_line(BUILD)}\n'),
                ('grep of the docs', "grep 'worklog start' docs/reference.md", f'{name_line(BUILD)}\n'),
                ('a longer line', START, f'asking: a\nprints {name_line(BUILD)}\n')):
            with self.subTest(label):
                self.write(bash(1, command, text))
                self.assertIsNone(self.hook(self.stdin(None)))
        self.write(bash(1, 'cat docs/reference.md', f'{name_line(BUILD)}\n'), started(2, INTERVIEW))
        self.assertEqual(self.hook(self.stdin(None)), self.printed(INTERVIEW))


class FailOpenTest(SessionNameCase):
    def test_it_prints_nothing_for_no_name_line_a_bad_transcript_or_bad_input(self):
        """AC-18."""
        self.write(bash(1, 'ls', 'a file\n'))
        self.assertIsNone(self.hook(self.stdin(None)))
        self.transcript.unlink()
        self.assertIsNone(self.hook(self.stdin(None)))
        self.transcript.mkdir()
        self.assertIsNone(self.hook(self.stdin(None)))
        for text in ('', 'not json', '[1, 2]', '{}', json.dumps({'session_title': 'x'}),
                     json.dumps({'transcript_path': 7})):
            with self.subTest(stdin=text):
                self.assertIsNone(self.hook(text))

    def test_the_command_exits_0_and_prints_nothing_on_input_that_is_not_json(self):
        """AC-18: the `session-name` command, its stdin is the hook input."""
        for text in ('not json', ''):
            with self.subTest(stdin=text), mock.patch('sys.stdin', io.StringIO(text)):
                self.assertEqual(run_cli('session-name'), (0, '', ''))


if __name__ == '__main__':
    unittest.main()
