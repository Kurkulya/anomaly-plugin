"""A text report of the stock."""
from pantry.expiry import days_left


def format_row(name, count, expires):
    """One report row: the name, the count and the days left."""
    return f"{name} x{count} ({days_left(expires)} days)"


def report(rows):
    """The report text; `rows` is a list of (name, count, date) triples."""
    return "\n".join(format_row(*row) for row in rows)
