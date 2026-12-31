"""Run programs: a run under a wall-time limit, the kill of its process tree and a program's `--version` call."""
import os
import signal
import subprocess
import sys

from .files import RecordError

TASKKILL_GONE = 128                  # taskkill's exit code when the process is already gone


class TreeKillError(RecordError):
    """A process tree that kill_tree could not kill: its command did start, and may still be running."""


def kill_tree(process):
    """Kill the process and every process it started: `taskkill /F /T` on Windows, its process group elsewhere
    (run_limited starts it in a new session). A plain kill ends only a `claude.cmd` wrapper, and the claude
    process under it outlives the wall-time limit. A failed `taskkill`, or one of these calls refused by the system,
    raises TreeKillError naming the pid; a process or process group already gone (TASKKILL_GONE, ProcessLookupError)
    is not an error."""
    try:
        if sys.platform == 'win32':
            done = subprocess.run(['taskkill', '/F', '/T', '/PID', str(process.pid)], capture_output=True, text=True,
                                  encoding='utf-8', errors='replace')
            if done.returncode not in (0, TASKKILL_GONE):
                raise TreeKillError(f'taskkill could not kill the process tree of pid {process.pid} (exit code '
                                    f'{done.returncode}): {(done.stderr or done.stdout).strip()}')
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError as error:
        raise TreeKillError(f'could not kill the process tree of pid {process.pid}: {error}') from None


def run_limited(command, folder, timeout, env=None, text=None):
    """(completed process, whether the wall-time limit `timeout` (seconds; None: no limit) ended it) of `command` in
    `folder`, started in a new session elsewhere than Windows, with `text` on standard input (None: an empty input,
    so it never reads the operator's terminal). At the limit its process tree is killed (kill_tree) and the output
    it left is collected; when the tree kill fails, the process itself is killed before the error. An OSError of the
    start is raised."""
    process = subprocess.Popen(command, cwd=folder, env=env,
                               stdin=subprocess.DEVNULL if text is None else subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8',
                               errors='replace', start_new_session=sys.platform != 'win32')
    with process:
        try:
            stdout, stderr = process.communicate(text, timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            try:
                kill_tree(process)
            except RecordError:
                process.kill()   # else Popen's exit waits for a process the tree kill left running
                raise
            stdout, stderr = process.communicate()
            timed_out = True
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr), timed_out


def version_call(program, timeout):
    """The completed process of `<program> --version`, run with an empty input under a wall-time limit of `timeout`
    seconds. Every error is raised to the caller."""
    return subprocess.run([program, '--version'], capture_output=True, text=True, encoding='utf-8', errors='replace',
                          stdin=subprocess.DEVNULL, timeout=timeout)
