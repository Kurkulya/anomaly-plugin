"""Registry of AI runtime host integrations."""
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
