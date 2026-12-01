"""Install host-ready skills and agents for a supported AI runtime host (ADR-0055, D-7, D-10)."""
from dataclasses import dataclass
from pathlib import Path

from . import files, frontmatter, hosts, paths
from .files import RecordError
from .hosts.base import PackagingSpec


@dataclass(frozen=True)
class InstallResult:
    """Pure result record returned by `install_host`."""

    host: str
    target: Path
    skills_dir: Path
    agents_dir: Path
    skills: tuple[str, ...]
    agents: tuple[str, ...]
    files: tuple[Path, ...]


def transform_markdown(text: str, packaging: PackagingSpec) -> str:
    """Transform YAML frontmatter per `packaging` while keeping neutral bodies and LF newlines."""
    fields, body = frontmatter.split(text)
    if not fields:
        return text
    strip_keys = set(packaging.strip_frontmatter_keys)
    mapped: list[tuple[str, str]] = []
    seen: dict[str, int] = {}
    for key, value in fields.items():
        target_key = packaging.map_frontmatter_keys.get(key)
        if target_key is None:
            if key in strip_keys:
                continue
            target_key = key
        if target_key in seen:
            mapped[seen[target_key]] = (target_key, value)
        else:
            seen[target_key] = len(mapped)
            mapped.append((target_key, value))
    suffix = '\n' if text.endswith('\n') else ''
    if not mapped:
        clean_body = body.lstrip('\n')
        return clean_body + (suffix if not clean_body.endswith('\n') else '')
    lines = frontmatter.render(mapped)
    if not body:
        return '\n'.join(lines) + suffix
    return '\n'.join(lines) + '\n' + body + suffix


def _installable_hosts() -> str:
    """Return comma-separated names of hosts that define packaging directories."""
    return ', '.join(
        name for name, host in hosts.HOSTS.items()
        if host.packaging is not None and host.packaging.skills_dir and host.packaging.agents_dir
    )


def _install_skill_dir(skill_src: Path, skills_dest: Path, packaging: PackagingSpec) -> list[Path]:
    """Install one skill folder and all its sibling/nested files with LF newlines."""
    written: list[Path] = []
    dest_root = skills_dest / skill_src.name
    for src_file in sorted(skill_src.rglob('*')):
        if not src_file.is_file() or '__pycache__' in src_file.parts:
            continue
        rel = src_file.relative_to(skill_src)
        dst_file = dest_root / rel
        if src_file.suffix.lower() == '.md':
            text = files.read_input(src_file).replace('\r\n', '\n')
            content = transform_markdown(text, packaging) if rel == Path('SKILL.md') else text
            files.write_text(dst_file, content)
        else:
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            dst_file.write_bytes(src_file.read_bytes())
        written.append(dst_file)
    return written


def install_host(
    host_name: str,
    target: str | Path | None = None,
    plugin_root: str | Path | None = None,
) -> InstallResult:
    """Install host-ready skills and agents for `host_name` into `target` (default: user home)."""
    key = (host_name or '').strip().lower()
    host = hosts.HOSTS.get(key)
    if host is None:
        raise RecordError(f'unknown host {host_name!r} (installable: {_installable_hosts()})')
    packaging = host.packaging
    if packaging is None or not packaging.skills_dir or not packaging.agents_dir:
        raise RecordError(f'host {host.name!r} has no packaging directories (installable: {_installable_hosts()})')

    root = paths.DEFAULT_PLUGIN_ROOT if plugin_root is None else paths.expand(plugin_root)
    core_skills = root / 'skills'
    agents_src = root / 'agents'
    if not core_skills.is_dir() or not agents_src.is_dir():
        raise paths.PathError(f'plugin root {root} must contain skills/ and agents/')

    target_root = Path.home() if target is None else paths.expand(target)
    skills_dest = target_root / packaging.skills_dir
    agents_dest = target_root / packaging.agents_dir

    skill_roots = [core_skills]
    for extra_rel in packaging.extra_skills_dirs:
        extra_dir = root / extra_rel
        if extra_dir.is_dir():
            skill_roots.append(extra_dir)

    installed_skills: list[str] = []
    written_files: list[Path] = []
    for skill_root in skill_roots:
        for entry in sorted(skill_root.iterdir()):
            if entry.is_dir() and (entry / 'SKILL.md').is_file():
                installed_skills.append(entry.name)
                written_files.extend(_install_skill_dir(entry, skills_dest, packaging))

    installed_agents: list[str] = []
    for agent_file in sorted(agents_src.glob('*.md')):
        if not agent_file.is_file():
            continue
        text = files.read_input(agent_file).replace('\r\n', '\n')
        dst_file = agents_dest / agent_file.name
        files.write_text(dst_file, transform_markdown(text, packaging))
        installed_agents.append(agent_file.name)
        written_files.append(dst_file)

    return InstallResult(
        host=host.name,
        target=target_root,
        skills_dir=skills_dest,
        agents_dir=agents_dest,
        skills=tuple(installed_skills),
        agents=tuple(installed_agents),
        files=tuple(written_files),
    )


def register(commands, common):
    """Register `anomaly host install <host> [--target <dir>]`."""
    command = commands.add_parser('host', help='install host-ready skills and agents for an AI runtime host')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    install = actions.add_parser(
        'install',
        parents=[common],
        help='install host-ready skills and agents into a target directory',
    )
    install.add_argument('host_name', metavar='host', help='target AI runtime host (claude, antigravity, codex)')
    install.add_argument('--target', help='destination base folder (default: user home directory)')
    install.set_defaults(handler=run_install)


def run_install(args, environ):
    """CLI handler for `anomaly host install`."""
    plugin_root = paths.resolve_plugin_root(None, environ)
    result = install_host(args.host_name, target=args.target, plugin_root=plugin_root)
    print(f'installed {result.host}: {len(result.skills)} skills -> {result.skills_dir}, '
          f'{len(result.agents)} agents -> {result.agents_dir}')
    return 0
