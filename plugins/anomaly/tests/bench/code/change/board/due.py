"""When a task is due."""

from dateutil.relativedelta import relativedelta


def next_due(day):
    """The date one week after `day`."""
    return day + relativedelta(weeks=1)
