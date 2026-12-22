"""conduct: the helpers of the `conduct` skill.

  conduct next <work unit folder> --json [--context <k>] [--running <NN,NN>] [--stopped <NN,NN>] [--red] [--inline]
               [--merged <NN>]          print the next step as one JSON object, read-only (see next_step)

A ticket starts when its own blockers are done and a place is free under the ticket limit (ADR-0109): the action
`start` lists the tickets to start now, and `wait` says why nothing can start beside the running ones (see
start_picks). `--running` names the tickets this conduct runs, `--stopped` those of them that wait for an answer;
`--red` says the integration tip is red; `--inline` says the tickets build in the main window, one at a time;
`--merged` names the ticket just merged and adds the field `merged_line` (see merged_line).

The stop report (`wave_lines`, included in `conduct next`'s `report` field) is, in this order (the label opens each line):

  done: <N>                            tickets with `Status: done`
  failed: <N> (<ticket>, ...)          tickets in progress with no `Result:` line (a run that stopped without a
                                       merge), and the `--stopped` tickets that are not done
  open: <N> (<ticket>, ...)            every other ticket that is not done and not failed: startable, blocked,
                                       waiting for a person, in progress with a `Result:` line, and the other
                                       `--running` ones; the three counts add up to the tickets
  next: <ticket>, ...                  the startable tickets (the `start` entries of frontier.classify) that
                                       `--running` does not name
  cost: ...                            the unit cost line (worklog.cost_line)
  conflict fixes: <n> of <m> merged tickets
                                       m: the done tickets; n: those of them that log.md names (conflict_fixes)

The names and the count of a group are `0` and no names when it is empty; `next` says `none` when nothing can
start. The ticket rules are the ones `frontier` uses (frontier.read); a ticket that frontier reports as an error
(no `Blocked by:` line, a blocker with no ticket file) ends the command with exit 2 and prints no line. The work
unit key of the cost line is the name of the folder, as in `worklog add`; a unit with no work-unit line has no cost
line (`worklog.NoUnitLines`).
"""
import argparse
import json
import sys
from pathlib import Path

from . import check, files, frontier, gitrepo, log, mr, paths, ports, profile, records, scans, seams, ticket, worklog
from .constants import TICKET_STATUS_DONE, USER_STOP_VALUES, USER_STOPS

LABELS = ('done', 'failed', 'open', 'next', 'cost', 'conflict fixes')   # the order of the lines
SCHEMA = 2
CONTEXT_LIMIT = 300000   # tokens: at this many or more the context stop applies (D-7)
START, WAIT, FRESH_SESSION = 'start', 'wait', 'fresh_session'   # the actions of `conduct next`,
ASK_USER, FINISH, DONE = 'ask_user', 'finish', 'done'           # these three too
LOG_STAGE = 'conduct'   # the stage of conduct's log.md lines (`log add --stage conduct`)
FRESH_TEXT = 'fresh session'   # the text of the log.md line conduct's step 15 writes
CONFLICT_PREFIX = 'conflict '   # opens the text of the log.md line `conflict <NN-slug>`
CONTEXT_STOP = 'context_stop'   # the user stop conduct next decides (ports owns it)
if CONTEXT_STOP not in dict(USER_STOPS):   # a rename in constants.USER_STOPS fails here, not at a lookup
    raise RuntimeError(f'conduct next decides the user stop {CONTEXT_STOP}; constants.USER_STOPS no longer names it')
IN_PROGRESS_STOP, FRONTIER_STOP = 'in_progress', 'frontier'   # the other stops it names: no user stop covers them,
RED_TIP_STOP, STOPPED_STOP = 'red_tip', 'stopped'             # nor these
_, ASK = USER_STOP_VALUES   # unpacked, so the words keep one owner (constants.py); a changed length fails here
SEAMS_FILE = 'seams.md'   # the seam ledger of a unit (seams.py)
READY_FIELD, STALE = 'ready', 'stale'   # the field of a `finish` whose mr.md Ready line is not its branch's tip (D-56)


def register(commands, common):
    command = commands.add_parser('conduct', help='the helpers of the conduct skill')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    following = actions.add_parser('next', parents=[common],
                                   help='print the next step of a work unit as one JSON object: start, wait, '
                                        'fresh_session, ask_user, finish or done (writes nothing)')
    following.add_argument('folder', help='the work-unit folder (holds tickets/)')
    following.add_argument('--json', action='store_true', required=True, help='print JSON (the only form)')
    following.add_argument('--context', type=records.count_option, metavar='<k>',
                           help=f'the tokens of context in use; {CONTEXT_LIMIT} or more stops for a fresh session, '
                                'once no running ticket goes on')
    following.add_argument('--running', type=running_option, default=(), metavar='<NN,NN>',
                           help='the numbers of the tickets this conduct runs; each counts as running until it is done')
    following.add_argument('--stopped', type=running_option, default=(), metavar='<NN,NN>',
                           help='the running tickets that wait for an answer; with one, no ticket starts')
    following.add_argument('--red', action='store_true', help='the integration tip is red: ask the user')
    following.add_argument('--inline', action='store_true',
                           help='tickets build in the main window: the ticket limit is 1')
    following.add_argument('--merged', type=merged_option, metavar='<NN>',
                           help='the number of the done ticket just merged; adds the field merged_line')
    following.set_defaults(handler=run_next, home_notice_in_report=True)   # cli.main does not print the notice


def merged_option(text):
    """The argparse type of `--merged`: one ticket number (records.is_ticket_number)."""
    if not records.is_ticket_number(text):
        raise argparse.ArgumentTypeError(f'a ticket number (NN), got: {text}')
    return text


def running_option(text):
    """The argparse type of `--running` and `--stopped`: ticket numbers (records.is_ticket_number) with `,` between
    them, each once."""
    numbers = text.split(',')
    if not all(map(records.is_ticket_number, numbers)):
        raise argparse.ArgumentTypeError(f'ticket numbers (NN) with commas between them, got: {text}')
    return tuple(dict.fromkeys(numbers))


def counted(names):
    """`<N> (<name>, ...)`, or just `0` for no names."""
    return f'{len(names)} ({", ".join(names)})' if names else '0'


def ticket_number(name):
    """The `NN` that opens a ticket's file name or `NN-slug` stem."""
    return check.TICKET_NUMBER.match(name).group(1)


def wave_counts(tickets, entries, running=(), stopped=()):
    """The ticket counts as data, from what `frontier.read` returns: `done` is a number; `failed`, `open` and `next`
    are lists of `NN-slug` stems in ticket order. `running` and `stopped` hold ticket numbers: a ticket that is not
    done counts as `failed` when `stopped` names it and as `open` when only `running` does, and neither is in
    `next`."""
    parsed = dict(tickets)
    done = sum(ticket.status == TICKET_STATUS_DONE for ticket in parsed.values())
    failed = [entry for entry in entries
              if ticket_number(entry.path.name) in stopped
              or (ticket_number(entry.path.name) not in running and entry.kind == frontier.RUNNING
                  and not parsed[entry.path].has_result_line)]
    opened = [entry for entry in entries if entry not in failed]
    following = [entry.path.stem for entry in entries
                 if entry.kind == frontier.START and ticket_number(entry.path.name) not in running]
    return {'done': done,
            'failed': [entry.path.stem for entry in failed],
            'open': [entry.path.stem for entry in opened],
            'next': following}


def conflict_fixes(folder):
    """The texts after `conflict ` on conduct's log.md lines: a ticket needed a conflict fix when its `NN-slug` is
    one of them."""
    return {text.removeprefix(CONFLICT_PREFIX) for _, stage, text in log.entries(folder)
            if stage == LOG_STAGE and text.startswith(CONFLICT_PREFIX)}


def merged_line(folder, merged, running, step):
    """`merged <NN-slug> · <done>/<all> done · running <NN, NN> · started <NN, NN>` for the ticket numbered
    `merged`, with ` (conflict fixed)` after the slug when it needed one (conflict_fixes). `running` lists the
    numbers of `running` whose ticket is not done, in ticket order; `started` those of the tickets of the action
    `start` in `step`, in its order; an empty part is left out."""
    tickets, _ = frontier.read(folder)
    done = [path.stem for path, parsed in tickets if parsed.status == TICKET_STATUS_DONE]
    stem = next(path.stem for path, _ in tickets if ticket_number(path.name) == merged)
    mark = ' (conflict fixed)' if stem in conflict_fixes(folder) else ''
    going = [ticket_number(path.name) for path, parsed in tickets
             if parsed.status != TICKET_STATUS_DONE and ticket_number(path.name) in running]
    started = [ticket_number(chosen['ticket']) for chosen in step.get('tickets', ())]   # only `start` has `tickets`
    parts = [f'merged {stem}{mark}', f'{len(done)}/{len(tickets)} done']
    parts += [f'{label} {", ".join(numbers)}' for label, numbers in (('running', going), ('started', started))
              if numbers]
    return ' · '.join(parts)


def wave_lines(folder, home, host=None, environ=None, running=(), stopped=()):
    """The six lines of the stop report for the unit folder, `running` and `stopped` as in wave_counts; an error
    raises RecordError."""
    folder = Path(folder)
    tickets, entries = frontier.read(folder)
    counts = wave_counts(tickets, entries, running, stopped)
    conflicts = conflict_fixes(folder)
    fixed = sum(parsed.status == TICKET_STATUS_DONE and path.stem in conflicts for path, parsed in tickets)
    env = {} if environ is None else environ
    host_name = paths.resolve_host(host, env, profile.default_host(profile.load_profile(home)))
    cost = worklog.cost_line(worklog.read_report(home, folder.resolve().name, host=host_name))
    return [f'{LABELS[0]}: {counts["done"]}',
            f'{LABELS[1]}: {counted(counts["failed"])}',
            f'{LABELS[2]}: {counted(counts["open"])}',
            f'{LABELS[3]}: {", ".join(counts["next"]) or "none"}',
            cost,
            f'{LABELS[5]}: {fixed} of {counts["done"]} merged tickets']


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


def same_path(one, two):
    """True when two paths may be one file: equal, one a `/`-bounded end of the other (`loop/ports.py` and
    `plugins/x/loop/ports.py`), or one a folder the other is under (`skills/build/` and `skills/build/SKILL.md`);
    in either order."""
    short, long = sorted((one.rstrip('/'), two.rstrip('/')), key=len)
    return bool(short) and (short == long or long.endswith('/' + short) or long.startswith(short + '/'))


def touched_owners(owners, touched):
    """The owner paths of a ledger line that one of the touched paths is (same_path, either direction)."""
    return [owner for owner in owners if any(same_path(owner, path) for path in touched)]


def shared_helpers(touched, other_touched, ledger):
    """The names of the seam lines whose owner files both lists of touched paths touch (the same file or two), in
    ledger order. A shared path that is no owner file does not count."""
    return [name for name, owners in ledger
            if touched_owners(owners, touched) and touched_owners(owners, other_touched)]


def chain_lengths(blockers):
    """{number: the length of the longest chain of unfinished tickets behind it}; `blockers` maps the number of each
    unfinished ticket to its blockers. The rounds are bounded by the number of tickets, so a blocker cycle ends."""
    lengths = dict.fromkeys(blockers, 0)
    for _ in blockers:
        for number, waits_on in blockers.items():
            for blocker in waits_on:
                if blocker in lengths:
                    lengths[blocker] = max(lengths[blocker], lengths[number] + 1)
    return lengths


def start_picks(startable, running, places, ledger):
    """(chosen, held): the startable tickets to start now beside the running ones, and why each held one cannot.
    Both lists are [(stem, touched paths)], `startable` in the order to take them and `running` in ticket order;
    `places` is what the ticket limit leaves free. A ticket is chosen, in that order, while a place is free and it
    shares no helper (shared_helpers) with a running or chosen ticket. One with no touched path is chosen only when nothing runs or is chosen, and then nothing else is;
    while a running one has no touched path nothing is chosen. `held` names those causes, not the lack of a place."""
    held = [f'{stem} is running and lists no path in Touches:, so nothing starts beside it'
            for stem, touched in running if not touched]
    chosen = []
    for stem, touched in startable:
        beside = running + chosen
        if not touched and beside:
            held.append(f'{stem} lists no path in Touches:, so it starts only alone')
            continue
        shared = [f'{stem} shares the helper of seam "{name}" with {other}'
                  for other, theirs in beside for name in shared_helpers(touched, theirs, ledger)]
        held += shared
        if not shared and len(chosen) < places and all(theirs for _, theirs in beside):
            chosen.append((stem, touched))
    return chosen, held


def question(stop, reason, **more):
    """An `ask_user` object; `more` are fields added after `reason`."""
    return {'schema': SCHEMA, 'action': ASK_USER, 'stop': stop, 'reason': reason, **more}


def ready_on_tip(folder, repo):
    """For the unit's mr.md `Ready: <sha> <branch>` line (`mr ready`, mr.ready_of): True when its sha is the local tip
    of that branch in `repo`, False when it is not (a moved tip or a missing branch), None with no such line."""
    ready = mr.ready_of(mr.read_state(folder / mr.STATE_FILE))
    if ready is None:
        return None
    sha, branch = ready
    return gitrepo.resolve_commit(repo, f'refs/heads/{branch}') == sha


def fresh_session_line(folder):
    """The time of the unit's newest log.md line when it is conduct's `fresh session` line, else None."""
    found = log.entries(folder)
    if found and found[-1][1:] == (LOG_STAGE, FRESH_TEXT):
        return found[-1][0]
    return None


def clear_rule(repo, host=None, environ=None):
    """Host-aware `clear_rule` status for `conduct next`; non-Claude hosts omit it."""
    return scans.clear_rule(repo, host=host, environ=environ)


def step_object(folder, repo, home, context, running=(), host=None, environ=None, stopped=(), red=False,
                inline=False, merged=None):
    """The step for the unit folder, without clear_rule. `running` and `stopped` hold ticket numbers: each named
    ticket that is not done counts as running, whatever its status, and takes a place under the ticket limit (1 with
    `inline` or on a host with no nested agents). A `running` number with no ticket file, then a `stopped` number
    that `running` does not hold, then a `merged` number that is not of a done ticket, raises RecordError before any
    step. Then the first that applies: `red` (`ask_user`);
    the context stop (D-7), which is `wait` while a running ticket is not stopped; with no `context` a newest log.md
    line `fresh session` (D-67); a ticket in progress that `running` does not name (`ask_user`); a stopped ticket,
    which starts nothing: `wait` while another running ticket goes on, else `ask_user`; then what the frontier gives.
    The tickets that can start beside the running ones give `start` (start_picks), the one with the longest chain
    behind it (chain_lengths) taken first and on a tie the lower number; with a running ticket and none to start the
    step is `wait`, its reason naming every cause. With none running, every ticket done is `done` when mr.md has a
    `Merged:` line equal to its `Ready:` line (`mr cleanup`, D-26) or its `Ready:` line names the tip of its branch (D-56), else `finish`, with `ready: stale` when the line names
    another commit or a missing branch; with the tickets left all waiting for a person, that line gives `done` too,
    before the frontier question, which adds `ready: stale` as `finish` does. With no MR to mark ready, `mr ready`
    still writes the line (D-56). A stop whose user_stops value is `ask` becomes `ask_user` naming it. An error of
    the unit (see frontier.read) or a problem ports.checked refuses (user_stops, mr_lines, ...) raises RecordError."""
    tickets, entries = frontier.read(folder)
    numbers = {path: ticket_number(path.name) for path, _ in tickets}
    unknown = [number for number in running if number not in numbers.values()]
    if unknown:
        raise files.RecordError(f'--running {", ".join(unknown)}: no ticket file in {folder / check.TICKETS_DIR}')
    not_running = [number for number in stopped if number not in running]
    if not_running:
        raise files.RecordError(f'--stopped {", ".join(not_running)}: not in --running')
    if merged is not None and not any(numbers[path] == merged and parsed.status == TICKET_STATUS_DONE
                                      for path, parsed in tickets):
        raise files.RecordError(f'--merged {merged}: not the number of a done ticket in {folder / check.TICKETS_DIR}')
    resolution = ports.checked(ports.resolve(home, repo, host=host, environ=environ))
    stops = {name: setting.value for name, setting in resolution.user_stops.items()}
    if red:
        return question(RED_TIP_STOP, 'the integration tip is red: no ticket starts or merges until it is fixed')
    named = [entry for entry in entries if numbers[entry.path] in running]   # entries hold no done ticket
    halted = [entry.path.stem for entry in named if numbers[entry.path] in stopped]
    if context is not None and context >= CONTEXT_LIMIT:
        reason = f'the context is {context} tokens, {CONTEXT_LIMIT} or more'
        going = [entry.path.stem for entry in named if entry.path.stem not in halted]
        if going:
            return {'schema': SCHEMA, 'action': WAIT,
                    'reason': f'{reason}: no ticket starts, and the fresh session waits for {", ".join(going)}'}
        if stops[CONTEXT_STOP] == ASK:
            return question(CONTEXT_STOP, reason)
        return {'schema': SCHEMA, 'action': FRESH_SESSION, 'reason': reason}
    if context is None and (at := fresh_session_line(folder)) is not None:
        return {'schema': SCHEMA, 'action': FRESH_SESSION,
                'reason': f'the newest {log.FILE_NAME} line is the {LOG_STAGE} line "{FRESH_TEXT}"', 'at': at}
    others = [entry for entry in entries if entry not in named]
    unnamed = [entry.path.stem for entry in others if entry.kind == frontier.RUNNING]
    if unnamed:
        many = len(unnamed) > 1
        return question(IN_PROGRESS_STOP, f'{", ".join(unnamed)} {"are" if many else "is"} in progress: confirm no '
                                          f'other session runs {"them" if many else "it"}, then resume '
                                          f'{"them" if many else "it"}')
    stopped_cause = (f'{", ".join(halted)} {"are" if len(halted) > 1 else "is"} stopped and '
                     f'{"wait" if len(halted) > 1 else "waits"} for an answer')
    if halted and len(halted) == len(named):
        return question(STOPPED_STOP, stopped_cause)
    parsed = dict(tickets)
    stale = {}   # `ready: stale` on the finish or the frontier question of a unit whose Ready line is not on its tip
    if not named and all(entry.kind == frontier.WAITING and parsed[entry.path].status in ticket.WAITS_FOR_PERSON
                         for entry in entries):   # every ticket is done, or the ones left wait for a person
        settled = f'{folder.resolve().name}: every ticket is done{" or waits for a person" if entries else ""}'
        state = mr.read_state(folder / mr.STATE_FILE)
        line = mr.ready_of(state)   # a Merged line counts only for the Ready value it was written for
        if line is not None and state.get(mr.MERGED_LABEL) == ' '.join(line):
            return {'schema': SCHEMA, 'action': DONE, 'reason': f'{settled} and the {mr.STATE_FILE} has a Merged line'}
        ready = ready_on_tip(folder, repo)
        if ready:
            return {'schema': SCHEMA, 'action': DONE,
                    'reason': f'{settled} and the {mr.STATE_FILE} Ready line names the branch tip'}
        stale = {} if ready is None else {READY_FIELD: STALE}
        if not entries:
            return {'schema': SCHEMA, 'action': FINISH, 'reason': settled, **stale}
    behind = chain_lengths({numbers[entry.path]: parsed[entry.path].blockers for entry in entries})
    startable = [(entry.path.stem, parsed[entry.path].touches)
                 for entry in sorted(others, key=lambda entry: -behind[numbers[entry.path]])   # stable: a tie keeps
                 if entry.kind == frontier.START]                                              # the lower number first
    nested = resolution.host.capabilities.nested_subagents
    places = (1 if inline or not nested else int(resolution.parallel_tickets.value)) - len(named)
    chosen, held = start_picks(startable, [(entry.path.stem, parsed[entry.path].touches) for entry in named],
                               0 if halted else places, ledger_owners(folder))   # a stopped ticket starts nothing
    if chosen:
        return {'schema': SCHEMA, 'action': START,
                'reason': f'{len(chosen)} of {len(startable)} startable tickets start now',
                'tickets': [{'ticket': stem, 'reason': start_reason(touched)} for stem, touched in chosen]}
    if not named:   # with nothing running, the first startable ticket is always chosen
        return question(FRONTIER_STOP, 'no ticket can start: ' + '; '.join(entry.line for entry in entries), **stale)
    causes = [stopped_cause] if halted else []
    causes += ['no free place'] if places <= 0 else []
    causes += [entry.line for entry in others if entry.kind == frontier.BLOCKED]
    causes += held
    causes += [entry.line for entry in others if entry.kind == frontier.WAITING]
    if not others:
        causes.append('no ticket left to start')
    return {'schema': SCHEMA, 'action': WAIT, 'reason': '; '.join(causes)}


def start_reason(touched):
    """Why start_picks chose a ticket with these touched paths."""
    if not touched:
        return 'its blockers are done; it lists no path in Touches:, so it starts alone'
    return 'its blockers are done and it shares no helper with a running or chosen ticket'


NO_LINES_ERROR = 'no lines for work unit'   # `report_error` of `conduct next` when the worklog has no line for the unit


def next_step(folder, home, context, running=(), host=None, environ=None, stopped=(), red=False, inline=False,
              merged=None):
    """The object `conduct next` prints for the unit folder: its step_object, read with the repo progress.start_folder
    finds, then `report` (the wave_lines of the unit; with no worklog line for it `report` is None and `report_error`
    follows it, D-29; with a file the report cannot read as UTF-8, `report_error` holds the error text), then
    `merged_line` (see merged_line) when `merged` is a ticket number, and then clear_rule's field as the last key
    (D-13)."""
    from . import progress   # a lazy import: progress.py imports this module at its top
    folder = Path(folder)
    repo = progress.start_folder(folder)
    env = {} if environ is None else environ
    host_name = paths.resolve_host(host, env, profile.default_host(profile.load_profile(home)))
    step = step_object(folder, repo, home, context, running, host=host_name, environ=env, stopped=stopped, red=red,
                       inline=inline, merged=merged)
    try:
        report = {'report': wave_lines(folder, home, host=host_name, environ=env, running=running, stopped=stopped)}
    except worklog.NoUnitLines:
        report = {'report': None, 'report_error': NO_LINES_ERROR}
    except files.RecordError as error:   # NoUnitLines is a RecordError, so it stays above; a file that is not UTF-8
        report = {'report': None, 'report_error': str(error)}
    line = {} if merged is None else {'merged_line': merged_line(folder, merged, running, step)}
    return {**step, **report, **line, **clear_rule(repo, host=host_name, environ=env)}


def run_next(args, environ):
    if args.home_notice:   # set by cli.main; stdout holds only the JSON
        print(args.home_notice, file=sys.stderr)
    print(json.dumps(next_step(args.folder, paths.resolve_home(args.home, environ), args.context,
                               args.running, host=args.host, environ=environ, stopped=args.stopped, red=args.red,
                               inline=args.inline, merged=args.merged)))
    return 0
