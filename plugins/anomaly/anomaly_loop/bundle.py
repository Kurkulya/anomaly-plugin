"""Bundle commands: `build start | verify | close` and `review start | close`.

A bundle runs existing commands in a fixed order, in-process: each step is parsed by its own command's
parser (the step's argv is built from the bundle's options) and its handler runs with the `now`, `today` and
`home_notice` that cli.main set on the bundle's arguments. A bundle stops at the first step that exits nonzero,
prints `anomaly: <bundle> stopped at <step> (exit <code>)` on stderr and exits with that code. A step that
raises one of the errors cli.main handles counts as exit 2, with the same `anomaly: <message>` line. The
bundled commands are unchanged and still run alone. Option values go to a step as `--flag=value` and
positional values after `--`, so a value that starts with `-` survives. Some step values are not options of the
bundle as given, for example: `build close` passes `worklog add` the changed lines it reads from the ticket's
`Metrics:` line after `ticket result` wrote it, and `review close`, for a bare NN, passes `ticket reviewed` the
ticket file and the repository that `reviewed_ticket` finds.
"""
import argparse
import sys
from pathlib import Path

from . import cli, constants, gitrepo, lens, paths, ports, privacy, raised, records, records_lines, units, worklog
from .ticket import load as load_ticket, resolve_reference
from .ticket_write import metric_counts

RESULT_OPTIONS = (('--branch', 'branch'), ('--merge', 'merge'), ('--open', 'open'), ('--suites', 'suites'),
                  ('--type-checks', 'type_checks'), ('--reviewer-passes', 'reviewer_passes'), ('--high', 'high'),
                  ('--fix-rounds', 'fix_rounds'), ('--changed-lines', 'changed_lines'))
OF_CHOICES = ('spec', 'tickets', 'cumulative', 'combined')   # the reviews a delta close with no ticket can belong to
TICKET_HELP = 'the ticket number NN, as --ticket of `worklog start` and `worklog add`'
START_SESSION_HELP = 'the session id (one word), as --session of `worklog start`'


def item_text(text):
    """The argparse type of `--item`: the text as given, checked by `lens tally add`'s own item type; `--severity` names the lens of an item."""
    lens.item_option(text)
    return text


def severity_text(text):
    """The argparse type of `--severity`: the text as given, checked by `lens tally add`'s own severity type."""
    lens.severity_option(text)
    return text


def mode_text(text):
    """The argparse type of `--mode`: the text as given, checked by the work-unit record's own mode check."""
    try:
        records_lines.check_review_mode(text)
    except records.RecordError as error:
        raise argparse.ArgumentTypeError(str(error)) from None
    return text


def ticket_text(text):
    """The argparse type of `--ticket`: the text as given, checked by records_lines.check_ticket_number."""
    try:
        records_lines.check_ticket_number('--ticket', text)
    except records.RecordError as error:
        raise argparse.ArgumentTypeError(str(error)) from None
    return text


def register(commands, common):
    build = commands.add_parser('build', help='bundles of the build skill: start, verify, close')
    build_actions = build.add_subparsers(dest='action', required=True, metavar='action')
    start = build_actions.add_parser('start', parents=[common],
                                     help='worklog start, ports, ticket show and ticket gate; writes no status')
    start.add_argument('ticket', help='path of the ticket file')
    start.add_argument('--feature', required=True, help='the work-unit key, as --feature of `worklog add`')
    start.add_argument('--ticket', dest='ticket_number', help=TICKET_HELP)
    start.add_argument('--session', help=START_SESSION_HELP)
    start.add_argument('--repo', help=gitrepo.REPO_HELP)
    start.set_defaults(handler=run_build_start)
    verify = build_actions.add_parser('verify', parents=[common], help='ticket verified (or ticket green with --green), then ci log')
    verify.add_argument('ticket', help='path of the ticket file')
    verify.add_argument('sha', help='the head that was checked, as `ticket verified` (or `ticket green`)')
    verify.add_argument('--green', action='store_true',
                        help='run `ticket green` in place of `ticket verified`')
    verify.add_argument('--integration', required=True, help='the ref `ci log` reads (the integration tip)')
    verify.add_argument('--repo', help=gitrepo.REPO_HELP)
    verify.set_defaults(handler=run_build_verify)
    close = build_actions.add_parser('close', parents=[common],
                                     help='ticket result, the model_pick and model_pick_wide tallies (each only with '
                                          'both its counts), worklog add (with the fix rounds and changed lines)')
    close.add_argument('ticket', help='path of the ticket file')
    close.add_argument('--feature', required=True, help='the work-unit key, as --feature of `worklog add`')
    close.add_argument('--session', help='the session id (one word; defaults to session env var)')
    close.add_argument('--branch', required=True, help='the ticket branch that was merged, as `ticket result`')
    close.add_argument('--merge', help='as `ticket result`')
    close.add_argument('--open', help='as `ticket result`')
    close.add_argument('--ac', action='append', help='as `ticket result` (repeatable)')
    for flag, _ in RESULT_OPTIONS[3:]:
        close.add_argument(flag, help='as `ticket result`')
    close.add_argument('--model-pick-accepted', type=records.count_option,
                       help='the model_pick tally: accepted (given with --model-pick-rejected, or not at all)')
    close.add_argument('--model-pick-rejected', type=records.count_option,
                       help='the model_pick tally: rejected (given with --model-pick-accepted, or not at all)')
    close.add_argument('--model-pick-wide-accepted', type=records.count_option,
                       help='the model_pick_wide tally: accepted (given with --model-pick-wide-rejected, or not at all)')
    close.add_argument('--model-pick-wide-rejected', type=records.count_option,
                       help='the model_pick_wide tally: rejected (given with --model-pick-wide-accepted, or not at all)')
    close.add_argument('--ticket', dest='ticket_number', help=TICKET_HELP)
    close.add_argument('--docs', help='a folder, as --docs of `worklog add`')
    close.add_argument('--repo', help=gitrepo.REPO_HELP)
    close.set_defaults(handler=run_build_close)

    review = commands.add_parser('review', help='bundles of the review skill: start, close')
    review_actions = review.add_subparsers(dest='action', required=True, metavar='action')
    begin = review_actions.add_parser('start', parents=[common],
                                      help='worklog start, risk (only with --range), ports')
    begin.add_argument('--feature', required=True, help='the work-unit key, as --feature of `worklog add`')
    begin.add_argument('--range', help='A..B or A...B, as `risk`; without it `risk` does not run')
    begin.add_argument('--ticket', dest='ticket_number', help=TICKET_HELP)
    begin.add_argument('--session', help=START_SESSION_HELP)
    begin.add_argument('--repo', help=gitrepo.REPO_HELP)
    begin.set_defaults(handler=run_review_start)
    end = review_actions.add_parser('close', parents=[common],
                                    help='ticket reviewed (only with --reviewed), worklog add, lens tally add '
                                         '(only with --item)')
    end.add_argument('--feature', required=True, help='the work-unit key, as --feature of `worklog add`')
    end.add_argument('--session', help='the session id (one word; defaults to session env var)')
    end.add_argument('--mode', type=mode_text, help='the review mode, as `worklog add`')
    end.add_argument('--reviewed', nargs=2, metavar=('TICKET', 'HEAD'),
                     help='the ticket and the head reviewed; TICKET is the ticket file, <unit folder>/NN, or a bare NN '
                          'of the unit --feature names, in the main checkout')
    end.add_argument('--item', action='append', type=item_text,
                     metavar='LENS:ACCEPTED:REJECTED[:REVISED[:SERIOUS]]',
                     help='one lens and its counts, as `lens tally add --item` (repeatable; the counts a `--severity` of that lens must sum to)')
    end.add_argument('--severity', action='append', type=severity_text,
                     metavar='LENS:first|fix:BLOCKER,HIGH,MEDIUM,LOW,NIT',
                     help='the findings of one lens in one round by severity, as `lens tally add --severity` '
                          '(repeatable; the lens needs an --item)')
    end.add_argument('--ticket', dest='ticket_number', type=ticket_text, help=TICKET_HELP)
    end.add_argument('--of', choices=OF_CHOICES,
                     help='the review a `--mode delta` close with --item and no --ticket belongs to (required then)')
    end.add_argument('--repo', help=gitrepo.REPO_HELP)
    end.set_defaults(handler=run_review_close)


def passed(args, pairs):
    """`--flag=value` for each (flag, attribute) pair whose attribute is set."""
    return [f'{flag}={getattr(args, name)}' for flag, name in pairs if getattr(args, name) is not None]


def step(args, name, words, options=(), positionals=()):
    """(name, argv) of one step: its command words, its options, the bundle's --home, --data, and --host,
    then its positional values after `--`."""
    argv = [*words, *options, *passed(args, [('--home', 'home'), ('--data', 'data'), ('--host', 'host')])]
    if positionals:
        argv += ['--', *positionals]
    return name, argv


def run_step(args, environ, step_argv):
    """One step: the exit code of its handler, or 2 for an error cli.main handles."""
    try:
        parsed = cli.build_parser(step_argv).parse_args(step_argv)
        parsed.now, parsed.today, parsed.home_notice = args.now, args.today, args.home_notice
        parsed.argv = step_argv
        return parsed.handler(parsed, environ)
    except cli.HANDLED_ERRORS as error:
        print(f'anomaly: {error}', file=sys.stderr)
        return 2


def run_steps(args, environ, name, steps):
    """Run (step name, argv) pairs in order; stop at the first nonzero exit and return it."""
    for step_name, step_argv in steps:
        code = run_step(args, environ, step_argv)
        if code != 0:
            print(constants.BUNDLE_STOP.format(bundle=name, step=step_name, code=code), file=sys.stderr)
            return code
    return 0


def run_build_start(args, environ):
    worklog.check_session('build start', args.session)
    start = passed(args, [('--ticket', 'ticket_number'), ('--session', 'session')])
    return run_steps(args, environ, 'build start', [
        step(args, 'worklog start', ['worklog', 'start'], start, [args.feature, 'build']),
        step(args, 'ports', ['ports'], passed(args, [('--repo', 'repo')])),
        step(args, 'ticket show', ['ticket', 'show'], (), [args.ticket]),
        step(args, 'ticket gate', ['ticket', 'gate'], (), [args.ticket]),
    ])


def run_build_verify(args, environ):
    repo = passed(args, [('--repo', 'repo')])
    checked = 'green' if args.green else 'verified'
    return run_steps(args, environ, 'build verify', [
        step(args, f'ticket {checked}', ['ticket', checked], repo, [args.ticket, args.sha]),
        step(args, 'ci log', ['ci', 'log'], repo, [args.integration]),
    ])


def run_build_close(args, environ):
    picks = ((lens.MODEL_PICK_LENS, 'model_pick'), (lens.MODEL_PICK_WIDE_LENS, 'model_pick_wide'))
    for _, dest in picks:
        if (getattr(args, f'{dest}_accepted') is None) != (getattr(args, f'{dest}_rejected') is None):
            flag = dest.replace('_', '-')
            raise cli.UsageError(f'build close: give --{flag}-accepted and --{flag}-rejected together, or neither')
    session = records.require_session('build close', args.session, environ)
    if any(getattr(args, f'{dest}_accepted') is not None for _, dest in picks):
        privacy.check_file_token('build close', 'session', session)
    else:
        privacy.check_identifier('build close', 'session', session)
    if args.ticket_number is not None:
        records_lines.check_ticket_number('build close: --ticket', args.ticket_number)
    if args.docs is not None:
        worklog.docs_folder(args.docs)
    result = [*passed(args, RESULT_OPTIONS), *[f'--ac={ac}' for ac in args.ac or ()],
              *passed(args, [('--repo', 'repo')])]
    steps = [step(args, 'ticket result', ['ticket', 'result'], result, [args.ticket])]
    review = lens.review_mark(args.feature, args.ticket_number)
    for name, dest in picks:
        if getattr(args, f'{dest}_accepted') is not None:
            steps.append(step(args, 'lens tally add', ['lens', 'tally', 'add'],
                              [f'--session={session}', f'--lens={name}',
                               *([f'--review={review}'] if review else []),
                               *passed(args, [('--accepted', f'{dest}_accepted'),
                                              ('--rejected', f'{dest}_rejected')])]))
    code = run_steps(args, environ, 'build close', steps)
    if code != 0:
        return code
    changed = metric_counts(load_ticket(args.ticket)[1]).get('changed_lines')
    return run_steps(args, environ, 'build close', [step(
        args, 'worklog add', ['worklog', 'add'],
        [f'--feature={args.feature}', '--stage=build', f'--session={session}',
         *passed(args, [('--ticket', 'ticket_number'), ('--docs', 'docs'), ('--fix-rounds', 'fix_rounds')]),
         *([] if changed is None else [f'--changed-lines={changed}'])])])


def run_review_start(args, environ):
    worklog.check_session('review start', args.session)
    repo = passed(args, [('--repo', 'repo')])
    start = passed(args, [('--ticket', 'ticket_number'), ('--session', 'session')])
    steps = [step(args, 'worklog start', ['worklog', 'start'], start, [args.feature, 'review'])]
    if args.range is not None:
        steps.append(step(args, 'risk', ['risk'], repo, [args.range]))
    steps.append(step(args, 'ports', ['ports'], repo))
    return run_steps(args, environ, 'review start', steps)


def swapped_lenses(resolution):
    """The `lenses` value of the review row: `<lens>=<agent>` of each `reviewers.<lens>` line that `ports` prints
    (a Port with a lens as its stack), in constants.NAMEABLE_LENSES order, joined by `,`; '' when there is none."""
    agents = {port.stack: port.value for port in resolution.ports
              if port.name == constants.REVIEWERS_KEY and port.stack in constants.NAMEABLE_LENSES}
    return ','.join(f'{name}={agents[name]}' for name in constants.NAMEABLE_LENSES if name in agents)


def reviewed_ticket(args, ticket):
    """(ticket argument, `--repo` value) of `ticket reviewed` for the TICKET of `--reviewed`. A bare NN is the one
    ticket file `NN-*.md` of the unit --feature names, in the main checkout; the repository is the one of --repo,
    else of the working folder, looked up from `units.start_folder`, and is the value returned. Any other TICKET
    is returned with --repo, both as given."""
    if not records_lines.is_ticket_number(ticket):
        return ticket, args.repo
    privacy.check_file_token('review close', 'feature', args.feature)
    folder = Path(args.repo) if args.repo else Path.cwd()
    repo = gitrepo.repo_for(str(units.start_folder(folder)))
    unit = raised.unit_folder(gitrepo.shared_root(repo, repo), args.feature)
    return str(resolve_reference(unit / ticket)), str(repo)


def run_review_close(args, environ):
    session = records.require_session('review close', args.session, environ)
    if args.item:
        privacy.check_file_token('review close', 'session', session)
    else:
        privacy.check_identifier('review close', 'session', session)
    if args.item and args.mode == 'delta' and args.ticket_number is None and args.of is None:
        raise cli.UsageError('review close: a --mode delta close with --item and no --ticket needs '
                             f'--of {"|".join(OF_CHOICES)}')
    if args.severity:   # before any step, so a refusal writes no `Reviewed:` line and no worklog row (D-14)
        lens.severity_by_lens('review close', [lens.item_option(item) for item in args.item or ()],
                              [lens.severity_option(text) for text in args.severity])
    review = lens.review_mark(args.feature, args.ticket_number, args.mode, args.of)
    ticket, repo = (None, args.repo) if args.reviewed is None else reviewed_ticket(args, args.reviewed[0])
    lenses = swapped_lenses(ports.resolve(paths.resolve_home(args.home, environ),
                                          gitrepo.repo_for(repo, outside_git=True), host=args.host,
                                          environ=environ))
    if lenses:   # before any step, so a refused agent name writes no `Reviewed:` line and no worklog row
        records_lines.check_lenses(lenses)
    steps = []
    if args.reviewed is not None:
        head = args.reviewed[1]
        steps.append(step(args, 'ticket reviewed', ['ticket', 'reviewed'], [] if repo is None else [f'--repo={repo}'],
                          [ticket, head]))
    steps.append(step(args, 'worklog add', ['worklog', 'add'],
                      [f'--feature={args.feature}', '--stage=review', f'--session={session}',
                       *passed(args, [('--mode', 'mode'), ('--ticket', 'ticket_number')]),
                       *([f'--lenses={lenses}'] if lenses else [])]))
    if args.item:
        steps.append(step(args, 'lens tally add', ['lens', 'tally', 'add'],
                          [f'--session={session}', *([f'--review={review}'] if review else []),
                           *[f'--item={item}' for item in args.item],
                           *[f'--severity={text}' for text in args.severity or ()]]))
    return run_steps(args, environ, 'review close', steps)
