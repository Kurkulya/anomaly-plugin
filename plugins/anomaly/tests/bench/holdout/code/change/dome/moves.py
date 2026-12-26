"""Moving a booking to another night."""
from dome import bookings


def move(old_night, new_night, telescope, today):
    """Move the booking of `telescope` on `old_night` to `new_night`, for the same member."""
    name = bookings.holder(old_night, telescope)
    if name is None:
        raise ValueError(f'no booking on {old_night}')
    bookings.cancel(old_night, telescope)
    bookings.book(name, new_night, telescope, today)
