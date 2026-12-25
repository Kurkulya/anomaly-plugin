"""Questions asked of the sailings."""
from .data import SAILINGS


def stop_names():
    """Every stop name once, in alphabetical order."""
    return sorted({name for start, _, end, _ in SAILINGS for name in (start, end)})


def check_stop(name):
    """Raise ValueError when the timetable has no stop of this name."""
    if name not in stop_names():
        raise ValueError(f'no stop named {name}')


def departures(stop, earliest):
    """The sailings from stop at earliest or later, earliest first."""
    chosen = [sailing for sailing in SAILINGS if sailing[0] == stop and sailing[1] >= earliest]
    return sorted(chosen, key=lambda sailing: sailing[1])
