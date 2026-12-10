"""`held add` and `held close`: the held findings of a work unit, one line each in `held.md` (written only by these
commands). A review that holds a Low or Nit finding back adds a line; the finish ends each line with `fixed <sha>`,
`dropped: <reason>` or `open: <reason>`. Both commands write nothing when a check fails."""
import re
from pathlib import Path

from . import files, privacy, records, ticket
from .files import RecordError

HELD_FILE = 'held.md'
SEVERITIES = ('Low', 'Nit')
ENDING = re.compile(r' · (?:fixed .+|dropped: .+|open: .+)$')   # what `held close` appends to a line


def register(commands, common):
    command = commands.add_parser('held', help='the held Low and Nit findings of a work unit (held.md)')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    add = actions.add_parser('add', parents=[common],
                             help='append one held finding line to held.md, no line twice; prints the file path')
    add.add_argument('target', help='a work-unit folder (writes held.md in it)')
    add.add_argument('--ticket', required=True, help='the ticket number the finding belongs to')
    add.add_argument('--severity', required=True, help=' or '.join(SEVERITIES))
    add.add_argument('--lens', required=True, help='the review lens that raised the finding')
    add.add_argument('--at', required=True, metavar='PATH:LINE', help='where the finding is')
    add.add_argument('--problem', required=True, help='what is wrong, one line')
    add.add_argument('--fix', required=True, help='what would fix it, one line')
    add.set_defaults(handler=run_add)
    close = actions.add_parser('close', parents=[common],
                               help='end the n-th line of held.md with fixed, dropped or open; prints the file path')
    close.add_argument('target', help='a work-unit folder (holds held.md)')
    close.add_argument('number', type=int, help='the number of the line, counted from 1')
    ending = close.add_mutually_exclusive_group(required=True)
    ending.add_argument('--fixed', metavar='SHA', help='the commit that fixed the finding')
    ending.add_argument('--dropped', metavar='REASON', help='why the finding is dropped, one line')
    ending.add_argument('--open', metavar='REASON', help='why the finding stays open, one line')
    close.set_defaults(handler=run_close)


def require_folder(target, command):
    from . import mr   # mr imports held at module level, so held imports it here
    if not Path(target).is_dir():
        raise RecordError(f'{command}: {target} is not a work-unit folder that exists')
    try:
        mr.locate(target)
    except RecordError as error:
        raise RecordError(f'{command}: {error}') from None
    return Path(target) / HELD_FILE


def run_add(args, environ):
    path = require_folder(args.target, 'held add')
    if args.severity not in SEVERITIES:
        raise RecordError(f'held add: --severity {args.severity} is refused; it is {" or ".join(SEVERITIES)}')
    fields = {}
    for option in ('ticket', 'lens', 'at', 'problem', 'fix'):
        fields[option] = records.require_one_line(f'held add: --{option}', getattr(args, option))
    if not re.fullmatch(r'\d{2}', fields['ticket']):
        raise RecordError(f'held add: --ticket {fields["ticket"]} is refused; it is two digits')
    for option in fields:
        privacy.check_text('held add', f'--{option}', fields[option])
    line = (f'- {fields["ticket"]} · {args.severity} · {fields["lens"]} · {fields["at"]} — {fields["problem"]}'
            f' — fix: {fields["fix"]}')
    found = ENDING.search(line)
    if found:
        raise RecordError(f'held add: the line ends in an ending ({found.group().strip()}), which only '
                          'held close writes')
    files.check_single_link(path, 'held add')
    present = ticket.split_lines(files.read_input(path, keep_bom=True)) if path.is_file() else []
    if any(ENDING.sub('', body) == line for body, _ in present):
        raise RecordError(f'held add: {HELD_FILE} already holds the line for: {fields["problem"]}')
    ending = ticket.line_ending(present)
    separator = ending if present and not present[-1][1] else ''
    files.append_single_link(path, separator + line + ending, 'held add')
    print(path)
    return 0


def run_close(args, environ):
    path = require_folder(args.target, 'held close')
    if args.fixed is not None:
        text = f' · fixed {records.require_one_line("held close: --fixed", args.fixed)}'
        privacy.check_text('held close', '--fixed', args.fixed)
    elif args.dropped is not None:
        text = f' · dropped: {records.require_one_line("held close: --dropped", args.dropped)}'
        privacy.check_text('held close', '--dropped', args.dropped)
    else:
        text = f' · open: {records.require_one_line("held close: --open", args.open)}'
        privacy.check_text('held close', '--open', args.open)
    files.check_single_link(path, 'held close')
    present = ticket.split_lines(files.read_input(path, keep_bom=True)) if path.is_file() else []
    if not 1 <= args.number <= len(present):
        raise RecordError(f'held close: {HELD_FILE} has no line {args.number} ({len(present)} lines)')
    if not present[args.number - 1][0].strip():
        raise RecordError(f'held close: line {args.number} of {HELD_FILE} is blank, not a held finding')
    if ENDING.search(present[args.number - 1][0]):
        raise RecordError(f'held close: line {args.number} of {HELD_FILE} already has an ending')
    present[args.number - 1][0] += text
    files.write_text_single_link(path, ticket.join_lines(present), 'held close')
    print(path)
    return 0


# the shape `run_add` writes, no ending
LINE = re.compile(rf'- (.+?) · (?:{"|".join(map(re.escape, SEVERITIES))}) · .+? · .+? — (.+) — fix: .+')


def open_findings(lines):
    """(ticket, problem) of each line of `lines` ((body, ending) pairs) that ends `open:` or has no ending; a line
    of another shape gives (None, its body without the `- ` and the ending), so no open finding is hidden. A blank
    line gives nothing."""
    found = []
    for body, _ in lines:
        ending = ENDING.search(body)
        if ending is None or ending.group().startswith(' · open: '):
            text = body[:ending.start()] if ending else body
            match = LINE.fullmatch(text)
            if match:
                found.append((match.group(1), match.group(2)))
            elif text.strip():
                found.append((None, text.strip().removeprefix('- ')))
    return found
