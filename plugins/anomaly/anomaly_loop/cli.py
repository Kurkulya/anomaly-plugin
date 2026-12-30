"""Command-line front of the anomaly plugin: a thin dispatcher over the subcommand registry.

  python scripts/anomaly.py <command> [--home DIR] [--data DIR] ...

Each area module that offers a subcommand exposes `register(commands, common)` and is named
in COMMAND_MODULES beside each top-level name it registers (COMMANDS derives from it); it adds its parser (with `parents=[common]`) and sets `handler`. A handler is `handler(args, environ) -> int`:
0 for success, or 1 for a negative result that is not an error (`ticket gate` with an open or unreadable
blocker, `check pre-merge` with a failed rule, `frontier` with no startable or running ticket and one blocked, `ci` with a red job, `roadmap check` with a problem, `pkg-facts` with a failed fetch or no adapter, `terms-grep` with a page it cannot read); `ci` also returns its own 3 (still running), 4 (the CI tool never answered:
it prints one `anomaly:` line itself), 5 (no pipeline yet: a plain message, not an error)
and 6 (the CI tool is denied: it prints one `anomaly:` line itself), documented in its help. `mr put`, `ready` and `show` return 6 too, when `glab` is blocked and they print the terminal line (mr.handed_over). A bundle (`build`, `review`) exits with the code of the step it stopped at. 2 is only the error below, with one `anomaly:` line;
errors raise UsageError, paths.PathError, records.RecordError, gitrepo.GitError, glab.CiError or OSError and are printed as
`anomaly: <message>` with exit 2, except that a command wrapped by denied.routed answers an OSError of errno 1, 13 or 30 with the terminal line and exit 0, and a calm command (denied.saved_later, ADR-0076) with a `saved later:` line and exit 0 (neither on native Windows, where it keeps `anomaly:` and exit 2); `progress` turns its read and git errors into JSON warnings with exit 0
(ADR-0025), except that a `work-units.jsonl` or `metrics.jsonl` that cannot be opened reads as missing, with no
warning. A usage error (an unknown command, a missing or bad option) is
printed the same way: Parser replaces argparse's usage block and its own exit.
Handlers never read the clock: `args.now` (aware datetime) and `args.today` (its date) are
set here, and tests pass `now`. A command's `quiet` option also hides the `home:` placeholder notice that main prints before the handler,
and `home_notice_in_report` moves it into the command's own report.
"""
import argparse
import os
import sys
from datetime import datetime
from importlib import import_module

from . import gitrepo, glab, paths, records

# Top-level command name -> the module that registers it, in help order: a call imports only that module;
# `--help` and an unknown name import every module. tests/test_cli.py checks it against the modules.
COMMAND_MODULES = {
    'measure': 'metrics',
    'backfill': 'backfill',
    'observe': 'observe',
    'digest': 'digest',
    'assess': 'assess',
    'nudge': 'nudge',
    'session-name': 'nudge',
    'subagent-note': 'nudge',
    'calibrate': 'calibrate',
    'ticket': 'ticket_cli',
    'ports': 'ports_cli',
    'host': 'host_cmd',
    'profile': 'profile_set',
    'bench': 'bench',
    'check': 'check',
    'seams': 'seams',
    'ci': 'ci',
    'risk': 'risk',
    'lens': 'lens',
    'worklog': 'worklog',
    'log': 'log',
    'frontier': 'frontier',
    'conduct': 'conduct',
    'progress': 'progress',
    'mr': 'mr',
    'held': 'held',
    'finding': 'finding',
    'docs': 'docscan',
    'pkg-facts': 'pkg_facts',
    'terms-grep': 'terms_grep',
    'build': 'bundle',
    'review': 'bundle',
    'scratch': 'scratch',
    'preflight': 'preflight',
    'doctor': 'upgrade',
    'raised': 'raised_cli',
    'roadmap': 'roadmap',
    'trace': 'unit_trace',
}
COMMANDS = tuple(dict.fromkeys(COMMAND_MODULES.values()))   # subcommand modules, by name, in help order


class UsageError(Exception):
    """A command line that does not parse; main prints it like any other error."""


HANDLED_ERRORS = (UsageError, paths.PathError, records.RecordError, gitrepo.GitError, glab.CiError, OSError)   # main prints these as `anomaly: <message>`, exit 2


class Parser(argparse.ArgumentParser):
    """argparse with the CLI error contract: a usage error raises UsageError instead of printing the
    usage and exiting. Subcommand parsers are made of the same class (add_subparsers uses the
    class of the parser it is called on)."""

    def error(self, message):
        raise UsageError(message)


def command_modules(names=COMMANDS):
    return [import_module(f'.{name}', __package__) for name in names]


def build_parser(argv=None):
    """The parser for `argv`: with only the module of its command when COMMAND_MODULES names it, else with all."""
    module_name = COMMAND_MODULES.get(argv[0]) if argv else None
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--home', help='home folder (durable loop data; default: env '
                                       f'{paths.ANOMALY_HOME_ENV}, {paths.HOME_ENV}, then {paths.DEFAULT_HOME})')
    common.add_argument('--data', help='throwaway state folder (default: env '
                                       f'{paths.ANOMALY_DATA_ENV}, then OS cache outside home)')
    common.add_argument('--host', help='active AI runtime host (default: env '
                                       f'{paths.HOST_ENV}, live AI env, profile default_host, then {paths.DEFAULT_HOST})')
    parser = Parser(prog='anomaly', description='AI-independent feedback loop and development pipeline CLI.')
    commands = parser.add_subparsers(dest='command', required=True, metavar='command')
    for module in command_modules((module_name,) if module_name else COMMANDS):
        module.register(commands, common)
    return parser


def main(argv=None, environ=None, now=None):
    environ = os.environ if environ is None else environ
    argv = sys.argv[1:] if argv is None else argv
    if hasattr(sys.stdout, 'reconfigure'):   # a piped stdout on Windows is not utf-8 by default; a StringIO has no reconfigure
        sys.stdout.reconfigure(encoding='utf-8')
    if argv == ['--version']:
        print(f"anomaly {import_module('.upgrade', __package__).VERSION}")
        return 0
    try:
        args = build_parser(argv).parse_args(argv)
    except UsageError as error:
        print(f'anomaly: {error}', file=sys.stderr)
        return 2
    args.argv = argv   # denied.pasted_text makes the command to run in a terminal from it
    args.now = now or datetime.now().astimezone()
    args.today = args.now.date()
    try:
        args.home_notice = paths.home_notice(args.home, environ)
        hidden = getattr(args, 'quiet', False) or getattr(args, 'home_notice_in_report', False)   # progress puts it in its JSON
        if args.home_notice and not hidden:
            print(args.home_notice)
        return args.handler(args, environ)
    except HANDLED_ERRORS as error:
        print(f'anomaly: {error}', file=sys.stderr)
        return 2
