"""backfill: rebuild the `work-units.jsonl` rows that a sandboxed `worklog add`, `build close` or
`review close` could not write, and the batches of a sandboxed `observe apply`, from the session transcripts
(ADR-0061).

The reading of the transcripts is in backfill_rows.py: which call is a denied call, the fields of its row, and the
`saved later:` lines with their known limits. The repair of the rows stored under a random session id
(`backfill --repair-sessions`) is in backfill_repair.py, which with `--write` takes the lock of this module.

A run holds `backfill.lock` in home, as `measure` holds `metrics.lock`, and commits the work-units file it wrote in one commit.
It keeps its counts, its failed records, its last failure and the seen mark of `backfill --status` in
constants.BACKFILL_STATUS_FILE in home, rewritten and committed only when they change; the nudge reads it.
The data folder keeps, in constants.BACKFILL_STAMPS_FILE and never committed, the size, mtime and counts of each
transcript at the last good run; a run reads only the transcripts that differ, and a failed run leaves the saved
state of the transcripts it did not finish.
Each run first commits the work-units file when an earlier run left it uncommitted, and the observe files (anomalies,
index, lens and kind files, as observe.batch_paths names them) of a batch whose commit failed, which the status keeps
in `uncommitted`; a stored commit failure clears only after that commit succeeds.
The status also keeps `since`, the time of the first run: a denied call older than it is never rebuilt (D-1), and
`applied`, the call ids of the observe batches applied, which a run does not apply again (D-11).

The lens tally of a denied close bundle is rebuilt too, in the data folder (where `lens tally add` writes it): from the call's own `--item` arguments (`review close`, stopped at `worklog add` or at
`lens tally add`; its repeated `--severity` flags, read beside `--item`, give the `severity` key of the line) or its `--model-pick-*` and `--model-pick-wide-*` arguments (`build close`, stopped at
`lens tally add`, without a pick whose `tally:` line its result holds), through lens.tally_runs, with the same
`call: <tool_use_id>` field and the `review` mark of the call's own `--feature`, `--ticket`, `--mode` and `--of`
(lens.review_mark; none without them); a rerun skips every id already in the tally file. Each such session is then
summed (lens.sum_runs) and recorded in home like an `observe apply` batch of lenses. A call whose lens `lens tally add`
refuses writes no tally and counts as not rebuilt (key `<id>#lens`). A `severity` key (from the flags, or from a
`saved later:` line) that is malformed (lens.severity_well_formed), whose flag does not parse, or that tally_runs
refuses (a wrong sum) is dropped and the line's counts are rebuilt without it, so the key never fails the call; a bad
`--severity` flag drops every severity key of that call while the counts stay; a saved line's malformed key drops only that line's key,
a key tally_runs refuses drops every key of the call; a call with no `--severity` rebuilds as before.

A denied `observe apply` is rebuilt from the `content` of the last Write before it to its `--file` path:
observe.parse_batch and observe.apply_batch take it (each batch makes its own commit; a sighting already
recorded for its session is skipped; a new problem without effort is recorded with a blank one). A refused
batch, or one with no earlier Write whose path is not the lens batch file (see below), writes nothing and counts
as not rebuilt (D-11).

A session with a tally line or a sum line among its `saved later:` lines is summed as above; a sum line whose session
name the CLI would refuse, or whose session has no tally run, is a failed record (`<session>#lens`). A batch with no
earlier Write is rebuilt from the session's tally lines (lens.sum_runs) only when its path is the data folder's lens
batch file (constants.LENS_BATCH_FILE); any other path with no Write is a failed record.
"""
import json
import ntpath
import os
import posixpath
import re
from datetime import timezone
from pathlib import Path

from ... import constants, files, gitrepo, lens, observe, paths, records_lines
from ...constants import (ANOMALIES_DIR, BACKFILL_STAMPS_FILE, BACKFILL_STATUS_FILE, COMMIT_SCOPE, INDEX_FILE, LENSES_FILE,
                          LENS_TALLY_FILE, SESSION_KINDS_FILE, WORK_UNITS_FILE)
from ...files import RecordError
from . import backfill_rows

LOCK_FILE = 'backfill.lock'
RUNNING_LINE = 'backfill: a backfill is running'   # `backfill --status` finds the lock of a run held


def note(lines, stream, text):
    """Add the output line `text` for `stream` ('out' or 'err') to the list `lines` (None drops it); the command
    module anomaly_loop/backfill.py prints the list, in order: this module prints nothing."""
    if lines is not None:
        lines.append((stream, text))


# ---------- the command ----------

def stamp_of(path):
    """{size, mtime} of the transcript `path` (mtime in nanoseconds), or None when it cannot be read."""
    try:
        found = path.stat()
    except OSError:
        return None
    return {'size': found.st_size, 'mtime': found.st_mtime_ns}


def rebuilt_tallies(projects, home, data, today, only=None, per=None, scanned=None, failures=None,
                    uncommitted_paths=None, since=None, lines=None):
    """Write to LENS_TALLY_FILE in the data folder `data` the tally lines of each denied close bundle
    (backfill_rows.tally_of), as `lens tally add` stores them (lens.tally_runs) plus `call: <tool_use_id>`, skipping
    each id already in the file. Then, for each session with such a call, sum its runs in the file (lens.sum_runs, as
    `lens tally sum`) and record the lens lines in home like a batch of `observe apply` (apply_new: larger totals replace the
    session's line, the same totals write nothing). A call whose arguments `lens tally add` refuses writes
    nothing and its key `<call id>#lens` goes to the `failed` of its transcript's entry in `per`; a session whose
    sum home refuses (a smaller count) fails as `<session>#lens`. `failures` and `uncommitted_paths` are as for
    rebuilt_batches. Only the transcripts in the set `only` are
    read (all when it is None). A denied call older than the time `since` is skipped (D-1). Returns the number of lines written."""
    data = Path(data)
    path = data / LENS_TALLY_FILE
    done = {line.get('call') for line in files.load_lines(path)}
    per = {} if per is None else per
    scanned = {} if scanned is None else scanned
    written, sessions = 0, {}
    for transcript in backfill_rows.transcript_paths(projects):
        if only is not None and transcript not in only:
            continue
        entry = backfill_rows.entry_of(per, projects, transcript)
        for call_id, row, _, tally in backfill_rows.scanned_transcript(scanned, transcript, since)[0]:
            if tally is None:
                continue
            try:
                session, runs, review, severity = tally
                if runs is None:
                    raise RecordError('lens tally: an argument does not parse')
                try:
                    tallies, _ = lens.tally_runs(home, session, runs, review, severity)
                except RecordError:   # the severity key never fails the call: rebuild the counts without it (D-19)
                    tallies, _ = lens.tally_runs(home, session, runs, review)
            except RecordError:
                if f'{call_id}#lens' not in entry['failed']:
                    entry['failed'].append(f'{call_id}#lens')
                continue
            sessions.setdefault(session, entry)
            if tallies and call_id not in done:   # a lens sum call has no runs to write
                lens.append_tally(data, [{**line, 'call': call_id} for line in tallies])
                done.add(call_id)
                written += len(tallies)
    for session, entry in sessions.items():
        try:
            batch = lens_batch(data, session, today)
            apply_new(home, batch, today, failures, uncommitted_paths, lines)
        except RecordError:
            if f'{session}#lens' not in entry['failed']:
                entry['failed'].append(f'{session}#lens')
    return written


def lens_batch(data, session, today):
    """The observe batch of the lens lines of `session`, parsed from the runs in the tally file of the data folder
    `data`: what `lens tally sum` writes to its batch file (lens.run_sum, checked the same way). A refused session name,
    or no run of the session, raises RecordError, as the command does."""
    lens.check_names(session)
    lenses = lens.sum_runs(files.load_lines(Path(data) / LENS_TALLY_FILE), session)
    if not lenses:
        raise RecordError(f'no lens runs for session {session} in {Path(data) / LENS_TALLY_FILE}')
    return observe.parse_batch({'lenses': lenses}, today)


def lens_batch_of_file(data, file_path, today):
    """lens_batch for the batch file `file_path`, only when it is the lens batch file of the data folder `data`
    (constants.LENS_BATCH_FILE, which `lens tally sum` wrote through the CLI, so no Write holds it); any other
    path, or no data folder, raises RecordError. No file is read from disk but the tally file."""
    prefix, suffix = constants.LENS_BATCH_FILE.split('{session}')
    flavor = ntpath if ntpath.splitdrive(file_path or '')[0] or '\\' in (file_path or '') else posixpath
    name = flavor.basename(file_path or '')
    session = name[len(prefix):len(name) - len(suffix)] if name.startswith(prefix) and name.endswith(suffix) else ''
    if (data is None or not session
            or backfill_rows.norm_path(file_path) != backfill_rows.norm_path(str(Path(data) / name))):
        raise RecordError('no earlier Write to the batch file')
    return lens_batch(data, session, today)


def apply_new(home, batch, today, failures=None, uncommitted_paths=None, lines=None):
    """Apply `batch` through observe.apply_batch (it makes its own commit) when it would record something new, and
    return True; return False when it records nothing. A failed commit line goes to `lines` as an `err` line and to
    the list `failures`, its paths (relative to home) to `uncommitted_paths`.
    A new problem without effort is accepted here; a refused batch raises RecordError as in apply_batch."""
    checked = observe.check_batch(home, batch, today, require_effort=False)
    if not records_something(checked):
        return False
    for line in observe.apply_batch(home, batch, today, require_effort=False):
        if line.startswith('commit: failed'):
            note(lines, 'err', line)
            if failures is not None:
                failures.append(line)
            if uncommitted_paths is not None:
                uncommitted_paths += [path.relative_to(home).as_posix() for path in observe.batch_paths(home, checked)]
    return True


def records_something(checked):
    """True when applying a batch would write a record, `checked` being its observe.check_batch result: a sighting
    not yet counted for its session, a lens line with larger totals, or a session kind that differs."""
    _, (_, changed, _), (lens_records, lens_replaced, _), (kind_record, _) = checked
    return bool(changed or lens_records or lens_replaced or kind_record)


def rebuilt_batches(projects, home, today, failures=None, failed=None, only=None, per=None, scanned=None,
                    uncommitted_paths=None, applied_ids=None, since=None, lines=None, data=None):
    """Apply each denied `observe apply` batch of every transcript under `projects` through observe.parse_batch
    and observe.apply_batch (each makes its own commit); a batch that records nothing new (a second run) is
    counted and not applied, since apply_batch would rewrite INDEX.md with today's date and commit it (AC-12).
    Each failed commit line is added to `lines` as an `err` line and to the list `failures`; the key (batch_key) of each
    batch not rebuilt (n counts the denied batches of a transcript from 0) is added to the list `failed`.
    Only the transcripts in the set `only` are read (all when it is None); the dict `per` gets the counts of
    each, as for backfill_rows.rebuilt_rows; so does `scanned`, the transcripts already read. The paths of a batch
    whose commit failed are added, relative to home, to the list `uncommitted_paths`. A batch whose call id is in the
    list `applied_ids` is counted and not applied again (D-11); the id of each batch applied is added to it. A denied
    call older than the time `since` is skipped (D-1). A batch with no earlier Write is rebuilt from the tally
    lines in the data folder `data` when its file is that folder's lens batch file (lens_batch_of_file).
    Returns (batches applied: those that recorded something, batches not rebuilt: refused, not JSON, or with no
    earlier Write and no lens batch file)."""
    applied = not_rebuilt = 0
    per = {} if per is None else per
    scanned = {} if scanned is None else scanned
    applied_ids = [] if applied_ids is None else applied_ids
    for path in backfill_rows.transcript_paths(projects):
        if only is not None and path not in only:
            continue
        entry = backfill_rows.entry_of(per, projects, path)
        for number, (call_id, text, file_path, bare) in enumerate(
                backfill_rows.scanned_transcript(scanned, path, since)[1]):
            if call_id in applied_ids:
                entry['rebuilt'] += 1
                continue
            try:
                if bare and (data is None or backfill_rows.norm_path(backfill_rows.folder_name(file_path)[0])
                             != backfill_rows.norm_path(str(data))):
                    raise RecordError('the batch file of a bare name is not in the data folder')
                if text is None:
                    batch = lens_batch_of_file(data, file_path, today)
                else:
                    batch = observe.parse_batch(json.loads(text), today)
                applied += apply_new(home, batch, today, failures, uncommitted_paths, lines)
                applied_ids.append(call_id)
                entry['rebuilt'] += 1
            except (RecordError, ValueError):
                not_rebuilt += 1
                entry['failed'].append(batch_key(projects, path, number))
                if failed is not None:
                    failed.append(batch_key(projects, path, number))
    return applied, not_rebuilt


def batch_key(projects, path, number):
    """The key of the `number`-th denied batch of the transcript `path`: its path inside `projects`, in
    forward-slash form, so the status holds no absolute path and the key is the same on POSIX and Windows."""
    return f'{path.relative_to(projects).as_posix()}#{number}'


# ---------- the status in home (D-33, D-38) ----------

def load_status(home):
    """The status of home: {rebuilt, failed, seen, failure, uncommitted, applied, since, unshown}, `unshown` being the
    count (an int) of the rebuilt records (work-unit rows and observe batches) the start message has not shown yet,
    `uncommitted` being the observe
    files (relative to home) of a batch whose commit failed, `applied` the sorted call ids of the observe batches
    applied, `since` the ISO time (UTC) of the first run, '' before it (D-1),
    `failed` and `seen` being sorted ids (a call
    id, or `<transcript path inside the projects folder>#<n>` for the n-th denied batch of a transcript);
    `rebuilt` and `failed` are the sums over the per-transcript state of load_stamps. A missing or damaged
    file is all zero. Any other OSError (a denied read) is raised."""
    status = {'rebuilt': 0, 'failed': [], 'seen': [], 'failure': '', 'uncommitted': [], 'applied': [],
              'since': '', 'unshown': 0}
    try:
        stored = json.loads(files.read_text(Path(home) / BACKFILL_STATUS_FILE))
    except (FileNotFoundError, ValueError):
        return status
    if isinstance(stored, dict):
        for name, value in stored.items():
            if name in status and type(value) is type(status[name]):
                status[name] = value
    for name in ('failed', 'seen', 'uncommitted', 'applied'):
        status[name] = [item for item in status[name] if isinstance(item, str)]
    return status


def status_lines(status):
    """The lines of `backfill --status`: only the failure when the last run failed, else the `backfilled:` line
    and the not rebuilt line, each when its count is not 0."""
    if status['failure']:
        return [f'backfill: last run failed: {status["failure"]}']
    lines = []
    if status['rebuilt']:
        lines.append(f'backfilled: {status["rebuilt"]} rows from sandboxed sessions')
    if status['failed']:
        lines.append(f'backfill: {len(status["failed"])} failed records not rebuilt')
    return lines


def nudge_text(status):
    """The nudge line of the status, or None: the failure while the last run failed, else the count of the
    rebuilt records not shown yet (`unshown`) and the count of the failed records that are not in the seen ids
    (D-34), each while there are any, in one line when both are (D-6)."""
    if status['failure']:
        return f'anomaly: backfill failed: {status["failure"]}'
    new = set(status['failed']) - set(status['seen'])
    saved = f'anomaly: backfill saved {status["unshown"]} records from sandboxed sessions'
    if status['unshown'] > 0 and new:
        return f'{saved}; {len(new)} failed records it could not rebuild — run backfill --status'
    if status['unshown'] > 0:
        return saved
    if new:
        return (f'anomaly: backfill found {len(new)} failed records it could not rebuild '
                '— run backfill --status')
    return None


def mark_shown(home, status):
    """Mark the `unshown` count of `status` as shown after nudge_text printed it: nothing when the last run failed
    or the count is 0. Written only under the backfill lock, as run_status does, so it never overwrites a count a
    running backfill is adding; when the lock is held nothing is written and the line shows at the next start.
    The count is lowered by the shown value from the reloaded status, so a count added since the first read stays."""
    if status['failure'] or status['unshown'] == 0:
        return
    with files.file_lock(Path(home) / LOCK_FILE, 0, constants.METRICS_LOCK_STALE_SECONDS) as held:
        if held:
            current = load_status(home)
            store_status(home, {**current, 'unshown': max(0, current['unshown'] - status['unshown'])})


def uncommitted(home, path):
    """True when `path` is untracked or modified in the git repository of home (False without one)."""
    repo = gitrepo.find_repo(home)
    if repo is None:
        return False
    try:
        return bool(gitrepo.run(repo, 'status', '--porcelain', '--', str(path)).stdout.strip())
    except gitrepo.GitError:
        return False


def store_status(home, status, lines=None):
    """Write the status when it differs from the stored one, then commit it when it was written or is still
    uncommitted from an earlier run; a commit failure goes to `lines` as an `err` line."""
    path = Path(home) / BACKFILL_STATUS_FILE
    written = status != load_status(home)
    if written:
        files.write_lines(path, [files.dump(status)])
    if written or uncommitted(home, path):
        line = observe.commit_home(home, [path], f'chore({COMMIT_SCOPE}): backfill status')
        if line.startswith('commit: failed'):
            note(lines, 'err', line)


def commit_failure_reason(line):
    """The reason stored for a failed commit `line`, with no git detail (it holds the repository path):
    `commit failed (git <subcommand>)`, or `commit failed` when the line names no subcommand."""
    found = re.search(r'\(git (\S+) failed in ', line)
    return f'commit failed (git {found.group(1)})' if found else 'commit failed'


def failure_reason(error):
    """The reason stored for `error`, with no absolute path: an OSError gives its strerror (not its filename), a
    PathError its message up to the first `: ` (the path follows it), a RecordError `not UTF-8 text` when it
    names a file that is not UTF-8 (files.load_lines puts the path first); the other RecordError messages
    hold no path."""
    if isinstance(error, OSError):
        return error.strerror or type(error).__name__
    if isinstance(error, paths.PathError):
        return str(error).partition(': ')[0]
    if isinstance(error, RecordError) and str(error).endswith(': not UTF-8 text'):
        return 'not UTF-8 text'
    return str(error)


def keep_failure(home, error, lines=None):
    """Store `error` as the last run's failure, keeping the other fields; a denied write does not mask it."""
    try:
        store_status(home, {**load_status(home), 'failure': ' '.join(failure_reason(error).split())}, lines)
    except OSError:
        pass


def run_status(args, environ, lines):
    """Add the status lines to `lines`, then mark the current failed records as seen (D-34): the write comes last,
    so a denied one (denied.routed in the command module) leaves the lines above it."""
    home = paths.resolve_home(args.home, environ)
    status = load_status(home)
    for line in status_lines(status):   # before the lock: a read-only home cannot create it
        note(lines, 'out', line)
    if status['failure'] or status['seen'] == status['failed']:   # nothing to write: no lock needed
        return 0
    with files.file_lock(home / LOCK_FILE, 0, constants.METRICS_LOCK_STALE_SECONDS) as held:   # no wait: a run may take long
        if not held:
            note(lines, 'out', RUNNING_LINE)
            return 0
        status = load_status(home)   # a run may have written since the first read
        if not status['failure'] and status['seen'] != status['failed']:
            store_status(home, {**status, 'seen': status['failed']}, lines)
    return 0


def run_backfill(args, environ, lines):
    home = paths.resolve_home(args.home, environ)
    try:
        return rebuild(args, environ, home, lines)
    except (paths.PathError, OSError) as error:   # an OSError of the run is kept inside the lock too, and again here
        keep_failure(home, error, lines)
        raise


def load_stamps(data, home):
    """The per-transcript state of the last good run, {transcript key: {size, mtime, rebuilt, failed}}, from
    BACKFILL_STAMPS_FILE in the data folder; {} with a missing or damaged file, or when the
    file was written for another home (the data folder is resolved apart from home, so two homes can share it)."""
    try:
        stored = json.loads(files.read_text(Path(data) / BACKFILL_STAMPS_FILE))
    except (OSError, ValueError):
        return {}
    if not isinstance(stored, dict) or stored.get('home') != str(Path(home).resolve()):
        return {}
    return stored['transcripts'] if isinstance(stored.get('transcripts'), dict) else {}


def store_stamps(data, home, transcripts):
    """Write the per-transcript state, with the home it belongs to, when it differs from the stored one. It is
    throwaway state (ADR-0001): never committed, and a data folder that cannot be written only means the next run
    reads every transcript."""
    if transcripts == load_stamps(data, home):
        return
    try:
        files.write_lines(Path(data) / BACKFILL_STAMPS_FILE,
                          [files.dump({'home': str(Path(home).resolve()), 'transcripts': transcripts})])
    except OSError:
        pass


def unchanged(entry, stamp):
    """True when the stored `entry` of a transcript (see load_stamps) has the size and mtime of `stamp`."""
    return (stamp is not None and isinstance(entry, dict) and entry.get('size') == stamp['size']
            and entry.get('mtime') == stamp['mtime'] and type(entry.get('rebuilt')) is int
            and isinstance(entry.get('failed'), list) and isinstance(entry.get('calls'), list))


def total_rebuilt(transcripts):
    """The number of records rebuilt over the per-transcript entries: each call id once, whatever the number of
    transcripts that hold it, and each batch (an entry's `rebuilt` less its call ids) as counted."""
    calls = {call_id for entry in transcripts.values() for call_id in entry['calls']}
    return len(calls) + sum(entry['rebuilt'] - len(entry['calls']) for entry in transcripts.values())


def leftover_path(home, name):
    """The path in home of `name`, one of the files observe writes for a batch (observe.batch_paths: an anomaly
    file, the index, the lens file, the session kinds file), or None for any other name."""
    if '\\' in name:   # a Windows separator would pass the checks below and climb out of the folder
        return None
    parts = name.split('/')
    if name in (INDEX_FILE, LENSES_FILE, SESSION_KINDS_FILE) or (
            len(parts) == 2 and parts[0] == ANOMALIES_DIR and parts[1] not in ('', '.', '..')
            and parts[1].endswith('.md')):
        return Path(home) / name
    return None


def commit_leftover(home, names=()):
    """Commit the work-units file, and the observe files `names` of a batch whose commit failed, when an earlier
    run left them uncommitted (the only paths of home that backfill writes outside the status file, ADR-0001);
    the line of commit_home, or '' when there was nothing to commit."""
    wanted = [home / WORK_UNITS_FILE] + [path for path in (leftover_path(home, name) for name in names) if path]
    left = [path for path in wanted if uncommitted(home, path)]
    if not left:
        return ''
    return observe.commit_home(home, left, f'chore({COMMIT_SCOPE}): backfill leftover files')


def rebuild(args, environ, home, lines):
    projects = paths.resolve_projects(args.projects, environ)
    if not projects.is_dir():
        raise paths.PathError(f'transcript folder not found: {projects}')
    data = paths.resolve_data(args.data, environ, home)
    lock_path = home / LOCK_FILE
    with files.file_lock(lock_path, constants.METRICS_LOCK_WAIT_SECONDS, constants.METRICS_LOCK_STALE_SECONDS) as held:
        if not held:
            if not args.quiet:
                note(lines, 'out', f'backfill: skipped, another run holds {lock_path}')
            return 0
        try:
            before = load_status(home)
            names = before['uncommitted']
            applied_ids = list(before['applied'])
            since = before['since'] or args.now.astimezone(timezone.utc).isoformat(timespec='seconds')
            if not before['since']:   # kept by a failure later in the run too (D-1)
                store_status(home, {**before, 'since': since}, lines)
            leftover = commit_leftover(home, names)
            leftover_failed = leftover.startswith('commit: failed')
            stored = load_stamps(data, home)
            stamps = {path: stamp_of(path) for path in backfill_rows.transcript_paths(projects)}
            changed = {path for path, stamp in stamps.items()
                       if not unchanged(stored.get(backfill_rows.transcript_key(projects, path)), stamp)}
            per, scanned = {}, {}
            for path in changed:
                backfill_rows.scanned_transcript(scanned, path, since)
                os.utime(lock_path)   # a long run keeps its lock past the stale age (D-12)
            rows, _, _ = backfill_rows.rebuilt_rows(projects, records_lines.load_work_units(home), changed, per,
                                                    scanned, since)
            for row in rows:
                records_lines.append_work_unit(home, row)
            line = (observe.commit_home(home, [home / WORK_UNITS_FILE],
                                        f'chore({COMMIT_SCOPE}): backfill {len(rows)} work units') if rows else None)
            failures = []
            if not rows and leftover_failed:   # a commit of the rows commits the leftover work units too
                line = leftover
            if line and line.startswith('commit: failed'):
                note(lines, 'err', line)
                failures.append(line)
                line = None
            pending = list(names) if leftover_failed else []
            applied_now, _ = rebuilt_batches(projects, home, args.today, failures, only=changed, per=per,
                                             scanned=scanned, uncommitted_paths=pending, applied_ids=applied_ids,
                                             since=since, lines=lines, data=data)
            rebuilt_tallies(projects, home, data, args.today, changed, per, scanned, failures, pending, since, lines)
            transcripts = {}
            for path, stamp in stamps.items():
                key = backfill_rows.transcript_key(projects, path)
                entry = (per.get(key, {'rebuilt': 0, 'failed': [], 'calls': []})   # a transcript deleted since the stamps
                         if path in changed else stored[key])
                transcripts[key] = {**(stamp or {}), 'rebuilt': entry['rebuilt'],
                                    'failed': sorted({item for item in entry['failed'] if isinstance(item, str)}),
                                    'calls': sorted({item for item in entry['calls'] if isinstance(item, str)})}
            failed = sorted({item for entry in transcripts.values() for item in entry['failed']})
            reason = commit_failure_reason(failures[0]) if failures else ''
            current = load_status(home)
            store_status(home, {'rebuilt': total_rebuilt(transcripts),
                                'failed': failed,
                                'seen': [item for item in failed if item in current['seen']],
                                'failure': reason,
                                'uncommitted': sorted(set(pending)),
                                'applied': sorted(set(applied_ids)),
                                'since': since,
                                'unshown': current['unshown'] + len(rows) + applied_now}, lines)
            store_stamps(data, home, transcripts)
        except (RecordError, OSError) as error:
            keep_failure(home, error, lines)
            raise
    if not args.quiet:
        note(lines, 'out', f'backfill: {len(rows)} work units rebuilt')
        if line:
            note(lines, 'out', line)
    return 0
