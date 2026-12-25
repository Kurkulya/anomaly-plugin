"""Read a piece list."""
import re

PIECE = re.compile(r'([^,]+),([0-9]+),([0-9]+)')


def read(path):
    """One (name, temperature, hold) row for each piece of the list at path, in the order of the list.

    Raise ValueError at a line that is not a piece.
    """
    rows = []
    with open(path, encoding='utf-8') as file:
        for number, line in enumerate(file, 1):
            text = line.strip()
            if not text:
                continue
            match = PIECE.fullmatch(text)
            if not match:
                raise ValueError(f'line {number} is not a piece: {text}')
            rows.append((match.group(1), int(match.group(2)), int(match.group(3))))
    return rows
