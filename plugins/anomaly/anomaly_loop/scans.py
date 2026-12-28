"""Scans of the environment that tests and runtime checks share: host-delegated settings scanning,
the profile's environment markers, the same markers from the repo override files and their match rule,
and the plugin's name and version from its manifest."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

from . import frontmatter, hosts, paths, repolayer
from .constants import OVERRIDE_KEYS, REPOS_DIR

IDENTIFIER = re.compile(r'[A-Za-z][A-Za-z0-9]*(?:[-:][A-Za-z0-9]+)+')
MANIFEST = Path('.claude-plugin') / 'plugin.json'


def _claude_scanner():
    """Return the Claude settings scanner lazily so `scans` has no eager host-module import."""
    from .hosts.claude import settings_scan
    return settings_scan


def _active_scanner(environ, host=None, default_host=None):
    """Return the settings scanner for the active host, or None when the host does not scan settings."""
    active = hosts.get_host(paths.resolve_host(host, environ, default_host=default_host))
    return getattr(active, 'settings_scan', None)


def settings_files(environ, platform, user_home, host=None, default_host=None):
    """Settings files for the active host; non-Claude hosts scan none."""
    scanner = _active_scanner(environ, host=host, default_host=default_host)
    if scanner is None:
        return []
    return scanner.settings_files(environ, platform, user_home)


def settings_data(path):
    """The JSON object of one settings file; delegated to the Claude settings scanner."""
    return _claude_scanner().settings_data(path)


def is_readable(path):
    """True when `path` holds a JSON object (read as settings_data reads it); false for a missing or unreadable file;
    delegated to the Claude settings scanner."""
    return _claude_scanner().is_readable(path)


def deny_rules(files):
    """The deny rules of the readable settings files; a missing or unreadable file adds none."""
    return _claude_scanner().deny_rules(files)


def local_allow_rules(repo, host=None, environ=None, default_host=None):
    """The allow rules of the repo's local settings file for the active host."""
    scanner = _active_scanner({} if environ is None else environ, host=host, default_host=default_host)
    if scanner is None:
        return []
    return scanner.local_allow_rules(repo)


def allows_mcp_tool(rules, server, tool):
    """True when an allow rule matches the MCP tool `tool` (`<server>__<name>`)."""
    return _claude_scanner().allows_mcp_tool(rules, server, tool)


def deny_regex(rule):
    """A `Bash(...)` deny rule as a regex over a whole command; None for any other rule."""
    return _claude_scanner().deny_regex(rule)


def clear_rule(repo, host=None, environ=None, default_host=None):
    """Host-delegated `clear_rule` status for `conduct next`; non-Claude hosts return `{}`."""
    scanner = _active_scanner({} if environ is None else environ, host=host, default_host=default_host)
    if scanner is None:
        return {}
    return scanner.clear_rule(repo)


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


def plugin_name(plugin_root, plugin_folder):
    """The plugin's name from its manifest, else the name of its folder."""
    try:
        name = json.loads((Path(plugin_root) / MANIFEST).read_text(encoding='utf-8')).get('name')
    except (OSError, ValueError, AttributeError):
        name = None
    return name if isinstance(name, str) and name else Path(plugin_folder).name


def plugin_version(plugin):
    """The `version` text of the manifest of the plugin folder `plugin`, or None when there is none to read."""
    try:
        version = json.loads((plugin / MANIFEST).read_text(encoding='utf-8')).get('version')
    except (OSError, ValueError, AttributeError, RecursionError):
        return None
    return version if isinstance(version, str) and version.strip() else None


def names_this_plugin(context, qualifier, plugin):
    """True when `qualifier` (the part before `:` of a target) is this plugin's name, in any case.
    The name is the manifest's, else the plugin folder's (that of the checkout when there is one)."""
    folder = plugin[1] if plugin else context.plugin_root
    return qualifier.strip().lower() == plugin_name(context.plugin_root, folder).lower()


def is_this_plugins(identifier, plugin_root):
    """True for `<plugin>:<name>` qualified by this plugin's name, in any case (names_this_plugin)."""
    qualifier, colon, _ = identifier.partition(':')
    return bool(colon) and names_this_plugin(SimpleNamespace(plugin_root=plugin_root), qualifier, None)


def profile_markers(values, plugin_root):
    """Identifiers that name agents, tools and skills, with each '-' part of an agent id: every
    agent id in `implementers` and `test_writers` (the stack name is left out; stack lines are read
    as frontmatter.nested reads them, so a line without a stack keeps its whole id), every item of
    `build_skills`, `reviewers` and `gather`, only the first identifier of `mr_tool`,
    `verify_ui` and `ci` (the rest is prose, such as "or the built-in browser"), and
    the first identifier of each `conventions` value: 9 keys.
    A name qualified by this plugin's own name (`<plugin>:<skill>`) is the plugin's, not an environment
    fact, so it is no marker."""
    found = []
    for key in ('implementers', 'test_writers'):
        for line in stack_values(values.get(key, '')):
            found += IDENTIFIER.findall(line)
    for key in ('build_skills', 'reviewers', 'gather'):
        found += IDENTIFIER.findall(values.get(key, ''))
    for key in ('mr_tool', 'verify_ui', 'ci'):
        found += IDENTIFIER.findall(values.get(key, ''))[:1]
    for line in stack_values(values.get('conventions', '')):
        found += IDENTIFIER.findall(line)[:1]
    found = [identifier for identifier in found if not is_this_plugins(identifier, plugin_root)]
    return set(found) | {part for identifier in found for part in identifier.split(':') if '-' in part}


def marker_hits(text, markers):
    """The markers that `text` holds, sorted: a case-sensitive substring match."""
    return [marker for marker in sorted(markers) if marker in text]


def override_files(home):
    """The repo-layer files in home: `<home>/repos/*.md`."""
    return (Path(home) / REPOS_DIR).glob('*.md')


def override_markers(home, plugin_root):
    """The profile_markers of every repo override file in home (`<home>/repos/*.md`, repolayer.read_override): only
    its constants.OVERRIDE_KEYS are read, so only the marker keys among them give markers, by the same rules as in
    profile.md; its other keys give none. A file that is not UTF-8 raises RecordError (fails closed)."""
    found = set()
    for path in override_files(home):
        override = repolayer.read_override(path)[0]
        found |= profile_markers({key: override[key] for key in OVERRIDE_KEYS if key in override}, plugin_root)
    return found
