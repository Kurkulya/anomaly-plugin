"""Comments on tasks. A comment belongs to the workspace of its task."""

_COMMENTS = []


def add_comment(workspace_id, task_id, text):
    """Store a comment on a task of the workspace."""
    _COMMENTS.append({'workspace_id': workspace_id, 'task_id': task_id, 'text': text})


def comments_of(workspace_id, task_id):
    """The comments on one task of the workspace."""
    return [item['text'] for item in _COMMENTS
            if item['workspace_id'] == workspace_id and item['task_id'] == task_id]
