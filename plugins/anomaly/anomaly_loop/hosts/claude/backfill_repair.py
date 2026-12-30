"""backfill_repair: `backfill --repair-sessions`, the repair of the `work-units.jsonl` rows stored under a random
session id (ADR-0081).

A row can be mapped when its session id is the session of no transcript and the transcripts of exactly one session hold
an `anomaly` call with `--session <its id>`; it then moves to that session, unless the transcript file stem is no valid
session id (privacy.is_identifier).
Without `--write` it is a dry run: it takes no lock and writes nothing, and its one line has the counts of the rows under
unknown session ids, of those that can be mapped and of those that cannot.
With `--write` it holds the lock of backfill.py (backfill.LOCK_FILE; when another run holds it, the line is
`backfill: skipped, another run holds <lock>`), writes a backup copy of the file next to it, sets only the `session` of
each mapped row and commits the file, not the backup, in one commit. Its line names the number of rows moved and the
backup; a failed commit adds its `commit: failed` line for standard error.
In both modes the line is `repair: nothing to repair` when no row can be mapped. Each of these runs returns 0.
It raises paths.PathError when the transcript folder does not exist, and RecordError when the work-units file is not
UTF-8 text or when the last read before the write differs from the text the rows are set in (then the backup is removed
and nothing else is written).
It prints nothing: its lines go to the list `lines` through backfill.note, and the command module prints them.
"""
import json
from pathlib import Path

from ... import constants, files, metrics, observe, paths, privacy, records_lines
from ...constants import COMMIT_SCOPE, WORK_UNITS_FILE
from ...files import RecordError
from . import backfill
from .backfill_calls import cli_calls


# ---------- the repair of rows stored under a random session id (ADR-0081) ----------

BOM = '\ufeff'   # a byte order mark that leads a work-units file is kept in front of its first line


def called_session_ids(path):
    """Each value of a `--session` option of an `anomaly` call in a Bash command of the transcript `path`."""
    for entry in metrics.iter_entries(path):
        if entry.get('type') != 'assistant':
            continue
        for block in metrics.content_blocks(entry.get('message')):
            tool_input = block.get('input')
            if block.get('type') == 'tool_use' and block.get('name') == 'Bash' and isinstance(tool_input, dict):
                for _, options in cli_calls(tool_input.get('command')):
                    yield from (value for value in options.repeated.get('session', []) if isinstance(value, str))


def transcript_sessions(projects):
    """(known, holders) of the transcripts under `projects`: `known` is the set of their sessions (a session is its
    main transcript file's stem); `holders` maps each id that a `--session` option names to the set of sessions
    whose transcripts hold such a call, a subagent transcript counting for its parent session."""
    known, holders = set(), {}
    for _, main, subs in metrics.list_sessions(projects):
        known.add(main.stem)
        for path in (main, *subs):
            for session in called_session_ids(path):
                holders.setdefault(session, set()).add(main.stem)
    return known, holders


def work_units_text(home):
    """The text of the work-units file of `home` (a leading byte order mark kept); '' when there is no file."""
    path = records_lines.work_units_path(home)
    return files.read_input(path, keep_bom=True) if path.exists() else ''


def repair_plan(sessions, home):
    """(text, pieces, moves, unknown) of the work-units file of `home`: its text, the text split at each LF, the
    mappable rows as {index in pieces: the session to move the row to}, and the number of rows under an unknown
    session id (the session of no transcript). `sessions` is transcript_sessions' answer. A row is mappable when the
    transcripts of exactly one session hold an `anomaly` call with `--session <its id>`."""
    known, holders = sessions
    text = work_units_text(home)
    pieces, moves, unknown = text.split('\n'), {}, 0
    for index, piece in enumerate(pieces):
        try:
            row = json.loads(piece.removeprefix(BOM))
        except ValueError:
            continue
        session = row.get('session') if isinstance(row, dict) else None
        if isinstance(session, str) and session not in known:
            unknown += 1
            if len(holders.get(session, ())) == 1:
                target = next(iter(holders[session]))
                if not privacy.is_identifier(target):
                    continue   # a transcript file stem that is no valid session id cannot be mapped to
                moves[index] = target
    return text, pieces, moves, unknown


def repair_backup_path(home, now):
    """The backup copy of the work-units file, next to it, named with the date and time `now` of the run."""
    return Path(home) / f'{WORK_UNITS_FILE}.{now:%Y%m%d-%H%M%S}.bak'


def write_repair(home, sessions, plan, now, lines):
    """Write the backup copy of the work-units file, then the file with the `session` of each mappable row set (every
    other line byte for byte), then commit it in one commit; a commit failure goes to `lines` as an `err` line.
    `plan` is repair_plan's answer. `worklog add` does not take the lock, so the file is read again after the backup
    is written and the plan is made again when its text changed: the backup then holds the text that is replaced, and
    when no row is left to move the backup is removed and nothing else is written. The file is read once more right
    before the write: when its text differs from the text the rows are set in, the backup is removed, nothing is
    written and a RecordError says so: a row appended before that last read is never lost, but one appended between
    it and the rename of files.write_text still is. Returns (backup path, number of rows
    moved); (None, 0) when nothing was written."""
    text, pieces, moves, _ = plan
    backup = repair_backup_path(home, now)
    files.write_text(backup, text)
    if work_units_text(home) != text:
        text, pieces, moves, _ = repair_plan(sessions, home)
        if not moves:
            backup.unlink()
            return None, 0
        files.write_text(backup, text)
    for index, session in moves.items():
        bom = BOM if pieces[index].startswith(BOM) else ''
        pieces[index] = bom + files.dump({**json.loads(pieces[index].removeprefix(BOM)), 'session': session})
    if work_units_text(home) != text:
        backup.unlink()
        raise RecordError('backfill: work-units.jsonl changed while the repair ran; nothing was written, run it again')
    files.write_text(records_lines.work_units_path(home), '\n'.join(pieces))
    line = observe.commit_home(home, [records_lines.work_units_path(home)],
                               f'chore({COMMIT_SCOPE}): repair work-unit sessions')
    if line.startswith('commit: failed'):
        backfill.note(lines, 'err', line)
    return backup, len(moves)


def run_repair(args, environ, lines):
    """`backfill --repair-sessions`: the dry run line, or with `--write` the repair and its line."""
    home = paths.resolve_home(args.home, environ)
    projects = paths.resolve_projects(args.projects, environ)
    if not projects.is_dir():
        raise paths.PathError(f'transcript folder not found: {projects}')
    sessions = transcript_sessions(projects)   # the slow scan comes before the work-units file is read
    if not args.write:
        _, _, moves, unknown = repair_plan(sessions, home)
        if not moves:
            backfill.note(lines, 'out', 'repair: nothing to repair')
        else:
            backfill.note(lines, 'out', f'repair: {unknown} work-unit rows under unknown session ids; '
                                        f'{len(moves)} can be mapped, {unknown - len(moves)} cannot be mapped '
                                        '(dry run, nothing written)')
        return 0
    lock_path = home / backfill.LOCK_FILE
    with files.file_lock(lock_path, constants.METRICS_LOCK_WAIT_SECONDS, constants.METRICS_LOCK_STALE_SECONDS) as held:
        if not held:
            backfill.note(lines, 'out', f'backfill: skipped, another run holds {lock_path}')
            return 0
        plan = repair_plan(sessions, home)   # the lock keeps a backfill run from appending rows meanwhile
        if not plan[2]:
            backfill.note(lines, 'out', 'repair: nothing to repair')
            return 0
        backup, moved = write_repair(home, sessions, plan, args.now, lines)
    if not moved:
        backfill.note(lines, 'out', 'repair: nothing to repair')
        return 0
    backfill.note(lines, 'out', f'repair: {moved} work-unit rows moved to their session '
                                f'(delete the backup once the repair looks right); backup: {backup}')
    return 0
