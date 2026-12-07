"""Claude Code hook handlers and pure-data formatters (`SessionStart`, `PreToolUse`, `UserPromptSubmit`, start notes, and the session title on resume)."""
from dataclasses import dataclass
import json
import shlex
from typing import Any

from ..base import HooksSpec

ENV_FILE_ENV = 'CLAUDE_ENV_FILE'
SESSION_START_EVENT = 'SessionStart'
PRE_TOOL_USE_EVENT = 'PreToolUse'
USER_PROMPT_SUBMIT_EVENT = 'UserPromptSubmit'
BUILD_START_NOTES = (
    'host note (claude): every subagent brief and follow-up must route answers through SubagentHandback; '
    'send follow-ups and resumes via SendMessage to the agent ID.',
)
CONDUCT_START_NOTES = (
    'host note (claude): subagents and runners return answers through SubagentHandback; '
    'when a runner returns `waiting: <agent ids> <why>`, relay any incoming SubagentHandback from those agent IDs '
    'verbatim via SendMessage to that runner, and treat `waiting: <command id> verify` as no news until close '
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
    """Return Claude PreToolUse deny JSON when a subagent Bash call writes a file through the shell, else None."""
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


def parse_session_id(stdin_text: str) -> str | None:
    """Extract `session_id` from optional Claude SessionStart hook JSON on stdin, or None."""
    if not stdin_text or not stdin_text.strip():
        return None
    try:
        data = json.loads(stdin_text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    from ... import privacy
    session_id = data.get('session_id')
    if not isinstance(session_id, str) or not privacy.is_identifier(session_id):
        return None
    return session_id


def session_start(nudge_line: str | None, stdin_text: str = '') -> dict[str, Any]:
    """Build Claude SessionStart hook JSON from an optional nudge message and stdin JSON."""
    payload: dict[str, Any] = {}
    if nudge_line:
        payload['systemMessage'] = nudge_line
    session_id = parse_session_id(stdin_text)
    if session_id:
        payload['hookSpecificOutput'] = {
            'hookEventName': SESSION_START_EVENT,
            'additionalContext': f'anomaly session: {session_id}',
        }
    from . import session_name
    title = session_name.resume_title(stdin_text)
    if title:
        payload.setdefault('hookSpecificOutput', {'hookEventName': SESSION_START_EVENT})['sessionTitle'] = title
    return payload


def export_home(environ: Any) -> bool:
    """Append `export ANOMALY_HOME=<option home>` to the file `CLAUDE_ENV_FILE` names (ADR-0071).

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


def start_notes(stage: str) -> tuple[str, ...]:
    """Return Claude-specific start notes for `stage` (`build`, `review`, or `conduct`), or `()` otherwise."""
    return START_NOTES_BY_STAGE.get(stage, ())


@dataclass(frozen=True)
class ClaudeHooks(HooksSpec):
    """Plug 2 implementation for Claude Code."""

    entries: tuple[str, ...] = (SESSION_START_EVENT, PRE_TOOL_USE_EVENT, USER_PROMPT_SUBMIT_EVENT)

    def session_start(self, nudge_line: str | None, stdin_text: str = '') -> dict[str, Any]:
        return session_start(nudge_line, stdin_text)

    def subagent_bash(self, data: Any) -> dict[str, Any] | None:
        return subagent_bash(data)

    def hook_text(self, stream: Any) -> str | None:
        return hook_text(stream)

    def start_notes(self, stage: str) -> tuple[str, ...]:
        return start_notes(stage)

    def session_env(self, environ: Any) -> bool:
        return export_home(environ)


HOOKS = ClaudeHooks()
