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
from .constants import (BUILD_SKILLS, CI_ADAPTERS, DEFAULT_HOST_KEY, DEFAULT_TICKET_KEY, EVAL_MONTH_DEFAULT,
                        GLOSSARY_FILE_CORE, MR_ADAPTERS, MR_LINES_DEFAULT, PARALLEL_TICKETS_DEFAULT, PORTS,
                        PROFILE_FILE)
from .files import RecordError, read_input
from .paths import DEFAULT_HOST

PROFILE_KEYS = ('tracker', 'glossary_file', 'ticket_key', 'branch_pattern', 'commit_style',
                'implementers', 'mr_tool', 'verify_ui', 'issue_source')
OPTIONAL_KEYS = ('build_skills', 'plugin_repo', 'default_host', 'test_writers', 'conventions', 'reviewers',
                 'gather', 'ci', 'feedback', 'models', 'models.claude', 'models.antigravity', 'models.codex',
                 'models.cursor', 'models.generic', 'user_stops', 'key_line', 'adr_folder', 'mr_lines',
                 'parallel_tickets', 'prompt_excerpts', 'session_names', 'finding_text', 'reference_source',
                 'eval_month_usd')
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


def finding_text(profile):
    """True only when the profile's `finding_text` is `on` (default off): `raised collect` then saves finding text too."""
    value = profile.values.get('finding_text')
    return is_set(value) and value.strip() == 'on'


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
    a regular expression, a `prompt_excerpts`, `session_names` or `finding_text` other than `on` or `off`, a `default_host` outside the known host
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
    if key == 'finding_text' and value not in ('on', 'off'):
        raise RecordError('profile set: finding_text is on or off')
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


# ---------- the key cards: the plain-words text of every key, printed by `profile explain` ----------

@dataclass(frozen=True)
class KeyCard:
    """The fixed text of one key. `default` is what the key keeps when it is skipped (a required key) or the
    default (an optional key). `values` is set for a key with fixed values, `format` for a key of several lines
    or of a list; the command prints each only when it is set."""
    meaning: str
    what: str
    used_by: str
    default: str
    values: str = ''
    format: str = ''


PORT_DEFAULTS = {key: ', '.join(items) for _, _, key, items in PORTS}   # the core default of each port key
BY_NAMES = 'names separated by commas or lines'
BY_LENS_LINES = 'names separated by commas or lines; each `<lens>: <agent>` line stands on its own line'
CORE_MODELS = "each role's core model (anomaly ports prints them)"


def models_card(host):
    alias = ' The bare `models` key means `models.claude`.' if host == 'claude' else ''
    return KeyCard(
        f'the model for each role on the {host} host',
        f'A role is one kind of work an agent does, such as review. This key sets its model on {host}.' + alias,
        'The ports command and every skill that starts an agent, to pick its model.',
        CORE_MODELS, format='one `role: model` or `role: model effort` per line; a save replaces every line')


KEY_CARDS = {
    'tracker': KeyCard(
        'where your work items live',
        'The tool or place that holds tickets and stories.',
        'The slice, conduct and ship skills, to read and update tickets.', PORT_DEFAULTS['tracker']),
    'glossary_file': KeyCard(
        'the file with the project vocabulary',
        'A file in the repo root that defines the words of the project.',
        'The interview and specify skills and the docs checks, to keep the words the same.',
        GLOSSARY_FILE_CORE),
    'ticket_key': KeyCard(
        'the pattern of one ticket key',
        'A regular expression that matches one ticket key, such as ABC-12, in a branch name.',
        'The measure command, for the ticket keys of each metrics row.', DEFAULT_TICKET_KEY),
    'branch_pattern': KeyCard(
        'how branches are named',
        'The shape of a branch name, with a type, a key and a short slug.',
        'The build and ship skills, when they create a branch.', PORT_DEFAULTS['branch_pattern']),
    'commit_style': KeyCard(
        'how commit messages are written',
        'The shape of a commit message, such as type(scope): summary.',
        'The build skills, when they write a commit.', PORT_DEFAULTS['commit_style']),
    'implementers': KeyCard(
        'the agent that writes code, per stack',
        'A stack is one part of the code, such as web or mobile. Each stack names the agent that writes its code.',
        'The build and conduct skills, to pick the agent for each ticket.', PORT_DEFAULTS['implementers'],
        format='one `stack: agent` per line; a save replaces every line'),
    'mr_tool': KeyCard(
        'the tool that opens merge requests',
        'An MR is a merge request. This tool opens and updates it. Without it, the MR body is only printed.',
        'The ship skill and the mr command.', PORT_DEFAULTS['mr_tool'], values=' or '.join(sorted(MR_ADAPTERS))),
    'verify_ui': KeyCard(
        'the tool that checks a user interface',
        'A skill or tool that walks through the screens a ticket changes.',
        'The build and review skills, for tickets with user interface criteria.', PORT_DEFAULTS['verify_ui']),
    'issue_source': KeyCard(
        'where requirements come from',
        'The place of the requirements, and whether the loop may only read it or also write to it.',
        'The interview and specify skills, to read the requirements.', PORT_DEFAULTS['issue_source']),
    'build_skills': KeyCard(
        'the skills that mean build work',
        'A session that runs one of these skills counts as build work in the metrics.',
        'The digest and calibrate commands, to sort sessions by kind.', 'none: no session counts as build', format=BY_NAMES),
    'plugin_repo': KeyCard(
        'the plugin folder in its git checkout',
        'Needed only when the installed plugin is a git-ignored copy with no repository of its own.',
        'The checks that need the plugin repository.', "the plugin's own folder and repository"),
    'default_host': KeyCard(
        'the AI host used when none is named',
        'A host is the AI program that runs the skills. This key picks one when no flag or variable names it.',
        'Every command, to choose the host.', DEFAULT_HOST,
        values=', '.join(DEFAULT_HOST_VALUES[:-1]) + ' or ' + DEFAULT_HOST_VALUES[-1]),
    'test_writers': KeyCard(
        'the agent that writes acceptance tests, per stack',
        'A stack is one part of the code. Each stack names the agent that writes its acceptance tests.',
        'The build and conduct skills.', PORT_DEFAULTS['test_writers'],
        format='one `stack: agent` per line; a save replaces every line'),
    'conventions': KeyCard(
        'the conventions doc, per stack',
        'A doc of your own rules, read after the repo docs. Each stack names its path.',
        'The build and review skills.', PORT_DEFAULTS['conventions'],
        format='one `stack: path` per line; a save replaces every line'),
    'reviewers': KeyCard(
        'the reviewers added to the plugin ones, or put in place of one',
        'Agents that review a change beside the three reviewers of the plugin. A `<lens>: <agent>` line, with the lens '
        '`code` or `security`, makes that agent replace the plugin reviewer of the lens. A name with no lens is added.',
        'The review skill.', PORT_DEFAULTS['reviewers'], format=BY_LENS_LINES),
    'gather': KeyCard(
        'the context skills added to reading the repo',
        'Skills that collect more context before a task starts.',
        'The interview, specify and build skills.', PORT_DEFAULTS['gather'], format=BY_NAMES),
    'ci': KeyCard(
        'the tool that watches CI',
        'The tool that watches the CI pipeline of a commit and reads its logs. '
        'The values today: ' + ', '.join(sorted(CI_ADAPTERS)) + '.',
        'The ci command and the ship skill.', PORT_DEFAULTS['ci']),
    'feedback': KeyCard(
        'the tool that shows the explore result',
        'A tool or command that shows how the built work behaves, such as an emulator or curl.',
        'The explore skill.', PORT_DEFAULTS['feedback']),
    'reference_source': KeyCard(
        'how the interview fetches the files of a reference',
        'A reference is an outside file the work follows, such as a design. This names the source and how its '
        'files are fetched, such as `claude-design`.',
        'The interview skill.', PORT_DEFAULTS['reference_source']),
    'models': models_card('claude'),
    **{f'models.{host}': models_card(host) for host in DEFAULT_HOST_VALUES},
    'user_stops': KeyCard(
        'the user stops set to auto or ask',
        'A user stop is a point where a skill waits for you. `auto` goes on alone; `ask` waits for you.',
        'The conduct and build skills.', "each stop's core value (anomaly ports prints them)",
        format='one `name: auto` or `name: ask` per line; a save replaces every line'),
    'key_line': KeyCard(
        'the name of the ticket line that holds the key',
        'Each ticket has a line that holds its key. This key names that line.',
        'The ticket command and the checks of tickets.', PORT_DEFAULTS['key_line']),
    'adr_folder': KeyCard(
        'the folder for ADR drafts',
        'An ADR is a short record of one decision. This is the repo folder its drafts are moved to.',
        'The ship skill and the check stories command.', PORT_DEFAULTS['adr_folder']),
    'mr_lines': KeyCard(
        'the size budget of one MR, in changed lines',
        'A bigger MR is marked "over budget", and the slice skill proposes a split.',
        'The slice and conduct skills.', str(MR_LINES_DEFAULT), values='a positive whole number'),
    'parallel_tickets': KeyCard(
        'the ticket limit of one work unit',
        'The most tickets of one work unit that run at the same time.',
        'The conduct next command, which starts no ticket above it, and the ports command, which prints it.',
        str(PARALLEL_TICKETS_DEFAULT), values='a positive whole number'),
    'prompt_excerpts': KeyCard(
        'keep a short excerpt of each prompt',
        'With `on`, the measure command keeps a short, redacted excerpt of each typed prompt.',
        'The measure command, for repeated prompts.', 'off', values='on or off'),
    'session_names': KeyCard(
        'print the session name line',
        'With `off`, skills stop printing the `session name:` line when they start.',
        'The skills, at their start, and the worklog command.', 'on', values='on or off'),
    'finding_text': KeyCard(
        'keep the text of review findings',
        'Each review finding is saved in your home folder without its text; `on` also saves the path, line, problem and fix of new findings. With `off`, `anomaly raised forget-text --write` removes stored text.',
        'The raised commands, for review findings.', 'off', values='on or off'),
    'eval_month_usd': KeyCard(
        'the eval cap of one calendar month, in dollars',
        'The cap for the list-price dollars of the paid bench sessions of one calendar month.',
        'The digest command, which shows the eval spend against it, the ports command, which prints it, and the '
        'bench run, bench skill and bench replay commands, which stop at it.',
        str(EVAL_MONTH_DEFAULT), values='a positive whole number'),
}
