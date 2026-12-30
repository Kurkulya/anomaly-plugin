"""ticket: the one owner of every ticket line shape, and the only writer of ticket lines. It is also the
writer of the dated `Amended` lines of planning files (stories.md, decisions.md).

A ticket is a markdown file `.anomaly/<work-unit>/tickets/NN-<slug>.md` (or one file in
`.anomaly/adhoc/`). Its state lives in header lines, each plain (`Status: x`) or bold
(`**Status:** x`); both are read, and a rewritten line keeps its own shape.

  show        print the state lines; warn when `Blocked by:` is missing
  gate        exit 0 only when every blocker is `done` and the ticket is `ready-for-agent` (or `in-progress`);
              a startable ticket's copies are checked (exit 2 on a changed main line, ADR-0051)
  set-status  rewrite `Status:`; `in-progress` also writes `Metrics: started <t>`
  result      tick the ACs, write `Status: done`, `Result:` and `Metrics:`
  open        rewrite the `Open:` items of a done ticket's `Result:` line (a fix branch closed some)
  reviewed    add or replace `Reviewed: <sha>`        (additive line)
  verified    add or replace `Verified: <sha>`        (additive line)
  red         write `Red: <sha> · <test path>` (the first one, or a different sha, removes the earlier
              `Red-changed:` lines), or add `Red-changed: <reason>`  (additive lines)
  built       write `Built: <t>`, when the build of an in-progress ticket ended; the first time is kept
  proof       write `Proof: look <report path>` or `Proof: measure <command> = <value>`,
              replacing the line of that kind; on a ticket with no behaviour AC it stands in for `Red:`,
              and a look or measure AC needs its `Proof:` line on any ticket
  adhoc       write `.anomaly/adhoc/<date>-<slug>.md` under the main checkout from a task text or --from a checked draft
  amend       add one `Amended <date>: <text>` line per note, in order, at the end of a file, or --after an AC-n / D-n / T-n
              line of a ticket / stories.md / decisions.md; one refused note writes none

Writing is a text edit: only the named lines change, every other byte (line endings, a missing
final newline) stays. A new line goes after the nearest line that comes before it in LINE_ORDER
and takes the line ending of that neighbour. Handlers never read the clock: `args.now` and
`args.today` come from the CLI; the git calls go through gitrepo. Lines inside a fenced code
block are examples: they are never read as state lines or checkboxes. A leading byte order mark
is kept on write and does not hide the first line.
"""
import argparse
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from . import files, gitrepo, paths, ports, privacy, records, records_lines, units
from .constants import (KEY_LINE_CORE, NO_START_WARNING, PROOF_KINDS, TICKET_ADHOC_DIR, TICKET_FIELD_SEPARATOR, TICKET_SLUG_MAX_CHARS,
                        TICKET_STATUS_DONE, TICKET_STATUS_HUMAN, TICKET_STATUS_IN_PROGRESS, TICKET_STATUS_NEEDS_INFO,
                        TICKET_STATUS_READY, TICKET_STATUS_UNKNOWN, TICKET_STATUS_WONTFIX, TICKET_START_UNKNOWN,
                        TICKET_NUMBER_DIGITS, TICKET_TIME_FORMAT, TICKET_TITLE_MAX_CHARS)
from .files import RecordError
from .records import require_one_line

LINE_ORDER = ('Status', 'Metrics', 'Built', 'Reviewed', 'Verified', 'Green', 'Red', 'Red-changed', 'Proof', 'Result')
HEADER_KEYS = (KEY_LINE_CORE, 'Covers', 'Blocked by', 'Tests', 'Model')   # where a line goes when none before it exists
SHOWN_KEYS = ('Status', 'Blocked by', 'Covers', KEY_LINE_CORE, 'Tests', 'Model', 'Repro', 'Base', 'Built', 'Reviewed', 'Verified',
              'Green', 'Red', 'Red-changed', 'Proof')   # Base: the work unit's integration branch, which build reads here;
                                      # KEY_LINE_CORE marks the slot of the key line, shown under the `key_line` name
IMPLEMENTER_ROLES = ('implement', 'implement_wide')   # the values of a ticket's `Model:` line: the implementer's model role
MODEL_DEFAULT = IMPLEMENTER_ROLES[0]                  # a ticket without the line runs on this role
METRIC_COUNTS = (('full suites', 'suites'), ('type-checks', 'type_checks'), ('reviewer passes', 'reviewer_passes'),
                 ('High', 'high'), ('fix rounds', 'fix_rounds'), ('changed lines', 'changed_lines'))   # Metrics: label, count
WAITS_FOR_PERSON = (TICKET_STATUS_HUMAN, TICKET_STATUS_NEEDS_INFO, TICKET_STATUS_WONTFIX)   # the statuses only a person moves on
STARTS_OR_RUNS = (TICKET_STATUS_READY, TICKET_STATUS_IN_PROGRESS, TICKET_STATUS_DONE)   # the statuses that do not wait
BOM = chr(0xFEFF)   # a byte order mark; written as a code point so the file holds no invisible character
BEHAVIOUR, LOOK, MEASURE, DOCS = PROOF_KINDS  # unpacked, so the words keep one owner; a changed length fails here;
                                              # the order is behaviour, look, measure, docs
PROOF_LINE_KINDS = (LOOK, MEASURE)          # the kinds a `Proof:` line proves: behaviour has `Red:`, docs needs no line
PROOF_WAVE = 'wave'                         # an old `Proof: look wave <n>` line: a look proof still open, read, never written

LINE_SPLIT = re.compile(r'(\r\n|\n|\r)')
FENCE = re.compile(r'\s{0,3}(`{3,}|~{3,})')
NUMBERED_TITLE = re.compile(rf'#\s*[0-9]{{{TICKET_NUMBER_DIGITS}}}:\s*(.+?)\s*$')
HEADING = re.compile(r'#\s+(\S.*?)\s*$')
STATUS_WORD = re.compile(r'[\w-]+')
AC_ID = re.compile(r'AC-\d+')
AMEND_TARGET = re.compile(r'(?:AC|D|T)-\d+')
AMENDED_LINE = re.compile(r'(\s*)Amended \d{4}-\d{2}-\d{2}\b')
CHECKBOX_MARK = r'[ xX]'   # the mark inside an AC checkbox `[ ]`: open, or ticked in either case
CHECKBOX = re.compile(rf'(\s*[-*+]\s+\[)({CHECKBOX_MARK})(\]\s*\**AC-(\d+)(?!\d))')
AC_TAG = rf' \[({"|".join(PROOF_KINDS)})\]'   # the proof-kind tag after an AC id, one space after it (group 1: the kind)
AC_KIND = re.compile(rf'{CHECKBOX.pattern}{AC_TAG}:')   # group 5: the tag of an AC copy, as in stories.md
STARTED = re.compile(r'\bstarted\s+(\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2})?)')
UNKNOWN_START = re.compile(rf'\bstarted\s+{re.escape(TICKET_START_UNKNOWN)}\b')
OPEN_ITEMS = re.compile(r'\bOpen(?:\s*\([^)]*\))?:\s*(.+)$')
BLOCKER_NUMBER = re.compile(rf'\b([0-9]{{{TICKET_NUMBER_DIGITS}}})\b')
BLOCKED_UNREADABLE = 'is not only two-digit ticket numbers (NN)'   # the end of every message about an unreadable Blocked by: value
TOUCH_NOTE = re.compile(r'\([^()]*\)')   # a bracketed note with no bracket inside it
TOUCH_WORD = re.compile(r'(`?)([\w.\-/]+)\1')   # a word, with the backticks around it when it has them
FILE_EXTENSION = re.compile(r'(?:[\w\-]{2}\.[a-z]|\.[a-z]{2})[a-z0-9]*$')   # `main.c`, `a.py`, `.gitignore`; not `e.g`


# ---------- lines ----------

class Lines(list):
    """The lines of a text as [body, ending] pairs; `bom` is a byte order mark that began the text."""
    bom = ''


def split_lines(text):
    """The lines of `text` with their own endings; join_lines gives `text` back."""
    bom = BOM if text.startswith(BOM) else ''
    parts = LINE_SPLIT.split(text[len(bom):])
    lines = Lines([parts[i], parts[i + 1] if i + 1 < len(parts) else ''] for i in range(0, len(parts), 2))
    if lines and lines[-1] == ['', '']:
        lines.pop()
    lines.bom = bom
    return lines


def join_lines(lines):
    return lines.bom + ''.join(body + end for body, end in lines)


def fenced(lines):
    """Indexes of the lines inside a fenced code block, fence lines included. A fence is three or
    more backticks or tildes; it ends at a line of only that character, at least as long."""
    inside, marker = set(), None
    for index, (body, _) in enumerate(lines):
        match = FENCE.match(body)
        if marker is None:
            if match:
                marker = match.group(1)
                inside.add(index)
            continue
        inside.add(index)
        if match and set(body.strip()) == {marker[0]} and len(body.strip()) >= len(marker):
            marker = None
    return inside


def label(key):
    """Matches a header line of this key, plain or bold; group 1 is the label, group 2 the value."""
    return re.compile(rf'(\*\*{re.escape(key)}:\*\*|{re.escape(key)}:)[ \t]*(.*?)[ \t]*$')


def find_lines(lines, key):
    """Indexes of every line of this key outside fenced code blocks, in file order."""
    pattern, skip = label(key), fenced(lines)
    return [index for index, (body, _) in enumerate(lines) if index not in skip and pattern.match(body)]


COPIED_HEAD = re.compile(r'- [DT]-\d+:')   # the first line of a copied decision or term block


def copied_blocks(lines):
    """The blocks a ticket copies, in file order, as (first, end) line indexes, `end` one past the last
    line: a `- D-n:` or `- T-n:` line with the indented `Amended` lines right under it, or an AC checkbox
    line with the `Amended` lines right under it, indented or not (as `amend` writes them). Lines inside
    fenced code blocks are not copies."""
    skip, blocks, under_ac = fenced(lines), [], False
    for index, (body, _) in enumerate(lines):
        if index in skip:
            continue
        if blocks and blocks[-1][1] == index and (under_ac or body[:1].isspace()) and AMENDED_LINE.match(body):
            blocks[-1][1] = index + 1
        elif COPIED_HEAD.match(body) or CHECKBOX.match(body):
            blocks.append([index, index + 1])
            under_ac = not COPIED_HEAD.match(body)
    return [tuple(block) for block in blocks]


def value_of(lines, key):
    """The first value of this key, or None when the file has no such line."""
    found = find_lines(lines, key)
    return label(key).match(lines[found[0]][0]).group(2) if found else None


def values_of(lines, key):
    pattern = label(key)
    return tuple(pattern.match(lines[index][0]).group(2) for index in find_lines(lines, key))


def line_ending(lines):
    return next((end for _, end in lines if end), '\n')


def insert_after(lines, index, body):
    """Insert one line after lines[index]. It takes that line's ending; when that line is the last
    one and has none, it gets the file's ending and the new line has none, so a missing final
    newline stays missing."""
    end = lines[index][1]
    if not end:
        lines[index][1] = line_ending(lines)
    lines.insert(index + 1, [body, end])


def anchor(lines, key):
    """The index after which a new line of this key goes: the last line of a key at or before it in
    LINE_ORDER, else the last header line, else the title."""
    before = LINE_ORDER[:LINE_ORDER.index(key) + 1] if key in LINE_ORDER else ()
    for keys in (before, HEADER_KEYS):
        found = [index for name in keys for index in find_lines(lines, name)]
        if found:
            return max(found)
    return 0


def put_line(lines, key, value):
    """Set the key's line to `value`: the first existing line keeps its label shape and ending;
    otherwise a plain line is added."""
    found = find_lines(lines, key)
    if found:
        set_value(lines, found[0], key, value)
    elif lines:
        insert_after(lines, anchor(lines, key), f'{key}: {value}')
    else:
        lines.append([f'{key}: {value}', ''])


def set_value(lines, index, key, value):
    """Rewrite the value of the key's line at `index`; its label shape and ending stay."""
    body = lines[index][0]
    match = label(key).match(body)
    gap = body[match.end(1):match.start(2)] or ' '
    lines[index][0] = body[:match.end(1)] + gap + value


def add_line(lines, key, value):
    insert_after(lines, anchor(lines, key), f'{key}: {value}')


def remove_lines(lines, key):
    """Delete every line of this key outside fenced code blocks. When the last line of a file with no
    final newline goes, the line before it becomes the last and has no ending either."""
    for index in reversed(find_lines(lines, key)):
        end = lines[index][1]
        del lines[index]
        if not end and index > 0 and index == len(lines):
            lines[index - 1][1] = ''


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


# ---------- writing ----------

def check_sha(value, name='sha'):
    if not privacy.COMMIT_ID.fullmatch(value):
        raise RecordError(f'{name} must be a commit id in lowercase hex (7 to 12, 40 or 64 digits), got: {value}')
    return value


def named_commit(repo, value):
    """The full id of the commit a ticket line names, or None when the value is not a commit id or no
    commit of the repository has it."""
    return gitrepo.resolve_commit(repo, value) if privacy.COMMIT_ID.fullmatch(value) else None


def not_a_commit(value):
    """Why a ticket line's value names no commit: it is not a commit id, or no commit has it."""
    if not privacy.COMMIT_ID.fullmatch(value):
        return f'{value} is not a commit id'
    return f'{value} is not a commit of this repository'


def check_status(value):
    if not STATUS_WORD.fullmatch(value):
        raise RecordError(f'status must be one word of letters, digits, _ and -, got: {value}')
    return value


def require_status(lines):
    """Refuse a file with no Status: line: it is no ticket (a wrong path), so no ticket line goes into it."""
    if not find_lines(lines, 'Status'):
        raise RecordError('the ticket has no Status: line')


def set_status(text, status, now):
    """The text with `Status:` rewritten; `in-progress` also gets `Metrics: started <now>` unless the
    ticket already holds a start time (a resumed ticket keeps its first one)."""
    lines = split_lines(text)
    require_status(lines)
    put_line(lines, 'Status', check_status(status))
    metrics = value_of(lines, 'Metrics') or ''
    if status == TICKET_STATUS_IN_PROGRESS and not STARTED.search(metrics):
        started = f'started {now.strftime(TICKET_TIME_FORMAT)}'
        # a ticket closed with `started unknown` keeps the rest of its line (the counts) when it is reopened
        put_line(lines, 'Metrics', UNKNOWN_START.sub(started, metrics, count=1) if UNKNOWN_START.search(metrics)
                 else started)
    return join_lines(lines)


def record_built(text, now):
    """The text with `Built: <now>`, when the build of an in-progress ticket ended, or None when the ticket
    already holds the line: the first time stays. Another status is refused."""
    lines = split_lines(text)
    require_status(lines)
    status = parse(text).status
    if status != TICKET_STATUS_IN_PROGRESS:
        raise RecordError(f'ticket built takes a ticket that is {TICKET_STATUS_IN_PROGRESS}, this one is {status}')
    if find_lines(lines, 'Built'):
        return None
    put_line(lines, 'Built', now.strftime(TICKET_TIME_FORMAT))
    return join_lines(lines)


def record_sha(text, key, sha):
    """The text with one `Reviewed: <sha>`, `Verified: <sha>` or `Green: <sha>` line, added or replaced."""
    lines = split_lines(text)
    require_status(lines)
    put_line(lines, key, check_sha(sha))
    return join_lines(lines)


def record_red(text, sha, *paths):
    """The text with `Red: <sha> · <test path>[ · <test path>…]`, added or replaced: one path for each
    test file of the red commit. A `Red-changed:` reason covers only
    the edits after the red commit it was written for, so a sha that differs from the one already
    recorded, or a first `Red:` line, starts a new red step and removes the earlier `Red-changed:`
    lines (a note written for "no Red line" ends when the red commit arrives). The same sha again
    keeps them; one id may be the start of the other (a short id and the full one)."""
    lines = split_lines(text)
    require_status(lines)
    current = parse(text).red
    if not current or not (current[0].startswith(sha) or sha.startswith(current[0])):
        remove_lines(lines, 'Red-changed')
    if not paths:
        raise RecordError('give at least one test path')
    named = [require_one_line('the test path', path) for path in paths]
    if any(TICKET_FIELD_SEPARATOR.strip() in path for path in named):
        raise RecordError(f'a test path may not hold {TICKET_FIELD_SEPARATOR.strip()!r}: it separates the paths')
    put_line(lines, 'Red', TICKET_FIELD_SEPARATOR.join((check_sha(sha), *named)))
    return join_lines(lines)


def record_red_changed(text, reason):
    """The text with one more `Red-changed: <reason>` line; a reason already there is not repeated."""
    lines = split_lines(text)
    require_status(lines)
    reason = require_one_line('the reason', reason)
    if reason not in values_of(lines, 'Red-changed'):
        add_line(lines, 'Red-changed', reason)
    return join_lines(lines)


def proof_field(what, value):
    """One field of a `Proof:` line (the report path, the command or the value), refused when it is not one line or
    fails the privacy check, as an amend note is (checked_note)."""
    value = require_one_line(what, value)
    privacy.check_text('ticket proof', what, value)
    return value


def record_proof(text, kind, values):
    """The text with one `Proof:` line of this kind, added or replaced: `look <report path>` (which also
    replaces an old `look wave <n>` line) or `measure <command> = <value>`. Another kind is refused, naming
    the allowed ones."""
    if kind not in PROOF_LINE_KINDS:
        raise RecordError(f'a proof kind is {" or ".join(PROOF_LINE_KINDS)}, got: {kind}')
    lines = split_lines(text)
    require_status(lines)
    if kind == LOOK:
        if len(values) != 1:
            raise RecordError(f'a {LOOK} proof takes one report path')
        value = f'{LOOK} {proof_field("the report path", values[0])}'
    else:
        if len(values) != 2:
            raise RecordError(f'a {MEASURE} proof takes the command and the value')
        value = f'{MEASURE} {proof_field("the command", values[0])} = {proof_field("the value", values[1])}'
    pattern = label('Proof')
    same = [index for index in find_lines(lines, 'Proof') if proof_kind(pattern.match(lines[index][0]).group(2)) == kind]
    if same:
        set_value(lines, same[0], 'Proof', value)
    else:
        add_line(lines, 'Proof', value)
    return join_lines(lines)


def is_wave_proof(value):
    """True for a `Proof:` value that is an old open wave proof, `look wave <n>`; a report path that holds the word
    `wave` is not one."""
    return value.split()[:2] == [LOOK, PROOF_WAVE]


def tick(lines, number, explicit):
    """Tick every unticked checkbox of AC-<number> outside fenced code blocks; an explicitly named AC
    with no checkbox is an error."""
    found, skip = False, fenced(lines)
    for index, line in enumerate(lines):
        match = None if index in skip else CHECKBOX.match(line[0])
        if match and int(match.group(4)) == number:
            found = True
            line[0] = match.group(1) + 'x' + line[0][match.end(2):]
    if explicit and not found:
        raise RecordError(f'no checkbox for AC-{number} in the ticket')


def untick(lines):
    """Untick every ticked AC checkbox outside fenced code blocks."""
    skip = fenced(lines)
    for index, line in enumerate(lines):
        match = None if index in skip else CHECKBOX.match(line[0])
        if match and match.group(2) != ' ':
            line[0] = match.group(1) + ' ' + line[0][match.end(2):]


def close(text, branch, merge, open_items, now, counts, acs=()):
    """The text of a merged ticket: ACs ticked (the named ones, else those on `Covers:`),
    `Status: done`, `Metrics:` and `Result:`. `counts` holds suites, type_checks, reviewer_passes,
    high, fix_rounds and changed_lines; a count that is None or absent is left out of `Metrics:`
    (never written as 0). A ticket with no start time gets `started unknown`, not `now`: the merge
    time would make a ticket look as if it took no time."""
    lines = split_lines(text)
    require_status(lines)
    parsed = parse(text)
    for name in acs:
        if not AC_ID.fullmatch(name):
            raise RecordError(f'an AC is named like AC-12, got: {name}')
    for name in acs or parsed.covers:
        tick(lines, int(name[3:]), explicit=bool(acs))
    stamp = now.strftime(TICKET_TIME_FORMAT)
    put_line(lines, 'Status', TICKET_STATUS_DONE)
    metrics = [f'started {parsed.started or TICKET_START_UNKNOWN}', f'merged {stamp}']
    metrics += [f'{label} {counts[key]}' for label, key in METRIC_COUNTS if counts.get(key) is not None]
    put_line(lines, 'Metrics', TICKET_FIELD_SEPARATOR.join(metrics))
    put_line(lines, 'Result', TICKET_FIELD_SEPARATOR.join((
        require_one_line('the branch', branch), check_sha(merge, 'the merge'),
        f'Open: {require_one_line("the open items", open_items)}')))
    return join_lines(lines)


def set_open(text, open_items):
    """The text with the `Open:` items of a done ticket's `Result:` line replaced, the branch and the merge
    kept: a fix branch after the merge closes items, and mr body reads what is still open from here."""
    lines = split_lines(text)
    require_status(lines)
    parsed = parse(text)
    if parsed.status != TICKET_STATUS_DONE:
        raise RecordError(f'open rewrites a done ticket; this one is {parsed.status}')
    found = OPEN_ITEMS.search(parsed.result)
    if found is None:
        raise RecordError('the Result: line has no Open: part')
    items = require_one_line('the open items', open_items)
    put_line(lines, 'Result', parsed.result[:found.start(1)] + items + parsed.result[found.end(1):])
    return join_lines(lines)


def metric_counts(parsed):
    """{key: count} for the counts of METRIC_COUNTS (`suites`, `type_checks`, ...) that the `Metrics:` line of a
    parsed ticket holds; a count the line lacks is not in the result. The reader of what `close` writes."""
    found = {}
    for label, key in METRIC_COUNTS:
        match = re.search(rf'\b{re.escape(label)} (\d+)\b', parsed.metrics)
        if match:
            found[key] = int(match.group(1))
    return found


def checked_note(note):
    """The note of an `Amended` line, refused when it is not one line or fails the privacy check."""
    note = require_one_line('the amend text', note)
    privacy.check_text('ticket amend', 'the text', note)
    return note


def item_block(lines, item_id):
    """(first, last, indent) of the list item `item_id` (AC-n, D-n, T-n) in a file's lines, or None when it has no
    such line: `last` is the line of its last `Amended` line (or `first`), `indent` what a line written after `last`
    takes: two spaces under a D-n or T-n, else that of the last `Amended` line (none under an AC-n with none).
    Under a D-n or T-n the walk stops at the first unindented line, so the block is what `copied_blocks` copies."""
    item, skip = re.compile(rf'\s*[-*+]\s+(?:\[{CHECKBOX_MARK}\]\s*)?\**{re.escape(item_id)}(?!\d)'), fenced(lines)
    first = next((index for index, (body, _) in enumerate(lines) if index not in skip and item.match(body)), None)
    if first is None:
        return None
    is_ac = item_id.startswith('AC-')
    last, indent = first, ''
    while last + 1 < len(lines) and last + 1 not in skip and (older := AMENDED_LINE.match(lines[last + 1][0])):
        if not is_ac and not older.group(1):
            break
        last, indent = last + 1, older.group(1)
    return first, last, indent if is_ac else '  '


def amend(text, today, note, after=None):
    """The text with one `Amended <date>: <note>` line. Without `after` it goes at the end of the file.
    With `after` (AC-n, D-n or T-n) it goes below that list item and below any `Amended` lines already under
    it, indented like them under an AC-n (none if it has none). Under a D-n or T-n it is always indented by two
    spaces and goes below the indented `Amended` lines only: a flat one ends the block, so the line goes above it.
    The note and the id are checked before anything is changed."""
    note = checked_note(note)
    line = f'Amended {today.isoformat()}: {note}'
    lines = split_lines(text)
    if after is None:
        if lines:
            insert_after(lines, len(lines) - 1, line)
        else:
            lines.append([line, '\n'])
        return join_lines(lines)
    if not AMEND_TARGET.fullmatch(after):
        raise RecordError(f'--after names an AC, a decision or a term like AC-12, D-3 or T-2, got: {after}')
    block = item_block(lines, after)
    if block is None:
        raise RecordError(f'no {after} line in the file')
    insert_after(lines, block[1], block[2] + line)
    return join_lines(lines)


def slugify(text):
    plain = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('ascii')
    return re.sub(r'[^a-z0-9]+', '-', plain.lower()).strip('-')[:TICKET_SLUG_MAX_CHARS].rstrip('-') or 'task'


ADHOC_TITLE_PREFIX = 'Adhoc: '   # the start of the heading adhoc_ticket writes; `mr body` strips it from the summary


def adhoc_ticket(task, slug, today):
    """(file name, text) of a one-file ticket for a free-text task. The task is put on one line, so
    its text can never add a state line. The ticket has no key line."""
    task = ' '.join(task.split())
    if not task:
        raise RecordError('the task text is empty')
    check_slug(slug)
    title = task[:TICKET_TITLE_MAX_CHARS]
    text = (f'# {ADHOC_TITLE_PREFIX}{title}\n\nCovers: AC-1\nBlocked by: None\nStatus: {TICKET_STATUS_READY}\n\n'
            f'**What to build:** {task}\n\nAcceptance criteria:\n\n- [ ] AC-1: {task}\n')
    return f'{today.isoformat()}-{slug or slugify(task)}.md', text


def draft_title(lines):
    """The text after `# ` of the first heading outside fenced code blocks, or None."""
    skip = fenced(lines)
    return next((m.group(1) for i, (body, _) in enumerate(lines) if i not in skip and (m := HEADING.match(body))), None)


def check_slug(slug):
    """Refuse a `--slug` that is no slug or is too long; None (not given) passes."""
    if slug is not None and not records.is_slug(slug):
        raise RecordError(f'the slug is lowercase words joined by - (letters and digits), got: {slug}')
    if slug is not None and len(slug) > TICKET_SLUG_MAX_CHARS:
        raise RecordError(f'the slug is at most {TICKET_SLUG_MAX_CHARS} characters, got {len(slug)}')


# ---------- the command line ----------

def register(commands, common):
    command = commands.add_parser('ticket', help='read and edit .anomaly tickets: the one writer of ticket lines')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')

    def action(name, handler, help_text, file_help='path of the ticket file'):
        parser = actions.add_parser(name, parents=[common], help=help_text)
        parser.add_argument('ticket', help=file_help)
        parser.set_defaults(handler=handler)
        return parser

    action('show', run_show, 'print the state lines; warn when Blocked by: is missing')
    action('gate', run_gate, 'exit 0 only when every blocker is done and the ticket is ready-for-agent or in-progress; else say why (exit 1); a startable ticket\'s copies are checked (exit 2 on a changed main line)')
    status = action('set-status', run_set_status, 'rewrite Status:; in-progress also writes Metrics: started')
    status.add_argument('status', help='one word, for example in-progress or done')
    action('built', run_built, "write Built: <time>, when an in-progress ticket's build ended; the first time is kept")
    result = action('result', run_result, 'tick the ACs, write Status: done, Result: and Metrics:')
    result.add_argument('--branch', required=True, help='the ticket branch that was merged')
    result.add_argument('--merge', help='merge commit: a commit id or any ref such as a branch '
                                        '(default: HEAD of --repo)')
    result.add_argument('--open', default='none', help='open items for the Result line (default: none)')
    result.add_argument('--ac', action='append', help='an AC to tick (repeatable; default: those on Covers:)')
    result.add_argument('--suites', type=records.count_option, help='full suite runs (left out of Metrics: when not passed)')
    result.add_argument('--type-checks', dest='type_checks', type=records.count_option,
                        help='type-checks (left out of Metrics: when not passed)')
    result.add_argument('--reviewer-passes', dest='reviewer_passes', type=records.count_option,
                        help='reviewer passes (left out of Metrics: when not passed)')
    result.add_argument('--high', type=records.count_option, help='High findings (left out of Metrics: when not passed)')
    result.add_argument('--fix-rounds', dest='fix_rounds', type=records.count_option,
                        help='fix rounds after review (left out of Metrics: when not passed)')
    result.add_argument('--changed-lines', dest='changed_lines', type=records.count_option,
                        help='lines added plus deleted by the merge (default: counted by git)')
    result.add_argument('--repo', help=gitrepo.REPO_HELP)
    opened = action('open', run_open, "rewrite the Open: items of a done ticket's Result: line")
    opened.add_argument('items', help='what is still open, one line, or none')
    for name, key in (('reviewed', 'Reviewed'), ('verified', 'Verified'), ('green', 'Green')):
        sha = action(name, run_sha, f'add or replace the {key}: line')
        sha.set_defaults(key=key)
        sha.add_argument('sha', help='the head that was checked (a commit of --repo; written in full)')
        sha.add_argument('--repo', help=gitrepo.REPO_HELP)
    red = action('red', run_red, 'write Red: <sha> · <test path>… (the first one, or a different sha, '
                                 'drops the earlier Red-changed: lines), or add Red-changed: <reason>')
    red.add_argument('sha', nargs='?', help='the red commit (a commit of --repo; written in full)')
    red.add_argument('paths', nargs='*', metavar='path', help='each acceptance test file of the red commit')
    red.add_argument('--repo', help=gitrepo.REPO_HELP)
    red.add_argument('--changed', help='the reason the test file changed after its red commit')
    proof = action('proof', run_proof, 'write Proof: look <report path> or '
                                       'Proof: measure <command> = <value>, replacing the line of that kind')
    proof.add_argument('kind', help=' or '.join(PROOF_LINE_KINDS))
    proof.add_argument('values', nargs='*', metavar='value',
                       help=f'{LOOK}: the ui_check report path; {MEASURE}: the command, then the value')
    proof.add_argument('--wave', nargs='?', const='', help=argparse.SUPPRESS)   # removed; kept so run_proof can say what to run
    amended = action('amend', run_amend, 'add one Amended <date>: <text> line per note at the end of the file, '
                                         'or below an AC-n / D-n / T-n line',
                     'path of the ticket, stories.md or decisions.md')
    amended.add_argument('text', nargs='+', help='a note, one line (checked for private content); several notes '
                                                 'write one line each, in order, and one refused note writes none')
    amended.add_argument('--after', metavar='ID', help='an AC-n of a ticket or stories.md, or a D-n or T-n of a ticket or decisions.md; '
                                                       'each line goes below it and below the Amended lines already under it')
    adhoc = actions.add_parser('adhoc', parents=[common],
                               help='write .anomaly/adhoc/<date>-<slug>.md under the main checkout from a task text '
                                    'or --from a checked draft')
    adhoc.add_argument('task', nargs='?', help='the task, in words (or give --from)')
    adhoc.add_argument('--from', dest='draft', metavar='DRAFT',
                       help='a checked light-path draft file, written unchanged (instead of the task text)')
    adhoc.add_argument('--slug', help='file name part (default: made from the task, or the draft title)')
    adhoc.add_argument('--repo', help=gitrepo.REPO_HELP)
    adhoc.set_defaults(handler=run_adhoc)


def edit(path, change):
    """Read the ticket, apply `change(text)` and save, then return the saved text; a `change` that returns None
    writes nothing. A refusal names the file."""
    path = resolve_reference(path)
    text = read_text(path)
    try:
        changed = change(text)
        if changed is not None:
            files.write_text(path, changed)
    except RecordError as error:
        raise RecordError(f'{path}: {error}') from None
    except gitrepo.GitError as error:
        raise gitrepo.GitError(f'{path}: {error}') from None
    return changed


def print_blocker_warnings(path, parsed):
    name = Path(path).name
    if not parsed.has_blocked_line:
        print(f'warning: no Blocked by: line in {name}; it is not known whether it is blocked')
    if parsed.blockers_unreadable:
        print(f'warning: Blocked by: "{parsed.blocked_by}" in {name} {BLOCKED_UNREADABLE}')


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


def run_show(args, environ):
    ticket = resolve_reference(args.ticket)
    text = read_text(ticket)   # a missing ticket is named before its folder is resolved
    key_line = ports.key_line(paths.resolve_home(args.home, environ), Path(ticket).parent)
    parsed = parse(text, slug=Path(ticket).stem, key_line=key_line)
    for line in state_lines(text, key_line):
        print(line)
    print_blocker_warnings(ticket, parsed)
    return 0


def run_gate(args, environ):
    ticket = resolve_reference(args.ticket)
    text = read_text(ticket)
    parsed = parse(text, slug=Path(ticket).stem)
    print_blocker_warnings(ticket, parsed)
    unfinished = unfinished_blockers(Path(ticket).parent, parsed)
    for line in blocker_lines(ticket, unfinished):
        print(line)
    if waits(parsed):
        print(wait_text(parsed))
        return 1
    if is_blocked(parsed, unfinished):
        return 1
    lines, code = startable_copy_check(ticket, parsed, text)
    for line in lines:
        print(line)
    return code


def run_set_status(args, environ):
    edit(args.ticket, lambda text: set_status(text, args.status, args.now))
    return 0


def commit_in_repo(option, sha):
    """The full id of the commit `sha` names in the repository of a `--repo` option; the format is
    checked first, so a name such as `HEAD` or `-x` never reaches git."""
    check_sha(sha)
    repo = gitrepo.repo_for(option)
    found = named_commit(repo, sha)
    if found is None:
        raise gitrepo.GitError(not_a_commit(sha))
    return found


def run_sha(args, environ):
    edit(args.ticket, lambda text: record_sha(text, args.key, commit_in_repo(args.repo, args.sha)))
    return 0


def run_red(args, environ):
    if args.changed is not None:
        if args.sha or args.paths:
            raise RecordError('give either <sha> <path>… or --changed <reason>, not both')
        edit(args.ticket, lambda text: record_red_changed(text, args.changed))
    elif args.sha and args.paths:
        edit(args.ticket, lambda text: record_red(text, commit_in_repo(args.repo, args.sha), *args.paths))
    else:
        raise RecordError('give <sha> <path>…, or --changed <reason>')
    return 0


def run_built(args, environ):
    if edit(args.ticket, lambda text: record_built(text, args.now)) is None:
        first = value_of(split_lines(read_text(resolve_reference(args.ticket))), 'Built')
        print(f'Built: {first} is kept; nothing is written')
    return 0


def run_proof(args, environ):
    if args.wave is not None:
        raise RecordError(f'--wave is removed; run the UI check, then `ticket proof <ticket> {LOOK} <report path>`')
    edit(args.ticket, lambda text: record_proof(text, args.kind, args.values))
    return 0


def run_result(args, environ):
    repo = gitrepo.repo_for(args.repo)
    merge = gitrepo.require_commit(repo, args.merge or 'HEAD')
    lines_changed = gitrepo.changed_line_count(repo, gitrepo.merge_range(merge)) if args.changed_lines is None \
        else args.changed_lines
    counts = dict(suites=args.suites, type_checks=args.type_checks, reviewer_passes=args.reviewer_passes,
                  high=args.high, fix_rounds=args.fix_rounds, changed_lines=lines_changed)
    has_start = bool(load(args.ticket)[1].started)
    edit(args.ticket, lambda text: close(text, args.branch, merge, args.open, args.now, counts, args.ac or ()))
    if not has_start:
        print(NO_START_WARNING)
    return 0


def run_open(args, environ):
    edit(args.ticket, lambda text: set_open(text, args.items))
    return 0


def draft_ticket(path, slug, today):
    """(file name, text, warnings) of an adhoc ticket from a draft file; a refusal names every problem."""
    text = read_text(path, 'draft')
    from . import check   # a lazy import: check.py imports this module at its top
    problems = check.draft_errors(text)
    if problems:
        raise RecordError(f'{path}: the draft is refused: ' + '; '.join(problems))
    check_slug(slug)
    name = f'{today.isoformat()}-{slug or slugify(draft_title(split_lines(text)))}.md'
    return name, text, check.draft_warnings(text)


def run_amend(args, environ):
    def change(text):
        if len(args.text) > 1:   # name the refused note's place; a one-note message stays as it is
            for number, note in enumerate(args.text, 1):
                try:
                    checked_note(note)
                except RecordError as error:
                    raise RecordError(f'note {number}: {error}') from None
        for note in args.text:   # each in memory, below the one before; a refused note raises before edit's one write
            text = amend(text, args.today, note, args.after)
        return text
    edit(args.ticket, change)
    return 0


def run_adhoc(args, environ):
    if args.draft is not None and args.task is not None:
        raise RecordError('--from and the task text are exclusive: give one')
    if args.draft is None and args.task is None:
        raise RecordError('give the task text, or --from <draft file>')
    name, text, warnings = draft_ticket(args.draft, args.slug, args.today) if args.draft is not None \
        else (*adhoc_ticket(args.task, args.slug, args.today), [])
    # a folder named with --repo may be outside git; the working folder must be in a repository
    path = gitrepo.shared_root(gitrepo.repo_for(args.repo, outside_git=bool(args.repo))) / TICKET_ADHOC_DIR / name
    if path.exists():
        raise RecordError(f'{path} already exists')
    files.write_text(path, text)
    for warning in warnings:
        print(f'warning: {warning}', file=sys.stderr)
    print(path)
    return 0
