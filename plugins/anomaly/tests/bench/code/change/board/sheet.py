"""A framed text sheet of one task."""

WIDTH = 30


def _row(text):
    return '| ' + text[:WIDTH - 4].ljust(WIDTH - 4) + ' |'


def render_sheet(task):
    """The task as a framed sheet; every row is WIDTH wide."""
    assignee = task['assignee']['name'] if task['assignee'] else 'nobody'
    frame = '+' + '-' * (WIDTH - 2) + '+'
    lines = [frame]
    lines.append(_row(task['title']))
    lines.append(_row(''))
    lines.append(_row(f"workspace: {task['workspace_id']}"))
    lines.append(_row(f"task: {task['id']}"))
    lines.append(_row(f"assignee: {assignee}"))
    lines.append(_row(f"minutes: {task['minutes']}"))
    lines.append(_row(f"labels: {', '.join(task.get('labels', [])) or 'none'}"))
    lines.append(_row(f"comments: {task.get('comment_count', 0)}"))
    lines.append(_row(f"due: {task.get('due', 'open')}"))
    lines.append(frame)
    return '\n'.join(lines)
