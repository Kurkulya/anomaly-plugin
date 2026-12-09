"""How the rest of the package reaches the store."""

from board import store


def fetch(workspace_id, task_id):
    """The task of the workspace, or None."""
    return store.get_task(workspace_id, task_id)


def put(workspace_id, task_id, title):
    """Store a task with the given title."""
    return store.add_task(workspace_id, task_id, title)
