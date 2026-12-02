"""Registry of AI runtime host integrations."""
from pathlib import Path

from . import antigravity, base, claude, codex, generic

HOSTS = {
    claude.HOST.name: claude.HOST,
    antigravity.HOST.name: antigravity.HOST,
    codex.HOST.name: codex.HOST,
    generic.HOST.name: generic.HOST,
}


def get_host(name: str | None) -> base.Host:
    """Return the registered Host for `name`, falling back to generic for unknown hosts."""
    key = (name or '').strip().lower()
    return HOSTS.get(key, generic.HOST)


def extra_skill_dirs(plugin_root: str | Path) -> tuple[Path, ...]:
    """Return extra skill directories declared in `packaging.extra_skills_dirs` across registered hosts."""
    root = Path(plugin_root)
    root_resolved = root.resolve()
    seen: list[Path] = []
    for host in HOSTS.values():
        if host.packaging is None:
            continue
        for rel in host.packaging.extra_skills_dirs:
            candidate = root / rel
            if not candidate.resolve().is_relative_to(root_resolved):
                continue
            if candidate not in seen:
                seen.append(candidate)
    return tuple(seen)
