"""The log of each night: one text file per night, one note per line."""
from pathlib import Path


def _log_path(folder, night):
    return Path(folder) / f'{night.isoformat()}.txt'


def add_note(folder, night, text):
    """Add one note to the log of a night; line breaks become spaces, a blank note is kept as an empty line."""
    with _log_path(folder, night).open('a', encoding='utf-8') as log:
        log.write(' '.join(text.split()) + '\n')


def read_notes(folder, night):
    """The notes of a night, oldest first. A night that nobody wrote about has no log file and no notes."""
    try:
        return _log_path(folder, night).read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:
        return []
