"""`bench run <set>`: builds the scratch copy of a bench set the way a hand run does, starts the set's agent once
through the host's headless runner (ADR-0055: only a host with a `replay` plug has one), keeps the raw answer in
the data folder and prints the `bench score` lines for it. The set folders are the ones under `tests/bench/`; a
set's name is its folder with `/` written as `-`.

Three layouts, found from the folder: `base/` and `change/` (two commits; the messages of `commits.md` when the
set has one), `checkout/` and `unit/` (the checkout committed, the unit copied to a folder outside it), and
`brief.md` with `SKILL.md` (rules mode, copied, no repository)."""
import re
import shutil
import tempfile
from pathlib import Path

from . import bench, files, gitrepo, paths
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
FOLDER_MODES = {'plan/spec': 'spec', 'plan/tickets': 'tickets', 'feature/rules': 'rules',
                'feature/cumulative': 'cumulative', 'docs': 'docs'}   # every other folder is ticket mode
MODES = ('ticket', 'rules', 'cumulative', 'docs', 'spec', 'tickets')
AGENT_ROLES = {'code': 'review_code', 'feature': 'review_feature', 'security': 'review_security'}
DEFAULT_ROLE = 'review'                      # plan, docs and any other agent, a user's included
REPO_FOLDER = 'repo'                         # the scratch repository, inside the scratch folder
UNIT_FOLDER = 'unit'                         # a copy of the unit, in the run's input folder, outside the scratch
RAW_FOLDER = 'bench-run'                     # in the data folder: the input folder and raw answer of each run
BASE_MESSAGE, CHANGE_MESSAGE = 'chore: base', 'chore: change'   # the commits of a set with no commits.md
COMMIT_BLOCK = re.compile(r'^```\n(.*?)\n```$', re.M | re.S)

COMMON = ('Main checkout: {scratch}\n'
          'Return every answer through your host hand-back tool if available, else as your final message.')
PROMPTS = {
    'ticket': ('Mode: ticket. Range: HEAD~1..HEAD, explicit. Tip: HEAD.\n' + COMMON + '\n'
               'Read files at the tip with git show. Word limit: 500 words.'),
    'cumulative': ('Mode: cumulative. Range: HEAD~1..HEAD, explicit. Tip: HEAD.\n' + COMMON + '\n'
                   'Read files at the tip with git show. Word limit: 500 words.'),
    'rules': ('Mode: rules. Brief:\n{brief}\nNew SKILL.md:\n{skill}\n'
              'Word limit: 500 words. The budget of each file is the one the brief sets.'),
    'docs': ('Mode: docs.\n' + COMMON + '\n'
             'Range: the whole history of this repository, every commit. adr folder: docs/adr. '
             'Word limit: 300 words.'),
    'spec': ('Mode: spec. Work-unit folder:\n{unit}\n' + COMMON + '\nWord limit: 500 words.'),
    'tickets': ('Mode: tickets. Work-unit folder:\n{unit}\n' + COMMON + '\nWord limit: 500 words.'),
}


def mode_of(folder):
    return FOLDER_MODES.get(folder, 'ticket')


def commit_messages(folder):
    """(first message, second message): the two code blocks of `commits.md` when the set has one."""
    commits = folder / 'commits.md'
    if not commits.is_file():
        return BASE_MESSAGE, CHANGE_MESSAGE
    blocks = COMMIT_BLOCK.findall(commits.read_text(encoding='utf-8'))
    if len(blocks) != 2:
        raise RecordError(f'{commits}: expected 2 commit messages in code blocks, found {len(blocks)}')
    return blocks[0].strip(), blocks[1].strip()


def commit(repo, message):
    gitrepo.run(repo, 'add', '--all', '--force')
    with tempfile.TemporaryDirectory(prefix='anomaly-bench-hooks-') as hooks:
        gitrepo.run(repo, 'commit', '-q', '-m', message, config=(*bench.SCRATCH_CONFIG, f'core.hooksPath={hooks}'))


def build_scratch(folder, holder, inputs):
    """The scratch copy of the set `folder` in the new folder `holder`, and the files the prompt names beside it
    (the unit, or `brief.md` and `SKILL.md`) in `inputs`; returns the prompt fields (paths)."""
    repo = holder / REPO_FOLDER
    fields = {'scratch': repo}
    if (folder / 'base').is_dir() and (folder / 'change').is_dir():
        shutil.copytree(folder / 'base', repo)
        gitrepo.run(repo, 'init', '-q', '-b', bench.SCRATCH_BRANCH)
        first, second = commit_messages(folder)
        commit(repo, first)
        shutil.copytree(folder / 'change', repo, dirs_exist_ok=True)
        commit(repo, second)
    elif (folder / 'checkout').is_dir() and (folder / 'unit').is_dir():
        shutil.copytree(folder / 'checkout', repo)
        gitrepo.run(repo, 'init', '-q', '-b', bench.SCRATCH_BRANCH)
        commit(repo, bench.SCRATCH_MESSAGE)
        shutil.copytree(folder / 'unit', inputs / UNIT_FOLDER)
        fields['unit'] = inputs / UNIT_FOLDER
    elif (folder / 'brief.md').is_file() and (folder / 'SKILL.md').is_file():
        repo.mkdir()
        for name in ('brief.md', 'SKILL.md'):
            shutil.copy2(folder / name, inputs / name)
        fields.update(brief=inputs / 'brief.md', skill=inputs / 'SKILL.md')
    else:
        raise RecordError(f'{folder}: not a bench set (no base/ and change/, no checkout/ and unit/, '
                          'no brief.md and SKILL.md)')
    return fields


def run_set(name, *, host, runner, plugin=None, data, home, models, mode=None, model=None, agent=None,
            max_usd=None, max_minutes=None, bench_dir=None, run_limited=None):
    """Run the plugin set `name` once and return its `bench score` lines. Refusals (RecordError) come before
    anything is built or run: a host with no runner, an unknown set, an unknown mode, a plugin folder without
    the agent's file, a missing cap. The scratch copy is deleted whatever the run did."""
    if runner is None:
        raise RecordError(f'bench run: no headless runner for host {host}; run the set by hand (docs/reference.md)')
    if name not in SETS:
        raise RecordError(f'bench run: unknown set {name}; the sets are: {", ".join(SETS)}')
    if mode is not None and mode not in MODES:
        raise RecordError(f'bench run: unknown mode {mode}; the modes are: {", ".join(MODES)}')
    set_folder, set_agent = SETS[name]
    agent = agent or set_agent
    plugin = Path(plugin) if plugin else paths.DEFAULT_PLUGIN_ROOT
    agent_file = plugin / 'agents' / f'{agent}.md'
    if not agent_file.is_file():
        raise RecordError(f'bench run: no agent file {agent_file}')
    if max_usd is None or max_minutes is None:
        raise RecordError('bench run: a run needs --max-usd and --max-minutes')
    folder = Path(bench_dir or paths.DEFAULT_PLUGIN_ROOT.joinpath(*BENCH_FOLDER)) / set_folder
    fixture = bench.load_fixture(str(folder / 'defects.json'))
    mode = mode or mode_of(set_folder)
    model = model or models[AGENT_ROLES.get(agent, DEFAULT_ROLE)]
    holder = Path(tempfile.mkdtemp(prefix='anomaly-bench-'))
    (Path(data) / RAW_FOLDER).mkdir(parents=True, exist_ok=True)
    inputs = Path(tempfile.mkdtemp(prefix=f'{name}-', dir=Path(data) / RAW_FOLDER))
    try:
        fields = build_scratch(folder, holder, inputs)
        prompt = PROMPTS[mode].format(**{key: str(value) for key, value in fields.items()})
        run = runner.run(scratch=fields['scratch'], snapshot=plugin, home=home, prompt=prompt,
                         max_budget_usd=str(max_usd), timeout=max_minutes * 60, run_limited=run_limited,
                         agent=agent, plugin_off=True, model=model)
    finally:
        shutil.rmtree(holder)
    files.write_text(inputs.with_name(inputs.name + '.txt'), run['result_text'])
    scored = bench.score_run(fixture, bench.parse_findings(run['result_text'], 'run'))
    return bench.render(fixture, [scored])


def run_command(args, environ):
    from . import ports
    resolution = ports.resolve(paths.resolve_home(args.home, environ), host=args.host, environ=environ)
    home = resolution.home
    lines = run_set(args.set, host=resolution.host_name, runner=resolution.host.replay, plugin=args.plugin,
                    data=paths.resolve_data(args.data, environ, home), home=home,
                    models={role: setting.value for role, setting in resolution.models.items()},
                    mode=args.mode, model=args.model, max_usd=args.max_usd, max_minutes=args.max_minutes)
    for line in lines:
        print(line)
    return 0
