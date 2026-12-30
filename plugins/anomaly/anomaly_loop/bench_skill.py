"""`bench skill` over the skill eval cases: run them, take the mean of an arm and print the report. Reading a case
folder, finding the files a run added or changed and scoring the final answer and those files against the case's
checks are in bench_case; the parts that the `vs last` line shares with `bench run` are in bench_history.

`bench skill` runs a case, or with `--all` every case, through the host's headless runner `--runs` times, each time
once with the plugin and once without it, in that order. With no case and no `--all` it only prints the case names.
Each run has its own scratch repository with its own empty anomaly home and data folder, all deleted after it (one
that cannot be deleted is only named). It keeps the whole call under `--max-total-usd`, prints the dollars of each
run and scores each run that ended well; a failed run has no score. The call stops and says why on standard error
when the money limit is used up before a run, or when the cost of a run is unknown.

After the runs it prints both arm scores and the plugin delta of each case, with in how many with-arm runs the skill
started, and a `no score` line with the reason for each run with no score. A case with no run gets `not started`.
Each case with a run also gets a `vs last` line: which checks were lost and gained against the latest earlier
complete call of the same case files, or `none` with the reason. Then come the mean delta, the cost and the models.
Each call writes one JSON result file into the data folder, again after each finished run, and prints its path once,
also when a run raises. It also appends one row for each recorded run to BENCH_SKILL_RUNS_FILE in the anomaly home,
the history the `vs last` lines read. A call that prints its report exits 2 when a history row could not be written,
else 1 when it stopped or a run has no score, else 0."""
import math
import shutil
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import eval_spend, files, flags, gitrepo, paths, ports, profile, records, scans
from .bench_case import CASES_FOLDER, Changes, changed_files, load_case, score_run, take_snapshot
from .bench_exec import (SCRATCH_BRANCH, SCRATCH_MESSAGE, known_mean, remove_tree, scratch_commit, session_cost,
                         session_row, whole_run_minutes, write_record)
from .bench_history import base_words, call_time, clean_calls, held_names, lost_and_gained
from .bench_run import BENCH_FOLDER, folder_sha, plugin_state
from .bench_score import percent
from .constants import BENCH_MAX_RUNS, BENCH_SKILL_RUNS_FILE, EVAL_SCRATCH_PREFIXES
from .files import RecordError
from .programs import TreeKillError, run_limited

PLUGIN_PREFIX = 'anomaly:'                   # before a skill name, as a Skill tool call may name a skill of the plugin
RESULT_FOLDER = 'bench-skill'                # in the data folder: one result file for each call
RECORD_FIELDS = ('case', 'run', 'arm', 'score', 'checks', 'usd', 'minutes', 'end_reason', 'skipped', 'session',
                 'skill_started')            # of a RunResult
SETTING_SOURCES = 'project'                  # neither arm loads the user's settings, plugins or CLAUDE.md


@dataclass(frozen=True)
class Outcome:
    """What one run leaves to report, taken before its folders are deleted."""
    session: str
    end_reason: str             # `ok`, or why the run failed
    answer: str
    changes: Changes
    minutes: float | None
    error: TreeKillError | None = None   # stops the call, after the run is recorded
    billed: object = None       # the `total_cost_usd` of claude's answer, unchecked


@dataclass(frozen=True)
class RunResult:
    case: str
    run: int
    arm: str                    # `with` or `without` the plugin
    score: float | None         # None: the run failed
    checks: dict | None         # check name -> whether it passed; None: the run failed
    usd: float | None           # None: unknown
    minutes: float | None
    end_reason: str
    skipped: int                # see Changes
    model_ids: tuple
    skill_started: bool | None  # None: a without-arm run, or no transcript to tell by
    session: str                # the session id the run was given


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


def end_reason(run):
    """Why a run of the host's runner ended, `ok` when it ended well. A run that hit a limit has that limit as its
    reason, whatever its exit code and answer say. An answer with no `result` text is an error answer."""
    if run['timed_out']:
        return 'time limit'
    if run['capped']:
        return 'money limit'
    if run['exit_code']:
        return f'exit code {run["exit_code"]}'
    answer = run['answer']
    return 'error answer' if answer.get('is_error') or not isinstance(answer.get('result'), str) else 'ok'


def run_once(case, *, runner, snapshot, model, budget, timeout, on_call):
    """Run `case` once in a new scratch repository with a new empty anomaly home and data folder, all deleted
    afterwards, also when the run fails; returns its Outcome, with the session id the run was given. A folder that
    cannot be deleted is only named on standard error. A run whose process tree cannot be killed at the time limit
    has an Outcome with that error and no answer or changes. `on_call` gets the session id just before the runner
    is called."""
    session = str(uuid.uuid4())
    holder = Path(tempfile.mkdtemp(prefix=dict(EVAL_SCRATCH_PREFIXES)['bench skill']))
    try:
        repo, home, data = holder / 'repo', holder / 'home', holder / 'data'
        shutil.copytree(case.repo, repo)
        home.mkdir()
        data.mkdir()
        gitrepo.run(repo, 'init', '-q', '-b', SCRATCH_BRANCH)
        scratch_commit(repo, SCRATCH_MESSAGE)
        before = take_snapshot(repo)
        on_call(session)
        try:
            run = runner.run(scratch=repo, snapshot=snapshot, home=home, data=data, prompt=case.prompt, model=model,
                             max_budget_usd=str(budget), timeout=timeout, run_limited=run_limited,
                             setting_sources=SETTING_SOURCES, session_id=session)
        except TreeKillError as error:
            return Outcome(session, 'time limit', '', Changes({}, 0), None, error)
        return Outcome(session, end_reason(run), run['result_text'], changed_files(before, repo),
                       whole_run_minutes(run), billed=run['answer'].get('total_cost_usd'))
    finally:
        try:
            remove_tree(holder)
        except OSError as error:   # a locked file must not cost a paid run its record, nor hide another error
            print(f'bench skill: cannot delete the scratch folder {holder}: {error}', file=sys.stderr)


def run_dollars(cost, billed):
    """The dollars of a run: the larger of the total of its session_cost `cost` and `billed`, the `total_cost_usd`
    of claude's answer, when that is a number. None when unknown: no transcript of the run, or a call with no
    price."""
    if cost is None or cost['unpriced_calls_by_model']:
        return None
    billed = records.number(billed)
    return cost['total'] if billed is None else max(cost['total'], billed)


def run_models(cost):
    """The exact model ids of a run with the session_cost `cost`, priced or not; none when it is None."""
    return () if cost is None else tuple({*cost['by_model'], *cost['unpriced_calls_by_model']})


def skill_started(skill, session, projects, ticket_key):
    """Whether a Skill tool call in the transcripts of `session` names `skill`, bare or with PLUGIN_PREFIX, or
    None when there is no transcript to tell by."""
    row = session_row(session, projects, ticket_key)
    if row is None:
        return None
    return any(name in row['skills_invoked'] for name in (skill, PLUGIN_PREFIX + skill))


def run_job(case, number, snapshot, *, projects, ticket_key, **options):
    """(RunResult, Outcome.error) of one job of job_plan; `options` go to run_once. When an error or interrupt
    comes after the runner was called, the session id is printed on standard error."""
    called = []   # the session id, once the runner is called
    try:
        outcome = run_once(case, snapshot=snapshot, on_call=called.append, **options)
        cost = session_cost(outcome.session, projects, ticket_key)
        score = score_run(case, outcome.answer, outcome.changes) if outcome.end_reason == 'ok' else None
        started = None if snapshot is None else skill_started(case.skill, outcome.session, projects, ticket_key)
        result = RunResult(case.name, number, 'without' if snapshot is None else 'with',
                           None if score is None else score.score, None if score is None else score.passed,
                           run_dollars(cost, outcome.billed), outcome.minutes, outcome.end_reason,
                           outcome.changes.skipped, run_models(cost), started, outcome.session)
    except BaseException:
        if called:
            print(f'bench skill: the run of session {called[0]} may have started and is in no result file',
                  file=sys.stderr)
        raise
    return result, outcome.error


def run_jobs(jobs, results, *, total_usd, keep, **options):
    """Run the jobs of job_plan in order, add the RunResult of each to `results`, hand them all to `keep` and print
    its dollars; `options` go to run_job. Each run may spend at most what is left of `total_usd`. The call stops,
    says why and returns 1 when nothing is left before a run, or when the cost of a run is unknown; else 0. The
    error of a run (Outcome.error) is raised once the run is kept."""
    left = total_usd
    for started, (case, number, snapshot) in enumerate(jobs):
        if left <= 0:
            return stop('the money limit is used up', len(jobs) - started)
        result, error = run_job(case, number, snapshot, budget=left, **options)
        results.append(result)
        keep(results)
        cost = 'cost unknown' if result.usd is None else f'${result.usd:.2f}'
        print(f'{case.name} run {number} {result.arm}: {cost}')
        if error is not None:
            raise error
        if result.usd is None:
            return stop('the cost of a run is unknown', len(jobs) - started - 1)
        left = round(left - result.usd, 6)   # rounded: a float residue would start a run
    return 0


def stop(reason, not_started):
    print(f'stopped: {reason}; {flags.plural(not_started, "run")} not started', file=sys.stderr)
    return 1


def shown_arm(results):
    """One arm of a case line: its score, then the score of every run of it, `-` for a failed one."""
    if not results:
        return 'n/a (none)'
    mean = arm_score([result.score for result in results])
    each = ', '.join('-' if result.score is None else str(percent(result.score)) for result in results)
    return f'{"n/a" if mean is None else f"{percent(mean)}%"} ({each})'


def plugin_delta(with_arm, without_arm):
    """The with-arm score minus the without-arm score, or None when an arm has no scored run."""
    scores = [arm_score([result.score for result in arm]) for arm in (with_arm, without_arm)]
    return None if None in scores else scores[0] - scores[1]


def signed(delta):
    return 'n/a' if delta is None else f'{percent(delta):+d}'


def case_lines(name, with_arm, without_arm):
    """The line of one case, then one line for each of its runs with no score."""
    if not (with_arm or without_arm):
        return [f'{name}: not started']
    starts = [result.skill_started for result in with_arm]
    unknown = starts.count(None)
    line = (f'{name}: with {shown_arm(with_arm)} | without {shown_arm(without_arm)} '
            f'| plugin delta {signed(plugin_delta(with_arm, without_arm))} '
            f'| skill started {starts.count(True)} of {len(starts)}' + (f' ({unknown} unknown)' if unknown else ''))
    failed = [f'{name}: run {result.run} {result.arm}: no score ({result.end_reason})'
              for result in (*with_arm, *without_arm) if result.score is None]
    return [line, *failed]


def model_ids(results):
    """The exact model ids of all the runs, sorted."""
    return sorted({model for result in results for model in result.model_ids})


def cost_line(results):
    """The dollars of the runs with a known cost, their mean, how many runs have none, and the models."""
    known = [result.usd for result in results if result.usd is not None]
    unknown = len(results) - len(known)
    mean = known_mean(known)
    total = f'${sum(known):.2f} total'
    per_run = f'{"n/a" if mean is None else f"${mean:.2f}"} per run'
    models = f'models: {", ".join(model_ids(results)) or "unknown"}'
    if not unknown:
        return f'cost: {total}, {per_run}; {models}'
    return f'cost: at least {total}, {per_run} with a known cost; {flags.plural(unknown, "run")} with unknown cost; {models}'


def complete_row(row, case_sha, names):
    """True when the history row `row` has each field a compare reads, with its type, and a score. A row of the
    case hash `case_sha` also has exactly the checks `names`."""
    checks, ids = row.get('checks'), row.get('model_ids', False)
    return (type(row.get('run')) is int and row.get('arm') in ('with', 'without')
            and records.number(row.get('score')) is not None
            and isinstance(row.get('case_sha'), str) and isinstance(row.get('model'), str)
            and isinstance(row.get('sha', False), str | None)
            and isinstance(checks, dict) and all(isinstance(passed, bool) for passed in checks.values())
            and (row['case_sha'] != case_sha or set(checks) == names)
            and (ids is None or isinstance(ids, list) and all(isinstance(model, str) for model in ids)))


def complete_call(rows, case_sha, names):
    """True when the history rows of one call of one case are its planned runs, both arms, each a complete_row."""
    runs = rows[0].get('runs')
    if type(runs) is not int or len(rows) != 2 * runs:
        return False
    if not all(complete_row(row, case_sha, names) and (row.get('runs'), row['case_sha']) == (runs, rows[0]['case_sha'])
               for row in rows):
        return False
    return {(row['run'], row['arm']) for row in rows} == {(number, arm) for number in range(1, runs + 1)
                                                          for arm in ('with', 'without')}


def vs_last_line(case, results, *, runs, history, case_sha, model, now):
    """The `vs last` line of `case`: the with-arm checks of its `results` of this call against its base in `history`,
    the latest complete call (complete_call) of the case before `now` with the same case hash."""
    name = f'{case.name}: vs last'
    if len(results) < 2 * runs or any(result.score is None for result in results):
        return f'{name}: none (a run has no score; no compare)'
    names = [check.name for check in case.checks]
    calls = {call: rows for call, rows in clean_calls(row for row in history if row.get('case') == case.name).items()
             if call_time(call) < now and complete_call(rows, case_sha, set(names))}
    if not calls:
        return f'{name}: none (first row for {case.name})'
    same = [call for call, rows in calls.items() if rows[0]['case_sha'] == case_sha]
    if not same:
        return f'{name}: none (case changed since {max(calls, key=call_time)[:10]}; no compare)'
    call = max(same, key=call_time)
    base_arm = [row['checks'] for row in calls[call] if row['arm'] == 'with']
    this_arm = [result.checks for result in results if result.arm == 'with']
    old, new = (held_names(names, [{name for name, passed in checks.items() if passed is True} for checks in arm])
                for arm in (base_arm, this_arm))
    lost, gained = (', '.join(found) for found in lost_and_gained(old, new))
    return (f'{name} {base_words(call, calls[call], model_ids(results), model)}: lost {lost or "none"}, '
            f'gained {gained or "none"}')


def report_lines(cases, results, compare):
    """The report of one call: the lines of each case, after those of a case that started the line of
    `compare(case, its results)`, then the mean of the deltas there are, and the cost."""
    lines, deltas = [], []
    for case in cases:
        with_arm, without_arm = ([result for result in results if (result.case, result.arm) == (case.name, arm)]
                                 for arm in ('with', 'without'))
        lines += case_lines(case.name, with_arm, without_arm)
        if with_arm or without_arm:
            lines.append(compare(case, [*with_arm, *without_arm]))
        deltas.append(plugin_delta(with_arm, without_arm))
    counted = sum(delta is not None for delta in deltas)
    lines.append(f'mean plugin delta: {signed(known_mean(deltas))} ({counted} of {len(cases)} cases)')
    lines.append(cost_line(results))
    return lines


def write_results(path, about, results):
    """Write the result file of one call to `path`; `about` holds what the file says of the with-arm's plugin
    folder: `plugin` (its version), `sha` and `dirty` (see plugin_state)."""
    record = {**about, 'model_ids': model_ids(results),
              'runs': [{field: getattr(result, field) for field in RECORD_FIELDS} for result in results]}
    try:
        write_record(path, record)
    except OSError as error:
        raise RecordError(f'bench skill: cannot write the result file {path}: {error}') from None


def keep_results(path, about, results):
    """write_results where the call goes on, or another error is on its way out: a failed write is only said, and
    False returned."""
    try:
        write_results(path, about, results)
    except RecordError as error:
        print(error, file=sys.stderr)
        return False
    return True


def append_history(path, row):
    """Add `row` to the history file `path`; a failed write is only said, and False returned."""
    try:
        files.append_line(path, row)
    except OSError as error:
        print(f'bench skill: cannot write the history row to {path}: {error}', file=sys.stderr)
        return False
    return True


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
    if not (plugin / scans.MANIFEST).is_file():   # else both arms may run without the plugin
        raise RecordError(f'bench skill: no {scans.MANIFEST.as_posix()} in the plugin folder {plugin}')
    if args.max_total_usd is None:
        raise RecordError('bench skill: a run needs --max-total-usd')
    for flag, value in (('--max-total-usd', args.max_total_usd), ('--max-minutes', args.max_minutes)):
        if not (math.isfinite(value) and value > 0):   # inf is no limit at all, and nan is no number
            raise RecordError(f'bench skill: {flag} must be a finite number above 0, not {value:g}')
    resolution = ports.checked(ports.resolve(paths.resolve_home(args.home, environ), host=args.host, environ=environ))
    if resolution.host.replay is None:
        raise RecordError(f'bench skill: no headless runner for host {resolution.host_name}')
    cases = [load_case(folder / name) for name in ([args.case] if args.case else names)]
    data = paths.resolve_data(args.data, environ, resolution.home)
    path = data / RESULT_FOLDER / f'{args.now:%Y%m%d-%H%M%S}-{uuid.uuid4().hex}.json'
    sha, dirty = plugin_state(plugin)   # before any run: a git failure costs nothing
    about = {'plugin': scans.plugin_version(plugin), 'sha': sha, 'dirty': dirty}
    history_path = Path(resolution.home) / BENCH_SKILL_RUNS_FILE
    history = files.load_lines(history_path)   # before any run: an unreadable history costs nothing
    shared = {'call': args.now.isoformat(timespec='seconds'), 'host': resolution.host_name, 'model': args.model,
              'runs': args.runs, **about}
    of_case = {case.name: {'case_sha': folder_sha(folder / case.name), 'skill': case.skill} for case in cases}
    results, unwritten = [], []
    eval_spend.check_cap('bench skill', home=resolution.home, data=data, host_name=resolution.host_name,
                         now=args.now, over_cap=args.over_cap, environ=environ)

    def keep(results):
        keep_results(path, about, results)
        result = results[-1]
        row = {**shared, **of_case[result.case], **{field: getattr(result, field) for field in RECORD_FIELDS},
               'model_ids': model_ids([result])}
        if not append_history(history_path, row):
            unwritten.append(result)

    def compare(case, case_results):
        return vs_last_line(case, case_results, runs=args.runs, history=history,
                            case_sha=of_case[case.name]['case_sha'], model=args.model, now=args.now)

    try:
        stopped = run_jobs(job_plan(cases, args.runs, plugin), results, total_usd=args.max_total_usd,
                           projects=paths.resolve_projects(None, environ),
                           ticket_key=profile.ticket_key_pattern(profile.load_profile(resolution.home)),
                           runner=resolution.host.replay, model=args.model, timeout=args.max_minutes * 60,
                           keep=keep)
        for line in report_lines(cases, results, compare):
            print(line)
    except BaseException:
        if keep_results(path, about, results):
            print(f'result: {path}')
        raise
    write_results(path, about, results)
    print(f'result: {path}')
    if unwritten:
        return 2
    return 1 if stopped or any(result.score is None for result in results) else 0
