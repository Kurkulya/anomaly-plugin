"""Adding many members at once, from the list the club's desk keeps."""
from dome import roster


def import_members(text):
    """Add the members of `text`, one `name,joined` line each, the date as YYYY-MM-DD. Blank lines are
    skipped. Raises ValueError for a line without exactly one comma; then nobody is added. Returns the names."""
    rows = []
    for line in text.splitlines():
        if line.strip():
            name, joined = line.split(',')
            rows.append((name.strip(), joined.strip()))
    for name, joined in rows:
        roster.add_member(name, joined)
    return [name for name, _ in rows]
