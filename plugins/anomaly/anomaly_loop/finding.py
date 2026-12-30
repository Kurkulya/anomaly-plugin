"""`finding add` and `finding list`: the findings fixed at a ticket, one line each in `findings.md` (written only by
`finding add`), and a capped, ordered read of it for a brief. `finding add` writes nothing when a check fails."""
import re
from pathlib import Path

from . import files, held, privacy, records, ticket_lines
from .files import RecordError

FINDINGS_FILE = 'findings.md'
SEVERITIES = ('Medium', 'Low', 'Nit')
# the shape `run_add` writes
LINE = re.compile(rf'- (?P<ticket>\d{{2}}) · (?P<severity>{"|".join(SEVERITIES)}) · (?P<lens>.+?) · (?P<place>.+?) — .+')


def fields(body):
    """`(ticket, severity, lens, place)` of a `findings.md` line `body` of the shape `run_add` writes, else None."""
    match = LINE.fullmatch(body)
    return match.group('ticket', 'severity', 'lens', 'place') if match else None


def register(commands, common):
    command = commands.add_parser('finding', help='the fixed findings of a work unit (findings.md)')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    add = actions.add_parser('add', parents=[common],
                             help='append one fixed finding line to findings.md, no line twice; prints the file path')
    add.add_argument('target', help='a work-unit folder (writes findings.md in it)')
    add.add_argument('--ticket', required=True, help='the ticket number the finding was fixed at, two digits')
    add.add_argument('--severity', required=True, help=' or '.join(SEVERITIES))
    add.add_argument('--lens', required=True, help='the review lens that raised the finding')
    add.add_argument('--at', required=True, metavar='PATH:LINE', help='where the finding was')
    add.add_argument('--problem', required=True, help='what was wrong, one line')
    add.set_defaults(handler=run_add)
    listing = actions.add_parser('list', parents=[common],
                                 help='print at most --limit lines of findings.md for a brief: Medium first, then the newest')
    listing.add_argument('target', help='a work-unit folder (holds findings.md)')
    listing.add_argument('--limit', help='the most lines to print, a whole number of 1 or more')
    listing.set_defaults(handler=run_list)


def findings_path(target, command):
    # require_folder returns the unit's held.md path; its parent is the work-unit folder
    return held.require_folder(target, command).parent / FINDINGS_FILE


def run_add(args, environ):
    path = findings_path(args.target, 'finding add')
    if args.severity not in SEVERITIES:
        raise RecordError(f'finding add: --severity {args.severity} is refused; it is {", ".join(SEVERITIES[:-1])} or {SEVERITIES[-1]}')
    fields = {}
    for option in ('ticket', 'lens', 'at', 'problem'):
        fields[option] = records.require_one_line(f'finding add: --{option}', getattr(args, option))
    if not re.fullmatch(r'\d{2}', fields['ticket']):
        raise RecordError(f'finding add: --ticket {fields["ticket"]} is refused; it is two digits')
    for option in fields:
        privacy.check_text('finding add', f'--{option}', fields[option])
    line = f'- {fields["ticket"]} · {args.severity} · {fields["lens"]} · {fields["at"]} — {fields["problem"]}'
    files.check_single_link(path, 'finding add')
    present = ticket_lines.split_lines(files.read_input(path, keep_bom=True)) if path.is_file() else []
    if any(body == line for body, _ in present):
        raise RecordError(f'finding add: {FINDINGS_FILE} already holds the line for: {fields["problem"]}')
    ending = ticket_lines.line_ending(present)
    separator = ending if present and not present[-1][1] else ''
    files.append_single_link(path, separator + line + ending, 'finding add')
    print(path)
    return 0


def run_list(args, environ):
    path = findings_path(args.target, 'finding list')
    if args.limit is None or not re.fullmatch(r'[0-9]+', args.limit) or int(args.limit) < 1:
        raise RecordError('finding list: --limit is required and is a whole number of 1 or more')
    if not Path(path).is_file():
        return 0
    found = []
    for body, _ in reversed(ticket_lines.split_lines(files.read_input(path))):   # newest first
        match = LINE.fullmatch(body)
        if match:
            found.append((match['severity'] != 'Medium', body))
    found.sort(key=lambda item: item[0])   # stable: Medium first, each group keeps newest first
    for _, body in found[:int(args.limit)]:
        print(body)
    return 0
