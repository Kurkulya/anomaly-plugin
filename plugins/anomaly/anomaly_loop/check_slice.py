"""check_slice: the checks of a work unit's tickets, their build plan and the light-path draft, behind `check slice`
(`check` registers the command and prints the result).

  slice       exit 1 when the tickets of a work unit cannot be run by build; what is wrong in the
              `tickets/NN-slug.md` files and stories.md is an error or a warning, as listed below

Errors:
- stories.md is missing;
- an AC of stories.md is in no ticket's `Covers:`;
- an AC names a `reference/<file>` or `explore/<file>` path that is not a file of the unit folder;
- a `Status:` line is missing, holds no status word, or says `ready-for-human` with no reason;
- a `Blocked by:` line is missing, empty or unreadable;
- a blocker has no reason in parentheses right after it, a blank one, or one that holds a parenthesis;
- a blocker has no ticket file, or the blockers make a cycle;
- a `Covers:`, `Tests:` or key line is missing or empty;
- a `Model:` line is empty or names no implementer role (the line is optional);
- a line holds a `path:NN` anchor. Not checked: fenced code blocks, copied `- D-n:` and `- T-n:` lines, the indented
  Amended lines under them, and a match right after `://` or `@`.

Warnings only:
- a ticket is over 5 KB, the copied lines not counted;
- a ticket's `Touches:` names `README.md` or the glossary file (the profile's `glossary_file`, CONTEXT.md by default)
  and none of its `Covers:` ACs is a `docs` AC;
- a ticket's `Size:` line is missing, is not in the `~<n> lines` shape, or is outside 100-400 with no reason. No such
  warning for a `ready-for-human` ticket, or one that covers at least one AC, all of them `docs` or `look`.

A folder that is not there, or a ticket, stories.md or seams.md that is not UTF-8 text, is refused: one `anomaly:`
line and exit 2.

The plan lines are printed only when there is no error and the folder has a ticket file: `at the start:`, then
`after <blockers>:` lines, then `<NN> waits for <NN> (same helper: <names>)` lines, then one `critical path:` line.

`ticket_cli` uses `draft_errors` and `draft_warnings` for a light-path draft (`ticket adhoc --from`). `draft_errors`
refuses a draft with no title heading; a missing or bad `Status:`, or one other than `ready-for-agent`; a missing,
empty or unreadable `Blocked by:`, or one that names a ticket; a missing or empty `Covers:`, `Tests:` or `Repro:`;
a bad `Model:`; no AC checkbox; a missing or bad `## Hypotheses` section; or a line that the CLI writes later.
`draft_warnings` only warns, on a shell operator in `Repro:`.
"""
import re
from itertools import combinations
from pathlib import PurePosixPath

from . import check_stories, seams, ticket, ticket_lines
from .constants import (GLOSSARY_FILE_CORE, KEY_LINE_CORE, TICKET_STATUS_DONE, TICKET_STATUS_HUMAN,
                        TICKET_STATUS_IN_PROGRESS, TICKET_STATUS_NEEDS_INFO, TICKET_STATUS_READY,
                        TICKET_STATUS_WONTFIX)
from .graph import blocker_cycle, chain_lengths
from .units import TICKET_NUMBER, read_optional


SLICE_WARN_BYTES = 5 * 1024
STATUS_WORDS = (TICKET_STATUS_READY, TICKET_STATUS_HUMAN, TICKET_STATUS_NEEDS_INFO, TICKET_STATUS_WONTFIX,
                TICKET_STATUS_IN_PROGRESS, TICKET_STATUS_DONE)
HUMAN_STATUS = re.compile(rf'{re.escape(TICKET_STATUS_HUMAN)} \(.+\)')


def line_anchor(body):
    """The first path:NN in a line that does not follow `://` or `@`, or None."""
    for match in check_stories.LINE_ANCHOR.finditer(body):
        if not body.endswith(check_stories.HOST_PREFIXES, 0, match.start()):
            return match
    return None


# The shapes below are the exact text of the Ticket block in docs/formats.md.
STATUS_SHAPE = 'Status: ready-for-agent | ready-for-human (<why>)'
BLOCKED_SHAPE = 'Blocked by: none | 01 (<reason>), 03 (<reason>)'
COVERS_SHAPE = 'Covers: AC-2, AC-5 | none'
SIZE_LINE = re.compile(r'~(\d+) lines(?: — (.+))?')   # the value of `Size:` (shape: plugins/anomaly/docs/formats.md); group 2: the reason
SIZE_MIN, SIZE_MAX = 100, 400   # the band of the `Size:` number, both ends inside
TESTS_SHAPE = 'Tests: <levels>'
MODEL_SHAPE = 'Model: ' + ' | '.join(ticket.IMPLEMENTER_ROLES)   # the line is optional
KEY_VALUE_SHAPE = '<key> | no-ticket'   # the value of the key line, whatever the line is called
TOUCHES_SHAPE = 'Touches: <paths and symbols, new ones marked, no line numbers>'
REPRO_SHAPE = 'Repro: <command>'
HYPOTHESES_SHAPE = '1. <hypothesis>: confirmed | refuted, probe <output>'
HYPOTHESES_HEADING = re.compile(r'##\s+Hypotheses\s*$', re.IGNORECASE)
NUMBERED_ITEM = re.compile(r'\d+\.\s+\S')
RESULT_WORD = re.compile(r':\s*(?:confirmed|refuted)\b', re.IGNORECASE)
PROBE_WORD = re.compile(r'\bprobe\b', re.IGNORECASE)
HYPOTHESES_MIN, HYPOTHESES_MAX = 3, 5
CLI_LINES = ('Result', 'Metrics', 'Built', 'Reviewed', 'Verified', 'Green', 'Red', 'Red-changed', 'Proof')   # written later by the CLI


def status_errors(lines, parsed):
    """(line number, message) pairs for a missing or wrong `Status:` line."""
    if not ticket_lines.find_lines(lines, 'Status'):
        return [(1, f'no Status: line ({STATUS_SHAPE})')]
    raw = ticket_lines.value_of(lines, 'Status')
    if parsed.status not in STATUS_WORDS:
        return [(ticket_lines.where(lines, 'Status'),
                 f'Status: "{raw}" is not a status word ({", ".join(STATUS_WORDS)})')]
    if parsed.status == TICKET_STATUS_HUMAN and not HUMAN_STATUS.fullmatch(raw):
        return [(ticket_lines.where(lines, 'Status'), f'Status: "{raw}" gives no reason ({STATUS_SHAPE})')]
    return []


def reason_problems(value):
    """The problem of each blocker number in a `Blocked by:` value that has no good reason: a `(...)` group
    right after the number, not blank and with no parenthesis inside. A number inside a group is not a blocker.
    A `)` that closes nothing, between a blocker and the next one, counts as a parenthesis of its reason."""
    groups, opened, strays = {}, [], []   # groups: where each outermost closed group starts -> where it ends
    for index, char in enumerate(value):
        if char == '(':
            opened.append(index)
        elif char == ')' and opened:
            start = opened.pop()
            if not opened:
                groups[start] = index
        elif char == ')':
            strays.append(index)
    blockers = [match for match in ticket_lines.BLOCKER_NUMBER.finditer(value)
                if not any(start < match.start() < end for start, end in groups.items())]
    limits = [match.start() for match in blockers[1:]] + [len(value)]
    problems = []
    for match, limit in zip(blockers, limits):
        number, start = match.group(1), len(value) - len(value[match.end():].lstrip())
        end = groups.get(start)
        if end is None:
            problems.append(f'blocker {number} has no reason in parentheses right after it')
        elif not value[start + 1:end].strip():
            problems.append(f'the reason of blocker {number} is empty')
        elif any(char in '()' for char in value[start + 1:end]) or any(end < stray < limit for stray in strays):
            problems.append(f'the reason of blocker {number} holds a parenthesis')
    return problems


def blocked_errors(lines, parsed, empty_is_error=False, need_reasons=False):
    """(line number, message) pairs for a missing or unreadable `Blocked by:` line. With `empty_is_error`
    an empty value is reported as empty, not as unreadable. With `need_reasons` each blocker also needs its
    reason (reason_problems), and those problems are reported in place of the unreadable one."""
    if not parsed.has_blocked_line:
        return [(1, f'no Blocked by: line ({BLOCKED_SHAPE})')]
    if empty_is_error and not parsed.blocked_by.strip():
        return [(ticket_lines.where(lines, 'Blocked by'), f'Blocked by: is empty ({BLOCKED_SHAPE})')]
    problems = reason_problems(parsed.blocked_by) if need_reasons else []
    if problems:
        return [(ticket_lines.where(lines, 'Blocked by'), f'Blocked by: {problem} ({BLOCKED_SHAPE})')
                for problem in problems]
    if parsed.blockers_unreadable:
        return [(ticket_lines.where(lines, 'Blocked by'),
                 f'Blocked by: "{parsed.blocked_by}" {ticket_lines.BLOCKED_UNREADABLE} '
                 f'({BLOCKED_SHAPE})')]
    return []


def key_errors(lines, keys):
    """(line number, message) pairs for each `(key, shape)` whose line is missing or empty."""
    errors = []
    for key, shape in keys:
        if not ticket_lines.find_lines(lines, key):
            errors.append((1, f'no {key}: line ({shape})'))
        elif not ticket_lines.value_of(lines, key).strip():
            errors.append((ticket_lines.where(lines, key), f'{key}: is empty ({shape})'))
    return errors


def model_errors(lines, parsed):
    """(line number, message) pairs for a `Model:` line that is empty or names no implementer role. The line
    is optional: a ticket without it runs on `implement`."""
    if not ticket_lines.find_lines(lines, 'Model'):
        return []
    errors = key_errors(lines, (('Model', MODEL_SHAPE),))
    if parsed.model.strip() and parsed.model not in ticket.IMPLEMENTER_ROLES:
        errors.append((ticket_lines.where(lines, 'Model'),
                       f'Model: "{parsed.model}" is not an implementer role ({MODEL_SHAPE})'))
    return errors


def ticket_errors(name, text, parsed, folder, graph, key_line=KEY_LINE_CORE):
    """Errors for one ticket file: the missing or wrong lines, a blocker with no good reason, an unresolved
    blocker, a line anchor. The key line is the `key_line` line.
    Fills `graph` with the resolved blockers of the ticket, keyed by its number."""
    lines = ticket_lines.split_lines(text)
    errors = [f'{name}:{number}: {message}'
              for number, message in status_errors(lines, parsed) + blocked_errors(lines, parsed, need_reasons=True)]
    if parsed.has_blocked_line and not parsed.blockers_unreadable:
        number = TICKET_NUMBER.match(name.rsplit('/', 1)[-1]).group(1)
        graph[number] = []
        for blocker in parsed.blockers:
            if ticket.find_blocker(folder, blocker) is None:
                errors.append(f'{name}:{ticket_lines.where(lines, "Blocked by")}: blocked by {blocker}: no ticket file '
                              f'{blocker}-*.md in tickets/ ({BLOCKED_SHAPE})')
            else:
                graph[number].append(blocker)
    errors += [f'{name}:{number}: {message}'
               for number, message in key_errors(lines, (('Covers', COVERS_SHAPE), ('Tests', TESTS_SHAPE),
                                                         (key_line, f'{key_line}: {KEY_VALUE_SHAPE}')))]
    errors += [f'{name}:{number}: {message}' for number, message in model_errors(lines, parsed)]
    skip = ticket_lines.fenced(lines)
    copied = False   # the line above is a copied D or T line, or an indented Amended line under one
    for number, (body, _) in enumerate(lines, 1):
        fenced = number - 1 in skip
        amended = copied and body[:1].isspace() and ticket_lines.AMENDED_LINE.match(body)
        copied = not fenced and bool(ticket_lines.COPIED_HEAD.match(body) or amended)
        match = None if fenced or copied else line_anchor(body)
        if match:
            errors.append(f'{name}:{number}: {match.group(0)} is a path with a line number '
                          f'({TOUCHES_SHAPE})')
    return errors


def hypotheses_errors(lines):
    """The problems of the `## Hypotheses` section of a draft (heading in any case): it is missing, it holds
    fewer than 3 or more than 5 numbered lines (`1. ...`; fenced code is not read), or a numbered line lacks
    `confirmed` or `refuted` (any case) right after a colon, or the word `probe`. The section ends at a
    heading or at the first non-blank line that is not a numbered item."""
    skip = ticket_lines.fenced(lines)
    start = next((index for index, (body, _) in enumerate(lines)
                  if index not in skip and HYPOTHESES_HEADING.match(body)), None)
    if start is None:
        return [f'no "## Hypotheses" section of {HYPOTHESES_MIN} to {HYPOTHESES_MAX} numbered lines ({HYPOTHESES_SHAPE})']
    items = []
    for index in range(start + 1, len(lines)):
        body = lines[index][0]
        if index in skip or not body.strip():
            continue
        if not NUMBERED_ITEM.match(body):
            break
        items.append((index + 1, body))
    if not HYPOTHESES_MIN <= len(items) <= HYPOTHESES_MAX:
        return [f'Hypotheses: {len(items)} numbered lines, need {HYPOTHESES_MIN} to {HYPOTHESES_MAX}; the '
                f'section ends at a heading or the first non-blank line that is not a numbered item ({HYPOTHESES_SHAPE})']
    return [f'Hypotheses: line {number} needs confirmed or refuted after a colon and the word probe '
            f'({HYPOTHESES_SHAPE})'
            for number, body in items if not (RESULT_WORD.search(body) and PROBE_WORD.search(body))]


def draft_errors(text):
    """The problems of a light-path ticket draft for `ticket adhoc --from` (formats.md § Ticket): a
    heading, the required lines (the same line checks as ticket_errors, a bad `Model:` included), `Status: ready-for-agent`, at
    least one AC checkbox, a Hypotheses section (hypotheses_errors) and none of the lines the CLI writes
    later. Empty when the draft is valid."""
    lines, parsed = ticket_lines.split_lines(text), ticket.parse(text)
    problems = []
    if not ticket.draft_title(lines):
        problems.append('no "# <title>" heading')
    if ticket_lines.find_lines(lines, 'Status') and parsed.status != TICKET_STATUS_READY:
        problems.append(f'Status: "{ticket_lines.value_of(lines, "Status")}" must be {TICKET_STATUS_READY}')
    else:
        problems += [message for _, message in status_errors(lines, parsed)]
    problems += [message for _, message in blocked_errors(lines, parsed, empty_is_error=True)]
    if parsed.blockers:
        problems.append(f'Blocked by: "{parsed.blocked_by}" names a ticket; a light-path draft has Blocked by: none')
    problems += [message for _, message in key_errors(lines, (('Covers', COVERS_SHAPE), ('Tests', TESTS_SHAPE),
                                                             ('Repro', REPRO_SHAPE)))]
    problems += [message for _, message in model_errors(lines, parsed)]
    skip = ticket_lines.fenced(lines)
    if not any(index not in skip and ticket_lines.CHECKBOX.match(body) for index, (body, _) in enumerate(lines)):
        problems.append('no acceptance criterion: add a line like "- [ ] AC-1: <criterion>"')
    problems += hypotheses_errors(lines)
    problems += [f'{key}: is written by the CLI later; remove it from the draft'
                 for key in CLI_LINES if ticket_lines.find_lines(lines, key)]
    return problems


REPRO_OPERATOR = re.compile(r'[;|<>]|&&')


def draft_warnings(text):
    """The warnings for a draft that passed draft_errors: a `Repro:` value with a shell operator is not one
    plain command, and the test writer runs it as written."""
    repro = ticket_lines.value_of(ticket_lines.split_lines(text), 'Repro') or ''
    if REPRO_OPERATOR.search(repro):
        return ['Repro: should be one plain command (no ; && || | > <), because the test writer runs it as written']
    return []


def tagged_acs(text, kinds):
    """The ids of the ACs of a stories text that carry one of the tags in `kinds`."""
    matches = (check_stories.AC_LINE.match(line) for line in (text or '').splitlines())
    tags = ((match.group(1), re.fullmatch(ticket_lines.AC_TAG, match.group(2))) for match in matches if match)
    return {ac for ac, tag in tags if tag and tag.group(1) in kinds}


def hub_warnings(name, parsed, docs, glossary_file):
    """The warnings for a ticket whose `Touches:` names `README.md` or the glossary file (a path of that name counts)
    when none of its `Covers:` ACs is a `docs` AC (`docs`: the ids of the stories' docs ACs)."""
    if docs.intersection(parsed.covers):
        return []
    hubs = ('README.md', PurePosixPath(glossary_file).name)
    return [f'{name}: Touches: names {hub} but none of its Covers: ACs is tagged docs; name it only when a docs AC '
            f'makes it the deliverable' for hub in hubs if any(PurePosixPath(path).name == hub for path in parsed.touches)]


def size_warnings(name, lines, parsed, light):
    """The warnings for a ticket's `Size:` line (`lines`: ticket_lines.split_lines of the text; `light`: tagged_acs of
    the stories for `docs` and `look`): none for a `ready-for-human` ticket or one that covers at least one AC, all of them `docs` or `look`."""
    if parsed.status == TICKET_STATUS_HUMAN or (parsed.covers and light.issuperset(parsed.covers)):
        return []
    value = ticket_lines.value_of(lines, 'Size')
    if value is None:
        return [f'{name}: no Size line']
    match = SIZE_LINE.fullmatch(value)
    if not match:
        return [f"{name}: Size line is not '~<n> lines'"]
    if not SIZE_MIN <= int(match.group(1)) <= SIZE_MAX and not match.group(2):
        return [f'{name}: Size ~{match.group(1)} lines is outside {SIZE_MIN}-{SIZE_MAX}, with no reason']
    return []


def slice(folder, key_line=KEY_LINE_CORE, glossary_file=GLOSSARY_FILE_CORE):
    """(errors, warnings) for the tickets of a work-unit folder (`tickets/NN-slug.md`) and its
    stories.md: an AC in no ticket's Covers:, a missing Status:, Blocked by:, Covers:, Tests: or key
    line (the `key_line` line), a Status: that is no status word, a blocker with no good reason, with no ticket file
    or in a cycle, a `path:NN` line anchor (fenced code blocks, copied `- D-n:` and `- T-n:` lines and the indented
    Amended lines under them are not checked), an AC that names a missing `reference/<file>` or `explore/<file>` path
    (check_stories.named_reference_errors). A ticket over 5 KB, copied lines not counted, only warns; so does a
    ticket whose `Touches:` names `README.md` or the glossary file (`glossary_file`: the profile's file name,
    CONTEXT.md by default) with no `docs` AC in its `Covers:` (hub_warnings). A ticket's `Size:` line only warns
    (size_warnings): a number outside 100-400 with no reason, no line, or a line not in the SIZE_LINE shape."""
    folder = check_stories.unit_folder(folder)
    tickets_dir = folder / 'tickets'
    loaded = [(f'tickets/{path.name}', *ticket.load(path, key_line))
              for path in sorted(tickets_dir.glob('*.md')) if TICKET_NUMBER.match(path.name)]
    errors, warnings, graph = [], [], {}
    stories_text = read_optional(folder / 'stories.md')
    if stories_text is None:
        errors.append('stories.md: the file is missing (a work unit keeps its stories in stories.md)')
    else:
        errors.extend(f'stories.md:{number}: {ac} is in no ticket\'s Covers: line ({COVERS_SHAPE})'
                      for ac, number in check_stories.uncovered_acs(stories_text, (parsed for _, _, parsed in loaded)))
        named = check_stories.named_references(stories_text)[0]
        errors.extend(check_stories.named_reference_errors(named, folder))
    docs = tagged_acs(stories_text, {ticket_lines.DOCS})
    light = tagged_acs(stories_text, {ticket_lines.DOCS, ticket_lines.LOOK})
    for name, text, parsed in loaded:
        errors.extend(ticket_errors(name, text, parsed, tickets_dir, graph, key_line))
        lines = ticket_lines.split_lines(text)
        copied = {index for first, end in ticket_lines.copied_blocks(lines) for index in range(first, end)}
        own = sum(len((body + end).encode('utf-8')) for index, (body, end) in enumerate(lines)
                  if index not in copied)
        if own > SLICE_WARN_BYTES:
            warnings.append(f'{name}: over 5 KB, the copied lines not counted; consider splitting the ticket')
        warnings.extend(hub_warnings(name, parsed, docs, glossary_file))
        warnings.extend(size_warnings(name, lines, parsed, light))
    for name, text, parsed in loaded:
        number = TICKET_NUMBER.match(name.rsplit('/', 1)[-1]).group(1)
        path = blocker_cycle(graph, number)
        if path:
            line = ticket_lines.find_lines(ticket_lines.split_lines(text), 'Blocked by')[0] + 1
            errors.append(f'{name}:{line}: blocker cycle {" -> ".join(path)} ({BLOCKED_SHAPE})')
    return errors, warnings


def plan_view(folder):
    """The lines of the build plan for a unit with no slice error, tickets of any status: `at the start:` (no
    blocker); one `after <blockers>:` line per set of blockers, fewer blockers first, then the lower numbers; one
    `waits for` line per pair that shares a seam helper (seams.shared_helpers) with no direct or indirect blocker
    between the two, the one with the longer blocker chain waiting, on a tie the one with the shorter chain behind
    it (graph.chain_lengths), then the higher number; then a `critical path:` line (the longest `Blocked by:` chain,
    a tie going to the lower numbers)."""
    folder = check_stories.unit_folder(folder)
    tickets = {}
    for path in sorted((folder / 'tickets').glob('*.md')):
        found = TICKET_NUMBER.match(path.name)
        if found:
            tickets[found.group(1)] = ticket.load(path)[1]
    if not tickets:
        return []
    ledger = seams.ledger_owners(folder)
    pending, chains, before, groups = sorted(tickets), {}, {}, {}
    while pending:
        ready = [number for number in pending if all(blocker in chains for blocker in tickets[number].blockers)]
        for number in ready:
            blockers = tuple(sorted(set(tickets[number].blockers)))
            behind = [chains[blocker] for blocker in blockers]
            chains[number] = min(behind, key=lambda chain: (-len(chain), chain), default=[]) + [number]
            before[number] = set(blockers).union(*(before[blocker] for blocker in blockers))
            groups.setdefault(blockers, []).append(number)
        pending = [number for number in pending if number not in chains]
    lines = []
    for blockers in sorted(groups, key=lambda found: (len(found), found)):
        names = f'{", ".join(blockers[:-1])} and {blockers[-1]}' if len(blockers) > 1 else ''.join(blockers)
        head = f'after {names}' if blockers else 'at the start'
        lines.append(f'{head}: {", ".join(sorted(groups[blockers]))}')
    behind = chain_lengths({number: found.blockers for number, found in tickets.items()})
    for one, two in combinations(sorted(tickets), 2):
        if one in before[two] or two in before[one]:
            continue
        shared = seams.shared_helpers(tickets[one].touches, tickets[two].touches, ledger)
        if shared:
            first, waiter = sorted((one, two), key=lambda number: (len(chains[number]), -behind[number], number))
            lines.append(f'{waiter} waits for {first} (same helper: {", ".join(shared)})')
    longest = min(chains.values(), key=lambda chain: (-len(chain), chain))
    lines.append(f'critical path: {" → ".join(longest)} ({len(longest)} of {len(tickets)} tickets)')
    return lines
