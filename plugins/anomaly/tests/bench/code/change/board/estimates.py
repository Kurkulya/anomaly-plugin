"""Estimates of a task, in minutes."""


def padded(minutes):
    """The estimate with a quarter more time for surprises."""
    return minutes * 1.25


def remaining(estimate, spent):
    """The minutes left of an estimate, never below zero."""
    return max(estimate - spent, 0)
