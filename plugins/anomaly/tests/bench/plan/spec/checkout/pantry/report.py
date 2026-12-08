"""A text report of the stock."""
from pantry.expiry import days_left, is_soon


def soon_lines(items, today=None):
    """One line for each item that expires soon; `items` is a list of (name, date) pairs."""
    return [f"{name}: {days_left(expires, today)} days" for name, expires in items if is_soon(expires, today)]
