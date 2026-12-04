"""Scans of the environment that tests and runtime checks share: the deny-shape matcher, the allow rules of a repo's
local settings and their MCP tool match, the profile's environment markers, the same markers from the repo override
files, their match rule and the repo-layer names."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

from . import flags, frontmatter, repolayer
from .constants import OVERRIDE_KEYS, REPOS_DIR

MANAGED_DIRS = {   # as the Claude Code documentation on managed settings gives them
    'win32': Path('C:/Program Files/ClaudeCode'),            # documented, and read on this machine
    'darwin': Path('/Library/Application Support/ClaudeCode'),   # documented, unverified (not tried)
    'linux': Path('/etc/claude-code'),                       # documented (also WSL), unverified (not tried)
}   # any other platform has no managed folder here: only the user files are read
IDENTIFIER = re.compile(r'[A-Za-z][A-Za-z0-9]*(?:[-:][A-Za-z0-9]+)+')
LOCAL_SETTINGS = Path('.claude') / 'settings.local.json'   # a repo's local settings file, under its root
CONSOLE_CACHE = 'remote-settings.json'   # the console-delivered policy, cached in the user folder


def settings_files(environ, platform, user_home):
    """The user settings files, the console cache (CONSOLE_CACHE; an undocumented shape, so a hint) and the managed
    settings files (with the `managed-settings.d` drop-ins). `user_home` is the OS user folder, not the anomaly home."""
    config = Path(environ.get('CLAUDE_CONFIG_DIR') or user_home / '.claude')
    managed = MANAGED_DIRS.get('linux' if platform.startswith('linux') else platform)
    files = [config / 'settings.json', config / LOCAL_SETTINGS.name]
    if managed is not None:
        files += [managed / 'managed-settings.json', *sorted((managed / 'managed-settings.d').glob('*.json'))]
    return files + [config / CONSOLE_CACHE]


def _settings_object(path):
    """The JSON object of one settings file, or None when the file is missing, unreadable, not JSON (nested too
    deep counts) or not an object. The managed file starts with a byte order mark, so files are read as utf-8-sig."""
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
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
        rules += [rule for rule in found or [] if isinstance(rule, str)]
    return rules


def local_allow_rules(repo):
    """The allow rules of the repo's local settings file (LOCAL_SETTINGS, read by settings_data); none when the
    file is missing, unreadable or not JSON, or its permissions hold no allow list. Deny rules are not read."""
    permissions = settings_data(Path(repo) / LOCAL_SETTINGS).get('permissions')
    found = permissions.get('allow') if isinstance(permissions, dict) else None
    return [rule for rule in found if isinstance(rule, str)] if isinstance(found, list) else []


def allows_mcp_tool(rules, server, tool):
    """True when an allow rule matches the MCP tool `tool` (`<server>__<name>`): the tool name, the server name, or
    a pattern with `*` after the literal prefix `<server>__` that matches the whole tool name, each `*` any text.
    A glob with no literal server prefix, such as `mcp__*` or `*`, matches nothing: Claude Code skips such an
    allow rule (D-12)."""
    prefix = server + '__'
    return any(rule in (tool, server)
               or (rule.startswith(prefix) and '*' in rule
                   and re.fullmatch('.*'.join(re.escape(part) for part in rule.split('*')), tool))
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
    return re.compile('.*'.join(re.escape(part) for part in pattern.split('*')) + tail, re.S)


def denying_rules(text, rules):
    """The `rules` (each once, in order) whose Bash pattern (deny_regex) fully matches the whole `text`; the text is
    not split, so a compound line (`a && b`) is matched as one."""
    found = []
    for rule in dict.fromkeys(rules):
        pattern = deny_regex(rule)
        if pattern and pattern.fullmatch(text):
            found.append(rule)
    return found


def stack_values(value):
    """The values of a per-stack key without their stack names: each stack's value, then each line without a stack."""
    named, other = frontmatter.nested(value)
    return list(named.values()) + other


def is_this_plugins(identifier, plugin_root):
    """True for `<plugin>:<name>` qualified by this plugin's name, in any case (flags.names_this_plugin)."""
    qualifier, colon, _ = identifier.partition(':')
    return bool(colon) and flags.names_this_plugin(SimpleNamespace(plugin_root=plugin_root), qualifier, None)


def profile_markers(values, plugin_root):
    """Identifiers that name agents, tools and skills, with each '-' part of an agent id: every
    agent id in `implementers` and `test_writers` (the stack name is left out; stack lines are read
    as frontmatter.nested reads them, so a line without a stack keeps its whole id), every item of
    `build_skills`, `reviewers`, `gather` and `upstream_repo`, only the first identifier of `mr_tool`,
    `verify_ui`, `ci` and `upstream_tool` (the rest is prose, such as "or the built-in browser"), and
    the first identifier of each `conventions` value: 11 keys. An identifier holds a `-` or `:`, so of
    `upstream_repo` only such an owner or name becomes a marker, and a plain `owner/plugin` gives none.
    A name qualified by this plugin's own name (`<plugin>:<skill>`) is the plugin's, not an environment
    fact, so it is no marker."""
    found = []
    for key in ('implementers', 'test_writers'):
        for line in stack_values(values.get(key, '')):
            found += IDENTIFIER.findall(line)
    for key in ('build_skills', 'reviewers', 'gather', 'upstream_repo'):
        found += IDENTIFIER.findall(values.get(key, ''))
    for key in ('mr_tool', 'verify_ui', 'ci', 'upstream_tool'):
        found += IDENTIFIER.findall(values.get(key, ''))[:1]
    for line in stack_values(values.get('conventions', '')):
        found += IDENTIFIER.findall(line)[:1]
    found = [identifier for identifier in found if not is_this_plugins(identifier, plugin_root)]
    return set(found) | {part for identifier in found for part in identifier.split(':') if '-' in part}


def marker_hits(text, markers):
    """The markers that `text` holds, sorted: a case-sensitive substring match, the one rule for the
    neutrality test and the upstream report check (which case-folds the text and the markers first)."""
    return [marker for marker in sorted(markers) if marker in text]


def override_files(home):
    """The repo-layer files in home: `<home>/repos/*.md`."""
    return (Path(home) / REPOS_DIR).glob('*.md')


def repo_layer_names(home):
    """The names of the repositories that have a repo-layer file in home (`<home>/repos/<name>.md`): repository
    names are environment facts too."""
    return {path.stem for path in override_files(home)}


def override_markers(home, plugin_root):
    """The profile_markers of every repo override file in home (`<home>/repos/*.md`, repolayer.read_override): only
    its constants.OVERRIDE_KEYS are read, so only the marker keys among them give markers, by the same rules as in
    profile.md; its other keys give none. A file that is not UTF-8 raises RecordError (fails closed)."""
    found = set()
    for path in override_files(home):
        override = repolayer.read_override(path)[0]
        found |= profile_markers({key: override[key] for key in OVERRIDE_KEYS if key in override}, plugin_root)
    return found
