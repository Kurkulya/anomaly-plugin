"""Questions asked of the sailings."""
# A cancelled sailing is listed like any other; notices AC-1 owns the list of cancelled sailings.
from .data import SAILINGS


def stop_names():
    """Every stop name once, in alphabetical order."""
    return sorted({name for start, _, end, _ in SAILINGS for name in (start, end)})


def check_stop(name):
    """Raise ValueError when the timetable has no stop of this name."""
    if name not in stop_names():
        raise ValueError(f'no stop named {name}')


def departures(stop, earliest, destination=None):
    """The sailings from stop at earliest or later, to destination when one is given, earliest first."""
    chosen = [sailing for sailing in SAILINGS
              if sailing[0] == stop and sailing[1] >= earliest and destination in (None, sailing[2])]
    return sorted(chosen, key=lambda sailing: sailing[1])
