"""ticket: the reading of a ticket file. `ticket_write` is the only writer of ticket lines; their shapes are
in `ticket_lines`.

A ticket is a markdown file `.anomaly/<work-unit>/tickets/NN-<slug>.md` (or one file in
`.anomaly/adhoc/`). Its state lives in header lines, each plain (`Status: x`) or bold
(`**Status:** x`); both are read. Lines inside a fenced code block are examples: they are never read as
state lines or checkboxes.
"""
import re
from dataclasses import dataclass
from pathlib import Path

from . import files, records_lines, units
from .constants import (KEY_LINE_CORE, TICKET_FIELD_SEPARATOR, TICKET_STATUS_DONE, TICKET_STATUS_HUMAN,
                        TICKET_STATUS_IN_PROGRESS, TICKET_STATUS_NEEDS_INFO, TICKET_STATUS_READY,
                        TICKET_STATUS_UNKNOWN, TICKET_STATUS_WONTFIX, TICKET_NUMBER_DIGITS)
from .files import RecordError
from .ticket_lines import (AC_ID, AC_KIND, AMENDED_LINE, BEHAVIOUR, BLOCKER_NUMBER, CHECKBOX, COPIED_HEAD, HEADING,
                           NUMBERED_TITLE, OPEN_ITEMS, SHOWN_KEYS, STARTED, STATUS_WORD, TOUCH_NOTE, TOUCH_WORD,
                           copied_blocks, fenced, item_block, split_lines, value_of, values_of)

IMPLEMENTER_ROLES = ('implement', 'implement_wide')   # the values of a ticket's `Model:` line: the implementer's model role
MODEL_DEFAULT = IMPLEMENTER_ROLES[0]                  # a ticket without the line runs on this role
WAITS_FOR_PERSON = (TICKET_STATUS_HUMAN, TICKET_STATUS_NEEDS_INFO, TICKET_STATUS_WONTFIX)   # the statuses only a person moves on
STARTS_OR_RUNS = (TICKET_STATUS_READY, TICKET_STATUS_IN_PROGRESS, TICKET_STATUS_DONE)   # the statuses that do not wait
FILE_EXTENSION = re.compile(r'(?:[\w\-]{2}\.[a-z]|\.[a-z]{2})[a-z0-9]*$')   # `main.c`, `a.py`, `.gitignore`; not `e.g`


# ---------- reading ----------

@dataclass(frozen=True)
class Ticket:
    title: str
    status: str                  # 'unknown' when there is no readable Status: line
    blocked_by: str              # the raw Blocked by: value
    has_blocked_line: bool
    blockers: tuple              # ticket numbers ('01', '02'); none for `None`
    blockers_unreadable: bool    # a Blocked by: value that is not `none` and holds no ticket number, or a
                                 # number outside the parentheses that is not two digits
    key: str                     # the first word of the `key_line` line
    covers: tuple                # AC ids, each once; none for `none`
    has_covers_line: bool
    tests: str
    reviewed: str
    verified: str
    green: str
    red: tuple | None            # (sha, test path) or None
    red_changed: tuple           # one reason per Red-changed: line
    ac_kinds: tuple              # the proof kind of each AC checkbox, in file order (ac_kinds)
    proof_kinds: tuple           # the kind word that starts each Proof: line, in file order
    metrics: str
    started: str
    result: str
    has_result_line: bool
    open: str                    # the text after `Open:` or `Open (Low):` on the Result line
    model: str                   # the raw Model: value; MODEL_DEFAULT when there is no such line
    touches: tuple               # the file paths of the Touches: line, each once (touched_paths); none for no line


def parse(text, slug='', key_line=KEY_LINE_CORE):
    """Read a ticket's text into its fields. Ports the old ticket.mjs rules, and reads `Blocked by:`
    plain as well as bold. The key is read from the `key_line` line."""
    lines = split_lines(text)
    skip = fenced(lines)
    bodies = [body for index, (body, _) in enumerate(lines) if index not in skip]
    title = next((m.group(1) for b in bodies if (m := NUMBERED_TITLE.match(b))), None) \
        or next((m.group(1) for b in bodies if (m := HEADING.match(b))), None) or slug

    status = STATUS_WORD.match(value_of(lines, 'Status') or '')
    blocked = value_of(lines, 'Blocked by')
    without_titles = re.sub(r'\([^)]*\)', '', blocked or '')
    says_none = blocked is None or re.search(r'\bnone\b', without_titles, re.I)
    blockers = () if says_none else tuple(BLOCKER_NUMBER.findall(without_titles))
    other_numbers = not says_none and any(len(number) != TICKET_NUMBER_DIGITS
                                           for number in re.findall(r'\b[0-9]+\b', without_titles))
    key = (value_of(lines, key_line) or '').split(None, 1)
    covers = value_of(lines, 'Covers') or ''
    covered = () if re.match(r'none\b', covers, re.I) else tuple(dict.fromkeys(AC_ID.findall(covers)))
    red = value_of(lines, 'Red')
    sha, _, path = red.partition(TICKET_FIELD_SEPARATOR) if red is not None else ('', '', '')
    metrics = value_of(lines, 'Metrics') or ''
    started = STARTED.search(metrics)
    result = value_of(lines, 'Result')
    open_items = OPEN_ITEMS.search(result or '')
    model = value_of(lines, 'Model')
    return Ticket(
        title=title, status=status.group(0) if status else TICKET_STATUS_UNKNOWN, blocked_by=blocked or '',
        has_blocked_line=blocked is not None, blockers=blockers,
        blockers_unreadable=not says_none and (not blockers or other_numbers), key=key[0] if key else '',
        covers=covered, has_covers_line=bool(covers.strip()), tests=value_of(lines, 'Tests') or '',
        reviewed=value_of(lines, 'Reviewed') or '', verified=value_of(lines, 'Verified') or '',
        green=value_of(lines, 'Green') or '', red=(sha, path) if red is not None else None, red_changed=values_of(lines, 'Red-changed'),
        ac_kinds=ac_kinds(lines), proof_kinds=tuple(proof_kind(value) for value in values_of(lines, 'Proof')),
        metrics=metrics, started=started.group(1) if started else '', result=result or '',
        has_result_line=result is not None, open=open_items.group(1) if open_items else '',
        model=MODEL_DEFAULT if model is None else model, touches=touched_paths(value_of(lines, 'Touches')))


def ac_kinds(lines):
    """The proof kind of each AC checkbox outside fenced code blocks, in file order: the tag of a
    `- [ ] AC-n [look]:` copy, else behaviour (an untagged copy, or a tag that is no proof kind)."""
    skip = fenced(lines)
    return tuple((m.group(5) if (m := AC_KIND.match(body)) else BEHAVIOUR)
                 for index, (body, _) in enumerate(lines) if index not in skip and CHECKBOX.match(body))


def proof_kind(value):
    """The kind word that starts a `Proof:` value (`look`, `measure`), or '' for an empty one."""
    return next(iter(value.split()), '')


def looks_like_file(span):
    """True when a backticked part is a file path: it holds a `/`, or ends in a lowercase file extension that
    starts with a letter and has two letters or follows two characters (`a.py`, `notes.md`, `main.c`, `.gitignore`;
    not `constants.LIMIT`, `e.g` or `v1.2`). `touched_paths` and `seams.owner_groups` use it. The narrowing is meant:
    in `owner_groups` a later span such as `v1.2`, `e.g` or `a.c` is a name of the path before it, not an owner path."""
    return '/' in span or FILE_EXTENSION.search(span) is not None


def touched_paths(value):
    """The file paths of a `Touches:` value, each once, in order. A bracketed note (`(new)`, `(`register`, ...)`,
    nested ones too) is dropped whole, so a path or a comma inside it counts for nothing; a path is a word outside
    the brackets that looks like a file (`looks_like_file`: `a/b`, `a.py`, `main.c`, `.gitignore`; not `e.g`
    or `v1.2`) or a backticked word that starts with a capital (`Makefile`), so `X and Y` needs no special case."""
    value = value or ''
    while (bare := TOUCH_NOTE.sub(' ', value)) != value:
        value = bare
    words = ((tick, word.rstrip('.')) for tick, word in TOUCH_WORD.findall(value))
    return tuple(dict.fromkeys(word for tick, word in words
                               if looks_like_file(word) or (tick and word[:1].isupper())))


def state_lines(text, key_line=KEY_LINE_CORE):
    """The lines `ticket show` prints: each state line with bold markers dropped, in SHOWN_KEYS order;
    the key line is shown under the name the `key_line` port gives it; a ticket with no `Model:` line
    shows the resolved one, as `Ticket.model` reads it (the default lives in `parse`)."""
    lines = split_lines(text)
    model = parse(text, key_line=key_line).model
    shown = []
    for key in SHOWN_KEYS:
        key = key_line if key == KEY_LINE_CORE else key
        values = values_of(lines, key) or ([model] if key == 'Model' else [])
        shown += [f'{key}: {value}'.rstrip() for value in values]
    return shown


def resolve_reference(path):
    """The ticket file a ticket argument names: `<unit folder>/NN` is the one `tickets/NN-*.md` file of that
    folder; any other argument (a full file path, an existing file) is returned as given."""
    given = Path(path)
    if not records_lines.is_ticket_number(given.name) or given.exists():
        return path
    matches = find_blockers(given.parent / 'tickets', given.name)
    if len(matches) != 1:
        if matches:
            raise RecordError(f'{len(matches)} ticket files match {given.name} in {given.parent}: '
                              + ', '.join(match.name for match in matches))
        raise RecordError(f'no ticket file {given.name}-*.md in {given.parent / "tickets"} '
                          f'(folder {given.parent}, number {given.name})')
    return matches[0]


def load(path, key_line=KEY_LINE_CORE):
    """(text, Ticket) of a ticket file, read as bytes so no line ending is translated."""
    path = resolve_reference(path)
    text = read_text(path)
    return text, parse(text, slug=Path(path).stem, key_line=key_line)


def read_text(path, what='ticket'):
    """The file's text exactly as stored (a byte order mark kept, no line ending translated).
    `what` names the file in an error, for a caller that reads another line-edited file (the seam ledger)."""
    if str(path) == '-':
        raise RecordError(f'a {what} path of - would read standard input; give a file path')
    try:
        return files.read_input(path, keep_bom=True)
    except (FileNotFoundError, IsADirectoryError):
        raise RecordError(f'{what} file not found: {path}') from None


def find_blocker(folder, number):
    """The ticket file `<number>-*.md` beside the ticket, or None."""
    return next(iter(find_blockers(folder, number)), None)


def find_blockers(folder, number):
    """Every ticket file `<number>-*.md` in the folder, sorted."""
    return sorted(Path(folder).glob(f'{number}-*.md'))


def unfinished_blockers(folder, parsed):
    """(number, status, file) for each blocker that is not done, in the order of `Blocked by:`. A blocker with
    no ticket file in `folder` has no status and no file (both None): it counts as not done."""
    unfinished = []
    for number in parsed.blockers:
        found = find_blocker(folder, number)
        status = load(found)[1].status if found else None
        if status != TICKET_STATUS_DONE:
            unfinished.append((number, status, found))
    return unfinished


def is_blocked(parsed, unfinished):
    """The gate rule, for `ticket gate` and `frontier`: a ticket is blocked when a blocker is not done
    (`unfinished`, from unfinished_blockers) or its `Blocked by:` value cannot be read."""
    return bool(unfinished) or parsed.blockers_unreadable


def waits(parsed):
    """The rule for `ticket gate` and `frontier`, an allow list: a ticket that is not `done` and not `in-progress`
    starts only when its status is `ready-for-agent`; any other status waits, whatever its blockers are."""
    return parsed.status not in STARTS_OR_RUNS


def wait_text(parsed):
    """The reason a ticket that waits is not started: `<status>, waits for a person` for `ready-for-human`,
    `needs-info` and `wontfix`; any other status (a typo, no readable `Status:` line) is named as not ready."""
    if parsed.status in WAITS_FOR_PERSON:
        return f'{parsed.status}, waits for a person'
    return f'status {parsed.status} is not {TICKET_STATUS_READY}'


def blocker_lines(path, unfinished):
    """One line per blocker that is not done (`unfinished`, from unfinished_blockers): its number, its status
    and its file."""
    name = Path(path).name
    return [f'blocked by {number}: no ticket file {number}-*.md next to {name}' if found is None
            else f'blocked by {number}: {status} ({found.name})'
            for number, status, found in unfinished]


ADHOC_TITLE_PREFIX = 'Adhoc: '   # the start of the heading ticket_write.adhoc_ticket writes; `mr body` strips it from the summary


def draft_title(lines):
    """The text after `# ` of the first heading outside fenced code blocks, or None."""
    skip = fenced(lines)
    return next((m.group(1) for i, (body, _) in enumerate(lines) if i not in skip and (m := HEADING.match(body))), None)


COPY_SOURCE_FILES = {'D': 'decisions.md', 'T': 'decisions.md', 'AC': 'stories.md'}   # the planning file that holds the source of each copied kind
COPY_START_CHARS = 60   # how much of each line an `error:` of the copy check shows


def copy_id_of(body):
    """The id (`D-4`, `T-1`, `AC-2`) of the first line of a copied block."""
    box = CHECKBOX.match(body)
    return f'AC-{box.group(4)}' if box else COPIED_HEAD.match(body).group()[2:-1]


def without_checkbox(body):
    """An AC copy line as stories.md has it: the checkbox removed, the proof tag kept."""
    box = CHECKBOX.match(body)
    return box.group(1)[:-1] + box.group(3)[1:].lstrip() + body[box.end():] if box else body


def amended_notes(lines, first, end):
    """The note text after `Amended <date>: ` of each `Amended` line in lines[first:end]; the date is not read."""
    return [re.sub(r'^[:\s]+', '', lines[index][0][AMENDED_LINE.match(lines[index][0]).end():]).rstrip()
            for index in range(first, end)]


def source_block(lines, copy_id):
    """(main line, notes) of the line of `copy_id` in a planning file's lines, with the `Amended` lines right
    under it (as item_block finds them: under a D-n or T-n head it stops at the first unindented `Amended`
    line), or None when it has no such line."""
    block = item_block(lines, copy_id)
    if block is None:
        return None
    end = block[1] + 1
    return lines[block[0]][0].rstrip(), amended_notes(lines, block[0] + 1, end)


def quoted(note):
    """`note` in single quotes, a quote inside it escaped: one word in the printed `fix:` command, which is
    POSIX-shell syntax."""
    return "'" + note.replace("'", "'\\''") + "'"


def copy_check(path, text):
    """(lines, code) of the copy check of a startable ticket's `text`: each copied block against its source
    in the unit folder; a missing source `Amended` line and an id with no source line are `warning:` lines,
    a changed main line an `error:` line and code 2 (ADR-0051). The date of an `Amended` line is not compared."""
    name, folder, out, code, sources = Path(path).name, Path(path).parent.parent, [], 0, {}
    ticket_lines = split_lines(text)
    for first, end in copied_blocks(ticket_lines):
        main, copy_id = ticket_lines[first][0].rstrip(), copy_id_of(ticket_lines[first][0])
        source_name = COPY_SOURCE_FILES[copy_id.split('-')[0]]
        if source_name not in sources:
            source = units.read_optional(folder / source_name)
            sources[source_name] = None if source is None else split_lines(source)
        if sources[source_name] is None:
            continue
        found = source_block(sources[source_name], copy_id)
        if found is None:
            out.append(f'warning: {name}: {copy_id} has no line in {source_name}')
            continue
        source_main, source_notes = found
        if without_checkbox(main) != source_main:
            out.append(f"error: {name}: {copy_id} differs from {source_name} (ticket: '{main[:COPY_START_CHARS]}…' · "
                       f"source: '{source_main[:COPY_START_CHARS]}…'); fix by hand after a yes")
            code = 2
            continue
        have = set(amended_notes(ticket_lines, first + 1, end))
        missing = [note for note in dict.fromkeys(source_notes) if note not in have]
        if missing:
            where = quoted(str(Path(path).absolute()))
            out.append(f'warning: {name}: {copy_id} copy misses {len(missing)} Amended line(s) of {source_name}; '
                       f"fix: anomaly.py ticket amend {where} --after {copy_id} {' '.join(quoted(note) for note in missing)}")
    return out, code


def startable_copy_check(path, parsed, text):
    """(lines, code) of `copy_check` for a ticket that is `ready-for-agent` and not in the adhoc folder, else
    ([], 0): the one filter `ticket gate` and `frontier` share."""
    if parsed.status != TICKET_STATUS_READY or units.is_adhoc(Path(path).parent):
        return [], 0
    return copy_check(path, text)
