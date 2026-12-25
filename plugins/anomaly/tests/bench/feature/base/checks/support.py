"""Run the ferry command in-process for the checks."""
import contextlib
import io

from ferry import cli


def run(*argv):
    """The exit code, standard output and standard error of one command."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()
