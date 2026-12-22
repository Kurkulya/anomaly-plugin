"""check: the invariants the pipeline enforces from ticket files and git, as one command.

  pre-merge   exit 0 only when `Reviewed:` and one of `Green:` or `Verified:` name the head being merged
              (`Reviewed:` may be older when only clean merges of the integration branch came after it), the
              acceptance test is unchanged since its red commit (or the ticket notes why, or it has no
              behaviour AC), and the ticket has its `Proof:` lines
  pre-push    exit 0 only when `Reviewed:` and `Verified:` both name the current head: in the mr.md of a
              work-unit folder, or in an ad-hoc ticket; each stale or missing line is one line, exit 1
  stories     exit 1 when stories.md or decisions.md of a work unit breaks the shapes in
              docs/formats.md, or an AC names a missing reference/ or explore/ file, or references.md
              breaks its shape, order or files; oversize files and a bad D-n cite only warn
  slice       exit 1 when the tickets of a work unit cannot be run by build (an AC in no Covers:,
              a missing line, a bad Status:, a bad Model:, a blocker with no reason, no file or in a
              cycle, a path:NN anchor, a missing reference/ or explore/ file an AC names); a ticket over 5 KB (copied lines not counted) only warns, and so does one whose
              Touches: names README.md or the glossary file with no docs AC in its Covers:, or whose Size: line is missing, in another shape or outside 100-400 with no reason. Prints as
              `stories` does (`slice check passed`); with no error the plan (`at the start:`, `after`,
              `waits for` and `critical path:` lines) prints after the warnings, before the passed line.
  subagent-bash  the PreToolUse hook check (ADR-0022): reads the hook JSON on standard input and
              prints a deny when a subagent's Bash command writes a file through the shell; exit 0
              always, and no output for anything else (it fails open)

`stories` prints each error as one line, `<file>:<line>: <problem> (<allowed shape>)`, then each
warning as `warning: <file>: ...`; it exits 1 on any error, 0 otherwise (clean prints one
`stories check passed` line), and 2 with one `anomaly:` line for a folder that is not there.

The next two paragraphs are about pre-merge only. Each failed invariant is one line on stdout, named
by its ticket line (`Reviewed:`, `Green:`, `Verified:`, `Red:`, `Test:`, `Proof:`), and the exit code is 1, as for
`ticket gate`; an error (a missing ticket, a `--head` or `--onto` that is not a commit) is one `anomaly:`
line and exit 2. Only the index's file stats and the objects of a repeated merge are written:
`git update-index --refresh` runs first, so a file dirty by its stat only (for example a line-ending
change) cannot make the merge that follows refuse. A passing check prints a `note:` line for a test
file excused by `Red-changed:`, then one `passed` line. The ticket lines are read with ticket.load;
every commit id in them is normalised with git before it is compared, so a short id equals the full
one. The test file is read from git at the `Red:` commit and at the head, or at the `Reviewed:`
commit when an older review is kept.

An older review is kept (ADR-0111, review_kept) when every commit on the first-parent line from the
`Reviewed:` commit to the head is a two-parent merge whose second parent is on the integration branch
(`--onto`, else the checked-out branch) and `git merge-tree` repeats it to the same tree, and that
branch does not already hold the head.

A `Red-changed:` line excuses a change to the test file since the `Red:` commit, and also a missing
`Red:` line (a docs-only ticket has no acceptance test); the check then passes and prints the reason
as a `note:` line. The ticket keeps no order between its lines, so `ticket red` removes the earlier
`Red-changed:` lines when it records the first `Red:` line or a different sha: each reason covers
only the edits after the red commit it was written for.

A ticket with ACs and none of them `behaviour` (ticket.ac_kinds: an untagged copy is behaviour) needs
no `Red:` line. Every ticket, with a `Red:` or `Red-changed:` line or not, needs a `Proof:` line
(`ticket proof`) for each of look and measure its ACs use; `Proof: look wave <n>` counts as look.
"""
import argparse
import glob
import json
import re
import shlex
import sys
from itertools import combinations
from pathlib import Path, PurePosixPath, PureWindowsPath

from . import files, gitrepo, log, paths, ports, profile, ticket
from .constants import (GLOSSARY_FILE_CORE, KEY_LINE_CORE, PROOF_KINDS, TICKET_ADHOC_DIR, TICKET_FIELD_SEPARATOR, TICKET_NUMBER_DIGITS, TICKET_STATUS_DONE,
                        TICKET_STATUS_HUMAN, TICKET_STATUS_IN_PROGRESS, TICKET_STATUS_NEEDS_INFO,
                        TICKET_STATUS_READY, TICKET_STATUS_WONTFIX)
from .hosts.claude.hooks import subagent_bash
from .records import is_date


def fix_suffix(fix):
    """The end of a failed line that names the CLI command which fixes it; '' when there is no command."""
    return f'; fix: {fix}' if fix else ''


def repo_option(repo_arg):
    """The ` --repo <path>` end of a printed fix command when the check ran with `--repo`, else ''."""
    return f' --repo {shlex.quote(repo_arg)}' if repo_arg else ''


def head_problem(repo, key, value, head, what='merged', fix=None, why=''):
    """One line when the ticket's `<key>:` value is not the head being `what` (merged, or pushed), else None.
    `why` follows that statement when the value is a commit other than the head; the line ends with the `fix`
    command when one is given."""
    if not value:
        return f'{key}: no {key}: line; the head being {what} ({gitrepo.short(head)}) has no record{fix_suffix(fix)}'
    found = ticket.named_commit(repo, value)
    if found is None:
        return f'{key}: {ticket.not_a_commit(value)}{fix_suffix(fix)}'
    if found != head:
        return f'{key}: {value} is not the head being {what} ({gitrepo.short(head)}){why}{fix_suffix(fix)}'
    return None


def review_kept(repo, reviewed, head, onto, onto_name):
    """(kept, why) for a `Reviewed:` commit that is not the head. It is kept when every commit on the first-parent
    line from it to the head is a merge of the integration branch (the commit `onto`; `onto_name` is its `--onto`
    value, None when not given and the branch is HEAD) that git can repeat without a conflict to the same tree
    (ADR-0111), unless that branch already holds the head. `why` says what is wrong for the refused line; '' when
    the reviewed commit is not on that line, so there is nothing to add."""
    name = onto_name or 'HEAD'
    try:
        commits = gitrepo.first_parent_line(repo, reviewed, head)
        if commits is None:
            return False, ''
        if gitrepo.is_ancestor(repo, head, onto):
            hint = '' if onto_name else '; name the integration branch with --onto <branch>'
            return False, f'; {name} already holds the head, so it cannot show which merges came after the review{hint}'
        for commit in commits:
            refused = f'; the review is not kept: {gitrepo.short(commit.sha)}'
            if len(commit.parents) != 2 or not gitrepo.is_ancestor(repo, commit.parents[1], onto):
                return False, f'{refused} is not a two-parent merge of a commit on {name}'
            tree = gitrepo.merged_tree(repo, *commit.parents)
            if tree is None:
                return False, f'{refused} is a merge that had a conflict'
            if tree != commit.tree:
                return False, f'{refused} is a merge that holds a hand edit'
    except gitrepo.GitError as error:
        return False, f'; the review is not kept, git cannot check the later commits: {error}'
    return True, ''


def acceptance_test_result(repo, parsed, commit, target, repo_arg=None, where='the head'):
    """(problem, note) for the acceptance test rule: the file at `commit` (called `where` in messages: the head,
    or the reviewed commit of a kept review) equals the file at the `Red:` commit, or a `Red-changed:`
    line says why it changed or why there is no `Red:` line. Each test path of the line is checked;
    the first problem wins over any note. At most one of the two is set.
    A ticket with ACs and no `behaviour` one needs no `Red:` line; its `Proof:` lines are checked apart (proof_problem)."""
    reasons = '; '.join(parsed.red_changed)
    if parsed.red is None:
        if parsed.red_changed:
            return None, f'note: no Red: line; the ticket says why: {reasons}'
        if parsed.ac_kinds and ticket.BEHAVIOUR not in parsed.ac_kinds:
            return None, None
        return ('Red: no Red: line; the acceptance test cannot be checked '
                '(record the red commit with ticket red)'), None
    sha, paths = parsed.red
    if not paths:
        return f'Red: the line is not "<sha>{TICKET_FIELD_SEPARATOR}<test path>"', None
    red = ticket.named_commit(repo, sha)
    if red is None:
        return f'Red: {ticket.not_a_commit(sha)}', None
    results = [test_file_result(repo, red, path.strip().replace('\\', '/'), commit, parsed.red_changed, reasons, target,
                                repo_arg, where)
               for path in paths.split(TICKET_FIELD_SEPARATOR)]
    problems = [problem for problem, _ in results if problem]
    notes = [note for _, note in results if note]
    return (problems[0], None) if problems else (None, notes[0] if notes else None)


def proof_problem(parsed):
    """The problem of a ticket, with or without a `Red:` or `Red-changed:` line: no `Proof:` line for a look or measure
    kind its ACs use (`Proof: look wave <n>` counts as look), else None. A docs AC needs no line."""
    missing = [kind for kind in ticket.PROOF_LINE_KINDS if kind in parsed.ac_kinds and kind not in parsed.proof_kinds]
    if not missing:
        return None
    return ('Proof: no ' + ' and no '.join(f'Proof: {kind} line' for kind in missing)
            + '; a ticket needs one for each look and measure kind its ACs use (record it with ticket proof)')


def test_file_result(repo, red, path, commit, red_changed, reasons, target, repo_arg=None, where='the head'):
    """(problem, note) for one test path of the `Red:` line, as acceptance_test_result describes. A problem
    ends with the `ticket red` command for the ticket `target` that fixes it."""
    at_red = gitrepo.file_at(repo, red, path)
    if at_red is None:
        fix = f'ticket red {shlex.quote(target)} <sha> <paths>{repo_option(repo_arg)}'
        return f'Red: {path} is not in the red commit {gitrepo.short(red)}{fix_suffix(fix)}', None
    found = gitrepo.file_at(repo, commit, path)
    if found == at_red:
        return None, None
    if red_changed:
        return None, f'note: {path} changed since its red commit {gitrepo.short(red)}; the ticket says why: {reasons}'
    changed = 'changed' if where == 'the head' else f'changed at {where}'
    what = f'is not in {where}' if found is None else changed
    fix = f"ticket red {shlex.quote(target)} --changed '<reason>'"
    return (f'Test: {path} {what} since its red commit {gitrepo.short(red)} and the ticket has no Red-changed: line'
            f'{fix_suffix(fix)}'), None


def pre_merge(repo, parsed, head, target, onto, onto_name, repo_arg=None):
    """(problems, notes) for a ticket (the reference `target` as given), the head being merged and the integration
    branch (the commit `onto`; `onto_name` is its `--onto` value, None when not given). A fix command ends with
    ` --repo <repo_arg>` when the check got one."""
    def checked(key, value, why=''):
        return head_problem(repo, key, value, head,
                            fix=f'ticket {key.lower()} {shlex.quote(target)} <sha>{repo_option(repo_arg)}', why=why)
    green, verified = checked('Green', parsed.green), checked('Verified', parsed.verified)
    tested, where = head, 'the head'   # the commit whose test file is compared
    reviewed = parsed.reviewed and ticket.named_commit(repo, parsed.reviewed)
    kept, why = False, ''
    if reviewed and reviewed != head:
        kept, why = review_kept(repo, reviewed, head, onto, onto_name)
    if kept:
        tested, where = reviewed, f'the reviewed commit {gitrepo.short(reviewed)}'
    problems = [None if kept else checked('Reviewed', parsed.reviewed, why)]
    if green and verified:   # neither line names the head
        if not parsed.green and not parsed.verified:
            tail = f' {shlex.quote(target)} <sha>{repo_option(repo_arg)}'
            fix = f'ticket green{tail} or ticket verified{tail}'
            problems.append(f'Green: no Green: or Verified: line; the head being merged ({gitrepo.short(head)}) has no record'
                            f'{fix_suffix(fix)}')
        else:
            problems += [problem for problem, value in ((green, parsed.green), (verified, parsed.verified)) if value]
    problem, note = acceptance_test_result(repo, parsed, tested, target, repo_arg, where)
    problems += [problem, proof_problem(parsed)]
    return [line for line in problems if line], [note] if note else []


def pre_push(repo, gate_lines, head, unit=None, repo_arg=None):
    """The problems for the `(label, value)` gate lines and the head being pushed, one line each, in order;
    [] when every value names the head. For a work-unit folder `unit` each line ends with its `mr` command
    (and ` --repo <repo_arg>` when the check got one)."""
    problems = [head_problem(repo, key, value, head, 'pushed',
                             fix=unit and f'mr {key.lower()} {shlex.quote(unit)} <ref>{repo_option(repo_arg)}')
                for key, value in gate_lines]
    return [line for line in problems if line]


# ---------- stories ----------

STORIES_WARN_BYTES = 6 * 1024
DECISIONS_WARN_BYTES = 8 * 1024
AC_LINE = re.compile(r'^- (AC-\d+)(?!\d)([^:]*):')   # (id, the text before the colon: '' or a proof-kind tag)
D_LINE = re.compile(r'^- D-\d+:')
SPECIFY_STAGE = 'specify'   # the stage of a log.md line (log.LINE) that names the AC ids
SPECIFY_IDS = re.compile(r'ACs: ([^;]*);')   # the start of the text of a specify line
D_TOKEN = re.compile(r'\bD-\d+')
BRACKETED = re.compile(r'\([^()]*\)|\[[^\[\]]*\]')
# The shapes below are the exact text of docs/formats.md; a test holds them to it.
AC_SHAPE = '- AC-1: <criterion>'
AC_TAG_SHAPE = '- AC-1 [' + '|'.join(PROOF_KINDS) + ']: <criterion>'
D_SHAPE = '- D-n: <decision>. Why: <one line>. Source: <where>'
SPECIFY_SHAPE = 'ACs: AC-1, AC-2, …;'
OWNER_SHAPE = '- <item> — owner: <unit, ticket or ADR>'
D_OWNER_SHAPE = '— owner: <unit, ticket or ADR>'
OWNER_MARKER = '— owner:'
TODO_KEY_SHAPE = 'TODO(<owner>, revisit YYYY-MM-DD)'
TODO_KEY = re.compile(r'TODO\([^(),]+, revisit (\d{4}-\d{2}-\d{2})\)')   # the date must also be a real one
BACKTICKED = re.compile(r'`([^`]+)`')
TICKET_REF = re.compile(r'\bticket (\d+)\b(?: (of|in) `([^`]+)`)?')   # (number, 'of' or 'in' or '', unit named after it or '')
ADR_REF = re.compile(r'\bADR-(\d{4})\b')
# A unit folder is `<root>/<one of these homes>/<name>/` and holds its tickets in TICKETS_DIR.
OWNER_HOME_DIRS = ('.anomaly',)
TICKETS_DIR = 'tickets'
ADR_FOLDER_CORE = ports.core_default('adr_folder')[0]   # the `adr_folder` port's core default
ADR_GLOBS = ('.anomaly/*/adr/{}-*.md',)   # the adr/ of every unit folder
# A file path is an owner only when it is a ticket file or an ADR file, never any file of the checkout. An ADR
# file in the `adr_folder` port's folder is matched by adr_file_name.
OWNER_FILE = re.compile(r'\.anomaly/[^/]+/tickets/\d+-[^/]+\.md|'
                        + re.escape(TICKET_ADHOC_DIR.as_posix()) + r'/[^/]+\.md|'
                        r'\.anomaly/[^/]+/adr/\d{4}-[^/]+\.md')


def owner_value(line):
    """The owner value of a line: the text after the first `— owner:`, ended at the first `. Why:` or
    `. Source:` (a decisions.md line goes on with them), or None when the line has no marker. A plain
    `owner:` in other text is ignored."""
    _, marker, owner = line.partition(OWNER_MARKER)
    return re.split(r'\. (?:Why|Source):', owner, maxsplit=1)[0] if marker else None


def owner_names_decision(line):
    """True when the owner value holds a D-n token outside brackets. A D-n in round or square brackets
    is a citation, not the owner."""
    owner = owner_value(line)
    return owner is not None and D_TOKEN.search(BRACKETED.sub('', owner)) is not None


def relative_parts(name):
    """The path parts of `name`, or () when it has none, has `..` or has an anchor (a root or a drive, read
    the POSIX way and the Windows way, so the answer is the same on every platform)."""
    path = Path(name)
    anchored = PurePosixPath(name).anchor or PureWindowsPath(name).anchor
    return () if '..' in path.parts or anchored else path.parts


def is_adhoc(folder):
    """True for the `adhoc` folder (by its name), which holds light-path tickets, not one work unit."""
    return folder.name == TICKET_ADHOC_DIR.name


def unit_folders(root, name):
    """The existing unit folders `name` names: a bare name under `<root>/.anomaly/`, or the path
    `.anomaly/<name>`. `.anomaly/adhoc/` only stores adhoc tickets and is no unit. A name the file system
    refuses (too long) names none."""
    parts = relative_parts(name)
    if len(parts) == 1:
        candidates = [root / home / name for home in OWNER_HOME_DIRS]
    elif len(parts) == 2 and parts[0] in OWNER_HOME_DIRS:
        candidates = [root / name]
    else:
        return []
    try:
        return [] if is_adhoc(Path(name)) else [path for path in candidates if path.is_dir()]
    except OSError:
        return []


def adr_folder_path(adr_folder):
    """The ADR folder as a repo-relative POSIX path with no trailing slash. A value that names no folder of the
    repo (no path part such as `.`, `..`, an absolute path or a URL) gives the core folder: an environment that keeps
    its ADRs outside the repo gets `docs/adr` (ADR-0017)."""
    parts = () if '://' in adr_folder else relative_parts(adr_folder)
    return PurePosixPath(*(parts or relative_parts(ADR_FOLDER_CORE))).as_posix()


def adr_file_name(name, adr_folder):
    """True when `name` has the shape of an ADR file, `NNNN-*.md`, directly in the ADR folder."""
    return re.fullmatch(re.escape(adr_folder_path(adr_folder)) + r'/\d{4}-[^/]+\.md', name) is not None


def owner_file_exists(root, name, adr_folder=ADR_FOLDER_CORE):
    """True when `name` is the path of an existing ticket file or ADR file (OWNER_FILE, or a file in the
    `adr_folder`). Any other file, a name with `..` or no path part, an absolute path, or a name the file
    system refuses (too long) names nothing."""
    try:
        posix = Path(name).as_posix()
        return bool(relative_parts(name)) and (OWNER_FILE.fullmatch(posix) is not None
                                               or adr_file_name(posix, adr_folder)) \
            and (root / name).is_file()
    except OSError:
        return False


def adr_globs(number, adr_folder):
    """The glob patterns, relative to the repo root, of the ADR files `NNNN-*.md` for `number` (a digit string or a
    glob such as `[0-9][0-9][0-9][0-9]`): in the `adr_folder` and in the adr/ of every unit folder."""
    return [pattern.format(number) for pattern in ADR_GLOBS] + [f'{glob.escape(adr_folder_path(adr_folder))}/{number}-*.md']


def adr_exists(root, number, adr_folder):
    """True when `NNNN-*.md` for the ADR `number` is in the `adr_folder` or in the adr/ of a unit folder."""
    return any(any(root.glob(pattern)) for pattern in adr_globs(number, adr_folder))


def ticket_exists(root, folder, number, unit):
    """True when `tickets/NN-*.md` exists in the unit folder named by `unit` (a name or path, as in
    unit_folders), or in the checked work-unit `folder` when `unit` is empty. NN is padded to the ticket
    number width."""
    units = unit_folders(root, unit.strip()) if unit else [folder]
    padded = number.zfill(TICKET_NUMBER_DIGITS)
    return any(ticket.find_blocker(path / TICKETS_DIR, padded) for path in units)


def owner_exists(owner, folder, adr_folder=ADR_FOLDER_CORE):
    """True when the owner value carries a `TODO(<owner>, revisit YYYY-MM-DD)` key with a real date, or names
    something in the checkout (no git lookup): a unit folder other than the checked one (a unit is never its
    own owner, also when its bare name is the name of the checked one), the path of a ticket or ADR file,
    `ticket NN` or `ADR-NNNN` (in the `adr_folder`, or the `adr/` of any unit folder). `ticket NN` is `tickets/NN-*.md`
    of the unit named by "of `unit`" right after it, else of the checked work-unit folder; "in `unit`" names no
    ticket. A ticket never passes on its unit alone, and a backticked unit beside a `ticket NN` counts only
    as a path to a ticket or ADR file. `<root>` is the grandparent of the work-unit folder. A bracketed text is a citation and names nothing."""
    if any(is_date(day) for day in TODO_KEY.findall(owner)):
        return True
    folder = Path(folder).resolve()
    root = folder.parent.parent
    plain = BRACKETED.sub('', owner)
    names = [name.strip() for name in BACKTICKED.findall(plain)] + [plain.replace('`', '').strip().rstrip('.')]
    refs = TICKET_REF.findall(plain)
    return (any(owner_file_exists(root, name, adr_folder)
                or not refs and name != folder.name
                and any(path.resolve() != folder for path in unit_folders(root, name))
                for name in names)
            or any(ticket_exists(root, folder, number, unit) for number, word, unit in refs if word != 'in')
            or any(adr_exists(root, number, adr_folder) for number in ADR_REF.findall(plain)))


def read_optional(path):
    """The text of a file, or None when it is not there."""
    return files.read_input(path) if path.is_file() else None


def owner_missing(shape):
    """The tail of an error line for an owner that exists nowhere in the checkout and has no TODO key."""
    return (f'an owner must exist in the checkout (a unit folder, ticket NN, ADR-NNNN, or the path of a ticket or ADR file) '
            f'or carry {TODO_KEY_SHAPE}; a person or a skill needs the key and a placeholder is never an owner ({shape})')


def ac_ids(text):
    """(ids, errors) for the `- AC-n:` lines of stories.md, tagged (`- AC-n [look]:`) or not: ids maps each AC id
    to the number of the first line that holds it; a repeated id is an error, and so is any text between the id and the
    colon that is not ` [<proof kind>]` (the line still counts as that AC). No owner is looked up."""
    ids, errors = {}, []
    for number, line in enumerate(text.splitlines(), 1):
        match = AC_LINE.match(line)
        if not match:
            continue
        ac, tag = match.groups()
        if tag and not re.fullmatch(ticket.AC_TAG, tag):
            errors.append(f'stories.md:{number}: "{tag.strip()}" after {ac} is no proof-kind tag; an AC carries one '
                          f'of {", ".join(PROOF_KINDS)} or no tag ({AC_TAG_SHAPE})')
        if ac in ids:
            errors.append(f'stories.md:{number}: {ac} is already used on line {ids[ac]}; '
                          f'each AC id is unique ({AC_SHAPE})')
        else:
            ids[ac] = number
    return ids, errors


def uncovered_acs(text, parsed_tickets):
    """(AC id, line number) for each AC of a stories text (ac_ids) that no ticket's `Covers:` names, in file order.
    `parsed_tickets` are `ticket.Ticket` values. `check slice` and `frontier` both use it."""
    covered = {ac for parsed in parsed_tickets for ac in parsed.covers}
    return [(ac, number) for ac, number in ac_ids(text)[0].items() if ac not in covered]


def stories_errors(text, folder, look_up_owners=True, adr_folder=ADR_FOLDER_CORE):
    """Errors for stories.md: duplicate AC ids and Out of scope lines with no `— owner:`, an owner that names a D-n
    outside brackets, or an owner that is not found in the checkout and has no TODO key (the work-unit
    `folder` and the `adr_folder` resolve the names; `look_up_owners=False` skips that last check). Also the ids found."""
    found, errors = ac_ids(text)
    for number, line in out_of_scope_lines(text):
        if OWNER_MARKER not in line:
            errors.append(f'stories.md:{number}: an Out of scope line needs the marker — owner: ({OWNER_SHAPE})')
        elif owner_names_decision(line):
            errors.append(f'stories.md:{number}: an owner is a unit, ticket or ADR, not a D-n ({OWNER_SHAPE})')
        elif look_up_owners and not owner_exists(owner_value(line), folder, adr_folder):
            errors.append(f'stories.md:{number}: {owner_missing(OWNER_SHAPE)}')
    return errors, found


def decisions_errors(text, folder, look_up_owners=True, adr_folder=ADR_FOLDER_CORE):
    """Errors for decisions.md: a `- D-<n>:` line with no `Source:`, or whose `— owner:` names a D-n outside brackets
    or is not found in the checkout and has no TODO key (`look_up_owners=False` skips that last check). A
    `T-n` line needs no Source."""
    errors = []
    for number, line in enumerate(text.splitlines(), 1):
        if not D_LINE.match(line):
            continue
        if 'Source:' not in line:
            errors.append(f'decisions.md:{number}: a decision needs a Source: ({D_SHAPE})')
        elif owner_names_decision(line):
            errors.append(f'decisions.md:{number}: an owner is a unit, ticket or ADR, '
                          f'not a D-n ({D_OWNER_SHAPE})')
        elif look_up_owners and (owner := owner_value(line)) is not None \
                and not owner_exists(owner, folder, adr_folder):
            errors.append(f'decisions.md:{number}: {owner_missing(D_OWNER_SHAPE)}')
    return errors


COMMIT_HASH = re.compile(r'\b[0-9a-f]{7,40}\b')
QUOTE_BEFORE_CITE = re.compile(r'`([^`]+)` \(`?$')
CITE_QUOTE_LINES = 2


def decisions_cite_warnings(text, root):
    """Warnings for the `path:NN` cites of the `- D-<n>:` lines of decisions.md, each path read from the repo
    `root`: a file that is not there, a line past its end, and a backticked quote right before the cite (as
    in "`name` (`path:NN`)") that is not on the cited line or within 2 lines of it. A bare `:NN` is checked
    against the last full path cite before it on the line. A line that names a commit hash (7 to 40 hex
    characters) is skipped, and so is an indented line (an `Amended` line)."""
    warnings = []
    split_files = {}   # path -> its lines, read once
    missing = set()   # paths already warned about as not a file
    for number, line in enumerate(text.splitlines(), 1):
        if not D_LINE.match(line) or COMMIT_HASH.search(line):
            continue
        d_n = line.split(':', 1)[0][2:]
        path = None
        for match in CITE.finditer(line):
            cite = match.group()
            bare = cite.startswith(':')
            if bare:
                if path is None:
                    continue
            elif line.endswith(HOST_PREFIXES, 0, match.start()):
                path = None
                continue
            else:
                path = cite.rsplit(':', 1)[0]
            cited = int(cite.rsplit(':', 1)[1])
            where = f'decisions.md:{number}: {d_n} cites {path}:{cited}'
            target = root / path
            if not target.is_file():
                if not (bare and path in missing):
                    warnings.append(f'{where}, but {path} is not a file under the repo root')
                missing.add(path)
                continue
            if path not in split_files:
                split_files[path] = target.read_text(encoding='utf-8', errors='replace').splitlines()
            file_lines = split_files[path]
            if not 1 <= cited <= len(file_lines):
                warnings.append(f'{where}, but {path} has {len(file_lines)} lines')
                continue
            quoted = QUOTE_BEFORE_CITE.search(line, 0, match.start())
            if quoted is not None:
                near = file_lines[max(cited - 1 - CITE_QUOTE_LINES, 0):cited + CITE_QUOTE_LINES]
                if not any(quoted.group(1) in near_line for near_line in near):
                    warnings.append(f'{where}, but `{quoted.group(1)}` is not within {CITE_QUOTE_LINES} lines of it')
    return warnings


def logged_ac_ids(text):
    """(ids, errors) for the `specify:` lines of log.md, read with log.LINE (a line of another shape is not
    read): ids maps each AC id to the number of the first line that names it, in order; a `specify:` line
    without the `ACs: ...;` shape is an error."""
    ids, errors = {}, []
    for number, line in enumerate(text.splitlines(), 1):
        entry = log.LINE.fullmatch(line)
        if entry is None or entry.group(2) != SPECIFY_STAGE:
            continue
        match = SPECIFY_IDS.match(entry.group(3))
        if not match:
            errors.append(f'log.md:{number}: a specify: line must start its text with the ids '
                          f'({SPECIFY_SHAPE})')
            continue
        for ac in re.findall(r'AC-\d+', match.group(1)):
            ids.setdefault(ac, number)
    return ids, errors


def unit_folder(folder):
    """`folder` as a Path; a RecordError `<folder>: not a folder` when it is none (checked by stories and slice,
    and by their commands before the ports resolve through it)."""
    folder = Path(folder)
    if not folder.is_dir():
        raise files.RecordError(f'{folder}: not a folder')
    return folder


def stories(folder, adr_folder=ADR_FOLDER_CORE):
    """(errors, warnings) for a work-unit folder, each a list of one-line strings; `adr_folder` is the folder
    where an ADR owner is looked up besides the adr/ of a unit folder. A missing
    stories.md is an error line; a missing decisions.md or log.md is empty (no decisions, no
    recorded ids). Sizes over 6 KB (stories.md) and 8 KB (decisions.md) only warn, and so do the cites of
    the `- D-n:` lines (decisions_cite_warnings, read from `<root>`). A folder that is not
    `<root>/.anomaly/<unit>` gets one layout error and no owner lookup, since `<root>` is found from that
    layout. An AC that names a `reference/<file>` or `explore/<file>` path in backticks needs that file in the folder
    (named_reference_errors); a references.md, when there is one, is read by references_errors."""
    folder = unit_folder(folder)
    errors, warnings = [], []
    in_layout = folder.resolve().parent.name in OWNER_HOME_DIRS
    if not in_layout:
        errors.append('folder: a work unit is a folder at <root>/.anomaly/<unit>; '
                      'this one is not, so its owners cannot be looked up (move the folder there)')
    stories_text = read_optional(folder / 'stories.md')
    decisions_text = read_optional(folder / 'decisions.md')
    log_text = read_optional(folder / 'log.md')
    if stories_text is None:
        errors.append('stories.md: the file is missing (a work unit keeps its stories in stories.md)')
    else:
        found_errors, found = stories_errors(stories_text, folder, in_layout, adr_folder)
        errors.extend(found_errors)
        named, owned = named_references(stories_text)
        errors.extend(named_reference_errors(named, folder))
        references_text = read_optional(folder / REFERENCES_FILE)
        if references_text is not None:
            errors.extend(references_errors(references_text, folder, {name for _, _, name in named} | owned))
        logged, log_errors = logged_ac_ids(log_text or '')
        errors.extend(log_errors)
        errors.extend(f'log.md:{number}: {ac} was named by a specify: line and is gone from stories.md; '
                      f'an AC id is never renumbered (a withdrawn AC stays in place with an '
                      f'"Amended <date>:" line)'
                      for ac, number in logged.items() if ac not in found)
        if len(stories_text.encode('utf-8')) > STORIES_WARN_BYTES:
            warnings.append('stories.md: over 6 KB; consider splitting the work unit')
    if decisions_text is not None:
        errors.extend(decisions_errors(decisions_text, folder, in_layout, adr_folder))
        if len(decisions_text.encode('utf-8')) > DECISIONS_WARN_BYTES:
            warnings.append('decisions.md: over 8 KB; consider moving settled decisions out')
        if in_layout:
            warnings.extend(decisions_cite_warnings(decisions_text, folder.resolve().parent.parent))
    return errors, warnings


# ---------- slice ----------

SLICE_WARN_BYTES = 5 * 1024
STATUS_WORDS = (TICKET_STATUS_READY, TICKET_STATUS_HUMAN, TICKET_STATUS_NEEDS_INFO, TICKET_STATUS_WONTFIX,
                TICKET_STATUS_IN_PROGRESS, TICKET_STATUS_DONE)
HUMAN_STATUS = re.compile(rf'{re.escape(TICKET_STATUS_HUMAN)} \(.+\)')
TICKET_NUMBER = re.compile(rf'^(\d{{{TICKET_NUMBER_DIGITS}}})-')
# A host:port right after `://` or `@` is not path:NN; a bare example.com:8080 is reported. The whole
# match is dropped (finditer does not restart inside it), so no tail of the host is reported.
# Known gap: `see @check.py:42` and a URL path `https://host/x/check.py:42` are skipped too.
# A match starts only at a token head (no path char, or one `/` that itself starts a token, before it).
LINE_ANCHOR = re.compile(r'(?<![\w.-])(?<![\w.-]/)(?:[\w.-]+/)*\.*[\w-][\w.-]*\.[A-Za-z]\w*:\d+\b')
HOST_PREFIXES = ('://', '@')
# A cite of decisions.md is a path:NN (LINE_ANCHOR) or a bare :NN that follows a path cite on the same line.
CITE = re.compile(LINE_ANCHOR.pattern + r'|(?<![\w.:/-]):\d+\b')


def line_anchor(body):
    """The first path:NN in a line that does not follow `://` or `@`, or None."""
    for match in LINE_ANCHOR.finditer(body):
        if not body.endswith(HOST_PREFIXES, 0, match.start()):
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


def blocker_cycle(graph, start):
    """The path [start, ..., start] of a blocker cycle through `start`, or None. `graph` maps a ticket
    number to the numbers that block it."""
    stack, seen = [(start, [start])], set()
    while stack:
        node, path = stack.pop()
        for blocker in graph.get(node, ()):
            if blocker == start:
                return path + [start]
            if blocker not in seen:
                seen.add(blocker)
                stack.append((blocker, path + [blocker]))
    return None


def where(lines, key):
    """The 1-based number of the first line of this key."""
    return ticket.find_lines(lines, key)[0] + 1


def status_errors(lines, parsed):
    """(line number, message) pairs for a missing or wrong `Status:` line."""
    if not ticket.find_lines(lines, 'Status'):
        return [(1, f'no Status: line ({STATUS_SHAPE})')]
    raw = ticket.value_of(lines, 'Status')
    if parsed.status not in STATUS_WORDS:
        return [(where(lines, 'Status'), f'Status: "{raw}" is not a status word ({", ".join(STATUS_WORDS)})')]
    if parsed.status == TICKET_STATUS_HUMAN and not HUMAN_STATUS.fullmatch(raw):
        return [(where(lines, 'Status'), f'Status: "{raw}" gives no reason ({STATUS_SHAPE})')]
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
    blockers = [match for match in ticket.BLOCKER_NUMBER.finditer(value)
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
        return [(where(lines, 'Blocked by'), f'Blocked by: is empty ({BLOCKED_SHAPE})')]
    problems = reason_problems(parsed.blocked_by) if need_reasons else []
    if problems:
        return [(where(lines, 'Blocked by'), f'Blocked by: {problem} ({BLOCKED_SHAPE})') for problem in problems]
    if parsed.blockers_unreadable:
        return [(where(lines, 'Blocked by'), f'Blocked by: "{parsed.blocked_by}" {ticket.BLOCKED_UNREADABLE} '
                                             f'({BLOCKED_SHAPE})')]
    return []


def key_errors(lines, keys):
    """(line number, message) pairs for each `(key, shape)` whose line is missing or empty."""
    errors = []
    for key, shape in keys:
        if not ticket.find_lines(lines, key):
            errors.append((1, f'no {key}: line ({shape})'))
        elif not ticket.value_of(lines, key).strip():
            errors.append((where(lines, key), f'{key}: is empty ({shape})'))
    return errors


def model_errors(lines, parsed):
    """(line number, message) pairs for a `Model:` line that is empty or names no implementer role. The line
    is optional: a ticket without it runs on `implement`."""
    if not ticket.find_lines(lines, 'Model'):
        return []
    errors = key_errors(lines, (('Model', MODEL_SHAPE),))
    if parsed.model.strip() and parsed.model not in ticket.IMPLEMENTER_ROLES:
        errors.append((where(lines, 'Model'), f'Model: "{parsed.model}" is not an implementer role ({MODEL_SHAPE})'))
    return errors


def ticket_errors(name, text, parsed, folder, graph, key_line=KEY_LINE_CORE):
    """Errors for one ticket file: the missing or wrong lines, a blocker with no good reason, an unresolved
    blocker, a line anchor. The key line is the `key_line` line.
    Fills `graph` with the resolved blockers of the ticket, keyed by its number."""
    lines = ticket.split_lines(text)
    errors = [f'{name}:{number}: {message}'
              for number, message in status_errors(lines, parsed) + blocked_errors(lines, parsed, need_reasons=True)]
    if parsed.has_blocked_line and not parsed.blockers_unreadable:
        number = TICKET_NUMBER.match(name.rsplit('/', 1)[-1]).group(1)
        graph[number] = []
        for blocker in parsed.blockers:
            if ticket.find_blocker(folder, blocker) is None:
                errors.append(f'{name}:{where(lines, "Blocked by")}: blocked by {blocker}: no ticket file '
                              f'{blocker}-*.md in tickets/ ({BLOCKED_SHAPE})')
            else:
                graph[number].append(blocker)
    errors += [f'{name}:{number}: {message}'
               for number, message in key_errors(lines, (('Covers', COVERS_SHAPE), ('Tests', TESTS_SHAPE),
                                                         (key_line, f'{key_line}: {KEY_VALUE_SHAPE}')))]
    errors += [f'{name}:{number}: {message}' for number, message in model_errors(lines, parsed)]
    skip = ticket.fenced(lines)
    copied = False   # the line above is a copied D or T line, or an indented Amended line under one
    for number, (body, _) in enumerate(lines, 1):
        fenced = number - 1 in skip
        amended = copied and body[:1].isspace() and ticket.AMENDED_LINE.match(body)
        copied = not fenced and bool(ticket.COPIED_HEAD.match(body) or amended)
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
    skip = ticket.fenced(lines)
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
    lines, parsed = ticket.split_lines(text), ticket.parse(text)
    problems = []
    if not ticket.draft_title(lines):
        problems.append('no "# <title>" heading')
    if ticket.find_lines(lines, 'Status') and parsed.status != TICKET_STATUS_READY:
        problems.append(f'Status: "{ticket.value_of(lines, "Status")}" must be {TICKET_STATUS_READY}')
    else:
        problems += [message for _, message in status_errors(lines, parsed)]
    problems += [message for _, message in blocked_errors(lines, parsed, empty_is_error=True)]
    if parsed.blockers:
        problems.append(f'Blocked by: "{parsed.blocked_by}" names a ticket; a light-path draft has Blocked by: none')
    problems += [message for _, message in key_errors(lines, (('Covers', COVERS_SHAPE), ('Tests', TESTS_SHAPE),
                                                             ('Repro', REPRO_SHAPE)))]
    problems += [message for _, message in model_errors(lines, parsed)]
    skip = ticket.fenced(lines)
    if not any(index not in skip and ticket.CHECKBOX.match(body) for index, (body, _) in enumerate(lines)):
        problems.append('no acceptance criterion: add a line like "- [ ] AC-1: <criterion>"')
    problems += hypotheses_errors(lines)
    problems += [f'{key}: is written by the CLI later; remove it from the draft'
                 for key in CLI_LINES if ticket.find_lines(lines, key)]
    return problems


REPRO_OPERATOR = re.compile(r'[;|<>]|&&')


def draft_warnings(text):
    """The warnings for a draft that passed draft_errors: a `Repro:` value with a shell operator is not one
    plain command, and the test writer runs it as written."""
    repro = ticket.value_of(ticket.split_lines(text), 'Repro') or ''
    if REPRO_OPERATOR.search(repro):
        return ['Repro: should be one plain command (no ; && || | > <), because the test writer runs it as written']
    return []


def tagged_acs(text, kinds):
    """The ids of the ACs of a stories text that carry one of the tags in `kinds`."""
    matches = (AC_LINE.match(line) for line in (text or '').splitlines())
    tags = ((match.group(1), re.fullmatch(ticket.AC_TAG, match.group(2))) for match in matches if match)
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
    """The warnings for a ticket's `Size:` line (`lines`: ticket.split_lines of the text; `light`: tagged_acs of the stories
    for `docs` and `look`): none for a `ready-for-human` ticket or one that covers at least one AC, all of them `docs` or `look`."""
    if parsed.status == TICKET_STATUS_HUMAN or (parsed.covers and light.issuperset(parsed.covers)):
        return []
    value = ticket.value_of(lines, 'Size')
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
    line (the `key_line` line), a Status: that is no status word, a blocker with no good reason, with no ticket file or in a cycle, a `path:NN`
    line anchor (fenced code blocks, copied `- D-n:` and `- T-n:` lines and the indented Amended lines under them are not checked), an AC that names a missing `reference/<file>` or `explore/<file>` path (named_reference_errors). A ticket over 5 KB, copied lines not counted, only warns; so does a ticket whose `Touches:` names
    `README.md` or the glossary file (`glossary_file`: the profile's file name, CONTEXT.md by default) with no `docs` AC in its `Covers:` (hub_warnings). A ticket's `Size:` line only warns (size_warnings): a number outside 100-400 with no reason, no line, or a line not in the SIZE_LINE shape."""
    folder = unit_folder(folder)
    tickets_dir = folder / 'tickets'
    loaded = [(f'tickets/{path.name}', *ticket.load(path, key_line))
              for path in sorted(tickets_dir.glob('*.md')) if TICKET_NUMBER.match(path.name)]
    errors, warnings, graph = [], [], {}
    stories_text = read_optional(folder / 'stories.md')
    if stories_text is None:
        errors.append('stories.md: the file is missing (a work unit keeps its stories in stories.md)')
    else:
        errors.extend(f'stories.md:{number}: {ac} is in no ticket\'s Covers: line ({COVERS_SHAPE})'
                      for ac, number in uncovered_acs(stories_text, (parsed for _, _, parsed in loaded)))
        errors.extend(named_reference_errors(named_references(stories_text)[0], folder))
    docs = tagged_acs(stories_text, {ticket.DOCS})
    light = tagged_acs(stories_text, {ticket.DOCS, ticket.LOOK})
    for name, text, parsed in loaded:
        errors.extend(ticket_errors(name, text, parsed, tickets_dir, graph, key_line))
        lines = ticket.split_lines(text)
        copied = {index for first, end in ticket.copied_blocks(lines) for index in range(first, end)}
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
            line = ticket.find_lines(ticket.split_lines(text), 'Blocked by')[0] + 1
            errors.append(f'{name}:{line}: blocker cycle {" -> ".join(path)} ({BLOCKED_SHAPE})')
    return errors, warnings


def plan_view(folder):
    """The lines of the build plan for a unit with no slice error, tickets of any status: `at the start:` (no
    blocker); one `after <blockers>:` line per set of blockers, fewer blockers first, then the lower numbers; one
    `waits for` line per pair that shares a seam helper (conduct.shared_helpers) with no direct or indirect blocker
    between the two, the one with the longer blocker chain waiting, on a tie the one with the shorter chain behind
    it (conduct.chain_lengths), then the higher number; then a `critical path:` line (the longest `Blocked by:` chain, a tie going to the lower numbers)."""
    from . import conduct   # inside the function: conduct imports frontier, which imports this module
    folder = unit_folder(folder)
    tickets = {}
    for path in sorted((folder / 'tickets').glob('*.md')):
        found = TICKET_NUMBER.match(path.name)
        if found:
            tickets[found.group(1)] = ticket.load(path)[1]
    if not tickets:
        return []
    ledger = conduct.ledger_owners(folder)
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
    behind = conduct.chain_lengths({number: found.blockers for number, found in tickets.items()})
    for one, two in combinations(sorted(tickets), 2):
        if one in before[two] or two in before[one]:
            continue
        shared = conduct.shared_helpers(tickets[one].touches, tickets[two].touches, ledger)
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
    merge.set_defaults(handler=run_pre_merge)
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
    push.set_defaults(handler=run_pre_push)
    check_stories = actions.add_parser(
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
    check_stories.add_argument('folder', help='the work-unit folder (holds stories.md)')
    check_stories.set_defaults(handler=run_stories)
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
    adr_folder = ports.adr_folder(paths.resolve_home(args.home, environ), unit_folder(args.folder))
    return print_check('stories', *stories(args.folder, adr_folder), args.folder)


def run_slice(args, environ):
    home = paths.resolve_home(args.home, environ)
    key_line = ports.key_line(home, unit_folder(args.folder))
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


def run_pre_merge(args, environ):
    path = ticket.resolve_reference(args.ticket)   # a `<unit folder>/NN` reference becomes its ticket file
    parsed = ticket.parse(ticket.read_text(path), slug=Path(path).stem)
    repo = gitrepo.repo_for(args.repo)
    head = gitrepo.require_commit(repo, args.head)
    onto = gitrepo.require_commit(repo, 'HEAD' if args.onto is None else args.onto)
    gitrepo.refresh_index(repo)
    problems, notes = pre_merge(repo, parsed, head, args.ticket, onto, args.onto, args.repo)
    if problems:
        for line in problems:
            print(line)
        return 1
    for line in notes:
        print(line)
    print(f'pre-merge check passed for {Path(path).name} at {gitrepo.short(head)}')
    return 0


def run_pre_push(args, environ):
    from . import mr   # inside the function: mr imports this module
    found = mr.locate(args.target)
    if found.unit:
        if not found.state.is_file():
            raise files.RecordError(f'{found.state}: no MR file; `mr reviewed` and `mr verified` write it')
        state = mr.read_state(found.state)
        gate_lines = [(label, mr.gate_sha(state, label)) for label in (mr.REVIEWED_LABEL, mr.VERIFIED_LABEL)]
    else:
        _, parsed = ticket.load(args.target)
        gate_lines = [(mr.REVIEWED_LABEL, parsed.reviewed), (mr.VERIFIED_LABEL, parsed.verified)]
    repo = gitrepo.repo_for(args.repo)
    head = gitrepo.require_commit(repo, 'HEAD')
    problems = pre_push(repo, gate_lines, head, args.target if found.unit else None, args.repo)
    if problems:
        for line in problems:
            print(line)
        return 1
    print(f'pre-push check passed for {Path(args.target).name} at {gitrepo.short(head)}')
    return 0


# ---------- references (read by stories and slice) ----------

REFERENCE_PATH = re.compile(r'(?:reference|explore)/\S*[^\s/]')   # a whole backticked span: a path that ends in a file name
REFERENCES_FILE = 'references.md'
REFERENCES_NONE = 'References: none'
ORIGIN_PREFIX = 'Origin: '
REFERENCE_PREFIX = 'Reference: '
REFERENCE_FILE_TEXT = re.compile(r'(\S+)(.*)')   # (the file, the rest of the line after it)
REFERENCE_VALUES = re.compile(r'; values: (\S+)')
REFERENCES_LINES = ('Origin: <source> · version <id> · saved <date> | Reference: reference/<file> — <what it shows> '
                    '| References: none | blank')


def reference_spans(line):
    """The backticked spans of a line that are a reference path (the whole span, ending in a file name)."""
    return [span for span in BACKTICKED.findall(line) if REFERENCE_PATH.fullmatch(span)]


def out_of_scope_lines(text):
    """`(line number, line)` for each `- ` line under the `## Out of scope` heading of a stories.md text that is
    no AC line, in file order (`stories_errors` and `named_references` both read them)."""
    in_scope_out = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith('#'):
            in_scope_out = line.strip().lower() == '## out of scope'
        if in_scope_out and line.startswith('- ') and not AC_LINE.match(line):
            yield number, line


def named_references(text):
    """(acs, owned) for a stories.md text: acs is `(line number, AC id, path)` for each reference path an AC line
    names in backticks, in file order; owned is the set of paths an Out of scope line with `— owner:` names."""
    acs, owned = [], set()
    for number, line in enumerate(text.splitlines(), 1):
        match = AC_LINE.match(line)
        if match:
            acs.extend((number, match.group(1), span) for span in reference_spans(line))
    for _, line in out_of_scope_lines(text):
        if OWNER_MARKER in line:
            owned.update(reference_spans(line))
    return acs, owned


def in_unit_folder(folder, name):
    """True when `name` is a file of the unit `folder`; a path with `..` or a root is none."""
    parts = relative_parts(name)
    return bool(parts) and folder.joinpath(*parts).is_file()


def named_reference_errors(acs, folder):
    """One error per `named_references` AC entry whose path is not a file of the unit `folder` (a path that
    leaves the folder is refused the same way)."""
    return [f'stories.md:{number}: {ac} names `{name}`, which is not a file in the unit folder '
            f'(a reference is `reference/<file>` or `explore/<file>`, relative to the unit folder)'
            for number, ac, name in acs if not in_unit_folder(folder, name)]


def origin_fields_ok(line):
    """True when an `Origin:` line holds three ` · ` parts: a source, `no version` or `version <id>`, `saved <date>`."""
    parts = line[len(ORIGIN_PREFIX):].split(' · ')
    if len(parts) != 3:
        return False
    source, version, saved = (part.strip() for part in parts)
    return bool(source) and (version == 'no version' or version.startswith('version ') and bool(version[8:].strip())) \
        and saved.startswith('saved ') and bool(saved[6:].strip())


def reference_text_ok(rest):
    """True when the part of a `Reference:` line after its file is ` — <text>`, with `; values: <path>` allowed after."""
    return rest.startswith(' — ') and bool(rest[3:].split('; values:')[0].strip())


def references_errors(text, folder, named):
    """Errors for the text of references.md: a line that is no `Origin:` line, `Reference:` line, `References: none` or
    blank; `References: none` with a `Reference:` line; a `Reference:` line above any `Origin:` line; an `Origin:`
    line with no `Reference:` line under it; a `Reference:` line with no file, whose file or `values:` file is not in
    the unit `folder`, or whose file is not in `named` (the paths an AC or an owned Out of scope line names).
    An `Origin:` line is `Origin: <source> · version <id> · saved <date>` (the middle part may be `no version`); a
    `Reference:` line is `Reference: <file> — <text>`, with an optional `; values: <path>` after the text; a line
    without these fields is a line of no known shape."""
    errors, origin_line, none_line, has_reference, seen_origin = [], None, None, False, False
    for number, line in enumerate(text.splitlines(), 1):
        where = f'{REFERENCES_FILE}:{number}'
        if not line.strip():
            continue
        if line.strip() == REFERENCES_NONE:
            none_line = number
        elif line.startswith(ORIGIN_PREFIX):
            if origin_line is not None:
                errors.append(f'{REFERENCES_FILE}:{origin_line}: an Origin: line has no Reference: line under it ({REFERENCES_LINES})')
            if not origin_fields_ok(line):
                errors.append(f'{where}: a line of no known shape ({REFERENCES_LINES})')
            origin_line, seen_origin = number, True
        elif line.startswith(REFERENCE_PREFIX):
            has_reference = True
            if not seen_origin:
                errors.append(f'{where}: a Reference: line is above any Origin: line ({REFERENCES_LINES})')
                continue
            origin_line = None
            after = line[len(REFERENCE_PREFIX):].strip()
            match = REFERENCE_FILE_TEXT.match(after)
            if match is None or after.startswith('—'):
                errors.append(f'{where}: a Reference: line has no file ({REFERENCES_LINES})')
                continue
            if not reference_text_ok(match.group(2)):
                errors.append(f'{where}: a line of no known shape ({REFERENCES_LINES})')
                continue
            name = match.group(1)
            if not in_unit_folder(folder, name):
                errors.append(f'{where}: {name} is not a file in the unit folder')
            elif name not in named:
                errors.append(f'{where}: {name} is named by no AC and by no Out of scope line with an owner')
            values = REFERENCE_VALUES.search(match.group(2))
            if values and not in_unit_folder(folder, values.group(1)):
                errors.append(f'{where}: {values.group(1)} (values:) is not a file in the unit folder')
        else:
            errors.append(f'{where}: a line of no known shape ({REFERENCES_LINES})')
    if origin_line is not None:
        errors.append(f'{REFERENCES_FILE}:{origin_line}: an Origin: line has no Reference: line under it ({REFERENCES_LINES})')
    if none_line is not None and has_reference:
        errors.append(f'{REFERENCES_FILE}:{none_line}: {REFERENCES_NONE} is in a file that has a Reference: line ({REFERENCES_LINES})')
    return errors
