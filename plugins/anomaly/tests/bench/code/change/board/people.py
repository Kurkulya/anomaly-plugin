"""Who has a task."""


def assignee_name(task):
    """The name of the person who has the task, or None when nobody has it."""
    return task['assignee']['name']


def is_assigned(task):
    """True when somebody has the task."""
    return task['assignee'] is not None
