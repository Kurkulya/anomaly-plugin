"""backfill: rebuild the `work-units.jsonl` rows that a sandboxed `worklog add`, `build close` or
`review close` could not write, and the batches of a sandboxed `observe apply`, from the session transcripts
(ADR-0061).

A denied call is a tool result with `is_error: true`, a line `anomaly: [Errno N]` with N in
denied.DENIED_ERRNOS and no `work unit:` line. It reads each session's main transcript and every
`<session>/subagents/agent-*.jsonl` (the readers of metrics.py) and appends one row per denied call:

  feature, ticket, mode  from the call's arguments; stage `build` or `review` for a bundle
  session                from `--session`, else the `sessionId` of the call's entry
  date, ended            from the call entry's timestamp, in local time (what `worklog add` writes)
  call                   the tool_use id; a later run skips every id already in home

No `started` and no `doc_bytes`. Each denied bundle call is its own row; bare `worklog add` calls collapse
on feature + stage + ticket + session, also against the rows already in home (conduct retries the add).
A run holds `backfill.lock` in home, as `measure` holds `metrics.lock`, and commits the work-units file it wrote in one commit.

A denied `observe apply` is rebuilt from the `content` of the last Write before it to its `--file` path:
observe.parse_batch and observe.apply_batch take it (each batch makes its own commit; a sighting already
recorded for its session is skipped). A refused batch, or one with no earlier Write, writes nothing and counts
as not rebuilt (D-11).
"""
import json
import ntpath
import posixpath
import re
import shlex
import sys
from datetime import datetime
from pathlib import Path

from . import constants, denied, files, metrics, observe, paths, privacy, records
from .constants import BACKFILL_STATUS_FILE, COMMIT_SCOPE, TICKET_TIME_FORMAT, WORK_UNITS_FILE
from .files import RecordError

LOCK_FILE = 'backfill.lock'
CLI_NAMES = ('anomaly', 'anomaly.py')   # `anomaly <cmd>` and `python "<root>/scripts/anomaly.py" <cmd>` (D-24)
BUNDLE_STAGES = {('build', 'close'): 'build', ('review', 'close'): 'review'}
DENIED_LINE = re.compile(r'^anomaly: \[Errno (\d+)\]', re.M)
OPERATOR_CHARS = set(';&|()<>')   # shlex's default punctuation_chars: a word made of these ends a simple command
KEY_FIELDS = ('feature', 'stage', 'ticket', 'session')


def register(commands, common):
    command = commands.add_parser('backfill', parents=[common],
                                  help='rebuild work-unit rows and observe batches that a sandboxed call could '
                                       'not write, from the session transcripts')
    command.add_argument('--projects', help='transcript root (default: env ANOMALY_PROJECTS, '
                                            f'then {paths.DEFAULT_PROJECTS})')
    command.add_argument('--quiet', action='store_true',
                         help='print nothing on success; errors still go to stderr')
    command.add_argument('--status', action='store_true',
                         help='print the status of the last runs and mark its failed records as seen')
    command.set_defaults(handler=run_backfill)


# ---------- matching a call ----------

def command_words(command):
    """The words of a shell command, one list per simple command (split at ; & | and the like); [] when the
    text does not parse."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        words = list(lexer)
    except ValueError:
        return []
    segments, current = [], []
    for word in words:
        if set(word) <= OPERATOR_CHARS:
            segments.append(current)
            current = []
        else:
            current.append(word)
    return segments + [current]


def options_of(words):
    """The `--name value` and `--name=value` options among `words` (a flag has the value True)."""
    found, index = {}, 0
    while index < len(words):
        word = words[index]
        index += 1
        if not word.startswith('--'):
            continue
        name, equals, value = word[2:].partition('=')
        if not equals and index < len(words) and not words[index].startswith('--'):
            value, index = words[index], index + 1
        found[name] = value if (equals or value) else True
    return found


def cli_calls(command):
    """((command, subcommand), options) of each CLI call in the shell command `command`, in both forms (D-24)."""
    for words in command_words(command) if isinstance(command, str) else []:
        for index, word in enumerate(words):
            if word.rsplit('/', 1)[-1] in CLI_NAMES and index + 2 < len(words):
                yield (words[index + 1], words[index + 2]), options_of(words[index + 3:])


def match_call(command):
    """(stage, options, bundle) of the first `worklog add`, `build close` or `review close` in the shell
    command `command`, or None. `bundle` is True for `build close` and `review close`."""
    for pair, rest in cli_calls(command):
        if pair == ('worklog', 'add'):
            return rest.get('stage'), rest, False
        if pair in BUNDLE_STAGES:
            return BUNDLE_STAGES[pair], rest, True
    return None


def match_apply(command):
    """The `--file` path of the first `observe apply` in the shell command `command`, or None."""
    for pair, rest in cli_calls(command):
        if pair == ('observe', 'apply'):
            return text_option(rest, 'file')
    return None


def is_denied_result(text):
    """True when a failed call's result text has a line `anomaly: [Errno N]` of a denied write (N in
    denied.DENIED_ERRNOS) and no `work unit:` line."""
    if any(line.startswith('work unit:') for line in text.splitlines()):
        return False
    return any(denied.is_denied(OSError(int(number), '')) for number in DENIED_LINE.findall(text))


def local_times(stamp):
    """(`date`, `ended`) of a transcript timestamp, in local time; None when it does not parse."""
    epoch = metrics.parse_ts(stamp)
    if epoch is None:
        return None
    when = datetime.fromtimestamp(epoch).astimezone()
    return when.strftime('%Y-%m-%d'), when.strftime(TICKET_TIME_FORMAT)


def text_option(options, name):
    value = options.get(name)
    return value if isinstance(value, str) else None


def build_row(call_id, stage, options, entry):
    """The row of one denied call, or None when its arguments do not make a valid one."""
    times = local_times(entry.get('timestamp'))
    feature = text_option(options, 'feature')
    session = text_option(options, 'session') or entry.get('sessionId')
    if times is None or not all(privacy.is_identifier(value) for value in (feature, stage, session)):
        return None
    try:
        return records.work_unit_record(feature, stage, session, times[0], ended=times[1],
                                        ticket=text_option(options, 'ticket'),
                                        mode=text_option(options, 'mode'), call=call_id)
    except RecordError:
        return None


def denied_events(path):
    """(call id, command, call entry, writes) of each denied Bash call in the transcript `path`, in file order,
    each id once. `writes` maps each path of a Write so far to its last `content`; use it before the next step."""
    pending, writes, seen = {}, {}, set()
    try:
        for entry in metrics.iter_entries(path):
            blocks = metrics.content_blocks(entry.get('message'))
            if entry.get('type') == 'assistant':
                for block in blocks:
                    tool_input = block.get('input')
                    if block.get('type') != 'tool_use' or not isinstance(tool_input, dict):
                        continue
                    if block.get('name') == 'Bash' and isinstance(block.get('id'), str):
                        pending[block['id']] = (tool_input.get('command'), entry)
                    elif block.get('name') == 'Write' and isinstance(tool_input.get('content'), str):
                        writes[tool_input.get('file_path')] = tool_input['content']
            elif entry.get('type') == 'user':
                for block in blocks:
                    call_id = block.get('tool_use_id')
                    if (block.get('type') != 'tool_result' or not block.get('is_error') or call_id in seen
                            or call_id not in pending or not is_denied_result(metrics.result_text(block))):
                        continue
                    seen.add(call_id)
                    yield call_id, *pending[call_id], writes
    except OSError:
        return


def denied_calls(path):
    """(call id, row, bundle) of each denied call in the transcript `path`, in file order, each id once; `row` is
    None when build_row drops the call."""
    for call_id, command, call_entry, _ in denied_events(path):
        matched = match_call(command)
        if matched:
            yield call_id, build_row(call_id, *matched[:2], call_entry), matched[2]


def denied_batches(path):
    """The batch text of each denied `observe apply` in the transcript `path`: the `content` of the last Write
    to the call's `--file` path before it (a relative path is taken from the call entry's `cwd`), or None when
    there is none (D-11)."""
    for _, command, call_entry, writes in denied_events(path):
        file_path = match_apply(command)
        if file_path:
            cwd = call_entry.get('cwd')
            if not (posixpath.isabs(file_path) or ntpath.isabs(file_path)) and isinstance(cwd, str):
                flavor = ntpath if ntpath.splitdrive(cwd)[0] or '\\' in cwd else posixpath
                file_path = flavor.normpath(flavor.join(cwd, file_path))
            yield writes.get(file_path)


# ---------- the command ----------

def key_of(row):
    return tuple(row.get(name) for name in KEY_FIELDS)


def rebuilt_rows(projects, home_rows):
    """(rows to add, ids of the denied calls rebuilt, ids of those not rebuilt), from every transcript under
    `projects`. No row for a call id in `home_rows`, and a bare `worklog add` row only when no row of home (or of
    this run) has its feature, stage, ticket and session; both kinds still count as rebuilt."""
    known_ids = {row.get('call') for row in home_rows}
    known_keys = {key_of(row) for row in home_rows}
    found, rebuilt, not_rebuilt = [], set(), set()
    for _, main, subs in metrics.list_sessions(projects):
        for path in (main, *subs):
            for call_id, row, bundle in denied_calls(path):
                if row is None:
                    not_rebuilt.add(call_id)
                    continue
                rebuilt.add(call_id)
                if call_id in known_ids or (not bundle and key_of(row) in known_keys):
                    continue
                known_ids.add(call_id)
                known_keys.add(key_of(row))
                found.append(row)
    return found, rebuilt, not_rebuilt


def records_something(home, batch, today):
    """True when applying `batch` would write a record: a sighting not yet counted for its session, a lens line
    with larger totals, or a session kind that differs. It writes nothing; a refused batch raises as in apply_batch."""
    anomalies = {a.signature: a for a in records.load_anomalies(home, strict=True)}
    _, changed, _ = observe.record_sightings(anomalies, batch.sightings, today.isoformat())
    lens_records, lens_replaced, _ = observe.record_lenses(home, batch.lenses)
    kind_record = observe.record_kind(home, batch.kind)[0] if batch.kind else None
    return bool(changed or lens_records or lens_replaced or kind_record)


def rebuilt_batches(projects, home, today, failures=None):
    """Apply each denied `observe apply` batch of every transcript under `projects` through observe.parse_batch
    and observe.apply_batch (each makes its own commit); a batch that records nothing new (a second run) is
    counted and not applied, since apply_batch would rewrite INDEX.md with today's date and commit it (AC-12).
    Each failed commit line is printed to stderr and added to the list `failures`.
    Returns (batches applied, batches not rebuilt: refused, not JSON, or with no earlier Write)."""
    applied = not_rebuilt = 0
    for _, main, subs in metrics.list_sessions(projects):
        for path in (main, *subs):
            for text in denied_batches(path):
                try:
                    if text is None:
                        raise RecordError('no earlier Write to the batch file')
                    batch = observe.parse_batch(json.loads(text), today)
                    lines = observe.apply_batch(home, batch, today) if records_something(home, batch, today) else []
                    applied += 1
                    for line in lines:
                        if line.startswith('commit: failed'):
                            print(line, file=sys.stderr)
                            if failures is not None:
                                failures.append(line)
                except (RecordError, ValueError):
                    not_rebuilt += 1
    return applied, not_rebuilt


# ---------- the status in home (D-33, D-38) ----------

def load_status(home):
    """The status of home: {rebuilt, not_rebuilt, seen, failure}; a missing or unreadable file is all zero."""
    status = {'rebuilt': 0, 'not_rebuilt': 0, 'seen': 0, 'failure': ''}
    try:
        stored = json.loads((Path(home) / BACKFILL_STATUS_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return status
    if isinstance(stored, dict):
        for name, value in stored.items():
            if name in status and type(value) is type(status[name]):
                status[name] = value
    return status


def status_lines(status):
    """The lines of `backfill --status`: only the failure when the last run failed, else the `backfilled:` line
    and the not rebuilt line, each when its count is not 0."""
    if status['failure']:
        return [f'backfill: last run failed: {status["failure"]}']
    lines = []
    if status['rebuilt']:
        lines.append(f'backfilled: {status["rebuilt"]} rows from sandboxed sessions')
    if status['not_rebuilt']:
        lines.append(f'backfill: {status["not_rebuilt"]} failed records not rebuilt (format?)')
    return lines


def nudge_text(status):
    """The nudge line of the status, or None: the failure while the last run failed, else the not rebuilt
    count while it is above the seen mark (D-34)."""
    if status['failure']:
        return f'anomaly: backfill failed: {status["failure"]}'
    if status['not_rebuilt'] > status['seen']:
        return (f'anomaly: backfill found {status["not_rebuilt"]} failed records it could not rebuild '
                '— run backfill --status')
    return None


def store_status(home, status):
    """Write the status when it differs from the stored one, then commit it (a no-op when nothing changed on
    disk); a commit failure goes to stderr."""
    path = Path(home) / BACKFILL_STATUS_FILE
    if status != load_status(home):
        files.write_lines(path, [files.dump(status)])
    if path.exists():
        line = observe.commit_home(home, [path], f'chore({COMMIT_SCOPE}): backfill status')
        if line.startswith('commit: failed'):
            print(line, file=sys.stderr)


def run_status(args, environ):
    """Print the status lines, then mark the current failed records as seen (D-34): the write comes last, so a
    denied one (denied.routed) leaves the lines above it."""
    home = paths.resolve_home(args.home, environ)
    status = load_status(home)
    for line in status_lines(status):
        print(line)
    if not status['failure'] and status['seen'] != status['not_rebuilt']:
        store_status(home, {**status, 'seen': status['not_rebuilt']})
    return 0


def run_backfill(args, environ):
    if args.status:
        return denied.routed(run_status)(args, environ)
    home = paths.resolve_home(args.home, environ)
    projects = paths.resolve_projects(args.projects, environ)
    if not projects.is_dir():
        raise paths.PathError(f'transcript folder not found: {projects}')
    lock_path = home / LOCK_FILE
    with files.file_lock(lock_path, constants.METRICS_LOCK_WAIT_SECONDS, constants.METRICS_LOCK_STALE_SECONDS) as held:
        if not held:
            if not args.quiet:
                print(f'backfill: skipped, another run holds {lock_path}')
            return 0
        rows, rebuilt_ids, failed_ids = rebuilt_rows(projects, records.load_work_units(home))
        for row in rows:
            records.append_work_unit(home, row)
        line = (observe.commit_home(home, [home / WORK_UNITS_FILE],
                                    f'chore({COMMIT_SCOPE}): backfill {len(rows)} work units') if rows else None)
        failures = []
        if line and line.startswith('commit: failed'):
            print(line, file=sys.stderr)
            failures.append(line)
            line = None
        batches, not_rebuilt = rebuilt_batches(projects, home, args.today, failures)
        not_rebuilt_count = len(failed_ids) + not_rebuilt
        reason = ' '.join(failures[0].replace('commit: failed', 'commit failed', 1).split()) if failures else ''
        store_status(home, {'rebuilt': len(rebuilt_ids) + batches, 'not_rebuilt': not_rebuilt_count,
                            'seen': min(load_status(home)['seen'], not_rebuilt_count), 'failure': reason})
    if not args.quiet:
        print(f'backfill: {len(rows)} work units rebuilt')
        if line:
            print(line)
    return 0
