"""Line files under home (lens, work-unit, session-kind and usage rows), and the host name of a metrics row.

Line files: `lenses.jsonl` holds {session_id, date, lens, accepted, rejected}, plus `revised` and
`serious` on the lines that have them, and `severity` {first, fix} (D-18);
`session-kinds.jsonl` holds {session_id, kind, set_on}, and the last line per session wins;
`work-units.jsonl` holds {feature, stage, session, date, ended}, one line per pipeline stage run
(`ended` is on every new line; a line from before it has only the first four), plus `started`,
`doc_bytes`, `ticket`, `fix_rounds`, `changed_lines`, `mode`, `lenses` and `call` (on a line `backfill` rebuilt)
on the lines that have them;
`usage.jsonl` holds {date, usd_7d, usage_pct}, one line per `calibrate usage --pct`.
"""
import re
from datetime import datetime
from pathlib import Path

from . import paths, privacy
from .constants import (LENSES_FILE, NAMEABLE_LENSES, REVIEW_MODES, SESSION_KINDS, SESSION_KINDS_FILE,
                        TICKET_NUMBER_DIGITS, TICKET_TIME_FORMAT, WORK_UNITS_FILE)
from .files import RecordError, append_line, load_lines
from .records import is_count, is_date


def row_host(row):
    """Return the normalized lowercase host name of a metrics row: legacy rows without `host`
    read as 'claude'; rows with a blank or non-string explicit `host` return None."""
    if not isinstance(row, dict):
        return None
    if 'host' not in row:
        return paths.DEFAULT_HOST
    host = row.get('host')
    return host.strip().lower() if isinstance(host, str) and host.strip() else None


# ---------- line files ----------

PART_OF_ACCEPTED = {'revised': 'accepted findings whose fix differed from the proposed one',
                    'serious': 'accepted Blocker and High findings'}   # the optional lens counts, each a subset of accepted


def check_part_of_accepted(label, accepted, count, key):
    """Refuse a `key` count (one of PART_OF_ACCEPTED) that is no count of 0 or more, or is more than
    `accepted`: each counts a subset of the accepted findings."""
    if not is_count(count):
        raise RecordError(f'{label}: {key} must be a whole number of 0 or more')
    if count > accepted:
        raise RecordError(f'{label}: {key} {count} is more than accepted {accepted}; {key} counts only '
                          f'{PART_OF_ACCEPTED[key]}')


def lens_record(session_id, day, lens, accepted, rejected, label='a lens line', severity=None, **optional):
    """A lenses.jsonl line; each `optional` count, keyed by PART_OF_ACCEPTED, is written only when given (not None),
    so two-count lines keep their shape. `severity`, the {first, fix} lists (D-18), is stored after the counts only
    when given; the caller checks it (lens.severity_well_formed). `label` starts the error about a wrong optional
    count (the caller's name for the entry)."""
    unknown = optional.keys() - PART_OF_ACCEPTED.keys()
    if unknown:
        raise TypeError(f'lens_record: no optional count {", ".join(sorted(unknown))}')
    if not session_id or not lens or not is_date(day) or not (is_count(accepted) and is_count(rejected)):
        raise RecordError('a lens line needs a session id, a date, a lens name and two counts of 0 or more')
    record = {'session_id': session_id, 'date': day, 'lens': lens, 'accepted': accepted, 'rejected': rejected}
    for key in PART_OF_ACCEPTED:
        if optional.get(key) is not None:
            check_part_of_accepted(label, accepted, optional[key], key)
            record[key] = optional[key]
    if severity is not None:
        record['severity'] = severity
    return record


def append_lens(home, record):
    append_line(Path(home) / LENSES_FILE, record)


def load_lenses(home):
    return load_lines(Path(home) / LENSES_FILE)


def is_ticket_number(value):
    """True for a bare ticket number: TICKET_NUMBER_DIGITS ASCII digits (NN), nothing around them."""
    return isinstance(value, str) and re.fullmatch(rf'[0-9]{{{TICKET_NUMBER_DIGITS}}}', value) is not None


def check_ticket_number(label, value):
    """Refuse a value that is not a bare ticket number (is_ticket_number); `label` names it in the message."""
    if not is_ticket_number(value):
        raise RecordError(f'{label} is {TICKET_NUMBER_DIGITS} ASCII digits (NN), got: {value!r}')


def check_review_mode(mode):
    """Refuse a work-unit mode that is not one of REVIEW_MODES."""
    if mode not in REVIEW_MODES:
        raise RecordError(f'a work-unit mode is one of {", ".join(REVIEW_MODES)}, got: {mode!r}')


def check_lenses(lenses):
    """Refuse a work-unit lenses value that is not `<lens>=<agent>` pairs joined by `,`, each lens one of
    NAMEABLE_LENSES, in that order, each lens once, each agent a single-token identifier (privacy.is_identifier)."""
    pairs = [pair.partition('=') for pair in lenses.split(',')] if isinstance(lenses, str) else []
    names = [lens for lens, _, _ in pairs]
    if (not pairs or any(lens not in NAMEABLE_LENSES or not privacy.is_identifier(agent) for lens, _, agent in pairs)
            or names != [lens for lens in NAMEABLE_LENSES if lens in names]):
        raise RecordError(f'a work-unit lenses is <lens>=<agent> pairs joined by `,` in the order '
                          f'{", ".join(NAMEABLE_LENSES)}, got: {lenses!r}')


def is_ticket_time(value):
    """True for a time in the form a Metrics: line uses (TICKET_TIME_FORMAT)."""
    try:
        datetime.strptime(value, TICKET_TIME_FORMAT)
    except (TypeError, ValueError):
        return False
    return True


def work_unit_record(feature, stage, session, day, *, started=None, ended=None, doc_bytes=None, ticket=None,
                     mode=None, lenses=None, call=None, fix_rounds=None, changed_lines=None):
    """One stage run on a work unit. The names are checked as identifiers by the writer (privacy).
    The measurement fields are additive: a key is written only when its value is given, so a line
    without them is the line this function made before they existed. `lenses` is the agent of each
    swapped review lens, like `security=org-sec`. `call` is the transcript tool_use id
    that `backfill` rebuilt the line from (ADR-0061)."""
    if not feature or not stage or not session or not is_date(day):
        raise RecordError('a work-unit line needs a feature, a stage, a session and a date')
    record = {'feature': feature, 'stage': stage, 'session': session, 'date': day}
    for key, value in (('started', started), ('ended', ended)):
        if value is not None:
            if not is_ticket_time(value):
                raise RecordError(f'a work-unit {key} time is like 2026-10-04 12:00, got: {value!r}')
            record[key] = value
    if doc_bytes is not None:
        if not is_count(doc_bytes):
            raise RecordError(f'a work-unit doc_bytes is a whole number of 0 or more, got: {doc_bytes!r}')
        record['doc_bytes'] = doc_bytes
    if ticket is not None:
        check_ticket_number('a work-unit ticket', ticket)
        record['ticket'] = ticket
    for key, value in (('fix_rounds', fix_rounds), ('changed_lines', changed_lines)):
        if value is not None:
            if not is_count(value):
                raise RecordError(f'a work-unit {key} is a whole number of 0 or more, got: {value!r}')
            record[key] = value
    if mode is not None:
        check_review_mode(mode)
        record['mode'] = mode
    if lenses is not None:
        check_lenses(lenses)
        record['lenses'] = lenses
    if call is not None:
        record['call'] = call
    return record


def work_units_path(home):
    return Path(home) / WORK_UNITS_FILE


def append_work_unit(home, record):
    """Add the line to home's work-units file and return that file's path (for the commit)."""
    path = work_units_path(home)
    append_line(path, record)
    return path


def load_work_units(home):
    return load_lines(work_units_path(home))


def session_kind_record(session_id, kind, set_on):
    if not session_id or kind not in SESSION_KINDS or not is_date(set_on):
        raise RecordError(f'a session kind line needs a session id, a kind ({", ".join(SESSION_KINDS)}) '
                          'and a date')
    return {'session_id': session_id, 'kind': kind, 'set_on': set_on}


def usage_record(day, usd_7d, usage_pct):
    """A usage.jsonl line: the day, the list-price dollars of the week up to it, and the /usage plan percentage."""
    return {'date': day, 'usd_7d': usd_7d, 'usage_pct': usage_pct}


def append_session_kind(home, record):
    append_line(Path(home) / SESSION_KINDS_FILE, record)


def load_session_kinds(home):
    """Session id -> its last valid line."""
    kinds = {}
    for row in load_lines(Path(home) / SESSION_KINDS_FILE):
        if row.get('session_id') and row.get('kind') in SESSION_KINDS:
            kinds[row['session_id']] = row
    return kinds
