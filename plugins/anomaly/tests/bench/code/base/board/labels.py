"""Label helpers shared by the whole package."""


def slug(name):
    """The key of a label: no edge spaces, spaces turned into dashes, lower case."""
    return '-'.join(name.split()).lower()


def clip(name, limit):
    """`name` cut to `limit` characters, with three dots when it was cut."""
    if len(name) <= limit:
        return name
    return name[:max(limit - 3, 0)] + '...'
