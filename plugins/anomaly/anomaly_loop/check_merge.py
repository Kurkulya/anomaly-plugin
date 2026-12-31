"""check_merge: the checks before a merge and a push, behind `check pre-merge` and `check pre-push` (`check`
registers both commands).

  pre-merge   exit 0 only when `Reviewed:` and one of `Green:` or `Verified:` name the head being merged
              (`Reviewed:` may be older when only clean merges of the integration branch came after it), the
              acceptance test is unchanged since its red commit (or the ticket notes why, or it has no
              behaviour AC), and the ticket has its `Proof:` lines
  pre-push    exit 0 only when `Reviewed:` and `Verified:` both name the current head: in the mr.md of a
              work-unit folder, or in an ad-hoc ticket; each stale or missing line is one line, exit 1

The paragraphs below are about pre-merge only. Each failed invariant is one line on stdout, named
by its ticket line (`Reviewed:`, `Green:`, `Verified:`, `Red:`, `Test:`, `Proof:`), and the exit code is 1, as for
`ticket gate`; an error (a missing ticket, a `--head` or `--onto` that is not a commit) is one `anomaly:`
line and exit 2. Only the index's file stats and the objects of a repeated merge are written:
`git update-index --refresh` runs first, so a file dirty by its stat only (for example a line-ending
change) cannot make the merge that follows refuse. A passing check prints a `note:` line for a test
file excused by `Red-changed:`, then one `passed` line. The ticket lines are read with
ticket.read_text and ticket.parse; every commit id in them is normalised with git before it is
compared, so a short id equals the full one. The test file is read from git at the `Red:` commit and
at the head, or at the `Reviewed:` commit when an older review is kept.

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
import shlex
from pathlib import Path

from . import files, gitrepo, mr_state, ticket, ticket_lines, ticket_write
from .constants import TICKET_FIELD_SEPARATOR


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
    found = ticket_write.named_commit(repo, value)
    if found is None:
        return f'{key}: {ticket_write.not_a_commit(value)}{fix_suffix(fix)}'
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
        if parsed.ac_kinds and ticket_lines.BEHAVIOUR not in parsed.ac_kinds:
            return None, None
        return ('Red: no Red: line; the acceptance test cannot be checked '
                '(record the red commit with ticket red)'), None
    sha, paths = parsed.red
    if not paths:
        return f'Red: the line is not "<sha>{TICKET_FIELD_SEPARATOR}<test path>"', None
    red = ticket_write.named_commit(repo, sha)
    if red is None:
        return f'Red: {ticket_write.not_a_commit(sha)}', None
    results = [test_file_result(repo, red, path.strip().replace('\\', '/'), commit, parsed.red_changed, reasons, target,
                                repo_arg, where)
               for path in paths.split(TICKET_FIELD_SEPARATOR)]
    problems = [problem for problem, _ in results if problem]
    notes = [note for _, note in results if note]
    return (problems[0], None) if problems else (None, notes[0] if notes else None)


def proof_problem(parsed):
    """The problem of a ticket, with or without a `Red:` or `Red-changed:` line: no `Proof:` line for a look or measure
    kind its ACs use (`Proof: look wave <n>` counts as look), else None. A docs AC needs no line."""
    missing = [kind for kind in ticket_lines.PROOF_LINE_KINDS
               if kind in parsed.ac_kinds and kind not in parsed.proof_kinds]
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
    reviewed = parsed.reviewed and ticket_write.named_commit(repo, parsed.reviewed)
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
    found = mr_state.locate(args.target)
    if found.unit:
        if not found.state.is_file():
            raise files.RecordError(f'{found.state}: no MR file; `mr reviewed` and `mr verified` write it')
        state = mr_state.read_state(found.state)
        gate_lines = [(label, mr_state.gate_sha(state, label))
                      for label in (mr_state.REVIEWED_LABEL, mr_state.VERIFIED_LABEL)]
    else:
        _, parsed = ticket.load(args.target)
        gate_lines = [(mr_state.REVIEWED_LABEL, parsed.reviewed), (mr_state.VERIFIED_LABEL, parsed.verified)]
    repo = gitrepo.repo_for(args.repo)
    head = gitrepo.require_commit(repo, 'HEAD')
    problems = pre_push(repo, gate_lines, head, args.target if found.unit else None, args.repo)
    if problems:
        for line in problems:
            print(line)
        return 1
    print(f'pre-push check passed for {Path(args.target).name} at {gitrepo.short(head)}')
    return 0
