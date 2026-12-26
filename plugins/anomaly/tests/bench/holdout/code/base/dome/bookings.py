"""One booking is one telescope on one night."""
from dome import events, limits, roster

_BOOKINGS = {}


def book(name, night, telescope, today):
    """Book a telescope for a member. Raises ValueError for a night before `today`, an unknown member, a taken
    telescope or a member who already holds as many nights as allowed."""
    if night < today:
        raise ValueError(f'{night} is past')
    member = roster.get_member(name)
    if member is None:
        raise ValueError(f'not a member: {name}')
    if (night, telescope) in _BOOKINGS:
        raise ValueError(f'{telescope} is taken on {night}')
    ahead = [held for held, _ in bookings_of(name) if held >= today]
    if len(ahead) >= limits.open_limit(member, today):
        raise ValueError(f'{name} holds too many nights')
    _BOOKINGS[(night, telescope)] = name
    events.publish(('booked', name, night, telescope))


def cancel(night, telescope):
    """Free a telescope on a night; nothing happens when it is free already."""
    name = _BOOKINGS.pop((night, telescope), None)
    if name is not None:
        events.publish(('cancelled', name, night, telescope))


def holder(night, telescope):
    """The name of the member who holds the telescope that night, or None."""
    return _BOOKINGS.get((night, telescope))


def bookings_of(name):
    """The (night, telescope) pairs of a member, oldest first."""
    return sorted(key for key, held_by in _BOOKINGS.items() if held_by == name)


def on_night(night):
    """The (telescope, name) pairs of a night, by telescope."""
    return sorted((telescope, name) for (held, telescope), name in _BOOKINGS.items() if held == night)
