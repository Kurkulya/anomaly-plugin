"""preflight: the fence card, learned by write probes and tool versions (T-2, T-3).

  preflight [--repo FOLDER]   print one line per result, never saved to a file:
                                writable: <home|project|temp|worktrees> — yes|no
                                tool: <name> <version> | tool: <name> — not found|denied

Each probe file is removed; a `.git/worktrees` folder the probe had to make is removed too. The tools are `git`,
`python3` and the first word of the `mr` and `ci` port values (a port on its core default names no tool). The repo's
own commands are never run. On native Windows the sandbox does not run: it prints `sandbox: none` and no card.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from . import gitrepo, paths, ports, scratch

DASH = '—'
FIXED_TOOLS = ('git', 'python3')
TOOL_PORTS = ('mr', 'ci')


def register(commands, common):
    command = commands.add_parser('preflight', parents=[common],
                                  help='print the fence card: write probes and tool versions, saving no file')
    command.add_argument('--repo', help=gitrepo.REPO_HELP)
    command.set_defaults(handler=run_preflight)


def writable(folder):
    """True when a file can be made in `folder` and removed again."""
    try:
        handle, name = tempfile.mkstemp(prefix='anomaly-probe-', dir=folder)
    except OSError:
        return False
    os.close(handle)
    try:
        os.unlink(name)
    except OSError:
        return False
    return True


def worktrees_writable(repo):
    """True when a file can be made in the shared `.git/worktrees` folder; a folder made for the probe is removed."""
    common = gitrepo.run(repo, 'rev-parse', '--path-format=absolute', '--git-common-dir').stdout.strip()
    folder = Path(common) / 'worktrees'
    made = not folder.exists()
    try:
        folder.mkdir(exist_ok=True)
    except OSError:
        return False
    try:
        return writable(folder)
    finally:
        if made:
            try:
                folder.rmdir()
            except OSError:
                pass


def tool_names(resolution):
    names = list(FIXED_TOOLS)
    for name in TOOL_PORTS:
        found = ports.port(resolution, name)
        words = found.value.split() if not found.is_default else []
        if words and words[0] not in names:
            names.append(words[0])
    return names


def tool_line(name):
    try:
        done = subprocess.run([name, '--version'], capture_output=True, text=True, encoding='utf-8', errors='replace')
    except FileNotFoundError:
        return f'tool: {name} {DASH} not found'
    except PermissionError:
        return f'tool: {name} {DASH} denied'
    except OSError:
        return f'tool: {name} {DASH} not found'
    lines = (done.stdout + done.stderr).strip().splitlines()
    return f'tool: {name} {lines[0].strip()}' if lines else f'tool: {name}'


def card_line(name, ok):
    return f'writable: {name} {DASH} {"yes" if ok else "no"}'


def run_preflight(args, environ):
    if sys.platform == 'win32':
        print('sandbox: none')
        return 0
    home = paths.resolve_home(args.home, environ)
    repo = gitrepo.repo_for(args.repo)
    resolution = ports.checked(ports.resolve(home, repo))
    temp = scratch.scratch_folder(environ).parent
    for name, folder in (('home', home), ('project', repo), ('temp', temp)):
        print(card_line(name, writable(folder)))
    print(card_line('worktrees', worktrees_writable(repo)))
    for name in tool_names(resolution):
        print(tool_line(name))
    return 0
