"""check_stories: the checks of stories, decisions and references, behind `check stories` (`check` registers the
command and prints the result).

  stories     exit 1 when stories.md or decisions.md of a work unit breaks the shapes in
              docs/formats.md, or an AC names a missing reference/ or explore/ file, or references.md
              breaks its shape, order or files; oversize files and a bad D-n cite only warn

Each error and warning is one line that starts with its file (`folder:` for a wrong layout); most errors
give the line and the allowed shape: `<file>:<line>: <problem> (<allowed shape>)`.

`frontier`, `docscan`, `mr_body`, `progress` and the slice checks of `check` use names of this module too.
"""
import glob
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

from . import files, log, ports, ticket, ticket_lines
from .constants import PROOF_KINDS, TICKET_ADHOC_DIR, TICKET_NUMBER_DIGITS
from .records import is_date
from .units import OWNER_HOME_DIRS, TICKETS_DIR, is_adhoc, read_optional


STORIES_WARN_BYTES = 6 * 1024
DECISIONS_WARN_BYTES = 8 * 1024
AC_LINE = re.compile(r'^- (AC-\d+)(?!\d)([^:]*):')   # (id, the text before the colon: '' or a proof-kind tag)
D_LINE = re.compile(r'^- D-\d+:')
SPECIFY_STAGE = 'specify'   # the stage of a log.md line (log.LINE) that names the AC ids
SPECIFY_IDS = re.compile(r'ACs: ([^;]*);')   # the start of the text of a specify line
D_TOKEN = re.compile(r'\bD-\d+')
BRACKETED = re.compile(r'\([^()]*\)|\[[^\[\]]*\]')
# The shapes below are the exact text of docs/formats.md; a test holds them to it.
AC_SHAPE = '- AC-1: <criterion>'
AC_TAG_SHAPE = '- AC-1 [' + '|'.join(PROOF_KINDS) + ']: <criterion>'
D_SHAPE = '- D-n: <decision>. Why: <one line>. Source: <where>'
SPECIFY_SHAPE = 'ACs: AC-1, AC-2, …;'
OWNER_SHAPE = '- <item> — owner: <unit, ticket or ADR>'
D_OWNER_SHAPE = '— owner: <unit, ticket or ADR>'
OWNER_MARKER = '— owner:'
TODO_KEY_SHAPE = 'TODO(<owner>, revisit YYYY-MM-DD)'
TODO_KEY = re.compile(r'TODO\([^(),]+, revisit (\d{4}-\d{2}-\d{2})\)')   # the date must also be a real one
BACKTICKED = re.compile(r'`([^`]+)`')
TICKET_REF = re.compile(r'\bticket (\d+)\b(?: (of|in) `([^`]+)`)?')   # (number, 'of' or 'in' or '', unit named after it or '')
ADR_REF = re.compile(r'\bADR-(\d{4})\b')
ADR_FOLDER_CORE = ports.core_default('adr_folder')[0]   # the `adr_folder` port's core default
ADR_GLOBS = ('.anomaly/*/adr/{}-*.md',)   # the adr/ of every unit folder
# A file path is an owner only when it is a ticket file or an ADR file, never any file of the checkout. An ADR
# file in the `adr_folder` port's folder is matched by adr_file_name.
OWNER_FILE = re.compile(r'\.anomaly/[^/]+/tickets/\d+-[^/]+\.md|'
                        + re.escape(TICKET_ADHOC_DIR.as_posix()) + r'/[^/]+\.md|'
                        r'\.anomaly/[^/]+/adr/\d{4}-[^/]+\.md')


def owner_value(line):
    """The owner value of a line: the text after the first `— owner:`, ended at the first `. Why:` or
    `. Source:` (a decisions.md line goes on with them), or None when the line has no marker. A plain
    `owner:` in other text is ignored."""
    _, marker, owner = line.partition(OWNER_MARKER)
    return re.split(r'\. (?:Why|Source):', owner, maxsplit=1)[0] if marker else None


def owner_names_decision(line):
    """True when the owner value holds a D-n token outside brackets. A D-n in round or square brackets
    is a citation, not the owner."""
    owner = owner_value(line)
    return owner is not None and D_TOKEN.search(BRACKETED.sub('', owner)) is not None


def relative_parts(name):
    """The path parts of `name`, or () when it has none, has `..` or has an anchor (a root or a drive, read
    the POSIX way and the Windows way, so the answer is the same on every platform)."""
    path = Path(name)
    anchored = PurePosixPath(name).anchor or PureWindowsPath(name).anchor
    return () if '..' in path.parts or anchored else path.parts


def unit_folders(root, name):
    """The existing unit folders `name` names: a bare name under `<root>/.anomaly/`, or the path
    `.anomaly/<name>`. `.anomaly/adhoc/` only stores adhoc tickets and is no unit. A name the file system
    refuses (too long) names none."""
    parts = relative_parts(name)
    if len(parts) == 1:
        candidates = [root / home / name for home in OWNER_HOME_DIRS]
    elif len(parts) == 2 and parts[0] in OWNER_HOME_DIRS:
        candidates = [root / name]
    else:
        return []
    try:
        return [] if is_adhoc(Path(name)) else [path for path in candidates if path.is_dir()]
    except OSError:
        return []


def adr_folder_path(adr_folder):
    """The ADR folder as a repo-relative POSIX path with no trailing slash. A value that names no folder of the
    repo (no path part such as `.`, `..`, an absolute path or a URL) gives the core folder: an environment that keeps
    its ADRs outside the repo gets `docs/adr` (ADR-0017)."""
    parts = () if '://' in adr_folder else relative_parts(adr_folder)
    return PurePosixPath(*(parts or relative_parts(ADR_FOLDER_CORE))).as_posix()


def adr_file_name(name, adr_folder):
    """True when `name` has the shape of an ADR file, `NNNN-*.md`, directly in the ADR folder."""
    return re.fullmatch(re.escape(adr_folder_path(adr_folder)) + r'/\d{4}-[^/]+\.md', name) is not None


def owner_file_exists(root, name, adr_folder=ADR_FOLDER_CORE):
    """True when `name` is the path of an existing ticket file or ADR file (OWNER_FILE, or a file in the
    `adr_folder`). Any other file, a name with `..` or no path part, an absolute path, or a name the file
    system refuses (too long) names nothing."""
    try:
        posix = Path(name).as_posix()
        return bool(relative_parts(name)) and (OWNER_FILE.fullmatch(posix) is not None
                                               or adr_file_name(posix, adr_folder)) \
            and (root / name).is_file()
    except OSError:
        return False


def adr_globs(number, adr_folder):
    """The glob patterns, relative to the repo root, of the ADR files `NNNN-*.md` for `number` (a digit string or a
    glob such as `[0-9][0-9][0-9][0-9]`): in the `adr_folder` and in the adr/ of every unit folder."""
    return [pattern.format(number) for pattern in ADR_GLOBS] + [f'{glob.escape(adr_folder_path(adr_folder))}/{number}-*.md']


def adr_exists(root, number, adr_folder):
    """True when `NNNN-*.md` for the ADR `number` is in the `adr_folder` or in the adr/ of a unit folder."""
    return any(any(root.glob(pattern)) for pattern in adr_globs(number, adr_folder))


def ticket_exists(root, folder, number, unit):
    """True when `tickets/NN-*.md` exists in the unit folder named by `unit` (a name or path, as in
    unit_folders), or in the checked work-unit `folder` when `unit` is empty. NN is padded to the ticket
    number width."""
    units = unit_folders(root, unit.strip()) if unit else [folder]
    padded = number.zfill(TICKET_NUMBER_DIGITS)
    return any(ticket.find_blocker(path / TICKETS_DIR, padded) for path in units)


def owner_exists(owner, folder, adr_folder=ADR_FOLDER_CORE):
    """True when the owner value carries a `TODO(<owner>, revisit YYYY-MM-DD)` key with a real date, or names
    something in the checkout (no git lookup): a unit folder other than the checked one (a unit is never its
    own owner, also when its bare name is the name of the checked one), the path of a ticket or ADR file,
    `ticket NN` or `ADR-NNNN` (in the `adr_folder`, or the `adr/` of any unit folder). `ticket NN` is `tickets/NN-*.md`
    of the unit named by "of `unit`" right after it, else of the checked work-unit folder; "in `unit`" names no
    ticket. A ticket never passes on its unit alone, and a backticked unit beside a `ticket NN` counts only
    as a path to a ticket or ADR file. `<root>` is the grandparent of the work-unit folder. A bracketed text is a citation and names nothing."""
    if any(is_date(day) for day in TODO_KEY.findall(owner)):
        return True
    folder = Path(folder).resolve()
    root = folder.parent.parent
    plain = BRACKETED.sub('', owner)
    names = [name.strip() for name in BACKTICKED.findall(plain)] + [plain.replace('`', '').strip().rstrip('.')]
    refs = TICKET_REF.findall(plain)
    return (any(owner_file_exists(root, name, adr_folder)
                or not refs and name != folder.name
                and any(path.resolve() != folder for path in unit_folders(root, name))
                for name in names)
            or any(ticket_exists(root, folder, number, unit) for number, word, unit in refs if word != 'in')
            or any(adr_exists(root, number, adr_folder) for number in ADR_REF.findall(plain)))


def owner_missing(shape):
    """The tail of an error line for an owner that exists nowhere in the checkout and has no TODO key."""
    return (f'an owner must exist in the checkout (a unit folder, ticket NN, ADR-NNNN, or the path of a ticket or ADR file) '
            f'or carry {TODO_KEY_SHAPE}; a person or a skill needs the key and a placeholder is never an owner ({shape})')


def ac_ids(text):
    """(ids, errors) for the `- AC-n:` lines of stories.md, tagged (`- AC-n [look]:`) or not: ids maps each AC id
    to the number of the first line that holds it; a repeated id is an error, and so is any text between the id and the
    colon that is not ` [<proof kind>]` (the line still counts as that AC). No owner is looked up."""
    ids, errors = {}, []
    for number, line in enumerate(text.splitlines(), 1):
        match = AC_LINE.match(line)
        if not match:
            continue
        ac, tag = match.groups()
        if tag and not re.fullmatch(ticket_lines.AC_TAG, tag):
            errors.append(f'stories.md:{number}: "{tag.strip()}" after {ac} is no proof-kind tag; an AC carries one '
                          f'of {", ".join(PROOF_KINDS)} or no tag ({AC_TAG_SHAPE})')
        if ac in ids:
            errors.append(f'stories.md:{number}: {ac} is already used on line {ids[ac]}; '
                          f'each AC id is unique ({AC_SHAPE})')
        else:
            ids[ac] = number
    return ids, errors


def uncovered_acs(text, parsed_tickets):
    """(AC id, line number) for each AC of a stories text (ac_ids) that no ticket's `Covers:` names, in file order.
    `parsed_tickets` are `ticket.Ticket` values. `check slice` and `frontier` both use it."""
    covered = {ac for parsed in parsed_tickets for ac in parsed.covers}
    return [(ac, number) for ac, number in ac_ids(text)[0].items() if ac not in covered]


def stories_errors(text, folder, look_up_owners=True, adr_folder=ADR_FOLDER_CORE):
    """Errors for stories.md: duplicate AC ids and Out of scope lines with no `— owner:`, an owner that names a D-n
    outside brackets, or an owner that is not found in the checkout and has no TODO key (the work-unit
    `folder` and the `adr_folder` resolve the names; `look_up_owners=False` skips that last check). Also the ids found."""
    found, errors = ac_ids(text)
    for number, line in out_of_scope_lines(text):
        if OWNER_MARKER not in line:
            errors.append(f'stories.md:{number}: an Out of scope line needs the marker — owner: ({OWNER_SHAPE})')
        elif owner_names_decision(line):
            errors.append(f'stories.md:{number}: an owner is a unit, ticket or ADR, not a D-n ({OWNER_SHAPE})')
        elif look_up_owners and not owner_exists(owner_value(line), folder, adr_folder):
            errors.append(f'stories.md:{number}: {owner_missing(OWNER_SHAPE)}')
    return errors, found


def decisions_errors(text, folder, look_up_owners=True, adr_folder=ADR_FOLDER_CORE):
    """Errors for decisions.md: a `- D-<n>:` line with no `Source:`, or whose `— owner:` names a D-n outside brackets
    or is not found in the checkout and has no TODO key (`look_up_owners=False` skips that last check). A
    `T-n` line needs no Source."""
    errors = []
    for number, line in enumerate(text.splitlines(), 1):
        if not D_LINE.match(line):
            continue
        if 'Source:' not in line:
            errors.append(f'decisions.md:{number}: a decision needs a Source: ({D_SHAPE})')
        elif owner_names_decision(line):
            errors.append(f'decisions.md:{number}: an owner is a unit, ticket or ADR, '
                          f'not a D-n ({D_OWNER_SHAPE})')
        elif look_up_owners and (owner := owner_value(line)) is not None \
                and not owner_exists(owner, folder, adr_folder):
            errors.append(f'decisions.md:{number}: {owner_missing(D_OWNER_SHAPE)}')
    return errors


COMMIT_HASH = re.compile(r'\b[0-9a-f]{7,40}\b')
QUOTE_BEFORE_CITE = re.compile(r'`([^`]+)` \(`?$')
CITE_QUOTE_LINES = 2


def decisions_cite_warnings(text, root):
    """Warnings for the `path:NN` cites of the `- D-<n>:` lines of decisions.md, each path read from the repo
    `root`: a file that is not there, a line past its end, and a backticked quote right before the cite (as
    in "`name` (`path:NN`)") that is not on the cited line or within 2 lines of it. A bare `:NN` is checked
    against the last full path cite before it on the line. A line that names a commit hash (7 to 40 hex
    characters) is skipped, and so is an indented line (an `Amended` line)."""
    warnings = []
    split_files = {}   # path -> its lines, read once
    missing = set()   # paths already warned about as not a file
    for number, line in enumerate(text.splitlines(), 1):
        if not D_LINE.match(line) or COMMIT_HASH.search(line):
            continue
        d_n = line.split(':', 1)[0][2:]
        path = None
        for match in CITE.finditer(line):
            cite = match.group()
            bare = cite.startswith(':')
            if bare:
                if path is None:
                    continue
            elif line.endswith(HOST_PREFIXES, 0, match.start()):
                path = None
                continue
            else:
                path = cite.rsplit(':', 1)[0]
            cited = int(cite.rsplit(':', 1)[1])
            where = f'decisions.md:{number}: {d_n} cites {path}:{cited}'
            target = root / path
            if not target.is_file():
                if not (bare and path in missing):
                    warnings.append(f'{where}, but {path} is not a file under the repo root')
                missing.add(path)
                continue
            if path not in split_files:
                split_files[path] = files.read_text(target, errors='replace').splitlines()
            file_lines = split_files[path]
            if not 1 <= cited <= len(file_lines):
                warnings.append(f'{where}, but {path} has {len(file_lines)} lines')
                continue
            quoted = QUOTE_BEFORE_CITE.search(line, 0, match.start())
            if quoted is not None:
                near = file_lines[max(cited - 1 - CITE_QUOTE_LINES, 0):cited + CITE_QUOTE_LINES]
                if not any(quoted.group(1) in near_line for near_line in near):
                    warnings.append(f'{where}, but `{quoted.group(1)}` is not within {CITE_QUOTE_LINES} lines of it')
    return warnings


def logged_ac_ids(text):
    """(ids, errors) for the `specify:` lines of log.md, read with log.LINE (a line of another shape is not
    read): ids maps each AC id to the number of the first line that names it, in order; a `specify:` line
    without the `ACs: ...;` shape is an error."""
    ids, errors = {}, []
    for number, line in enumerate(text.splitlines(), 1):
        entry = log.LINE.fullmatch(line)
        if entry is None or entry.group(2) != SPECIFY_STAGE:
            continue
        match = SPECIFY_IDS.match(entry.group(3))
        if not match:
            errors.append(f'log.md:{number}: a specify: line must start its text with the ids '
                          f'({SPECIFY_SHAPE})')
            continue
        for ac in re.findall(r'AC-\d+', match.group(1)):
            ids.setdefault(ac, number)
    return ids, errors


def unit_folder(folder):
    """`folder` as a Path; a RecordError `<folder>: not a folder` when it is none (checked by stories and slice,
    and by their commands before the ports resolve through it)."""
    folder = Path(folder)
    if not folder.is_dir():
        raise files.RecordError(f'{folder}: not a folder')
    return folder


def stories(folder, adr_folder=ADR_FOLDER_CORE):
    """(errors, warnings) for a work-unit folder, each a list of one-line strings; `adr_folder` is the folder
    where an ADR owner is looked up besides the adr/ of a unit folder. A missing
    stories.md is an error line; a missing decisions.md or log.md is empty (no decisions, no
    recorded ids). Sizes over 6 KB (stories.md) and 8 KB (decisions.md) only warn, and so do the cites of
    the `- D-n:` lines (decisions_cite_warnings, read from `<root>`). A folder that is not
    `<root>/.anomaly/<unit>` gets one layout error and no owner lookup, since `<root>` is found from that
    layout. An AC that names a `reference/<file>` or `explore/<file>` path in backticks needs that file in the folder
    (named_reference_errors); a references.md, when there is one, is read by references_errors."""
    folder = unit_folder(folder)
    errors, warnings = [], []
    in_layout = folder.resolve().parent.name in OWNER_HOME_DIRS
    if not in_layout:
        errors.append('folder: a work unit is a folder at <root>/.anomaly/<unit>; '
                      'this one is not, so its owners cannot be looked up (move the folder there)')
    stories_text = read_optional(folder / 'stories.md')
    decisions_text = read_optional(folder / 'decisions.md')
    log_text = read_optional(folder / 'log.md')
    if stories_text is None:
        errors.append('stories.md: the file is missing (a work unit keeps its stories in stories.md)')
    else:
        found_errors, found = stories_errors(stories_text, folder, in_layout, adr_folder)
        errors.extend(found_errors)
        named, owned = named_references(stories_text)
        errors.extend(named_reference_errors(named, folder))
        references_text = read_optional(folder / REFERENCES_FILE)
        if references_text is not None:
            errors.extend(references_errors(references_text, folder, {name for _, _, name in named} | owned))
        logged, log_errors = logged_ac_ids(log_text or '')
        errors.extend(log_errors)
        errors.extend(f'log.md:{number}: {ac} was named by a specify: line and is gone from stories.md; '
                      f'an AC id is never renumbered (a withdrawn AC stays in place with an '
                      f'"Amended <date>:" line)'
                      for ac, number in logged.items() if ac not in found)
        if len(stories_text.encode('utf-8')) > STORIES_WARN_BYTES:
            warnings.append('stories.md: over 6 KB; consider splitting the work unit')
    if decisions_text is not None:
        errors.extend(decisions_errors(decisions_text, folder, in_layout, adr_folder))
        if len(decisions_text.encode('utf-8')) > DECISIONS_WARN_BYTES:
            warnings.append('decisions.md: over 8 KB; consider moving settled decisions out')
        if in_layout:
            warnings.extend(decisions_cite_warnings(decisions_text, folder.resolve().parent.parent))
    return errors, warnings


# A host:port right after `://` or `@` is not path:NN; a bare example.com:8080 is reported. The whole
# match is dropped (finditer does not restart inside it), so no tail of the host is reported.
# Known gap: `see @check.py:42` and a URL path `https://host/x/check.py:42` are skipped too.
# A match starts only at a token head (no path char, or one `/` that itself starts a token, before it).
LINE_ANCHOR = re.compile(r'(?<![\w.-])(?<![\w.-]/)(?:[\w.-]+/)*\.*[\w-][\w.-]*\.[A-Za-z]\w*:\d+\b')
HOST_PREFIXES = ('://', '@')
# A cite of decisions.md is a path:NN (LINE_ANCHOR) or a bare :NN that follows a path cite on the same line.
CITE = re.compile(LINE_ANCHOR.pattern + r'|(?<![\w.:/-]):\d+\b')


# ---------- references (read by stories and slice) ----------

REFERENCE_PATH = re.compile(r'(?:reference|explore)/\S*[^\s/]')   # a whole backticked span: a path that ends in a file name
REFERENCES_FILE = 'references.md'
REFERENCES_NONE = 'References: none'
ORIGIN_PREFIX = 'Origin: '
REFERENCE_PREFIX = 'Reference: '
REFERENCE_FILE_TEXT = re.compile(r'(\S+)(.*)')   # (the file, the rest of the line after it)
REFERENCE_VALUES = re.compile(r'; values: (\S+)')
REFERENCES_LINES = ('Origin: <source> · version <id> · saved <date> | Reference: reference/<file> — <what it shows> '
                    '| References: none | blank')


def reference_spans(line):
    """The backticked spans of a line that are a reference path (the whole span, ending in a file name)."""
    return [span for span in BACKTICKED.findall(line) if REFERENCE_PATH.fullmatch(span)]


def out_of_scope_lines(text):
    """`(line number, line)` for each `- ` line under the `## Out of scope` heading of a stories.md text that is
    no AC line, in file order (`stories_errors` and `named_references` both read them)."""
    in_scope_out = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith('#'):
            in_scope_out = line.strip().lower() == '## out of scope'
        if in_scope_out and line.startswith('- ') and not AC_LINE.match(line):
            yield number, line


def named_references(text):
    """(acs, owned) for a stories.md text: acs is `(line number, AC id, path)` for each reference path an AC line
    names in backticks, in file order; owned is the set of paths an Out of scope line with `— owner:` names."""
    acs, owned = [], set()
    for number, line in enumerate(text.splitlines(), 1):
        match = AC_LINE.match(line)
        if match:
            acs.extend((number, match.group(1), span) for span in reference_spans(line))
    for _, line in out_of_scope_lines(text):
        if OWNER_MARKER in line:
            owned.update(reference_spans(line))
    return acs, owned


def in_unit_folder(folder, name):
    """True when `name` is a file of the unit `folder`; a path with `..` or a root is none."""
    parts = relative_parts(name)
    return bool(parts) and folder.joinpath(*parts).is_file()


def named_reference_errors(acs, folder):
    """One error per `named_references` AC entry whose path is not a file of the unit `folder` (a path that
    leaves the folder is refused the same way)."""
    return [f'stories.md:{number}: {ac} names `{name}`, which is not a file in the unit folder '
            f'(a reference is `reference/<file>` or `explore/<file>`, relative to the unit folder)'
            for number, ac, name in acs if not in_unit_folder(folder, name)]


def origin_fields_ok(line):
    """True when an `Origin:` line holds three ` · ` parts: a source, `no version` or `version <id>`, `saved <date>`."""
    parts = line[len(ORIGIN_PREFIX):].split(' · ')
    if len(parts) != 3:
        return False
    source, version, saved = (part.strip() for part in parts)
    return bool(source) and (version == 'no version' or version.startswith('version ') and bool(version[8:].strip())) \
        and saved.startswith('saved ') and bool(saved[6:].strip())


def reference_text_ok(rest):
    """True when the part of a `Reference:` line after its file is ` — <text>`, with `; values: <path>` allowed after."""
    return rest.startswith(' — ') and bool(rest[3:].split('; values:')[0].strip())


def references_errors(text, folder, named):
    """Errors for the text of references.md: a line that is no `Origin:` line, `Reference:` line, `References: none` or
    blank; `References: none` with a `Reference:` line; a `Reference:` line above any `Origin:` line; an `Origin:`
    line with no `Reference:` line under it; a `Reference:` line with no file, whose file or `values:` file is not in
    the unit `folder`, or whose file is not in `named` (the paths an AC or an owned Out of scope line names).
    An `Origin:` line is `Origin: <source> · version <id> · saved <date>` (the middle part may be `no version`); a
    `Reference:` line is `Reference: <file> — <text>`, with an optional `; values: <path>` after the text; a line
    without these fields is a line of no known shape."""
    errors, origin_line, none_line, has_reference, seen_origin = [], None, None, False, False
    for number, line in enumerate(text.splitlines(), 1):
        where = f'{REFERENCES_FILE}:{number}'
        if not line.strip():
            continue
        if line.strip() == REFERENCES_NONE:
            none_line = number
        elif line.startswith(ORIGIN_PREFIX):
            if origin_line is not None:
                errors.append(f'{REFERENCES_FILE}:{origin_line}: an Origin: line has no Reference: line under it ({REFERENCES_LINES})')
            if not origin_fields_ok(line):
                errors.append(f'{where}: a line of no known shape ({REFERENCES_LINES})')
            origin_line, seen_origin = number, True
        elif line.startswith(REFERENCE_PREFIX):
            has_reference = True
            if not seen_origin:
                errors.append(f'{where}: a Reference: line is above any Origin: line ({REFERENCES_LINES})')
                continue
            origin_line = None
            after = line[len(REFERENCE_PREFIX):].strip()
            match = REFERENCE_FILE_TEXT.match(after)
            if match is None or after.startswith('—'):
                errors.append(f'{where}: a Reference: line has no file ({REFERENCES_LINES})')
                continue
            if not reference_text_ok(match.group(2)):
                errors.append(f'{where}: a line of no known shape ({REFERENCES_LINES})')
                continue
            name = match.group(1)
            if not in_unit_folder(folder, name):
                errors.append(f'{where}: {name} is not a file in the unit folder')
            elif name not in named:
                errors.append(f'{where}: {name} is named by no AC and by no Out of scope line with an owner')
            values = REFERENCE_VALUES.search(match.group(2))
            if values and not in_unit_folder(folder, values.group(1)):
                errors.append(f'{where}: {values.group(1)} (values:) is not a file in the unit folder')
        else:
            errors.append(f'{where}: a line of no known shape ({REFERENCES_LINES})')
    if origin_line is not None:
        errors.append(f'{REFERENCES_FILE}:{origin_line}: an Origin: line has no Reference: line under it ({REFERENCES_LINES})')
    if none_line is not None and has_reference:
        errors.append(f'{REFERENCES_FILE}:{none_line}: {REFERENCES_NONE} is in a file that has a Reference: line ({REFERENCES_LINES})')
    return errors
