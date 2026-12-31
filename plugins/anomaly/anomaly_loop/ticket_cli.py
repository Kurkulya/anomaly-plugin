"""ticket_cli: the commands of `anomaly ticket`.

  show        print the state lines; warn when `Blocked by:` is missing
  gate        exit 0 only when every blocker is `done` and the ticket is `ready-for-agent` (or `in-progress`);
              a startable ticket's copies are checked (exit 2 on a changed main line, ADR-0051)
  set-status  rewrite `Status:`; `in-progress` also writes `Metrics: started <t>`
  result      tick the ACs, write `Status: done`, `Result:` and `Metrics:`
  open        rewrite the `Open:` items of a done ticket's `Result:` line (a fix branch closed some)
  reviewed    add or replace `Reviewed: <sha>`        (additive line)
  verified    add or replace `Verified: <sha>`        (additive line)
  red         write `Red: <sha> · <test path>` (the first one, or a different sha, removes the earlier
              `Red-changed:` lines), or add `Red-changed: <reason>`  (additive lines)
  built       write `Built: <t>`, when the build of an in-progress ticket ended; the first time is kept
  proof       write `Proof: look <report path>` or `Proof: measure <command> = <value>`,
              replacing the line of that kind; on a ticket with no behaviour AC it stands in for `Red:`,
              and a look or measure AC needs its `Proof:` line on any ticket
  adhoc       write `.anomaly/adhoc/<date>-<slug>.md` under the main checkout from a task text or --from a checked draft
  amend       add one `Amended <date>: <text>` line per note, in order, at the end of a file, or --after an AC-n / D-n / T-n
              line of a ticket / stories.md / decisions.md; one refused note writes none

Handlers never read the clock: `args.now` and `args.today` come from the CLI; the git calls go through gitrepo.
"""
import argparse
import sys
from pathlib import Path

from . import check_slice, files, gitrepo, paths, ports, records
from .constants import NO_START_WARNING, TICKET_ADHOC_DIR
from .files import RecordError
from .ticket import (blocker_lines, draft_title, is_blocked, load, parse, read_text, resolve_reference,
                     startable_copy_check, state_lines, unfinished_blockers, wait_text, waits)
from .ticket_lines import BLOCKED_UNREADABLE, LOOK, MEASURE, PROOF_LINE_KINDS, split_lines, value_of
from .ticket_write import (adhoc_ticket, amend, check_sha, check_slug, checked_note, close, named_commit, not_a_commit,
                           record_built, record_proof, record_red, record_red_changed, record_sha, set_open,
                           set_status, slugify)


# ---------- the command line ----------

def register(commands, common):
    command = commands.add_parser('ticket', help='read and edit .anomaly tickets: the one writer of ticket lines')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')

    def action(name, handler, help_text, file_help='path of the ticket file'):
        parser = actions.add_parser(name, parents=[common], help=help_text)
        parser.add_argument('ticket', help=file_help)
        parser.set_defaults(handler=handler)
        return parser

    action('show', run_show, 'print the state lines; warn when Blocked by: is missing')
    action('gate', run_gate, 'exit 0 only when every blocker is done and the ticket is ready-for-agent or in-progress; else say why (exit 1); a startable ticket\'s copies are checked (exit 2 on a changed main line)')
    status = action('set-status', run_set_status, 'rewrite Status:; in-progress also writes Metrics: started')
    status.add_argument('status', help='one word, for example in-progress or done')
    action('built', run_built, "write Built: <time>, when an in-progress ticket's build ended; the first time is kept")
    result = action('result', run_result, 'tick the ACs, write Status: done, Result: and Metrics:')
    result.add_argument('--branch', required=True, help='the ticket branch that was merged')
    result.add_argument('--merge', help='merge commit: a commit id or any ref such as a branch '
                                        '(default: HEAD of --repo)')
    result.add_argument('--open', default='none', help='open items for the Result line (default: none)')
    result.add_argument('--ac', action='append', help='an AC to tick (repeatable; default: those on Covers:)')
    result.add_argument('--suites', type=records.count_option, help='full suite runs (left out of Metrics: when not passed)')
    result.add_argument('--type-checks', dest='type_checks', type=records.count_option,
                        help='type-checks (left out of Metrics: when not passed)')
    result.add_argument('--reviewer-passes', dest='reviewer_passes', type=records.count_option,
                        help='reviewer passes (left out of Metrics: when not passed)')
    result.add_argument('--high', type=records.count_option, help='High findings (left out of Metrics: when not passed)')
    result.add_argument('--fix-rounds', dest='fix_rounds', type=records.count_option,
                        help='fix rounds after review (left out of Metrics: when not passed)')
    result.add_argument('--changed-lines', dest='changed_lines', type=records.count_option,
                        help='lines added plus deleted by the merge (default: counted by git)')
    result.add_argument('--repo', help=gitrepo.REPO_HELP)
    opened = action('open', run_open, "rewrite the Open: items of a done ticket's Result: line")
    opened.add_argument('items', help='what is still open, one line, or none')
    for name, key in (('reviewed', 'Reviewed'), ('verified', 'Verified'), ('green', 'Green')):
        sha = action(name, run_sha, f'add or replace the {key}: line')
        sha.set_defaults(key=key)
        sha.add_argument('sha', help='the head that was checked (a commit of --repo; written in full)')
        sha.add_argument('--repo', help=gitrepo.REPO_HELP)
    red = action('red', run_red, 'write Red: <sha> · <test path>… (the first one, or a different sha, '
                                 'drops the earlier Red-changed: lines), or add Red-changed: <reason>')
    red.add_argument('sha', nargs='?', help='the red commit (a commit of --repo; written in full)')
    red.add_argument('paths', nargs='*', metavar='path', help='each acceptance test file of the red commit')
    red.add_argument('--repo', help=gitrepo.REPO_HELP)
    red.add_argument('--changed', help='the reason the test file changed after its red commit')
    proof = action('proof', run_proof, 'write Proof: look <report path> or '
                                       'Proof: measure <command> = <value>, replacing the line of that kind')
    proof.add_argument('kind', help=' or '.join(PROOF_LINE_KINDS))
    proof.add_argument('values', nargs='*', metavar='value',
                       help=f'{LOOK}: the ui_check report path; {MEASURE}: the command, then the value')
    proof.add_argument('--wave', nargs='?', const='', help=argparse.SUPPRESS)   # removed; kept so run_proof can say what to run
    amended = action('amend', run_amend, 'add one Amended <date>: <text> line per note at the end of the file, '
                                         'or below an AC-n / D-n / T-n line',
                     'path of the ticket, stories.md or decisions.md')
    amended.add_argument('text', nargs='+', help='a note, one line (checked for private content); several notes '
                                                 'write one line each, in order, and one refused note writes none')
    amended.add_argument('--after', metavar='ID', help='an AC-n of a ticket or stories.md, or a D-n or T-n of a ticket or decisions.md; '
                                                       'each line goes below it and below the Amended lines already under it')
    adhoc = actions.add_parser('adhoc', parents=[common],
                               help='write .anomaly/adhoc/<date>-<slug>.md under the main checkout from a task text '
                                    'or --from a checked draft')
    adhoc.add_argument('task', nargs='?', help='the task, in words (or give --from)')
    adhoc.add_argument('--from', dest='draft', metavar='DRAFT',
                       help='a checked light-path draft file, written unchanged (instead of the task text)')
    adhoc.add_argument('--slug', help='file name part (default: made from the task, or the draft title)')
    adhoc.add_argument('--repo', help=gitrepo.REPO_HELP)
    adhoc.set_defaults(handler=run_adhoc)


def edit(path, change):
    """Read the ticket, apply `change(text)` and save, then return the saved text; a `change` that returns None
    writes nothing. A refusal names the file."""
    path = resolve_reference(path)
    text = read_text(path)
    try:
        changed = change(text)
        if changed is not None:
            files.write_text(path, changed)
    except RecordError as error:
        raise RecordError(f'{path}: {error}') from None
    except gitrepo.GitError as error:
        raise gitrepo.GitError(f'{path}: {error}') from None
    return changed


def print_blocker_warnings(path, parsed):
    name = Path(path).name
    if not parsed.has_blocked_line:
        print(f'warning: no Blocked by: line in {name}; it is not known whether it is blocked')
    if parsed.blockers_unreadable:
        print(f'warning: Blocked by: "{parsed.blocked_by}" in {name} {BLOCKED_UNREADABLE}')


def run_show(args, environ):
    ticket = resolve_reference(args.ticket)
    text = read_text(ticket)   # a missing ticket is named before its folder is resolved
    key_line = ports.key_line(paths.resolve_home(args.home, environ), Path(ticket).parent)
    parsed = parse(text, slug=Path(ticket).stem, key_line=key_line)
    for line in state_lines(text, key_line):
        print(line)
    print_blocker_warnings(ticket, parsed)
    return 0


def run_gate(args, environ):
    ticket = resolve_reference(args.ticket)
    text = read_text(ticket)
    parsed = parse(text, slug=Path(ticket).stem)
    print_blocker_warnings(ticket, parsed)
    unfinished = unfinished_blockers(Path(ticket).parent, parsed)
    for line in blocker_lines(ticket, unfinished):
        print(line)
    if waits(parsed):
        print(wait_text(parsed))
        return 1
    if is_blocked(parsed, unfinished):
        return 1
    lines, code = startable_copy_check(ticket, parsed, text)
    for line in lines:
        print(line)
    return code


def run_set_status(args, environ):
    edit(args.ticket, lambda text: set_status(text, args.status, args.now))
    return 0


def commit_in_repo(option, sha):
    """The full id of the commit `sha` names in the repository of a `--repo` option; the format is
    checked first, so a name such as `HEAD` or `-x` never reaches git."""
    check_sha(sha)
    repo = gitrepo.repo_for(option)
    found = named_commit(repo, sha)
    if found is None:
        raise gitrepo.GitError(not_a_commit(sha))
    return found


def run_sha(args, environ):
    edit(args.ticket, lambda text: record_sha(text, args.key, commit_in_repo(args.repo, args.sha)))
    return 0


def run_red(args, environ):
    if args.changed is not None:
        if args.sha or args.paths:
            raise RecordError('give either <sha> <path>… or --changed <reason>, not both')
        edit(args.ticket, lambda text: record_red_changed(text, args.changed))
    elif args.sha and args.paths:
        edit(args.ticket, lambda text: record_red(text, commit_in_repo(args.repo, args.sha), *args.paths))
    else:
        raise RecordError('give <sha> <path>…, or --changed <reason>')
    return 0


def run_built(args, environ):
    if edit(args.ticket, lambda text: record_built(text, args.now)) is None:
        first = value_of(split_lines(read_text(resolve_reference(args.ticket))), 'Built')
        print(f'Built: {first} is kept; nothing is written')
    return 0


def run_proof(args, environ):
    if args.wave is not None:
        raise RecordError(f'--wave is removed; run the UI check, then `ticket proof <ticket> {LOOK} <report path>`')
    edit(args.ticket, lambda text: record_proof(text, args.kind, args.values))
    return 0


def run_result(args, environ):
    repo = gitrepo.repo_for(args.repo)
    merge = gitrepo.require_commit(repo, args.merge or 'HEAD')
    lines_changed = gitrepo.changed_line_count(repo, gitrepo.merge_range(merge)) if args.changed_lines is None \
        else args.changed_lines
    counts = dict(suites=args.suites, type_checks=args.type_checks, reviewer_passes=args.reviewer_passes,
                  high=args.high, fix_rounds=args.fix_rounds, changed_lines=lines_changed)
    has_start = bool(load(args.ticket)[1].started)
    edit(args.ticket, lambda text: close(text, args.branch, merge, args.open, args.now, counts, args.ac or ()))
    if not has_start:
        print(NO_START_WARNING)
    return 0


def run_open(args, environ):
    edit(args.ticket, lambda text: set_open(text, args.items))
    return 0


def draft_ticket(path, slug, today):
    """(file name, text, warnings) of an adhoc ticket from a draft file; a refusal names every problem."""
    text = read_text(path, 'draft')
    problems = check_slice.draft_errors(text)
    if problems:
        raise RecordError(f'{path}: the draft is refused: ' + '; '.join(problems))
    check_slug(slug)
    name = f'{today.isoformat()}-{slug or slugify(draft_title(split_lines(text)))}.md'
    return name, text, check_slice.draft_warnings(text)


def run_amend(args, environ):
    def change(text):
        if len(args.text) > 1:   # name the refused note's place; a one-note message stays as it is
            for number, note in enumerate(args.text, 1):
                try:
                    checked_note(note)
                except RecordError as error:
                    raise RecordError(f'note {number}: {error}') from None
        for note in args.text:   # each in memory, below the one before; a refused note raises before edit's one write
            text = amend(text, args.today, note, args.after)
        return text
    edit(args.ticket, change)
    return 0


def run_adhoc(args, environ):
    if args.draft is not None and args.task is not None:
        raise RecordError('--from and the task text are exclusive: give one')
    if args.draft is None and args.task is None:
        raise RecordError('give the task text, or --from <draft file>')
    name, text, warnings = draft_ticket(args.draft, args.slug, args.today) if args.draft is not None \
        else (*adhoc_ticket(args.task, args.slug, args.today), [])
    # a folder named with --repo may be outside git; the working folder must be in a repository
    path = gitrepo.shared_root(gitrepo.repo_for(args.repo, outside_git=bool(args.repo))) / TICKET_ADHOC_DIR / name
    if path.exists():
        raise RecordError(f'{path} already exists')
    files.write_text(path, text)
    for warning in warnings:
        print(f'warning: {warning}', file=sys.stderr)
    print(path)
    return 0
