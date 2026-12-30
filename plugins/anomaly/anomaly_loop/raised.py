"""raised: what the parts of `anomaly raised` share, such as the fields of a label row, the reading of a label file and
the lookup of a ticket file.

`raised collect` is in `raised_rows`; `raised label`, `raised batch`, `raised hand-sample` and `raised hand-apply` are
in `raised_label`. The parser is in `raised_cli`; `raised report` and `raised forget-text` are in `raised_report`."""
import json
import re
from pathlib import Path

from . import constants, files, privacy, ticket
from .constants import (METRICS_FILE, RAISED_CAUSES, RAISED_ORIGINS, RAISED_PENDING_LABELS_FILE, RAISED_PROJECT_DIR,
                        TICKET_NUMBER_DIGITS)

UNIT_NAME = re.compile(r'\w[\w.-]*')
NUMBER = rf'\d{{{TICKET_NUMBER_DIGITS}}}'
# the runner prompt wording `Ticket: <path>` gives the unit and the ticket number
RUNNER_TICKET = re.compile(rf'Ticket:\s*\S*?[\\/]\.anomaly[\\/](?P<unit>{UNIT_NAME.pattern})[\\/]tickets[\\/]'
                           rf'(?P<ticket>{NUMBER})-')
LABEL_FIELDS = frozenset(('id', 'kind', 'value', 'by', 'model', 'confidence', 'evidence', 'alt'))
LABEL_VALUES = {'cause': RAISED_CAUSES, 'origin': RAISED_ORIGINS}


def holds_text(row):
    """True for a stored row not split yet: it still holds its text (it has a `problem`)."""
    return 'problem' in row


def name_of(value):
    """The value when it is a text that is safe as a folder name of a unit, else ''."""
    return value if isinstance(value, str) and UNIT_NAME.fullmatch(value) else ''


def unit_folder(cwd, unit):
    """The folder of the unit `unit` in the project folder `cwd`."""
    return Path(cwd) / '.anomaly' / unit


def ticket_file(unit_dir, number):
    """The first ticket file `<number>-*.md` of the unit folder, or None."""
    return ticket.find_blocker(unit_dir / 'tickets', number)


def row_ticket_key(row, folders):
    """`(cwd, unit, number)` of a stored row: the project folder of its session in `folders`, its safe unit name and
    its ticket number of NUMBER digits; None when any of the three is missing or wrong."""
    cwd, unit, number = folders.get(row.get('session')), name_of(row.get('unit')), row.get('ticket')
    return (cwd, unit, number) if cwd and unit and re.fullmatch(NUMBER, str(number)) else None


def metric_rows(home):
    """The rows of `metrics.jsonl` of home; [] when the file cannot be read."""
    try:
        return files.load_lines(home / METRICS_FILE)
    except (OSError, files.RecordError):
        return []


def session_folders(home, rows=None):
    """session id -> `cwd_first` of its metrics row (the first row of a session) of `rows` (default: the metrics rows
    of home); {} when the file cannot be read."""
    rows = metric_rows(home) if rows is None else rows
    folders = {}
    for row in rows:
        if isinstance(row.get('cwd_first'), str) and row['cwd_first']:
            folders.setdefault(row.get('session_id'), row['cwd_first'])
    return folders


def pending_row(raw):
    """The label row of a pending line, or None when the line is not a valid one: a JSON object of known fields with
    text values, a kind and a value of its list, a giver of `model` or `hand`, and no text the privacy check refuses."""
    try:
        row = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(row, dict) or not set(row) <= LABEL_FIELDS or not all(isinstance(one, str) for one in row.values()):
        return None
    if not row.get('id') or row.get('value') not in LABEL_VALUES.get(row.get('kind'), ()) \
            or row.get('by') not in ('model', 'hand'):
        return None
    try:
        for key, one in row.items():
            privacy.check_text('raised collect', key, one)
    except files.RecordError:
        return None
    return row


def home_has(row, raw, known, same):
    """True when the label file already holds the pending label `row` (its line `raw`): a model row when `known`, the
    `(id, kind)` of the model labels of the file, holds its id and kind; a hand row when `same`, the lines of the file,
    holds its line."""
    return (row['id'], row['kind']) in known if row['by'] == 'model' else raw in same


def pending_file(folder):
    """The pending label file of the project folder `folder`."""
    return Path(folder) / RAISED_PROJECT_DIR / RAISED_PENDING_LABELS_FILE


def read_label_rows(path):
    """`(raw line, row)` for each line of a label file, the text file or the findings file, the row None when the line
    is no JSON object; [] when the file is missing. A file that cannot be read raises OSError or RecordError."""
    try:
        text = files.read_input(path, keep_bom=True)
    except FileNotFoundError:
        return []
    lines = text.split('\n')
    if lines[-1] == '':
        lines.pop()
    rows = []
    for raw in lines:
        try:
            row = json.loads(raw)
        except ValueError:
            row = None
        rows.append((raw, row if isinstance(row, dict) else None))
    return rows


def model_keys(rows, giver='model'):
    """The `(id, kind)` of each label row of `rows` given by `giver` (`model` or `hand`)."""
    return {(row.get('id'), row.get('kind')) for _, row in rows if row and row.get('by') == giver}


def hold(stack, lock, command='raised label'):
    """Hold the lock file `lock` until `stack` closes; a lock that another run still holds after the wait refuses
    the command `command` with the lock path named, before anything is written."""
    if not stack.enter_context(files.file_lock(lock, constants.METRICS_LOCK_WAIT_SECONDS,
                                               constants.METRICS_LOCK_STALE_SECONDS)):
        raise files.RecordError(f'{command}: another run holds {lock}; nothing was written')


def place_text(path, line):
    """The `<path>:<line>` text of a place, the one the `place` fingerprint is made of."""
    return f'{path}:{line}'


def place(row):
    return place_text(row.get('path'), row.get('line'))
