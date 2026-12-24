"""The skill eval cases: read a case folder, find the files a run added or changed, score the final answer and
those files against the case's checks, take the mean of an arm, and run `bench skill`.

`bench skill` runs a case through the host's headless runner once with the plugin and once without it, in that
order, each run in its own scratch repository with its own empty anomaly home and data folder, all deleted after
it. It prints the dollars of each run and keeps the whole call under `--max-total-usd`; it does not score the runs.

A case folder holds `case.json`, `repo/`, the scratch repository a run starts from, and `samples/`, which the
loader does not read. `case.json` is
`{"skill": <name>, "prompt": <text>, "checks": [{"name": <text>, "pattern": <regex>, "where": <place>}, ...]}`,
the place being one of BENCH_SKILL_WHERE. A pattern is searched without regard to case and over several lines,
in the answer and in each changed file by itself. Of a new file the whole text is searched, of a file that was
there before only the lines the run added or changed. The score of a run is the percent of its checks that
pass."""
import json
import math
import os
import re
import shutil
import stat
import sys
import tempfile
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import files, flags, gitrepo, paths, ports, profile
from .bench import SCRATCH_BRANCH, SCRATCH_MESSAGE, known_mean, run_limited, scratch_commit, session_cost
from .bench_run import BENCH_FOLDER, remove_tree
from .constants import (BENCH_MAX_RUNS, BENCH_SKILL_MAX_FILE_BYTES, BENCH_SKILL_MAX_FILES, BENCH_SKILL_MIN_CHECKS,
                        BENCH_SKILL_WHERE)
from .files import RecordError

CASE_FILE = 'case.json'
CASE_REPO = 'repo'
CASES_FOLDER = 'skill'                       # in BENCH_FOLDER: one folder per case
SETTING_SOURCES = 'project'                  # neither arm loads the user's settings, plugins or CLAUDE.md
ANSWER, FILES, BOTH = BENCH_SKILL_WHERE
PATTERN_FLAGS = re.IGNORECASE | re.MULTILINE | re.DOTALL


@dataclass(frozen=True)
class Check:
    name: str
    pattern: str
    where: str


@dataclass(frozen=True)
class Case:
    name: str
    skill: str
    prompt: str
    repo: Path
    checks: tuple


@dataclass(frozen=True)
class Entry:
    """One path of a snapshot."""
    data: bytes | None      # None: not read (over the size limit, a link, not a plain file, not readable)
    mark: tuple | None = None   # without data, what tells a change: size and time, a link's target, or `unlisted`


@dataclass(frozen=True)
class Changes:
    texts: dict     # relative path with forward slashes -> the text the checks search, in path order
    skipped: int    # changed files, links and unlisted folders whose text is not in `texts`


@dataclass(frozen=True)
class Score:
    passed: dict    # check name -> whether it passed
    score: float    # the percent of the checks that passed


def text_field(source, where, data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise RecordError(f'{source}: {where}{key} is missing, blank or not text')
    return value


def parse_check(source, number, raw):
    where = f'checks[{number}]: '
    if not isinstance(raw, dict):
        raise RecordError(f'{source}: {where}a check is an object')
    check = Check(*(text_field(source, where, raw, key) for key in ('name', 'pattern', 'where')))
    if check.where not in BENCH_SKILL_WHERE:
        raise RecordError(f'{source}: {where}where is one of {", ".join(BENCH_SKILL_WHERE)}, not {check.where!r}')
    try:
        re.compile(check.pattern, PATTERN_FLAGS)
    except (re.error, ValueError, OverflowError, RecursionError) as error:   # ValueError: flags that do not fit
        raise RecordError(f'{source}: {where}the pattern {check.pattern!r} does not compile ({error})') from None
    return check


def load_case(folder):
    """The Case in `folder`, named after the folder; a case file that is missing or does not fit raises
    RecordError."""
    folder = Path(folder)
    source = folder / CASE_FILE
    try:
        data = json.loads(files.read_input(source))
    except OSError as error:
        raise RecordError(f'{source}: cannot be read ({error.strerror})') from None
    except RecordError:
        raise
    except (ValueError, RecursionError) as error:
        raise RecordError(f'{source}: not JSON ({error})') from None
    if not isinstance(data, dict):
        raise RecordError(f'{source}: a case is a JSON object')
    skill, prompt = (text_field(source, '', data, key) for key in ('skill', 'prompt'))
    checks = data.get('checks')
    if not isinstance(checks, list):
        raise RecordError(f'{source}: checks is missing or not a list')
    if len(checks) < BENCH_SKILL_MIN_CHECKS:
        raise RecordError(f'{source}: checks has {len(checks)}, at least {BENCH_SKILL_MIN_CHECKS} are needed')
    checks = tuple(parse_check(source, number, raw) for number, raw in enumerate(checks))
    names = [check.name for check in checks]
    repeated = next((name for name in names if names.count(name) > 1), None)
    if repeated is not None:   # the results of a run are keyed by the check name
        raise RecordError(f'{source}: the check name {repeated!r} is used twice')
    if not (folder / CASE_REPO).is_dir():
        raise RecordError(f'{source}: the case folder has no {CASE_REPO}/ folder beside this file')
    return Case(folder.name, skill, prompt, folder / CASE_REPO, checks)


def read_entry(path):
    """The Entry of one file or link; a file over the size limit is not read."""
    try:
        if files.is_link(path):
            return Entry(None, ('link', os.readlink(path)))
        found = os.lstat(path)
    except OSError:
        return Entry(None)
    mark = (found.st_size, found.st_mtime_ns)
    if not stat.S_ISREG(found.st_mode) or found.st_size > BENCH_SKILL_MAX_FILE_BYTES:
        return Entry(None, mark)
    try:
        with open(path, 'rb') as f:
            data = f.read(BENCH_SKILL_MAX_FILE_BYTES + 1)   # it may have grown since the size was read
    except OSError:
        return Entry(None, mark)
    return Entry(data) if len(data) <= BENCH_SKILL_MAX_FILE_BYTES else Entry(None, mark)


def list_paths(root):
    """The paths of the scratch repository `root`, without its `.git/`, none of them opened: relative path with
    forward slashes -> path. A link is listed by itself and is not followed. A folder that cannot be listed is
    listed as its path plus `/` -> None."""
    root = Path(root)
    listed = {}

    def unlisted(error):
        listed[Path(error.filename).relative_to(root).as_posix() + '/'] = None

    for folder, folders, names in os.walk(root, onerror=unlisted):
        folder = Path(folder)
        if folder == root and '.git' in folders:
            folders.remove('.git')
        links = [name for name in folders if files.is_link(folder / name)]
        folders[:] = [name for name in folders if name not in links]   # os.walk would follow a junction
        for path in (folder / name for name in names + links):
            listed[path.relative_to(root).as_posix()] = path
    return listed


def listed_entry(path):
    """The Entry of one value of list_paths."""
    return Entry(None, ('unlisted',)) if path is None else read_entry(path)


def take_snapshot(root):
    """The scratch repository `root` as it is now: relative path -> Entry, over every path of list_paths."""
    return {relative: listed_entry(path) for relative, path in list_paths(root).items()}


def decoded(data):
    return data.decode('utf-8-sig', errors='replace')


def added_lines(before, after):
    """The lines of the text `after` that `before` does not hold as often, without their line endings."""
    held = Counter(before.splitlines())
    added = []
    for line in after.splitlines():
        if held[line]:
            held[line] -= 1
        else:
            added.append(line)
    return '\n'.join(added)


def changed_files(before, root):
    """The Changes of the scratch repository `root` since the snapshot `before`. A deleted file is neither added
    nor changed. A change is skipped and counted when its bytes are not read now (see Entry), when its bytes
    before the run are not known, or past BENCH_SKILL_MAX_FILES. Once that many texts are held, a path that
    `before` does not hold is counted without being opened."""
    texts, skipped = {}, 0
    for relative, path in sorted(list_paths(root).items()):
        old = before.get(relative)
        if old is None and len(texts) == BENCH_SKILL_MAX_FILES:
            skipped += 1
            continue
        entry = listed_entry(path)
        if old == entry:
            continue
        was_hidden = any(f'{parent.as_posix()}/' in before for parent in PurePosixPath(relative).parents)
        unknown_before = was_hidden or (old is not None and old.data is None)
        if entry.data is None or unknown_before or len(texts) == BENCH_SKILL_MAX_FILES:
            skipped += 1
        elif old is not None:
            texts[relative] = added_lines(decoded(old.data), decoded(entry.data))
        else:
            texts[relative] = decoded(entry.data)
    return Changes(texts, skipped)


def score_run(case, answer, changes):
    """The Score of one run: its final answer and its Changes against the checks of the case."""
    passed = {}
    for check in case.checks:
        pattern = re.compile(check.pattern, PATTERN_FLAGS)
        in_answer = check.where in (ANSWER, BOTH) and pattern.search(answer) is not None
        in_files = check.where in (FILES, BOTH) and any(pattern.search(text) for text in changes.texts.values())
        passed[check.name] = in_answer or in_files
    return Score(passed, 100 * sum(passed.values()) / len(passed))


def arm_score(scores):
    """The mean of the run scores that are not None (a run without a score is None), or None when every one is."""
    return known_mean(scores)


def case_names(folder):
    """The names of the case folders in `folder`, sorted; none when it is missing."""
    return sorted(path.name for path in folder.iterdir() if path.is_dir()) if folder.is_dir() else []


def job_plan(cases, runs, plugin):
    """The runs of one call, in order: (case, run number, plugin folder or None), the with-arm first in each pair."""
    return [(case, number, snapshot) for case in cases for number in range(1, runs + 1)
            for snapshot in (plugin, None)]


def run_once(case, *, runner, snapshot, model, budget, timeout):
    """Run `case` once in a new scratch repository with a new empty anomaly home and data folder, all deleted
    afterwards, also when the run fails; returns the session id the run was given."""
    session = str(uuid.uuid4())
    holder = Path(tempfile.mkdtemp(prefix='anomaly-bench-skill-'))
    try:
        repo, home, data = holder / 'repo', holder / 'home', holder / 'data'
        shutil.copytree(case.repo, repo)
        home.mkdir()
        data.mkdir()
        gitrepo.run(repo, 'init', '-q', '-b', SCRATCH_BRANCH)
        scratch_commit(repo, SCRATCH_MESSAGE)
        runner.run(scratch=repo, snapshot=snapshot, home=home, data=data, prompt=case.prompt, model=model,
                   max_budget_usd=str(budget), timeout=timeout, run_limited=run_limited,
                   setting_sources=SETTING_SOURCES, session_id=session)
    finally:
        remove_tree(holder)
    return session


def run_dollars(session, projects, ticket_key):
    """The dollars of the run with `session`, or None when unknown: no transcript of it, or a call with no price."""
    cost = session_cost(session, projects, ticket_key)
    return None if cost is None or cost['unpriced_calls_by_model'] else cost['total']


def run_jobs(jobs, *, total_usd, projects, ticket_key, **options):
    """Run the jobs of job_plan in order and print one line for each; `options` go to run_once. Each run may spend
    at most what is left of `total_usd`. The call stops, says why and returns 1 when nothing is left before a run,
    or when the cost of a run is unknown; else 0."""
    left = total_usd
    for started, (case, number, snapshot) in enumerate(jobs):
        if left <= 0:
            return stop('the money limit is used up', len(jobs) - started)
        session = run_once(case, snapshot=snapshot, budget=left, **options)
        dollars = run_dollars(session, projects, ticket_key)
        arm = 'without' if snapshot is None else 'with'
        cost = 'cost unknown' if dollars is None else f'${dollars:.2f}'
        print(f'{case.name} run {number} {arm}: {cost}')
        if dollars is None:
            return stop('the cost of a run is unknown', len(jobs) - started - 1)
        left = round(left - dollars, 6)   # the recorded cost has 6 decimals; a float residue would start a run
    return 0


def stop(reason, not_started):
    print(f'stopped: {reason}; {flags.plural(not_started, "run")} not started', file=sys.stderr)
    return 1


def run_command(args, environ):
    if args.all and args.case:
        raise RecordError(f'bench skill: --all and the case {args.case} together; choose one')
    folder = paths.DEFAULT_PLUGIN_ROOT.joinpath(*BENCH_FOLDER, CASES_FOLDER)
    names = case_names(folder)
    if not (args.case or args.all and names):
        for line in names or [f'no cases in {folder}']:
            print(line)
        return 0
    if args.case and args.case not in names:
        raise RecordError(f'bench skill: unknown case {args.case}; the cases are: {", ".join(names) or "none"}')
    if not 1 <= args.runs <= BENCH_MAX_RUNS:
        raise RecordError(f'bench skill: --runs takes 1 to {BENCH_MAX_RUNS} runs, not {args.runs}')
    plugin = Path(args.plugin).resolve() if args.plugin else paths.DEFAULT_PLUGIN_ROOT
    if not plugin.is_dir():
        raise RecordError(f'bench skill: no plugin folder {plugin}')
    if args.max_total_usd is None:
        raise RecordError('bench skill: a run needs --max-total-usd')
    for flag, value in (('--max-total-usd', args.max_total_usd), ('--max-minutes', args.max_minutes)):
        if not (math.isfinite(value) and value > 0):   # inf is no limit at all, and nan is no number
            raise RecordError(f'bench skill: {flag} must be a finite number above 0, not {value:g}')
    resolution = ports.checked(ports.resolve(paths.resolve_home(args.home, environ), host=args.host, environ=environ))
    if resolution.host.replay is None:
        raise RecordError(f'bench skill: no headless runner for host {resolution.host_name}')
    cases = [load_case(folder / name) for name in ([args.case] if args.case else names)]
    return run_jobs(job_plan(cases, args.runs, plugin), total_usd=args.max_total_usd,
                    projects=paths.resolve_projects(None, environ),
                    ticket_key=profile.ticket_key_pattern(profile.load_profile(resolution.home)),
                    runner=resolution.host.replay, model=args.model, timeout=args.max_minutes * 60)
