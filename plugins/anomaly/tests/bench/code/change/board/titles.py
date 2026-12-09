"""Checks on the slug a user types."""

import re

_SLUG = re.compile(r'^([a-z0-9]+-?)+$')


def is_slug(text):
    """True when the text holds only lower case words joined by single hyphens."""
    return _SLUG.match(text) is not None
