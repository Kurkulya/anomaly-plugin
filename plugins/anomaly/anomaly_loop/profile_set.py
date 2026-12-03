"""The `profile set` command: writes one key of <home>/profile.md. The checks of a key and a value, and the
rewrite of the file text, are profile.check_setting and profile.with_key; a library module such as `ports` imports
profile, so the command lives here and a call of `ports` loads no command module of another command."""
from pathlib import Path

from . import paths, ports
from .constants import PROFILE_FILE
from .files import RecordError, read_input, write_text
from .profile import BOM, check_setting, parse_profile, with_key

TEMPLATE = Path(__file__).resolve().parent.parent / 'templates' / PROFILE_FILE
TEMPLATE_DISPLAY = 'plugins/anomaly/templates/profile.md'


def format_setting(key, value):
    """The single validated key: value line (or indented block for multi-line values)."""
    parts = [line.strip() for line in value.splitlines() if line.strip()]
    if len(parts) == 1:
        return f'{key}: {parts[0]}'
    return '\n'.join([f'{key}:'] + [f'  {line}' for line in parts])


def refuse_ports_problems(key, text):
    """RecordError with the reason when the `ports` check of `key` (resolve_mr_lines, resolve_models or
    resolve_user_stops) reports a problem on the values of `text`."""
    values = parse_profile(text.removeprefix(BOM))
    checks = {'mr_lines': ports.resolve_mr_lines, 'models': ports.resolve_models,
              'user_stops': ports.resolve_user_stops}
    if key in checks:
        problems = checks[key](values)[1]
        if problems:
            raise RecordError('profile set: ' + '; '.join(problems))


def register(commands, common):
    command = commands.add_parser('profile', parents=[common],
                                  help='write the profile, one key at a time')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    set_parser = actions.add_parser('set', parents=[common],
                                    help='write one key of <home>/profile.md, made from the template on first use')
    set_parser.add_argument('key', help='a profile key')
    set_parser.add_argument('value', help='its value; a blank or <placeholder> value is refused')
    set_parser.set_defaults(handler=run_set)


def run_set(args, environ):
    value = check_setting(args.key, args.value)
    path = paths.resolve_home(args.home, environ) / PROFILE_FILE
    missing = False
    try:
        text = read_input(path, keep_bom=True)
    except FileNotFoundError:
        missing = True
        text = read_input(TEMPLATE)
    text = with_key(text, args.key, value)
    refuse_ports_problems(args.key, text)
    try:
        write_text(path, text)
    except PermissionError:
        note = f' (copy {TEMPLATE_DISPLAY} first)' if missing else ''
        print(f'profile: could not write {path}{note}; add this to {path}:')
        print(format_setting(args.key, value))
    return 0
