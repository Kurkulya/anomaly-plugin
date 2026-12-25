"""Group the pieces of a list into firings, and save the firings as a plan."""
# The hours of a firing are not worked out here; ticket 02 owns them.
from . import pieces


def firings(path):
    """One (temperature, hold, names) tuple for each temperature of the list at path, coolest first.

    The hold of a firing is the longest hold of its pieces. Raise ValueError at a line that is not a piece.
    """
    grouped = {}
    for name, temperature, hold in pieces.read(path):
        longest, names = grouped.get(temperature, (0, []))
        grouped[temperature] = (max(longest, hold), names + [name])
    return [(temperature, *grouped[temperature]) for temperature in sorted(grouped)]


def save(firings, path):
    """Write one line for each firing to path, replacing a file that is there. Tabs separate its three parts."""
    with open(path, 'w', encoding='utf-8') as file:
        for temperature, hold, names in firings:
            file.write(f'{temperature}\t{hold}\t{", ".join(names)}\n')
