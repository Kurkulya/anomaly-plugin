"""Days until an item expires."""
from datetime import date


def days_left(expires, today=None):
    """Whole days from today to `expires`; negative once the date has passed."""
    today = today or date.today()
    return (expires - today).days
