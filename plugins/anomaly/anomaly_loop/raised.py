"""`raised collect`: one row without text in `raised-findings.jsonl` (home) for each finding line of each report the
reviewer transcripts hold, and, only with the profile key `finding_text: on`, its text in `raised-text.jsonl` unless the
privacy check refuses the line. A stored row that holds its text is split over the two files first, with the key off too.
The host's transcript importer reads the reports and the collector never guesses the fields of a line that breaks the
shape. `raised label` stores the label rows of a labeller in home, or in the project's pending file when home is
read-only, and `raised collect` moves the pending rows home.
`raised batch` writes the rows that have no model label of a kind as a file (cause) or ticket packets (origin); a cause
batch leaves out a row whose reviewer gave a cause unless it has a hand label of the cause. It and `raised hand-sample`,
which takes the rows with a reviewer cause first, need the text, so they run only with the key on.
`raised report` prints counts only. `raised forget-text` counts the stored text and with `--write` removes it from home,
only with the key not on."""
import contextlib
import hashlib
import json
import os
import re
import statistics
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from . import (constants, denied, files, finding, held, hosts, metrics, paths, privacy, profile, records, records_lines,
               ticket, ticket_write, unit_report)
from .constants import (FINDING, LOOKS_LIKE_FINDING, METRICS_FILE, RAISED_CAUSES, RAISED_FINDINGS_FILE,
                        RAISED_LABELS_FILE, RAISED_LOCK_FILE, RAISED_ORIGINS, RAISED_PENDING_LABELS_FILE,
                        RAISED_PENDING_LOCK_FILE, RAISED_PROJECT_DIR, RAISED_SCAN_FILE, RAISED_TEXT_FILE,
                        TICKET_NUMBER_DIGITS, TICKET_STATUS_DONE, TICKET_TIME_FORMAT, WORK_UNITS_FILE,
                        WORKLOG_REVIEW_STAGE)
from .held import FINISH_TICKET, HELD_FILE

OFF_LINE = 'raised: off (set finding_text: on in the profile)'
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
UNIT_NAME = re.compile(r'\w[\w.-]*')
NUMBER = rf'\d{{{TICKET_NUMBER_DIGITS}}}'
# the runner prompt wording `Ticket: <path>` gives the unit and the ticket number
RUNNER_TICKET = re.compile(rf'Ticket:\s*\S*?[\\/]\.anomaly[\\/](?P<unit>{UNIT_NAME.pattern})[\\/]tickets[\\/]'
                           rf'(?P<ticket>{NUMBER})-')
# a line of `rejected.md`, whose writer is the `reject-record` unit; `findings.md` and `held.md` lines are told by their owners' patterns
REJECTED_LINE = re.compile(rf'- (?P<ticket>{NUMBER}|{FINISH_TICKET}) · (?P<severity>\w+) · (?P<lens>.+?) · (?P<place>.+?) — .+')
LABEL_CONFIDENCE = ('sure', 'unsure')
LABEL_FIELDS = frozenset(('id', 'kind', 'value', 'by', 'model', 'confidence', 'evidence', 'alt'))
LABEL_VALUES = {'cause': RAISED_CAUSES, 'origin': RAISED_ORIGINS}
ALT_PREFIX = 'alt: '
ALT_NONE = 'none'
HAND_FILE = 'hand-labels.md'   # in the project's `.anomaly/raised/`
HAND_SAMPLE_LIMIT = 30
CHECKED_ROWS = 30   # rows with a hand label and a giver's label of a kind before the report trusts that giver
CHECKED_PERCENT = 80   # share of those rows on which the two labels agree
LINK_LINE = 'a link, not a proof: tokens and dollars are unit averages'
HAND_HEADING = re.compile(r'## (\S.*?)[ \t]*')
HAND_FIELD = re.compile(r'(cause|origin):[ \t]*(.*?)[ \t]*')


def register(commands, common):
    raised = commands.add_parser('raised', help='collect raised findings, store their labels in home and batch them for a labeller and sample and apply hand labels and print counts of the rows, labels and tickets and remove the stored finding text')
    actions = raised.add_subparsers(dest='action', required=True, metavar='action')
    collect = actions.add_parser('collect', parents=[common],
                                 help='add one row per finding line of the reviewer reports to raised-findings.jsonl '
                                      'and, with finding_text: on, its text to raised-text.jsonl; prints counts only')
    collect.add_argument('--projects', help='transcript root (default: env ANOMALY_PROJECTS, '
                                            f'then $CLAUDE_CONFIG_DIR/projects, then {paths.DEFAULT_PROJECTS})')
    collect.add_argument('--quiet', action='store_true', help='print nothing')
    collect.set_defaults(handler=run_collect)
    label = actions.add_parser('label', parents=[common],
                               help='store the label lines of a file as model rows in finding-labels.jsonl (the '
                                    'pending file of the project when home is read-only); prints counts only')
    label.add_argument('--file', required=True, help='the label lines, one per finding (`-` for standard input)')
    label.add_argument('--model', required=True, help='the name of the model that gave the labels')
    label.add_argument('--relabel-other', action='store_true',
                       help='let a cause label replace a stored model cause of `other`')
    label.set_defaults(handler=run_label)
    batch = actions.add_parser('batch', parents=[common],
                               help='write the stored findings that have no model label of a kind as a file of rows '
                                    '(cause) or a folder of ticket packets (origin) for a labeller; cause leaves out a '
                                    'finding with a reviewer cause and no hand label of it; prints the count')
    batch.add_argument('kind', choices=sorted(LABEL_VALUES), help='the kind of label the batch is for')
    batch.add_argument('--out', required=True, help='the file (cause) or the new or empty folder (origin) to write')
    batch.add_argument('--limit', help='rows or packets at most (a whole number of 1 or more; default: '
                                       f'{constants.RAISED_CAUSE_BATCH_LIMIT} for cause, '
                                       f'{constants.RAISED_ORIGIN_BATCH_LIMIT} for origin)')
    batch.set_defaults(handler=run_batch)
    sample = actions.add_parser('hand-sample', parents=[common],
                                help=f'write {HAND_FILE} with at most {HAND_SAMPLE_LIMIT} stored findings that have a ticket '
                                     'file and no hand label, those with a reviewer cause first, for the owner to fill in; '
                                     'prints the count')
    sample.set_defaults(handler=run_hand_sample)
    apply = actions.add_parser('hand-apply', parents=[common],
                               help=f'store the filled {HAND_FILE} as hand rows in finding-labels.jsonl (the pending '
                                    'file of the project when home is read-only); prints counts only')
    apply.set_defaults(handler=run_hand_apply)
    report = actions.add_parser('report', parents=[common],
                                help='print counts of the stored findings, their labels, their tickets and the '
                                     'subagent seconds; a hand label beats the reviewer\'s cause, which beats a label '
                                     'agent label; while finding_text is not on, also how many findings still have '
                                     'stored text')
    report.set_defaults(handler=run_report)
    forget = actions.add_parser('forget-text', parents=[common],
                                help='count the stored finding texts (path, line, problem and fix), and with --write '
                                     'remove them; refused while finding_text is on')
    forget.add_argument('--write', action='store_true',
                        help='remove the texts; the rows without text and the labels stay')
    forget.set_defaults(handler=run_forget_text)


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
    at = place(row)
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
    stored = [row for _, row in read_label_rows(text_path) if row]
    known = {row.get('id') for row in stored}
    missing = [row for row in texts if row['id'] not in known]
    if missing:
        files.write_lines(text_path, [files.dump(row) for row in stored + missing])


def holds_text(row):
    """True for a stored row not split yet: it still holds its text (it has a `problem`)."""
    return 'problem' in row


def write_neutral(out_path, rows):
    """Write the findings file again in one step with `rows`, each row that holds its text as its neutral row, with no
    cause."""
    files.write_lines(out_path, [files.dump(neutral_row(row, '') if holds_text(row) else row) for row in rows])


def split_old_rows(out_path, text_path):
    """Split each stored row that holds its text (holds_text): first its text row is added to the text file, then the
    findings file is written again in one step with its neutral row (write_neutral). A file with no such row is not
    written."""
    rows = files.load_lines(out_path)
    old = [row for row in rows if holds_text(row)]
    if not old:
        return
    add_texts(text_path, [text_row(row) for row in old])
    write_neutral(out_path, rows)


def with_text(home, rows):
    """Those of the stored `rows` whose id the text file of home holds, each with the path, line, problem and fix of
    that id, and those not split yet (holds_text), which hold their own."""
    texts = {row.get('id'): row for row in files.load_lines(home / RAISED_TEXT_FILE)}
    return [{**row, **texts.get(row.get('id'), {})} for row in rows if row.get('id') in texts or holds_text(row)]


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
    found = RUNNER_TICKET.search(transcript.get('parent_prompt') or '')
    if found:
        return found['unit'], found['ticket']
    started = clock(transcript.get('started'))
    for row in session_rows:
        begin, end = clock(row.get('started'), TICKET_TIME_FORMAT), clock(row.get('ended'), TICKET_TIME_FORMAT)
        if row.get('stage') == WORKLOG_REVIEW_STAGE and started and begin and end \
                and begin - WINDOW_SLACK <= started <= end + WINDOW_SLACK and name_of(row.get('feature')):
            return row['feature'], row['ticket'] if isinstance(row.get('ticket'), str) else ''
    units = {row.get('feature') for row in session_rows if name_of(row.get('feature'))}
    return (units.pop(), '') if len(units) == 1 else ('', '')


def name_of(value):
    """The value when it is a text that is safe as a folder name of a unit, else ''."""
    return value if isinstance(value, str) and UNIT_NAME.fullmatch(value) else ''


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
            entries.append((number_ticket, lens, severity, fingerprint(place_text(place, int(number)))))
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


def unit_folder(cwd, unit):
    """The folder of the unit `unit` in the project folder `cwd`."""
    return Path(cwd) / '.anomaly' / unit


def ticket_file(unit_dir, number):
    """The first ticket file `<number>-*.md` of the unit folder, or None."""
    return ticket.find_blocker(unit_dir / 'tickets', number)


def row_ticket_key(row, folders):
    """`(cwd, unit, number)` of a stored row: the project folder of its session in `folders`, its safe unit name and
    its ticket number of NUMBER digits; None when any of the three is missing or wrong."""
    cwd, unit, number = folders.get(row.get('session')), name_of(row.get('unit')), row.get('ticket')
    return (cwd, unit, number) if cwd and unit and re.fullmatch(NUMBER, str(number)) else None


def ticket_done(unit_dir, number):
    """True when the ticket file `number` of the unit has the status done; False when it is missing or unreadable."""
    path = ticket_file(unit_dir, number)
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


def metric_rows(home):
    """The rows of `metrics.jsonl` of home; [] when the file cannot be read."""
    try:
        return files.load_lines(home / METRICS_FILE)
    except (OSError, files.RecordError):
        return []


def session_folders(home, rows=None):
    """session id -> `cwd_first` of its metrics row (the first row of a session) of `rows` (default: the metrics rows
    of home); {} when the file cannot be read."""
    rows = metric_rows(home) if rows is None else rows
    folders = {}
    for row in rows:
        if isinstance(row.get('cwd_first'), str) and row['cwd_first']:
            folders.setdefault(row.get('session_id'), row['cwd_first'])
    return folders


def set_outcomes(rows, folders, only_unknown=False):
    """Set the `outcome` of each row of `rows`; with `only_unknown` a row changes only from `unknown` to another
    value. Returns how many rows changed."""
    cache, changed = {}, 0
    for row in rows:
        if only_unknown and row.get('outcome') != 'unknown':
            continue
        cwd, unit = folders.get(row.get('session')), name_of(row.get('unit'))
        unit_dir = unit_folder(cwd, unit) if cwd and unit else None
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
    stored = [row for _, row in read_label_rows(out_path) if row]   # raises, so an unreadable file is never rewritten
    units = {}
    try:
        for unit_row in files.load_lines(home / WORK_UNITS_FILE):
            units.setdefault(unit_row.get('session'), []).append(unit_row)
    except (OSError, files.RecordError):
        units = {}   # an unreadable work-units file maps no row by rules 2 and 3
    same = {(row.get('unit'), row.get('lens'), row.get('repeat')) for row in stored}
    rows, texts, unparsed, refusals = collect_rows(transcripts, {row.get('id') for row in stored}, units, same)
    folders = session_folders(home)
    set_outcomes(rows, folders)
    if keep_text:
        add_texts(text_path, texts)   # before the neutral rows, so a run that stops between the two loses no text
    if set_outcomes(stored, folders, only_unknown=True) or rows:   # one whole write: a torn last line takes no row
        files.write_lines(out_path, [files.dump(row) for row in stored + rows])
    if transcripts:
        stamps.update({transcript['transcript']: transcript['stamp'] for transcript in transcripts})
        files.write_lines(state_path, [files.dump({'transcripts': stamps})])
    return (len(transcripts), len(rows), unparsed, refusals, *move_pending(home / RAISED_LABELS_FILE, folders, {row.get('id') for row in stored + rows}))


def pending_row(raw):
    """The label row of a pending line, or None when the line is not a valid one: a JSON object of known fields with
    text values, a kind and a value of its list, a giver of `model` or `hand`, and no text the privacy check refuses."""
    try:
        row = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(row, dict) or not set(row) <= LABEL_FIELDS or not all(isinstance(one, str) for one in row.values()):
        return None
    if not row.get('id') or row.get('value') not in LABEL_VALUES.get(row.get('kind'), ()) \
            or row.get('by') not in ('model', 'hand'):
        return None
    try:
        for key, one in row.items():
            privacy.check_text('raised collect', key, one)
    except files.RecordError:
        return None
    return row


def home_has(row, raw, known, same):
    """True when the label file already holds the pending label `row` (its line `raw`): a model row when `known`, the
    `(id, kind)` of the model labels of the file, holds its id and kind; a hand row when `same`, the lines of the file,
    holds its line."""
    return (row['id'], row['kind']) in known if row['by'] == 'model' else raw in same


def pending_file(folder):
    """The pending label file of the project folder `folder`."""
    return Path(folder) / RAISED_PROJECT_DIR / RAISED_PENDING_LABELS_FILE


def hand_file(folder):
    """The hand-labels file of the project folder `folder`."""
    return Path(folder) / RAISED_PROJECT_DIR / HAND_FILE


def require_project(target, pending, command):
    """Refuse the command `command` when its label write goes to the pending file `pending` (`target`) and the current
    folder holds no `.anomaly` folder, where `raised collect` would never look for it."""
    if target == pending and not (Path.cwd() / '.anomaly').is_dir():
        raise files.RecordError(f'{command}: {Path.cwd()} has no .anomaly folder, so the pending file would never be '
                                'collected; run it from the project folder; nothing was written')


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
        pending = pending_file(folder)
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
                           for raw, row in ((raw, pending_row(raw)) for raw in lines if raw)]
                left = [raw for raw, row in checked if not row]
                home_rows = read_label_rows(labels_path)
                known, same, append, dropped = model_keys(home_rows), {raw for raw, _ in home_rows}, [], 0
                for raw, row in checked:
                    if row and home_has(row, raw, known, same):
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


def read_label_rows(path):
    """`(raw line, row)` for each line of a label file, the text file or the findings file, the row None when the line
    is no JSON object; [] when the file is missing. A file that cannot be read raises OSError or RecordError."""
    try:
        text = files.read_input(path, keep_bom=True)
    except FileNotFoundError:
        return []
    lines = text.split('\n')
    if lines[-1] == '':
        lines.pop()
    rows = []
    for raw in lines:
        try:
            row = json.loads(raw)
        except ValueError:
            row = None
        rows.append((raw, row if isinstance(row, dict) else None))
    return rows


def model_keys(rows, giver='model'):
    """The `(id, kind)` of each label row of `rows` given by `giver` (`model` or `hand`)."""
    return {(row.get('id'), row.get('kind')) for _, row in rows if row and row.get('by') == giver}


def valid_rows(rows):
    """`rows` of `read_label_rows` with the row of each line that pending_row refuses as None, so it counts as no label."""
    return [(raw, pending_row(raw)) for raw, _ in rows]


def is_other_cause(row):
    return bool(row) and (row.get('by'), row.get('kind'), row.get('value')) == ('model', 'cause', 'other')


def parse_label(line):
    """The label fields of a label line (`id`, `kind`, `value`, `confidence`, and for an origin `evidence` and `alt`),
    or None when its shape is wrong, its value is outside its list or its evidence is refused."""
    parts = line.split(' · ')
    kind, _, value = parts[1].partition(': ') if len(parts) > 1 else ('', '', '')
    if len(parts) < 3 or not parts[0] or value not in LABEL_VALUES.get(kind, ()) or parts[2] not in LABEL_CONFIDENCE:
        return None
    label = {'id': parts[0], 'kind': kind, 'value': value, 'confidence': parts[2]}
    if kind == 'cause':
        return label if len(parts) == 3 else None
    alt = parts[-1][len(ALT_PREFIX):]
    if len(parts) < 5 or not parts[-1].startswith(ALT_PREFIX) or alt != ALT_NONE and alt not in RAISED_ORIGINS:
        return None
    evidence = ' · '.join(parts[3:-1])
    try:
        evidence = records.require_one_line('evidence', evidence)
        privacy.check_text('raised label', 'evidence', evidence)
    except files.RecordError:
        return None
    return {**label, 'evidence': evidence, 'alt': alt}


def store_labels(target, blocked, lines, model, findings, relabel):
    """Check each of `lines` and store the good ones as model rows in the label file `target`; returns `(stored,
    skipped)`. A line is skipped when it is no label line, its id is not in `findings`, or its id and kind already
    have a model label, in `target` or in `blocked` (a set of `(id, kind)`). With `relabel` a cause label replaces a
    model cause of `other` of `target` (not one of `blocked`): the file is written again in one step without that
    row, every other row as it was; else the rows are appended."""
    existing = read_label_rows(target)
    seen = blocked | model_keys(valid_rows(existing))
    replaceable = {(row.get('id'), 'cause') for _, row in existing if is_other_cause(row)} - blocked if relabel else set()
    rows, replaced, skipped = [], set(), 0
    for line in lines:
        label = parse_label(line)
        key = (label['id'], label['kind']) if label else None
        replacing = key in replaceable
        if label is None or label['id'] not in findings or key in seen and not replacing:
            skipped += 1
            continue
        replaceable.discard(key)
        seen.add(key)
        if replacing:
            replaced.add(key)
        rows.append({'id': label['id'], 'kind': label['kind'], 'value': label['value'], 'by': 'model',
                     'model': model, **{name: label[name] for name in ('confidence', 'evidence', 'alt') if name in label}})
    text = ''.join(files.dump(row) + '\n' for row in rows)
    if replaced:
        kept = [raw for raw, row in existing if not (is_other_cause(row) and (row.get('id'), 'cause') in replaced)]
        files.write_text_single_link(target, ''.join(raw + '\n' for raw in kept) + text, 'raised label')
    elif rows:
        files.append_single_link(target, text, 'raised label')
    return len(rows), skipped


def hold(stack, lock, command='raised label'):
    """Hold the lock file `lock` until `stack` closes; a lock that another run still holds after the wait refuses
    the command `command` with the lock path named, before anything is written."""
    if not stack.enter_context(files.file_lock(lock, constants.METRICS_LOCK_WAIT_SECONDS,
                                               constants.METRICS_LOCK_STALE_SECONDS)):
        raise files.RecordError(f'{command}: another run holds {lock}; nothing was written')


def label_route(labels_path, pending, giver):
    """`(target, lock, blocked)` for a label write: home when it is writable, else the pending file of the project,
    where `blocked` holds the `(id, kind)` that home already has from `giver`."""
    try:
        denied.require_writable([labels_path])
        return labels_path, labels_path.with_name(RAISED_LOCK_FILE), set()
    except OSError as error:
        if not denied.is_sandbox_denied(error):
            raise
        return pending, pending.with_name(RAISED_PENDING_LOCK_FILE), model_keys(valid_rows(read_label_rows(labels_path)), giver)


def run_label(args, environ):
    home = paths.resolve_home(args.home, environ)
    model = records.require_one_line('--model', args.model)
    privacy.check_text('raised label', 'model', model)
    lines = files.read_input(args.file).splitlines()
    findings = {row.get('id') for row in files.load_lines(home / RAISED_FINDINGS_FILE)}
    labels_path = home / RAISED_LABELS_FILE
    pending = pending_file(Path.cwd())
    target, lock, blocked = label_route(labels_path, pending, 'model')
    require_project(target, pending, 'raised label')
    with contextlib.ExitStack() as stack:
        hold(stack, lock)
        stored, skipped = store_labels(target, blocked, lines, model, findings, args.relabel_other)
    print(f'labels stored: {stored}')
    print(f'lines skipped: {skipped}')
    if target == pending and stored:
        print(f'pending file: {pending}')
    return 0


def batch_limit(text, default):
    """The `--limit` text as a whole number of 1 or more; `default` when there is none; else a RecordError."""
    if text is None:
        return default
    if not re.fullmatch(r'[0-9]+', text) or int(text) < 1:
        raise files.RecordError(f'raised batch: --limit must be a whole number of 1 or more, got {text}')
    return int(text)


def batch_target(out, folder):
    """Refuse an `--out` that is taken: a folder (`folder`) may exist only when it is empty; a file may not exist."""
    if folder and out.is_dir():
        if any(out.iterdir()):
            raise files.RecordError(f'raised batch: {out} already holds files; nothing was written')
    elif os.path.lexists(out):
        raise files.RecordError(f'raised batch: {out} already exists; nothing was written')


def place_text(path, line):
    """The `<path>:<line>` text of a place, the one the `place` fingerprint is made of."""
    return f'{path}:{line}'


def place(row):
    return place_text(row.get('path'), row.get('line'))


def sample_order(name):
    """Sort key that mixes what `name` (a row's id, a ticket's key) names over all dates and units: its sha256, so the
    order looks random, is the same on each run and does not depend on the file order (ADR-0105)."""
    return hashlib.sha256(str(name).encode('utf-8')).hexdigest()


def waiting_rows(home, kind):
    """`(rows, by_hand)`: the stored rows that have their text (with_text) and no model label of `kind` in home or in
    the project's pending file, in `sample_order`, except that a row with a hand label of `kind` comes first; and the
    ids of the hand labels. For `cause`, a row with a reviewer cause and no hand label of it is left out too."""
    labels = valid_rows(read_label_rows(home / RAISED_LABELS_FILE) + read_label_rows(pending_file(Path.cwd())))
    labelled = model_keys(labels)
    by_hand = {id_ for id_, label_kind in model_keys(labels, 'hand') if label_kind == kind}
    rows = [row for row in files.load_lines(home / RAISED_FINDINGS_FILE) if (row.get('id'), kind) not in labelled]
    if kind == 'cause':
        rows = [row for row in rows if not row.get('cause') or row.get('id') in by_hand]
    order = sorted(rows, key=lambda row: (row.get('id') not in by_hand, sample_order(row.get('id'))))
    return with_text(home, order), by_hand


def cause_batch(rows):
    header = ['Cause list. Give each finding one value:', *(f'- {name}: {meaning}' for name, meaning in RAISED_CAUSES.items()),
              '', 'Findings, one JSON object per line:']
    fields = ('id', 'lens', 'severity', 'round')
    lines = [files.dump({**{name: row.get(name) for name in fields}, 'at': place(row),
                         'problem': row.get('problem'), 'fix': row.get('fix')}) for row in rows]
    return '\n'.join(header + lines) + '\n'


def packet_text(ticket_text, rows):
    lines = [f'{row.get("id")} · {row.get("lens")} · {row.get("severity")} · r{row.get("round")} · {place(row)} — '
             f'{row.get("problem")} — fix: {row.get("fix")}' for row in rows]
    return f'# Ticket\n\n{ticket_text}\n\n# Findings\n\n' + '\n'.join(lines) + '\n'


def origin_packets(rows, by_hand, home, limit):
    """`(packets, unreadable)`: the text of at most `limit` packets, one per ticket that has a row of `rows` and a
    ticket file at `<cwd_first of the row's session>/.anomaly/<unit>/tickets/<NN>-*.md`, and how many ticket files
    could not be read (each gives no packet). A ticket with a row of `by_hand` comes first; the rest are in the
    `sample_order` of the ticket, so its count of rows does not move it."""
    folders, tickets = session_folders(home), {}
    for row in rows:
        key = row_ticket_key(row, folders)
        if key:
            tickets.setdefault(key, []).append(row)
    packets, unreadable = [], 0
    order = sorted(tickets, key=lambda key: (all(row.get('id') not in by_hand for row in tickets[key]), sample_order(key)))
    for cwd, unit, number in order:
        if len(packets) == limit:
            break
        found = ticket_file(unit_folder(cwd, unit), number)
        if found is None:
            continue
        try:
            packets.append(packet_text(ticket.read_text(found), tickets[cwd, unit, number]))
        except (OSError, files.RecordError):
            unreadable += 1
    return packets, unreadable


def run_batch(args, environ):
    home = paths.resolve_home(args.home, environ)
    if not profile.finding_text(profile.load_profile(home)):
        print(OFF_LINE)
        return 0
    origin = args.kind == 'origin'
    limit = batch_limit(args.limit, constants.RAISED_ORIGIN_BATCH_LIMIT if origin else constants.RAISED_CAUSE_BATCH_LIMIT)
    out = Path(args.out)
    batch_target(out, origin)
    rows, by_hand = waiting_rows(home, args.kind)
    unreadable = 0
    if origin:
        packets, unreadable = origin_packets(rows, by_hand, home, limit)
        count = len(packets)
        if packets:
            for number, text in enumerate(packets, start=1):
                files.write_text(out / f'{number:03d}.md', text)
            files.write_text(out / 'rules.md', constants.RAISED_ORIGIN_RULES)
    else:
        count = min(len(rows), limit)
        if count:
            files.write_text(out, cause_batch(rows[:limit]))
    print(count)
    if unreadable:
        print(f'ticket files unreadable: {unreadable}')
    return 0


def hand_block(row, ticket_path):
    return '\n'.join([f'## {row.get("id")}',
                      f'lens: {row.get("lens")} · severity: {row.get("severity")} · round: {row.get("round")}',
                      f'at: {place(row)}', f'ticket: {ticket_path}', f'problem: {row.get("problem")}',
                      'cause:', 'origin:']) + '\n'


def hand_header():
    lines = ['# Hand labels', '']
    for kind, values in LABEL_VALUES.items():
        lines += [f'Values of `{kind}:`, one per block:', *(f'- {name}: {meaning}' for name, meaning in values.items()), '']
    return '\n'.join(lines) + '\n'


def run_hand_sample(args, environ):
    home = paths.resolve_home(args.home, environ)
    if not profile.finding_text(profile.load_profile(home)):
        print(OFF_LINE)
        return 0
    out = hand_file(Path.cwd())
    if os.path.lexists(out):
        raise files.RecordError(f'raised hand-sample: {out} already exists; nothing was written')
    labels = valid_rows(read_label_rows(home / RAISED_LABELS_FILE) + read_label_rows(pending_file(Path.cwd())))
    labelled = {id_ for id_, _ in model_keys(labels, 'hand')}
    folders, blocks = session_folders(home), []
    stored = sorted(files.load_lines(home / RAISED_FINDINGS_FILE),
                    key=lambda row: (not row.get('cause'), sample_order(row.get('id'))))   # a reviewer cause first
    for row in with_text(home, stored):
        if len(blocks) == HAND_SAMPLE_LIMIT:
            break
        key = row_ticket_key(row, folders)
        if row.get('id') in labelled or not key:
            continue
        found = ticket_file(unit_folder(key[0], key[1]), key[2])
        if found is not None:
            blocks.append(hand_block(row, found))
    if blocks:
        files.write_text(out, hand_header() + '\n'.join(blocks))
    print(len(blocks))
    return 0


def hand_blocks(text):
    """`(id, {'cause': value, 'origin': value})` for each `## <id>` block of the hand-labels text, a field the block
    leaves out or empty as ''; a value on any field line of a block that is outside its list, or a block that names a
    field twice, refuses the whole text, naming the block."""
    blocks, named = [], set()
    for line in text.splitlines():
        heading = HAND_HEADING.fullmatch(line)
        field = HAND_FIELD.fullmatch(line)
        if heading:
            blocks.append((heading[1], {'cause': '', 'origin': ''}))
            named = set()
        elif field and blocks:
            kind, value = field[1], field[2]
            if value and value not in LABEL_VALUES[kind]:
                raise files.RecordError(f'raised hand-apply: block {blocks[-1][0]}: {value} is not in the {kind} '
                                        'list; nothing was written')
            if kind in named:
                raise files.RecordError(f'raised hand-apply: block {blocks[-1][0]} names {kind}: twice; '
                                        'nothing was written')
            named.add(kind)
            blocks[-1][1][kind] = value
    return blocks


def store_hand(target, blocked, blocks, findings):
    """Store each filled field of `blocks` (see hand_blocks) as a hand row in the label file `target`; returns
    `(stored, skipped)`. A block whose id is not in `findings` and a block with an empty field are skipped as one; a kind whose id already has a hand label, in
    `target` or in `blocked` (a set of `(id, kind)`), is skipped as one."""
    seen = blocked | model_keys(valid_rows(read_label_rows(target)), 'hand')
    rows, skipped = [], 0
    for one, values in blocks:
        if one not in findings or not all(values.values()):
            skipped += 1
            continue
        for kind, value in values.items():
            if (one, kind) in seen:
                skipped += 1
                continue
            seen.add((one, kind))
            rows.append({'id': one, 'kind': kind, 'value': value, 'by': 'hand'})
    if rows:
        files.append_single_link(target, ''.join(files.dump(row) + '\n' for row in rows), 'raised hand-apply')
    return len(rows), skipped


def run_hand_apply(args, environ):
    home = paths.resolve_home(args.home, environ)
    blocks = hand_blocks(files.read_input(hand_file(Path.cwd())))
    pending = pending_file(Path.cwd())
    target, lock, blocked = label_route(home / RAISED_LABELS_FILE, pending, 'hand')
    with contextlib.ExitStack() as stack:
        hold(stack, lock, 'raised hand-apply')
        if target != pending:   # a hand row still waiting in the pending file blocks its kind, read under its lock
            hold(stack, pending.with_name(RAISED_PENDING_LOCK_FILE), 'raised hand-apply')
            blocked = model_keys(valid_rows(read_label_rows(pending)), 'hand')
        stored, skipped = store_hand(target, blocked, blocks,
                                     {row.get('id') for row in files.load_lines(home / RAISED_FINDINGS_FILE)})
    print(f'labels stored: {stored}')
    print(f'skipped: {skipped}')
    if target == pending and stored:
        print(f'pending file: {pending}')
    return 0


def report_labels(home, rows):
    """`{kind: {id: {giver: value}}}` of the valid label rows (pending_row) of home and then of the project's pending
    file, the first row of an id, kind and giver counting, and of the cause a reviewer gave in the stored `rows` (giver
    `reviewer`; a row with an empty or no `cause` has none). A pending row that home already holds (home_has) is left
    out, the rule `raised collect` moves pending rows by."""
    home_rows = read_label_rows(home / RAISED_LABELS_FILE)
    waiting = read_label_rows(pending_file(Path.cwd()))
    known, same = model_keys(home_rows), {raw for raw, _ in home_rows}
    found = {kind: {} for kind in LABEL_VALUES}
    for raw, is_waiting in [(raw, False) for raw, _ in home_rows] + [(raw, True) for raw, _ in waiting]:
        row = pending_row(raw)
        if row and not (is_waiting and home_has(row, raw, known, same)):
            found[row['kind']].setdefault(row['id'], {}).setdefault(row['by'], row['value'])
    for row in rows:
        if row.get('cause'):
            found['cause'].setdefault(row.get('id'), {})['reviewer'] = row['cause']
    return found


def label_of(givers):
    """The value of a label of one id and kind by its givers: the hand label, else the reviewer's cause, else the label
    of the label agent (giver `model`), else None."""
    return givers.get('hand') or givers.get('reviewer') or givers.get('model') if givers else None


def text_paths(home):
    """The files of home that hold finding texts only: the text file, and the temporary files a stopped write of it or
    of the findings file leaves."""
    text_path = home / RAISED_TEXT_FILE
    return [text_path, *(path.with_name(path.name + '.tmp') for path in (text_path, home / RAISED_FINDINGS_FILE))]


def stored_text(home):
    """`(rows, rewrite, ids, stored)`: the rows of the findings file; whether that file can hold text itself, so it has
    a row not split yet (holds_text) or a non-blank line that is no JSON object; the ids of the findings with a text in
    such a row or in the text file; and whether home holds any text: `rewrite` or one of text_paths."""
    lines = read_label_rows(home / RAISED_FINDINGS_FILE)
    rows = [row for _, row in lines if row]
    unsplit = {row.get('id') for row in rows if holds_text(row)}
    rewrite = bool(unsplit) or any(row is None and raw.strip() for raw, row in lines)
    ids = unsplit | {row.get('id') for _, row in read_label_rows(home / RAISED_TEXT_FILE) if row}
    return rows, rewrite, ids, rewrite or any(os.path.lexists(path) for path in text_paths(home))


def refuse_while_text_on(home):
    """Refuse `raised forget-text` while the profile of home has `finding_text: on`."""
    if profile.finding_text(profile.load_profile(home)):
        raise files.RecordError('raised forget-text: finding_text is on, so new text would be saved again; set it to '
                                'off first; nothing was written')


def run_forget_text(args, environ):
    """Print how many findings have their text in home (in the text file, or still in a row not split yet) and how
    many of those have no cause from the reviewer or a label. With `--write`, under `raised.lock`, turn each such row
    into its neutral row, drop each line of the findings file that is no JSON object and remove the text file and the
    temporary files a stopped write leaves."""
    home = paths.resolve_home(args.home, environ)
    refuse_while_text_on(home)
    out_path, text_files = home / RAISED_FINDINGS_FILE, text_paths(home)
    with contextlib.ExitStack() as stack:
        if args.write:
            lock_path = home / RAISED_LOCK_FILE
            denied.require_writable([out_path, *text_files, lock_path])
            hold(stack, lock_path, 'raised forget-text')
            refuse_while_text_on(home)   # again after the lock wait, so a key turned on meanwhile removes nothing
        rows, rewrite, ids, stored = stored_text(home)
        if not stored:
            print('forget-text: no text stored')
        elif args.write:
            if rewrite:   # never through the text file, which would hold the text once more
                write_neutral(out_path, rows)
            for path in text_files:
                path.unlink(missing_ok=True)
            print(f'forget-text: removed {len(ids)} texts')
        else:
            labels = report_labels(home, rows)['cause']
            bare = sum(not label_of(labels.get(one)) for one in ids)
            print(f'forget-text: {len(ids)} texts stored; {bare} of these findings have no cause from any giver; '
                  'run again with --write to remove them')
    return 0


def agreement(labels, ids, giver):
    """`(both, agree)`: of the ids `ids`, how many have a hand label and one of `giver` in `labels` (one kind) and how
    many of those two labels are equal."""
    both = [givers for one, givers in labels.items() if one in ids and 'hand' in givers and giver in givers]
    return len(both), sum(givers['hand'] == givers[giver] for givers in both)


def unchecked(both, agree):
    """True when an agreement is too thin to trust: under CHECKED_ROWS rows, or under CHECKED_PERCENT of them equal."""
    return both < CHECKED_ROWS or agree * 100 < CHECKED_PERCENT * both


def cause_lines(causes, ids):
    """The lines that say who gave the causes of the ids `ids`: how many each giver named in `causes` (the `cause` part
    of report_labels), then for the reviewer and the label agent how far each agrees with the hand labels."""
    named = Counter(giver for one, givers in causes.items() if one in ids for giver in givers)
    lines = [f'causes given by: reviewer {named["reviewer"]}, label agent {named["model"]}, hand {named["hand"]}']
    for name, giver in (('reviewer', 'reviewer'), ('label agent', 'model')):
        both, agree = agreement(causes, ids, giver)
        lines.append(f'agreement cause, {name} and hand: both {both}, agree {agree}')
        if named[giver] and unchecked(both, agree):
            lines.append(f'cause, {name}: labels unchecked')
    return lines


def middle(values, template):
    """The median of the values that are not None as `template` formats it; `none` when there is no value."""
    values = [value for value in values if value is not None]
    return template.format(statistics.median(values)) if values else 'none'


def cached_ticket_file(cache, key):
    """`ticket_file` of the ticket `key` (cwd, unit, number), looked up once per key in the dict `cache`."""
    if key not in cache:
        cache[key] = ticket_file(unit_folder(key[0], key[1]), key[2])
    return cache[key]


def ticket_facts(key, builds, found):
    """`(fix rounds, High count, elapsed minutes)` of the ticket `key` (cwd, unit, number) whose ticket file is `found`
    (or None): the counts of the `Metrics:` line of its ticket file and the elapsed minutes of its `build` lines; each
    None when its source has no value (no file, a file that cannot be read, no such count, no build line)."""
    counts = {}
    if found is not None:
        try:
            counts = ticket_write.metric_counts(ticket.parse(ticket.read_text(found)))
        except (OSError, files.RecordError):
            pass
    mine = [row for row in builds.get(key[1], ())
            if row.get('ticket') == key[2] and unit_report.minutes_of(row) is not None]
    return counts.get('fix_rounds'), counts.get('high'), unit_report.elapsed_minutes(mine) if mine else None


def ticket_line(kind, value, keys, facts, costs):
    """The `tickets <kind> <value>` line: the tickets `keys`, and the medians of their `facts` and, over the units
    that hold them, of their `costs` (weighted tokens, dollars per merged ticket and the count of sessions without a
    price); the dollars end `(N of M units without a full price)` when N of the M units that have a cost have one."""
    units = [costs[unit] for unit in {key[1] for key in keys} if unit in costs]
    dollars = middle([cost[1] for cost in units], "{:,.2f}")
    unpriced = sum(bool(cost[2]) for cost in units)
    if unpriced:
        dollars += f' ({unpriced} of {len(units)} units without a full price)'
    return ' · '.join([f'tickets {kind} {value}: {len(keys)}',
                       f'fix rounds {middle([facts[key][0] for key in keys], "{:g}")}',
                       f'High {middle([facts[key][1] for key in keys], "{:g}")}',
                       f'minutes {middle([facts[key][2] for key in keys], "{:,.1f}")}',
                       f'tokens {middle([cost[0] for cost in units], "{:,.0f}")}',
                       f'dollars {dollars}'])


def count_lines(name, counts):
    return [f'{name} {value}: {count}' for value, count in sorted(counts.items(), key=lambda item: (-item[1], str(item[0])))]


def reminder_lines(home):
    """The line that names `raised forget-text`, with the count it would give (stored_text), while home holds text and
    finding_text is not on; else no line. A file of the stored text that cannot be read gives a line that says so."""
    if profile.finding_text(profile.load_profile(home)):
        return []
    try:
        _, _, ids, stored = stored_text(home)
    except (OSError, files.RecordError) as error:   # only this line is lost, the report keeps its counts
        return [f'text stored: unknown, it could not be read: {error}']
    return [f'text stored: {len(ids)} findings; remove it with: anomaly raised forget-text --write'] if stored else []


def run_report(args, environ):
    home = paths.resolve_home(args.home, environ)
    rows = files.load_lines(home / RAISED_FINDINGS_FILE)
    if not rows:
        print('\n'.join(['raised report: no rows', *reminder_lines(home)]))
        return 0
    labels = report_labels(home, rows)
    ids = {row.get('id') for row in rows}
    lines = [f'rows: {len(rows)}', *count_lines('lens', Counter(row.get('lens') for row in rows)),
             *count_lines('severity', Counter(row.get('severity') for row in rows)),
             *count_lines('round', Counter('1' if row.get('round') == 1 else 'later' for row in rows)),
             *count_lines('outcome', Counter(row.get('outcome') for row in rows))]
    by_kind = {kind: [label_of(labels[kind].get(row.get('id'))) for row in rows] for kind in LABEL_VALUES}
    causes, labelled = Counter(value for value in by_kind['cause'] if value), sum(bool(value) for value in by_kind['cause'])
    measured_rows = metric_rows(home)   # read once: an unreadable file gives no cost, minutes or seconds line source
    folders, found_files, can = session_folders(home, measured_rows), {}, 0
    lines += count_lines('cause', causes)
    lines.append(f'other share: {round(100 * causes["other"] / labelled)}%' if labelled else 'other share: none')
    lines += [f'no cause label: {len(rows) - labelled}', *count_lines('origin', Counter(value for value in by_kind['origin'] if value))]
    for row in rows:
        key = row_ticket_key(row, folders)
        if key and cached_ticket_file(found_files, key) is not None:
            can += 1
    lines += [f'can get origin: {can}', f'cannot get origin: {len(rows) - can}']
    lines += cause_lines(labels['cause'], ids)
    both, agree = agreement(labels['origin'], ids, 'model')   # no reviewer names an origin
    lines.append(f'agreement origin: both {both}, agree {agree}')
    if unchecked(both, agree):
        lines.append('origin: labels unchecked')
    lines += ticket_lines(home, rows, folders, by_kind, measured_rows, found_files)
    lines += reminder_lines(home)
    print('\n'.join(lines))
    return 0


def ticket_lines(home, rows, folders, by_kind, measured_rows, found_files):
    """The `tickets` lines of the causes and the origins, the line of the cost link and the `subagent seconds` lines;
    `measured_rows` are the metrics rows and `found_files` the ticket files found so far (see cached_ticket_file)."""
    measured = {row.get('session_id'): row for row in measured_rows}
    units, builds = {}, {}
    for row in records_lines.load_work_units(home):
        units.setdefault(row.get('feature'), []).append(row)
        if row.get('stage') == constants.WORKLOG_BUILD_STAGE:
            builds.setdefault(row.get('feature'), []).append(row)
    tickets = {kind: {} for kind in LABEL_VALUES}
    for index, row in enumerate(rows):
        key = row_ticket_key(row, folders)
        for kind in LABEL_VALUES:
            if key and by_kind[kind][index]:
                tickets[kind].setdefault(by_kind[kind][index], set()).add(key)
    facts = {key: ticket_facts(key, builds, cached_ticket_file(found_files, key)) for found in tickets.values() for keys in found.values() for key in keys}
    costs = {}
    for unit in {key[1] for key in facts}:
        if unit in units:
            report = unit_report.unit_report(unit, units[unit], measured)
            costs[unit] = (unit_report.weighted_per_merged(report), unit_report.dollars_per_merged(report),
                           unit_report.unpriced_sessions(report))
    lines = [ticket_line(kind, value, keys, facts, costs)
             for kind, values in LABEL_VALUES.items() for value in values for keys in [tickets[kind].get(value)] if keys]
    if lines:
        lines.append(LINK_LINE)
    seconds = metrics.sum_subagent_seconds([measured[session] for session in {row.get('session') for row in rows}
                                            if session in measured], 'seconds_by_type')
    return lines + [f'subagent seconds {name}: {value:.0f}' for name, value in sorted(seconds.items())]
