"""Claude Code `~/.claude/settings*.json` and repo `.claude/settings.local.json` scanning (ADR-0055)."""
import json
import re
from pathlib import Path

MANAGED_DIRS = {   # as the Claude Code documentation on managed settings gives them
    'win32': Path('C:/Program Files/ClaudeCode'),            # documented, and read on this machine
    'darwin': Path('/Library/Application Support/ClaudeCode'),   # documented, unverified (not tried)
    'linux': Path('/etc/claude-code'),                       # documented (also WSL), unverified (not tried)
}   # any other platform has no managed folder here: only the user files are read
LOCAL_SETTINGS = Path('.claude') / 'settings.local.json'   # a repo's local settings file, under its root
CONSOLE_CACHE = 'remote-settings.json'   # the console-delivered policy, cached in the user folder
CLEAR_SERVER = 'mcp__ccd_session_mgmt'   # the MCP server of the session clear tool (D-6)
CLEAR_TOOL = f'{CLEAR_SERVER}__clear_session'
CLEAR_FIELD = 'clear_rule'
MISSING = 'missing'


def settings_files(environ, platform, user_home):
    """The user settings files, the console cache (CONSOLE_CACHE; an undocumented shape, so a hint) and the managed
    settings files (with the `managed-settings.d` drop-ins). `user_home` is the OS user folder, not the anomaly home."""
    config = Path(environ.get('CLAUDE_CONFIG_DIR') or Path(user_home) / '.claude')
    managed = MANAGED_DIRS.get('linux' if platform.startswith('linux') else platform)
    files = [config / 'settings.json', config / LOCAL_SETTINGS.name]
    if managed is not None:
        files += [managed / 'managed-settings.json', *sorted((managed / 'managed-settings.d').glob('*.json'))]
    return files + [config / CONSOLE_CACHE]


def _settings_object(path):
    """The JSON object of one settings file, or None when the file is missing, unreadable, not JSON (nested too
    deep counts) or not an object. The managed file starts with a byte order mark, so files are read as utf-8-sig."""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def settings_data(path):
    """The JSON object of one settings file; an empty one when the file is missing, unreadable, not JSON (nested
    too deep counts) or not an object."""
    data = _settings_object(path)
    return {} if data is None else data


def is_readable(path):
    """True when `path` holds a JSON object (read as settings_data reads it); false for a missing or unreadable file."""
    return _settings_object(path) is not None


def deny_rules(files):
    """The deny rules of the readable settings files (settings_data); a missing or unreadable file adds none."""
    rules = []
    for path in files:
        permissions = settings_data(path).get('permissions')
        found = permissions.get('deny') if isinstance(permissions, dict) else None
        if isinstance(found, list):
            rules += [rule for rule in found if isinstance(rule, str)]
    return rules


def local_allow_rules(repo):
    """The allow rules of the repo's local settings file (LOCAL_SETTINGS, read by settings_data); none when the
    file is missing, unreadable or not JSON, or its permissions hold no allow list. Deny rules are not read."""
    permissions = settings_data(Path(repo) / LOCAL_SETTINGS).get('permissions')
    found = permissions.get('allow') if isinstance(permissions, dict) else None
    return [rule for rule in found if isinstance(rule, str)] if isinstance(found, list) else []


def _glob_pattern(text):
    """Collapse repeated `*` before turning a `*`-glob into a regex body."""
    return '.*'.join(re.escape(part) for part in re.sub(r'\*+', '*', text).split('*'))


def allows_mcp_tool(rules, server, tool):
    """True when an allow rule matches the MCP tool `tool` (`<server>__<name>`): the tool name, the server name, or
    a pattern with `*` after the literal prefix `<server>__` that matches the whole tool name, each `*` any text.
    A glob with no literal server prefix, such as `mcp__*` or `*`, matches nothing: Claude Code skips such an
    allow rule (D-12)."""
    prefix = server + '__'
    return any(rule in (tool, server)
               or (rule.startswith(prefix) and '*' in rule
                   and re.fullmatch(_glob_pattern(rule), tool))
               for rule in rules)


def deny_regex(rule):
    """A `Bash(...)` deny rule as a regex over a whole command; None for any other rule. `*` matches any
    text; a trailing ` *` or the older `:*` also matches the bare command."""
    found = re.fullmatch(r'Bash\((.+)\)', rule)
    if not found or not found.group(1).strip('*'):
        return None
    pattern, tail = found.group(1), ''
    for suffix in (':*', ' *'):
        if pattern.endswith(suffix):
            pattern, tail = pattern[:-2], r'(?:\s.*)?'
            break
    return re.compile(_glob_pattern(pattern) + tail, re.S)


def clear_rule(repo, server=CLEAR_SERVER, tool=CLEAR_TOOL):
    """`{clear_rule: missing}` when no allow rule of the repo's local settings file matches the session clear tool,
    else `{}`; other settings files are not read (D-8)."""
    allowed = allows_mcp_tool(local_allow_rules(repo), server, tool)
    return {} if allowed else {CLEAR_FIELD: MISSING}
