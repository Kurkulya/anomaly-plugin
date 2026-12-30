"""`bench run <set>`: builds the scratch copy of a bench set the way a hand run does, starts the set's agent once
through the host's headless runner (ADR-0055: only a host with a `replay` plug has one), keeps the raw answer in
the data folder and prints the `bench score` lines for it. The set folders are the ones under `tests/bench/`; a
set's name is its folder with `/` written as `-`. The sets of HOLDOUT_SETS run by name only with `--holdout`.

Three layouts, found from the folder: `base/` and `change/` (two commits; the messages of `commits.md` when the
set has one), `checkout/` and `unit/` (the checkout committed, the unit copied to a folder outside it), and
`brief.md` with `SKILL.md` (rules mode, copied, no repository)."""
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from . import bench, bench_score, eval_spend, files, gitrepo, paths, profile, scans
from .constants import BENCH_MAX_RUNS, BENCH_RUNS_FILE, EVAL_SCRATCH_PREFIXES, RAISED_CAUSES
from .files import RecordError

BENCH_FOLDER = ('tests', 'bench')            # under the plugin folder the CLI itself runs from
SETS = {                                     # set name -> (folder under tests/bench, the agent that reviews it)
    'code': ('code', 'code'),
    'security': ('security', 'security'),
    'feature': ('feature', 'feature'),
    'feature-rules': ('feature/rules', 'feature'),
    'feature-cumulative': ('feature/cumulative', 'feature'),
    'docs': ('docs', 'docs'),
    'plan-spec': ('plan/spec', 'plan'),
    'plan-tickets': ('plan/tickets', 'plan'),
}
HOLDOUT_SETS = {                             # the same row shape, for the sets kept apart from SETS
    'holdout-code': ('holdout/code', 'code'),
    'holdout-security': ('holdout/security', 'security'),
}
FOLDER_MODES = {'plan/spec': 'spec', 'plan/tickets': 'tickets', 'feature/rules': 'rules',
                'feature/cumulative': 'cumulative', 'docs': 'docs'}   # every other folder is ticket mode
MODES = ('ticket', 'rules', 'cumulative', 'docs', 'spec', 'tickets')
AGENT_ROLES = {'code': 'review_code', 'feature': 'review_feature', 'security': 'review_security'}
DEFAULT_ROLE = 'review'                      # plan, docs and any other agent, a user's included
REPO_FOLDER = 'repo'                         # the scratch repository, inside the scratch folder
INPUTS_FOLDER = 'inputs'                     # beside the repository: the unit copy, or brief.md and SKILL.md
UNIT_FOLDER = 'unit'                         # the unit copy, in the input folder, outside the repository
MODE_NEEDS = {'spec': ('checkout/', 'unit/'), 'tickets': ('checkout/', 'unit/'),
              'rules': ('brief.md', 'SKILL.md'), 'ticket': ('base/', 'change/'),
              'cumulative': ('base/', 'change/'), 'docs': ('base/', 'change/')}   # what a set needs for a mode that reads more than the repository
RAW_FOLDER = 'bench-run'                     # in the data folder: the raw answer of each run
ANSWER_FILE = 'causes.json'                  # in BENCH_FOLDER: set name -> defect id -> its accepted causes
BASE_MESSAGE, CHANGE_MESSAGE = 'chore: base', 'chore: change'   # the commits of a set with no commits.md
COMMIT_BLOCK = re.compile(r'^```\n(.*?)\n```$', re.M | re.S)
SPEC_MODES = ('ticket', 'cumulative')        # the modes whose prompt names the spec and ticket files of the scratch repository
SPEC_FILE = re.compile(r'specs/[^/]+/spec\.md|tickets/[^/]+\.md')
AGENT_NAME = re.compile(r'[\w-]+')           # an agent name is one file name: `agents/<name>.md`
BASE_KEYS = ('set', 'agent', 'mode', 'fixture_sha', 'prompt_sha')   # equal in a call and in the base of its compare

COMMON = ('Main checkout: {scratch}\n'
          'Return every answer through your host hand-back tool if available, else as your final message.')
PROMPTS = {
    'ticket': ('Mode: ticket. Range: HEAD~1..HEAD, explicit. Tip: HEAD.\n' + COMMON + '\n'
               'Read files at the tip with git show. Word limit: 500 words.'),
    'cumulative': ('Mode: cumulative. Range: HEAD~1..HEAD, explicit. Tip: HEAD.\n' + COMMON + '\n'
                   'Read files at the tip with git show. Word limit: 500 words.'),
    'rules': ('Mode: rules.\nMode doc: {mode_doc}\nBrief:\n{brief}\nNew SKILL.md:\n{skill}\n'
              'Word limit: 500 words. The budget of each file is the one the brief sets.'),
    'docs': ('Mode: docs.\n' + COMMON + '\n'
             'Range: the whole history of this repository, every commit. adr folder: docs/adr. '
             'Word limit: 300 words.'),
    'spec': ('Mode: spec.\nMode doc: {mode_doc}\nWork-unit folder:\n{unit}\n' + COMMON + '\nWord limit: 500 words.'),
    'tickets': ('Mode: tickets.\nMode doc: {mode_doc}\nWork-unit folder:\n{unit}\n' + COMMON + '\nWord limit: 500 words.'),
}
MODE_DOCS = {'rules': 'rules-mode.md', 'spec': 'plan-spec.md', 'tickets': 'plan-tickets.md'}   # the file of `skills/review` each of these modes reads


def mode_of(folder):
    return FOLDER_MODES.get(folder, 'ticket')


def listed_sets():
    """Every set name in table order, a holdout set's with the flag it needs."""
    return [*SETS, *(f'{name} (needs --holdout)' for name in HOLDOUT_SETS)]


def load_answers(source, fixture):
    """Defect id -> its accepted causes, from ANSWER_FILE, when `source` is the defect list of a set of the plugin
    (SETS or HOLDOUT_SETS) that has an entry there; else None. An entry that does not fit `fixture` raises RecordError."""
    sets = paths.DEFAULT_PLUGIN_ROOT.joinpath(*BENCH_FOLDER)
    source = Path(source).resolve()
    name = next((name for name, (folder, _) in {**SETS, **HOLDOUT_SETS}.items()
                 if (sets / folder / 'defects.json').resolve() == source), None)
    if name is None:
        return None
    answer_file = sets / ANSWER_FILE
    text = files.read_input(answer_file)
    try:
        answers = json.loads(text)
    except ValueError as error:
        raise RecordError(f'{answer_file}: not JSON ({error})') from None
    if not isinstance(answers, dict):
        raise RecordError(f'{answer_file}: the answer list is a JSON object with one entry per set')
    entry = answers.get(name)
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise RecordError(f'{answer_file}: {name}: the entry of a set is a JSON object of defect ids')
    planted = [defect.id for defect in fixture.defects]
    for ident, causes in entry.items():
        if ident not in planted:
            raise RecordError(f'{answer_file}: {name}: the set has no defect {ident}')
        if not isinstance(causes, list) or not all(isinstance(cause, str) for cause in causes):
            raise RecordError(f'{answer_file}: {name}: defect {ident}: the causes are a list of cause names')
        unknown = next((cause for cause in causes if cause not in RAISED_CAUSES), None)
        if unknown is not None:
            raise RecordError(f'{answer_file}: {name}: defect {ident}: unknown cause {unknown}')
    unanswered = next((ident for ident in planted if not entry.get(ident)), None)
    if unanswered is not None:
        raise RecordError(f'{answer_file}: {name}: no answer for the planted defect {unanswered}')
    return entry


def commit_messages(folder):
    """(first message, second message): the two code blocks of `commits.md` when the set has one."""
    commits = folder / 'commits.md'
    if not commits.is_file():
        return BASE_MESSAGE, CHANGE_MESSAGE
    blocks = COMMIT_BLOCK.findall(files.read_text(commits))
    if len(blocks) != 2:
        raise RecordError(f'{commits}: expected 2 commit messages in code blocks, found {len(blocks)}')
    return blocks[0].strip(), blocks[1].strip()


def remove_tree(folder):
    """Delete `folder`; a read-only file (git's object files on Windows) is made writable and removed again."""
    def writable(function, path, error):
        os.chmod(path, stat.S_IWRITE)
        function(path)
    shutil.rmtree(folder, onexc=writable)


def build_scratch(folder, holder):
    """The scratch copy of the set `folder` in the new folder `holder`, and the files the prompt names beside it
    (the unit, or `brief.md` and `SKILL.md`) in `holder`'s input folder; returns the prompt fields (paths)."""
    repo = holder / REPO_FOLDER
    inputs = holder / INPUTS_FOLDER
    fields = {'scratch': repo}
    if (folder / 'base').is_dir() and (folder / 'change').is_dir():
        shutil.copytree(folder / 'base', repo)
        gitrepo.run(repo, 'init', '-q', '-b', bench.SCRATCH_BRANCH)
        first, second = commit_messages(folder)
        bench.scratch_commit(repo, first)
        shutil.copytree(folder / 'change', repo, dirs_exist_ok=True)
        bench.scratch_commit(repo, second)
    elif (folder / 'checkout').is_dir() and (folder / 'unit').is_dir():
        shutil.copytree(folder / 'checkout', repo)
        gitrepo.run(repo, 'init', '-q', '-b', bench.SCRATCH_BRANCH)
        bench.scratch_commit(repo, bench.SCRATCH_MESSAGE)
        shutil.copytree(folder / 'unit', inputs / UNIT_FOLDER)
        fields['unit'] = inputs / UNIT_FOLDER
    elif (folder / 'brief.md').is_file() and (folder / 'SKILL.md').is_file():
        repo.mkdir()
        inputs.mkdir()
        for name in ('brief.md', 'SKILL.md'):
            shutil.copy2(folder / name, inputs / name)
        fields.update(brief=inputs / 'brief.md', skill=inputs / 'SKILL.md')
    else:
        raise RecordError(f'{folder}: not a bench set (no base/ and change/, no checkout/ and unit/, '
                          'no brief.md and SKILL.md)')
    return fields


def spec_files(repo):
    """The `specs/*/spec.md` and `tickets/*.md` paths of the scratch repository at HEAD, sorted."""
    listed = gitrepo.run(repo, 'ls-tree', '-r', '--name-only', 'HEAD').stdout.splitlines()
    return sorted(path for path in listed if SPEC_FILE.fullmatch(path))


def text_sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def file_sha(path):
    """The sha256 of the bytes of the file `path`: the `agent_sha` of a row."""
    return hashlib.sha256(files.read_bytes(path)).hexdigest()


def prompt_sha(mode):
    """The `prompt_sha` of a row: the sha256 of the prompt template of `mode`."""
    return text_sha(PROMPTS[mode])


def has_set_layout(folder):
    """True when `folder` has one of the three set layouts `build_scratch` builds from."""
    return (((folder / 'base').is_dir() and (folder / 'change').is_dir())
            or ((folder / 'checkout').is_dir() and (folder / 'unit').is_dir())
            or ((folder / 'brief.md').is_file() and (folder / 'SKILL.md').is_file()))


def folder_sha(folder):
    """The sha256 of the whole set folder: its files by sorted relative path, each path and its bytes; a subfolder
    that is itself a set (holds its own defects.json and a set layout) is left out. The order compares the path
    text part by part without letter case, then the exact text, so it is the same on every system (`Path` order is
    not)."""
    nested = [found.parent for found in folder.rglob('defects.json')
              if found.parent != folder and has_set_layout(found.parent)]
    digest = hashlib.sha256()
    by_name = {path.relative_to(folder).as_posix(): path for path in folder.rglob('*')
               if path.is_file() and not any(parent in nested for parent in path.parents)}
    for name in sorted(by_name, key=lambda name: (name.lower().split('/'), name)):
        data = files.read_bytes(by_name[name])
        digest.update(f'{name}\0{len(data)}\0'.encode('utf-8') + data)
    return digest.hexdigest()


def plugin_state(plugin):
    """(git sha, dirty) of the plugin folder: sha None outside a git checkout (or with no commit), dirty True when
    the folder has uncommitted changes."""
    repo = gitrepo.find_repo(plugin)
    if repo is None:
        return None, False
    head = gitrepo.run(repo, 'rev-parse', 'HEAD', check=False)
    spec, = gitrepo.relative_specs(repo, [plugin])
    dirty = bool(gitrepo.run(repo, 'status', '--porcelain', '--', spec).stdout.strip())
    return (head.stdout.strip() if head.returncode == 0 else None), dirty


def role_value(value, models, agent):
    """`value`, or, with no `value`, the models role value of `agent` (AGENT_ROLES, else DEFAULT_ROLE)."""
    return value or models[AGENT_ROLES.get(agent, DEFAULT_ROLE)]


def model_words(value, models, agent):
    """(model word, effort word or None): `role_value` split at the spaces."""
    model, *effort = role_value(value, models, agent).split()
    return model, effort[0] if effort else None


def call_time(call):
    """The datetime (datetime.fromisoformat) of a call key, or None when it is missing, unreadable or has no
    timezone."""
    try:
        when = datetime.fromisoformat(call)
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo is not None else None


def clean_calls(rows):
    """call key -> its `rows`, for the calls with no capped or crashed row: only such a call is the base of a compare
    or the last row of an agent. A row with no call time (call_time) is skipped."""
    calls = {}
    for row in rows:
        if call_time(row.get('call')) is not None:
            calls.setdefault(row['call'], []).append(row)
    return {call: group for call, group in calls.items()
            if not any(past.get('capped') or past.get('crashed') for past in group)}


def last_rows(history):
    """agent -> the first row of its latest call, from the `history` rows: the call with the greatest call time
    across all sets, with no capped or crashed row of the same set and agent in the call; a row of a holdout run, a row
    with no `agent_sha` or no call time (call_time) and a row with an agent that is not an AGENT_NAME are skipped."""
    groups = {}
    for row in history:
        if not row.get('holdout') and isinstance(row.get('agent'), str) and AGENT_NAME.fullmatch(row['agent']):
            groups.setdefault((row.get('set'), row['agent']), []).append(row)
    latest = {}
    for group in groups.values():
        clean = clean_calls(group)
        for row in group:
            when = call_time(row.get('call'))
            if when is None or row['call'] not in clean or not row.get('agent_sha'):
                continue
            if row['agent'] not in latest or when > latest[row['agent']][0]:
                latest[row['agent']] = when, row
    return {agent: row for agent, (_, row) in latest.items()}


class JobPlan(NamedTuple):
    """What `job_plan` hands `run_set`: the resolved agent, folders, fixture, label, mode, model word, effort, caps,
    answer list and, with `--before`, the base call (base_call)."""
    plugin: Path
    agent: str
    agent_file: Path
    folder: Path
    fixture: object
    label: str
    mode: str
    model: str
    effort: str | None
    max_usd: float
    max_minutes: float
    answers: dict | None
    base: tuple | None


def job_plan(name, *, host, runner, plugin=None, home, models, mode=None, model=None, agent=None,
             max_usd=None, max_minutes=None, bench_dir=None, runs=1, fixture_dir=None, before=None):
    """Read-only: the refusals of one job in their order, then what the run needs: its label, agent, model word,
    effort, mode, folders, fixture and answer list, and its caps. A missing cap comes from the first uncapped priced row of the
    same set, agent and model, times REPLAY_CAP_FACTOR; with none, the job is refused.
    With `before`, the plugin folder from before a change, the job is refused unless the set is a holdout set,
    `before` has a file for the agent that differs from the one that would run, and the history has a base call
    (base_call) of that file."""
    if runner is None:
        raise RecordError(f'bench run: no headless runner for host {host}; run the set by hand (docs/reference.md)')
    sets = {**SETS, **HOLDOUT_SETS}
    if fixture_dir is None and name not in sets:
        raise RecordError(f'bench run: unknown set {name}; the sets are: {", ".join(listed_sets())}')
    if mode is not None and mode not in MODES:
        raise RecordError(f'bench run: unknown mode {mode}; the modes are: {", ".join(MODES)}')
    if not 1 <= runs <= BENCH_MAX_RUNS:
        raise RecordError(f'bench run takes 1 to {BENCH_MAX_RUNS} runs')
    set_folder, set_agent = ('', agent) if fixture_dir is not None else sets[name]
    agent = agent or set_agent
    if not AGENT_NAME.fullmatch(agent):
        raise RecordError(f'bench run: bad agent name {agent}')
    plugin = Path(plugin).resolve() if plugin else paths.DEFAULT_PLUGIN_ROOT
    agent_file = plugin / 'agents' / f'{agent}.md'
    if not agent_file.is_file():
        raise RecordError(f'bench run: no agent file {agent_file}')
    folder = (Path(fixture_dir) if fixture_dir is not None
              else Path(bench_dir or paths.DEFAULT_PLUGIN_ROOT.joinpath(*BENCH_FOLDER)) / set_folder)
    link = next((path for path in sorted(folder.rglob('*')) if path.is_symlink()), None)
    if link is not None:
        raise RecordError(f'bench run: {name} holds a symlink: {link.relative_to(folder).as_posix()}')
    fixture = bench_score.load_fixture(str(folder / 'defects.json'))
    answers = load_answers(folder / 'defects.json', fixture)
    label = fixture.name if fixture_dir is not None else name
    mode = mode or mode_of(set_folder)
    needs = MODE_NEEDS.get(mode)
    if needs and not all((folder / need).exists() for need in needs):
        raise RecordError(f'bench run: mode {mode} needs a set with {" and ".join(needs)}')
    value = role_value(model, models, agent)
    if len(value.split()) > 2:
        raise RecordError(f'bench run: model {value} has more than two words')
    model, effort = model_words(value, models, agent)
    base = None
    if before is not None:
        if not fixture.holdout:
            raise RecordError(f'bench run: --before needs a holdout set, and {label} is not one')
        old_file = Path(before) / 'agents' / f'{agent}.md'
        if not old_file.is_file():
            raise RecordError(f'bench run: --before: no agent file {old_file}')
        old_sha = file_sha(old_file)
        if old_sha == file_sha(agent_file):
            raise RecordError(f'bench run: --before: {old_file} is the same as {agent_file}')
        same = dict(zip(BASE_KEYS, (label, agent, mode, folder_sha(folder), prompt_sha(mode)), strict=True))
        base = base_call(files.load_lines(Path(home) / BENCH_RUNS_FILE), {**same, 'agent_sha': old_sha})
        if base is None:
            flag = '--holdout' if fixture_dir is None else '--fixture'
            raise RecordError(f'bench run: --before: no clean call of {label} with the agent file in {before}; '
                              f'run the same {flag} call with --plugin {before} and without --before first')
    if max_usd is None or max_minutes is None:
        past = next((row for row in files.load_lines(Path(home) / BENCH_RUNS_FILE)
                     if row.get('set') == label and row.get('agent') == agent and row.get('model') == model
                     and row.get('capped') is False and row.get('usd') is not None
                     and row.get('minutes') is not None), None)
        if past is not None:
            max_usd = bench.REPLAY_CAP_FACTOR * past['usd'] if max_usd is None else max_usd
            if max_minutes is None:
                max_minutes = bench.REPLAY_CAP_FACTOR * past['minutes']
    if max_usd is None or max_minutes is None:
        raise RecordError(f'bench run: a run of {label} needs --max-usd and --max-minutes')
    return JobPlan(plugin, agent, agent_file, folder, fixture, label, mode, model, effort, max_usd, max_minutes,
                   answers, base)


def held_names(names, held):
    """The `names`, in order, that are in at least half of `held`, one collection of held names per run (a tie
    counts)."""
    return [name for name in names if 2 * sum(name in run for run in held) >= len(held)]


def lost_and_gained(old, new):
    """(the items of `old` that are not in `new`, the items of `new` that are not in `old`), each in its order."""
    return [name for name in old if name not in new], [name for name in new if name not in old]


def call_ids(fixture, rows):
    """The planted ids, in defects.json order, found in at least half of `rows` (a tie counts)."""
    return held_names([defect.id for defect in fixture.defects], [row.get('found_ids') or [] for row in rows])


def changed_ids(fixture, base_rows, rows):
    """(lost ids, gained ids): the call_ids of `rows` against those of `base_rows`."""
    return lost_and_gained(call_ids(fixture, base_rows), call_ids(fixture, rows))


def row_ids(rows):
    """The exact model ids of all of `rows`, from their `model_ids` lists; a value that is not a list, and an item
    that is not text, give none."""
    return {model for row in rows if isinstance(row.get('model_ids'), list)
            for model in row['model_ids'] if isinstance(model, str)}


def base_words(call, base_rows, ids, model):
    """The words of a compare line that name its base call: the day, the sha of its first row and the brackets. With
    ids in both calls (`ids` are those of this one), the brackets name the base ids when the two sets differ and are
    left out when they are equal; else they name the base model word when it is not `model`."""
    row, base_ids = base_rows[0], row_ids(base_rows)
    if base_ids and ids:
        brackets = f' ({", ".join(sorted(base_ids))})' if base_ids != set(ids) else ''
    else:
        brackets = f' ({row["model"]})' if row.get('model') != model else ''
    return f'{call[:10]} {(row.get("sha") or "no-git")[:8]}{brackets}'


def verdict_words(lost):
    """The end of a compare line, by the count of `lost` ids."""
    return '' if len(lost) == 0 else ' (within noise)' if len(lost) == 1 else ' — regression'


def base_call(history, wanted):
    """(call key, rows) of the latest clean call (clean_calls) whose rows have the values of `wanted`, or None."""
    calls = clean_calls(past for past in history if all(past.get(key) == value for key, value in wanted.items()))
    if not calls:
        return None
    latest = max(calls, key=call_time)
    return latest, calls[latest]


def compare_with_before(fixture, base, stamp, rows):
    """The `vs before` line of the written `rows` of this call against `base` (base_call): counts, no defect ids."""
    call, base_rows = base
    lost, gained = changed_ids(fixture, base_rows, rows)
    return (f'vs before {base_words(call, base_rows, row_ids(rows), stamp["model"])}: lost {len(lost)}, '
            f'gained {len(gained)}{verdict_words(lost)}')


def looks_line(history, stamp):
    """The `holdout looks` line: how many calls in `history`, of any agent, have a scored row of a holdout run on the
    set and fixture of `stamp`, and the day of the first of them. A row with no call time (call_time) is skipped."""
    calls = {row['call'] for row in history
             if row.get('holdout') and row.get('set') == stamp['set']
             and row.get('fixture_sha') == stamp['fixture_sha'] and row.get('found_ids') is not None
             and call_time(row.get('call')) is not None}
    return f'holdout looks: {len(calls)} since {min(calls, key=call_time)[:10]}'


def compare_with_last(fixture, history, stamp, rows):
    """(the `vs last` line, the lost ids or None) of the written `rows` of this call against `history`: the base is
    that of base_call for the BASE_KEYS values of `stamp`."""
    base = base_call(history, {key: stamp[key] for key in BASE_KEYS})
    if base is None:
        uncapped = clean_calls(
            past for past in history if all(past.get(key) == stamp[key] for key in BASE_KEYS[:3]))
        if not uncapped:
            return f'vs last: none (first row for {stamp["set"]}, {stamp["agent"]})', None
        latest = max(uncapped, key=call_time)
        word = 'fixture' if uncapped[latest][0].get('fixture_sha') != stamp['fixture_sha'] else 'prompt'
        return f'vs last: none ({word} changed since {latest[:10]}; no compare)', None
    call, base_rows = base
    lost, gained = changed_ids(fixture, base_rows, rows)
    return (f'vs last {base_words(call, base_rows, row_ids(rows), stamp["model"])}: lost {" ".join(lost) or "none"}, '
            f'gained {" ".join(gained) or "none"}{verdict_words(lost)}'), lost


def check_run(run):
    """Raise RecordError for an uncapped `run` of the runner that failed: a non-zero exit code, or an answer that
    is an error; such a run is refused like an answer the scorer refuses."""
    if run['exit_code']:
        raise RecordError(f'claude exit code {run["exit_code"]}')
    if run['answer'].get('is_error'):
        raise RecordError('claude answered with an error')


def run_set(name, *, host, runner, plugin=None, data, home, models, mode=None, model=None, agent=None,
            max_usd=None, max_minutes=None, bench_dir=None, run_limited=None, runs=1, fixture_dir=None,
            call=None, refused=None, capped=None, environ=None, before=None):
    """Run the plugin set `name` `runs` times, append one row of each run to the home's `bench-runs.jsonl` and
    return the `bench score` lines of the median of the runs that scored (none for a call with no scored run), or
    one capped line when any run was capped. For a dev set, unless capped, the last returned line is the `vs last` line
    of `compare_with_last` (none when every run was refused); a capped call appends its capped line to `capped` (a list)
    and makes no compare. For a holdout set the score lines are totals only, every row has `holdout` True and `lost`
    None, and no `vs last` compare is made: in its place comes the line of `compare_with_before` against the base call
    of the `before` folder, or `vs before: none (no --before given)`, and then the last line is that of `looks_line`
    (both none for a capped call or when every run was refused).
    When a run raises, the rows of the runs that finished are still written, with `lost` None
    and `crashed` True, and the error is raised again; every other row has `crashed` False, and a call with a
    crashed row is never the base of a later compare.
    `call` is the start time the rows of one `bench run` call share (default: now). A run whose answer the scorer
    refuses writes no row; its line is added to `refused` (a list) and the next run goes on. With `fixture_dir`
    the set is that folder (a user's fixture, run by `agent`) and `name` is only the label of its raw answers.
    Refusals (RecordError) are those of `job_plan` and come before anything is built or run. The scratch copy is
    deleted whatever the run did."""
    plan = job_plan(name, host=host, runner=runner, plugin=plugin, home=home, models=models, mode=mode, model=model,
                    agent=agent, max_usd=max_usd, max_minutes=max_minutes, bench_dir=bench_dir, runs=runs,
                    fixture_dir=fixture_dir, before=before)
    plugin, agent, agent_file, folder, fixture, label, mode, model, effort, max_usd, max_minutes, answers, base = plan
    refused = [] if refused is None else refused
    capped = [] if capped is None else capped
    call = call or datetime.now().astimezone().isoformat(timespec='seconds')
    sha, dirty = plugin_state(plugin)
    ticket_key = profile.ticket_key_pattern(profile.load_profile(home))
    projects = paths.resolve_projects(None, os.environ if environ is None else environ)
    stamp = {'call': call, 'host': host, 'set': label, 'agent': agent, 'model': model, 'effort': effort,
             'plugin': scans.plugin_version(paths.DEFAULT_PLUGIN_ROOT), 'sha': sha, 'dirty': dirty,
             'fixture_sha': folder_sha(folder), 'runs': runs,
             'mode': mode, 'prompt_sha': prompt_sha(mode), 'agent_sha': file_sha(agent_file)}
    if fixture.holdout:
        stamp['holdout'] = True
    scored = []
    rows = []
    any_capped = False
    try:
        for number in range(1, runs + 1):
            holder = Path(tempfile.mkdtemp(prefix=dict(EVAL_SCRATCH_PREFIXES)['bench run']))
            try:
                fields = build_scratch(folder, holder)
                if mode in MODE_DOCS:
                    fields['mode_doc'] = plugin / 'skills' / 'review' / MODE_DOCS[mode]
                prompt = PROMPTS[mode].format(**{key: str(value) for key, value in fields.items()})
                named = spec_files(fields['scratch']) if mode in SPEC_MODES else []
                if named:
                    prompt += '\n' + '\n'.join(named)
                run = runner.run(scratch=fields['scratch'], snapshot=plugin, home=home, prompt=prompt,
                                 max_budget_usd=str(max_usd), timeout=max_minutes * 60, run_limited=run_limited,
                                 agent=agent, plugin_off=True, model=model, effort=effort)
            finally:
                remove_tree(holder)
            raw = Path(data) / RAW_FOLDER / f'{re.sub(r"[^\w .-]", "-", label)}-{holder.name}.txt'
            files.write_text(raw, run['result_text'])
            cost = bench.session_cost(run['session_id'], projects, ticket_key)
            row = {**stamp, 'date': run['start'], 'run': number, 'capped': run['capped'], 'found': None,
                   'missed': None, 'false_high': None, 'found_ids': None, 'recall': None, 'precision': None,
                   'lost': None, 'usd': cost['total'] if cost else None,
                   'model_ids': sorted({*cost['by_model'], *cost['unpriced_calls_by_model']}) if cost else None,
                   'minutes': bench.whole_run_minutes(run)}
            if not run['capped']:
                try:
                    check_run(run)
                    findings = bench_score.parse_findings(run['result_text'], 'run')
                except RecordError as error:
                    refused.append(f'bench run: {label} run {number} refused: {error}; raw answer {raw}')
                    print(refused[-1], file=sys.stderr)
                    continue
                result = bench_score.score_run(fixture, findings)
                scored.append(result)
                row.update(found=len(result.found), missed=len(result.missed), false_high=len(result.false_high),
                           found_ids=list(result.found), recall=bench_score.recall(result, fixture),
                           precision=bench_score.precision(result))
            rows.append(row)
            any_capped = any_capped or run['capped']
    except BaseException:
        for row in rows:
            files.append_line(Path(home) / BENCH_RUNS_FILE, {**row, 'lost': None, 'crashed': True})
        raise
    line, lost = None, None
    if any_capped:
        line = f'{label}: capped at ${max_usd:g} / {max_minutes:g} min — no score, no compare'
        capped.append(line)
    elif rows and not fixture.holdout:
        line, lost = compare_with_last(fixture, files.load_lines(Path(home) / BENCH_RUNS_FILE), stamp, rows)
    elif rows:
        line = ('vs before: none (no --before given)' if base is None
                else compare_with_before(fixture, base, stamp, rows))
    for row in rows:
        files.append_line(Path(home) / BENCH_RUNS_FILE, {**row, 'lost': lost, 'crashed': False})
    if any_capped:
        return [line]
    if not rows:
        return []
    lines = [*bench_score.render(fixture, scored, answers), line]
    if fixture.holdout:
        lines.append(looks_line(files.load_lines(Path(home) / BENCH_RUNS_FILE), stamp))
    return lines


def run_command(args, environ):
    from . import ports
    if args.all and args.set:
        raise RecordError('bench run: --all and a set name together; choose one')
    if args.all and args.fixture:
        raise RecordError('bench run: --all and --fixture together; choose one')
    if args.set and args.fixture:
        raise RecordError('bench run: a set name and --fixture together; choose one')
    if args.holdout and args.all:
        raise RecordError('bench run: --holdout and --all together; choose one')
    if args.holdout and args.fixture:
        raise RecordError('bench run: --holdout and --fixture together; choose one')
    if args.holdout and args.set and args.set not in HOLDOUT_SETS:
        raise RecordError(f'bench run: --holdout takes no set {args.set}; the holdout sets are: '
                          f'{", ".join(HOLDOUT_SETS)}')
    if args.set in HOLDOUT_SETS and not args.holdout:
        raise RecordError(f'bench run: {args.set} is a holdout set; it needs --holdout')
    chosen = args.set or args.all or args.fixture or args.holdout
    if args.agent and not chosen:
        raise RecordError('bench run: --agent needs a set name, --all, --fixture or --holdout')
    if args.fixture and not args.agent:
        raise RecordError('bench run: --fixture needs --agent')
    if args.before is not None and not chosen:
        raise RecordError('bench run: --before needs a set name, --fixture or --holdout')
    if not chosen:
        for line in listed_sets():
            print(line)
        return 0
    resolution = ports.checked(ports.resolve(paths.resolve_home(args.home, environ), host=args.host, environ=environ))
    home = resolution.home
    jobs = ([(name, None) for name in SETS] if args.all
            else [(args.fixture, args.fixture)] if args.fixture
            else [(args.set, None)] if args.set else [(name, None) for name in HOLDOUT_SETS])
    call = datetime.now().astimezone().isoformat(timespec='seconds')
    refused, capped = [], []
    options = {'host': resolution.host_name, 'runner': resolution.host.replay, 'plugin': args.plugin, 'home': home,
               'models': ports.profile_models(home, resolution.host_name), 'mode': args.mode,
               'model': args.model, 'agent': args.agent, 'max_usd': args.max_usd, 'max_minutes': args.max_minutes,
               'runs': args.runs, 'before': args.before}
    for name, fixture_dir in jobs:
        job_plan(name, fixture_dir=fixture_dir, **options)
    data = paths.resolve_data(args.data, environ, home)
    eval_spend.check_cap('bench run', home=home, data=data, host_name=resolution.host_name, now=args.now,
                         over_cap=args.over_cap, environ=environ)
    for name, fixture_dir in jobs:
        lines = run_set(name, data=data, fixture_dir=fixture_dir, call=call,
                        refused=refused, capped=capped, environ=environ, **options)
        for line in lines:
            print(line)
    return 1 if refused or capped else 0
