"""ticket_write: the writing of ticket lines, whose shapes are in `ticket_lines`, and of the dated `Amended`
lines of planning files (stories.md, decisions.md).

Writing is a text edit: only the named lines change, every other byte (line endings, a missing
final newline) stays, and a rewritten line keeps its own shape. A new line goes after the nearest line that
comes before it in ticket_lines.LINE_ORDER and takes the line ending of that neighbour. A leading byte order
mark is kept on write and does not hide the first line.
"""
import re
import unicodedata

from . import gitrepo, privacy, records
from .constants import (TICKET_FIELD_SEPARATOR, TICKET_SLUG_MAX_CHARS, TICKET_START_UNKNOWN, TICKET_STATUS_DONE,
                        TICKET_STATUS_IN_PROGRESS, TICKET_STATUS_READY, TICKET_TIME_FORMAT, TICKET_TITLE_MAX_CHARS)
from .files import RecordError
from .records import require_one_line
from .ticket import ADHOC_TITLE_PREFIX, parse, proof_kind
from .ticket_lines import (AC_ID, AMEND_TARGET, CHECKBOX, LOOK, MEASURE, METRIC_COUNTS, OPEN_ITEMS, PROOF_LINE_KINDS,
                           PROOF_WAVE, STARTED, STATUS_WORD, UNKNOWN_START, add_line, fenced, find_lines, insert_after,
                           item_block, join_lines, label, put_line, remove_lines, set_value, split_lines, value_of,
                           values_of)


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


def check_slug(slug):
    """Refuse a `--slug` that is no slug or is too long; None (not given) passes."""
    if slug is not None and not records.is_slug(slug):
        raise RecordError(f'the slug is lowercase words joined by - (letters and digits), got: {slug}')
    if slug is not None and len(slug) > TICKET_SLUG_MAX_CHARS:
        raise RecordError(f'the slug is at most {TICKET_SLUG_MAX_CHARS} characters, got {len(slug)}')
