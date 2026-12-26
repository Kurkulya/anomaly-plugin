"""Booking events. A listener is called with each event until it is unsubscribed."""

_LISTENERS = []


def subscribe(listener):
    _LISTENERS.append(listener)


def unsubscribe(listener):
    _LISTENERS.remove(listener)


def publish(event):
    for listener in list(_LISTENERS):
        listener(event)
