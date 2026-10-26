"""Bundle commands: `build start | verify | close` and `review start | close`.

A bundle runs existing commands in a fixed order, in-process: each step is parsed by its own command's
parser (the step's argv is built from the bundle's options) and its handler runs with the `now`, `today` and
`home_notice` that cli.main set on the bundle's arguments. A bundle stops at the first step that exits nonzero,
prints `anomaly: <bundle> stopped at <step> (exit <code>)` on stderr and exits with that code. A step that
raises one of the errors cli.main handles counts as exit 2, with the same `anomaly: <message>` line. The
bundled commands are unchanged and still run alone.
"""
import sys

from . import cli, gitrepo, glab, paths, records

STEP_ERRORS = (cli.UsageError, paths.PathError, records.RecordError, gitrepo.GitError, glab.CiError, OSError)
RESULT_OPTIONS = (('--branch', 'branch'), ('--merge', 'merge'), ('--open', 'open'), ('--suites', 'suites'),
                  ('--type-checks', 'type_checks'), ('--reviewer-passes', 'reviewer_passes'), ('--high', 'high'),
                  ('--fix-rounds', 'fix_rounds'), ('--changed-lines', 'changed_lines'))


def register(commands, common):
    build = commands.add_parser('build', help='bundles of the build skill: start, verify, close')
    build_actions = build.add_subparsers(dest='action', required=True, metavar='action')
    start = build_actions.add_parser('start', parents=[common],
                                     help='worklog start, ports, ticket show and ticket gate; writes no status')
    start.add_argument('ticket', help='path of the ticket file')
    start.add_argument('--feature', required=True, help='the work-unit key, as --feature of `worklog add`')
    start.add_argument('--repo', help=gitrepo.REPO_HELP)
    start.set_defaults(handler=run_build_start)
    verify = build_actions.add_parser('verify', parents=[common], help='ticket verified, then ci log')
    verify.add_argument('ticket', help='path of the ticket file')
    verify.add_argument('sha', help='the head that was checked, as `ticket verified`')
    verify.add_argument('--integration', required=True, help='the ref `ci log` reads (the integration tip)')
    verify.add_argument('--repo', help=gitrepo.REPO_HELP)
    verify.set_defaults(handler=run_build_verify)
    close = build_actions.add_parser('close', parents=[common],
                                     help='ticket result, the model_pick tally (only with its counts), worklog add')
    close.add_argument('ticket', help='path of the ticket file')
    close.add_argument('--feature', required=True, help='the work-unit key, as --feature of `worklog add`')
    close.add_argument('--session', required=True, help='the session id (one word)')
    close.add_argument('--branch', required=True, help='the ticket branch that was merged, as `ticket result`')
    close.add_argument('--merge', help='as `ticket result`')
    close.add_argument('--open', help='as `ticket result`')
    close.add_argument('--ac', action='append', help='as `ticket result` (repeatable)')
    for flag, _ in RESULT_OPTIONS[3:]:
        close.add_argument(flag, help='as `ticket result`')
    close.add_argument('--model-pick-accepted', help='the model_pick tally: accepted (runs with --model-pick-rejected)')
    close.add_argument('--model-pick-rejected', help='the model_pick tally: rejected (runs with --model-pick-accepted)')
    close.add_argument('--repo', help=gitrepo.REPO_HELP)
    close.set_defaults(handler=run_build_close)

    review = commands.add_parser('review', help='bundles of the review skill: start, close')
    review_actions = review.add_subparsers(dest='action', required=True, metavar='action')
    begin = review_actions.add_parser('start', parents=[common],
                                      help='worklog start, risk (only with --range), ports')
    begin.add_argument('--feature', required=True, help='the work-unit key, as --feature of `worklog add`')
    begin.add_argument('--range', help='A..B or A...B, as `risk`; without it `risk` does not run')
    begin.add_argument('--repo', help=gitrepo.REPO_HELP)
    begin.set_defaults(handler=run_review_start)
    end = review_actions.add_parser('close', parents=[common],
                                    help='ticket reviewed (only with --reviewed), worklog add, lens tally add '
                                         '(only with --item)')
    end.add_argument('--feature', required=True, help='the work-unit key, as --feature of `worklog add`')
    end.add_argument('--session', required=True, help='the session id (one word)')
    end.add_argument('--mode', help='the review mode, as `worklog add`')
    end.add_argument('--reviewed', nargs=2, metavar=('TICKET', 'HEAD'), help='the ticket file and the head reviewed')
    end.add_argument('--item', action='append', metavar='LENS:ACCEPTED:REJECTED[:REVISED[:SERIOUS]]',
                     help='one lens and its counts, as `lens tally add --item` (repeatable)')
    end.add_argument('--repo', help=gitrepo.REPO_HELP)
    end.set_defaults(handler=run_review_close)


def common_options(args):
    argv = []
    for flag, value in (('--home', args.home), ('--data', args.data)):
        if value is not None:
            argv += [flag, value]
    return argv


def passed(args, pairs):
    """`--flag value` for each (flag, attribute) pair whose attribute is set."""
    argv = []
    for flag, name in pairs:
        value = getattr(args, name)
        if value is not None:
            argv += [flag, value]
    return argv


def run_step(args, environ, step_argv):
    """One step: the exit code of its handler, or 2 for an error cli.main handles."""
    try:
        step = cli.build_parser(step_argv).parse_args(step_argv)
        step.now, step.today, step.home_notice = args.now, args.today, args.home_notice
        return step.handler(step, environ)
    except STEP_ERRORS as error:
        print(f'anomaly: {error}', file=sys.stderr)
        return 2


def run_steps(args, environ, name, steps):
    """Run (step name, argv) pairs in order; stop at the first nonzero exit and return it."""
    for step_name, step_argv in steps:
        code = run_step(args, environ, [*step_argv, *common_options(args)])
        if code != 0:
            print(f'anomaly: {name} stopped at {step_name} (exit {code})', file=sys.stderr)
            return code
    return 0


def run_build_start(args, environ):
    return run_steps(args, environ, 'build start', [
        ('worklog start', ['worklog', 'start', args.feature, 'build']),
        ('ports', ['ports', *passed(args, [('--repo', 'repo')])]),
        ('ticket show', ['ticket', 'show', args.ticket]),
        ('ticket gate', ['ticket', 'gate', args.ticket]),
    ])


def run_build_verify(args, environ):
    repo = passed(args, [('--repo', 'repo')])
    return run_steps(args, environ, 'build verify', [
        ('ticket verified', ['ticket', 'verified', args.ticket, args.sha, *repo]),
        ('ci log', ['ci', 'log', args.integration, *repo]),
    ])


def run_build_close(args, environ):
    steps = [('ticket result', ['ticket', 'result', args.ticket, *passed(args, RESULT_OPTIONS),
                                *[item for ac in args.ac or () for item in ('--ac', ac)],
                                *passed(args, [('--repo', 'repo')])])]
    if args.model_pick_accepted is not None or args.model_pick_rejected is not None:
        steps.append(('lens tally add', ['lens', 'tally', 'add', '--session', args.session, '--lens', 'model_pick',
                                         *passed(args, [('--accepted', 'model_pick_accepted'),
                                                        ('--rejected', 'model_pick_rejected')])]))
    steps.append(('worklog add', ['worklog', 'add', '--feature', args.feature, '--stage', 'build',
                                  '--session', args.session]))
    return run_steps(args, environ, 'build close', steps)


def run_review_start(args, environ):
    repo = passed(args, [('--repo', 'repo')])
    steps = [('worklog start', ['worklog', 'start', args.feature, 'review'])]
    if args.range is not None:
        steps.append(('risk', ['risk', args.range, *repo]))
    steps.append(('ports', ['ports', *repo]))
    return run_steps(args, environ, 'review start', steps)


def run_review_close(args, environ):
    steps = []
    if args.reviewed is not None:
        ticket, head = args.reviewed
        steps.append(('ticket reviewed', ['ticket', 'reviewed', ticket, head, *passed(args, [('--repo', 'repo')])]))
    steps.append(('worklog add', ['worklog', 'add', '--feature', args.feature, '--stage', 'review',
                                  '--session', args.session, *passed(args, [('--mode', 'mode')])]))
    if args.item:
        steps.append(('lens tally add', ['lens', 'tally', 'add', '--session', args.session,
                                         *[part for item in args.item for part in ('--item', item)]]))
    return run_steps(args, environ, 'review close', steps)
