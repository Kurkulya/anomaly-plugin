"""The `## Command line` section of docs/reference.md, built from the CLI parser (D-17, D-24):
python plugins/anomaly/tests/reference_commands.py, run from the repository root. Prints the section;
paste it over the one in docs/reference.md. A test in tests/test_cli.py fails when the two differ.
It is a test-side script, not a user command: reference.md exists only in this repository."""
import argparse
import sys
from pathlib import Path

INTRO = """The skills run these via `anomaly <command> ...` (installed from the root `pyproject.toml`, or
`python plugins/anomaly/scripts/anomaly.py <command> ...` without an install).
Every command takes `--home <dir>`, `--data <dir>`, and `--host <host>` (see Configuration for the
fallbacks). A call loads only the module of its command (`COMMAND_MODULES` in `anomaly_loop/cli.py`,
which a test checks against the names each module registers); `--help` and an unknown command load every
module, so both still list every command. `anomaly <command> --help` lists the options of a command.
The lines below are the help text of the parser, one line per command, with the actions of a command after
its name."""

ERRORS = """Errors, including a usage error such as an unknown command or a missing option, print as one
line starting with `anomaly:` and exit with status 2."""


def subcommands(parser):
    """[(name, help, subparser)] of the commands or actions a parser lists, in the order it lists them.
    It reads argparse internals (`_actions`, `_SubParsersAction`, `_choices_actions`): a Python upgrade may need a change here."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            helps = {choice.dest: choice.help for choice in action._choices_actions}
            return [(name, helps.get(name) or '', sub) for name, sub in action.choices.items()]
    return []


def section():
    """The whole `## Command line` section: its heading line up to, not including, the next `## ` heading."""
    from anomaly_loop import cli
    lines = []
    for name, text, sub in subcommands(cli.build_parser()):
        actions = '|'.join(action for action, _, _ in subcommands(sub))
        lines.append(f'- `{name} {actions}`: {text}' if actions else f'- `{name}`: {text}')
    return '\n'.join(['## Command line', '', INTRO, '', *lines, '', ERRORS, '', ''])


def run():
    plugin = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(plugin))
    sys.stdout.write(section())
    return 0


if __name__ == '__main__':
    sys.exit(run())
