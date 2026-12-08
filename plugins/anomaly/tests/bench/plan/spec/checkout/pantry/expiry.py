"""Days until an item expires."""
from datetime import date

SOON_DAYS = 3


def days_left(expires, today=None):
    """Whole days from today to `expires`; negative once the date has passed."""
    today = today or date.today()
    return (expires - today).days


def is_soon(expires, today=None):
    return 0 <= days_left(expires, today) <= SOON_DAYS
