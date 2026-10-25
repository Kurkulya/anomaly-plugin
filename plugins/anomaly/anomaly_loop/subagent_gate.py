"""The one owner of "the subagent Bash check reads this input" (ADR-0022): the PreToolUse hook input of a
subagent (it has `agent_id`) other than the exempt agent. Standard library only, with no import from this
package: scripts/anomaly.py imports it to exit before any command module loads."""
import json

SUBAGENT_BASH_EXEMPT = 'anomaly:survey'   # its brief allows shell writes (ADR-0022)


def reads(data):
    """True when the subagent Bash check reads this parsed hook input."""
    return isinstance(data, dict) and bool(data.get('agent_id')) and data.get('agent_type') != SUBAGENT_BASH_EXEMPT


def hook_text(stream):
    """The hook input read once from `stream` when the check reads it, else None. Input that cannot be read or is
    not JSON is None: the check fails open (ADR-0022)."""
    try:
        text = stream.read()
        return text if reads(json.loads(text)) else None
    except Exception:   # fail open on any error, as the check does (ADR-0022)
        return None
