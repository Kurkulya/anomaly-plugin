"""`trace <unit>` (ADR-0123): write the recorded stages of one work unit and their agent runs as one OTLP JSON
trace file, `traces/<unit>.json` in the data folder, and print its counts, list-price dollars and path.

The steps are the unit, below it each ticket with a stage or an agent run to show, below each ticket (or the
unit, for a line that names none) its stages, one for each line of `work-units.jsonl` that gives one
(stage_step), and below a stage its agent runs; a run that no stage holds is directly below its ticket or the
unit. A ticket, or an ad-hoc unit (no line names a ticket, and no review is of a plan), also has its fix rounds
beside its stages (fix_rounds); a fix run is below its fix round only. With `--calls`, each model call and tool
call is a step below its agent run, or below its stage for the main window. Runs, model calls and tool calls come
from the transcripts, through the transcript importer of the host; a session with no readable transcript keeps its
stages only, and the output says so. With `--send`, the written trace is also posted to a viewer on this computer
(trace_send, ADR-0124); the address is checked before anything is read or written."""
import hashlib
import json
import math
import os
import re
from collections import Counter
from datetime import datetime

from . import paths, ports, privacy, records, trace_send, worklog
from .constants import TICKET_TIME_FORMAT, WORKLOG_REVIEW_STAGE
from .files import RecordError, dump
from .flags import plural
from .raised import NUMBER, RUNNER_TICKET, UNIT_NAME

LABEL = 'trace'
FOLDER = 'traces'
SERVICE = 'anomaly'
SPAN_KIND_INTERNAL = 1
SECOND = 10**9   # in nanoseconds
# the agent types whose run after a review is a fix run; the `implementer` port adds more
FIX_AGENTS = ('anomaly:fix', 'anomaly:implement')
PLAN_MODES = ('spec', 'tickets')   # the review modes that only a planned unit has
TICKET_FILE_PATH = re.compile(rf'(?<![\w-])\.anomaly[\\/](?P<unit>{UNIT_NAME.pattern})[\\/]tickets[\\/]'
                              rf'(?P<ticket>{NUMBER})-')
# a `Ticket:` line whose path RUNNER_TICKET does not take: a relative one, or one with a space
TICKET_LINE_PATH = re.compile(rf'Ticket:[^\n]*?{TICKET_FILE_PATH.pattern}')
# the field names of the input tokens (the cached ones included), output tokens and cache read tokens
RUN_TOKENS = ('gen_ai.usage.input_tokens', 'gen_ai.usage.output_tokens', 'gen_ai.usage.cache_read.input_tokens')
TOTAL_TOKENS = ('anomaly.input_tokens', 'anomaly.output_tokens', 'anomaly.cache_read_tokens')


def register(commands, common):
    command = commands.add_parser('trace', parents=[common],
                                  help='write the recorded stages of a work unit as one OTLP JSON trace file')
    command.add_argument('unit', help='the name of the work unit')
    command.add_argument('--calls', action='store_true', help='add each model call and each tool call as a step')
    command.add_argument('--send', nargs='?', const=trace_send.DEFAULT_ADDRESS, metavar='address',
                         help='also post the trace to a viewer on this computer (default: %(const)s)')
    command.set_defaults(handler=run_trace)


def nanos(value, second):
    """The UTC nanoseconds of the second `second` of the local minute `value` (TICKET_TIME_FORMAT)."""
    moment = datetime.strptime(value, TICKET_TIME_FORMAT).replace(second=second)
    return int(moment.timestamp()) * 10**9


def stage_step(row):
    """The step of a work-unit line, without its parent: from the first second of its start minute to the last
    second of its end minute. A line with no readable start lasts its end minute and is marked
    `anomaly.no_start`. None when the stage is not text, the ticket is given and is not text, or the line has no
    readable end or ends before it starts."""
    stage, ticket, started, ended = (row.get(key) for key in ('stage', 'ticket', 'started', 'ended'))
    if not (isinstance(stage, str) and isinstance(ticket, str | None) and records.is_ticket_time(ended)):
        return None
    attributes = {'anomaly.stage': stage}
    if not records.is_ticket_time(started):
        started, attributes['anomaly.no_start'] = ended, True
    start, end = nanos(started, 0), nanos(ended, 59)
    return None if end < start else {'name': stage, 'start': start, 'end': end, 'attributes': attributes}


def group_step(name, attributes, below):
    """A step that lasts from the first start to the last end of the steps `below`."""
    return {'name': name, 'start': min(step['start'] for step in below), 'end': max(step['end'] for step in below),
            'attributes': attributes}


def stage_list(rows):
    """`(row, step)` of each work-unit line that gives a stage, of every unit, in file order."""
    return [(row, step) for row in rows if (step := stage_step(row))]


def read_sessions(transcript, root, sessions):
    """The session_runs data of each session id of `sessions` whose main transcript is under `root` and can be read,
    by id; {} for a host with no transcript importer (`transcript` None)."""
    wanted = {session for session in sessions if isinstance(session, str)}
    found = {}
    if transcript is None:
        return found
    try:
        for _, main, subs in transcript.list_sessions(root):
            if main.stem in wanted:
                wanted.remove(main.stem)
                try:
                    found[main.stem] = transcript.session_runs(main, subs)
                except OSError:
                    pass   # no data for the session: the output counts it as missing
            if not wanted:
                break
    except OSError:
        pass   # no readable transcript folder: the sessions not read yet are missing
    return found


def named_ticket(message):
    """`(unit, ticket number)` of the `Ticket:` line of `message` (RUNNER_TICKET, else TICKET_LINE_PATH), else of the
    one ticket whose file path it names; None when it names none or several."""
    line = RUNNER_TICKET.search(message) or TICKET_LINE_PATH.search(message)
    if line:
        return line['unit'], line['ticket']
    named = set(TICKET_FILE_PATH.findall(message))
    return named.pop() if len(named) == 1 else None


def agent_ticket(agent, agents):
    """named_ticket of the first message of `agent`, else of the agent above it, up the chain of `agents` (by id)."""
    seen = set()
    while agent and agent['id'] not in seen:
        seen.add(agent['id'])
        found = named_ticket(agent['message'])
        if found:
            return found
        agent = agents.get(agent['parent'])
    return None


def to_nanos(epoch):
    """The UTC nanoseconds of the UTC seconds `epoch`, to the millisecond that transcript times have."""
    return round(epoch * 1000) * 10**6


def shortest_stage(stages, moment):
    """The shortest of the `(row, step)` `stages` that holds the nanosecond `moment`, up to the end of its last
    second; of equal lengths the later start, then the first. None when none holds it."""
    holding = [pair for pair in stages if pair[1]['start'] <= moment < pair[1]['end'] + SECOND]
    return min(holding, key=lambda pair: (pair[1]['end'] - pair[1]['start'], -pair[1]['start']), default=None)


def amounts(calls, names):
    """The token fields `names` and the `anomaly.cost_usd` of `calls`; no field for no call, and no dollars when no
    call has a price."""
    if not calls:
        return {}
    tokens = [call['tokens'] for call in calls]
    sums = (sum(t['input'] + t['cache_write'] + t['cache_read'] for t in tokens),
            sum(t['output'] for t in tokens), sum(t['cache_read'] for t in tokens))
    found = dict(zip(names, sums))
    prices = [call['dollars'] for call in calls if call['dollars'] is not None]
    if prices:
        found['anomaly.cost_usd'] = round(math.fsum(prices), 6)
    return found


def run_step(agent, run, number):
    """The step of the run `run` of `agent`, the `number`th of its agent type in its place."""
    attributes = {'gen_ai.operation.name': 'invoke_agent', 'gen_ai.agent.name': agent['type'],
                  'gen_ai.agent.id': agent['id']}
    if run['calls']:
        attributes['gen_ai.request.model'] = run['calls'][0]['model']
    attributes.update(amounts(run['calls'], RUN_TOKENS))
    return {'name': f'{agent["type"]} #{number}', 'start': to_nanos(run['start']), 'end': to_nanos(run['end']),
            'attributes': attributes}


def call_steps(parent, calls, tools):
    """The steps of the model calls `calls` and the tool calls `tools` below the step at the place `parent`."""
    steps = [{'name': call['model'], 'start': to_nanos(call['start']), 'end': to_nanos(call['end']),
              'attributes': {'gen_ai.operation.name': 'chat', 'gen_ai.request.model': call['model'],
                             **amounts([call], RUN_TOKENS)},
              'parent': parent} for call in calls]
    steps += [{'name': tool['name'], 'start': to_nanos(tool['start']), 'end': to_nanos(tool['end']),
               'attributes': {'gen_ai.operation.name': 'execute_tool', 'gen_ai.tool.name': tool['name']},
               'parent': parent} for tool in tools]
    return steps


def place_runs(unit, rows, stages, transcripts):
    """Where the agent runs of `transcripts` (session_runs data by session id) belong in `unit`: `(start, session id,
    agent, run, stage step or None, ticket number or None, has a place)` of each run that does not name another unit,
    in the order of start. A run has no place when it names no ticket and no stage holds it, in a session that does
    not hold lines of `unit` only."""
    own = [pair for pair in stages if pair[0].get('feature') == unit]
    placed = []
    for session, data in sorted(transcripts.items()):
        units = {row['feature'] for row in rows
                 if row.get('session') == session and isinstance(row.get('feature'), str)}
        agents = {agent['id']: agent for agent in data['agents']}
        for agent in data['agents']:
            named = agent_ticket(agent, agents)
            if named and named[0] != unit:
                continue
            candidates = [(row, step) for row, step in own
                          if (named is None or row.get('ticket') == named[1])
                          and (row['stage'] == WORKLOG_REVIEW_STAGE) == agent['reviewer']]
            for run in agent['runs']:
                found = shortest_stage(candidates, to_nanos(run['start']))
                if found:
                    stage, ticket = found[1], found[0].get('ticket')
                else:
                    stage, ticket = None, named[1] if named else None
                has_place = bool(found or named or units == {unit})
                placed.append((run['start'], session, agent, run, stage, ticket, has_place))
    return sorted(placed, key=lambda item: (item[0], item[1], item[2]['id']))


def main_calls(unit, stages, transcripts, kind):
    """The main-window calls of `kind` (`calls` for model calls, `tools` for tool calls) of `transcripts` that count
    for a stage of `unit`, by the id() of its step: each goes to the shortest stage of any unit that its session has
    a line of."""
    calls = {}
    for session, data in sorted(transcripts.items()):
        of_session = [pair for pair in stages if pair[0].get('session') == session]
        for call in data[kind]:
            found = shortest_stage(of_session, to_nanos(call['start']))
            if found and found[0].get('feature') == unit:
                calls.setdefault(id(found[1]), []).append(call)
    return calls


def fix_rounds(reviews, fixes):
    """`(step, runs)` of each fix round after the review steps `reviews`, given in the order of start; `fixes` holds
    by the id() of a review step the fix runs after it and the runs of the agents they started. A review with such
    runs gives a round that lasts as long as they do. A review with none that another review follows gives an
    estimated round: the gap between the two, of zero length when the first ends after the next one starts."""
    rounds = []
    for review, following in zip(reviews, [*reviews[1:], None]):
        runs, name = fixes.get(id(review), []), f'fix round {len(rounds) + 1}'
        if runs:
            rounds.append((group_step(name, {}, [step for step, _ in runs]), runs))
        elif following:
            gap = {'name': name, 'start': min(review['end'], following['start']), 'end': following['start'],
                   'attributes': {'anomaly.estimated': True}}
            rounds.append((gap, []))
    return rounds


def unit_steps(unit, rows, stages, transcripts, fix_agents, with_calls):
    """`(steps, calls, agents)` of the trace of `unit`, from the work-unit lines `rows`, their stage_list `stages`,
    the session_runs data `transcripts` and the agent types `fix_agents`, whose runs after a review are fix runs (a
    fix round also holds the runs of the agents that such a run started, at any depth): the steps, the unit first
    and each parent before its children (a child's `parent` is the place of its parent in the list), the model calls
    counted in them and the number of agents with a run among them. With `with_calls`, the steps also hold the
    call_steps of each run and of each stage's main-window calls. `stages` must hold a stage of `unit`."""
    tickets = {}   # ticket number, None for a line with no ticket -> its stage steps, then its fix-round steps
    for row, step in stages:
        if row.get('feature') == unit:
            tickets.setdefault(row.get('ticket'), []).append(step)
    lines = [row for row in rows if row.get('feature') == unit]
    planned = any(row.get('stage') == WORKLOG_REVIEW_STAGE and row.get('mode') in PLAN_MODES for row in lines)
    adhoc = worklog.is_adhoc(lines) and not planned
    reviews = {number: sorted((step for step in group if step['name'] == WORKLOG_REVIEW_STAGE),
                              key=lambda step: step['start'])
               for number, group in tickets.items() if number is not None or adhoc}
    ticket_of = {id(step): number for number, found in reviews.items() for step in found}

    in_step, in_ticket, fixes, numbers, agents = {}, {}, {}, Counter(), set()
    round_of = {}   # (session, agent id) -> the review whose fix round holds the agent's latest run so far, or None
    for start, session, agent, run, stage, ticket, has_place in place_runs(unit, rows, stages, transcripts):
        earlier = [step for step in reviews.get(ticket, []) if step['start'] < to_nanos(start)]
        review = round_of.get((session, agent['parent']))
        if not review and has_place and earlier and agent['type'] in fix_agents:
            review = earlier[-1]
        round_of[session, agent['id']] = review
        if not (review or has_place):
            continue
        if review:
            ticket = ticket_of[id(review)]   # a helper counts where it is shown, not where its message puts it
        numbers[ticket, agent['type']] += 1
        node = (run_step(agent, run, numbers[ticket, agent['type']]), run)
        if review:
            fixes.setdefault(id(review), []).append(node)
        elif stage:
            in_step.setdefault(id(stage), []).append(node)
        else:
            in_ticket.setdefault(ticket, []).append(node)
        agents.add((session, agent['id']))
    for number, found in reviews.items():
        for step, runs in fix_rounds(found, fixes):
            tickets[number].append(step)
            in_step[id(step)] = runs
    for number in sorted(number for number in in_ticket if number is not None):
        tickets.setdefault(number, [])

    main, steps, calls, below_unit = main_calls(unit, stages, transcripts, 'calls'), [None], [], []
    main_tools = main_calls(unit, stages, transcripts, 'tools')

    def add_run(step, run, parent):
        steps.append({**step, 'parent': parent})
        if with_calls:
            steps.extend(call_steps(len(steps) - 1, run['calls'], run['tools']))

    for number, group in tickets.items():
        parent, first, below = 0, len(calls), []
        if number is not None:
            parent = len(steps)
            steps.append(None)   # filled when all that is below the ticket is known
        for holder in group:
            place, own = len(steps), list(main.get(id(holder), []))
            steps.append(None)
            if with_calls:
                steps.extend(call_steps(place, own, main_tools.get(id(holder), [])))
            for step, run in in_step.get(id(holder), []):
                add_run(step, run, place)
                below.append(step)
                own += run['calls']
            steps[place] = {**holder, 'attributes': {**holder['attributes'], **amounts(own, TOTAL_TOKENS)},
                            'parent': parent}
            below.append(holder)
            calls += own
        if number is not None:
            for step, run in in_ticket.get(number, []):
                add_run(step, run, parent)
                below.append(step)
                calls += run['calls']
            attributes = {'anomaly.ticket': number, **amounts(calls[first:], TOTAL_TOKENS)}
            steps[parent] = {**group_step(f'ticket {number}', attributes, below), 'parent': 0}
        below_unit += below
    for step, run in in_ticket.get(None, []):
        add_run(step, run, 0)
        below_unit.append(step)
        calls += run['calls']
    steps[0] = group_step(unit, {'anomaly.unit': unit, **amounts(calls, TOTAL_TOKENS)}, below_unit)
    return steps, calls, len(agents)


def attribute(key, value):
    if isinstance(value, bool):
        return {'key': key, 'value': {'boolValue': value}}
    if isinstance(value, int):
        return {'key': key, 'value': {'intValue': str(value)}}
    return {'key': key, 'value': {'doubleValue' if isinstance(value, float) else 'stringValue': value}}


def trace_document(steps):
    """The OTLP JSON object of the steps of unit_steps. The trace id comes from everything the steps hold, and a
    step id from the trace id and the place of the step, so equal lines still give different ids."""
    trace_id = hashlib.sha256(dump(steps).encode('utf-8')).hexdigest()[:32]
    ids = [hashlib.sha256(f'{trace_id}:{place}'.encode('utf-8')).hexdigest()[:16] for place in range(len(steps))]
    spans = []
    for span_id, step in zip(ids, steps):
        parent = {'parentSpanId': ids[step['parent']]} if 'parent' in step else {}
        spans.append({'traceId': trace_id, 'spanId': span_id, **parent, 'name': step['name'],
                      'kind': SPAN_KIND_INTERNAL, 'startTimeUnixNano': str(step['start']),
                      'endTimeUnixNano': str(step['end']),
                      'attributes': [attribute(key, value) for key, value in step['attributes'].items()]})
    return {'resourceSpans': [{'resource': {'attributes': [attribute('service.name', SERVICE)]},
                               'scopeSpans': [{'scope': {'name': SERVICE}, 'spans': spans}]}]}


def write_trace(path, document):
    """Replace the trace file in one step, through a temporary file that only this run uses, so two runs at the
    same time never mix their bytes. A failed write or rename removes that file, when it can, and raises."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'{path.name}.{os.getpid()}-{os.urandom(8).hex()}.tmp')
    try:
        tmp.write_bytes((json.dumps(document, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def run_trace(args, environ):
    address = None if args.send is None else trace_send.check_address(args.send, LABEL)
    privacy.check_file_token(LABEL, 'unit', args.unit)
    home = paths.resolve_home(args.home, environ)
    rows = records.load_work_units(home)
    stages = stage_list(rows)
    # the sessions of the shown stages, each once; a value that is not text is a session with no transcript
    sessions = {dump(row.get('session')): row.get('session') for row, _ in stages if row.get('feature') == args.unit}
    if not sessions:
        raise RecordError(f'{LABEL}: no recorded stages for {args.unit}')
    resolution = ports.resolve(home, host=args.host, environ=environ)
    transcripts = read_sessions(resolution.host.transcript, paths.resolve_projects(None, environ), sessions.values())
    fix_agents = {*FIX_AGENTS,
                  *(value for line in resolution.ports if line.name == 'implementer' for value in line.values)}
    steps, calls, agents = unit_steps(args.unit, rows, stages, transcripts, fix_agents, args.calls)
    path = paths.resolve_data(args.data, environ, home) / FOLDER / f'{args.unit}.json'
    document = trace_document(steps)
    write_trace(path, document)
    tickets = sum('anomaly.ticket' in step['attributes'] for step in steps)
    shown = sum('anomaly.stage' in step['attributes'] for step in steps)
    missing = len(sessions) - len(transcripts)
    summary = f'trace {args.unit}: {plural(tickets, "ticket")}, {plural(shown, "stage")}, {plural(agents, "subagent")}'
    if transcripts:
        prices = [call['dollars'] for call in calls if call['dollars'] is not None]
        partial = 'at least ' if missing or len(prices) < len(calls) else ''
        summary += f' · {partial}${math.fsum(prices):,.2f}'
    print(summary)
    print(f'file: {path}')
    if address is not None:
        trace_send.send(document, address, LABEL)
        trace_id = document['resourceSpans'][0]['scopeSpans'][0]['spans'][0]['traceId']
        print(f'sent: {address} · trace id {trace_id}')
    estimated = sum('anomaly.estimated' in step['attributes'] for step in steps)
    if estimated:
        print(f'estimated: {plural(estimated, "fix round")}')
    if missing:
        print(f'missing: transcripts of {missing} of {plural(len(sessions), "session")}; their stages have no '
              'subagents')
    return 0
