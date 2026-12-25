"""Collecting the events of one piece of work, for the club's activity page."""
from dome import events


def record(action):
    """Run `action` and return the events it published, in order."""
    seen = []
    events.subscribe(seen.append)
    action()
    events.unsubscribe(seen.append)
    return seen
