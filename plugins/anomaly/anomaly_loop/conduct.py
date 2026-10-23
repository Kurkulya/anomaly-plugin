"""conduct: the helpers of the `conduct` skill.

  conduct status <work unit folder>     print the wave report: five lines, read-only
  conduct next <work unit folder> --json [--context <k>]
                                        print the next step as one JSON object, read-only (see next_step)

The wave report is, in this order (the label opens each line):

  done: <N>                            tickets with `Status: done`
  failed: <N> (<ticket>, ...)          tickets in progress with no `Result:` line: a run that stopped without a merge
  open: <N> (<ticket>, ...)            every other ticket that is not done and not failed: startable, blocked, and
                                       in progress with a `Result:` line; the three counts add up to the tickets
  next: <ticket>, ...                  the startable tickets (the `start` entries of frontier.classify)
  cost: ...                            the cost line of `worklog report` for the unit (worklog.cost_line)

The names and the count of a group are `0` and no names when it is empty; `next` says `none` when nothing can
start. The ticket rules are the ones `frontier` uses (frontier.read); a ticket that frontier reports as an error
(no `Blocked by:` line, a blocker with no ticket file) ends the command with exit 2 and prints no line. The work
unit key of the cost line is the name of the folder, as in `worklog add`; a unit with no work-unit line has no cost
line, which is an error of `worklog report` too (exit 2).
"""
import json
import sys
from pathlib import Path

from . import frontier, paths, ports, records, seams, ticket, worklog
from .constants import TICKET_STATUS_DONE, USER_STOP_VALUES
from .files import RecordError

LABELS = ('done', 'failed', 'open', 'next', 'cost')   # the order of the lines
SCHEMA = 1
CONTEXT_LIMIT = 300000   # tokens: at this many or more the context stop applies (D-7)
WAVE, FRESH_SESSION, ASK_USER, FINISH = 'wave', 'fresh_session', 'ask_user', 'finish'   # the actions of `conduct next`
PARALLEL, SEQUENTIAL, PAR, SEQ = 'parallel', 'sequential', 'par', 'seq'   # the mode of a wave, the pick of a ticket
PARALLEL_PICK, CONTEXT_STOP, FRONTIER_STOP = 'parallel_pick', 'context_stop', 'frontier'   # the stops conduct next names
AUTO, ASK = USER_STOP_VALUES   # unpacked, so the words keep one owner (constants.py); a changed length fails here
SEAMS_FILE = 'seams.md'   # the seam ledger of a unit (seams.py)


def register(commands, common):
    command = commands.add_parser('conduct', help='the helpers of the conduct skill')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    status = actions.add_parser('status', parents=[common],
                                help='print the five-line wave report of a work unit: done, failed, open, next, '
                                     'cost (writes nothing)')
    status.add_argument('folder', help='the work-unit folder (holds tickets/)')
    status.set_defaults(handler=run_status)
    following = actions.add_parser('next', parents=[common],
                                   help='print the next step of a work unit as one JSON object: wave, fresh_session, '
                                        'ask_user or finish (writes nothing)')
    following.add_argument('folder', help='the work-unit folder (holds tickets/)')
    following.add_argument('--json', action='store_true', required=True, help='print JSON (the only form)')
    following.add_argument('--context', type=records.count_option, metavar='<k>',
                           help=f'the tokens of context in use; {CONTEXT_LIMIT} or more stops for a fresh session')
    following.set_defaults(handler=run_next, home_notice_in_report=True)   # cli.main does not print the notice


def counted(names):
    """`<N> (<name>, ...)`, or just `0` for no names."""
    return f'{len(names)} ({", ".join(names)})' if names else '0'


def wave_counts(tickets, entries):
    """The wave counts as data, from what `frontier.read` returns: `done` is a number; `failed`, `open` and `next`
    are lists of `NN-slug` stems in ticket order."""
    parsed = dict(tickets)
    done = sum(ticket.status == TICKET_STATUS_DONE for ticket in parsed.values())
    failed = [entry for entry in entries
              if entry.kind == frontier.RUNNING and not parsed[entry.path].has_result_line]
    opened = [entry for entry in entries if entry not in failed]
    following = [entry.path.stem for entry in entries if entry.kind == frontier.START]
    return {'done': done,
            'failed': [entry.path.stem for entry in failed],
            'open': [entry.path.stem for entry in opened],
            'next': following}


def wave_lines(folder, home):
    """The five lines of the wave report for the unit folder; an error raises RecordError."""
    folder = Path(folder)
    counts = wave_counts(*frontier.read(folder))
    cost = worklog.cost_line(worklog.read_report(home, folder.resolve().name))
    return [f'{LABELS[0]}: {counts["done"]}',
            f'{LABELS[1]}: {counted(counts["failed"])}',
            f'{LABELS[2]}: {counted(counts["open"])}',
            f'{LABELS[3]}: {", ".join(counts["next"]) or "none"}',
            cost]


def run_status(args, environ):
    for line in wave_lines(args.folder, paths.resolve_home(args.home, environ)):
        print(line)
    return 0


def ledger_owners(folder):
    """[(seam name, owner paths)] of each line of the unit's seam ledger, read with the seams.py readers; none when
    the unit has no ledger."""
    text = seams.read_ledger(Path(folder) / SEAMS_FILE, missing_ok=True)
    found = []
    for body, _ in ticket.split_lines(text):
        fields = seams.line_fields(body)
        if fields:
            found.append((fields[0], [owner for owner, _, _ in seams.owner_groups(fields[1])]))
    return found


def names_either(path, owner):
    """True when seams.names_path takes one of the two for the end of the other: a ticket may name a file by a
    longer or a shorter path than the ledger does."""
    return seams.names_path(owner, path) or seams.names_path(path, owner)


def clash_reasons(startable, ledger):
    """One list of reasons per startable ticket, in order, why it cannot run beside another one: it shares a path
    with it, or edits an owner of a seam that another one edits too. `startable` is [(stem, touched paths)]."""
    reasons = [[] for _ in startable]
    for index, (_, touched) in enumerate(startable):
        for other, (other_stem, other_touched) in enumerate(startable):
            shared = [path for path in touched if path in other_touched]
            if other != index and shared:
                reasons[index].append(f'shares {", ".join(shared)} with {other_stem}')
    for name, owners in ledger:
        edited = [[owner for owner in owners if any(names_either(path, owner) for path in touched)]
                  for _, touched in startable]   # per ticket, the owners of this seam it touches
        editing = [index for index, found in enumerate(edited) if found]
        if len(editing) < 2:
            continue
        for index in editing:
            others = ', '.join(startable[other][0] for other in editing if other != index)
            reasons[index].append(f'edits seam owner {", ".join(edited[index])} ({name}), which {others} also edits')
    return reasons


def wave_step(startable, ledger):
    """The `wave` object for the startable tickets, [(stem, touched paths)] in frontier order. A ticket is `par`
    when it clashes with no other and lists a touched path; the wave is `parallel` only with two or more `par`
    tickets, and a lone one is `seq` (PARALLEL.md step 1). The size rule is not here: tickets carry no size."""
    reasons = clash_reasons(startable, ledger)
    picks = []
    for (stem, touched), found in zip(startable, reasons):
        if found:
            picks.append((stem, SEQ, '; '.join(found)))
        elif not touched:
            picks.append((stem, SEQ, 'lists no touched path'))
        else:
            picks.append((stem, PAR, 'shares no path or seam owner with the other startable tickets'))
    parallel = sum(pick == PAR for _, pick, _ in picks) >= 2
    if not parallel:
        picks = [(stem, SEQ, 'no other startable ticket can run beside it' if pick == PAR else why)
                 for stem, pick, why in picks]
    par = sum(pick == PAR for _, pick, _ in picks)
    return {'schema': SCHEMA, 'action': WAVE,
            'reason': f'{par} of {len(picks)} startable tickets can run in parallel'
                      + ('' if parallel else ', fewer than two'),
            'mode': PARALLEL if parallel else SEQUENTIAL,
            'tickets': [{'ticket': stem, 'pick': pick, 'reason': why} for stem, pick, why in picks]}


def question(stop, reason):
    return {'schema': SCHEMA, 'action': ASK_USER, 'stop': stop, 'reason': reason}


def next_step(folder, home, context):
    """The object `conduct next` prints for the unit folder: the context stop first (D-7), then what the frontier
    gives. A stop whose user_stops value is `ask` becomes `ask_user` naming it. An error of the unit (see
    frontier.read) or a user_stops problem of `ports.resolve` raises RecordError, as `ports` refuses it."""
    from . import progress   # a lazy import: progress.py imports this module at its top
    folder = Path(folder)
    tickets, entries = frontier.read(folder)
    resolution = ports.resolve(home, progress.start_folder(folder))
    if resolution.problems:
        raise RecordError('; '.join(resolution.problems))
    stops = {name: setting.value for name, setting in resolution.user_stops.items()}
    if context is not None and context >= CONTEXT_LIMIT:
        reason = f'the context is {context} tokens, {CONTEXT_LIMIT} or more'
        if stops[CONTEXT_STOP] == ASK:
            return question(CONTEXT_STOP, reason)
        return {'schema': SCHEMA, 'action': FRESH_SESSION, 'reason': reason}
    if not entries:
        return {'schema': SCHEMA, 'action': FINISH, 'reason': f'{folder.resolve().name}: every ticket is done'}
    parsed = dict(tickets)
    startable = [(entry.path.stem, parsed[entry.path].touches) for entry in entries if entry.kind == frontier.START]
    if not startable:
        return question(FRONTIER_STOP, 'no ticket can start: ' + '; '.join(entry.line for entry in entries))
    wave = wave_step(startable, ledger_owners(folder))
    if wave['mode'] == PARALLEL and stops[PARALLEL_PICK] == ASK:
        return question(PARALLEL_PICK, wave['reason'])
    return wave


def run_next(args, environ):
    if args.home_notice:   # set by cli.main; stdout holds only the JSON
        print(args.home_notice, file=sys.stderr)
    print(json.dumps(next_step(args.folder, paths.resolve_home(args.home, environ), args.context)))
    return 0
