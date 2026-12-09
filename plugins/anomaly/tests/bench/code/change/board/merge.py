"""Joining the labels of two tasks."""


def merged_labels(first, second):
    """The labels of both tasks, once each, in the order they come."""
    seen = {}
    for name in [*first, *second]:
        key = '-'.join(name.split()).lower()
        seen.setdefault(key, name)
    return list(seen.values())
