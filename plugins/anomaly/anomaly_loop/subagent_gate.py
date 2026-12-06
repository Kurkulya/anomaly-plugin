"""Where the commands ask "does the subagent Bash check read this input" (ADR-0022); the one owner of that
test is `hosts/claude/hooks.py`, which this module delegates to."""
from .hosts.claude import hooks as claude_hooks


def reads(data):
    """True when the subagent Bash check reads this parsed hook input."""
    return claude_hooks.reads_subagent_bash(data)
