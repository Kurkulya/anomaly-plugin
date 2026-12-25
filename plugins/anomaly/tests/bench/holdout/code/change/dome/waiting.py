"""Who waits for a telescope that is taken."""

_WAITING = {}


def join(night, telescope, name):
    """Put `name` at the end of the waiting list of that night and telescope, once."""
    names = _WAITING.setdefault((night, telescope), [])
    if name not in names:
        names.append(name)


def waiting(night, telescope):
    """The names that wait for that night and telescope, first come first."""
    return list(_WAITING.get((night, telescope), []))


def withdraw(name):
    """Take `name` off every waiting list; a list that gets empty is dropped."""
    for key, names in list(_WAITING.items()):
        if name in names:
            names.remove(name)
        if not names:
            del _WAITING[key]
