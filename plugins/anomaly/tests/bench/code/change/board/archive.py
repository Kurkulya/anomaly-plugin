"""Tasks that are done and put away."""


def archived_count(tasks):
    """How many of `tasks` are archived."""
    return sum(1 for task in tasks if task.get('archived'))
