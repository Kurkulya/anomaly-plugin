"""Where the loop reads and writes, plus active host and session discovery.

home   durable data (metrics.jsonl, profile.md): option --home, env ANOMALY_HOME,
       env CLAUDE_PLUGIN_OPTION_HOME, then ~/.claude/anomaly.
data   throwaway state (scan state, prompt cache): option --data, env ANOMALY_DATA, then an OS
       cache folder outside home (%LOCALAPPDATA%/anomaly/data on Windows,
       ${XDG_CACHE_HOME:-~/.cache}/anomaly on POSIX). CLAUDE_PLUGIN_DATA is not read (ADR-0070).
       A data folder inside home is an error: throwaway state must never land in home. Readers
       and writers share resolve_data and its default OS cache folder.
host   active AI runtime: option --host, env ANOMALY_HOST, live AI env vars, profile default_host,
       then claude.
session   active session id: option --session, env ANOMALY_SESSION_ID,
          env ANTIGRAVITY_CONVERSATION_ID, env CLAUDE_SESSION_ID, env CLAUDE_CODE_SESSION_ID, else None.
user config   the user's Claude Code folder: option, env ANOMALY_USER_CONFIG, then ~/.claude.
plugin root   this plugin's folder: option, env CLAUDE_PLUGIN_ROOT, then the folder that holds
              this package.

A leading ~ is expanded here, because a userConfig default is not known to be expanded by
Claude Code. A value that is only an unfilled placeholder such as ${user_config.home} counts
as unset, because a skill can reach the shell with its placeholders left as literal text.

TODO(VK, revisit 2027-03-09): the plugins reference is silent on ~ in a userConfig default (checked
2026-12-09); once it documents the expansion, drop the plugin's own — see ADR-0001
"""
import os
import re
import sys
from pathlib import Path

DEFAULT_HOME = '~/.claude/anomaly'
DEFAULT_PROJECTS = '~/.claude/projects'
DEFAULT_USER_CONFIG = '~/.claude'
DEFAULT_PLUGIN_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HOST = 'claude'
ANOMALY_HOME_ENV = 'ANOMALY_HOME'
HOME_ENV = 'CLAUDE_PLUGIN_OPTION_HOME'
PLUGIN_OPTION_SOURCE = 'plugin option'
ANOMALY_DATA_ENV = 'ANOMALY_DATA'
DATA_ENV = 'CLAUDE_PLUGIN_DATA'
HOST_ENV = 'ANOMALY_HOST'
LIVE_HOST_ENVS = (
    ('ANTIGRAVITY_AGENT', 'antigravity'),
    ('CLAUDECODE', 'claude'),
    ('CLAUDE_PLUGIN_ROOT', 'claude'),
    ('CODEX_SANDBOX', 'codex'),
    ('CODEX_CI', 'codex'),
    ('CURSOR_TRACE_ID', 'cursor'),
)
SESSION_ENVS = (
    'ANOMALY_SESSION_ID',
    'ANTIGRAVITY_CONVERSATION_ID',
    'CLAUDE_SESSION_ID',
    'CLAUDE_CODE_SESSION_ID',
)
PROJECTS_ENV = 'ANOMALY_PROJECTS'
USER_CONFIG_ENV = 'ANOMALY_USER_CONFIG'
PLUGIN_ROOT_ENV = 'CLAUDE_PLUGIN_ROOT'
UNFILLED = re.compile(r'\$\{[^{}]*\}')
NOT_ID = re.compile(r'[^A-Za-z0-9_-]')


class PathError(Exception):
    pass


def is_unfilled(value):
    """True when the whole value is an unfilled plugin placeholder like ${...}."""
    return value is not None and UNFILLED.fullmatch(str(value).strip()) is not None


def first_value(*values):
    """First value that is set: not blank and not an unfilled plugin placeholder like ${...}."""
    for value in values:
        text = '' if value is None else str(value).strip()
        if text and not is_unfilled(text):
            return text
    return None


def expand(value):
    return Path(os.path.expanduser(value))


def home_with_source(option, environ):
    """The home folder and where it came from: `--home`, `ANOMALY_HOME`, `plugin option` or `default`."""
    for source, value in (('--home', option), (ANOMALY_HOME_ENV, environ.get(ANOMALY_HOME_ENV)),
                          (PLUGIN_OPTION_SOURCE, environ.get(HOME_ENV))):
        found = first_value(value)
        if found is not None:
            return expand(found), source
    return expand(DEFAULT_HOME), 'default'


def resolve_home(option, environ):
    return home_with_source(option, environ)[0]


def home_notice(option, environ):
    """One line when the --home option was an unfilled placeholder, naming the home used instead."""
    if not is_unfilled(option):
        return None
    return f'home: placeholder unfilled, using {resolve_home(option, environ)}'


def _default_data_dir(environ):
    if sys.platform == 'win32':
        local_app_data = first_value(environ.get('LOCALAPPDATA'))
        if local_app_data is not None:
            return expand(local_app_data) / 'anomaly' / 'data'
        return Path.home() / 'AppData' / 'Local' / 'anomaly' / 'data'
    xdg_cache = first_value(environ.get('XDG_CACHE_HOME'))
    if xdg_cache is not None:
        return expand(xdg_cache) / 'anomaly'
    return expand('~/.cache') / 'anomaly'


def resolve_data(option, environ, home):
    value = first_value(option, environ.get(ANOMALY_DATA_ENV))
    data = _default_data_dir(environ) if value is None else expand(value)
    if data.resolve().is_relative_to(Path(home).resolve()):
        raise PathError(f'data folder {data} is inside home {home}: '
                        'throwaway state must stay outside home')
    return data


def resolve_input(source, option, environ, home):
    """The input file `source` as given, or, for a bare file name that is no file in the working
    folder, the file of that name in the data folder. So a command line can name a file a skill
    wrote into the data folder without the folder's path. `-`, empty, `.`, `..` and None stay."""
    if source in (None, '-', '', '.', '..') or Path(source).name != source or Path(source).is_file():
        return source
    data = resolve_data(option, environ, home)
    return str(data / source)


def resolve_projects(option, environ):
    """The transcript root: `option`, env ANOMALY_PROJECTS, `projects` under env CLAUDE_CONFIG_DIR (where Claude
    Code keeps the transcripts when it is set), then DEFAULT_PROJECTS."""
    config = first_value(environ.get('CLAUDE_CONFIG_DIR'))
    default = DEFAULT_PROJECTS if config is None else Path(config) / 'projects'
    return expand(first_value(option, environ.get(PROJECTS_ENV), default))


def resolve_user_config(option, environ):
    return expand(first_value(option, environ.get(USER_CONFIG_ENV), DEFAULT_USER_CONFIG))


def resolve_plugin_root(option, environ):
    return expand(first_value(option, environ.get(PLUGIN_ROOT_ENV), DEFAULT_PLUGIN_ROOT))


def _live_host(environ):
    for env_name, host in LIVE_HOST_ENVS:
        if first_value(environ.get(env_name)) is not None:
            return host
    return None


def resolve_host(option, environ, default_host=None):
    return first_value(option, environ.get(HOST_ENV), _live_host(environ), default_host, DEFAULT_HOST)


def resolve_session(option, environ):
    return first_value(option, *(environ.get(name) for name in SESSION_ENVS))
