"""Numbers worked out from inspections."""


def tally(entries):
    """The total of brood frames of these inspections."""
    return sum(entry['brood'] for entry in entries)
