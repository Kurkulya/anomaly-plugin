"""`ports`: the one injection point of the pipeline (ADR-0007). It resolves the profile and the repo
layer into the adapter of every port, the repo-layer commands, the model roles, the user stops and the MR budget.

resolve() returns that structure and render() turns it into lines; other commands call resolve(),
port() and command(), never the printer. resolve() reads the profile and the repo layer's git facts
and override file; the repository files only when a command is asked for, so a broken repository
file cannot break a caller that needs only ports or risk patterns.
Precedence: repo layer > profile adapters > core defaults; the profile holds no commands, and the
order inside the repo layer is in repolayer.py. The override file may also set the adapter keys,
`models` and `user_stops` (constants.OVERRIDE_KEYS, ADR-0027): merged() lays each value it sets over the
profile's before the ports and models resolve, so a set override value wins, and the value `none` (any case,
override file only) puts its port on the core default with the source `override`. A map key (MAP_KEYS)
merges per entry: a named entry replaces the profile's, `none` removes it, unnamed entries keep the profile's.
Sources: `profile`, `core default + profile`, `override` and `core default + override`.

A value that is absent, blank or a template placeholder (profile.is_set) leaves its
port on the next value in precedence order, at last the core default: an adapter is never guessed.
Each port has one fixed mode (constants.PORTS):
- replace: the adapter value replaces the core default.
- add: the value's names (profile.list_names) are listed after the core default's.
- extend: the value's source is listed after the core default (the repo's own docs).
A per-stack port reads one `stack: adapter` line per stack (frontmatter.nested: a space after the
colon, so an id such as `pack:agent` is not read as a stack; a repeated stack keeps its last
value); a line without a stack is the adapter of the base line, which stands for every stack the
profile does not name. A replace port takes one such line: with more, resolve() keeps the first
and records a problem naming the key and its file, and `ports` refuses to print (one `anomaly:` line). The
`models` key (profile, then override per role) holds one `role: model` line per role; a role may be
written with spaces or hyphens (`deep analysis` is `deep_analysis`). A role value is `<model>` or
`<model> <effort>`; any other shape is a problem too. A `review_*` role left out, or set to `none`, takes the value
and source of its MODEL_FALLBACKS role (`review`, or `review_code` for `review_combined`). The `user_stops` key (profile, then override per name) holds one
`name: auto|ask` line per user stop (constants.USER_STOPS, ADR-0035); any other name or value is a problem.
The `mr_lines` key (profile only: not an override key, so the override file lists it as unknown) holds the MR size
budget in changed lines (constants.MR_LINES_DEFAULT when not set); a value that is not a positive whole number is a
problem.
`ports` also warns (stderr) for each of the env vars in constants.OVERRIDING_ENV that is set, and when
constants.SPAWN_DEPTH_ENV is an integer below constants.MIN_SPAWN_DEPTH (any other value: no warning).

Output: one line per entry, `<section> <name> = <value> [<source>]` (value empty when unresolved).
Sections, in order: `port` (name, or name.stack), `repo` (name, override, base, then one `unknown` per
unknown key of the override file), `command`, `app` and `risk` (only what the override file sets), `model`,
`user_stop`, `budget`.
`--for <stage>` prints only the `port` and `model` lines of STAGE_PORTS[stage]; an unknown stage is a usage error.
"""
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from . import frontmatter, gitrepo, paths, profile, repolayer
from .constants import (ADD, MIN_SPAWN_DEPTH, MODEL_EFFORTS, MODEL_FALLBACKS, MODEL_ROLES, MODELS_KEY, MR_LINES_DEFAULT,
                        MR_LINES_KEY, OVERRIDE_NONE, OVERRIDING_ENV, PER_STACK_PORTS, PORTS, REPLACE, SPAWN_DEPTH_ENV,
                        USER_STOP_VALUES, USER_STOPS, USER_STOPS_KEY)
from .files import RecordError
from .profile import is_set, list_names, one_line
from .repolayer import Setting

CORE = repolayer.CORE_DEFAULT
PROFILE = 'profile'
CORE_AND_PROFILE = f'{CORE} + {PROFILE}'
OVERRIDE = repolayer.OVERRIDE
CORE_AND_OVERRIDE = f'{CORE} + {OVERRIDE}'
MAP_KEYS = (*(key for name, _, key, _ in PORTS if name in PER_STACK_PORTS), MODELS_KEY, USER_STOPS_KEY)   # per entry
STAGE_PORTS = {   # stage (a skill folder) -> the ports and roles its SKILL.md names in backticks or its CLI calls reach
    'architecture': ('explore',),
    'assess': ('digest',),
    'build': ('commit', 'branch', 'test_writer', 'implement', 'implementer', 'implement_wide', 'ui_check', 'browse'),
    'calibrate': ('commit', 'branch', 'mr', 'implementer', 'ui_check', 'tracker', 'issue_source'),
    'conduct': ('branch', 'explore', 'deep_analysis', 'orchestrate', 'ci', 'implementer', 'implement_wide', 'ui_check',
                'browse'),
    'decide': ('survey', 'stress'),
    'diagnose': ('gather', 'explore', 'ui_check', 'browse'),
    'explore': ('feedback', 'implementer', 'implement'),
    'interview': ('issue_source', 'gather', 'explore'),
    'measure': (),
    'observe': ('digest',),
    'pilot': ('mr',),
    'research': ('survey',),
    'review': ('reviewers', 'conventions', 'review_code', 'review_combined', 'review_feature', 'review_security',
               'review', 'ui_check', 'browse'),
    'setup': ('tracker', 'issue_source'),
    'ship': ('mr', 'ci', 'tracker'),
    'slice': ('gather', 'key_line', 'implement_wide', 'implement'),
    'specify': ('gather', 'adr_folder'),
    'tests': ('survey',),
}


@dataclass(frozen=True)
class Port:
    name: str
    mode: str           # constants.REPLACE, ADD or EXTEND
    values: tuple       # the core default's items, the adapter, or both in mode order
    source: str         # CORE, PROFILE, CORE_AND_PROFILE, OVERRIDE or CORE_AND_OVERRIDE
    stack: str = ''     # '' for the line that stands for every stack not named
    reset: bool = False   # the override file set `none`: the core default, printed with the source OVERRIDE

    @property
    def value(self):
        return ', '.join(self.values)

    @property
    def is_default(self):
        return self.source == CORE or self.reset


@dataclass
class Resolution:
    ports: tuple                  # Port per table row; a per-stack port's stack lines follow its base line
    models: dict                  # role -> Setting
    user_stops: dict              # user stop name -> Setting, in constants.USER_STOPS order
    mr_lines: Setting             # the MR size budget in changed lines, its value a whole number as text
    home: Path
    folder: Path                  # a folder of the repository whose layer `layer` holds
    layer: repolayer.RepoLayer    # the repo layer of `folder`; its repository files are read on first use of commands
    problems: tuple = ()          # profile and override mistakes `ports` refuses; the ports above keep a usable value


def resolve(home, folder=None):
    """The ports, model roles, user stops and MR size budget from the profile in `home` with the adapter values of
    the override file of the repository that holds `folder` (default: the current folder) laid over them (merged),
    and that repo layer."""
    folder = Path(folder) if folder else Path.cwd()
    layer = repolayer.read(folder, home)
    values, origins = merged(profile.load_profile(home).values, layer)
    lines, problems = resolve_ports(values, origins)
    models, model_problems = resolve_models(values, origins)
    stops, stop_problems = resolve_user_stops(values, origins)
    budget, budget_problems = resolve_mr_lines(values)
    return Resolution(ports=lines, models=models, user_stops=stops, mr_lines=budget, home=Path(home), folder=folder,
                      layer=layer, problems=problems + model_problems + stop_problems + budget_problems)


def checked(resolution):
    """The resolution, or a RecordError listing its problems: the one refusal of a profile or override mistake,
    for `ports` and for every command that acts on a resolved value (a mistake would run the default in silence)."""
    if resolution.problems:
        raise RecordError('; '.join(resolution.problems))
    return resolution


def merged(values, layer):
    """(values, origins): the profile `values` with each adapter value the override file of `layer` sets laid over
    them. The one place of the precedence override > profile > core default (ADR-0027); a blank or placeholder
    override value is not set (repolayer.read). A map key (MAP_KEYS) merges per entry (merged_map) unless the
    override sets it to `none`. Origins map to the override file each key it sets whole, and each (key, entry)
    it sets in a map, the entry '' standing for the lines without a stack."""
    values, origins = dict(values), {}
    for key, value in layer.adapters.items():
        if key in MAP_KEYS and not is_none(value):
            values[key] = merged_map(key, values.get(key, ''), value, layer.override_path, origins)
        else:
            values[key], origins[key] = value, layer.override_path
    return values, origins


def merged_map(key, value, override, path, origins):
    """The map `value` of `key` with the set entries of `override` laid over it, recording each in `origins` under
    (key, entry): a named entry replaces the profile's, the value `none` (any case) removes it, and set lines
    without a stack (the entry '') replace the profile's, or remove them when one is `none`. A model role is
    named as resolve_models reads it (role_name)."""
    name = role_name if key == MODELS_KEY else str
    entries, lines = map_entries(value, name)
    over, over_lines = map_entries(override, name)
    for entry, item in over.items():
        if is_set(item):
            origins[key, entry] = path
            if is_none(item):
                entries.pop(entry, None)
            else:
                entries[entry] = item
    over_lines = [line for line in over_lines if is_set(line)]
    if over_lines:
        none = any(is_none(line) for line in over_lines)
        lines, origins[key, ''] = [] if none else over_lines, path
    return '\n'.join([*lines, *(f'{entry}: {item}' for entry, item in entries.items())])


def map_entries(value, name):
    """({name(entry): value}, lines without a name) of a map value (frontmatter.nested)."""
    named, other = frontmatter.nested(value)
    return {name(entry): item for entry, item in named.items()}, other


def is_none(value):
    """Whether an override `value` is the reserved word `none` (constants.OVERRIDE_NONE, any case)."""
    return one_line(value).lower() == OVERRIDE_NONE


def port(resolution, name, stack=''):
    """The port `name` for `stack`; a stack the profile does not name gets the port's base line."""
    lines = [line for line in resolution.ports if line.name == name]
    if not lines:
        raise KeyError(f'no port named {name}')
    return next((line for line in lines if line.stack == stack), lines[0])


def is_core_default(resolution, name):
    """True when every line of the port `name`, its stack lines included, is its core default (Port.is_default)."""
    lines = [line for line in resolution.ports if line.name == name]
    if not lines:
        raise KeyError(f'no port named {name}')
    return all(line.is_default for line in lines)


def key_line(home, folder=None):
    """The name of the ticket line that holds the key: the `key_line` port resolved from `home` for
    `folder` (resolve; default the current folder), as key_line_of reads it."""
    return key_line_of(resolve(home, folder))


def key_line_of(resolution):
    """The name of the ticket line that holds the key: the `key_line` port of `resolution`, without one trailing
    colon (a profile `key_line: Jira:` names the line `Jira`)."""
    return port(resolution, 'key_line').value.removesuffix(':')


def adr_folder(home, folder=None):
    """The repo-relative folder that holds the ADRs: the `adr_folder` port resolved from `home` for `folder`
    (resolve; default the current folder), as written (core default `docs/adr/`)."""
    return port(resolve(home, folder), 'adr_folder').value


def core_default(name):
    """The core default items of the port `name` (constants.PORTS), with no profile read."""
    for port_name, _, _, default in PORTS:
        if port_name == name:
            return default
    raise KeyError(f'no port named {name}')


def adapter_name(resolution, name, adapters, kind):
    """The adapter the replace port `name` names, checked against `adapters` (the values that name a tool wrapper),
    or None on the core default (an override `none` included). An unknown value is a RecordError naming the key and
    its file (the profile, or the override file the value came from), the `kind` of adapter and the accepted values."""
    adapter = port(resolution, name)
    if adapter.is_default:
        return None
    if adapter.value not in adapters:
        key = next(key for port_name, _, key, _ in PORTS if port_name == name)
        where = resolution.layer.override_path if adapter.source in (OVERRIDE, CORE_AND_OVERRIDE) else PROFILE
        raise RecordError(f'{where} key {key}: unknown {kind} adapter {adapter.value!r} '
                          f'(accepted: {", ".join(adapters)})')
    return adapter.value


def call_tool(errors, function, *args, **kwargs):
    """function(*args, **kwargs), with a tool wrapper's error (one of `errors`) as a RecordError."""
    try:
        return function(*args, **kwargs)
    except errors as error:
        raise RecordError(str(error)) from None


def command(resolution, name):
    """The repo-layer command `name` (one of constants.REPO_COMMANDS) as a repolayer.Setting; an
    unresolved command has an empty value. A broken repository file raises its error here."""
    return resolution.layer.commands[name]


def resolve_ports(values, origins=None):
    """(ports, problems) from the merged values, in table order; `origins` maps a key, or a (key, stack) of a
    per-stack port, the override file set to that file (merged), any other is the profile's. An override value
    `none` (any case) puts its port, or the line without a stack, on the core default with the source `override`."""
    origins = origins or {}
    lines, problems = [], []
    for name, mode, key, default in PORTS:
        value = values.get(key, '')
        origin = origins.get(key)
        if origin and is_none(value):
            lines.append(Port(name, mode, default, OVERRIDE, reset=True))
            continue
        if name in PER_STACK_PORTS:
            base, stacks = stack_lines(value)
            origin = origins.get((key, ''))
            if mode == REPLACE and len(base) > 1:
                problems.append(f'{origin or PROFILE} key {key}: {len(base)} lines without a stack, but the {name} '
                                'port takes one adapter per stack; name the stacks (`stack: adapter`)')
                base = base[:1]
            lines.append(combined(name, mode, default, base, origin=origin) if base   # no base with an origin: `none`
                         else Port(name, mode, default, OVERRIDE if origin else CORE, reset=bool(origin)))
            lines += [combined(name, mode, default, (adapter,), stack, origins.get((key, stack)))
                      for stack, adapter in stacks.items()]
            continue
        adapters = list_names(value) if mode == ADD else ((one_line(value),) if is_set(value) else ())
        lines.append(combined(name, mode, default, adapters, origin=origin) if adapters
                     else Port(name, mode, default, CORE))
    return tuple(lines), tuple(problems)


def combined(name, mode, default, adapters, stack='', origin=None):
    """The Port of `adapters` from the profile, or from the override file when `origin` names it."""
    if mode == REPLACE:
        return Port(name, mode, adapters, OVERRIDE if origin else PROFILE, stack)
    return Port(name, mode, default + adapters, CORE_AND_OVERRIDE if origin else CORE_AND_PROFILE, stack)


def stack_lines(value):
    """(base adapters, {stack: adapter}) of a per-stack value; values that are not set are left out."""
    named, other = frontmatter.nested(value)
    stacks = {stack: one_line(adapter) for stack, adapter in named.items() if is_set(adapter)}
    return tuple(one_line(line) for line in other if is_set(line)), stacks


def resolve_models(values, origins=None):
    """(models, problems) from the merged values: role -> Setting in MODEL_ROLES order; `origins` maps `models`, or
    a (`models`, role), the override file set to that file (merged), so the role prints the source `override` (its
    core default when the override removed it with `none`). A value that is not `<model>` or `<model> <effort>` is
    a problem naming its file and leaves its role on the default; a role that is not in MODEL_ROLES is dropped."""
    origins = origins or {}
    roles = {role_name(role): one_line(model)
             for role, model in frontmatter.nested(values.get(MODELS_KEY, ''))[0].items() if is_set(model)}
    own, problems = {}, []
    for role, default in MODEL_ROLES:
        origin = origins.get((MODELS_KEY, role)) or origins.get(MODELS_KEY)
        if role in roles and not valid_model(roles[role]):
            problems.append(f'{origin or PROFILE} key {MODELS_KEY}: {role}: {roles[role]!r} must be a model, or a '
                            f'model and an effort ({", ".join(MODEL_EFFORTS)})')
            del roles[role]
        if role in roles:
            own[role] = Setting(roles[role], OVERRIDE if origin else PROFILE)
        elif role not in MODEL_FALLBACKS:
            own[role] = Setting(default, OVERRIDE if origin else CORE)
    models = {}
    for role, _ in MODEL_ROLES:   # a fallback role comes earlier in MODEL_ROLES, so it is already resolved
        models[role] = own[role] if role in own else models[MODEL_FALLBACKS[role]]
    return models, tuple(problems)


def role_name(role):
    """A model role as MODEL_ROLES names it: lower case, each run of spaces, `_` and `-` one `_`."""
    return re.sub(r'[ _-]+', '_', role.lower())


def valid_model(value):
    words = value.split()
    return len(words) == 1 or (len(words) == 2 and words[1] in MODEL_EFFORTS)


def resolve_user_stops(values, origins=None):
    """(user_stops, problems) from the merged values: name -> Setting in USER_STOPS order; `origins` maps
    `user_stops`, or a (`user_stops`, name), the override file set to that file (merged), so the name prints the
    source `override` (its core default when the override removed it with `none`). A name not in USER_STOPS, or a
    value not in USER_STOP_VALUES, is a problem naming its file, the valid names and the values; the name then
    keeps its default. A set line without a name (`high_cap:ask`, or a value on the key line) is a problem too,
    except the override's `none` for the whole key."""
    origins = origins or {}
    named, other = frontmatter.nested(values.get(USER_STOPS_KEY, ''))
    given = {name: one_line(value) for name, value in named.items() if is_set(value)}
    defaults = dict(USER_STOPS)
    valid = f'(names: {", ".join(defaults)}; values: {", ".join(USER_STOP_VALUES)})'
    problems = []
    for line in other:
        if is_set(line) and not (origins.get(USER_STOPS_KEY) and is_none(line)):
            where = origins.get((USER_STOPS_KEY, '')) or origins.get(USER_STOPS_KEY) or PROFILE
            problems.append(f'{where} key {USER_STOPS_KEY}: line {line!r} names no user stop {valid}')
    for name, value in given.items():
        where = origins.get((USER_STOPS_KEY, name)) or origins.get(USER_STOPS_KEY) or PROFILE
        if name not in defaults:
            problems.append(f'{where} key {USER_STOPS_KEY}: unknown name {name!r} {valid}')
        elif value not in USER_STOP_VALUES:
            problems.append(f'{where} key {USER_STOPS_KEY}: {name}: {value!r} must be '
                            f'{" or ".join(USER_STOP_VALUES)} {valid}')
    stops = {}
    for name, default in USER_STOPS:
        origin = origins.get((USER_STOPS_KEY, name)) or origins.get(USER_STOPS_KEY)
        if given.get(name) in USER_STOP_VALUES:
            stops[name] = Setting(given[name], OVERRIDE if origin else PROFILE)
        else:
            stops[name] = Setting(default, OVERRIDE if origin else CORE)
    return stops, tuple(problems)


def resolve_mr_lines(values):
    """(budget, problems) from the merged values: the MR size budget as a Setting, from the `mr_lines` key or
    MR_LINES_DEFAULT. Only the profile sets it: the key is not in OVERRIDE_KEYS, so merged() lays no override value
    over it. A set value that is not a positive whole number is a problem naming the profile and the value; the
    budget then keeps its core default."""
    value = values.get(MR_LINES_KEY, '')
    if not is_set(value):
        return Setting(str(MR_LINES_DEFAULT), CORE), ()
    value = one_line(value)
    if re.fullmatch(r'[0-9]+', value) and int(value) > 0:
        return Setting(str(int(value)), PROFILE), ()
    return Setting(str(MR_LINES_DEFAULT), CORE), (f'{PROFILE} key {MR_LINES_KEY}: {value!r} must be a positive '
                                                  'whole number of changed lines',)


def entry(section, name, value, source):
    return f'{section} {name} = {value} [{source}]' if value else f'{section} {name} = [{source}]'


def render_for(resolution, stage):
    """The `port` and `model` lines of `render` that `stage` uses (STAGE_PORTS); a per-stack line follows its port."""
    if stage not in STAGE_PORTS:
        raise RecordError(f'unknown stage {stage!r} (known: {", ".join(STAGE_PORTS)})')
    names = STAGE_PORTS[stage]
    return port_lines(resolution, names) + model_lines(resolution, names)


def port_lines(resolution, names=None):
    """The `port` lines of `render`, only the ports in `names` when given; a per-stack line follows its port."""
    return [entry('port', f'{line.name}.{line.stack}' if line.stack else line.name, line.value, line.source)
            for line in resolution.ports if names is None or line.name in names]


def model_lines(resolution, names=None):
    """The `model` lines of `render`, only the roles in `names` when given."""
    return [entry('model', role, setting.value, setting.source) for role, setting in resolution.models.items()
            if names is None or role in names]


def render(resolution):
    """The `ports` output lines."""
    layer = resolution.layer
    lines = port_lines(resolution)
    lines.append(entry('repo', 'name', layer.name, layer.name_source))
    lines.append(entry('repo', 'override', str(layer.override_path), 'found' if layer.override_found else 'absent'))
    lines.append(entry('repo', 'base', layer.base.value, layer.base.source))
    lines += [entry('repo', 'unknown', key, repolayer.OVERRIDE) for key in layer.unknown]
    lines += [entry('command', name, setting.value, setting.source) for name, setting in layer.commands.items()]
    lines += [entry('app', name, setting.value, setting.source) for name, setting in layer.app.items()]
    lines += [entry('risk', 'pattern', pattern, repolayer.OVERRIDE) for pattern in layer.risk_patterns]
    lines += model_lines(resolution)
    lines += [entry('user_stop', name, setting.value, setting.source) for name, setting in resolution.user_stops.items()]
    lines.append(entry('budget', MR_LINES_KEY, resolution.mr_lines.value, resolution.mr_lines.source))
    return lines


# ---------- the ports subcommand ----------

def register(commands, common):
    command = commands.add_parser('ports', parents=[common],
                                  help='print the adapter of every port, the repo-layer commands, the model roles, '
                                       'the user stops and the MR size budget')
    command.add_argument('--repo', help=gitrepo.REPO_HELP)
    command.add_argument('--for', dest='stage', help='print only the port and model lines this stage uses')
    command.set_defaults(handler=run_ports)


def run_ports(args, environ):
    home = paths.resolve_home(args.home, environ)
    resolution = checked(resolve(home, gitrepo.repo_for(args.repo, outside_git=True)))
    shown = render(resolution) if args.stage is None else render_for(resolution, args.stage)
    for name, consequence in OVERRIDING_ENV:
        if environ.get(name):
            print(f'warning: {name} is set; {consequence}', file=sys.stderr)
    depth = spawn_depth(environ)
    if depth is not None and depth < MIN_SPAWN_DEPTH:
        print(f'warning: {SPAWN_DEPTH_ENV} is {depth}, below {MIN_SPAWN_DEPTH}; it turns off the build runner, '
              'so conduct builds each ticket inline', file=sys.stderr)
    for line in shown:
        print(line)
    return 0


def spawn_depth(environ):
    """SPAWN_DEPTH_ENV as an integer, or None when it is unset or not an integer (no warning then)."""
    try:
        return int(environ.get(SPAWN_DEPTH_ENV, ''))
    except ValueError:
        return None
