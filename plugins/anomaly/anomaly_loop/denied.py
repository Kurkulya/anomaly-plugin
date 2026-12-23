"""The route of a denied home write (D-17): a write the sandbox or the file mode refuses prints one line with the
exact command, for a person to run in their own terminal, and the command exits 0 having written nothing more. A calm
command (saved_later, ADR-0076) prints a `saved later: <kind> <record>` line instead, which backfill rebuilds; exit 0.
Any other OSError, and every OSError on native Windows (no sandbox there), keeps the `anomaly: <message>` line and exit 2.
A blocked MR tool (`mr put`, `ready`, `show`) prints the same line (pasted_text) but exits 6, not 0; see mr.handed_over."""
import errno
import os
import shlex
import sys
from pathlib import Path

from . import files, preflight

DENIED_ERRNOS = (errno.EPERM, errno.EACCES, errno.EROFS)   # 1, 13, 30: Linux sandbox writes fail with EROFS, which PermissionError does not cover
ENTRY = Path(__file__).resolve().parent.parent / 'scripts' / 'anomaly.py'
PREFIX = 'run in your own terminal: '
SAVED_LATER = 'saved later: '
SAVED_WORK_UNIT = 'work unit'   # the kinds of saved-later line: the writers pass them, backfill reads them
SAVED_LENS_TALLY = 'lens tally'
SAVED_LENS_SUM = 'lens sum'
SAVED_OBSERVE_BATCH = 'observe batch'


def is_denied(error):
    return isinstance(error, OSError) and error.errno in DENIED_ERRNOS


def is_native_windows():
    return sys.platform == 'win32'


def is_sandbox_denied(error):
    return not is_native_windows() and is_denied(error)


def saved_later(error, kind, records):
    """Answer the denied record write `error` of a calm command: print one `saved later: <kind> <record JSON>` line
    per record of `records` (the records the command built and checked; none of them was written) and return, so the
    command exits 0. A record that is a str (a session id, a file path) is printed as it is, not JSON-quoted. An
    error that is not a sandbox denial is raised again, and so is one for a str record that holds a newline (it
    would break the one-line shape)."""
    if not is_sandbox_denied(error) or any(isinstance(record, str) and '\n' in record for record in records):
        raise error
    for record in records:
        print(f'{SAVED_LATER}{kind} {record if isinstance(record, str) else files.dump(record)}')


def require_writable(targets):
    """Probe the folder of every path in `targets` (preflight.writable, the owner of the write probe) before a
    command writes the first one; a denied folder raises the EACCES that `routed` answers with the terminal line, so a
    command that writes several files writes none of them. A probe error that is not a denial (not errno 1, 13 or 30)
    keeps its own errno (strict); a denied probe, or a probe answer of False, raises EACCES naming the target. A
    target that already exists must also be writable itself (os.access)."""
    for target in targets:
        try:
            probed = preflight.writable(Path(target).parent, strict=True)
        except OSError as error:
            if is_denied(error):
                raise PermissionError(errno.EACCES, 'not writable', str(target)) from error
            raise
        if not probed or (Path(target).exists() and not os.access(target, os.W_OK)):
            raise PermissionError(errno.EACCES, 'not writable', str(target))


def pasteable(argv):
    """True when no argument holds a character that is not printable, other than a newline: such a character (ESC,
    a carriage return, a tab) could hide part of the line a person pastes; an ASCII ' or \\ in an
    argument, in the current folder, in the interpreter path or in the path of scripts/anomaly.py is also refused
    (not safe in fish)."""
    return all(char.isprintable() and char not in "'\\" or char == '\n' for argument in [sys.executable, str(ENTRY), *argv, os.getcwd()] for char in argument)


def line(argv):
    """The line for the command `argv` (the arguments after the program), shell-quoted so it can be pasted:
    `cd <quoted current folder> && <this interpreter> <path of scripts/anomaly.py> <arguments>`, quoted by
    shlex. It repeats argv as given: a
    `--body -` value that was read from stdin and an unfilled `--home` placeholder are printed as they were
    passed."""
    return PREFIX + f'cd {shlex.quote(os.getcwd())} && ' + shlex.join([sys.executable, str(ENTRY), *argv])


def pasted_text(argv):
    """What to print so a person runs `argv` in their own terminal: the line, followed for a line that spans several
    lines (an argument with a newline) by `note: the command above spans <n> lines; paste all of them`. None on
    native Windows, for a command that is not safe to paste, and when the current folder no longer exists."""
    if is_native_windows():
        return None
    try:
        if not pasteable(argv):
            return None
        pasted = line(argv)
    except OSError:   # the current folder was deleted: os.getcwd() fails
        return None
    if '\n' in pasted:
        pasted += f'\nnote: the command above spans {pasted.count(chr(10)) + 1} lines; paste all of them'
    return pasted


def routed(handler):
    """`handler` (args, environ -> exit code) with a denied write answered by the line and exit 0; args.argv is
    the command line cli.main parsed. Any other error goes on to cli.main; so does a denied write on native Windows
    (`is_sandbox_denied` is false there): it is not routed, and neither is one whose current folder no longer exists.
    pasted_text owns what is printed."""
    def run(args, environ):
        try:
            return handler(args, environ)
        except OSError as error:
            if not is_sandbox_denied(error):
                raise
            pasted = pasted_text(args.argv)
            if not pasted:
                raise
            print(pasted)
            return 0
    return run
