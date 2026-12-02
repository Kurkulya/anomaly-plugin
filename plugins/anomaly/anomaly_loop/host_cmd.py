"""Install host-ready skills and agents for a supported AI runtime host (ADR-0055, D-7, D-10)."""
import os
from dataclasses import dataclass
from pathlib import Path
import tempfile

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


def _is_link(path: Path) -> bool:
    """Return True when `path` is a symlink (or NTFS junction on Windows)."""
    return path.is_symlink() or (hasattr(os.path, 'isjunction') and os.path.isjunction(path))


def _ensure_within(path: Path, base_resolved: Path, label: str) -> Path:
    """Return `path.resolve()` after verifying it stays inside `base_resolved`."""
    resolved = path.resolve()
    if not resolved.is_relative_to(base_resolved):
        raise paths.PathError(f'{label} {path} escapes {base_resolved}')
    return resolved


def _reject_symlinks_under(path: Path, base: Path, label: str) -> None:
    """Reject symlinks on `path` and every ancestor strictly below `base`."""
    current = path
    while current != base:
        if _is_link(current):
            raise paths.PathError(f'{label} {current} must not be a symlink')
        parent = current.parent
        if parent == current:
            break
        current = parent


def _write_atomic_bytes(dst_file: Path, data: bytes, target_root: Path, target_resolved: Path) -> None:
    """Verify destination confinement and symlinks, then write `data` atomically via an unpredictable temp file."""
    _ensure_within(dst_file, target_resolved, 'destination file')
    _reject_symlinks_under(dst_file, target_root, 'destination path')
    dst_file.parent.mkdir(parents=True, exist_ok=True)
    _ensure_within(dst_file.parent, target_resolved, 'destination folder')
    _reject_symlinks_under(dst_file.parent, target_root, 'destination folder')
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='wb',
            dir=dst_file.parent,
            prefix=f'.{dst_file.name}.',
            suffix='.tmp',
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(data)
        if _is_link(dst_file):
            raise paths.PathError(f'destination file {dst_file} must not be a symlink')
        os.replace(tmp_path, dst_file)
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def _install_skill_dir(
    skill_src: Path,
    skills_dest: Path,
    packaging: PackagingSpec,
    root_resolved: Path,
    target_root: Path,
    target_resolved: Path,
) -> list[Path]:
    """Install one skill folder and all its sibling/nested files with LF newlines."""
    written: list[Path] = []
    dest_root = skills_dest / skill_src.name
    _ensure_within(dest_root, target_resolved, 'skill destination')
    _reject_symlinks_under(dest_root, target_root, 'skill destination')
    for src_file in sorted(skill_src.rglob('*')):
        if '__pycache__' in src_file.parts:
            continue
        if _is_link(src_file):
            raise paths.PathError(f'source file {src_file} must not be a symlink')
        if not src_file.is_file():
            continue
        _ensure_within(src_file, root_resolved, 'source file')
        rel = src_file.relative_to(skill_src)
        dst_file = dest_root / rel
        if src_file.suffix.lower() == '.md':
            text = files.read_input(src_file).replace('\r\n', '\n')
            content = transform_markdown(text, packaging) if rel == Path('SKILL.md') else text
            _write_atomic_bytes(dst_file, content.encode('utf-8'), target_root, target_resolved)
        else:
            _write_atomic_bytes(dst_file, src_file.read_bytes(), target_root, target_resolved)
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

    if plugin_root is not None and not str(plugin_root).strip():
        raise paths.PathError('plugin root cannot be blank')
    if target is not None and not str(target).strip():
        raise paths.PathError('target directory cannot be blank')

    root = paths.DEFAULT_PLUGIN_ROOT if plugin_root is None else paths.expand(plugin_root)
    root_resolved = root.resolve()
    core_skills = root / 'skills'
    agents_src = root / 'agents'
    _ensure_within(core_skills, root_resolved, 'skills source')
    _ensure_within(agents_src, root_resolved, 'agents source')
    _reject_symlinks_under(core_skills, root, 'skills source')
    _reject_symlinks_under(agents_src, root, 'agents source')
    if not core_skills.is_dir() or not agents_src.is_dir():
        raise paths.PathError(f'plugin root {root} must contain skills/ and agents/')

    target_root = Path.home() if target is None else paths.expand(target)
    target_resolved = target_root.resolve()
    skills_dest = target_root / packaging.skills_dir
    agents_dest = target_root / packaging.agents_dir
    _ensure_within(skills_dest, target_resolved, 'skills destination')
    _ensure_within(agents_dest, target_resolved, 'agents destination')
    _reject_symlinks_under(skills_dest, target_root, 'skills destination')
    _reject_symlinks_under(agents_dest, target_root, 'agents destination')

    skill_roots = [core_skills]
    for extra_rel in packaging.extra_skills_dirs:
        extra_dir = root / extra_rel
        _ensure_within(extra_dir, root_resolved, 'extra skills directory')
        _reject_symlinks_under(extra_dir, root, 'extra skills directory')
        if extra_dir.is_dir():
            skill_roots.append(extra_dir)

    installed_skills: list[str] = []
    written_files: list[Path] = []
    for skill_root in skill_roots:
        for entry in sorted(skill_root.iterdir()):
            if _is_link(entry):
                raise paths.PathError(f'source skill {entry} must not be a symlink')
            if entry.is_dir():
                skill_md = entry / 'SKILL.md'
                if _is_link(skill_md):
                    raise paths.PathError(f'source file {skill_md} must not be a symlink')
                if skill_md.is_file():
                    installed_skills.append(entry.name)
                    written_files.extend(
                        _install_skill_dir(entry, skills_dest, packaging, root_resolved, target_root, target_resolved)
                    )

    installed_agents: list[str] = []
    for agent_file in sorted(agents_src.glob('*.md')):
        if _is_link(agent_file):
            raise paths.PathError(f'source agent {agent_file} must not be a symlink')
        if not agent_file.is_file():
            continue
        _ensure_within(agent_file, root_resolved, 'source agent')
        text = files.read_input(agent_file).replace('\r\n', '\n')
        dst_file = agents_dest / agent_file.name
        _write_atomic_bytes(
            dst_file,
            transform_markdown(text, packaging).encode('utf-8'),
            target_root,
            target_resolved,
        )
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
    """Register `anomaly host install <host> [--target <dir>] [--plugin-root <dir>]`."""
    command = commands.add_parser('host', help='install host-ready skills and agents for an AI runtime host')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    install = actions.add_parser(
        'install',
        parents=[common],
        help='install host-ready skills and agents into a target directory',
    )
    install.add_argument('host_name', metavar='host', help=f'target AI runtime host ({_installable_hosts()})')
    install.add_argument('--target', help='destination base folder (default: user home directory)')
    install.add_argument('--plugin-root', dest='plugin_root',
                         help=f'the plugin folder (default: env {paths.PLUGIN_ROOT_ENV}, then the installed plugin folder)')
    install.set_defaults(handler=run_install)


def run_install(args, environ):
    """CLI handler for `anomaly host install`."""
    plugin_root = paths.resolve_plugin_root(args.plugin_root, environ)
    result = install_host(args.host_name, target=args.target, plugin_root=plugin_root)
    print(f'installed {result.host}: {len(result.skills)} skills -> {result.skills_dir}, '
          f'{len(result.agents)} agents -> {result.agents_dir}')
    return 0
