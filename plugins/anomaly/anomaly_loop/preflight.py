"""preflight: the fence card, learned by write probes, tool versions and deny rules (T-2, T-3, D-35).

  preflight [--repo FOLDER]   print one line per result, never saved to a file:
                                writable: <home|project|temp|worktrees> — yes|no
                                tool: <name> <version> | tool: <name> — not found|denied
                                denied: <command> (rule <rule>)
                                not checked: <source>

Each probe file is removed (one `probe left behind: <kind> <file name> — delete it` line when that fails); a `.git/worktrees` folder the probe had to make is removed too. The tools are `git`,
`python3` and the first word of the `mr` and `ci` port values (a port on its core default names no tool). The resolved
`verify`, `e2e`, `install`, `codegen` and `wide_tests` lines are each compared whole as text (a compound line is not split) with the deny rules of `scans.settings_files`
(the console cache included); a source that is missing or not a JSON object is `not checked`. The repo's
own commands are never run. In no git repository the project probe uses the folder itself (`--repo`, else the
current one), and the worktrees probe and the repo-command deny check print `not checked: worktrees` and
`not checked: repo commands`. On native Windows the sandbox does not run: it prints `sandbox: none` and no card.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from . import gitrepo, paths, ports, scans, scratch

DASH = '—'
VERSION_TIMEOUT = 10   # seconds a `--version` run may take before the tool is called denied
FIXED_TOOLS = ('git', 'python3')
TOOL_PORTS = ('mr', 'ci')
DENY_COMMANDS = ('verify', 'e2e', 'install', 'codegen', 'wide_tests')


def register(commands, common):
    command = commands.add_parser('preflight', parents=[common],
                                  help='print the fence card: write probes, tool versions and deny rules, saving no file')
    command.add_argument('--repo', help=gitrepo.REPO_HELP)
    command.set_defaults(handler=run_preflight)


def writable(folder, kind='folder', strict=False):
    """True when a file can be made in `folder` and removed again; a folder that does not exist is probed as its
    nearest existing parent. A probe file that cannot be removed is named in one line (its `kind` of folder and file
    name) so the person can delete it; the result stays False. An OSError of making the probe file is the answer
    False, or with `strict` it is raised again, so the caller sees its errno."""
    folder = Path(folder)
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    try:
        handle, name = tempfile.mkstemp(prefix='anomaly-probe-', dir=folder)
    except OSError:
        if strict:
            raise
        return False
    os.close(handle)
    try:
        os.unlink(name)
    except OSError:
        print(f'probe left behind: {kind} {Path(name).name} {DASH} delete it')
        return False
    return True


def worktrees_writable(repo):
    """True when a file can be made in the shared `.git/worktrees` folder; a folder made for the probe is removed."""
    folder = gitrepo.common_dir(repo) / 'worktrees'
    made = not folder.exists()
    try:
        folder.mkdir(exist_ok=True)
    except OSError:
        return False
    try:
        return writable(folder, 'worktrees')
    finally:
        if made:
            try:
                folder.rmdir()
            except OSError:
                print(f'probe left behind: worktrees .git/{folder.name} {DASH} delete it')


def tool_names(resolution):
    names = list(FIXED_TOOLS)
    for name in TOOL_PORTS:
        found = ports.port(resolution, name)
        words = found.value.split() if not found.is_default and not ports.is_none(found.value) else []
        if words and words[0] not in names:
            names.append(words[0])
    return names


def tool_line(name):
    try:
        done = subprocess.run([name, '--version'], capture_output=True, text=True, encoding='utf-8', errors='replace',
                              stdin=subprocess.DEVNULL, timeout=VERSION_TIMEOUT)
    except FileNotFoundError:
        return f'tool: {name} {DASH} not found'
    except (OSError, subprocess.TimeoutExpired):
        return f'tool: {name} {DASH} denied'
    lines = (done.stdout + done.stderr).strip().splitlines()
    if done.returncode != 0 or not lines:
        return f'tool: {name} {DASH} denied'
    return f'tool: {name} {lines[0].strip()}'


def command_lines(resolution):
    """The resolved lines of the repo commands in DENY_COMMANDS; an unresolved command has nothing to compare."""
    return [value for value in (ports.command(resolution, name).value for name in DENY_COMMANDS) if value]


def deny_lines(commands, rules):
    """One `denied:` line per command and deny rule that match as text (scans.deny_regex); nothing is run. Each whole
    command line is compared: a compound line (`a && b`) is not split."""
    lines = []
    for command in commands:
        for rule in scans.denying_rules(command, rules):
            lines.append(f'denied: {command} (rule {rule})')
    return lines


def card_line(name, ok):
    return f'writable: {name} {DASH} {"yes" if ok else "no"}'


def run_preflight(args, environ):
    if sys.platform == 'win32':
        print('sandbox: none')
        return 0
    home = paths.resolve_home(args.home, environ)
    repo = gitrepo.repo_for(args.repo, outside_git=True)
    in_git = gitrepo.find_repo(repo) is not None
    resolution = ports.checked(ports.resolve(home, repo))
    temp = scratch.scratch_folder(environ).parent
    for name, folder in (('home', home), ('project', repo), ('temp', temp)):
        print(card_line(name, writable(folder, name)))
    print(card_line('worktrees', worktrees_writable(repo)) if in_git else 'not checked: worktrees')
    for name in tool_names(resolution):
        print(tool_line(name))
    sources = scans.settings_files(environ, sys.platform, Path.home())
    if in_git:
        for line in deny_lines(command_lines(resolution), scans.deny_rules(sources)):
            print(line)
    else:
        print('not checked: repo commands')
    for source in sources:
        if not scans.is_readable(source):
            print(f'not checked: {source}')
    return 0
