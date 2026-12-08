"""Item names."""

MAX_NAME = 30


def clean_name(name):
    """A name without spaces at its ends, cut to `MAX_NAME` characters."""
    return name.strip()[:MAX_NAME]
