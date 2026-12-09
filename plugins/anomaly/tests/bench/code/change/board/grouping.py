"""Tasks grouped for the board."""


def minutes_by_person(tasks):
    """The minutes of the tasks per assignee name; a task nobody has counts under `nobody`."""
    totals: dict[str, int | None] = {}
    for task in tasks:
        name = task['assignee']['name'] if task['assignee'] else 'nobody'
        total: int = totals.get(name, 0) + task['minutes']  # type: ignore[operator]
        totals[name] = total
    return totals
