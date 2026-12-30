"""Claude Code hook handlers and pure-data formatters (`SessionStart`, `SubagentStart`, `PreToolUse`, `UserPromptSubmit`, start notes, and the session title on resume)."""
from dataclasses import dataclass
import json
from pathlib import Path
import shlex
from typing import Any

from ..base import USER_PROMPT_SUBMIT_EVENT, HooksSpec

ENV_FILE_ENV = 'CLAUDE_ENV_FILE'
SESSION_START_EVENT = 'SessionStart'
PRE_TOOL_USE_EVENT = 'PreToolUse'
SUBAGENT_START_EVENT = 'SubagentStart'
READ_RULE = ('Open files in the plugin folder with Read, cat or head, never sed: '
             'some policy hooks block other commands there.')
BUILD_START_NOTES = (
    'host note (claude): every subagent brief and follow-up must route answers through SubagentHandback; '
    'send follow-ups and resumes via SendMessage to the agent ID.',
)
CONDUCT_START_NOTES = (
    'host note (claude): subagents and runners return answers through SubagentHandback; '
    'when a runner returns `waiting: <agent ids> <why>`, relay any incoming SubagentHandback from those agent IDs '
    'verbatim via SendMessage to that runner, and treat `waiting: <command id> verify`, handed back or arriving as a message, as no news until close '
    'summary or `stop:`; the host\'s enter-worktree tool is `EnterWorktree` and its exit-worktree tool is `ExitWorktree`.',
)
START_NOTES_BY_STAGE = {
    'build': BUILD_START_NOTES,
    'review': BUILD_START_NOTES,
    'conduct': CONDUCT_START_NOTES,
}


def reads_subagent_bash(data: Any) -> bool:
    """True when Claude's PreToolUse subagent-bash check reads this parsed hook input."""
    return isinstance(data, dict) and bool(data.get('agent_id'))


def hook_text(stream: Any) -> str | None:
    """Read hook input once from `stream` when the subagent Bash check reads it, else None (fail open)."""
    try:
        text = stream.read()
        return text if reads_subagent_bash(json.loads(text)) else None
    except Exception:   # fail open on any error, as the check does (ADR-0022)
        return None


def subagent_bash(data: Any) -> dict[str, Any] | None:
    """Return Claude PreToolUse deny JSON when a subagent Bash call writes a file through the shell, else None.
    Input that reads_subagent_bash refuses gives None before the command is read."""
    if not reads_subagent_bash(data):
        return None
    from ... import shell
    reason = shell.subagent_bash_reason(data)
    if not reason:
        return None
    return {
        'hookSpecificOutput': {
            'hookEventName': PRE_TOOL_USE_EVENT,
            'permissionDecision': 'deny',
            'permissionDecisionReason': reason,
        }
    }


def _hook_data(stdin_text: str) -> dict[str, Any] | None:
    """Parse optional Claude SessionStart hook JSON on stdin into a dict, or None."""
    if not stdin_text or not stdin_text.strip():
        return None
    try:
        data = json.loads(stdin_text)
    except (ValueError, TypeError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def parse_session_id(stdin_text: str) -> str | None:
    """Extract `session_id` from optional Claude SessionStart hook JSON on stdin, or None."""
    data = _hook_data(stdin_text)
    if data is None:
        return None
    from ... import privacy
    session_id = data.get('session_id')
    if not isinstance(session_id, str) or not privacy.is_identifier(session_id):
        return None
    return session_id


CLEAR_COMPACT_SOURCES = ('clear', 'compact')


def parse_source(stdin_text: str) -> str | None:
    """Extract `source` from optional Claude SessionStart hook JSON on stdin, or None."""
    data = _hook_data(stdin_text)
    source = data.get('source') if data is not None else None
    return source if isinstance(source, str) else None


def session_start(nudge_line: str | None, stdin_text: str = '') -> dict[str, Any]:
    """Build Claude SessionStart hook JSON from an optional nudge message and stdin JSON."""
    payload: dict[str, Any] = {}
    if nudge_line:
        payload['systemMessage'] = nudge_line
    session_id = parse_session_id(stdin_text)
    if session_id:
        payload['hookSpecificOutput'] = {
            'hookEventName': SESSION_START_EVENT,
            'additionalContext': f'anomaly session: {session_id}\n{READ_RULE}',
        }
    from . import session_name
    title = session_name.resume_title(stdin_text)
    if title:
        payload.setdefault('hookSpecificOutput', {'hookEventName': SESSION_START_EVENT})['sessionTitle'] = title
    return payload


def subagent_note() -> dict[str, Any]:
    """Build Claude SubagentStart hook JSON holding the plugin read rule; hooks.json picks the agents."""
    return {'hookSpecificOutput': {'hookEventName': SUBAGENT_START_EVENT, 'additionalContext': READ_RULE}}


def export_home(environ: Any) -> bool:
    """Append `export ANOMALY_HOME=<option home>` to the file `CLAUDE_ENV_FILE` names (ADR-0119).

    Writes only when the plugin option `home` is set, `ANOMALY_HOME` is not and `CLAUDE_ENV_FILE` is set.
    Returns True when the line was written; a failed write returns False and raises nothing.
    """
    from ... import paths
    option_home = paths.first_value(environ.get(paths.HOME_ENV))
    env_file = paths.first_value(environ.get(ENV_FILE_ENV))
    if option_home is None or env_file is None or paths.first_value(environ.get(paths.ANOMALY_HOME_ENV)):
        return False
    try:
        line = f'export {paths.ANOMALY_HOME_ENV}={shlex.quote(option_home)}\n'.encode('utf-8')
        with open(env_file, 'a+b') as handle:
            if handle.seek(0, 2) > 0:
                handle.seek(-1, 2)
                if handle.read(1) != b'\n':
                    line = b'\n' + line   # a last line without a newline would join the export line
            handle.write(line)
    except (OSError, UnicodeError):
        return False
    return True


def _home_split(home: Any, home_source: str, default_home: Any, home_exported: bool) -> str | None:
    from ... import paths
    if home_source != paths.PLUGIN_OPTION_SOURCE or home_exported or Path(home).resolve() == default_home.resolve():
        return None
    return (f'The plugin home option is {home} but skills use {default_home}: '
            f'set {paths.ANOMALY_HOME_ENV}={home} in the env block of Claude Code settings.')


def _old_data_folder(environ: Any, data: Any) -> str | None:
    from ... import paths
    value = paths.first_value(environ.get(paths.DATA_ENV))
    if value is None:
        return None
    old_data = paths.expand(value)
    if not old_data.is_dir() or old_data.resolve() == Path(data).resolve():
        return None
    if not any(entry.is_file() for entry in old_data.rglob('*')):
        return None
    return f'Old data folder {old_data} is no longer read: delete it when you like.'


def _stray_records(home: Any, default_home: Any) -> str | None:
    from ... import constants
    if Path(home).resolve() == default_home.resolve():
        return None
    holds = ((default_home / constants.WORK_UNITS_FILE).is_file(), (default_home / constants.LENSES_FILE).is_file(),
             (default_home / constants.ANOMALIES_DIR).is_dir(), (default_home / constants.IDEAS_DIR).is_dir())
    if not any(holds):
        return None
    return (f'{default_home} also holds anomaly records (written by v0.2.0 skills): '
            f'move them to {home} by hand if you want them counted.')


def hook_only_findings(environ: Any, home: Any, home_source: str, home_exported: bool,
                       data: Any) -> tuple[str, ...]:
    """The hook-only sentences of the upgrade notice (AC-20, D-21): home split, old data folder, stray records.

    `home`, `home_source` (`paths.home_with_source`) and `data` are those the `nudge` run resolved. Only the hook
    process sees the plugin variables, so `doctor` never shows these (D-21). A check that cannot read the disk
    gives no sentence; nothing here raises (a hook never blocks a start)."""
    from ... import paths
    default_home = paths.home_with_source(None, {})[0]
    sentences = []
    for check in (lambda: _home_split(home, home_source, default_home, home_exported),
                  lambda: _old_data_folder(environ, data), lambda: _stray_records(home, default_home)):
        try:
            sentence = check()
        except OSError:
            continue
        if sentence:
            sentences.append(sentence)
    return tuple(sentences)


def start_notes(stage: str) -> tuple[str, ...]:
    """Return Claude-specific start notes for `stage` (`build`, `review`, or `conduct`), or `()` otherwise."""
    return START_NOTES_BY_STAGE.get(stage, ())


@dataclass(frozen=True)
class ClaudeHooks(HooksSpec):
    """Plug 2 implementation for Claude Code."""

    entries: tuple[str, ...] = (SESSION_START_EVENT, SUBAGENT_START_EVENT, PRE_TOOL_USE_EVENT,
                                USER_PROMPT_SUBMIT_EVENT)

    def session_start(self, nudge_line: str | None, stdin_text: str = '') -> dict[str, Any]:
        return session_start(nudge_line, stdin_text)

    def subagent_note(self) -> dict[str, Any] | None:
        return subagent_note()

    def subagent_bash(self, data: Any) -> dict[str, Any] | None:
        return subagent_bash(data)

    def hook_text(self, stream: Any) -> str | None:
        return hook_text(stream)

    def start_notes(self, stage: str) -> tuple[str, ...]:
        return start_notes(stage)

    def session_env(self, environ: Any) -> bool:
        return export_home(environ)

    def hook_only_findings(self, environ: Any, home: Any, home_source: str, home_exported: bool,
                           data: Any) -> tuple[str, ...]:
        return hook_only_findings(environ, home, home_source, home_exported, data)

    def keeps_backfill_line(self, stdin_text: str) -> bool:
        return parse_source(stdin_text) not in CLEAR_COMPACT_SOURCES


HOOKS = ClaudeHooks()
