"""`raised collect`: one row without text in `raised-findings.jsonl` (home) for each finding line of each report the
reviewer transcripts hold, and, only with the profile key `finding_text: on`, its text in `raised-text.jsonl` unless the
privacy check refuses the line. A stored row that holds its text is split over the two files first, with the key off too.
The host's transcript importer reads the reports and the collector never guesses the fields of a line that breaks the
shape. A finding that repeats the path, line and problem of one of the same unit and lens gets no row; a finding with
no unit is never such a repeat. `raised collect` also moves the pending label rows home."""
import contextlib
import hashlib
import os
import re
from datetime import datetime, timedelta

from . import constants, denied, files, finding, held, hosts, metrics, paths, privacy, profile, raised, records, ticket
from .constants import (FINDING, LOOKS_LIKE_FINDING, RAISED_CAUSES, RAISED_FINDINGS_FILE, RAISED_LABELS_FILE,
                        RAISED_LOCK_FILE, RAISED_PENDING_LOCK_FILE, RAISED_SCAN_FILE, RAISED_TEXT_FILE,
                        TICKET_STATUS_DONE, TICKET_TIME_FORMAT, WORK_UNITS_FILE, WORKLOG_REVIEW_STAGE)
from .held import FINISH_TICKET, HELD_FILE

TEXT_FIELDS = ('path', 'line', 'problem', 'fix')   # of a finding, kept in RAISED_TEXT_FILE and not in the neutral row
CHECKED_FIELDS = ('path', 'problem', 'fix')   # the text fields the privacy check reads
# the kind of file of a finding by its path, in lower case; `test` wins over `docs`, `docs` over `other`
TEST_FOLDERS = frozenset(('test', 'tests', '__tests__', 'spec', 'specs', 'e2e'))
TEST_STEM_ENDS = ('_test', '.test', '.spec')
DOCS_EXTENSIONS = frozenset(('.md', '.mdx', '.rst', '.txt', '.adoc'))
OTHER_EXTENSIONS = frozenset(('', '.json', '.jsonl', '.yaml', '.yml', '.toml', '.ini', '.cfg', '.lock', '.xml', '.csv',
                              '.svg'))
FINDINGS_FILE = finding.FINDINGS_FILE
REJECTED_FILE = 'rejected.md'
WINDOW_SLACK = timedelta(minutes=2)   # how far a reviewer's first timestamp may fall outside a review row's window
# a line of `rejected.md`, whose writer is the `reject-record` unit; `findings.md` and `held.md` lines are told by their owners' patterns
REJECTED_LINE = re.compile(rf'- (?P<ticket>{raised.NUMBER}|{FINISH_TICKET}) · (?P<severity>\w+) · (?P<lens>.+?) · (?P<place>.+?) — .+')


def row_id(session_id, agent_id, round_number, place):
    return f'{session_id}:{agent_id}:{round_number}:{place}'


def refused(match):
    """True when the privacy check refuses the path, the problem or the fix of a finding line."""
    for field in CHECKED_FIELDS:
        try:
            privacy.check_text('raised collect', field, match[field])
        except files.RecordError:
            return True
    return False


def fingerprint(text):
    """The first 16 hex characters of the sha256 of `text`: it tells two places or lines apart without holding them."""
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def file_kind(path):
    """`test`, `docs`, `other` or `source` for the file at `path`, by its folders, its name and its extension; letter
    case is ignored and `\\` counts as `/`."""
    *folders, name = path.replace('\\', '/').lower().split('/')
    stem, extension = os.path.splitext(name)
    if TEST_FOLDERS.intersection(folders) or name.startswith('test_') or stem.endswith(TEST_STEM_ENDS):
        return 'test'
    if extension in DOCS_EXTENSIONS:
        return 'docs'
    return 'other' if extension in OTHER_EXTENSIONS else 'source'


def neutral_row(row, cause):
    """The row of `raised-findings.jsonl` for a row `row` that holds its text: its fields but those of TEXT_FIELDS,
    with `cause`, the kind of file and the fingerprints `place` (path and line) and `repeat` (path, line and
    problem)."""
    at = raised.place(row)
    return {**{name: value for name, value in row.items() if name not in TEXT_FIELDS}, 'cause': cause,
            'file_kind': file_kind(str(row.get('path'))), 'place': fingerprint(at),
            'repeat': fingerprint(f'{at}:{row.get("problem")}')}


def text_row(row):
    """The row of `raised-text.jsonl` for a row `row` that holds its text."""
    return {name: row.get(name) for name in ('id', *TEXT_FIELDS)}


def add_texts(text_path, texts):
    """Add each of the text rows `texts` whose id the text file does not hold yet: the file is written again in one step
    with its rows and then those, so a torn last line swallows none of them. With none missing it is not written. A
    text file that cannot be read raises OSError or RecordError, and nothing is written."""
    stored = [row for _, row in raised.read_label_rows(text_path) if row]
    known = {row.get('id') for row in stored}
    missing = [row for row in texts if row['id'] not in known]
    if missing:
        files.write_lines(text_path, [files.dump(row) for row in stored + missing])


def write_neutral(out_path, rows):
    """Write the findings file again in one step with `rows`, each row that holds its text as its neutral row, with no
    cause."""
    files.write_lines(out_path, [files.dump(neutral_row(row, '') if raised.holds_text(row) else row) for row in rows])


def split_old_rows(out_path, text_path):
    """Split each stored row that holds its text (raised.holds_text): first its text row is added to the text file, then the
    findings file is written again in one step with its neutral row (write_neutral). A file with no such row is not
    written."""
    rows = files.load_lines(out_path)
    old = [row for row in rows if raised.holds_text(row)]
    if not old:
        return
    add_texts(text_path, [text_row(row) for row in old])
    write_neutral(out_path, rows)


def clock(value, fmt=None):
    """The local time of a work-unit time (`fmt`) or of an ISO timestamp as a naive datetime; None when it is neither."""
    try:
        if fmt:
            return datetime.strptime(value, fmt)
    except (TypeError, ValueError):
        return None
    epoch = records.parse_ts(value)
    return None if epoch is None else datetime.fromtimestamp(epoch)


def map_unit(transcript, session_rows):
    """`(unit, ticket)` of a reviewer transcript by the first rule that fits: the ticket path in the first message of
    its runner; the review row of its session whose window, with slack, holds its first timestamp; the one unit of
    its session (no ticket); else `('', '')`."""
    found = raised.RUNNER_TICKET.search(transcript.get('parent_prompt') or '')
    if found:
        return found['unit'], found['ticket']
    started = clock(transcript.get('started'))
    for row in session_rows:
        begin, end = clock(row.get('started'), TICKET_TIME_FORMAT), clock(row.get('ended'), TICKET_TIME_FORMAT)
        if row.get('stage') == WORKLOG_REVIEW_STAGE and started and begin and end \
                and begin - WINDOW_SLACK <= started <= end + WINDOW_SLACK and raised.name_of(row.get('feature')):
            return row['feature'], row['ticket'] if isinstance(row.get('ticket'), str) else ''
    units = {row.get('feature') for row in session_rows if raised.name_of(row.get('feature'))}
    return (units.pop(), '') if len(units) == 1 else ('', '')


def rejected_fields(body):
    """`(ticket, severity, lens, place)` of a `rejected.md` line, else None."""
    match = REJECTED_LINE.fullmatch(body)
    return match.group('ticket', 'severity', 'lens', 'place') if match else None


def read_entries(path, reader):
    """The `(ticket, lens, severity, place fingerprint)` of each line of a unit file that the field reader `reader` of
    its owner accepts (it returns `(ticket, severity, lens, place)` or None). None when there is no file. A file that
    cannot be read raises OSError or RecordError."""
    if not path.is_file():
        return None
    entries = []
    for text in files.read_input(path).splitlines():
        found = reader(text)
        if not found:
            continue
        number_ticket, severity, lens, at = found
        place, _, number = at.rpartition(':')
        if place and number.isdigit():
            entries.append((number_ticket, lens, severity, fingerprint(raised.place_text(place, int(number)))))
    return entries


def unit_records(unit_dir):
    """The entries of `rejected.md`, `findings.md` and `held.md` of a unit folder, each None when the file is
    missing; None when the folder is not on disk or one of the files cannot be read."""
    if not unit_dir.is_dir():
        return None
    try:
        return {name: read_entries(unit_dir / name, reader) for name, reader in
                ((REJECTED_FILE, rejected_fields), (FINDINGS_FILE, finding.fields), (HELD_FILE, held.fields))}
    except (OSError, files.RecordError):
        return None


def ticket_done(unit_dir, number):
    """True when the ticket file `number` of the unit has the status done; False when it is missing or unreadable."""
    path = raised.ticket_file(unit_dir, number)
    if path is None:
        return False
    try:
        return ticket.parse(ticket.read_text(path)).status == TICKET_STATUS_DONE
    except (OSError, files.RecordError):
        return False


def outcome_of(row, unit_dir, records):
    """`fixed`, `held`, `rejected` or `unknown` for a row by the entries `records` of its unit folder `unit_dir`;
    `rejected` without a `rejected.md` only for a Medium, Low or Nit of a done ticket that has a line in
    `findings.md`."""
    if records is None:
        return 'unknown'
    wanted = (row.get('lens'), row.get('severity'), row.get('place'))
    for name, outcome in ((REJECTED_FILE, 'rejected'), (FINDINGS_FILE, 'fixed'), (HELD_FILE, 'held')):
        if wanted in {entry[1:] for entry in records[name] or ()}:
            return outcome
    number = row.get('ticket')
    if records[REJECTED_FILE] is None and records[FINDINGS_FILE] is not None and number \
            and row.get('severity') in finding.SEVERITIES \
            and any(entry[0] == number for entry in records[FINDINGS_FILE]) and ticket_done(unit_dir, number):
        return 'rejected'
    return 'unknown'


def set_outcomes(rows, folders, only_unknown=False):
    """Set the `outcome` of each row of `rows`; with `only_unknown` a row changes only from `unknown` to another
    value. Returns how many rows changed."""
    cache, changed = {}, 0
    for row in rows:
        if only_unknown and row.get('outcome') != 'unknown':
            continue
        cwd, unit = folders.get(row.get('session')), raised.name_of(row.get('unit'))
        unit_dir = raised.unit_folder(cwd, unit) if cwd and unit else None
        if unit_dir not in cache:
            cache[unit_dir] = unit_records(unit_dir) if unit_dir else None
        outcome = outcome_of(row, unit_dir, cache[unit_dir])
        if outcome != row.get('outcome'):
            row['outcome'] = outcome
            changed += 1
    return changed


def collect_rows(transcripts, known, units, same):
    """`(rows, texts, unparsed, refused)` for the reports of these transcripts: a neutral row for each full-shape line
    whose id is not in `known` yet, and whose unit, lens and `repeat` fingerprint are not in `same` yet (every new row
    adds its id to `known` and its own three to `same`; a row with no unit is never a repeat), and the text row of
    each of those rows whose line the privacy check does not refuse. `units` maps a session id to its rows of
    `work-units.jsonl`. A line that looks like a finding and breaks the shape is counted, never stored."""
    rows, texts, unparsed, refusals = [], [], 0, 0
    for transcript in transcripts:
        lens = transcript['agent_type'].rpartition(':')[2]
        unit, ticket_number = map_unit(transcript, units.get(transcript['session_id'], ()))
        for round_number, report in enumerate(transcript['reports'], start=1):
            for place, line in enumerate(report.splitlines()):
                line = line.encode('utf-8', 'replace').decode('utf-8')   # a lone surrogate cannot be hashed or written
                match = FINDING.match(line)
                if not match:
                    unparsed += bool(LOOKS_LIKE_FINDING.match(line))
                    continue
                withheld = refused(match)
                refusals += withheld
                found = row_id(transcript['session_id'], transcript['agent_id'], round_number, place)
                if found in known:
                    continue
                full = {'id': found, 'session': transcript['session_id'],
                        'date': metrics.day(transcript['started']), 'lens': lens,
                        'severity': match['severity'], 'round': round_number, 'path': match['path'],
                        'line': int(match['line']), 'problem': match['problem'], 'fix': match['fix'],
                        'state': match['state'], 'unit': unit, 'ticket': ticket_number, 'outcome': 'unknown'}
                row = neutral_row(full, match['cause'] if match['cause'] in RAISED_CAUSES else '')
                same_line = (unit, lens, row['repeat'])
                if unit and same_line in same:
                    continue
                known.add(found)
                same.add(same_line)
                rows.append(row)
                if not withheld:
                    texts.append(text_row(full))
    return rows, texts, unparsed, refusals


def scan_stamps(state_path):
    """The transcript path -> stamp map of the last run; {} when the state file is missing or cannot be read."""
    try:
        state = files.load_lines(state_path)
    except (OSError, files.RecordError):
        return {}
    stamps = state[0].get('transcripts') if state else None
    return stamps if isinstance(stamps, dict) else {}


def run_collect(args, environ):
    home = paths.resolve_home(args.home, environ)
    out_path, text_path = home / RAISED_FINDINGS_FILE, home / RAISED_TEXT_FILE
    state_path, lock_path = home / RAISED_SCAN_FILE, home / RAISED_LOCK_FILE
    host_obj = None
    with contextlib.ExitStack() as stack:
        try:   # the calm route covers the home only: the probe and the lock, not the split or the scan
            denied.require_writable([out_path, text_path, state_path, lock_path])
            held = stack.enter_context(files.file_lock(lock_path, constants.METRICS_LOCK_WAIT_SECONDS,
                                                       constants.METRICS_LOCK_STALE_SECONDS))
        except OSError as error:
            if not denied.is_sandbox_denied(error):
                raise
            if not args.quiet:
                print('raised collect: skipped, home is read-only; the session-start hook collects')
            return 0
        if held:
            split_old_rows(out_path, text_path)   # with the key off too, and on a host with no transcript importer
            loaded = profile.load_profile(home)   # after the lock wait, so a key turned off meanwhile keeps text out
            keep_text = profile.finding_text(loaded)
            host = paths.resolve_host(getattr(args, 'host', None), environ, profile.default_host(loaded))
            host_obj = hosts.get_host(host)
            if host_obj.transcript is not None:
                counts = collect_locked(args, environ, home, host_obj, (out_path, text_path, state_path), keep_text)
    if not held:
        if not args.quiet:
            print(f'raised collect: skipped, another run holds {lock_path}')
        return 0
    if host_obj.transcript is None:
        if not args.quiet:
            print(f'raised collect: skipped, host {host_obj.name} has no transcript importer')
        return 0
    if not args.quiet:
        print(f'transcripts read: {counts[0]}')
        print(f'rows added: {counts[1]}')
        print(f'lines unparsed: {counts[2]}')
        print(f'lines refused: {counts[3]}')
        print(f'pending labels moved: {counts[4]}')
        print(f'pending lines invalid: {counts[5]}')
        print(f'pending files skipped: {counts[6]}')
        print(f'pending labels repeated: {counts[7]}')
    return 0


def collect_locked(args, environ, home, host_obj, state_files, keep_text):
    """Read the changed transcripts, add the new text rows (only with `keep_text`) and then the new neutral rows, keep
    the scan state and move the pending label rows of the projects home knows, all under the lock of the caller; returns
    `(transcripts read, rows added, lines unparsed, lines refused, pending labels moved, pending lines left invalid,
    pending files skipped, pending labels repeated)`."""
    out_path, text_path, state_path = state_files
    stamps = scan_stamps(state_path)
    root = paths.resolve_projects(args.projects, environ)
    if root.is_dir():
        transcripts = host_obj.transcript.reviewer_reports(root, stamps)[0]
    elif args.quiet:   # the session-start hook: no transcript root yet reads nothing, and the pending labels still move
        transcripts = []
    else:
        raise paths.PathError(f'transcript folder not found: {root}')
    stored = [row for _, row in raised.read_label_rows(out_path) if row]   # raises, so an unreadable file is never rewritten
    units = {}
    try:
        for unit_row in files.load_lines(home / WORK_UNITS_FILE):
            units.setdefault(unit_row.get('session'), []).append(unit_row)
    except (OSError, files.RecordError):
        units = {}   # an unreadable work-units file maps no row by rules 2 and 3
    same = {(row.get('unit'), row.get('lens'), row.get('repeat')) for row in stored}
    rows, texts, unparsed, refusals = collect_rows(transcripts, {row.get('id') for row in stored}, units, same)
    folders = raised.session_folders(home)
    set_outcomes(rows, folders)
    if keep_text:
        add_texts(text_path, texts)   # before the neutral rows, so a run that stops between the two loses no text
    if set_outcomes(stored, folders, only_unknown=True) or rows:   # one whole write: a torn last line takes no row
        files.write_lines(out_path, [files.dump(row) for row in stored + rows])
    if transcripts:
        stamps.update({transcript['transcript']: transcript['stamp'] for transcript in transcripts})
        files.write_lines(state_path, [files.dump({'transcripts': stamps})])
    return (len(transcripts), len(rows), unparsed, refusals, *move_pending(home / RAISED_LABELS_FILE, folders, {row.get('id') for row in stored + rows}))


def move_pending(labels_path, folders, ids):
    """`(moved, invalid, skipped, repeated)` for the pending files of the project folders of `folders`, under the
    `raised.lock` of the caller: each valid line of a pending file whose id is in `ids` (the stored findings) is
    appended to `labels_path` and each invalid line, or valid line of another id, stays in the pending file and counts
    as invalid. A model row whose id and kind `labels_path` already holds as a model label is not
    appended; it leaves the pending file and counts as repeated. A project with no pending file is passed over; one
    whose lock is held after the wait, or whose files cannot be read or written, is counted as skipped and left as it
    is."""
    moved = invalid = skipped = repeated = 0
    for folder in sorted(set(folders.values())):
        pending = raised.pending_file(folder)
        if not pending.is_file():
            continue
        try:
            with files.file_lock(pending.with_name(RAISED_PENDING_LOCK_FILE), constants.METRICS_LOCK_WAIT_SECONDS,
                                 constants.METRICS_LOCK_STALE_SECONDS) as held:
                if not held:
                    skipped += 1
                    continue
                files.check_single_link(pending, 'raised collect')
                lines = files.read_input(pending, keep_bom=True).split('\n')
                checked = [(raw, row if row and row['id'] in ids else None)
                           for raw, row in ((raw, raised.pending_row(raw)) for raw in lines if raw)]
                left = [raw for raw, row in checked if not row]
                home_rows = raised.read_label_rows(labels_path)
                known, same, append, dropped = raised.model_keys(home_rows), {raw for raw, _ in home_rows}, [], 0
                for raw, row in checked:
                    if row and raised.home_has(row, raw, known, same):
                        dropped += 1
                        continue
                    if row:   # a repeat inside this pending file is dropped too
                        if row['by'] == 'model':
                            known.add((row['id'], row['kind']))
                        else:
                            same.add(raw)
                        append.append(raw)
                if append:
                    files.append_single_link(labels_path, ''.join(raw + '\n' for raw in append), 'raised collect')
                if append or dropped:
                    files.write_text_single_link(pending, ''.join(raw + '\n' for raw in left), 'raised collect')
                moved += len(append)
                repeated += dropped
                invalid += len(left)
        except (OSError, files.RecordError):
            skipped += 1
    return moved, invalid, skipped, repeated
