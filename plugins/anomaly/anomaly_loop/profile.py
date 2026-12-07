"""The profile: environment facts that live outside the plugin, in <home>/profile.md.

Format: a frontmatter block (see frontmatter.py); an indented line continues the previous
value (used for `implementers`, one stack per line). Anything after the closing `---` is
ignored. A key is missing when it is absent, blank, or still a template placeholder such as
`<agent id>` (for a multi-line value, when every line is one). A profile that is not UTF-8 is
read as empty, and the missing-profile line says why, so the commands still run (ADR-0001).
"""
import re
from dataclasses import dataclass
from pathlib import Path

from . import frontmatter
from .constants import BUILD_SKILLS, DEFAULT_HOST_KEY, DEFAULT_TICKET_KEY, PROFILE_FILE
from .files import RecordError, read_input

PROFILE_KEYS = ('tracker', 'glossary_file', 'ticket_key', 'branch_pattern', 'commit_style',
                'implementers', 'mr_tool', 'verify_ui', 'issue_source')
OPTIONAL_KEYS = ('build_skills', 'plugin_repo', 'default_host', 'test_writers', 'conventions', 'reviewers',
                 'gather', 'ci', 'feedback', 'models', 'models.claude', 'models.antigravity', 'models.codex',
                 'models.cursor', 'models.generic', 'user_stops', 'key_line', 'adr_folder', 'mr_lines',
                 'prompt_excerpts', 'session_names')
KNOWN_KEYS = PROFILE_KEYS + OPTIONAL_KEYS
PLACEHOLDER_LINE = re.compile(r'(?:[^:<>]+:\s*)?<[^<>]*>')


def parse_profile(text):
    return frontmatter.split(text)[0]


def is_placeholder(value):
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    return bool(lines) and all(PLACEHOLDER_LINE.fullmatch(line) for line in lines)


def is_set(value):
    """True when a value counts as given: not absent, not blank, not only template placeholders."""
    return bool(value) and not is_placeholder(value)


def one_line(value):
    """A value on one line: each run of white space, line breaks included, becomes one space."""
    return ' '.join(value.split())


def list_names(value):
    """The names of a list value: separated by commas or lines, one pair of surrounding `[ ]` and a
    leading `- ` on a name dropped; a value or name that is not set (is_set) gives no name."""
    if not is_set(value):
        return ()
    value = value.strip()
    if value.startswith('[') and value.endswith(']'):
        value = value[1:-1]
    names = (item.strip().removeprefix('- ').strip() for line in value.splitlines() for item in line.split(','))
    return tuple(name for name in names if is_set(name))


def compile_ticket_key(value):
    try:
        return re.compile(value)
    except re.error:
        return None


@dataclass
class Profile:
    values: dict
    exists: bool
    path: Path = Path(PROFILE_FILE)
    unreadable: str = ''   # why an existing file could not be read; it is then read as empty

    @property
    def missing(self):
        return [key for key in PROFILE_KEYS if not is_set(self.values.get(key))]

    @property
    def invalid(self):
        value = self.values.get('ticket_key')
        return ['ticket_key'] if is_set(value) and compile_ticket_key(value) is None else []


def read_profile(home):
    """The profile read from <home>/profile.md; OSError (no file, no access) and RecordError (not UTF-8) propagate."""
    path = Path(home) / PROFILE_FILE
    return Profile(values=parse_profile(read_input(path)), exists=True, path=path)


def load_profile(home):
    path = Path(home) / PROFILE_FILE
    try:
        return read_profile(home)
    except OSError:
        return Profile(values={}, exists=False, path=path)
    except RecordError as error:
        return Profile(values={}, exists=True, path=path, unreadable=str(error))


def ticket_key_pattern(profile):
    value = profile.values.get('ticket_key')
    return (compile_ticket_key(value) if is_set(value) else None) or re.compile(DEFAULT_TICKET_KEY)


def default_host(profile):
    """The profile's `default_host` when set (not blank or a `<...>` placeholder), else None."""
    value = profile.values.get(DEFAULT_HOST_KEY)
    return one_line(value) if is_set(value) else None


def prompt_excerpts(profile):
    """The profile's `prompt_excerpts` (`on` or `off`), None when it is not set; measure keeps a prompt
    excerpt only for `on`."""
    value = profile.values.get('prompt_excerpts')
    return value.strip() if is_set(value) else None


def session_names(profile):
    """False when the profile's `session_names` is `off`, else True (the default is on): the stage starts
    print the `session name:` line only for True."""
    value = profile.values.get('session_names')
    return not (is_set(value) and value.strip() == 'off')


def build_skills(profile):
    """The skills that mark a session as build work: the profile's `build_skills` (names separated
    as list_names reads them, a leading `/` on a name dropped), else constants.BUILD_SKILLS (empty:
    no session is `build`). A blank value, or one that is only template placeholders, counts as not set."""
    names = (name.lstrip('/').strip() for name in list_names(profile.values.get('build_skills')))
    return tuple(name for name in names if name) or BUILD_SKILLS


def missing_message(profile):
    """One line naming the missing keys, or None when the profile is complete."""
    if not profile.missing and not profile.invalid:
        return None
    if profile.unreadable:
        head = f'{profile.unreadable}, so it is read as empty'
    else:
        head = str(profile.path) if profile.exists else f'not found at {profile.path}'
    parts = ['profile: ' + head]
    if profile.missing:
        parts.append('missing keys: ' + ', '.join(profile.missing))
    if profile.invalid:
        parts.append('ticket_key is not a valid pattern, the default is used')
    parts.append('run /anomaly:setup')
    return '; '.join(parts)


# ---------- what profile set checks and writes ----------

BOM = chr(0xFEFF)   # a byte order mark; written as a code point so the file holds no invisible character
DEFAULT_HOST_VALUES = ('claude', 'antigravity', 'codex', 'cursor', 'generic')


def check_setting(key, value):
    """The value `profile set` writes for `key`, stripped; RecordError says why a key or value is refused: a key
    outside PROFILE_KEYS and OPTIONAL_KEYS, a value `load` reads as missing (is_set), a `ticket_key` that is not
    a regular expression, a `prompt_excerpts` or `session_names` other than `on` or `off`, a `default_host` outside the known host
    names, or a value line that is `---` or starts with `#`."""
    if key not in KNOWN_KEYS:
        raise RecordError(f'profile set: unknown key {key}; the keys are ' + ', '.join(KNOWN_KEYS))
    value = value.strip()
    unquoted = frontmatter.strip_quotes(value).strip()
    if not is_set(value) or not is_set(unquoted):
        raise RecordError(f'profile set: {key} needs a value that is not blank or a <placeholder>')
    if key == 'ticket_key' and compile_ticket_key(value) is None:
        raise RecordError(f'profile set: ticket_key is not a valid regular expression: {value}')
    if key == 'prompt_excerpts' and value not in ('on', 'off'):
        raise RecordError('profile set: prompt_excerpts is on or off')
    if key == 'session_names' and value not in ('on', 'off'):
        raise RecordError('profile set: session_names is on or off')
    if key == DEFAULT_HOST_KEY and value.lower() not in DEFAULT_HOST_VALUES:
        raise RecordError('profile set: default_host must be one of ' + ', '.join(DEFAULT_HOST_VALUES))
    if any(line.strip() == '---' or line.strip().startswith('#') for line in value.splitlines()):
        raise RecordError('profile set: a value line may not be --- or start with #')
    return value


def with_key(text, key, value):
    """The profile text with `key` set to `value`: the last `key:` line of the frontmatter block and its indented
    lines are replaced (a value of several lines is `key:` and one indented line each), or the key is added
    before the closing `---`. The old block ends where frontmatter.split ends it: blank and `#` lines are
    skipped and an indented line after them is still its value. Blank and `#` lines, a byte order mark and
    the line ending of the file stay."""
    bom = BOM if text.startswith(BOM) else ''
    eol = '\r\n' if '\r\n' in text else '\n'
    lines = text.removeprefix(bom).splitlines()
    close = next((number for number, line in enumerate(lines) if number and line.strip() == '---'), None)
    if not lines or lines[0].strip() != '---' or close is None:
        raise RecordError('profile set: the profile has no frontmatter block (a line `---` at the top and one below)')
    parts = [line.strip() for line in value.splitlines() if line.strip()]
    new = [f'{key}: {parts[0]}'] if len(parts) == 1 else [f'{key}:'] + [f'  {line}' for line in parts]
    starts = [number for number in range(1, close) if lines[number][:1] not in (' ', '\t', '#')
              and (found := frontmatter.KEY_LINE.match(lines[number])) and found.group(1) == key]
    if not starts:
        lines[close:close] = new
    else:
        dropped = []
        for number in range(starts[-1] + 1, close):   # the block ends where frontmatter.split ends it
            line = lines[number]
            if line[:1] in (' ', '\t') and line.strip() and not line.lstrip().startswith('#'):
                dropped.append(number)
            elif frontmatter.KEY_LINE.match(line):
                break
        lines = [row for number, line in enumerate(lines) if number not in dropped
                 for row in (new if number == starts[-1] else [line])]
    return bom + eol.join(lines) + eol
