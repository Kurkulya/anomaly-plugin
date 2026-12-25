"""The hours of each firing of a saved plan."""
# The hours end with the hold; ticket 03 owns the cooling time.
import re

HEATING = 100  # C an hour, from 0 C
FIRING = re.compile(r'([0-9]+)\t([0-9]+(?:\.[0-9]+)?)\t.+')


def hours(path):
    """The hours of each firing of the plan at path, in the order of the plan.

    Raise ValueError at a line that is not a firing.
    """
    result = []
    with open(path, encoding='utf-8') as file:
        for number, line in enumerate(file, 1):
            text = line.rstrip('\n')
            match = FIRING.fullmatch(text)
            if not match:
                raise ValueError(f'line {number} is not a firing: {text}')
            temperature, hold = float(match.group(1)), float(match.group(2))
            result.append(temperature / HEATING + hold)
    return result
