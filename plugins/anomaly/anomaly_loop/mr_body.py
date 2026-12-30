"""mr_body: the text of the MR body, for `mr body` (`run_body`).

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
"""
import re
import sys
from itertools import groupby
from pathlib import Path

from . import (check_stories, files, frontier, gitrepo, held, mr_state, paths, ports, privacy, records, ticket,
               ticket_lines, ticket_write, units)
from .constants import TICKET_STATUS_DONE, TICKET_STATUS_HUMAN, TICKET_STATUS_WONTFIX
from .files import RecordError

FINISH_FILE = 'finish.md'                # the finish results, in a work unit folder; written only by `mr finish`
FINISH_LABELS = {'--open': 'Open', '--breaking': 'Breaking'}   # the line label of each `mr finish` option
TITLE_LINE = re.compile(r'Title:[ \t]*(\S.*?)[ \t]*')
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
    ids, _ = check_stories.ac_ids(text)
    missing = [ac for ac, _ in check_stories.uncovered_acs(text, (parsed for _, parsed in merged))]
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
            None if draft else mr_state.gate_sha(mr_state.read_state(folder / mr_state.STATE_FILE),
                                                 mr_state.VERIFIED_LABEL))]),
        ('How to review', [HOW_TO_REVIEW_LINE, *review] if review else []),
    ]
    keys = {parsed.key for _, parsed in tickets if parsed.key and parsed.key != NO_KEY}
    key = (next(iter(keys)) if len(keys) == 1 else folder.resolve().name) if keys else NO_KEY
    summary = title_text or ticket.draft_title(ticket_lines.split_lines(text)) or folder.resolve().name
    why = plain(ticket_lines.value_of(ticket_lines.split_lines(text), WHY_KEY) or '')
    return title_line(branch_type(repo), key, summary), why, sections


def branch_type(repo):
    """The type before the first `/` of the current branch name when it is one of BRANCH_TYPES, else `feat`."""
    kind, slash, _ = mr_state.current_branch(repo).partition('/')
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
    found = mr_state.locate(target)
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
