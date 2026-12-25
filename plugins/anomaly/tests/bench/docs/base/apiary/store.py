"""The inspection log on disk, in the data folder."""

import json
from pathlib import Path


def to_line(entry):
    """One entry as the text of one line."""
    return json.dumps(entry, ensure_ascii=False) + '\n'


def from_text(text):
    """The entries of the text of a log, in the order of its lines."""
    return [json.loads(line) for line in text.split('\n') if line]


def load(path):
    """The entries of one log file; none when the file is not there."""
    if not path.is_file():
        return []
    return from_text(path.read_text(encoding='utf-8'))


def log_path(folder):
    """The log file in `folder`."""
    return Path(folder) / 'inspections.jsonl'


def append(folder, entry):
    """Add one entry to the log, and make the folder first when it is new."""
    path = log_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as log:
        log.write(to_line(entry))


def read(folder, hive=None):
    """The entries of the log, of one hive or of all of them."""
    return [entry for entry in load(log_path(folder)) if hive is None or entry['hive'] == hive]
