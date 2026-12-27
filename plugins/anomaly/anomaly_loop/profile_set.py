"""The `profile` commands: `profile set` writes one key of <home>/profile.md, and the read-only `profile explain`
prints the key card of one key, or the overview table of the required or (--optional) optional keys, with the
suggestion helpers (suggest_glossary_file, suggest_mr_tool) it reads. The
checks of a key and a value, and the rewrite of the file text, are profile.check_setting and profile.with_key; a
library module such as `ports` imports profile, so the commands live here and a call of `ports` loads no command
module of another command."""
import re
from importlib import import_module
from pathlib import Path

from . import denied, gitrepo, hosts, paths, ports
from .constants import GLOSSARY_FILE_CORE, MR_ADAPTERS, PROFILE_FILE
from .files import RecordError, read_input, write_text
from .profile import (BOM, KEY_CARDS, KNOWN_KEYS, OPTIONAL_KEYS, PORT_DEFAULTS, PROFILE_KEYS, check_setting,
                      is_placeholder, is_set, load_profile, one_line, parse_profile, with_key)

TEMPLATE = Path(__file__).resolve().parent.parent / 'templates' / PROFILE_FILE
DASH = '—'
PLAIN_HOST = re.compile(r'[A-Za-z0-9.-]+')   # a host printed in a suggestion reason; anything else is not echoed


def refuse_ports_problems(key, text):
    """RecordError with the reason when the `ports` check of `key` (resolve_mr_lines, resolve_parallel_tickets,
    resolve_eval_month_usd, resolve_models or resolve_user_stops) reports a problem on the values of `text`."""
    values = parse_profile(text.removeprefix(BOM))
    if key == 'models' or key.startswith('models.'):
        target_host = paths.DEFAULT_HOST if key == 'models' else key.split('.', 1)[1]
        problems = ports.resolve_models(
            {ports.MODELS_KEY: values.get(key, '')},
            {'_model_role_keys': {ports.role_name(role): key for role, _ in ports.MODEL_ROLES}},
            host=hosts.get_host(target_host),
        )[1]
        if problems:
            raise RecordError('profile set: ' + '; '.join(problems))
        return
    checks = {'mr_lines': ports.resolve_mr_lines, 'parallel_tickets': ports.resolve_parallel_tickets,
              'eval_month_usd': ports.resolve_eval_month_usd, 'user_stops': ports.resolve_user_stops}
    if key in checks:
        problems = checks[key](values)[1]
        if problems:
            raise RecordError('profile set: ' + '; '.join(problems))


def register(commands, common):
    command = commands.add_parser('profile', parents=[common],
                                  help='write the profile one key at a time, or explain a key')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    set_parser = actions.add_parser('set', parents=[common],
                                    help='write one key of <home>/profile.md, made from the template on first use')
    set_parser.add_argument('key', help='a profile key')
    set_parser.add_argument('value', help='its value; a blank or <placeholder> value is refused')
    set_parser.set_defaults(handler=denied.routed(run_set))
    explain_parser = actions.add_parser('explain', parents=[common],
                                        help='print the key card of one profile key, or the overview of the keys; '
                                             'writes nothing')
    explain_parser.add_argument('key', nargs='?', help='a profile key; without it the overview is printed')
    explain_parser.add_argument('--optional', action='store_true',
                                help='print the overview of the optional keys instead of the required ones')
    explain_parser.add_argument('--repo', help=gitrepo.REPO_HELP)
    explain_parser.set_defaults(handler=run_explain)


def run_set(args, environ):
    value = check_setting(args.key, args.value)
    path = paths.resolve_home(args.home, environ) / PROFILE_FILE
    try:
        text = read_input(path, keep_bom=True)
    except FileNotFoundError:
        text = read_input(TEMPLATE)
    text = with_key(text, args.key, value)
    refuse_ports_problems(args.key, text)
    write_text(path, text)
    return 0


def suggest_glossary_file(repo):
    """The suggestion for `glossary_file` as `(value, reason)`: the core glossary file when it exists in `repo`
    (the repo root, or the folder itself outside git), else None, each with the reason."""
    if (Path(repo) / GLOSSARY_FILE_CORE).is_file():
        return GLOSSARY_FILE_CORE, 'file found'
    return None, f'no {GLOSSARY_FILE_CORE} in the repo'


def suggest_mr_tool(repo):
    """The suggestion for `mr_tool` as `(value, reason)`: the tool of the origin host (gh.HOST, glab.HOST), else
    None, each with the reason."""
    if gitrepo.find_repo(repo) is None:
        return None, 'no git repository'
    try:
        found = gitrepo.origin_host_project(repo)
    except gitrepo.GitError:
        return None, 'origin cannot be read'
    if found is None:
        return None, 'no origin remote'
    host = found[0]
    for tool in MR_ADAPTERS:
        if host == import_module(f'.{tool}', __package__).HOST:
            return tool, f'origin is {host}'
    if not PLAIN_HOST.fullmatch(host):
        return None, 'origin cannot be read'
    return None, f'origin is {host}: no known tool'


SUGGESTERS = {'glossary_file': suggest_glossary_file, 'mr_tool': suggest_mr_tool}


def suggestion_line(suggestion):
    """The `Suggestion:` line of a `(value, reason)` pair."""
    value, reason = suggestion
    return f'Suggestion: {value or "none"} {DASH} ({reason})'


def now_parts(value):
    """The state of a profile value as `(kind, parts)`: `set` with its stripped non-empty lines, `placeholder`, or
    `unset`, the last two with no parts."""
    if is_set(value):
        return 'set', [line.strip() for line in value.splitlines() if line.strip()]
    if is_placeholder(value):
        return 'placeholder', []
    return 'unset', []


NONE_KEEPS_DEFAULT = 'none (keeps the core default)'


def keeps_default(key, value):
    """True when `value` is `none` on a port key: the key then keeps its core default."""
    return key in PORT_DEFAULTS and ports.is_none(value)


def now_lines(key, value):
    """The `Now:` lines of a key whose profile value is `value`: the value (one indented line each for several
    lines), `not set`, `not set` with its template placeholder, or, for a port key only, `none`."""
    kind, parts = now_parts(value)
    if kind == 'set':
        if keeps_default(key, value):
            return [f'Now: {NONE_KEEPS_DEFAULT}']
        return [f'Now: {parts[0]}'] if len(parts) == 1 else ['Now:'] + [f'  {part}' for part in parts]
    if kind == 'placeholder':
        return [f'Now: not set (still the template placeholder {one_line(value)})']
    return ['Now: not set']


def key_card(key, value, repo):
    """The lines of the key card of `key`, `value` being its profile value and `repo` the folder the suggestions read."""
    card = KEY_CARDS[key]
    required = key in PROFILE_KEYS
    lines = [f'{key} ({"required" if required else "optional"}) {DASH} {card.meaning}',
             f'What: {card.what}', f'Used by: {card.used_by}',
             f'{"Skip keeps" if required else "Default"}: {card.default}']
    if card.values:
        lines.append(f'Values: {card.values}')
    if card.format:
        lines.append(f'Format: {card.format}')
    lines += now_lines(key, value)
    if key in SUGGESTERS:
        lines.append(suggestion_line(SUGGESTERS[key](repo)))
    return lines


def now_cell(key, value):
    """The `now` cell of the overview: the saved value (several lines joined with `; `), `none (keeps the core
    default)` for a port key set to `none`, `—`, or `—` with the template placeholder note."""
    kind, parts = now_parts(value)
    if kind == 'set':
        return NONE_KEEPS_DEFAULT if keeps_default(key, value) else '; '.join(parts)
    if kind == 'placeholder':
        return f'{DASH} (template placeholder)'
    return DASH


def suggestion_cell(key, repo):
    """The `suggestion` cell of the overview: `<value> (<reason>)`, `— (<reason>)`, or `—` for a key with none."""
    suggest = SUGGESTERS.get(key)
    if suggest is None:
        return DASH
    value, reason = suggest(repo)
    return f'{value or DASH} ({reason})'


def profile_line(profile):
    """The first line of the overview: the profile path, with the note of a file that is absent or unreadable."""
    line = f'profile: {profile.path}'
    if not profile.exists:
        return line + ' (not found: the first save makes it from the template)'
    if profile.unreadable:
        return line + f' (cannot be read: {profile.unreadable}; read as empty)'
    return line


def overview(profile, keys, repo, suggestions, last):
    """The lines of the overview of `keys`: the profile line, then a header and one aligned row per key (key,
    meaning, now, the suggestion when `suggestions`, then the default column named `last`)."""
    head = ['key', 'meaning', 'now'] + (['suggestion'] if suggestions else []) + [last]
    table = [head]
    for key in keys:
        card = KEY_CARDS[key]
        table.append([key, card.meaning, now_cell(key, profile.values.get(key, ''))]
                     + ([suggestion_cell(key, repo)] if suggestions else []) + [card.default])
    widths = [max(len(row[at]) for row in table) for at in range(len(head) - 1)]
    return [profile_line(profile)] + [
        '  '.join(cell.ljust(width) for cell, width in zip(row, widths)) + '  ' + row[-1] for row in table]


def run_explain(args, environ):
    if args.key is not None and args.key not in KEY_CARDS:
        raise RecordError(f'profile explain: unknown key {args.key}; the keys are ' + ', '.join(KNOWN_KEYS))
    if args.key is not None and args.optional:
        raise RecordError('profile explain: --optional prints the overview; give no key')
    repo = gitrepo.repo_for(args.repo, outside_git=True)
    profile = load_profile(paths.resolve_home(args.home, environ))
    if args.key is not None:
        print('\n'.join(key_card(args.key, profile.values.get(args.key, ''), repo)))
    elif args.optional:
        print('\n'.join(overview(profile, OPTIONAL_KEYS, repo, suggestions=False, last='default')))
    else:
        print('\n'.join(overview(profile, PROFILE_KEYS, repo, suggestions=True, last='skip keeps')))
    return 0
