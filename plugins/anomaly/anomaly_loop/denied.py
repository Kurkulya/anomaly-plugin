"""The route of a denied home write (D-17): a write the sandbox or the file mode refuses prints one line with the
exact command, for a person to run in their own terminal, and the command exits 0 having written nothing more.
On POSIX the line starts with `cd <quoted current folder> && `. Any other OSError, and every OSError on native Windows
(no sandbox there), keeps the `anomaly: <message>` line and exit 2 (cli.main)."""
import errno
import os
import shlex
import subprocess
import sys
from pathlib import Path

from . import preflight

DENIED_ERRNOS = (errno.EPERM, errno.EACCES, errno.EROFS)   # 1, 13, 30: Linux sandbox writes fail with EROFS, which PermissionError does not cover
ENTRY = Path(__file__).resolve().parent.parent / 'scripts' / 'anomaly.py'
PREFIX = 'run in your own terminal: '
POWERSHELL_QUOTES = "'‘’‚‛"


def is_denied(error):
    return isinstance(error, OSError) and error.errno in DENIED_ERRNOS


def is_sandbox_denied(error):
    return sys.platform != 'win32' and is_denied(error)


def require_writable(targets):
    """Probe the folder of every path in `targets` (preflight.writable, the owner of the write probe) before a
    command writes the first one; a denied folder raises the EACCES that `routed` answers with the terminal line, so a
    command that writes several files writes none of them. A target that already exists must also be writable
    itself (os.access)."""
    for target in targets:
        if not preflight.writable(Path(target).parent) or (Path(target).exists() and not os.access(target, os.W_OK)):
            raise PermissionError(errno.EACCES, 'not writable', str(target))


def pasteable(argv):
    """True when no argument holds a character that is not printable, other than a newline or a tab: such a
    character (ESC, a carriage return) could hide part of the line a person pastes; on POSIX an ASCII ' or \\ in an
    argument, in the current folder, in the interpreter path or in the path of scripts/anomaly.py is also refused
    (not safe in fish). On Windows only letters,
    digits, a space and - _ . : / \\ = + are allowed: list2cmdline does not make any other character safe for cmd
    or PowerShell (a newline, & | < > ^ % ; " ` $ ' @ { } ( ) , and more)."""
    if os.name == 'nt':
        return all(char.isalnum() or char in ' -_.:/\\=+' for argument in argv for char in argument)
    return all(char.isprintable() and char not in "'\\" or char in '\n\t' for argument in [sys.executable, str(ENTRY), *argv, os.getcwd()] for char in argument)


def powershell_quote(text):
    """`text` as a PowerShell single-quoted string: nothing inside is expanded. PowerShell reads `'` and the
    typographic U+2018, U+2019, U+201A and U+201B as single quotes, so each of them is doubled."""
    return "'" + ''.join(char * 2 if char in POWERSHELL_QUOTES else char for char in text) + "'"


def line(argv):
    """The line for the command `argv` (the arguments after the program), shell-quoted so it can be pasted:
    `<this interpreter> <path of scripts/anomaly.py> <arguments>`, quoted for the shell of this OS. On Windows it is
    a PowerShell call, `& '<interpreter>' '<script>' <arguments>`: the two paths are always in single quotes, a `'`
    inside doubled (so a space, `(`, `~`, `$` or a backtick in them is safe) and only the arguments follow the C-runtime argv rules of
    subprocess.list2cmdline, which `pasteable` backs by refusing the characters cmd and PowerShell read as syntax;
    POSIX rules elsewhere. It repeats argv as given: a `--body -` value that was read from stdin and an
    unfilled `--home` placeholder are printed as they were passed."""
    if os.name == 'nt':
        return PREFIX + f'& {powershell_quote(sys.executable)} {powershell_quote(str(ENTRY))}' + ''.join(' ' + subprocess.list2cmdline([part]) for part in argv)
    return PREFIX + f'cd {shlex.quote(os.getcwd())} && ' + shlex.join([sys.executable, str(ENTRY), *argv])


def routed(handler):
    """`handler` (args, environ -> exit code) with a denied write answered by the line and exit 0; args.argv is
    the command line cli.main parsed. Any other error goes on to cli.main."""
    def run(args, environ):
        try:
            return handler(args, environ)
        except OSError as error:
            if not is_sandbox_denied(error) or not pasteable(args.argv):
                raise
            print(line(args.argv))
            return 0
    return run
