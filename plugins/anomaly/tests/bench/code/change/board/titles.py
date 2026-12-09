"""Checks on the title a user types."""

import re

_PLAIN = re.compile(r'^(\w+\s?)+$')


def is_plain(title):
    """True when the title holds only words and single spaces."""
    return _PLAIN.match(title) is not None
