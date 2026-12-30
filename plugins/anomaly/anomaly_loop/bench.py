"""The `bench` commands. `register` adds `score`, `facts`, `replay`, `run` and `skill`. The handlers of `score`
and `facts` are here, that of `replay` is in bench_replay, that of `run` in bench_run and that of `skill` in
bench_skill. The scoring of findings is in bench_score, that of facts in bench_facts, the reading and scoring of a
skill case in bench_case, and the compare of a run with an earlier one in bench_history.
"""
from . import bench_exec, bench_facts, bench_replay, bench_run, bench_score, bench_skill, files
from .constants import BENCH_MAX_RUNS, BENCH_SKILL_MINUTES, BENCH_SKILL_MODEL
from .files import RecordError


def register(commands, common):
    command = commands.add_parser('bench', help='score a reviewer or reader agent against a bench fixture, or replay '
                                                'frozen tickets headless under a plugin snapshot, or run plugin sets or a user fixture headless, '
                                                'or run skill eval cases with and without the plugin')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    score = actions.add_parser('score', parents=[common],
                               help='found, found at min severity, missed, false High, recall and precision of 1 to 3 runs '
                                    '(the median)')
    score.add_argument('defects', help="the fixture's defect list (defects.json)")
    score.add_argument('findings', nargs='+',
                       help='one file of finding lines for each run, one to three (- reads standard input)')
    score.set_defaults(handler=run_score)
    facts = actions.add_parser('facts', parents=[common],
                               help='expected facts found and decoys hit by 1 to 3 answer runs (the median)')
    facts.add_argument('facts', help="the fixture's facts list (facts.json)")
    facts.add_argument('answers', nargs='+',
                       help='one file of answer lines for each run, one to three (- reads standard input)')
    facts.set_defaults(handler=run_facts)
    replay = actions.add_parser('replay', parents=[common],
                                help='run frozen tickets once headless in a scratch repository and record the run')
    replay.add_argument('config', help='the replay config (JSON)')
    over_cap = 'start also when the eval spend of this month has reached the eval cap (profile key eval_month_usd)'
    replay.add_argument('--over-cap', action='store_true', help=over_cap)
    replay.set_defaults(handler=bench_replay.run_replay)
    run = actions.add_parser('run', parents=[common],
                             help='run plugin bench sets, or a user fixture, headless and print their bench score lines')
    run.add_argument('set', nargs='?', help='the set name (code, security, feature, feature-rules, '
                                            'feature-cumulative, docs, plan-spec or plan-tickets, or with --holdout '
                                            f'{" or ".join(bench_run.HOLDOUT_SETS)}); with no set, no --all and no '
                                            '--holdout the sets are listed and nothing runs')
    run.add_argument('--all', action='store_true',
                     help='run every plugin set that needs no --holdout, in the order of the list')
    run.add_argument('--holdout', action='store_true', help='run the holdout sets: all of them, or the one named')
    run.add_argument('--runs', type=int, default=3,
                     help=f'run the set this many times, up to {BENCH_MAX_RUNS}, and score the median (default: 3)')
    run.add_argument('--agent', help="the agent to run, the file <--plugin folder>/agents/<name>.md "
                                     "(required with --fixture; a plugin set defaults to its own agent)")
    run.add_argument('--fixture', help="a fixture folder to run --agent on; its set name is the fixture value "
                                       "of its defects.json; a fixture with a layout other than base/ and change/ "
                                       "needs --mode")
    run.add_argument('--max-usd', type=float,
                     help=f'the dollar cap of the run (default: {bench_exec.REPLAY_CAP_FACTOR:g} times the dollars of '
                          'the first uncapped priced run of the set, agent and model in bench-runs.jsonl)')
    run.add_argument('--max-minutes', type=float,
                     help=f'the wall-time cap of the run, in minutes (default: {bench_exec.REPLAY_CAP_FACTOR:g} '
                          'times the minutes of that run)')
    run.add_argument('--model', help="the run's model (default: the model role of the agent)")
    run.add_argument('--plugin', help='the plugin folder to run (default: the one the CLI runs from)')
    run.add_argument('--mode', choices=bench_run.MODES, help="the prompt mode (default: the set's folder gives it)")
    run.add_argument('--before', help='the plugin folder from before a change: a holdout run is compared with the '
                                      'latest clean call of its agent file')
    run.add_argument('--over-cap', action='store_true', help=over_cap)
    run.set_defaults(handler=bench_run.run_command)
    skill = actions.add_parser('skill', parents=[common],
                               help='run skill eval cases headless, each with the plugin and without it')
    skill.add_argument('case', nargs='?', help='the case name; with no case and no --all the cases are listed and '
                                               'nothing runs')
    skill.add_argument('--all', action='store_true', help='run every case, in name order')
    skill.add_argument('--runs', type=int, default=1,
                       help=f'run both arms this many times, up to {BENCH_MAX_RUNS} (default: 1)')
    skill.add_argument('--max-total-usd', type=float,
                       help='the dollar limit of the whole call (required whenever a run would start)')
    skill.add_argument('--max-minutes', type=float, default=BENCH_SKILL_MINUTES,
                       help=f'the wall-time limit of each run, in minutes (default: {BENCH_SKILL_MINUTES})')
    skill.add_argument('--model', default=BENCH_SKILL_MODEL,
                       help=f'the model of both arms (default: {BENCH_SKILL_MODEL})')
    skill.add_argument('--plugin', help='the plugin folder of the with-arm (default: the one the CLI runs from); the '
                                        'cases always come from the latter')
    skill.add_argument('--over-cap', action='store_true', help=over_cap)
    skill.set_defaults(handler=bench_skill.run_command)


def run_score(args, environ):
    if len(args.findings) > BENCH_MAX_RUNS:
        raise RecordError(f'bench score takes 1 to {BENCH_MAX_RUNS} runs, got {len(args.findings)}')
    fixture = bench_score.load_fixture(args.defects)
    answers = bench_run.load_answers(args.defects, fixture)
    runs = [bench_score.score_run(fixture, bench_score.parse_findings(files.read_input(source), source))
            for source in args.findings]
    for line in bench_score.render(fixture, runs, answers):
        print(line)
    return 0


def run_facts(args, environ):
    if len(args.answers) > BENCH_MAX_RUNS:
        raise RecordError(f'bench facts takes 1 to {BENCH_MAX_RUNS} runs, got {len(args.answers)}')
    facts = bench_facts.load_facts(args.facts)
    results = [bench_facts.score_facts(facts, bench_facts.parse_answers(files.read_input(source), source))
               for source in args.answers]
    for line in bench_facts.render_facts(facts, results):
        print(line)
    return 0
