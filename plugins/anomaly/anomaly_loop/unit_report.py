"""unit_report: the lines of one work unit read back, with its merged tickets, minutes, tokens and list-price dollars.

`read_report` / `unit_report` join the lines of one work unit with the rows of `metrics.jsonl` by session id and write
nothing, not even a commit. A merged ticket is a ticket number on a `build` line (`anomaly:build` writes it after the
merge; `ended` is on every line, so it does not mark a merge). A unit with no ticket number on any line
(an ad-hoc unit) counts a `build` line as its one merged ticket. A ticket's minutes are `ended` minus `started`
of its `build` lines, and a line without a start adds none. Each session counts once, however many tickets
or stages it holds; the per-merged-ticket numbers are the unit total divided by the merged tickets, and
there is no per-ticket token number, because one session holds many tickets. The elapsed minutes run from the
first `build` start to the last `build` end, minus every gap over constants.ELAPSED_GAP_MINUTES with no `build`
line open; the list-price dollars sum the `cost_usd` totals of the priced sessions (display only, no experiment metric).
"""
from datetime import date, datetime
from typing import NamedTuple

from . import files, records, records_lines
from .constants import ELAPSED_GAP_MINUTES, METRICS_FILE, TICKET_TIME_FORMAT, WORKLOG_BUILD_STAGE, WORKLOG_LABEL
from .files import RecordError


def minutes_of(row):
    """Whole minutes from `started` to `ended` of a work-unit line, or None when it lacks either time."""
    if not (records_lines.is_ticket_time(row.get('started')) and records_lines.is_ticket_time(row.get('ended'))):
        return None
    span = datetime.strptime(row['ended'], TICKET_TIME_FORMAT) - datetime.strptime(row['started'], TICKET_TIME_FORMAT)
    return round(span.total_seconds() / 60)


def elapsed_minutes(builds):
    """Minutes from the first `started` to the last `ended` of the `build` lines `builds`, minus every gap over
    ELAPSED_GAP_MINUTES in which no line is open; a line without either time is left out (0 when none has both)."""
    spans = sorted((datetime.strptime(row['started'], TICKET_TIME_FORMAT),
                    datetime.strptime(row['ended'], TICKET_TIME_FORMAT)) for row in builds if minutes_of(row) is not None)
    total, first, last = 0.0, None, None
    for start, end in spans:
        if last is not None and (start - last).total_seconds() > ELAPSED_GAP_MINUTES * 60:
            total += (last - first).total_seconds() / 60
            first = None
        if first is None:
            first, last = start, end
        last = max(last, end)
    return total if first is None else total + (last - first).total_seconds() / 60


def dollars_of(row):
    """The list-price dollars of a metrics row (its `cost_usd` total), or None when it has none."""
    cost = row.get('cost_usd')
    return records.number(cost.get('total')) if isinstance(cost, dict) else None


def is_priced(row):
    """True when a metrics row has list-price dollars (dollars_of) and no call on a model with no price row."""
    return dollars_of(row) is not None and not row['cost_usd'].get('unpriced_calls_by_model')


class UnitReport(NamedTuple):
    """What `read_report` reads of one work unit: its lines, the sessions they hold (each once, with its
    tickets), the merged tickets, the minutes of each `build` line, the sessions with no metrics row, the
    weighted tokens of the measured ones, the elapsed minutes of the `build` lines (elapsed_minutes), the
    list-price dollars of the priced sessions and the count of measured sessions with no price."""
    unit: str
    rows: list
    adhoc: bool
    held: dict
    merged: int
    spans: list
    unmeasured: list
    weighted: float
    elapsed: float
    dollars: float
    unpriced: int

    @property
    def build_minutes(self):
        """The minutes of all `build` lines of the unit; a line without a start adds none."""
        return sum(span or 0 for span in self.spans)


class NoUnitLines(RecordError):
    """read_report of a work unit that has no line in `work-units.jsonl`, as opposed to a file it cannot read."""


def is_adhoc(rows):
    """True when no line of a work unit's lines `rows` names a ticket number: an ad-hoc unit."""
    return all(row.get('ticket') is None for row in rows)


def merged_tickets(rows, adhoc):
    """The distinct merged tickets among lines `rows` of one work unit: the ticket numbers of its `build`
    lines, or, when the unit is `adhoc`, one ticket (None) for any number of `build` lines."""
    return {row.get('ticket') for row in rows
            if row.get('stage') == WORKLOG_BUILD_STAGE and (adhoc or row.get('ticket') is not None)}


class MergedTicket(NamedTuple):
    """One merged ticket of a work unit, as the `build` line that counts for it (merged_counts) has it: the ticket
    number (None for an ad-hoc unit), the date of that line, and its counts. A value the line lacks or stores badly
    is None."""
    ticket: str | None
    day: date | None
    fix_rounds: int | None
    changed_lines: int | None


def merged_counts(rows):
    """A MergedTicket for each merged ticket (merged_tickets) among the lines `rows` of one work unit. Of several
    `build` lines of a ticket the one with the latest `ended` counts: a line with no readable `ended`
    (records_lines.is_ticket_time) ranks before every other, and of equal ones the later in the file counts."""
    def end(row):
        value = row.get('ended')
        return datetime.strptime(value, TICKET_TIME_FORMAT) if records_lines.is_ticket_time(value) else datetime.min

    builds = sorted((row for row in rows if row.get('stage') == WORKLOG_BUILD_STAGE), key=end)   # backfill appends late
    last = {row.get('ticket'): row for row in builds}
    merged = merged_tickets(rows, is_adhoc(rows))

    def count(row, field):
        return row.get(field) if records.is_count(row.get(field)) else None

    return [MergedTicket(ticket, date.fromisoformat(row['date']) if records.is_date(row.get('date')) else None,
                         count(row, 'fix_rounds'), count(row, 'changed_lines'))
            for ticket, row in last.items() if ticket in merged]


def lines_by_unit(home):
    """Work unit (feature) -> its work-unit lines in home, in file order."""
    units = {}
    for line in records_lines.load_work_units(home):
        units.setdefault(line.get('feature'), []).append(line)
    return units


def read_report(home, unit, host=None):
    """The UnitReport of a work unit from `work-units.jsonl` and `metrics.jsonl` in home; a unit with no
    lines raises NoUnitLines, a file that is not UTF-8 RecordError."""
    everything = records_lines.load_work_units(home)
    rows = [row for row in everything if row.get('feature') == unit]
    if not rows:
        units = sorted({row['feature'] for row in everything if isinstance(row.get('feature'), str)})
        raise NoUnitLines(f"{WORKLOG_LABEL}: no lines for work unit {unit}; the units that exist: "
                          f"{', '.join(units) or 'none'}")
    target_host = None if host is None else records_lines.row_host({'host': host})
    measured = {}
    for row in files.load_lines(home / METRICS_FILE):
        row_host = records_lines.row_host(row)
        if row_host is None:
            continue
        if host is not None and row_host != target_host:
            continue
        measured[row.get('session_id')] = row
    return unit_report(unit, rows, measured)


def unit_report(unit, rows, measured):
    """The UnitReport of the work-unit lines `rows` of `unit`, with `measured` the metrics rows by session id."""
    held = {}   # each session of the unit once, with the tickets its lines name
    for row in rows:
        tickets = held.setdefault(row.get('session'), set())
        if row.get('ticket') is not None:
            tickets.add(row['ticket'])
    builds = [row for row in rows if row.get('stage') == WORKLOG_BUILD_STAGE]
    adhoc = is_adhoc(rows)
    merged = len(merged_tickets(rows, adhoc))
    spans = [minutes_of(row) for row in builds]
    unmeasured = [session for session in held if session not in measured]
    weighted = sum(records.number(measured[session].get('weighted')) or 0 for session in held if session in measured)
    found = [measured[session] for session in held if session in measured]
    priced = [row for row in found if is_priced(row)]
    return UnitReport(unit, rows, adhoc, held, merged, spans, unmeasured, weighted, elapsed_minutes(builds),
                      sum(dollars_of(row) for row in priced), len(found) - len(priced))


def elapsed_per_merged(report):
    """The elapsed minutes per merged ticket of a UnitReport, or None when it merged no ticket."""
    return report.elapsed / report.merged if report.merged else None


def weighted_per_merged(report):
    """The weighted tokens per merged ticket of a UnitReport, or None when it merged no ticket."""
    return report.weighted / report.merged if report.merged else None


def unpriced_sessions(report):
    """How many sessions of a UnitReport have no price: a session with no metrics row has none either."""
    return report.unpriced + len(report.unmeasured)


def dollars_per_merged(report):
    """The list-price dollars per merged ticket of a UnitReport, or None when it merged no ticket or none of its
    sessions has a price."""
    without = unpriced_sessions(report)
    return None if not report.merged or without and without == len(report.held) else report.dollars / report.merged


def cost_line(report):
    """The `cost:` line of a UnitReport."""
    cost = f'cost: weighted tokens {report.weighted:,.0f}'
    if report.merged:
        without = unpriced_sessions(report)
        priced = dollars_per_merged(report)
        dollars = 'none' if priced is None else f'{priced:,.2f}'
        if without:
            dollars += f' ({without} of {len(report.held)} sessions without a price)'
        cost += (f', weighted tokens per merged ticket {weighted_per_merged(report):,.0f}'
                 f', minutes per merged ticket {report.build_minutes / report.merged:,.1f}'
                 f', list-price dollars per merged ticket {dollars}'
                 f', elapsed minutes per merged ticket {elapsed_per_merged(report):,.1f}')
    return cost
