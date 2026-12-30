"""mr: the helpers of the `ship` skill.

  mr body <work unit folder | ad-hoc ticket> [--draft] [--title '<text>'] [--docs-gate '<text>'] [--repo <dir>]

Writes the MR body to a file (bodies go through files, ADR-0007). The file starts with `Title: <type>(<key>): <summary>`
and a blank line; the body follows, in markdown (`## <Section>`). A work unit folder gives `<folder>/mr-body.md`; an
ad-hoc ticket gives the sibling file `<ticket name>.mr-body.md` in `.anomaly/adhoc/`; a file target outside that
folder is refused. Facts come only from the ticket files, the AC file (`stories.md`, ADR-0011), `decisions.md`,
the finish file (`finish.md`, written by `mr finish`) and the first-parent commit subjects of the branch, or, for an ad-hoc
ticket, the subjects of the non-merge commits of its branch; never the diff.

The title: the type is the part of the current branch name before the first `/` when it is an Angular type, else
`feat` (for a work unit and an ad-hoc ticket alike); the key of a unit is the key every keyed ticket shares, the unit
folder name when the keyed tickets have different keys, and `no-ticket` when no ticket has a key (a key equal to
`no-ticket` counts as no key); the summary is the first heading of the AC file, or the title of the ad-hoc ticket, cut
at a word so the title is under 70 characters. `--title '<text>'` is used as the summary in place of that heading or
title: one line, privacy-checked whole before the cut, and not stored. When the cut removes text of the summary, not
only spaces or marks at its end, the file is written and one `note:` line on standard error says so.

A work unit body has these sections, each left out when it has no facts: Why (the `Why:` line of the AC file, its
first letter a capital), What changed (the title of each ticket that is `done`), Acceptance criteria (`n of m covered`
by those tickets; an AC only `wontfix` tickets cover is withdrawn, named and not counted; an AC only a `ready-for-human` ticket with a `Proof:` line covers counts as covered and is named `by manual proof`; then the missing ids), Accepted by owner (the held.md lines that end `accepted:` or `later:`, as `- <problem> — <answer> (ticket <NN>)`, or `(finish)` for a line of ticket `finish`, or `(held)` for a line of another shape, then the `Open:` lines of finish.md that hold ` — accepted: ` or ` — later: `, each marked `(finish)`), Still open (their `Open:` items, then the other `Open:` lines of finish.md, each
marked `(finish)`, then the held.md lines that end `open:` or have no ending, each marked `(held, ticket <NN>)`, `(held, finish)`, or `(held)` for a line of another shape), Breaking changes (the `- Breaking:` and `- D-n: Breaking:` lines of decisions.md, then the
`Breaking:` lines of finish.md not already listed), Tested, How to review (the line `Review the commits one at a time, in order:`,
then one `- <subject>` line per commit (merge or not) on the first-parent chain of the current branch that is not on the base,
oldest first; equal lines in a row are one line that ends ` (<n> merges)` when every commit of the row is a merge, else
` (<n> commits)`; the base is the local ref `origin/<base>` when it exists, no fetch; a base that names no commit is an
error). With `--draft` the body is two
lines: the Why, then `Work in progress` (one line when there is no Why); no merge is read.
An ad-hoc ticket body has Why (the ticket's `What to build:`, its first letter a capital too) and What changed (the
subjects of the non-merge commits on the current branch that are not on `origin/<base>` when that ref exists).

A body keeps the commit ids its facts hold and has no table row and no attribution line (`plain`). A body of
any size is written without a warning. The file path is printed. The title or a body line with a privacy
problem (`privacy.privacy_problems`) is an error that names its section (`check_privacy`); no file is written.
A `finish.md` that is a symlink or a hard link is refused.

  mr put <work unit folder | ad-hoc ticket> [--confirmed] [--repo <dir>]
  mr ready <work unit folder | ad-hoc ticket> [--confirmed] [--repo <dir>]
  mr show <work unit folder | ad-hoc ticket> [--repo <dir>]
  mr reviewed <work unit folder> <ref> [--repo <dir>]
  mr verified <work unit folder> <ref> [--repo <dir>]
  mr finish <work unit folder> (--open <item> | --breaking <item>)...
  mr cleanup [<work unit folder>] [--repo <dir>]

`put` reads the title from the first `Title:` line of the body file and the body from the lines after the blank line,
and opens a draft MR from the current branch to the base branch, or, when the MR file already has an `MR:` line,
replaces the title and body of that MR in one call (on GitLab the title keeps `Draft: ` while the MR is a draft).
`put` runs `check_privacy` on the title and body of the file first.
Before it replaces them, and before `ready` acts, the MR is viewed and must have the link of the `MR:` line and the
current branch as its source (`check_same_mr`). `ready` takes the draft state off (for a work unit it then writes the
`Ready:` line) and `show` prints the link and the state. The tool is the adapter the `mr` port names
(constants.MR_ADAPTERS; an unknown value is an error naming them), run for the project of the `origin` remote, which
must be on the host of the adapter (`gh`: github.com, `glab`: gitlab.com; any other host is an error, never guessed).
With the port on its core default, or a repository with no `origin`, `put` only prints the title and body and
nothing leaves the machine; `ready` then writes a work unit's `Ready:` line alone, calls nothing and says so in one
line, and is an error for an ad-hoc ticket, as `show` is for both. Without an `MR:` line, `ready` and `show` say to
run `mr put` first.

For a work unit, `ready` refuses first (exit 2, nothing sent, no `Ready:` line) while held.md holds a non-blank line
with no ending or an old `open:` ending; the message gives the count and the first such line number. `put` does not.

When a call would reach the MR tool, `put` and `ready` refuse (exit 2, one error line that names `--confirmed`) while
the `outward_confirm` user stop is `ask`, unless the call carries `--confirmed`, which ship passes after the user's yes
(ADR-0056); at `auto` no flag is needed.

When the sandbox blocks `glab` in `put`, `ready` or `show` (its start, a file, a new folder, a Mac certificate check), the
command writes nothing to the MR file, prints `run in your own terminal: <command>` (`handed_over`: the same call, with
`--home <the home folder used>` added when it had none) and exits 6 (constants.CI_DENIED). On native Windows, and for a
command that is not safe to paste, it keeps the `anomaly:` line and exit 2, as every other failure does. `cleanup` is
not handed over: a blocked `glab` is its unit's error.

The MR file holds the lines `MR: <link>`, `Reviewed: <sha>`, `Verified: <sha>`, `Ready: <sha> <branch>` and
`Merged: <sha> <branch>`, in this order, and is written only here: `put` sets the first, `reviewed` and `verified` set
the next two (the ref is resolved to a full commit id through git), `ready` sets the fourth to the full id of the
current head and the current branch after the MR tool marks the MR ready, or at once with no MR to mark ready,
`cleanup` alone sets the last (the value of the `Ready:` line), and each leaves the other lines as they were.
`gate_sha` reads the sha of a gate line, `ready_of` the sha and branch of the `Ready:` line. A work unit folder
keeps it as `<folder>/mr.md`; an ad-hoc ticket as the sibling `<ticket name>.mr.md` in `.anomaly/adhoc/`,
which holds only the `MR:` line: the gate lines of an ad-hoc ticket are its own `Reviewed:` and `Verified:` lines
(`ticket reviewed`, `ticket verified`), so `reviewed` and `verified` refuse an ad-hoc ticket. A folder target must be
a work unit folder (a folder in `.anomaly/`, not `adhoc`). `verified` refuses, writing nothing, while a ticket of the
unit has an open `Proof: look wave <n>` line, and names each such ticket.

`finish` appends one `Open: <item>` or `Breaking: <item>` line per item, in call order, to `<folder>/finish.md`
and prints its path; a line the file already holds is not written again. Each item is one line and passes the privacy
check before anything is written. An `--open` item must hold ` — accepted: ` or ` — later: ` followed by text, else
nothing is written. An ad-hoc ticket and a `finish.md` that is a symlink or a hard link are refused.

`cleanup` prints one line per unit: the target, or with no target each unit under `.anomaly/` whose MR file has a
`Ready:` line. Only when the MR state (`view_mr`) is `merged` and the MR source branch is the branch of the
`Ready:` line does it first write the `Merged:` line, then remove the stale record of the worktree that holds that
branch (`git worktree remove`; other worktree records stay) and delete the branch with `git branch -d` (never
`-D`); an open or closed MR, an MR of another source branch, no `Ready:` line, no `MR:` line, no local branch of that
name, the mr port on its core default or no origin delete nothing, exit 0. A remove that fails with `Read-only file
system` (the sandbox) leaves the record to the harness sweep, says so and still deletes the branch; any other failed
remove or a refused `-d` keeps the branch, prints git's reason and exits 2. With no target, an error of one unit is its line (exit 2) and the others still run.
"""
import re
import sys
from importlib import import_module
from itertools import groupby
from pathlib import Path
from typing import NamedTuple

from . import (check, constants, denied, files, frontier, gitrepo, held, paths, ports, privacy, records, ticket,
               ticket_lines, ticket_write, units)
from .constants import TICKET_ADHOC_DIR, TICKET_STATUS_DONE, TICKET_STATUS_HUMAN, TICKET_STATUS_WONTFIX
from .files import RecordError

BODY_FILE = 'mr-body.md'                 # in a work unit folder
ADHOC_SUFFIX = '.mr-body.md'             # after the name of an ad-hoc ticket, beside it
STATE_FILE = 'mr.md'                     # the MR link and the gate lines, in a work unit folder
ADHOC_STATE_SUFFIX = '.mr.md'            # after the name of an ad-hoc ticket, beside it
FINISH_FILE = 'finish.md'                # the finish results, in a work unit folder; written only by `mr finish`
FINISH_LABELS = {'--open': 'Open', '--breaking': 'Breaking'}   # the line label of each `mr finish` option
MR_LABEL, REVIEWED_LABEL, VERIFIED_LABEL, READY_LABEL = 'MR', 'Reviewed', 'Verified', 'Ready'
MERGED_LABEL = 'Merged'
READ_ONLY = 'Read-only file system'   # git's text for a write into the read-only `.git/worktrees` under the sandbox; libc text, so a non-English locale can miss it
STATE_LABELS = (MR_LABEL, REVIEWED_LABEL, VERIFIED_LABEL, READY_LABEL, MERGED_LABEL)   # the lines of the MR file, in file order
ADAPTERS = {name: import_module(f'.{name}', __package__) for name in constants.MR_ADAPTERS}   # the module of each adapter
# (glab.py, gh.py): each has HOST, ERROR and create_mr, update_mr, ready_mr, view_mr
ADAPTER_ERRORS = tuple(module.ERROR for module in ADAPTERS.values())
TITLE_LINE = re.compile(r'Title:[ \t]*(\S.*?)[ \t]*')
MR_NUMBER = re.compile(r'.*/(\d+)/?')    # the end of a link: .../pull/7 or .../-/merge_requests/7
TITLE_MAX_CHARS = 70                     # a title is under this
TITLE_END_MARKS = ' -—:,;'               # removed from the end of a title; removing only these is no cut
CUT_NOTE = "note: the title was cut; give a shorter one with --title '<text>'"
DEFAULT_TYPE = 'feat'
BRANCH_TYPES = ('feat', 'fix', 'docs', 'style', 'refactor', 'perf', 'test', 'build', 'ci', 'chore', 'revert')
NO_KEY = 'no-ticket'
WIP_LINE = 'Work in progress'
COUNTED = ('suites', 'type_checks', 'reviewer_passes', 'high')   # the Metrics counts the Tested section sums (ticket_lines.METRIC_COUNTS keys)
ATTRIBUTION = re.compile(r'\s*(?:co-authored-by:|generated with\b)', re.I)   # the start of an attribution line
BREAKING_LINE = re.compile(r'\s*[-*+]\s+(?:D-\d+:\s*)?Breaking:\s*(\S.*?)\s*$')   # `- Breaking: x` or `- D-n: Breaking: x`
DECISION_TAIL = re.compile(r'\.?\s+(?:Why|Source):.*$')   # the Why and Source of a `- D-n:` line, not part of the fact
NO_OPEN = re.compile(r'none\.?', re.I)
FINISH_ANSWER = re.compile(r' — (?:accepted|later): \S')   # what an `Open:` item of finish.md holds once the owner answered
WHY_KEY = 'Why'
WHAT_TO_BUILD_KEY = 'What to build'
HOW_TO_REVIEW_LINE = 'Review the commits one at a time, in order:'
OUTWARD_STOP = 'outward_confirm'         # the user stop `put` and `ready` enforce (ports owns it)
if OUTWARD_STOP not in dict(constants.USER_STOPS):   # a rename in constants.USER_STOPS fails here, not at a lookup
    raise RuntimeError(f'mr put and mr ready enforce the user stop {OUTWARD_STOP}; '
                       'constants.USER_STOPS no longer names it')
ASK = 'ask'
if ASK not in constants.USER_STOP_VALUES:   # a rename in constants.USER_STOP_VALUES fails here, not at a comparison
    raise RuntimeError(f'mr put and mr ready compare the user stop value {ASK}; '
                       'constants.USER_STOP_VALUES no longer names it')


def register(commands, common):
    command = commands.add_parser('mr', help='the helpers of the ship skill')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    body = actions.add_parser('body', parents=[common],
                              help='write the MR body (Title: line, blank line, markdown) from the unit files; '
                                   'prints the file path')
    body.add_argument('target', help='a work-unit folder (writes mr-body.md in it) or an ad-hoc ticket file '
                                     '(writes <name>.mr-body.md beside it)')
    body.add_argument('--draft', action='store_true', help='a two-line body: the Why, then "Work in progress"')
    body.add_argument('--title', metavar='TEXT',
                      help='the summary of the title, one line, in place of the heading of the AC file or the title '
                           'of the ad-hoc ticket; cut like it when too long')
    body.add_argument('--docs-gate', metavar='TEXT',
                      help='the docs-gate result for the Tested section, one line (work unit only)')
    body.add_argument('--repo', help=gitrepo.REPO_HELP)
    body.set_defaults(handler=run_body)
    for name, handler, help_text in (
            ('put', run_put, 'open the draft MR from the body file, or replace the title and body of the MR in '
                             'mr.md; prints the link (the core default prints the title and body)'),
            ('ready', run_ready, 'mark the MR of mr.md ready for review'),
            ('show', run_show, 'print the link and the state of the MR of mr.md')):
        action = actions.add_parser(name, parents=[common], help=help_text)
        action.add_argument('target', help='a work-unit folder (mr-body.md and mr.md in it) or an ad-hoc ticket file '
                                           '(<name>.mr-body.md and <name>.mr.md beside it)')
        if name != 'show':
            action.add_argument('--confirmed', action='store_true',
                                help=f'the user said yes to this step; needed while the {OUTWARD_STOP} stop is ask')
        action.add_argument('--repo', help=gitrepo.REPO_HELP)
        action.set_defaults(handler=handed_over(handler))
    for label, handler in ((REVIEWED_LABEL, run_reviewed), (VERIFIED_LABEL, run_verified)):
        gate = actions.add_parser(label.lower(), parents=[common],
                                  help=f'write the {label}: line of mr.md with the full commit id of a ref')
        gate.add_argument('target', help='a work-unit folder (an ad-hoc ticket has its own line: ticket reviewed, '
                                         'ticket verified)')
        gate.add_argument('ref', help='a commit id, branch or tag; written as the full commit id')
        gate.add_argument('--repo', help=gitrepo.REPO_HELP)
        gate.set_defaults(handler=handler)
    finish = actions.add_parser('finish', parents=[common],
                                help='append one Open: or Breaking: line per item to finish.md, no line twice; '
                                     'prints the file path')
    finish.add_argument('target', help='a work-unit folder (writes finish.md in it)')
    for option, help_text in (('--open', 'an item the finish leaves open; '
                                         'it carries " — accepted: <reason>" or " — later: <text>"'),
                              ('--breaking', 'a breaking change approved during the finish')):
        finish.add_argument(option, dest='items', action='append', metavar='ITEM',
                            type=lambda item, option=option: (option, item),   # one list, in call order
                            help=f'{help_text}, one line (repeatable); `{option}=<item>` when it starts with `-`')
    finish.set_defaults(handler=run_finish)
    cleanup = actions.add_parser('cleanup', parents=[common],
                                 help='once the MR shows merged, delete the branch of the Ready: line (git branch -d) '
                                      'after removing its stale worktree record; one line per unit')
    cleanup.add_argument('target', nargs='?',
                         help='a work-unit folder (default: each unit under .anomaly/ whose mr.md has a Ready: line)')
    cleanup.add_argument('--repo', help=gitrepo.REPO_HELP)
    cleanup.set_defaults(handler=run_cleanup)


def plain(text):
    """A fact as the body shows it: one line, its commit ids kept, no `|` (so no table row); '' for a text that
    starts as an attribution line."""
    if ATTRIBUTION.match(text):
        return ''
    return ' '.join(text.replace('|', '/').split())


def facts(texts):
    """The non-empty `plain` forms of the texts."""
    return [fact for fact in map(plain, texts) if fact]


def title_line(kind, key, summary):
    """(title, cut): the title is `<kind>(<key>): <summary>` with the summary cut at a word so the whole title is
    under TITLE_MAX_CHARS; cut is True when that removed text of the summary, not only TITLE_END_MARKS at its end."""
    head = f'{kind}({key}): '
    room = TITLE_MAX_CHARS - 1 - len(head)
    summary = plain(summary)
    kept = ''
    for word in summary.split():
        if len(f'{kept} {word}'.strip()) > room:
            break
        kept = f'{kept} {word}'.strip()
    text = (kept or summary[:max(room, 0)]).rstrip(TITLE_END_MARKS)
    if room < 1 or not text:
        raise RecordError(f'no title under {TITLE_MAX_CHARS} characters: the key "{key}" is too long, or there is '
                          'no summary')
    return head + text, text != summary.rstrip(TITLE_END_MARKS)


def tested_lines(merged, docs_gate, verified=None):
    """The facts of the Tested section: the counts summed over the merged tickets, the full-verify line when
    `verified` (the sha of the `Verified:` line of the MR file) is set, and the docs-gate result."""
    lines = []
    each = [ticket_write.metric_counts(parsed) for _, parsed in merged]
    counts = []
    for label, key in ticket_lines.METRIC_COUNTS:
        found = [count[key] for count in each if key in count]
        if key in COUNTED and found:
            counts.append(f'{label} {sum(found)}')
    if counts:
        lines.append('Over the merged tickets: ' + ', '.join(counts))
    if verified:
        lines.append(f'Full verify at the finish: passed on {verified}')
    if docs_gate:
        lines.append(f'Docs gate: {docs_gate}')
    return facts(lines)


def manual_proof(ac, tickets):
    """True when every ticket of `tickets` ((path, parsed) pairs) that covers `ac` and is not `wontfix` is
    `ready-for-human` with a `Proof:` line (ticket.Ticket.proof_kinds), and there is at least one: a manual proof
    that a runner cannot make (D-36 of sandbox-review-fixes)."""
    covering = [parsed for _, parsed in tickets if ac in parsed.covers and parsed.status != TICKET_STATUS_WONTFIX]
    return bool(covering) and all(parsed.status == TICKET_STATUS_HUMAN and any(parsed.proof_kinds) for parsed in covering)


def where(ticket_value):
    """The mark of a held line's ticket in the body: `finish` as it is, a ticket number as `ticket NN`."""
    return ticket_value if ticket_value == held.FINISH_TICKET else f'ticket {ticket_value}'


def read_held(folder, command):
    """The (body, ending) lines of `<folder>/held.md`; none with no file; a linked file is refused."""
    path = Path(folder) / held.HELD_FILE
    files.check_single_link(path, command)
    return ticket_lines.split_lines(ticket.read_text(path, 'held file')) if path.is_file() else []


def unit_parts(folder, repo, resolution, key_line, docs_gate, draft, title_text):
    """(title, why, sections) of a work unit folder; sections is [(name, lines)] after the Why, in body order. The
    title type is the one of the current branch of `repo` (`branch_type`), as for an ad-hoc ticket. A `draft` shows
    no section, so it does not read the merges of the branch.
    The title is the pair of `title_line`; `title_text` is the `--title` summary, or None for the heading."""
    tickets = frontier.load_tickets(frontier.tickets_folder(folder), key_line)
    if not tickets:
        raise RecordError(f'{folder}: no ticket files NN-*.md')
    ac_path = frontier.ac_file(folder)
    if ac_path is None:
        raise RecordError(f'{folder}: no {frontier.AC_FILE}')
    text = files.read_input(ac_path)
    merged = [(path, parsed) for path, parsed in tickets if parsed.status == TICKET_STATUS_DONE]
    ids, _ = check.ac_ids(text)
    missing = [ac for ac, _ in check.uncovered_acs(text, (parsed for _, parsed in merged))]
    live = {ac for _, parsed in tickets if parsed.status != TICKET_STATUS_WONTFIX for ac in parsed.covers}
    dropped = {ac for _, parsed in tickets if parsed.status == TICKET_STATUS_WONTFIX for ac in parsed.covers}
    withdrawn = [ac for ac in missing if ac in dropped and ac not in live]   # only wontfix tickets: not missing
    missing = [ac for ac in missing if ac not in withdrawn]
    manual = [ac for ac in missing if manual_proof(ac, tickets)]   # only a ready-for-human ticket with a Proof: line covers it
    missing = [ac for ac in missing if ac not in manual]
    total = len(ids) - len(withdrawn)
    criteria = [f'{total - len(missing)} of {total} covered'
                + (f'; withdrawn with wontfix tickets: {", ".join(withdrawn)}' if withdrawn else '')
                + (f'; by manual proof: {", ".join(manual)}' if manual else '')
                + (f'; missing: {", ".join(missing)}' if missing else '')] if ids else []
    decisions = units.read_optional(folder / 'decisions.md') or ''
    breaking = facts(DECISION_TAIL.sub('', found.group(1))
                     for found in map(BREAKING_LINE.match, decisions.splitlines()) if found)
    finish_path = folder / FINISH_FILE
    files.check_single_link(finish_path, 'mr body')
    finish = ticket_lines.split_lines(ticket.read_text(finish_path, 'finish file')) if finish_path.is_file() else []
    held_lines = read_held(folder, 'mr body')
    finish_open = facts(ticket_lines.values_of(finish, FINISH_LABELS['--open']))
    answered = [fact for fact in finish_open if FINISH_ANSWER.search(fact)]
    review = [] if draft else review_lines(review_subjects(repo, resolution.layer.base.value))
    sections = [
        ('What changed', [f'- {fact}' for fact in facts(parsed.title for _, parsed in merged)]),
        ('Acceptance criteria', criteria),
        ('Accepted by owner', [f'- {fact} ({where(number) if number else "held"})'
                               for number, problem, answer in held.answered_findings(held_lines)
                               if (fact := plain(f'{problem} — {answer}'))]
                              + [f'- {fact} (finish)' for fact in answered]),
        ('Still open', [f'- {fact} (ticket {path.name[:2]})' for path, parsed in merged
                        if not NO_OPEN.fullmatch(parsed.open.strip()) and (fact := plain(parsed.open))]
                       + [f'- {fact} (finish)' for fact in finish_open if fact not in answered]
                       + [f'- {fact} (held{f", {where(number)}" if number else ""})'
                          for number, problem in held.open_findings(held_lines) if (fact := plain(problem))]),
        ('Breaking changes', [f'- {fact}' for fact in [
            *breaking, *(fact for fact in facts(ticket_lines.values_of(finish, FINISH_LABELS['--breaking']))
                         if fact not in breaking)]]),
        ('Tested', [f'- {line}' for line in tested_lines(
            merged, docs_gate,
            None if draft else gate_sha(read_state(folder / STATE_FILE), VERIFIED_LABEL))]),
        ('How to review', [HOW_TO_REVIEW_LINE, *review] if review else []),
    ]
    keys = {parsed.key for _, parsed in tickets if parsed.key and parsed.key != NO_KEY}
    key = (next(iter(keys)) if len(keys) == 1 else folder.resolve().name) if keys else NO_KEY
    summary = title_text or ticket.draft_title(ticket_lines.split_lines(text)) or folder.resolve().name
    why = plain(ticket_lines.value_of(ticket_lines.split_lines(text), WHY_KEY) or '')
    return title_line(branch_type(repo), key, summary), why, sections


def current_branch(repo):
    """The name of the current branch, '' on a detached head."""
    return gitrepo.run(repo, 'branch', '--show-current').stdout.strip()


def branch_type(repo):
    """The type before the first `/` of the current branch name when it is one of BRANCH_TYPES, else `feat`."""
    kind, slash, _ = current_branch(repo).partition('/')
    return kind if slash and kind in BRANCH_TYPES else DEFAULT_TYPE


def base_start(repo, base, section):
    """The commit the base names: the local ref `refs/remotes/origin/<base>` when it exists (no fetch), else `base`;
    when neither names a commit it is an error that names `section` and the base."""
    start = gitrepo.resolve_commit(repo, f'refs/remotes/origin/{base}') or gitrepo.resolve_commit(repo, base)
    if start is None:
        raise RecordError(f'{section}: neither refs/remotes/origin/{base} nor {base} names a commit in {repo}')
    return start


def branch_subjects(repo, base):
    """The subjects of the commits on the current branch that are not on the base (see `base_start`), oldest first,
    merges left out."""
    start = base_start(repo, base, 'What changed')
    done = gitrepo.run(repo, 'log', '--no-merges', '--reverse', '--format=%s', '--end-of-options', f'{start}..HEAD')
    return done.stdout.splitlines()


def review_subjects(repo, base):
    """(subject, is a merge) of every commit on the first-parent chain of the current branch that is not on the base
    (see `base_start`), oldest first; an unresolved base is an error that names How to review."""
    start = base_start(repo, base, 'How to review')
    done = gitrepo.run(repo, 'log', '--first-parent', '--reverse', '-z', '--format=%P%x00%s', '--end-of-options',
                       f'{start}..HEAD')
    fields = done.stdout.split('\0')   # parent ids, subject, per commit; a subject holds no NUL
    return [(subject, len(parents.split()) > 1) for parents, subject in zip(fields[::2], fields[1::2])]


def review_lines(commits):
    """The `- <fact>` lines of How to review for (subject, is a merge) pairs: commits in a row with the same `plain`
    form share one line, which ends with their count when there are two or more. A subject that `plain` drops is not
    counted and does not separate a row."""
    shown = [(fact, merge) for subject, merge in commits if (fact := plain(subject))]
    lines = []
    for fact, row in groupby(shown, key=lambda commit: commit[0]):
        merges = [merge for _, merge in row]
        count = f' ({len(merges)} {"merges" if all(merges) else "commits"})' if len(merges) > 1 else ''
        lines.append(f'- {fact}{count}')
    return lines


def adhoc_parts(path, repo, resolution, key_line, title_text):
    """(title, why, sections) of an ad-hoc ticket file; the title and `title_text` are as in `unit_parts`."""
    text, parsed = ticket.load(path, key_line)
    why = plain(ticket_lines.value_of(ticket_lines.split_lines(text), WHAT_TO_BUILD_KEY) or '')
    subjects = branch_subjects(repo, resolution.layer.base.value)
    title = title_line(branch_type(repo), parsed.key or NO_KEY,
                       title_text or parsed.title.removeprefix(ticket.ADHOC_TITLE_PREFIX))
    return title, why, [('What changed', [f'- {fact}' for fact in facts(subjects)])]


def render(title, why, sections, draft):
    """(file text, body): the file is the Title line, a blank line, then the body. The Why starts with a capital
    letter here, the one place that does it for a unit, an ad-hoc ticket, the full body and the draft."""
    why = why[:1].upper() + why[1:]
    if draft:
        body = '\n'.join(([why] if why else []) + [WIP_LINE])
    else:
        blocks = ([('Why', [why])] if why else []) + sections
        body = '\n\n'.join('\n'.join([f'## {name}', '', *lines]) for name, lines in blocks if lines)
    return f'Title: {title}\n\n{body}\n', body


def check_privacy(label, title, body):
    """Refuse the title or a body line that `privacy.privacy_problems` names (ADR-0003), naming the section it is in
    (`title`, or the last `## ` heading before the line; a draft body has none). It is the one check `mr body` runs
    before it writes the file and `mr put` runs on the file before it sends it, which may have been edited by hand."""
    section = 'title'
    for line in [title, *body.splitlines()]:
        if line.startswith('## '):
            section = line[3:].strip()
        problems = privacy.privacy_problems(line)
        if problems:
            raise RecordError(f'{label}: the {section} section holds {" and ".join(problems)}; '
                              'describe it in your own words')
        if section == 'title':
            section = 'body'   # the lines after the title, until a heading


class Target(NamedTuple):
    """What an action works on: `unit` is True for a work unit folder, False for an ad-hoc ticket; `body` is the
    MR body file and `state` the MR file (mr.md) of that unit or ticket."""
    unit: bool
    body: Path
    state: Path


def locate(target):
    """The Target of a work unit folder or an ad-hoc ticket file (a file outside `.anomaly/adhoc/` is refused)."""
    target = Path(target)
    if target.is_dir():
        if units.unit_home(target) not in units.OWNER_HOME_DIRS or units.is_adhoc(target.resolve()):
            raise RecordError(f'{target}: not a work-unit folder (a folder in {" or ".join(units.OWNER_HOME_DIRS)}, '
                              f'not {TICKET_ADHOC_DIR.name})')
        return Target(True, target / BODY_FILE, target / STATE_FILE)
    if not target.is_file():
        raise RecordError(f'{target}: not a work-unit folder or a ticket file')
    if not units.is_adhoc(target.resolve().parent):
        raise RecordError(f'{target}: a ticket file must be an ad-hoc ticket (in {TICKET_ADHOC_DIR}); '
                          'give the work-unit folder for a unit')
    return Target(False, target.with_name(target.stem + ADHOC_SUFFIX), target.with_name(target.stem + ADHOC_STATE_SUFFIX))


def run_body(args, environ):
    home = paths.resolve_home(args.home, environ)
    target = Path(args.target)
    docs_gate = None
    if args.docs_gate is not None:
        docs_gate = records.require_one_line('--docs-gate', args.docs_gate)
        privacy.check_text('mr body', '--docs-gate', docs_gate)
    title_text = None
    if args.title is not None:
        title_text = records.require_one_line('--title', args.title)
        privacy.check_text('mr body', '--title', title_text)
    found = locate(target)
    repo = gitrepo.repo_for(args.repo)
    resolution = ports.resolve(home, repo)
    key_line = ports.key_line_of(resolution)
    if found.unit:
        parts = unit_parts(target, repo, resolution, key_line, docs_gate, args.draft, title_text)
    else:
        if docs_gate is not None:
            raise RecordError('--docs-gate is for a work unit: the light-path body has no Tested section')
        parts = adhoc_parts(target, repo, resolution, key_line, title_text)
    (title, cut), why, sections = parts
    text, body = render(title, why, sections, args.draft)
    check_privacy('mr body', title, body)
    files.write_text(found.body, text)
    print(found.body)
    if cut:
        print(CUT_NOTE, file=sys.stderr)
    return 0


# ---------- put, ready, show, reviewed and verified ----------

def read_state(path):
    """{label: value} of the lines of the MR file that have a value; {} when the file is absent."""
    if not path.is_file():
        return {}
    lines = ticket_lines.split_lines(ticket.read_text(path, 'MR file'))
    return {label: value for label in STATE_LABELS if (value := ticket_lines.value_of(lines, label))}


def write_state(path, state):
    """The MR file: the lines of `state` in STATE_LABELS order."""
    files.write_text(path, ''.join(f'{label}: {state[label]}\n' for label in STATE_LABELS if label in state))


def read_title_and_body(path, target):
    """(title, body) of an MR body file: the title from the first `Title:` line, the body from the lines after the
    blank line that follows it."""
    if not path.is_file():
        raise RecordError(f'{path}: no MR body file; run `mr body {target}` first')
    lines = files.read_input(path).splitlines()
    title = TITLE_LINE.fullmatch(lines[0]) if lines else None
    if title is None or len(lines) < 2 or lines[1].strip():
        raise RecordError(f'{path}: the file does not start with a `Title: <text>` line and a blank line; '
                          f'run `mr body {target}` again')
    return title[1], '\n'.join(lines[2:]).strip()


def project_of(repo, name):
    """The project of the `origin` remote for the adapter `name`, or None when there is no origin. An origin on
    another host than the adapter's (a self-hosted one too) is an error naming the host."""
    found = gitrepo.origin_host_project(repo)
    if found is None:
        return None
    host, project = found
    if host != ADAPTERS[name].HOST:
        raise RecordError(f'the origin remote is on {host}, but the {name} adapter works with {ADAPTERS[name].HOST} only')
    return project


def tool_and_project(repo, resolution):
    """(adapter name, origin project) of the MR tool for `repo`: the name is None on the mr port's core default and
    the project None then or with no `origin` remote, which is when there is no MR to call (`put` prints only,
    `ready` writes a unit's `Ready:` line alone, `show` is an error). An unknown port value or an origin on another
    host raises."""
    name = ports.adapter_name(resolution, 'mr', constants.MR_ADAPTERS, 'MR')
    return name, None if name is None else project_of(repo, name)


def no_mr_reason(name):
    """Why there is no MR to call, for the adapter name of tool_and_project when its project is None."""
    return 'the mr port is on its core default' if name is None else 'the repository has no origin remote'


def mr_number(link, state_file):
    found = MR_NUMBER.fullmatch(link)
    if found is None:
        raise RecordError(f'{state_file}: the MR line has no merge request number at the end of its link')
    return found[1]


def print_only(title, body, reason):
    """The core-default `put`: the title and the body for the user to paste; nothing leaves the machine."""
    print(f'Title: {title}\n\n{body}')
    print(f'note: nothing was sent: {reason}', file=sys.stderr)


def check_same_mr(tool, project, number, link, repo, environ):
    """Refuse (before a change) an MR line that is not this repository's MR of the current branch: the MR the
    origin project answers for `number` must have the link of the MR line, and its source branch must be the
    current branch. A link of another project, or a stale or hand-written one, never changes another MR.
    Returns True when that MR is a draft."""
    shown, _, draft, source, _ = ports.call_tool(ADAPTER_ERRORS, tool.view_mr, project, number, environ=environ)
    if shown.rstrip('/').lower() != link.rstrip('/').lower():
        raise RecordError(f'the MR line names {link}, but merge request {number} of the origin project is {shown}; '
                          'it is not an MR of this repository')
    branch = current_branch(repo)
    if source != branch:
        raise RecordError(f'the MR {link} has the source branch "{source}", but the current branch is '
                          f'"{branch or "(detached head)"}"; check out the branch of the MR')
    return draft


def require_confirmed(args, resolution, action):
    """Refuse a `put` or `ready` that would reach the MR tool while the `outward_confirm` stop is `ask`, unless the
    call carries `--confirmed` (ship passes it after the user's yes, ADR-0056)."""
    if resolution.user_stops[OUTWARD_STOP].value == ASK and not args.confirmed:
        raise RecordError(f'mr {action}: the {OUTWARD_STOP} stop is {ASK}; ask the user, then run it again with '
                          '--confirmed')


def run_put(args, environ):
    home = paths.resolve_home(args.home, environ)
    found = locate(args.target)
    repo = gitrepo.repo_for(args.repo)
    resolution = ports.resolve(home, repo)
    name, project = tool_and_project(repo, resolution)
    title, body = read_title_and_body(found.body, args.target)
    check_privacy('mr put', title, body)
    if project is None:
        print_only(title, body, no_mr_reason(name))
        return 0
    require_confirmed(args, resolution, 'put')
    tool = ADAPTERS[name]
    state = read_state(found.state)
    if MR_LABEL in state:
        number = mr_number(state[MR_LABEL], found.state)
        draft = check_same_mr(tool, project, number, state[MR_LABEL], repo, environ)
        ports.call_tool(ADAPTER_ERRORS, tool.update_mr, project, number, title, body, draft, environ=environ)
    else:
        branch = current_branch(repo)
        if not branch:
            raise RecordError('the head is detached: check out the branch of the work to open its MR')
        state[MR_LABEL] = ports.call_tool(ADAPTER_ERRORS, tool.create_mr, project, title, body, branch,
                                          resolution.layer.base.value, environ=environ)
        write_state(found.state, state)
    print(state[MR_LABEL])
    return 0


def mr_link(state, found, target):
    """The link of the `MR:` line in `state` (read_state of found.state); no such line is an error that says to
    run `mr put` first."""
    link = state.get(MR_LABEL)
    if link is None:
        raise RecordError(f'{found.state}: no MR line; run `mr put {target}` first')
    return link


def existing_mr(args, environ):
    """(adapter module, project, number, link, repo, Target) of the MR in the MR file, for `ready` and `show`."""
    home = paths.resolve_home(args.home, environ)
    found = locate(args.target)
    repo = gitrepo.repo_for(args.repo)
    name, project = tool_and_project(repo, ports.resolve(home, repo))
    if name is None:
        raise RecordError('the mr port is on its core default: there is no MR tool to call '
                          '(set mr_tool in the profile or in the repo override file, not to `none`)')
    link = mr_link(read_state(found.state), found, args.target)
    if project is None:
        raise RecordError('the repository has no origin remote: there is no MR to call')
    return ADAPTERS[name], project, mr_number(link, found.state), link, repo, found


def ready_of(state):
    """(sha, branch) of the `Ready: <sha> <branch>` value in `state` (read_state), or None when it has no such
    line or the line names no branch."""
    sha, _, branch = state.get(READY_LABEL, '').partition(' ')
    return (sha, branch.strip()) if sha and branch.strip() else None


def gate_sha(state, label):
    """The sha of the `Reviewed:` or `Verified:` line in `state` (read_state), the first word of its value; None
    with no line."""
    value = state.get(label)
    return value.split()[0] if value else None


def run_ready(args, environ):
    found = locate(args.target)
    if found.unit:
        unanswered = held.unanswered_numbers(read_held(args.target, 'mr ready'))
        if unanswered:
            raise RecordError(f'mr ready: {held.HELD_FILE} holds {len(unanswered)} held line(s) with no answer, the '
                              f'first is line {unanswered[0]}; end each with held close before the MR is ready')
    repo = gitrepo.repo_for(args.repo)
    resolution = ports.resolve(paths.resolve_home(args.home, environ), repo)
    name, project = tool_and_project(repo, resolution)
    if project is None and found.unit:   # no MR to mark ready: the line alone records ship's ready step (D-56)
        branch = current_branch(repo)
        if not branch:
            raise RecordError('the head is detached: check out the integration branch to write its Ready line')
        if branch == resolution.layer.base.value:
            raise RecordError(f'the current branch is the base branch {branch}: check out the integration branch '
                              'to write its Ready line')
        state = read_state(found.state)
        state[READY_LABEL] = f'{gitrepo.require_commit(repo, "HEAD")} {branch}'
        write_state(found.state, state)
        print(f'{READY_LABEL}: {state[READY_LABEL]} (no MR to mark ready: {no_mr_reason(name)})')
        return 0
    tool, project, number, link, repo, found = existing_mr(args, environ)
    require_confirmed(args, resolution, 'ready')
    check_same_mr(tool, project, number, link, repo, environ)   # the current branch is the MR's source branch
    ready = f'{gitrepo.require_commit(repo, "HEAD")} {current_branch(repo)}' if found.unit else None
    ports.call_tool(ADAPTER_ERRORS, tool.ready_mr, project, number, environ=environ)
    if ready is not None:   # an ad-hoc ticket's MR file holds only the MR line
        state = read_state(found.state)
        state[READY_LABEL] = ready
        write_state(found.state, state)
    print(f'{link}\nstate: ready for review')
    return 0


def run_show(args, environ):
    tool, project, number, *_ = existing_mr(args, environ)
    link, state, draft, _, mergeable = ports.call_tool(ADAPTER_ERRORS, tool.view_mr, project, number, environ=environ)
    print(f'{link}\nstate: {state}{", draft" if draft else ""}\nmergeable: {mergeable}')
    return 0


def handed_over(handler):
    """`handler` (args, environ -> exit code) with a blocked MR tool (ports.ToolDenied) answered by the terminal line
    of the call (denied.pasted_text) and exit constants.CI_DENIED. A call with no `--home` gets the home it used, since
    the user's terminal may find another one. The tool's error goes to standard error as one `note:` line, so the
    cause is seen. With no line to print, the error stands."""
    def run(args, environ):
        try:
            return handler(args, environ)
        except ports.ToolDenied as error:
            home = [] if args.home is not None else ['--home', paths.resolve_home(None, environ).as_posix()]
            pasted = denied.pasted_text([*args.argv, *home])
            if pasted is None:
                raise
            cause = ''.join(char if char.isprintable() else '?' for char in str(error))   # ESC could hide the line
            print(f'note: the MR tool is blocked: {cause}', file=sys.stderr)
            print(pasted)
            return constants.CI_DENIED
    return run


def ready_units(repo):
    """The work-unit folders in the unit homes of the main checkout whose MR file has a `Ready:` line, by name; a
    folder whose MR file cannot be read stays in, so `run_cleanup` prints its error as that unit's line."""
    root = gitrepo.shared_root(repo)
    return [folder for home in units.OWNER_HOME_DIRS if (root / home).is_dir()
            for folder in sorted((root / home).iterdir())
            if folder.is_dir() and not units.is_adhoc(folder.resolve()) and has_ready_line(folder)]


def has_ready_line(folder):
    """True when the folder's MR file has a `Ready:` line or cannot be read (RecordError)."""
    try:
        return ready_of(read_state(folder / STATE_FILE)) is not None
    except RecordError:
        return True


def cleanup_one(args, environ, repo, target):
    """(exit code, line) of `mr cleanup` for one target. The guard is the MR state `merged` and the MR source branch
    being the branch of the `Ready:` line (the view of the MR tool), never `git branch -d`, which also deletes an
    unmerged branch while its remote-tracking ref exists."""
    found = locate(target)
    name = Path(target).resolve().name
    lines = read_state(found.state)
    ready = ready_of(lines)
    if ready is None:
        return 0, f'{name}: no {READY_LABEL} line in {found.state}; nothing deleted'
    branch = ready[1]
    if gitrepo.resolve_commit(repo, f'refs/heads/{branch}') is None:
        return 0, f'{name}: no local branch {branch}; nothing deleted'
    tool_name, project = tool_and_project(repo, ports.resolve(paths.resolve_home(args.home, environ), repo))
    if project is None:
        return 0, f'{name}: {no_mr_reason(tool_name)}; nothing deleted'
    if MR_LABEL not in lines:
        return 0, f'{name}: no MR line in {found.state}; nothing deleted'
    number = mr_number(lines[MR_LABEL], found.state)
    _, state, _, source, _ = ports.call_tool(ADAPTER_ERRORS, ADAPTERS[tool_name].view_mr, project, number,
                                             environ=environ)
    if state != 'merged':
        return 0, f'{name}: the MR is {state}; nothing deleted'
    if source != branch:
        return 0, f'{name}: the MR source is {source}, not {branch}; nothing deleted'
    lines[MERGED_LABEL] = f'{ready[0]} {branch}'   # first: `conduct next` reads it as done once the branch is gone
    write_state(found.state, lines)
    failed = gitrepo.remove_stale_worktree(repo, branch)   # then: a worktree whose folder is gone holds its branch
    swept = ''
    if failed and READ_ONLY in failed:
        swept = f'{name}: the worktree record of {branch} is left to the harness sweep (read-only under the sandbox)\n'
    elif failed:
        return 2, f'{name}: the MR is merged, but git worktree remove failed, so {branch} is kept: {failed}'
    refused = gitrepo.delete_branch(repo, branch)
    if refused:
        return 2, f'{swept}{name}: the MR is merged, but git branch -d refused, so {branch} is kept: {refused}'
    return 0, f'{swept}{name}: the MR is merged; deleted the branch {branch}'


def run_cleanup(args, environ):
    """With no target, an error of one unit (a RecordError; ports.call_tool turns a tool error into one) is that
    unit's line and exit 2, and the next unit still runs; with a target it stops the command as usual."""
    repo = gitrepo.repo_for(args.repo)
    code = 0
    for target in [args.target] if args.target else ready_units(repo):
        try:
            result, line = cleanup_one(args, environ, repo, target)
        except RecordError as error:
            if args.target:
                raise
            result, line = 2, f'{Path(target).name}: {error}; nothing deleted'
        print(line)
        code = max(code, result)
    return code


def open_wave_proofs(folder):
    """The names of the unit's tickets that hold an old open `Proof: look wave <n>` line: the full value is read,
    since `Ticket.proof_kinds` keeps only the kind word and a report path reads as `look` too."""
    return [path.stem for path in frontier.ticket_paths(folder / units.TICKETS_DIR)
            if any(map(ticket_write.is_wave_proof,
                       ticket_lines.values_of(ticket_lines.split_lines(ticket.read_text(path)), 'Proof')))]


def write_gate(args, label):
    found = locate(args.target)
    if not found.unit:
        raise RecordError(f'{args.target}: mr {label.lower()} is for a work-unit folder; an ad-hoc ticket keeps its '
                          f'own line: run `ticket {label.lower()} <ticket> <sha>`')
    if label == VERIFIED_LABEL and (waiting := open_wave_proofs(Path(args.target))):
        raise RecordError(f'mr verified: an open `Proof: {ticket_lines.LOOK} {ticket_lines.PROOF_WAVE} <n>` line in '
                          f'{", ".join(waiting)}; run that ticket’s UI check and record its report path first '
                          f'(`ticket proof <ticket> {ticket_lines.LOOK} <report path>`)')
    sha = gitrepo.require_commit(gitrepo.repo_for(args.repo), args.ref)
    state = read_state(found.state)
    state[label] = sha
    write_state(found.state, state)
    print(f'{label}: {sha}')
    return 0


def run_reviewed(args, environ):
    return write_gate(args, REVIEWED_LABEL)


def run_verified(args, environ):
    return write_gate(args, VERIFIED_LABEL)


# ---------- finish ----------

def run_finish(args, environ):
    lines = []
    for option, item in args.items or []:   # every item is checked before anything is written
        item = records.require_one_line(f'mr finish: {option}', item)
        privacy.check_text('mr finish', option, item)
        if option == '--open' and not FINISH_ANSWER.search(item):
            raise RecordError(f'mr finish: --open {item} is refused; the item must hold " — accepted: " or " — later: " '
                              'followed by the answer')
        lines.append((option, item))
    if not lines:
        raise RecordError('mr finish: give at least one --open or --breaking item')
    if not locate(args.target).unit:
        raise RecordError(f'{args.target}: mr finish is for a work-unit folder; an ad-hoc ticket has no finish file')
    path = Path(args.target) / FINISH_FILE
    files.check_single_link(path, 'mr finish')
    present = ticket_lines.split_lines(files.read_input(path, keep_bom=True)) if path.is_file() else []
    ending = ticket_lines.line_ending(present)
    written = {(option, found) for option, label in FINISH_LABELS.items()
               for found in ticket_lines.values_of(present, label)}
    new = [f'{FINISH_LABELS[option]}: {item}' for option, item in dict.fromkeys(lines) if (option, item) not in written]
    if new:
        separator = ending if present and not present[-1][1] else ''
        files.append_single_link(path, separator + ''.join(line + ending for line in new), 'mr finish')
    print(path)
    return 0
