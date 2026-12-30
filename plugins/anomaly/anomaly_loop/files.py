"""Reading and writing loop files: JSON lines, atomic whole-file writes and a raw `append_text` (UTF-8, no line
ending translation); the one reader of a UTF-8 text input (a record file, a batch, an option's file or stdin); and
plain readers of a file that raise what the direct call raises, never RecordError."""
import errno
import json
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

LOCK_POLL_SECONDS = 0.05
DASH = '—'
CONTROL_CHARACTER = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]')   # C0, DEL and C1, but not tab, line feed or carriage return


class RecordError(ValueError):
    """A loop file or record that cannot be used as it is; the CLI prints it as `anomaly: ...`.
    Code outside this module uses it as records.RecordError."""


class HardLinkError(OSError):
    """append_text(single_link=True): the file has a second hard link, so the append would also change it there."""


def read_input(source, keep_bom=False):
    """The text of `source`: standard input for `-`, else the file at that path. Read as bytes and
    decoded as UTF-8 (a byte order mark is ignored unless `keep_bom`, which leaves it as the
    first character, for a caller that writes the text back), so the console code page never
    matters and no line ending is translated; bytes that are not UTF-8 raise RecordError naming the
    source. A missing file raises OSError."""
    stdin = source == '-'
    data = sys.stdin.buffer.read() if stdin else Path(source).read_bytes()
    try:
        return data.decode('utf-8' if keep_bom else 'utf-8-sig')
    except UnicodeDecodeError as error:
        name = 'standard input' if stdin else str(source)
        raise RecordError(f'{name}: not UTF-8 text (byte {error.start})') from None


def read_bytes(path):
    """The bytes of the file as they are, a byte order mark and line ends included. It raises the error of
    Path.read_bytes, never RecordError."""
    return Path(path).read_bytes()


def read_text(path, errors='strict'):
    """The text of the file, read as UTF-8: a byte order mark is kept as the first character and CRLF and CR
    become LF. `errors` is that of Path.read_text. It raises the error of Path.read_text (with 'strict',
    UnicodeDecodeError for bytes that are not UTF-8), never RecordError."""
    return Path(path).read_text(encoding='utf-8', errors=errors)


def open_text(path):
    """An open UTF-8 text handle for a caller that reads line by line and closes it with `with`: a byte order
    mark is kept, CRLF and CR become LF and a byte that is not UTF-8 is replaced. It raises the error of
    open, never RecordError."""
    return open(path, encoding='utf-8', errors='replace')


def write_text(path, text):
    """Replace the file with exactly this text, as UTF-8 with no line ending translation, in one
    step (temporary file, then rename). Missing parent folders are made."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_bytes(text.encode('utf-8'))
    os.replace(tmp, path)


def write_text_own_temporary(path, text):
    """write_text through a temporary file that only this run uses, so two runs at the same time never mix their
    bytes. A failed write or rename removes that file, when it can, and raises."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'{path.name}.{os.getpid()}-{os.urandom(8).hex()}.tmp')
    try:
        tmp.write_bytes(text.encode('utf-8'))
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def write_lines(path, lines):
    """Replace the file with these lines, each ending in LF, in one step."""
    write_text(path, ''.join(line + '\n' for line in lines))


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))


def load_lines(path):
    """JSON objects of a JSON-lines file; a missing file is empty and other non-blank lines are
    skipped. A file that is not UTF-8 raises RecordError naming it."""
    items = []
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                try:
                    item = json.loads(line)
                except ValueError:
                    item = None
                if isinstance(item, dict):
                    items.append(item)
    except UnicodeDecodeError:
        raise RecordError(f'{path}: not UTF-8 text') from None
    except OSError:
        pass
    return items


def append_line(path, obj):
    """Add one JSON object as the last line; earlier lines are never rewritten."""
    append_lines(path, [obj])


def append_lines(path, objs):
    """Add each JSON object as a line at the end, in order, in one write; earlier lines are never rewritten."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a', encoding='utf-8', newline='\n') as f:
        f.write(''.join(dump(obj) + '\n' for obj in objs))


def append_text(path, text, *, no_follow=False, single_link=False):
    """Add this text at the end of the file, as UTF-8 with no line ending translation; earlier bytes are
    never rewritten. The file and its missing parent folders are made. With no_follow, a path that is a
    symlink is not opened (OSError, errno ELOOP) where the platform has os.O_NOFOLLOW. With single_link
    (no_follow implied), an existing path is opened without O_CREAT and a missing one is made with O_EXCL, so
    a symlink never makes its target; before the write the opened handle must be the file the path names
    (same device and inode, else OSError errno ELOOP) and have one link (else HardLinkError)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if single_link:
        flags = os.O_WRONLY | os.O_APPEND | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
        fd = os.open(path, flags if os.path.lexists(path) else flags | os.O_CREAT | os.O_EXCL, 0o666)
        with os.fdopen(fd, 'ab') as f:
            opened, named = os.fstat(fd), os.lstat(path)
            if (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
                raise OSError(errno.ELOOP, 'the opened file is not the one the path names', str(path))
            if opened.st_nlink > 1:
                raise HardLinkError(errno.EMLINK, 'the file has a second hard link', str(path))
            f.write(text.encode('utf-8'))
        return
    if no_follow and hasattr(os, 'O_NOFOLLOW'):
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o666)
        with os.fdopen(fd, 'ab') as f:
            f.write(text.encode('utf-8'))
        return
    with open(path, 'ab') as f:
        f.write(text.encode('utf-8'))


def check_single_link(path, command):
    """Refuse a file that is a symlink or has a second hard link: `command` would read or write a file that may
    lie outside the folder. The error names the file as `<command>: <name> is a symlink, refused: <path>`."""
    path = Path(path)
    if path.is_symlink():
        raise RecordError(f'{command}: {path.name} is a symlink, refused: {path}')
    if path.is_file() and os.lstat(path).st_nlink > 1:
        raise RecordError(f'{command}: {path.name} is a hard link, refused: {path}')


def append_single_link(path, text, command):
    """append_text(single_link=True) with its refusals as the errors of check_single_link: a link made since the
    check is refused too."""
    path = Path(path)
    try:
        append_text(path, text, single_link=True)
    except HardLinkError:
        raise RecordError(f'{command}: {path.name} is a hard link, refused: {path}') from None
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.EMLINK):
            raise RecordError(f'{command}: {path.name} is a symlink, refused: {path}') from None
        raise


@contextmanager
def file_lock(path, wait, stale):
    """Hold the lock file `path` for the block: yields True when this run made it (`O_CREAT|O_EXCL`, with a
    token of this run written into it), False when another run still held it after `wait` seconds (that
    lock is left in place). A lock whose age (now minus the lock path's own modification time, by lstat, so
    a symlink is aged by the link) is over `stale` seconds is removed each time one is found. After the
    first such removal of a call the lock is made again at once, even when `wait` is over; after a later
    one the run goes on as for a held lock: it waits one poll before the next try, or gives up when `wait`
    is over. A PermissionError while no lock file exists is tried once more after a short pause and then
    raised (a folder that cannot be written); with a lock file in place, where Windows also
    raises it for a file being deleted, it counts as a held lock. The lock is removed when the block ends,
    normally or by an exception, if it still holds this run's token; if it cannot be read or removed it is
    left for the stale rule. Missing parent folders are made."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    token = f'{os.getpid()}-{os.urandom(8).hex()}'
    deadline = time.monotonic() + wait
    held = retried = took_over = False
    while not held:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
        except (FileExistsError, PermissionError) as error:
            if isinstance(error, PermissionError) and not path.exists():
                if retried:
                    raise
                retried = True
                time.sleep(LOCK_POLL_SECONDS)
                continue
            retried = removed = False
            try:
                if time.time() - path.lstat().st_mtime > stale:
                    path.unlink()
                    removed = True
            except (FileNotFoundError, PermissionError):
                pass
            if removed and not took_over:
                took_over = True
                continue
            if time.monotonic() >= deadline:
                break
            time.sleep(LOCK_POLL_SECONDS)
        else:
            try:
                try:
                    os.write(fd, token.encode('utf-8'))
                finally:
                    os.close(fd)
            except BaseException:
                try:
                    path.unlink()
                except OSError:
                    pass
                raise
            held = True
    try:
        yield held
    finally:
        if held:
            try:
                if path.read_text(encoding='utf-8') == token:
                    path.unlink()
            except (OSError, ValueError):
                pass


def write_text_single_link(path, text, command):
    """write_text for a file that must stay a single plain file: the temporary file is made new (a leftover or
    planted one is unlinked first, a symlink as the link itself, and it is made with O_EXCL and O_NOFOLLOW where
    the platform has it), and `path` is checked again with check_single_link just before the rename, so a link
    made since the caller's check is refused. Nothing is written to `path` on a refusal."""
    path = Path(path)
    tmp = path.with_name(path.name + '.tmp')
    try:
        tmp.unlink()
    except FileNotFoundError:
        pass
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    try:
        fd = os.open(tmp, flags, 0o666)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise RecordError(f'{command}: {tmp.name} is a symlink, refused: {tmp}') from None
        if error.errno == errno.EEXIST:
            raise RecordError(f'{command}: {tmp.name} is a symlink or was made since, refused: {tmp}') from None
        raise
    with os.fdopen(fd, 'wb') as f:
        f.write(text.encode('utf-8'))
    try:
        check_single_link(path, command)
    except RecordError:
        tmp.unlink()
        raise
    os.replace(tmp, path)


def is_link(path):
    """True for a symlink or a Windows junction, which os.path.islink alone does not report."""
    return os.path.islink(path) or os.path.isjunction(path)


def writable(folder, kind='folder', strict=False):
    """True when a file can be made in `folder` and removed again; a folder that does not exist is probed as its
    nearest existing parent. A probe file that cannot be removed is named in one line (its `kind` of folder and file
    name) so the person can delete it; the result stays False. An OSError of making the probe file is the answer
    False, or with `strict` it is raised again, so the caller sees its errno."""
    folder = Path(folder)
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    try:
        handle, name = tempfile.mkstemp(prefix='anomaly-probe-', dir=folder)
    except OSError:
        if strict:
            raise
        return False
    os.close(handle)
    try:
        os.unlink(name)
    except OSError:
        print(f'probe left behind: {kind} {Path(name).name} {DASH} delete it')
        return False
    return True


def printable(value):
    """Remote text with each control character other than tab, line feed and carriage return as `?`,
    so a registry or a page cannot send terminal escapes."""
    return CONTROL_CHARACTER.sub('?', value)
