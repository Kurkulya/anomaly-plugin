"""`trace <unit>` (ADR-0123): write the recorded stages of one work unit as one OTLP JSON trace file,
`traces/<unit>.json` in the data folder, and print its counts and path.

The steps are the unit, below it each ticket with a stage to show, and below each ticket (or the unit, for a
line that names none) its stages, one for each line of `work-units.jsonl` that gives one (stage_step)."""
import hashlib
import json
import os
from datetime import datetime

from . import paths, privacy, records
from .constants import TICKET_TIME_FORMAT
from .files import RecordError, dump
from .flags import plural

LABEL = 'trace'
FOLDER = 'traces'
SERVICE = 'anomaly'
SPAN_KIND_INTERNAL = 1


def register(commands, common):
    command = commands.add_parser('trace', parents=[common],
                                  help='write the recorded stages of a work unit as one OTLP JSON trace file')
    command.add_argument('unit', help='the name of the work unit')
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


def unit_steps(unit, rows):
    """The steps of the trace of `unit` from the work-unit lines `rows`, the unit first and each parent before its
    children; a child's `parent` is the place of its parent in the list. [] when no line of the unit gives a stage."""
    stages = {}   # ticket number, None for a line with no ticket -> its stage steps
    for row in rows:
        step = stage_step(row) if row.get('feature') == unit else None
        if step:
            stages.setdefault(row.get('ticket'), []).append(step)
    if not stages:
        return []
    steps = [group_step(unit, {'anomaly.unit': unit}, [step for group in stages.values() for step in group])]
    for number, group in stages.items():
        parent = 0
        if number is not None:
            parent = len(steps)
            steps.append({**group_step(f'ticket {number}', {'anomaly.ticket': number}, group), 'parent': 0})
        steps += [{**step, 'parent': parent} for step in group]
    return steps


def attribute(key, value):
    return {'key': key, 'value': {'boolValue' if isinstance(value, bool) else 'stringValue': value}}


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
    same time never mix their bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'{path.name}.{os.getpid()}-{os.urandom(8).hex()}.tmp')
    tmp.write_bytes((json.dumps(document, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))
    os.replace(tmp, path)


def run_trace(args, environ):
    privacy.check_file_token(LABEL, 'unit', args.unit)
    home = paths.resolve_home(args.home, environ)
    steps = unit_steps(args.unit, records.load_work_units(home))
    if not steps:
        raise RecordError(f'{LABEL}: no recorded stages for {args.unit}')
    path = paths.resolve_data(args.data, environ, home) / FOLDER / f'{args.unit}.json'
    write_trace(path, trace_document(steps))
    tickets = sum('anomaly.ticket' in step['attributes'] for step in steps)
    stages = sum('anomaly.stage' in step['attributes'] for step in steps)
    print(f'trace {args.unit}: {plural(tickets, "ticket")}, {plural(stages, "stage")}, {plural(0, "subagent")}')
    print(f'file: {path}')
    return 0
