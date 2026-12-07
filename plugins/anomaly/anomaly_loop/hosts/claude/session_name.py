"""The Claude session-name hook (D-29, D-31, D-32): `anomaly session-name` reads the `UserPromptSubmit` hook input on
stdin and prints the `sessionTitle` the transcript wants, or nothing. The `SessionStart` hook with source `resume`
asks the same rule (`resume_title`). The name travels as a printed line, `constants.SESSION_NAME_PREFIX` and the name,
in the result of a `worklog start`, `worklog name`, `build start` or `review start` call; this module reads the
transcript file named by `transcript_path` and no other (D-30). Any failure to read or parse prints nothing."""
import json
import re
import sys
from typing import Any

from ... import constants
from . import transcript
from .backfill import cli_calls
from .hooks import USER_PROMPT_SUBMIT_EVENT

NAMING_CALLS = {('worklog', 'start'), ('worklog', 'name'), ('build', 'start'), ('review', 'start')}   # AC-17


def names_in(text: str) -> list[str]:
    """The names of the whole lines `SESSION_NAME_PREFIX + <name>` of the result `text`, in order."""
    prefix = constants.SESSION_NAME_PREFIX
    return [line[len(prefix):] for line in text.splitlines() if line.startswith(prefix)]


def read_transcript(path: str) -> tuple[list[str], set[str]]:
    """(names, custom titles) of the transcript `path`, read line by line: the names are those of the results of the
    Bash calls that run a NAMING_CALLS command, in file order; the titles are the `customTitle` of each `custom-title` record."""
    pending: set[str] = set()
    names: list[str] = []
    titles: set[str] = set()
    for entry in transcript.iter_entries(path):
        kind = entry.get('type')
        if kind == 'custom-title':
            if isinstance(entry.get('customTitle'), str):
                titles.add(entry['customTitle'])
            continue
        for block in transcript.content_blocks(entry.get('message')):
            if kind == 'assistant' and block.get('type') == 'tool_use' and block.get('name') == 'Bash':
                tool_input = block.get('input')
                command = tool_input.get('command') if isinstance(tool_input, dict) else None
                if isinstance(block.get('id'), str) and any(pair in NAMING_CALLS for pair, _ in cli_calls(command)):
                    pending.add(block['id'])
            elif kind == 'user' and block.get('type') == 'tool_result' and block.get('tool_use_id') in pending:
                names += names_in(transcript.result_text(block))
    return names, titles


def wanted_title(session_title: Any, names: list[str], titles: set[str]) -> str | None:
    """The title to apply by the D-31 rule, or None when nothing is to be applied."""
    if not names:
        return None
    first = names[0]
    ticket_form = re.compile(re.escape(f'{first}{constants.SESSION_NAME_SEPARATOR}{constants.SESSION_NAME_FROM}') + r'\d+')
    wanted = next((name for name in names[1:] if ticket_form.fullmatch(name)), first)
    if session_title == wanted:
        return None
    applied = any(title == first or ticket_form.fullmatch(title) for title in titles)
    return wanted if not applied or session_title == first else None


def title_for(stdin_text: str) -> tuple[dict | None, str | None]:
    """(hook input, title to apply) for the hook input text; (None, None) when it is not usable or the transcript
    cannot be read."""
    try:
        data = json.loads(stdin_text)
        path = data.get('transcript_path') if isinstance(data, dict) else None
        if not isinstance(path, str):
            return None, None
        names, titles = read_transcript(path)
    except (ValueError, RecursionError, OSError):
        return None, None
    return data, wanted_title(data.get('session_title'), names, titles)


def hook_output(stdin_text: str) -> dict[str, Any] | None:
    """Claude `UserPromptSubmit` hook JSON for the hook input text, or None when nothing is printed."""
    title = title_for(stdin_text)[1]
    if title is None:
        return None
    return {'hookSpecificOutput': {'hookEventName': USER_PROMPT_SUBMIT_EVENT, 'sessionTitle': title}}


def resume_title(stdin_text: str) -> str | None:
    """The title to add to the `SessionStart` output when its source is `resume` (AC-19), else None."""
    try:
        data = json.loads(stdin_text)
        if not isinstance(data, dict) or data.get('source') != 'resume':
            return None
        return title_for(stdin_text)[1]
    except Exception:   # fail open on any error: the SessionStart output keeps its other parts (D-32)
        return None


def register(commands, common):
    command = commands.add_parser('session-name', parents=[common],
                                  help='the UserPromptSubmit hook: print the session title the transcript wants '
                                       '(reads the hook JSON on stdin)')
    command.set_defaults(handler=run_session_name)


def run_session_name(args, environ):
    try:
        output = hook_output(sys.stdin.read())
    except Exception:   # a hook never blocks a prompt (D-32)
        return 0
    if output:
        print(json.dumps(output))
    return 0
