"""The `ports` command and its text output: ports resolves the profile and the repo layer, this module prints them.

`ports` prints the lines of what ports.resolve() returns for the repository of `--repo` (a folder of it, default the
working folder; a folder outside git is used as it is) and exits 0. It refuses with one `anomaly:` line and exit 2 on
a problem that resolve() found in the profile or the override file (ports.checked), on an override file that cannot be
read, on a `--repo` that is no folder, on a git failure in gitrepo.main_checkout (a repository with no origin name),
and, without `--for`, on an error of reading the base branch or the repo-layer commands (repolayer.base_branch,
repolayer.resolve_commands).
`ports` also warns (stderr) for a ports.REPLACED_STOP line, and for what env_warnings of the active host returns. Only
the claude host has any: for each of the env vars in constants.OVERRIDING_ENV that is set, and when
constants.SPAWN_DEPTH_ENV is an integer below constants.MIN_SPAWN_DEPTH (any other value: no warning).

Output: one line per entry, `<section> <name> = <value> [<source>]` (value empty when unresolved).
Sections, in order: `port` (name, name.stack, or `reviewers.<lens>` for a lens line), `repo` (name, override, base,
then one `unknown` per unknown key of the override file), `command`, `app` and `risk` (only what the override file
sets), `model`, `user_stop`, `host` (subagent_resume and nested_subagents of the active host), `budget`.
`--for <stage>` prints only the `port` and `model` lines of STAGE_PORTS[stage]; an unknown stage is refused the same
way, with the known stages named.
"""
import sys

from . import gitrepo, hosts, paths, ports, repolayer
from .constants import EVAL_MONTH_KEY, MR_LINES_KEY, PARALLEL_TICKETS_KEY
from .files import RecordError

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
    'findings': ('label',),
    'interview': ('issue_source', 'gather', 'explore', 'reference_source'),
    'measure': (),
    'observe': ('digest',),
    'research': ('survey',),
    'review': ('reviewers', 'conventions', 'review_code', 'review_combined', 'review_feature', 'review_security',
               'review', 'ui_check', 'browse'),
    'roadmap': (),
    'setup': ('tracker', 'issue_source'),
    'ship': ('mr', 'ci', 'tracker'),
    'slice': ('gather', 'key_line', 'implement_wide', 'implement'),
    'specify': ('gather', 'adr_folder'),
    'tests': ('survey',),
}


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


def host_lines(resolution):
    """The `host` capability lines of `render`."""
    active = resolution.host or hosts.get_host(resolution.host_name)
    caps = active.capabilities
    return [
        entry('host', 'subagent_resume', 'true' if caps.subagent_resume else 'false', active.name),
        entry('host', 'nested_subagents', 'true' if caps.nested_subagents else 'false', active.name),
    ]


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
    lines += host_lines(resolution)
    lines.append(entry('budget', PARALLEL_TICKETS_KEY, resolution.parallel_tickets.value,
                       resolution.parallel_tickets.source))
    lines.append(entry('budget', MR_LINES_KEY, resolution.mr_lines.value, resolution.mr_lines.source))
    lines.append(entry('budget', EVAL_MONTH_KEY, resolution.eval_month_usd.value, resolution.eval_month_usd.source))
    return lines


# ---------- the ports subcommand ----------

def register(commands, common):
    command = commands.add_parser('ports', parents=[common],
                                  help='print the adapter of every port, the repo-layer commands, the model roles, '
                                       'the user stops, the MR size budget, the ticket limit and the eval cap')
    command.add_argument('--repo', help=gitrepo.REPO_HELP)
    command.add_argument('--for', dest='stage', help='print only the port and model lines this stage uses')
    command.set_defaults(handler=run_ports)


def run_ports(args, environ):
    home = paths.resolve_home(args.home, environ)
    resolution = ports.checked(ports.resolve(home, gitrepo.repo_for(args.repo, outside_git=True),
                                             host=args.host, environ=environ))
    shown = render(resolution) if args.stage is None else render_for(resolution, args.stage)
    for warning in (*resolution.warnings, *resolution.host.env_warnings(environ)):
        print(f'warning: {warning}', file=sys.stderr)
    for line in shown:
        print(line)
    return 0
