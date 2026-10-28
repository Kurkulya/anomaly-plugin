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

from . import files, frontier, gitrepo, log, mr, paths, ports, records, scans, seams, ticket, worklog
from .constants import TICKET_STATUS_DONE, USER_STOP_VALUES, USER_STOPS

LABELS = ('done', 'failed', 'open', 'next', 'cost')   # the order of the lines
SCHEMA = 1
CONTEXT_LIMIT = 300000   # tokens: at this many or more the context stop applies (D-7)
WAVE, FRESH_SESSION, ASK_USER, FINISH, DONE = 'wave', 'fresh_session', 'ask_user', 'finish', 'done'   # the actions of `conduct next`
LOG_STAGE = 'conduct'   # the stage of conduct's log.md lines (`log add --stage conduct`); progress reads it too
FRESH_TEXT = 'fresh session'   # the text of the log.md line conduct's step 15 writes
PARALLEL, SEQUENTIAL, PAR, SEQ = 'parallel', 'sequential', 'par', 'seq'   # the mode of a wave, the pick of a ticket
PARALLEL_PICK, CONTEXT_STOP = 'parallel_pick', 'context_stop'   # the user stops conduct next decides (ports owns them)
if {PARALLEL_PICK, CONTEXT_STOP} - dict(USER_STOPS).keys():   # a rename in constants.USER_STOPS fails here, not at a lookup
    raise RuntimeError(f'conduct next decides the user stops {PARALLEL_PICK} and {CONTEXT_STOP}; '
                       'constants.USER_STOPS no longer names one of them')
IN_PROGRESS_STOP, FRONTIER_STOP = 'in_progress', 'frontier'   # the other two stops it names: no user stop covers them
_, ASK = USER_STOP_VALUES   # unpacked, so the words keep one owner (constants.py); a changed length fails here
SEAMS_FILE = 'seams.md'   # the seam ledger of a unit (seams.py)
READY_FIELD, STALE = 'ready', 'stale'   # the field of a `finish` whose mr.md Ready line is not its branch's tip (D-56)
CLEAR_SERVER = 'mcp__ccd_session_mgmt'   # the MCP server of the session clear tool (D-6)
CLEAR_TOOL = f'{CLEAR_SERVER}__clear_session'
CLEAR_FIELD, MISSING = 'clear_rule', 'missing'   # the last field of every object when no allow rule matches it (D-13)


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
                                        'ask_user, finish or done (writes nothing)')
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


def same_path(one, two):
    """True when two paths may be one file: equal, one a `/`-bounded end of the other (`loop/ports.py` and
    `plugins/x/loop/ports.py`), or one a folder the other is under (`skills/build/` and `skills/build/SKILL.md`);
    in either order."""
    short, long = sorted((one.rstrip('/'), two.rstrip('/')), key=len)
    return bool(short) and (short == long or long.endswith('/' + short) or long.startswith(short + '/'))


def touched_owners(owners, touched):
    """The owner paths of a ledger line that one of the touched paths is (same_path, either direction)."""
    return [owner for owner in owners if any(same_path(owner, path) for path in touched)]


def clash(ticket_touches, other, ledger):
    """Why a ticket cannot run beside `other`, one text each; none when it can. Both are (stem, touched paths). They
    clash on a shared path, and on a seam line when each touches an owner file of it (the same file or two)."""
    (_, touched), (other_stem, other_touched) = ticket_touches, other
    reasons = []
    shared = [path for path in touched if any(same_path(path, theirs) for theirs in other_touched)]
    if shared:
        reasons.append(f'shares {", ".join(shared)} with {other_stem}')
    for name, owners in ledger:
        mine, theirs = touched_owners(owners, touched), touched_owners(owners, other_touched)
        if not (mine and theirs):
            continue
        same = [owner for owner in mine if owner in theirs]
        if same:
            reasons.append(f'touches {", ".join(same)} of seam "{name}", which {other_stem} touches too')
        else:
            reasons.append(f'touches {", ".join(mine)} of seam "{name}", whose owner {", ".join(theirs)} '
                           f'{other_stem} touches')
    return reasons


def wave_step(startable, ledger):
    """The `wave` object for the startable tickets, [(stem, touched paths)] in frontier order. A ticket is `par`
    when it lists a touched path and clashes with no ticket already marked `par` (PARALLEL.md step 1); the others
    are `seq` and name the clash. The wave is `parallel` only with two or more `par` tickets; with fewer, every
    ticket is `seq`. The size rule is not here: tickets carry no size."""
    picks, chosen = [], []
    for found in startable:
        why = [text for other in chosen for text in clash(found, other, ledger)]
        if why:
            picks.append((found[0], SEQ, '; '.join(why)))
        elif not found[1]:
            picks.append((found[0], SEQ, 'lists no touched path'))
        else:
            picks.append((found[0], PAR, 'shares no path or seam owner with an earlier parallel ticket'))
            chosen.append(found)
    parallel = len(chosen) >= 2
    if not parallel:
        picks = [(stem, SEQ, 'no other startable ticket can run beside it' if pick == PAR else why)
                 for stem, pick, why in picks]
    reason = (f'{len(chosen)} of {len(picks)} startable tickets can run in parallel' if parallel
              else f'fewer than two of {len(picks)} startable tickets can run in parallel')
    return {'schema': SCHEMA, 'action': WAVE, 'reason': reason,
            'mode': PARALLEL if parallel else SEQUENTIAL,
            'tickets': [{'ticket': stem, 'pick': pick, 'reason': why} for stem, pick, why in picks]}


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


def clear_rule(repo):
    """`{clear_rule: missing}` when no allow rule of the repo's local settings file matches the session clear tool
    (scans.local_allow_rules, scans.allows_mcp_tool), else nothing; other settings files are not read (D-8)."""
    allowed = scans.allows_mcp_tool(scans.local_allow_rules(repo), CLEAR_SERVER, CLEAR_TOOL)
    return {} if allowed else {CLEAR_FIELD: MISSING}


def step_object(folder, repo, home, context):
    """The step for the unit folder, without clear_rule: the context stop first (D-7), or with no `context` a
    newest log.md line `fresh session` (D-67), then a ticket in progress (`ask_user`), then what the frontier gives;
    every ticket done is `done` when mr.md has a `Merged:` line equal to its `Ready:` line (`mr cleanup`, D-26) or
    its `Ready:` line names the tip of its branch (D-56), else `finish`, with `ready: stale` when the line names
    another commit or a missing branch; with the tickets left all waiting for a person, that line gives `done` too,
    before the frontier question, which adds `ready: stale` as `finish` does. With no MR to mark ready, `mr ready`
    still writes the line (D-56). A stop whose user_stops value is `ask` becomes `ask_user` naming it. An error of
    the unit (see frontier.read) or a user_stops or mr_lines problem (ports.checked) raises RecordError."""
    tickets, entries = frontier.read(folder)
    resolution = ports.checked(ports.resolve(home, repo))
    stops = {name: setting.value for name, setting in resolution.user_stops.items()}
    if context is not None and context >= CONTEXT_LIMIT:
        reason = f'the context is {context} tokens, {CONTEXT_LIMIT} or more'
        if stops[CONTEXT_STOP] == ASK:
            return question(CONTEXT_STOP, reason)
        return {'schema': SCHEMA, 'action': FRESH_SESSION, 'reason': reason}
    if context is None and (at := fresh_session_line(folder)) is not None:
        return {'schema': SCHEMA, 'action': FRESH_SESSION,
                'reason': f'the newest {log.FILE_NAME} line is the {LOG_STAGE} line "{FRESH_TEXT}"', 'at': at}
    running = [entry.path.stem for entry in entries if entry.kind == frontier.RUNNING]
    if running:
        many = len(running) > 1
        return question(IN_PROGRESS_STOP, f'{", ".join(running)} {"are" if many else "is"} in progress: confirm no '
                                          f'other session runs {"them" if many else "it"}, then resume '
                                          f'{"them" if many else "it"}')
    parsed = dict(tickets)
    stale = {}   # `ready: stale` on the finish or the frontier question of a unit whose Ready line is not on its tip
    if all(entry.kind == frontier.WAITING and parsed[entry.path].status in ticket.WAITS_FOR_PERSON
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
    startable = [(entry.path.stem, parsed[entry.path].touches) for entry in entries if entry.kind == frontier.START]
    if not startable:
        return question(FRONTIER_STOP, 'no ticket can start: ' + '; '.join(entry.line for entry in entries), **stale)
    wave = wave_step(startable, ledger_owners(folder))
    if wave['mode'] == PARALLEL and stops[PARALLEL_PICK] == ASK:
        return question(PARALLEL_PICK, wave['reason'], mode=wave['mode'], tickets=wave['tickets'])   # the checklist to show
    return wave


NO_LINES_ERROR = 'no lines for work unit'   # `report_error` of `conduct next` when the worklog has no line for the unit


def next_step(folder, home, context):
    """The object `conduct next` prints for the unit folder: its step_object, read with the repo progress.start_folder
    finds, then `report` (the wave_lines of the unit; with no worklog line for it `report` is None and `report_error`
    follows it, D-29; with a home file that is not UTF-8 `report_error` holds the error text), and then clear_rule's field as the last key (D-13); `schema` stays 1."""
    from . import progress   # a lazy import: progress.py imports this module at its top
    folder = Path(folder)
    repo = progress.start_folder(folder)
    step = step_object(folder, repo, home, context)
    try:
        report = {'report': wave_lines(folder, home)}
    except worklog.NoUnitLines:
        report = {'report': None, 'report_error': NO_LINES_ERROR}
    except files.RecordError as error:   # NoUnitLines is a RecordError, so it stays above; a home file that is not UTF-8
        report = {'report': None, 'report_error': str(error)}
    return {**step, **report, **clear_rule(repo)}


def run_next(args, environ):
    if args.home_notice:   # set by cli.main; stdout holds only the JSON
        print(args.home_notice, file=sys.stderr)
    print(json.dumps(next_step(args.folder, paths.resolve_home(args.home, environ), args.context)))
    return 0
