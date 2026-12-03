"""Per-user pending folder and drain command for sandboxed home writes (ADR-0060).

When a sandboxed CLI call cannot write to `home`, it parks one validated raw-input JSON file in
`<tempfile.gettempdir()>/anomaly-pending-<id>/` (`os.getuid()` with mode `0700` on POSIX, sanitized
`getpass.getuser()` on Windows; never inside a git repository). Out-of-sandbox `SessionStart`
(`startup`) and `Stop` hooks run `anomaly drain`, which exits 0 immediately without importing heavy
modules or taking `file_lock` when the folder is missing or empty.

This module imports only the standard library at top level so `scripts/anomaly.py` can fast-exit
before `cli` or any other loop module loads.
"""
import getpass
import json
import os
import re
import secrets
import stat
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

from .constants import PENDING_DIR_PREFIX, PENDING_KINDS

SAFE_ID = re.compile(r'^[A-Za-z0-9_-]+$')
NOT_USER_CHAR = re.compile(r'[^A-Za-z0-9_-]')
WORKLOG_ENVELOPE_KEYS = frozenset(('kind', 'id', 'payload'))
OBSERVE_ENVELOPE_KEYS = frozenset(('kind', 'id', 'payload', 'date'))
WORKLOG_KEYS = frozenset(('feature', 'stage', 'session', 'date', 'started', 'ended', 'doc_bytes', 'ticket', 'mode'))


def current_uid():
    """Current POSIX user id, or None on platforms without os.getuid (Windows)."""
    return os.getuid() if hasattr(os, 'getuid') else None


def user_tag():
    """Per-user suffix for the pending folder name: numeric uid on POSIX, sanitized username on Windows."""
    uid = current_uid()
    if uid is not None:
        return str(uid)
    cleaned = NOT_USER_CHAR.sub('-', getpass.getuser()).strip('-')
    return cleaned or 'user'


def pending_dir(tempdir=None):
    """Per-user pending folder under tempfile.gettempdir() (never hard-coded /tmp, never inside a repo)."""
    root = Path(tempfile.gettempdir() if tempdir is None else tempdir)
    return root / f'{PENDING_DIR_PREFIX}{user_tag()}'


def validate_pending_dir(folder, st=None):
    """None when `folder` is safe to use, else a short reason string (ADR-0060)."""
    if st is None:
        st = os.lstat(folder)
    if stat.S_ISLNK(st.st_mode):
        return 'is a symlink'
    if not stat.S_ISDIR(st.st_mode):
        return 'is not a directory'
    uid = current_uid()
    if uid is not None:
        if st.st_uid != uid:
            return f'owned by uid {st.st_uid}, expected {uid}'
        mode = stat.S_IMODE(st.st_mode)
        if mode != 0o700:
            return f'mode {mode:04o}, expected 0700'
    return None


def ensure_pending_dir(tempdir=None):
    """Create the pending folder (mode 0700 on POSIX) if missing, validate it, and return its Path."""
    folder = pending_dir(tempdir)
    created = False
    try:
        st = os.lstat(folder)
    except FileNotFoundError:
        try:
            os.mkdir(folder, 0o700)
            created = True
        except FileExistsError:
            pass
        st = os.lstat(folder)
    if created and current_uid() is not None and stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode):
        if stat.S_IMODE(st.st_mode) != 0o700:
            os.chmod(folder, 0o700)
            st = os.lstat(folder)
    problem = validate_pending_dir(folder, st)
    if problem:
        raise PermissionError(f'pending folder {folder} refused: {problem}')
    return folder


def park(kind, payload, *, day=None, tempdir=None):
    """Park one raw-input JSON file in the pending folder with a unique idempotency ID; returns its Path."""
    if kind not in PENDING_KINDS:
        raise ValueError(f'unsupported pending kind: {kind!r}')
    folder = ensure_pending_dir(tempdir)
    row_id = f'{time.time_ns()}-{os.getpid()}-{secrets.token_hex(6)}'
    envelope = {'kind': kind, 'id': row_id, 'payload': payload}
    if day is not None:
        envelope['date'] = day.isoformat() if isinstance(day, date) else str(day)
    raw = (json.dumps(envelope, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')
    tmp = folder / f'.{row_id}.tmp'
    target = folder / f'{row_id}.json'
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(raw)
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return target


def list_json_files(folder):
    """Sorted list of `.json` entries in `folder` (no stat following symlinks)."""
    with os.scandir(folder) as entries:
        return sorted((Path(entry.path) for entry in entries if entry.name.endswith('.json')), key=lambda p: p.name)


def fast_exit(tempdir=None, stderr=None):
    """True when `drain` can exit 0 immediately before importing heavy modules: missing, empty, or refused folder."""
    err = sys.stderr if stderr is None else stderr
    folder = pending_dir(tempdir)
    try:
        st = os.lstat(folder)
    except FileNotFoundError:
        return True
    problem = validate_pending_dir(folder, st)
    if problem:
        print(f'anomaly: pending folder {folder} refused: {problem}', file=err)
        return True
    try:
        return not list_json_files(folder)
    except OSError:
        return True


def read_parked_bytes(path):
    """Read raw bytes of a regular, non-symlinked parked file; refuses symlinks and non-regular files."""
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        raise ValueError('is a symlink')
    if not stat.S_ISREG(st.st_mode):
        raise ValueError('is not a regular file')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, 'rb') as f:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (st.st_dev, st.st_ino):
            raise ValueError('changed while opening')
        return f.read()


def validate_worklog_payload(payload, row_id, privacy, records, worklog):
    """Re-validate a parked worklog payload with the same schema and identifier checks as `worklog add`."""
    if not isinstance(payload, dict):
        raise records.RecordError('worklog payload must be an object')
    unknown = sorted(set(payload) - WORKLOG_KEYS)
    if unknown:
        raise records.RecordError(f'worklog payload has unknown keys: {", ".join(unknown)}')
    for key in ('feature', 'stage', 'session'):
        privacy.check_identifier('worklog', key, payload.get(key))
    worklog.check_ticket(payload.get('stage'), payload.get('ticket'))
    worklog.check_mode(payload.get('stage'), payload.get('mode'))
    record = records.work_unit_record(
        payload.get('feature'), payload.get('stage'), payload.get('session'), payload.get('date'),
        started=payload.get('started'), ended=payload.get('ended'), doc_bytes=payload.get('doc_bytes'),
        ticket=payload.get('ticket'), mode=payload.get('mode'),
    )
    record['parked_id'] = row_id
    return record


def drain(home, *, tempdir=None, today=None, stderr=None):
    """Drain valid parked rows into `home` under `file_lock` without calling `git commit`.

    Returns {'drained': int, 'skipped': int, 'refused': int}. Exits early without heavy imports
    or taking `file_lock` when the pending folder is missing, refused, or empty.
    """
    err = sys.stderr if stderr is None else stderr
    counts = {'drained': 0, 'skipped': 0, 'refused': 0}
    folder = pending_dir(tempdir)
    try:
        st = os.lstat(folder)
    except FileNotFoundError:
        return counts
    problem = validate_pending_dir(folder, st)
    if problem:
        print(f'anomaly: pending folder {folder} refused: {problem}', file=err)
        return counts
    try:
        candidates = list_json_files(folder)
    except OSError as error:
        print(f'anomaly: pending folder {folder} refused: {error}', file=err)
        return counts
    if not candidates:
        return counts

    from . import constants, files, observe, privacy, records, worklog

    today = date.today() if today is None else today
    lock_path = Path(home) / constants.PENDING_LOCK_FILE
    with files.file_lock(lock_path, constants.PENDING_LOCK_WAIT_SECONDS, constants.PENDING_LOCK_STALE_SECONDS) as held:
        if not held:
            return counts
        seen_worklog_ids = None
        for path in candidates:
            try:
                raw = read_parked_bytes(path)
                data = json.loads(raw.decode('utf-8'))
                if not isinstance(data, dict):
                    raise ValueError('envelope must be a JSON object')
                kind = data.get('kind')
                if kind not in PENDING_KINDS:
                    raise ValueError(f'unsupported kind {kind!r}')
                allowed_keys = WORKLOG_ENVELOPE_KEYS if kind == 'worklog' else OBSERVE_ENVELOPE_KEYS
                unknown = sorted(set(data) - allowed_keys)
                if unknown:
                    raise ValueError(f'envelope has unknown keys: {", ".join(unknown)}')
                row_id = data.get('id')
                if not isinstance(row_id, str) or not SAFE_ID.fullmatch(row_id) or row_id != path.stem:
                    raise ValueError('id must match the file stem')
                payload = data.get('payload')
                if kind == 'worklog':
                    record = validate_worklog_payload(payload, row_id, privacy, records, worklog)
                    if seen_worklog_ids is None:
                        seen_worklog_ids = {r.get('parked_id') for r in records.load_work_units(home) if r.get('parked_id')}
                    if row_id in seen_worklog_ids:
                        path.unlink()
                        counts['skipped'] += 1
                        continue
                    records.append_work_unit(home, record)
                    seen_worklog_ids.add(row_id)
                    path.unlink()
                    counts['drained'] += 1
                else:
                    day_text = data.get('date')
                    if day_text is not None:
                        if not records.is_date(day_text):
                            raise records.RecordError(f'invalid observe date {day_text!r}')
                        batch_date = date.fromisoformat(day_text)
                    else:
                        batch_date = today
                    batch = observe.parse_batch(payload, batch_date)
                    observe.apply_batch(home, batch, batch_date, commit=False)
                    path.unlink()
                    counts['drained'] += 1
            except FileNotFoundError:
                continue
            except (records.RecordError, ValueError, TypeError, UnicodeDecodeError, OSError) as error:
                print(f'anomaly: pending file {path.name} refused: {error}', file=err)
                counts['refused'] += 1
    return counts


# ---------- the drain subcommand ----------

def register(commands, common):
    command = commands.add_parser('drain', parents=[common],
                                  help='drain parked sandbox writes into home (for hooks)')
    command.set_defaults(handler=run_drain, quiet=True)


def run_drain(args, environ):
    from . import paths
    home = paths.resolve_home(args.home, environ)
    drain(home, today=args.today)
    return 0
