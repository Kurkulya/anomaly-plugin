"""People who follow a task."""

from board import store


def watchers_of(workspace_id, task_id):
    """The names that follow a task of this workspace. A task of another workspace has none here."""
    task = store.get_task(workspace_id, task_id)
    if task is None:
        return []
    return list(task.get('watchers', []))
