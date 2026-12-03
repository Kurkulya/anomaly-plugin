"""Where the loop reads and writes.

home   durable data (metrics.jsonl, profile.md): option --home, env CLAUDE_PLUGIN_OPTION_HOME,
       then ~/.claude/anomaly.
data   throwaway state (scan state, prompt cache): option --data, then env CLAUDE_PLUGIN_DATA,
       then, when this plugin runs from a plugin cache, the data folder Claude Code gives it
       (installed_data). Outside a plugin cache there is no default, and a data folder inside
       home is an error: throwaway state must never land in home. Commands that can work
       without it use resolve_optional_data (None).
user config   the user's Claude Code folder: option, env ANOMALY_USER_CONFIG, then ~/.claude.
plugin root   this plugin's folder: option, env CLAUDE_PLUGIN_ROOT, then the folder that holds
              this package.

A leading ~ is expanded here, because a userConfig default is not known to be expanded by
Claude Code. A value that is only an unfilled placeholder such as ${user_config.home} counts
as unset, because a skill can reach the shell with its placeholders left as literal text.

TODO(VK, revisit 2026-11-15): check whether Claude Code expands ~ in a userConfig default; if it
does, drop the plugin's own expansion — see ADR-0001
"""
import getpass
import os
import re
import stat
import tempfile
from pathlib import Path

DEFAULT_HOME = '~/.claude/anomaly'
DEFAULT_PROJECTS = '~/.claude/projects'
DEFAULT_USER_CONFIG = '~/.claude'
DEFAULT_PLUGIN_ROOT = Path(__file__).resolve().parent.parent
HOME_ENV = 'CLAUDE_PLUGIN_OPTION_HOME'
DATA_ENV = 'CLAUDE_PLUGIN_DATA'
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


def resolve_home(option, environ):
    return expand(first_value(option, environ.get(HOME_ENV), DEFAULT_HOME))


def home_notice(option, environ):
    """One line when the --home option was an unfilled placeholder, naming the home used instead."""
    if not is_unfilled(option):
        return None
    return f'home: placeholder unfilled, using {resolve_home(option, environ)}'


def installed_data(plugin_root):
    """The data folder Claude Code gives an installed plugin, from the plugin's own folder
    <plugins>/cache/<marketplace>/<plugin>/<version>: <plugins>/data/<id>, where <id> is
    <plugin>@<marketplace> with every character other than a letter, digit, _ or - replaced by -.
    None when the folder is not in a plugin cache (a repo checkout)."""
    parts = Path(plugin_root).parts
    if len(parts) < 5 or parts[-5:-3] != ('plugins', 'cache'):
        return None
    marketplace, plugin = parts[-3], parts[-2]
    return str(Path(*parts[:-4], 'data', NOT_ID.sub('-', f'{plugin}@{marketplace}')))


def resolve_data(option, environ, home, plugin_root=DEFAULT_PLUGIN_ROOT):
    value = first_value(option, environ.get(DATA_ENV), installed_data(plugin_root))
    if value is None:
        raise PathError(f'no data folder: pass --data or set {DATA_ENV} '
                        '(scan state and the prompt cache are never written into home)')
    data = expand(value)
    if data.resolve().is_relative_to(Path(home).resolve()):
        raise PathError(f'data folder {data} is inside home {home}: '
                        'throwaway state must stay outside home')
    return data


def resolve_optional_data(option, environ, home, plugin_root=DEFAULT_PLUGIN_ROOT):
    """The data folder like resolve_data, or None when none is given (for readers that can work without it)."""
    if first_value(option, environ.get(DATA_ENV), installed_data(plugin_root)) is None:
        return None
    return resolve_data(option, environ, home, plugin_root)


def resolve_input(source, option, environ, home):
    """The input file `source` as given, or, for a bare file name that is no file in the working
    folder, the file of that name in the data folder when there is one. So a command line can name
    a file a skill wrote into the data folder without the folder's path. `-` and None stay."""
    if source in (None, '-') or Path(source).name != source or Path(source).is_file():
        return source
    data = resolve_optional_data(option, environ, home)
    return source if data is None else str(data / source)


def resolve_projects(option, environ):
    return expand(first_value(option, environ.get(PROJECTS_ENV), DEFAULT_PROJECTS))


def resolve_user_config(option, environ):
    return expand(first_value(option, environ.get(USER_CONFIG_ENV), DEFAULT_USER_CONFIG))


def resolve_plugin_root(option, environ):
    return expand(first_value(option, environ.get(PLUGIN_ROOT_ENV), DEFAULT_PLUGIN_ROOT))


def user_id():
    """Per-user token for temp folders: uid on POSIX, sanitized login name on Windows."""
    if hasattr(os, 'getuid'):
        return str(os.getuid())
    try:
        name = getpass.getuser()
    except (OSError, KeyError, ImportError):
        name = ''
    return NOT_ID.sub('-', name) or 'user'


def temp_data_dir():
    """Per-user temp folder for throwaway data when the real data folder is not writable."""
    return Path(tempfile.gettempdir()) / f'anomaly-data-{user_id()}'


def ensure_temp_data_dir():
    """Create and verify the per-user temp data folder (mode 0700 on POSIX; refuses symlinks and wrong owner)."""
    folder = temp_data_dir()
    if folder.is_symlink():
        raise PathError(f'temp data folder {folder} is a symbolic link')
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or not folder.is_dir():
        raise PathError(f'temp data folder {folder} is not a real folder')
    if hasattr(os, 'getuid'):
        st = folder.lstat()
        if stat.S_ISLNK(st.st_mode):
            raise PathError(f'temp data folder {folder} is a symbolic link')
        if st.st_uid != os.getuid():
            raise PathError(f'temp data folder {folder} is not owned by this user')
        if stat.S_IMODE(st.st_mode) != 0o700:
            os.chmod(folder, 0o700)
            st = folder.lstat()
            if stat.S_IMODE(st.st_mode) != 0o700:
                raise PathError(f'temp data folder {folder} must have mode 0700')
    return folder


def existing_temp_data_dir():
    """The verified per-user temp data folder when it already exists, else None."""
    folder = temp_data_dir()
    if folder.is_symlink() or not folder.is_dir():
        return None
    if hasattr(os, 'getuid'):
        try:
            st = folder.lstat()
        except OSError:
            return None
        if stat.S_ISLNK(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
            return None
    return folder
