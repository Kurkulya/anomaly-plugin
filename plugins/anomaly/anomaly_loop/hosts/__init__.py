"""Registry of AI runtime host integrations."""
from . import antigravity, base, claude, generic

HOSTS = {
    claude.HOST.name: claude.HOST,
    antigravity.HOST.name: antigravity.HOST,
    generic.HOST.name: generic.HOST,
}


def get_host(name: str | None) -> base.Host:
    """Return the registered Host for `name`, falling back to generic for unknown hosts."""
    key = (name or '').strip().lower()
    return HOSTS.get(key, generic.HOST)
