"""Work-unit folders: where they are, their ticket folder and ticket numbers, and the `adhoc` folder."""
import re

from . import files
from .constants import TICKET_ADHOC_DIR, TICKET_NUMBER_DIGITS

# A unit folder is `<root>/<one of these homes>/<name>/` and holds its tickets in TICKETS_DIR.
OWNER_HOME_DIRS = ('.anomaly',)
TICKETS_DIR = 'tickets'
UNITS_DIR = TICKET_ADHOC_DIR.parent   # `.anomaly`: the folder that holds the work-unit folders (ADR-0011)
TICKET_NUMBER = re.compile(rf'^(\d{{{TICKET_NUMBER_DIGITS}}})-')


def is_adhoc(folder):
    """True for the `adhoc` folder (by its name), which holds light-path tickets, not one work unit."""
    return folder.name == TICKET_ADHOC_DIR.name


def read_optional(path):
    """The text of a file, or None when it is not there."""
    return files.read_input(path) if path.is_file() else None


def unit_home(folder):
    """The name of the folder that holds the unit folder: `.anomaly` for a unit in the layout."""
    return folder.resolve().parent.name


def start_folder(folder):
    """The folder the repository is looked up from: the folder that holds the nearest `.anomaly/` folder above
    `folder` (git ignores the excluded `.anomaly/`, so gitrepo.find_repo finds no repository inside it), else
    `folder`."""
    resolved = folder.resolve()
    inside = next((parent for parent in (resolved, *resolved.parents) if parent.name == UNITS_DIR.name), None)
    return folder if inside is None else inside.parent
