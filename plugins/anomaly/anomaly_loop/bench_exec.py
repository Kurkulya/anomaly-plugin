"""What the headless bench runs share: the scratch repository and its commits, the cost and the minutes of a run,
the mean of the values known, the run record file, the removal of a scratch folder and the cap factor. `bench`,
bench_replay, bench_run and bench_skill use it."""
import glob
import json
import os
import shutil
import stat
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

from . import files, gitrepo, metrics
from .constants import EVAL_SCRATCH_PREFIXES

# An A/B run's cap: this times the spike's dollars, or its minutes of wall time. A `bench run`'s default cap: this
# times the dollars, or the minutes, of the first uncapped priced run of its set, agent and model in the history.
REPLAY_CAP_FACTOR = 2
SCRATCH_CONFIG = ('user.name=anomaly bench', 'user.email=bench@example.invalid',
                  'commit.gpgsign=false')   # the scratch commit's config; make_scratch adds an empty hooks folder
SCRATCH_MESSAGE = 'chore: start'     # the message of the scratch repository's one commit
SCRATCH_BRANCH = 'main'              # the scratch repository's branch, whatever git's default branch is


def make_scratch(replay):
    """A new repository on SCRATCH_BRANCH in a new temporary folder whose one commit is a `git archive` of the
    start commit, made with SCRATCH_CONFIG and `core.hooksPath` at a new empty temporary folder, so neither a hook
    of the user's git configuration nor one in the new repository's own hooks folder runs on it."""
    scratch = Path(tempfile.mkdtemp(prefix=dict(EVAL_SCRATCH_PREFIXES)['bench replay']))
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / 'start.tar'
        gitrepo.run(replay.source, 'archive', '--format=tar', f'--output={archive}', replay.start)
        with tarfile.open(archive) as tar:
            tar.extractall(scratch, filter='data')
    gitrepo.run(scratch, 'init', '-q', '-b', SCRATCH_BRANCH)
    scratch_commit(scratch, SCRATCH_MESSAGE)
    return scratch


def scratch_commit(repo, message):
    """Commit everything in the scratch repository `repo` with SCRATCH_CONFIG and `core.hooksPath` at a new empty
    temporary folder, so no hook runs."""
    gitrepo.run(repo, 'add', '--all', '--force')
    with tempfile.TemporaryDirectory(prefix='anomaly-replay-hooks-') as hooks:
        gitrepo.run(repo, 'commit', '-q', '-m', message, config=(*SCRATCH_CONFIG, f'core.hooksPath={hooks}'))


def session_row(session, projects, ticket_key):
    """The row measure computes for this session's transcripts (`<projects>/<project>/<session>.jsonl`
    and its subagent files), or None when no transcript of it is there or measure gives no row for it."""
    if not isinstance(session, str) or not session or Path(session).name != session:
        return None
    for main in sorted(projects.glob(f'*/{glob.escape(session)}.jsonl')):
        row, _ = metrics.summarize_session(session, main.parent.name, main, metrics.subagent_files(main), ticket_key)
        return row
    return None


def session_cost(session, projects, ticket_key):
    """The `cost_usd` of the session_row of this session, or None when there is none."""
    row = session_row(session, projects, ticket_key)
    return row['cost_usd'] if row else None


def session_dollars(session, projects, ticket_key):
    """The `total` of `session_cost`, or None when that is None."""
    cost = session_cost(session, projects, ticket_key)
    return cost['total'] if cost else None


def write_record(path, record):
    files.write_text(path, json.dumps(record, indent=2) + '\n')


def whole_run_minutes(record):
    """The minutes from the run record's `start` to its `end`, or None when either is missing."""
    if record['start'] is None or record['end'] is None:
        return None
    span = datetime.fromisoformat(record['end']) - datetime.fromisoformat(record['start'])
    return span.total_seconds() / 60


def known_mean(values):
    """The mean of the values that are not None, or None when every one is."""
    known = [value for value in values if value is not None]
    return sum(known) / len(known) if known else None


def remove_tree(folder):
    """Delete `folder`; a read-only file (git's object files on Windows) is made writable and removed again."""
    def writable(function, path, error):
        os.chmod(path, stat.S_IWRITE)
        function(path)
    shutil.rmtree(folder, onexc=writable)
