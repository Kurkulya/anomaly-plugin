"""Tasks of the board. Every task belongs to one workspace."""

_TASKS = {}


def add_task(workspace_id, task_id, title, minutes=0, assignee=None, watchers=()):
    """Store a task of a workspace. `assignee` is a dict with a `name`, or None when nobody has the task.
    `watchers` is the names that follow the task; none by default."""
    _TASKS[(workspace_id, task_id)] = {
        'id': task_id, 'workspace_id': workspace_id, 'title': title, 'minutes': minutes, 'assignee': assignee,
        'watchers': list(watchers),
    }


def get_task(workspace_id, task_id):
    """The task of this workspace, or None. A task of another workspace is never returned."""
    return _TASKS.get((workspace_id, task_id))
