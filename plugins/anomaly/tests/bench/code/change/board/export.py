"""Reading a task list that was exported to a file."""


def read_titles(path):
    """The titles of an export file. Its first line must be `id,title`."""
    handle = open(path, encoding='utf-8')
    header = handle.readline().strip()
    if header != 'id,title':
        raise ValueError(f'not an export: {path}')
    titles = [line.split(',', 1)[1].strip() for line in handle if ',' in line]
    handle.close()
    return titles
