"""mr_state: the files of a merge request of a work unit or an ad-hoc ticket, and the lines of its MR file.

`locate` gives the body file and the MR file of a target. A folder target must be a work unit folder (a folder in
`.anomaly/`, not `adhoc`).

The MR file holds the lines `MR: <link>`, `Reviewed: <sha>`, `Verified: <sha>`, `Ready: <sha> <branch>` and
`Merged: <sha> <branch>`, in this order. Only `write_state` writes it, for the commands of `mr`: `put` sets the first,
`reviewed` and `verified` set the next two (the ref is resolved to a full commit id through git), `ready` sets the
fourth to the full id of the current head and the current branch after the MR tool marks the MR ready, or at once with
no MR to mark ready, `cleanup` alone sets the last (the value of the `Ready:` line), and each leaves the other lines
as they were. `gate_sha` reads the sha of a gate line, `ready_of` the sha and branch of the `Ready:` line. A work unit
folder keeps the MR file as `<folder>/mr.md`; an ad-hoc ticket as the sibling `<ticket name>.mr.md` in
`.anomaly/adhoc/`, which holds only the `MR:` line: the gate lines of an ad-hoc ticket are its own `Reviewed:` and
`Verified:` lines (`ticket reviewed`, `ticket verified`).
"""
from pathlib import Path
from typing import NamedTuple

from . import files, gitrepo, ticket, ticket_lines, units
from .constants import TICKET_ADHOC_DIR
from .files import RecordError

BODY_FILE = 'mr-body.md'                 # in a work unit folder
ADHOC_SUFFIX = '.mr-body.md'             # after the name of an ad-hoc ticket, beside it
STATE_FILE = 'mr.md'                     # the MR link and the gate lines, in a work unit folder
ADHOC_STATE_SUFFIX = '.mr.md'            # after the name of an ad-hoc ticket, beside it
MR_LABEL, REVIEWED_LABEL, VERIFIED_LABEL, READY_LABEL = 'MR', 'Reviewed', 'Verified', 'Ready'
MERGED_LABEL = 'Merged'
READ_ONLY = 'Read-only file system'   # git's text for a write into the read-only `.git/worktrees` under the sandbox; libc text, so a non-English locale can miss it
STATE_LABELS = (MR_LABEL, REVIEWED_LABEL, VERIFIED_LABEL, READY_LABEL, MERGED_LABEL)   # the lines of the MR file, in file order


def current_branch(repo):
    """The name of the current branch, '' on a detached head."""
    return gitrepo.run(repo, 'branch', '--show-current').stdout.strip()


class Target(NamedTuple):
    """What an action works on: `unit` is True for a work unit folder, False for an ad-hoc ticket; `body` is the
    MR body file and `state` the MR file (mr.md) of that unit or ticket."""
    unit: bool
    body: Path
    state: Path


def locate(target):
    """The Target of a work unit folder or an ad-hoc ticket file (a file outside `.anomaly/adhoc/` is refused)."""
    target = Path(target)
    if target.is_dir():
        if units.unit_home(target) not in units.OWNER_HOME_DIRS or units.is_adhoc(target.resolve()):
            raise RecordError(f'{target}: not a work-unit folder (a folder in {" or ".join(units.OWNER_HOME_DIRS)}, '
                              f'not {TICKET_ADHOC_DIR.name})')
        return Target(True, target / BODY_FILE, target / STATE_FILE)
    if not target.is_file():
        raise RecordError(f'{target}: not a work-unit folder or a ticket file')
    if not units.is_adhoc(target.resolve().parent):
        raise RecordError(f'{target}: a ticket file must be an ad-hoc ticket (in {TICKET_ADHOC_DIR}); '
                          'give the work-unit folder for a unit')
    return Target(False, target.with_name(target.stem + ADHOC_SUFFIX), target.with_name(target.stem + ADHOC_STATE_SUFFIX))


def read_state(path):
    """{label: value} of the lines of the MR file that have a value; {} when the file is absent."""
    if not path.is_file():
        return {}
    lines = ticket_lines.split_lines(ticket.read_text(path, 'MR file'))
    return {label: value for label in STATE_LABELS if (value := ticket_lines.value_of(lines, label))}


def write_state(path, state):
    """The MR file: the lines of `state` in STATE_LABELS order."""
    files.write_text(path, ''.join(f'{label}: {state[label]}\n' for label in STATE_LABELS if label in state))


def ready_of(state):
    """(sha, branch) of the `Ready: <sha> <branch>` value in `state` (read_state), or None when it has no such
    line or the line names no branch."""
    sha, _, branch = state.get(READY_LABEL, '').partition(' ')
    return (sha, branch.strip()) if sha and branch.strip() else None


def gate_sha(state, label):
    """The sha of the `Reviewed:` or `Verified:` line in `state` (read_state), the first word of its value; None
    with no line."""
    value = state.get(label)
    return value.split()[0] if value else None


def has_ready_line(folder):
    """True when the folder's MR file has a `Ready:` line or cannot be read (RecordError)."""
    try:
        return ready_of(read_state(folder / STATE_FILE)) is not None
    except RecordError:
        return True
