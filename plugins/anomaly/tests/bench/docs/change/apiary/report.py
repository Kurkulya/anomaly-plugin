"""Numbers worked out from inspections."""


def count_frames(entries):
    """The total of brood frames of these inspections."""
    return sum(entry['brood'] for entry in entries)
