"""The dates of inspections."""

from datetime import date


def check_date(text):
    """The date of `text` as YYYY-MM-DD; ValueError when `text` is not an ISO date."""
    return date.fromisoformat(text).isoformat()
