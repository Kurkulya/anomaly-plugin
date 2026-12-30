"""`held add` and `held close`: the held findings of a work unit, one line each in `held.md` (written only by these
commands). A review that holds a finding back adds a line with its kind, `fix` or `ask` (an `ask` line also carries
its reason); the finish ends each line with `fixed <sha>`, `dropped: <reason>`, `accepted: <reason>` or
`later: <text>`. An old line has no kind, and an old `open: <reason>` ending may be replaced once. `held close
--fixed` may also replace an `accepted:` or `later:` ending; a `fixed` or `dropped:` ending stays. Both commands write
nothing when a check fails."""
import re
from pathlib import Path

from . import files, privacy, records, ticket_lines
from .files import RecordError

HELD_FILE = 'held.md'
SEVERITIES = ('Low', 'Nit')
HELD_SEVERITIES = SEVERITIES + ('Medium',)   # Medium is held only with kind ask
FINISH_TICKET = 'finish'
KINDS = ('fix', 'ask')
ENDING = re.compile(r' · (?:fixed .+|dropped: .+|accepted: .+|later: .+|open: .+)$')   # what `held close` appends, and the old `open:`
OLD_OPEN = ' · open: '
ANSWERED = (' · accepted: ', ' · later: ')   # the endings of an owner's answer


def register(commands, common):
    command = commands.add_parser('held', help='the held findings of a work unit (held.md)')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    add = actions.add_parser('add', parents=[common],
                             help='append one held finding line to held.md, no line twice; prints the file path')
    add.add_argument('target', help='a work-unit folder (writes held.md in it)')
    add.add_argument('--ticket', required=True, help='the ticket number the finding belongs to, or finish')
    add.add_argument('--severity', required=True, help=' or '.join(SEVERITIES) + ', or Medium with --kind ask')
    add.add_argument('--lens', required=True, help='the review lens that raised the finding')
    add.add_argument('--at', required=True, metavar='PATH:LINE', help='where the finding is')
    add.add_argument('--problem', required=True, help='what is wrong, one line')
    add.add_argument('--fix', required=True, help='what would fix it, one line')
    add.add_argument('--kind', required=True, help='fix (the finish fixer can do it alone) or ask (anything else)')
    add.add_argument('--ask', metavar='REASON', help='why the owner must answer, one line; needed with --kind ask, refused with fix')
    add.set_defaults(handler=run_add)
    close = actions.add_parser('close', parents=[common],
                               help='end the n-th line of held.md with fixed, dropped, accepted or later; prints the file path')
    close.add_argument('target', help='a work-unit folder (holds held.md)')
    close.add_argument('number', type=int, help='the number of the line, counted from 1')
    ending = close.add_mutually_exclusive_group()   # not required here, so `--open` is reported as unknown first
    ending.add_argument('--fixed', metavar='SHA', help='the commit that fixed the finding')
    ending.add_argument('--dropped', metavar='REASON', help='why the finding is dropped, one line')
    ending.add_argument('--accepted', metavar='REASON', help='the owner\'s answer for accepting the finding, one line')
    ending.add_argument('--later', metavar='TEXT', help='the ticket or owner, the date and what is left, one line')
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
    if args.kind not in KINDS:
        raise RecordError(f'held add: --kind {args.kind} is refused; it is {" or ".join(KINDS)}')
    if args.severity == 'Medium' and args.kind == 'fix':
        raise RecordError('held add: --severity Medium is refused with --kind fix; a Medium is held only with --kind ask')
    if args.severity not in HELD_SEVERITIES:
        raise RecordError(f'held add: --severity {args.severity} is refused; it is {" or ".join(SEVERITIES)}, '
                          'or Medium with --kind ask')
    if (args.kind == 'ask') != (args.ask is not None):
        raise RecordError('held add: --ask is needed with --kind ask and refused with --kind fix')
    fields = {}
    for option in ('ticket', 'lens', 'at', 'problem', 'fix') + (('ask',) if args.kind == 'ask' else ()):
        fields[option] = records.require_one_line(f'held add: --{option}', getattr(args, option))
    if not re.fullmatch(rf'\d{{2}}|{FINISH_TICKET}', fields['ticket']):
        raise RecordError(f'held add: --ticket {fields["ticket"]} is refused; it is two digits or {FINISH_TICKET}')
    for option in fields:
        privacy.check_text('held add', f'--{option}', fields[option])
    line = (f'- {fields["ticket"]} · {args.severity} · {fields["lens"]} · {args.kind} · {fields["at"]}'
            f' — {fields["problem"]} — fix: {fields["fix"]}')
    if args.kind == 'ask':
        line += f' — ask: {fields["ask"]}'
    found = ENDING.search(line)
    if found:
        raise RecordError(f'held add: the line ends in an ending ({found.group().strip()}), which only '
                          'held close writes')
    files.check_single_link(path, 'held add')
    present = ticket_lines.split_lines(files.read_input(path, keep_bom=True)) if path.is_file() else []
    if any(ENDING.sub('', body) == line for body, _ in present):
        raise RecordError(f'held add: {HELD_FILE} already holds the line for: {fields["problem"]}')
    ending = ticket_lines.line_ending(present)
    separator = ending if present and not present[-1][1] else ''
    files.append_single_link(path, separator + line + ending, 'held add')
    print(path)
    return 0


def run_close(args, environ):
    path = require_folder(args.target, 'held close')
    text = None
    for option, form in (('fixed', ' · fixed {}'), ('dropped', ' · dropped: {}'), ('accepted', ' · accepted: {}'),
                         ('later', ' · later: {}')):
        value = getattr(args, option)
        if value is not None:
            text = form.format(records.require_one_line(f'held close: --{option}', value))
            privacy.check_text('held close', f'--{option}', value)
    if text is None:
        raise RecordError('held close: one of --fixed, --dropped, --accepted or --later is required')
    files.check_single_link(path, 'held close')
    present = ticket_lines.split_lines(files.read_input(path, keep_bom=True)) if path.is_file() else []
    if not 1 <= args.number <= len(present):
        raise RecordError(f'held close: {HELD_FILE} has no line {args.number} ({len(present)} lines)')
    if not present[args.number - 1][0].strip():
        raise RecordError(f'held close: line {args.number} of {HELD_FILE} is blank, not a held finding')
    found = ENDING.search(present[args.number - 1][0])
    replaced = (OLD_OPEN, *ANSWERED) if args.fixed is not None else OLD_OPEN
    if found and not found.group().startswith(replaced):
        raise RecordError(f'held close: line {args.number} of {HELD_FILE} already has an ending')
    if found:
        present[args.number - 1][0] = present[args.number - 1][0][:found.start()]
    present[args.number - 1][0] += text
    files.write_text_single_link(path, ticket_lines.join_lines(present), 'held close')
    print(path)
    return 0


# the shape `run_add` writes, no ending; the kind is absent in an old line, and an `ask` reason ends the `fix:` text
LINE = re.compile(rf'- (?P<ticket>.+?) · (?P<severity>{"|".join(HELD_SEVERITIES)}) · (?P<lens>.+?) · '
                  rf'(?:(?:{"|".join(KINDS)}) · )?(?P<place>.+?) — (?P<problem>.+) — fix: .+')


def fields(body):
    """`(ticket, severity, lens, place)` of a `held.md` line `body` without its ending, else None."""
    match = LINE.fullmatch(body)
    return match.group('ticket', 'severity', 'lens', 'place') if match else None


def unanswered(body):
    """Whether the line `body` ends `open:` or has no ending."""
    ending = ENDING.search(body)
    return ending is None or ending.group().startswith(OLD_OPEN)


def open_findings(lines):
    """(ticket, problem) of each line of `lines` ((body, ending) pairs) that ends `open:` or has no ending; a line
    of another shape gives (None, its body without the `- ` and the ending), so no open finding is hidden. A blank
    line gives nothing."""
    found = []
    for body, _ in lines:
        if unanswered(body):
            ending = ENDING.search(body)
            text = body[:ending.start()] if ending else body
            match = LINE.fullmatch(text)
            if match:
                found.append((match['ticket'], match['problem']))
            elif text.strip():
                found.append((None, text.strip().removeprefix('- ')))
    return found


def unanswered_numbers(lines):
    """The numbers, counted from 1, of the non-blank lines of `lines` ((body, ending) pairs) that end `open:` or have
    no ending: the lines `mr ready` refuses."""
    numbers = []
    for number, (body, _) in enumerate(lines, 1):
        if body.strip() and unanswered(body):
            numbers.append(number)
    return numbers


def answered_findings(lines):
    """(ticket, problem, answer) of each line of `lines` ((body, ending) pairs) that ends `accepted:` or `later:`,
    the answer being the ending without its ` · `; a line of another shape gives (None, its body without the `- ` and
    the ending, the answer), so no answered line is hidden."""
    found = []
    for body, _ in lines:
        ending = ENDING.search(body)
        if ending and ending.group().startswith(ANSWERED):
            answer = ending.group().removeprefix(' · ')
            text = body[:ending.start()]
            match = LINE.fullmatch(text)
            if match:
                found.append((match['ticket'], match['problem'], answer))
            elif text.strip():
                found.append((None, text.strip().removeprefix('- '), answer))
    return found
