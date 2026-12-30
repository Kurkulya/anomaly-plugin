"""mr: the helpers of the `ship` skill.

`mr body` writes the MR body file: see mr_body. The other commands:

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
`put` runs `mr_body.check_privacy` on the title and body of the file first.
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

`reviewed` and `verified` write their line of the MR file (mr_state) and refuse an ad-hoc ticket, which keeps its
own. `verified` refuses, writing nothing, while a ticket of the unit has an open `Proof: look wave <n>` line, and
names each such ticket.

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
from pathlib import Path

from . import (constants, denied, files, frontier, gitrepo, held, mr_body, mr_state, paths, ports, privacy, records,
               ticket, ticket_lines, ticket_write, units)
from .files import RecordError

ADAPTERS = {name: import_module(f'.{name}', __package__) for name in constants.MR_ADAPTERS}   # the module of each adapter
# (glab.py, gh.py): each has HOST, ERROR and create_mr, update_mr, ready_mr, view_mr
ADAPTER_ERRORS = tuple(module.ERROR for module in ADAPTERS.values())
MR_NUMBER = re.compile(r'.*/(\d+)/?')    # the end of a link: .../pull/7 or .../-/merge_requests/7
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
    body.set_defaults(handler=mr_body.run_body)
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
    for label, handler in ((mr_state.REVIEWED_LABEL, run_reviewed), (mr_state.VERIFIED_LABEL, run_verified)):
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


# ---------- put, ready, show, reviewed and verified ----------

def read_title_and_body(path, target):
    """(title, body) of an MR body file: the title from the first `Title:` line, the body from the lines after the
    blank line that follows it."""
    if not path.is_file():
        raise RecordError(f'{path}: no MR body file; run `mr body {target}` first')
    lines = files.read_input(path).splitlines()
    title = mr_body.TITLE_LINE.fullmatch(lines[0]) if lines else None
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
    branch = mr_state.current_branch(repo)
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
    found = mr_state.locate(args.target)
    repo = gitrepo.repo_for(args.repo)
    resolution = ports.resolve(home, repo)
    name, project = tool_and_project(repo, resolution)
    title, body = read_title_and_body(found.body, args.target)
    mr_body.check_privacy('mr put', title, body)
    if project is None:
        print_only(title, body, no_mr_reason(name))
        return 0
    require_confirmed(args, resolution, 'put')
    tool = ADAPTERS[name]
    state = mr_state.read_state(found.state)
    if mr_state.MR_LABEL in state:
        number = mr_number(state[mr_state.MR_LABEL], found.state)
        draft = check_same_mr(tool, project, number, state[mr_state.MR_LABEL], repo, environ)
        ports.call_tool(ADAPTER_ERRORS, tool.update_mr, project, number, title, body, draft, environ=environ)
    else:
        branch = mr_state.current_branch(repo)
        if not branch:
            raise RecordError('the head is detached: check out the branch of the work to open its MR')
        state[mr_state.MR_LABEL] = ports.call_tool(ADAPTER_ERRORS, tool.create_mr, project, title, body, branch,
                                                   resolution.layer.base.value, environ=environ)
        mr_state.write_state(found.state, state)
    print(state[mr_state.MR_LABEL])
    return 0


def mr_link(state, found, target):
    """The link of the `MR:` line in `state` (mr_state.read_state of found.state); no such line is an error that says
    to run `mr put` first."""
    link = state.get(mr_state.MR_LABEL)
    if link is None:
        raise RecordError(f'{found.state}: no MR line; run `mr put {target}` first')
    return link


def existing_mr(args, environ):
    """(adapter module, project, number, link, repo, mr_state.Target) of the MR in the MR file, for `ready` and
    `show`."""
    home = paths.resolve_home(args.home, environ)
    found = mr_state.locate(args.target)
    repo = gitrepo.repo_for(args.repo)
    name, project = tool_and_project(repo, ports.resolve(home, repo))
    if name is None:
        raise RecordError('the mr port is on its core default: there is no MR tool to call '
                          '(set mr_tool in the profile or in the repo override file, not to `none`)')
    link = mr_link(mr_state.read_state(found.state), found, args.target)
    if project is None:
        raise RecordError('the repository has no origin remote: there is no MR to call')
    return ADAPTERS[name], project, mr_number(link, found.state), link, repo, found


def run_ready(args, environ):
    found = mr_state.locate(args.target)
    if found.unit:
        unanswered = held.unanswered_numbers(mr_body.read_held(args.target, 'mr ready'))
        if unanswered:
            raise RecordError(f'mr ready: {held.HELD_FILE} holds {len(unanswered)} held line(s) with no answer, the '
                              f'first is line {unanswered[0]}; end each with held close before the MR is ready')
    repo = gitrepo.repo_for(args.repo)
    resolution = ports.resolve(paths.resolve_home(args.home, environ), repo)
    name, project = tool_and_project(repo, resolution)
    if project is None and found.unit:   # no MR to mark ready: the line alone records ship's ready step (D-56)
        branch = mr_state.current_branch(repo)
        if not branch:
            raise RecordError('the head is detached: check out the integration branch to write its Ready line')
        if branch == resolution.layer.base.value:
            raise RecordError(f'the current branch is the base branch {branch}: check out the integration branch '
                              'to write its Ready line')
        state = mr_state.read_state(found.state)
        state[mr_state.READY_LABEL] = f'{gitrepo.require_commit(repo, "HEAD")} {branch}'
        mr_state.write_state(found.state, state)
        print(f'{mr_state.READY_LABEL}: {state[mr_state.READY_LABEL]} (no MR to mark ready: {no_mr_reason(name)})')
        return 0
    tool, project, number, link, repo, found = existing_mr(args, environ)
    require_confirmed(args, resolution, 'ready')
    check_same_mr(tool, project, number, link, repo, environ)   # the current branch is the MR's source branch
    ready = f'{gitrepo.require_commit(repo, "HEAD")} {mr_state.current_branch(repo)}' if found.unit else None
    ports.call_tool(ADAPTER_ERRORS, tool.ready_mr, project, number, environ=environ)
    if ready is not None:   # an ad-hoc ticket's MR file holds only the MR line
        state = mr_state.read_state(found.state)
        state[mr_state.READY_LABEL] = ready
        mr_state.write_state(found.state, state)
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
            if folder.is_dir() and not units.is_adhoc(folder.resolve()) and mr_state.has_ready_line(folder)]


def cleanup_one(args, environ, repo, target):
    """(exit code, line) of `mr cleanup` for one target. The guard is the MR state `merged` and the MR source branch
    being the branch of the `Ready:` line (the view of the MR tool), never `git branch -d`, which also deletes an
    unmerged branch while its remote-tracking ref exists."""
    found = mr_state.locate(target)
    name = Path(target).resolve().name
    lines = mr_state.read_state(found.state)
    ready = mr_state.ready_of(lines)
    if ready is None:
        return 0, f'{name}: no {mr_state.READY_LABEL} line in {found.state}; nothing deleted'
    branch = ready[1]
    if gitrepo.resolve_commit(repo, f'refs/heads/{branch}') is None:
        return 0, f'{name}: no local branch {branch}; nothing deleted'
    tool_name, project = tool_and_project(repo, ports.resolve(paths.resolve_home(args.home, environ), repo))
    if project is None:
        return 0, f'{name}: {no_mr_reason(tool_name)}; nothing deleted'
    if mr_state.MR_LABEL not in lines:
        return 0, f'{name}: no MR line in {found.state}; nothing deleted'
    number = mr_number(lines[mr_state.MR_LABEL], found.state)
    _, state, _, source, _ = ports.call_tool(ADAPTER_ERRORS, ADAPTERS[tool_name].view_mr, project, number,
                                             environ=environ)
    if state != 'merged':
        return 0, f'{name}: the MR is {state}; nothing deleted'
    if source != branch:
        return 0, f'{name}: the MR source is {source}, not {branch}; nothing deleted'
    # first: `conduct next` reads it as done once the branch is gone
    lines[mr_state.MERGED_LABEL] = f'{ready[0]} {branch}'
    mr_state.write_state(found.state, lines)
    failed = gitrepo.remove_stale_worktree(repo, branch)   # then: a worktree whose folder is gone holds its branch
    swept = ''
    if failed and mr_state.READ_ONLY in failed:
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
    found = mr_state.locate(args.target)
    if not found.unit:
        raise RecordError(f'{args.target}: mr {label.lower()} is for a work-unit folder; an ad-hoc ticket keeps its '
                          f'own line: run `ticket {label.lower()} <ticket> <sha>`')
    if label == mr_state.VERIFIED_LABEL and (waiting := open_wave_proofs(Path(args.target))):
        raise RecordError(f'mr verified: an open `Proof: {ticket_lines.LOOK} {ticket_lines.PROOF_WAVE} <n>` line in '
                          f'{", ".join(waiting)}; run that ticket’s UI check and record its report path first '
                          f'(`ticket proof <ticket> {ticket_lines.LOOK} <report path>`)')
    sha = gitrepo.require_commit(gitrepo.repo_for(args.repo), args.ref)
    state = mr_state.read_state(found.state)
    state[label] = sha
    mr_state.write_state(found.state, state)
    print(f'{label}: {sha}')
    return 0


def run_reviewed(args, environ):
    return write_gate(args, mr_state.REVIEWED_LABEL)


def run_verified(args, environ):
    return write_gate(args, mr_state.VERIFIED_LABEL)


# ---------- finish ----------

def run_finish(args, environ):
    lines = []
    for option, item in args.items or []:   # every item is checked before anything is written
        item = records.require_one_line(f'mr finish: {option}', item)
        privacy.check_text('mr finish', option, item)
        if option == '--open' and not mr_body.FINISH_ANSWER.search(item):
            raise RecordError(f'mr finish: --open {item} is refused; the item must hold " — accepted: " or " — later: " '
                              'followed by the answer')
        lines.append((option, item))
    if not lines:
        raise RecordError('mr finish: give at least one --open or --breaking item')
    if not mr_state.locate(args.target).unit:
        raise RecordError(f'{args.target}: mr finish is for a work-unit folder; an ad-hoc ticket has no finish file')
    path = Path(args.target) / mr_body.FINISH_FILE
    files.check_single_link(path, 'mr finish')
    present = ticket_lines.split_lines(files.read_input(path, keep_bom=True)) if path.is_file() else []
    ending = ticket_lines.line_ending(present)
    written = {(option, found) for option, label in mr_body.FINISH_LABELS.items()
               for found in ticket_lines.values_of(present, label)}
    new = [f'{mr_body.FINISH_LABELS[option]}: {item}' for option, item in dict.fromkeys(lines)
           if (option, item) not in written]
    if new:
        separator = ending if present and not present[-1][1] else ''
        files.append_single_link(path, separator + ''.join(line + ending for line in new), 'mr finish')
    print(path)
    return 0
