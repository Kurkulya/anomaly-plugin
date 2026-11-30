"""The one owner of "the subagent Bash check reads this input" (ADR-0022), delegating Claude hook
details to `hosts/claude/hooks.py`."""
from .hosts.claude import hooks as claude_hooks

SUBAGENT_BASH_EXEMPT = claude_hooks.SUBAGENT_BASH_EXEMPT


def reads(data):
    """True when the subagent Bash check reads this parsed hook input."""
    return claude_hooks.reads_subagent_bash(data)


def hook_text(stream):
    """The hook input read once from `stream` when the check reads it, else None. Input that cannot be read or is
    not JSON is None: the check fails open (ADR-0022)."""
    return claude_hooks.hook_text(stream)
