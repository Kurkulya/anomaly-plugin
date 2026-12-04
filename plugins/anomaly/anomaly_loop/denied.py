"""The route of a denied home write (D-17): a write the sandbox or the file mode refuses prints one line with the
exact command, for a person to run in their own terminal, and the command exits 0 having written nothing more.
Any other OSError keeps the `anomaly: <message>` line and exit 2 (cli.main)."""
import errno
import shlex
from pathlib import Path

DENIED_ERRNOS = (errno.EPERM, errno.EACCES, errno.EROFS)   # 1, 13, 30: Linux sandbox writes fail with EROFS, which PermissionError does not cover
ENTRY = Path(__file__).resolve().parent.parent / 'scripts' / 'anomaly.py'
PREFIX = 'run in your own terminal: '


def is_denied(error):
    return isinstance(error, OSError) and error.errno in DENIED_ERRNOS


def line(argv):
    """The line for the command `argv` (the arguments after the program), shell-quoted so it can be pasted:
    `python3 <path of scripts/anomaly.py> <arguments>`."""
    return PREFIX + shlex.join(['python3', str(ENTRY), *argv])


def routed(handler):
    """`handler` (args, environ -> exit code) with a denied write answered by the line and exit 0; args.argv is
    the command line cli.main parsed. Any other error goes on to cli.main."""
    def run(args, environ):
        try:
            return handler(args, environ)
        except OSError as error:
            if not is_denied(error):
                raise
            print(line(args.argv))
            return 0
    return run
