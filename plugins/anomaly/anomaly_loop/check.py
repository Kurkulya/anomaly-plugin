"""check: the invariants the pipeline enforces from ticket files and git, as one command.

  pre-merge   whether a ticket may be merged (check_merge)
  pre-push    whether the head being pushed was reviewed and verified (check_merge)
  stories     whether stories.md, decisions.md and references.md of a work unit keep their shapes and
              the reference files they name exist (check_stories)
  slice       exit 1 when the tickets of a work unit cannot be run by build (an AC in no Covers:,
              a missing line, a bad Status:, a bad Model:, a blocker with no reason, no file or in a
              cycle, a path:NN anchor, a missing reference/ or explore/ file an AC names); a ticket over 5 KB (copied lines not counted) only warns, and so does one whose
              Touches: names README.md or the glossary file with no docs AC in its Covers:, or whose Size: line is missing, in another shape or outside 100-400 with no reason. Prints as
              `stories` does (`slice check passed`); with no error the plan (`at the start:`, `after`,
              `waits for` and `critical path:` lines) prints after the warnings, before the passed line.
  subagent-bash  the PreToolUse hook check (ADR-0022): reads the hook JSON on standard input and
              prints a deny when a subagent's Bash command writes a file through the shell; exit 0
              always, and no output for anything else (it fails open)

`stories` prints each error as one line, then each warning as `warning: ...`; it exits 1 on any error,
0 otherwise (clean prints one `stories check passed` line), and 2 with one `anomaly:` line for a folder
that is not there.
"""
import argparse
import json
import re
import sys
from itertools import combinations
from pathlib import Path, PurePosixPath

from . import check_merge, check_stories, gitrepo, paths, ports, profile, seams, ticket, ticket_lines
from .constants import (GLOSSARY_FILE_CORE, KEY_LINE_CORE, TICKET_STATUS_DONE, TICKET_STATUS_HUMAN,
                        TICKET_STATUS_IN_PROGRESS, TICKET_STATUS_NEEDS_INFO, TICKET_STATUS_READY,
                        TICKET_STATUS_WONTFIX)
from .graph import blocker_cycle, chain_lengths
from .hosts.claude.hooks import subagent_bash
from .units import TICKET_NUMBER, read_optional


# ---------- slice ----------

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


# ---------- the command line ----------

def register(commands, common):
    command = commands.add_parser('check', help='check the invariants the pipeline enforces')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    merge = actions.add_parser(
        'pre-merge', parents=[common], formatter_class=argparse.RawDescriptionHelpFormatter,
        help='exit 0 only when the ticket may be merged; name each failed invariant (exit 1)',
        description=('Exit 0 only when Reviewed: and one of Green: or Verified: name the head being merged and the\n'
                     'acceptance test is unchanged since its Red: commit, or a Red-changed: line says why.\n'
                     'Reviewed: may name an older commit when every first-parent commit after it is a two-parent\n'
                     'merge of the integration branch (--onto) that git repeats without a conflict to the same\n'
                     'tree, and that branch does not already hold the head; the test file is then compared at\n'
                     'the Reviewed: commit. Green: or Verified: must still name the head.\n'
                     'Each failed invariant is one line on stdout and the exit code is 1; an error is exit 2.\n'
                     'A Red-changed: line also excuses a missing Red: line (a docs-only ticket); the reason\n'
                     'is printed as a note: line. ticket red removes earlier Red-changed: lines when it\n'
                     'records the first Red: line or a different sha. A ticket with no behaviour AC needs no\n'
                     'Red: line. Every ticket needs a Proof: line (ticket proof) for each of look and measure\n'
                     'its ACs use, a Red: line or not; an old Proof: look wave <n> line counts. Nothing is written except the index\'s\n'
                     'file stats (git update-index --refresh runs first) and the objects git may add when it\n'
                     'repeats a merge; run it in the checkout that will merge.'))
    merge.add_argument('ticket', help='path of the ticket file')
    merge.add_argument('--head', default='HEAD',
                       help='the commit being merged: a commit id or a branch (default: HEAD of --repo)')
    merge.add_argument('--onto', metavar='BRANCH',
                       help='the integration branch whose clean merges keep an older review (default: HEAD of --repo)')
    merge.add_argument('--repo', help=gitrepo.REPO_HELP)
    merge.set_defaults(handler=check_merge.run_pre_merge)
    push = actions.add_parser(
        'pre-push', parents=[common], formatter_class=argparse.RawDescriptionHelpFormatter,
        help='exit 0 only when the unit or ad-hoc ticket was reviewed and verified on the head; '
             'name each stale line (exit 1)',
        description=('Exit 0 only when Reviewed: and Verified: both name the current head of --repo. A work-unit\n'
                     'folder keeps them in its mr.md (mr reviewed, mr verified), an ad-hoc ticket in the ticket\n'
                     'itself (ticket reviewed, ticket verified). Each failed line is one line on stdout and the\n'
                     'exit code is 1: a missing line, a value that is not a commit, or a head that moved. A\n'
                     'missing or unreadable mr.md, or a target that is neither a work-unit folder nor an\n'
                     'ad-hoc ticket, is one anomaly: line and exit 2. Nothing is written.'))
    push.add_argument('target', help='a work-unit folder (reads mr.md in it) or an ad-hoc ticket file')
    push.add_argument('--repo', help=gitrepo.REPO_HELP)
    push.set_defaults(handler=check_merge.run_pre_push)
    stories_parser = actions.add_parser(
        'stories', parents=[common], formatter_class=argparse.RawDescriptionHelpFormatter,
        help='exit 1 when stories.md or decisions.md of a work unit breaks its shape',
        description=('Check a work-unit folder against the shapes in docs/formats.md. Errors: a duplicate AC id,\n'
                     'an AC id that a specify: line of log.md named and stories.md no longer holds, a D-n line\n'
                     'with no Source:, an Out of scope line with no — owner: marker, an owner after — owner:\n'
                     'that names a D-n outside brackets, an owner (an Out of scope line, or a D-n line with\n'
                     '— owner:) that is not in the checkout (a unit folder other than the checked one, ticket NN\n'
                     'or ticket NN of `<unit>` (never "in"),\n'
                     'ADR-NNNN or a ticket or ADR file path; an ADR is looked up in the folder the adr_folder\n'
                     'port names (the override file in --home of the checked folder\'s repo, over the profile)\n'
                     'and in the adr/ of every unit folder)\n'
                     'and carries no TODO(<owner>, revisit YYYY-MM-DD) key with a real date, a work-unit folder\n'
                     'that is not <root>/.anomaly/<unit> (one error, no owner lookup), an AC that names a reference/<file> or\n'
                     'explore/<file> path in backticks that is not a file of the folder, and a references.md of a wrong\n'
                     'shape (an Origin: or Reference: line that lacks a field of its shape is refused too), order or file (a missing file or values: file, a Reference: line no AC or Out of scope owner names).\n'
                     'Warnings: stories.md over 6 KB, decisions.md over 8 KB, and in a D-n line a path:NN cite\n'
                     'whose file is not under <root> or whose line is past the end or is 0, or a `quote` right before\n'
                     'a cite that is not within 2 lines of it (a bare :NN follows the last path cite; a line\n'
                     'that names a commit hash is skipped). Each is one line on stdout;\n'
                     'exit 1 on any error, 0 otherwise; an error (a folder that is not there) is one\n'
                     'anomaly: line and exit 2.'))
    stories_parser.add_argument('folder', help='the work-unit folder (holds stories.md)')
    stories_parser.set_defaults(handler=run_stories)
    check_slice = actions.add_parser(
        'slice', parents=[common], formatter_class=argparse.RawDescriptionHelpFormatter,
        help='exit 1 when the tickets of a work unit cannot be run by build',
        description=('Check the tickets/ of a work-unit folder against stories.md and docs/formats.md. Errors: an AC\n'
                     'in no ticket\'s Covers:, a ticket with no Status:, Blocked by:, Covers:, Tests: or key line\n'
                     '(the line the key_line port names: the override file in --home of the folder\'s repo,\n'
                     'over the profile),\n'
                     'a Status: that is no status word, a blocker with no ticket file or in a cycle, a blocker\n'
                     'with no reason in parentheses right after it, or with a blank one or one that holds a\n'
                     'parenthesis, a path:NN\n'
                     'line anchor (not in a fenced block or a copied - D-n: or - T-n: line and the indented Amended lines under it; a host:port after :// or @\n'
                     'is not one, a bare example.com:8080 is; a path right after @ such as @check.py:42, or in a\n'
                     'URL path right after the host (no port) such as https://host/x/check.py:42, is skipped\n'
                     'too), an AC that names a reference/<file> or explore/<file> path in backticks that is not a file of the folder.\n'
                     'Warnings: a ticket over 5 KB, copied lines not counted; a ticket whose Touches: names\n'
                     'README.md or the glossary file (the profile\'s glossary_file, CONTEXT.md when unset) and covers no docs AC; a ticket whose Size: line is missing, not ~<n> lines, or outside 100-400 with no reason.\n'
                     'Each is one line on stdout; exit 1 on any error, 0 otherwise; an error (a folder that is\n'
                     'not there) is one anomaly: line and exit 2. With no error it then prints the plan: at the\n'
                     'start: (no blocker), one after <blockers>: line per set of blockers, one <NN> waits for <NN>\n'
                     '(same helper: <names>) line per pair that shares a seams.md helper with no direct or indirect\n'
                     'blocker between them, and a critical path: line (the longest Blocked by: chain), before the\n'
                     'passed line.'))
    check_slice.add_argument('folder', help='the work-unit folder (holds stories.md and tickets/)')
    check_slice.set_defaults(handler=run_slice)
    actions.add_parser(
        'subagent-bash', parents=[common], formatter_class=argparse.RawDescriptionHelpFormatter,
        help='the PreToolUse hook: deny a subagent\'s Bash command that writes a file (reads the hook JSON on stdin)',
        description=('Read the PreToolUse hook JSON on standard input. For a subagent (the input has agent_id),\n'
                     'print a deny that names Write and Edit when tool_input.command holds a\n'
                     'heredoc, sed -i, tee, a >, >>, >| or &> redirect to a file, curl -o or wget -O; 2>&1,\n'
                     '>/dev/null, a stream copy such as >&2, a here-string, quoted text, inline code, pipes, and\n'
                     'curl -o or wget -O with the target - or /dev/null are allowed. Anything else prints nothing.\n'
                     'Always exit 0: input that is not JSON, no tool_input.command and any error are an allow. An\n'
                     'unclosed quote ends the scan but a write before it still counts (echo x > f \'oops is denied,\n'
                     'echo "a > b is allowed).'
                     )).set_defaults(handler=run_subagent_bash)


def print_check(word, errors, warnings, folder, view=()):
    """Print the errors, then the warnings, then the `view` lines and a `<word> check passed` line when there is
    no error; the exit code: 1 on any error, 0 otherwise."""
    for line in errors:
        print(line)
    for line in warnings:
        print(f'warning: {line}')
    if errors:
        return 1
    for line in view:
        print(line)
    print(f'{word} check passed for {Path(folder).name}')
    return 0


def run_stories(args, environ):
    adr_folder = ports.adr_folder(paths.resolve_home(args.home, environ), check_stories.unit_folder(args.folder))
    return print_check('stories', *check_stories.stories(args.folder, adr_folder), args.folder)


def run_slice(args, environ):
    home = paths.resolve_home(args.home, environ)
    key_line = ports.key_line(home, check_stories.unit_folder(args.folder))
    glossary = profile.load_profile(home).values.get('glossary_file')
    glossary_file = profile.one_line(glossary) if profile.is_set(glossary) else GLOSSARY_FILE_CORE
    errors, warnings = slice(args.folder, key_line, glossary_file)
    return print_check('slice', errors, warnings, args.folder, [] if errors else plan_view(args.folder))


def run_subagent_bash(args, environ):
    try:
        verdict = subagent_bash(json.loads(sys.stdin.read()))
    except Exception:   # fail open on any error: the check never blocks a session on its own failure (ADR-0022)
        return 0
    if verdict:
        print(json.dumps(verdict))
    return 0
