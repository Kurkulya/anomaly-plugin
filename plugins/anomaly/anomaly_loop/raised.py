"""`raised collect`: one row in `raised-findings.jsonl` (home) for each finding line of each report the reviewer
transcripts hold. It stores finding text, so it runs only with the profile key `finding_text: on`; the host's
transcript importer reads the reports and the collector never guesses the fields of a line that breaks the shape."""
import contextlib
import re
from datetime import datetime, timedelta
from pathlib import Path

from . import constants, denied, files, finding, hosts, metrics, paths, privacy, profile, ticket
from .bench import FINDING, LOOKS_LIKE_FINDING
from .constants import (METRICS_FILE, RAISED_FINDINGS_FILE, RAISED_LOCK_FILE, RAISED_SCAN_FILE, TICKET_NUMBER_DIGITS,
                        TICKET_STATUS_DONE, TICKET_TIME_FORMAT, WORK_UNITS_FILE, WORKLOG_REVIEW_STAGE)
from .held import FINISH_TICKET, HELD_FILE
from .held import LINE as HELD_LINE

OFF_LINE = 'raised: off (set finding_text: on in the profile)'
TEXT_FIELDS = ('path', 'problem', 'fix')
FINDINGS_FILE = finding.FINDINGS_FILE
REJECTED_FILE = 'rejected.md'
WINDOW_SLACK = timedelta(minutes=2)   # how far a reviewer's first timestamp may fall outside a review row's window
UNIT_NAME = re.compile(r'\w[\w.-]*')
NUMBER = rf'\d{{{TICKET_NUMBER_DIGITS}}}'
# the runner prompt wording `Ticket: <path>` gives the unit and the ticket number
RUNNER_TICKET = re.compile(rf'Ticket:\s*\S*?[\\/]\.anomaly[\\/](?P<unit>{UNIT_NAME.pattern})[\\/]tickets[\\/]'
                           rf'(?P<ticket>{NUMBER})-')
# a line of `rejected.md`, which has no owner yet; `findings.md` and `held.md` lines are told by their owners' patterns
REJECTED_LINE = re.compile(rf'- (?:{NUMBER}|{FINISH_TICKET}) · \w+ · .+? · .+? — .+')


def register(commands, common):
    raised = commands.add_parser('raised', help='collect the findings that reviewers raised into home')
    actions = raised.add_subparsers(dest='action', required=True, metavar='action')
    collect = actions.add_parser('collect', parents=[common],
                                 help='add one row per finding line of the reviewer reports to raised-findings.jsonl; '
                                      'prints counts only')
    collect.add_argument('--projects', help='transcript root (default: env ANOMALY_PROJECTS, '
                                            f'then {paths.DEFAULT_PROJECTS})')
    collect.add_argument('--quiet', action='store_true', help='print nothing')
    collect.set_defaults(handler=run_collect)


def row_id(session_id, agent_id, round_number, place):
    return f'{session_id}:{agent_id}:{round_number}:{place}'


def refused(match):
    """True when the privacy check refuses the path, the problem or the fix of a finding line."""
    for field in TEXT_FIELDS:
        try:
            privacy.check_text('raised collect', field, match[field])
        except files.RecordError:
            return True
    return False


def clock(value, fmt=None):
    """The local time of a work-unit time (`fmt`) or of an ISO timestamp as a naive datetime; None when it is neither."""
    try:
        if fmt:
            return datetime.strptime(value, fmt)
    except (TypeError, ValueError):
        return None
    epoch = metrics.parse_ts(value)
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


def read_entries(path, shape):
    """The `(ticket, lens, severity, path, line)` of each line of a unit file that the pattern `shape` of its owner
    accepts; the fields come from the line's ` · ` parts (the kind of a `held.md` line sits before the place).
    None when there is no file. A file that cannot be read raises OSError or RecordError."""
    if not path.is_file():
        return None
    entries = []
    for text in files.read_input(path).splitlines():
        if not shape.fullmatch(text):
            continue
        parts = text[2:].split(' — ', 1)[0].split(' · ')
        place, _, number = parts[-1].rpartition(':')
        if len(parts) >= 4 and place and number.isdigit():
            entries.append((parts[0], parts[2], parts[1], place, int(number)))
    return entries


def unit_records(unit_dir):
    """The entries of `rejected.md`, `findings.md` and `held.md` of a unit folder, each None when the file is
    missing; None when the folder is not on disk or one of the files cannot be read."""
    if not unit_dir.is_dir():
        return None
    try:
        return {name: read_entries(unit_dir / name, shape) for name, shape in
                ((REJECTED_FILE, REJECTED_LINE), (FINDINGS_FILE, finding.LINE), (HELD_FILE, HELD_LINE))}
    except (OSError, files.RecordError):
        return None


def ticket_done(unit_dir, number):
    """True when the ticket file `number` of the unit has the status done; False when it is missing or unreadable."""
    for path in sorted((unit_dir / 'tickets').glob(f'{number}-*.md')):
        try:
            return ticket.parse(ticket.read_text(path)).status == TICKET_STATUS_DONE
        except (OSError, files.RecordError):
            return False
    return False


def outcome_of(row, unit_dir, records):
    """`fixed`, `held`, `rejected` or `unknown` for a row by the entries `records` of its unit folder `unit_dir`;
    `rejected` without a `rejected.md` only for a Medium, Low or Nit of a done ticket that has a line in
    `findings.md`."""
    if records is None:
        return 'unknown'
    place = (row.get('lens'), row.get('severity'), row.get('path'), row.get('line'))
    for name, outcome in ((REJECTED_FILE, 'rejected'), (FINDINGS_FILE, 'fixed'), (HELD_FILE, 'held')):
        if place in {entry[1:] for entry in records[name] or ()}:
            return outcome
    number = row.get('ticket')
    if records[REJECTED_FILE] is None and records[FINDINGS_FILE] is not None and number \
            and row.get('severity') in finding.SEVERITIES \
            and any(entry[0] == number for entry in records[FINDINGS_FILE]) and ticket_done(unit_dir, number):
        return 'rejected'
    return 'unknown'


def session_folders(home):
    """session id -> `cwd_first` of its metrics row (the first row of a session); {} when the file cannot be read."""
    try:
        rows = files.load_lines(home / METRICS_FILE)
    except (OSError, files.RecordError):
        return {}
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
        unit_dir = Path(cwd) / '.anomaly' / unit if cwd and unit else None
        if unit_dir not in cache:
            cache[unit_dir] = unit_records(unit_dir) if unit_dir else None
        outcome = outcome_of(row, unit_dir, cache[unit_dir])
        if outcome != row.get('outcome'):
            row['outcome'] = outcome
            changed += 1
    return changed


def collect_rows(transcripts, known, units, same):
    """`(rows, unparsed, refused)` for the reports of these transcripts: a row for each full-shape line whose id is
    not in `known` yet, and whose unit, lens, place and problem are not in `same` yet (a row with a unit adds its
    own to both). `units` maps a session id to its rows of `work-units.jsonl`. A line that looks like a finding
    and breaks the shape is counted, never stored."""
    rows, unparsed, refusals = [], 0, 0
    for transcript in transcripts:
        lens = transcript['agent_type'].rpartition(':')[2]
        unit, ticket_number = map_unit(transcript, units.get(transcript['session_id'], ()))
        for round_number, report in enumerate(transcript['reports'], start=1):
            for place, line in enumerate(report.splitlines()):
                match = FINDING.match(line)
                if not match:
                    unparsed += bool(LOOKS_LIKE_FINDING.match(line))
                    continue
                if refused(match):
                    refusals += 1
                    continue
                found = row_id(transcript['session_id'], transcript['agent_id'], round_number, place)
                if found in known:
                    continue
                same_line = (unit, lens, match['path'], int(match['line']), match['problem'])
                if unit and same_line in same:
                    continue
                known.add(found)
                same.add(same_line)
                rows.append({'id': found, 'session': transcript['session_id'],
                             'date': metrics.day(transcript['started']), 'lens': lens,
                             'severity': match['severity'], 'round': round_number, 'path': match['path'],
                             'line': int(match['line']), 'problem': match['problem'], 'fix': match['fix'],
                             'state': match['state'], 'unit': unit, 'ticket': ticket_number, 'outcome': 'unknown'})
    return rows, unparsed, refusals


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
    loaded = profile.load_profile(home)
    if profile.finding_text(loaded) != 'on':
        if not args.quiet:
            print(OFF_LINE)
        return 0
    host_obj = hosts.get_host(paths.resolve_host(getattr(args, 'host', None), environ, profile.default_host(loaded)))
    if host_obj.transcript is None:
        if not args.quiet:
            print(f'raised collect: skipped, host {host_obj.name} has no transcript importer')
        return 0
    out_path, state_path, lock_path = home / RAISED_FINDINGS_FILE, home / RAISED_SCAN_FILE, home / RAISED_LOCK_FILE
    with contextlib.ExitStack() as stack:
        try:   # the calm route covers the home only: the probe and the lock, not the scan
            denied.require_writable([out_path, state_path, lock_path])
            held = stack.enter_context(files.file_lock(lock_path, constants.METRICS_LOCK_WAIT_SECONDS,
                                                       constants.METRICS_LOCK_STALE_SECONDS))
        except OSError as error:
            if not denied.is_sandbox_denied(error):
                raise
            if not args.quiet:
                print('raised collect: skipped, home is read-only; the session-start hook collects')
            return 0
        if held:
            counts = collect_locked(args, environ, home, host_obj, (out_path, state_path))
    if not held:
        if not args.quiet:
            print(f'raised collect: skipped, another run holds {lock_path}')
        return 0
    if not args.quiet:
        print(f'transcripts read: {counts[0]}')
        print(f'rows added: {counts[1]}')
        print(f'lines unparsed: {counts[2]}')
        print(f'lines refused: {counts[3]}')
        print('pending labels moved: 0')
    return 0


def collect_locked(args, environ, home, host_obj, state_files):
    """Read the changed transcripts, add the new rows and keep the scan state, all under the lock of the caller;
    returns `(transcripts read, rows added, lines unparsed, lines refused)`."""
    out_path, state_path = state_files
    stamps = scan_stamps(state_path)
    transcripts, _ = host_obj.transcript.reviewer_reports(paths.resolve_projects(args.projects, environ), stamps)
    stored = files.load_lines(out_path)
    units = {}
    try:
        for unit_row in files.load_lines(home / WORK_UNITS_FILE):
            units.setdefault(unit_row.get('session'), []).append(unit_row)
    except (OSError, files.RecordError):
        units = {}   # an unreadable work-units file maps no row by rules 2 and 3
    same = {(row.get('unit'), row.get('lens'), row.get('path'), row.get('line'), row.get('problem')) for row in stored}
    rows, unparsed, refusals = collect_rows(transcripts, {row.get('id') for row in stored}, units, same)
    folders = session_folders(home)
    set_outcomes(rows, folders)
    if set_outcomes(stored, folders, only_unknown=True):
        files.write_lines(out_path, [files.dump(row) for row in stored + rows])
    elif rows:
        files.append_lines(out_path, rows)
    if transcripts:
        stamps.update({transcript['transcript']: transcript['stamp'] for transcript in transcripts})
        files.write_lines(state_path, [files.dump({'transcripts': stamps})])
    return len(transcripts), len(rows), unparsed, refusals
