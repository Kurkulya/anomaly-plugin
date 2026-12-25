"""Group the pieces of a list into firings."""
import re

PIECE = re.compile(r'([^,]+),([0-9]+),([0-9]+)')


def firings(path):
    """One (temperature, hold, names) tuple for each temperature of the list at path, coolest first.

    The hold of a firing is the longest hold of its pieces. Raise ValueError at a line that is not a piece.
    """
    grouped = {}
    with open(path, encoding='utf-8') as file:
        for number, line in enumerate(file, 1):
            text = line.strip()
            if not text:
                continue
            match = PIECE.fullmatch(text)
            if not match:
                raise ValueError(f'line {number} is not a piece: {text}')
            name, temperature, hold = match.group(1), int(match.group(2)), int(match.group(3))
            longest, names = grouped.get(temperature, (0, []))
            grouped[temperature] = (max(longest, hold), names + [name])
    return [(temperature, *grouped[temperature]) for temperature in sorted(grouped)]
