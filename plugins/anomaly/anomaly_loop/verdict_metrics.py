"""The metric registry of an experiment (ADR-0002), with its sighting windows and ticket sides.

Metric registry. An experiment names exactly one primary metric and one guard, each a name from
METRIC_NAMES (case and outer spaces do not matter; anything else is refused):
  - `weighted tokens`, `active minutes`, `interrupts`, `denials`: the trend metrics of one session
    (trends.METRICS), compared over sessions by the statistic trends.METRICS gives each (median or mean);
  - `weighted tokens without security`: a session's weighted tokens less the entries (in `tokens_by_agent`)
    of `anomaly:security` and of the agent that holds the security lens (the `reviewers.security` line of the
    `reviewers` port resolved from the context's home), both when they differ, by the statistic of weighted
    tokens, so a switch-over leaves the new coverage out (ADR-0013); ports that cannot be read stop the metric. Registered here only, not a digest trend;
  - `active minutes per merged ticket`: a session's `active_min` divided by the distinct merged
    tickets of the work-unit `build` lines the session wrote (a build line is written after the
    merge), by the rule of `unit_report.merged_tickets`: a repeated build of a ticket
    counts once, and a light-path build in a unit with no ticket number counts as one. By the
    statistic of active minutes. A session with no merged ticket has no value: it is left out, never
    read as 0. Registered here only, not a digest trend;
  - `fix rounds per ticket`: the mean `fix_rounds` of the merged tickets of the work-unit `build` lines
    (unit_report.merged_counts: of a ticket, the line that ended last counts). Its sides hold tickets, not sessions
    (see Ticket sides); a ticket without a count is left out, never read as 0. Registered here only, not a digest
    trend;
  - `model-weighted tokens per dispatch <agent>`, for any agent name (kept in its case): the agent's
    `model_weighted_by_agent` (each API call's weighted tokens times its model's factor,
    constants.MODEL_FACTORS) divided by its `subagents.by_type` count, by the statistic of weighted
    tokens. A session without a dispatch of the agent, with a call of the agent on a model with
    no factor (`unknown_model_by_agent`), or with a spawn without `.meta.json` (`skipped_spawns`,
    whose dispatch count is short) has no value: it is skipped, never read as 0; verify counts
    the second and third kinds, a session of both as the third. Resolved by name in resolve_metric, so it is not in REGISTRY;
  - `sightings since the fix`: the anomaly's own sightings, for a batch experiment those of every
    member, a closed one too (ADR-0031) (the rare-event primary, judged by recurrence), and `<category> sightings`
    for each category (e.g. `rework sightings`,
    `late-catch sightings`): sightings of problems of that category. Sightings are rare, so they are
    compared as a rate: sightings per session.
User corrections and review misses reach the backlog as rework and late-catch sightings, so those
two are the usual guards; both are watched by the quality alarm (ADR-0054), not judged per experiment. For every metric fewer is better.

A guard must be one of QUALITY_GUARDS and differ from the metric (experiment_metrics, checked when
assess drafts an experiment and when calibrate declares one).

Sighting windows. The backlog only knows sightings from its first sighting on: a window that starts
before the earliest sighting of any anomaly reads as unknown, not as zero. A fix can therefore be
judged on a sighting metric only from first_judgeable_fix_day on (the backlog's start plus
BASELINE_DAYS); before that, an experiment that would be inconclusive says the backlog does not
cover the baseline.

Ticket sides (`fix rounds per ticket`). The days are those of trends.fix_window_days. Before holds the tickets
merged in the BASELINE_DAYS days before the fix day; after holds the tickets merged since, of a unit whose lines
all have a readable date after the fix day. Any other ticket, and one without a readable date, is on neither side.
The experiment's kind and skill do not filter tickets. The value of a side is the mean over its counted tickets (n),
and chance alone shuffles whole work units between the sides. With fewer than VERDICT_MIN_TICKETS counted tickets or
VERDICT_MIN_UNITS units that hold them on a side, the reading is unknown and real_change is not asked. The `tickets:`
line (verdict.tickets_line) shows the share with 2 or more fix rounds and the median changed lines of each side.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import chain
from statistics import fmean

from . import ports, records, trends, unit_report
from .constants import (BASELINE_DAYS, CATEGORIES, QUALITY_GUARDS, REVIEWERS_KEY, SECURITY_LENS, SECURITY_REVIEWER,
                        VERDICT_MIN_TICKETS, VERDICT_MIN_UNITS)
from .files import RecordError

SIGHTINGS_SINCE_FIX = 'sightings since the fix'
TIME, TOKENS = 'active minutes', 'weighted tokens'
TOKENS_WITHOUT_SECURITY = 'weighted tokens without security'
MINUTES_PER_TICKET = 'active minutes per merged ticket'
FIX_ROUNDS_PER_TICKET = 'fix rounds per ticket'
TICKETS_UNDER_LIMIT = f'fewer than {VERDICT_MIN_TICKETS} tickets or {VERDICT_MIN_UNITS} units on a side'
PER_DISPATCH = 'model-weighted tokens per dispatch'   # the metric name is this and an agent name
TOKEN_NAMES = (TOKENS, TOKENS_WITHOUT_SECURITY)   # read with active minutes beside them; shown shortened


# ---------- the metric registry ----------

@dataclass(frozen=True)
class Metric:
    """A registered metric with the `statistic` (median or mean) of its window: a trend metric's is
    copied from trends.METRICS, a sighting metric's is the mean (the rate). `samples(context, anomaly,
    rows, days)` gives the trends.Window of the sessions `rows` that started in the window `days`
    (first day, last day), and `read` turns it into the window's trends.Sample. `per_session` is True
    for a metric read from each session's row. `per_ticket` is True for one read from merged tickets: it has no
    `samples`, verdict.ticket_reading reads it. A metric that is neither counts sightings. Fewer is better."""
    name: str
    statistic: object
    samples: object
    per_session: bool
    per_ticket: bool = False

    def read(self, context, anomaly, rows, days):
        return trends.sample(self.statistic, self.samples(context, anomaly, rows, days))


def row_metric(measure):
    return lambda context, anomaly, rows, days: trends.Window(trends.measured(rows, measure))


def security_agent(context):
    """The agent that holds the security lens: the `reviewers.security` line of the `reviewers` port resolved from
    the context's home, else the core security reviewer (also with no context). Ports that cannot be read raise
    from ports.resolve, which stops the metric."""
    if context is None:
        return SECURITY_REVIEWER
    line = ports.port(ports.resolve(context.home), REVIEWERS_KEY, SECURITY_LENS)
    return line.values[0] if line.stack == SECURITY_LENS else SECURITY_REVIEWER


def tokens_without_security(context, anomaly, rows, days):
    """The trends.Window of `weighted tokens without security` over the sessions `rows`, less the entries of
    `anomaly:security` and of security_agent(context) when they differ; ports that cannot be read stop the metric."""
    agent = security_agent(context)
    return trends.Window(trends.measured(rows, lambda row: weighted_without_security(row, agent)))


def weighted_without_security(row, agent=SECURITY_REVIEWER):
    """A row's weighted tokens less the entries of the security reviewer and of `agent` (when it differs) in
    `tokens_by_agent` (keyed by the transcript's attributionAgent; security_agent names `agent`); a row without
    those entries, or without the table, keeps its whole weighted tokens: measure writes the table on every row,
    so no entry means no security tokens.
    An explicit `None` capability value stays unobserved (None)."""
    total = trends.weighted_tokens(row)
    if total is None:
        return None
    if 'tokens_by_agent' in row and row['tokens_by_agent'] is None:
        return None
    table = row.get('tokens_by_agent')
    security = 0
    for held in {SECURITY_REVIEWER, agent}:
        if not (isinstance(table, dict) and held in table):
            continue
        bucket = table[held]
        if bucket is None or (isinstance(bucket, dict) and 'weighted' in bucket and bucket['weighted'] is None):
            return None
        security += (records.number(bucket.get('weighted')) if isinstance(bucket, dict) else None) or 0
    return total - security


def merged_by_session(home):
    """Session id -> how many distinct merged tickets the work-unit lines in home give the session: per
    unit (feature), unit_report.merged_tickets of the session's lines, with the unit ad-hoc by all its lines."""
    counts = Counter()
    for lines in unit_report.lines_by_unit(home).values():
        adhoc, sessions = unit_report.is_adhoc(lines), {}
        for line in lines:
            sessions.setdefault(line.get('session'), []).append(line)
        for session, held in sessions.items():
            counts[session] += len(unit_report.merged_tickets(held, adhoc))
    return counts


def minutes_per_ticket(context, anomaly, rows, days):
    """The trends.Window of `active minutes per merged ticket` over the sessions `rows`: each one's active
    minutes divided by its merged_by_session in the context's home; a session with none has no value."""
    tickets = merged_by_session(context.home)

    def measure(row):
        merged, minutes = tickets.get(row.get('session_id')), trends.active_minutes(row)
        return None if not merged or minutes is None else minutes / merged
    return trends.Window(trends.measured(rows, measure))


def ticket_sides(home, fix_day, today):
    """(before, since): for each side one list per work unit of its unit_report.MergedTicket records on that side
    (Ticket sides in the module doc)."""
    (first, last), (start, end) = trends.fix_window_days(fix_day, today)
    before, since = [], []
    for lines in unit_report.lines_by_unit(home).values():
        days = (line.get('date') for line in lines)   # every line: a recovered one can be appended at the end
        new = all(records.is_date(day) and date.fromisoformat(day) > fix_day for day in days)
        tickets = unit_report.merged_counts(lines)
        before.append([t for t in tickets if t.day and first <= t.day <= last])
        since.append([t for t in tickets if new and t.day and start <= t.day <= end])
    return before, since


def mean_of_units(units):
    """The mean over all tickets of `units`, each a tuple of its tickets' fix rounds."""
    return fmean(chain.from_iterable(units))


def ticket_samples(side):
    """Two trends.Samples of one side of ticket_sides, with the same value: one with a value per counted ticket
    (n = tickets, shown) and one with a tuple per unit that has any (n = units, tested)."""
    units = tuple(held for unit in side if (held := tuple(t.fix_rounds for t in unit if t.fix_rounds is not None)))
    tickets = trends.sample(fmean, trends.Window(tuple(chain.from_iterable(units))))
    return tickets, tickets._replace(values=units)


def per_agent_number(row, field, agent):
    """The number a row's `field` table (keyed by agent) holds for `agent`, or None."""
    table = row.get(field)
    return records.number(table.get(agent)) if isinstance(table, dict) else None


def dispatches_of(row, agent):
    """How often a row's session dispatched `agent` (`subagents.by_type`), or None without the table."""
    spawns = row.get('subagents')
    return per_agent_number(spawns, 'by_type', agent) if isinstance(spawns, dict) else None


def lacks_factor(row, agent):
    """True when a row's session has a call of `agent` on a model with no factor."""
    return bool(per_agent_number(row, 'unknown_model_by_agent', agent))


def has_spawn_without_meta(row):
    """True when a row has a spawn without `.meta.json` (`skipped_spawns`): measure counts its dispatch as
    `unknown`, but its calls still add to `model_weighted_by_agent`, so the agent's dispatch count is short."""
    return (records.number(row.get('skipped_spawns')) or 0) > 0


def model_weighted_per_dispatch(agent):
    """The measure of a row for the metric `model-weighted tokens per dispatch <agent>`: the agent's
    `model_weighted_by_agent` divided by its dispatches; None (no value, not 0) for a row without a
    dispatch of the agent or without the field (an older row), for a row whose agent had a call on
    a model with no factor (its sum would be short), and for a row with a spawn without `.meta.json`
    (its dispatch count would be short)."""
    def measure(row):
        dispatches, total = dispatches_of(row, agent), per_agent_number(row, 'model_weighted_by_agent', agent)
        if not dispatches or total is None or lacks_factor(row, agent) or has_spawn_without_meta(row):
            return None
        return total / dispatches
    return measure


def skipped_for_model(rows, agent):
    """How many of the sessions `rows` the metric of `agent` leaves out for a call on a model with
    no factor (a session without a dispatch of the agent, or with a spawn without `.meta.json`, is left
    out for that, not counted here)."""
    return sum(bool(dispatches_of(row, agent)) and lacks_factor(row, agent) and not has_spawn_without_meta(row)
               for row in rows)


def skipped_for_spawn(rows, agent):
    """How many of the sessions `rows` that dispatched `agent` (or have calls of it, since a dispatch of a
    spawn without `.meta.json` sits under `unknown`) the metric leaves out for a spawn without `.meta.json`
    (one that also has a call on a model with no factor is counted here, not by skipped_for_model)."""
    return sum(has_spawn_without_meta(row) and (bool(dispatches_of(row, agent))
                                                or per_agent_number(row, 'model_weighted_by_agent', agent) is not None)
               for row in rows)


def sighting_metric(lines_of):
    def samples(context, anomaly, rows, days):
        return sighting_counts(context, lines_of(context, anomaly), rows, days, experiment_kind(anomaly),
                               experiment_skill(anomaly))
    return samples


def own_sightings(context, anomaly):
    """The anomaly's sightings; for a batch experiment, those of every anomaly holding its batch id, a closed one
    too (records.same_batch_id). An anomaly closed as `wontfix` or `stale` (records.LEFT_BATCH) is judged alone, on
    its own sightings only."""
    others = records.same_batch_id(context.anomalies, anomaly)
    if others and anomaly.status in records.LEFT_BATCH:
        others = []
    return [line for member in [anomaly] + others for line in member.sightings]


def category_sightings(category):
    def lines(context, anomaly):
        return [line for a in context.anomalies if a.kind == 'problem' and a.category == category
                for line in a.sightings]
    return lines


STATISTICS = {label: statistic for label, _, statistic in trends.METRICS}   # trend metric -> its statistic
REGISTRY = {metric.name: metric for metric in (
    *(Metric(label, statistic, row_metric(measure), per_session=True)
      for label, measure, statistic in trends.METRICS),
    Metric(TOKENS_WITHOUT_SECURITY, STATISTICS[TOKENS], tokens_without_security, per_session=True),
    Metric(MINUTES_PER_TICKET, STATISTICS[TIME], minutes_per_ticket, per_session=True),
    Metric(FIX_ROUNDS_PER_TICKET, fmean, None, per_session=False, per_ticket=True),
    Metric(SIGHTINGS_SINCE_FIX, fmean, sighting_metric(own_sightings), per_session=False),
    *(Metric(f'{category} sightings', fmean, sighting_metric(category_sightings(category)), per_session=False)
      for category in CATEGORIES),
)}
METRIC_NAMES = (*REGISTRY, f'{PER_DISPATCH} <agent>')   # the last one stands for a metric per agent name


def per_dispatch_agent(name):
    """The agent of a resolved metric name `model-weighted tokens per dispatch <agent>`, else None."""
    return name[len(PER_DISPATCH) + 1:] if name.startswith(f'{PER_DISPATCH} ') else None


def is_token_metric(name):
    """True for a registered tokens metric (TOKEN_NAMES, or one per agent): read with active minutes."""
    return name in TOKEN_NAMES or per_dispatch_agent(name) is not None


def metric_text(name):
    """A metric name with its outer spaces removed and each inner run of spaces made one."""
    return ' '.join(str(name or '').split())


def is_fix_rounds_metric(name):
    """True when `name` is FIX_ROUNDS_PER_TICKET, read as resolve_metric reads a name; never raises."""
    return metric_text(name).lower() == FIX_ROUNDS_PER_TICKET


def resolve_metric(name):
    text = metric_text(name)
    metric = REGISTRY.get(text.lower())
    agent = text[len(PER_DISPATCH) + 1:]   # an agent name keeps its case; only one name is allowed
    if (metric is None and text.lower().startswith(f'{PER_DISPATCH} ') and ' ' not in agent
            and not agent.startswith('<')):   # `<agent>` is the placeholder of the metric list, not a name
        metric = Metric(f'{PER_DISPATCH} {agent}', REGISTRY[TOKENS].statistic,
                        row_metric(model_weighted_per_dispatch(agent)), per_session=True)
    if metric is None:
        raise RecordError(f'unknown metric {name!r}: name exactly one of: {", ".join(METRIC_NAMES)}')
    return metric


def experiment_metrics(label, metric, guard):
    """(metric name, guard name) as registered, for an experiment that is drafted or declared: both
    are registered names, the guard is one of QUALITY_GUARDS and differs from the metric. The one
    check of an experiment's pair, for assess and calibrate; RecordError otherwise."""
    metric, guard = resolve_metric(metric).name, resolve_metric(guard).name
    if metric == guard:
        raise RecordError(f'{label}: the guard must differ from the primary metric')
    if guard not in QUALITY_GUARDS:
        raise RecordError(f'{label}: the guard must be a quality signal, one of: {", ".join(QUALITY_GUARDS)}')
    return metric, guard


def experiment_kind(anomaly):
    return anomaly.experiment.kind if anomaly.experiment is not None else ''


def experiment_skill(anomaly):
    return anomaly.experiment.skill if anomaly.experiment is not None else ''


def is_sighting_metric(name):
    """True for a registered metric that counts sightings (its baseline needs the backlog)."""
    metric = resolve_metric(name)
    return not (metric.per_session or metric.per_ticket)


def backlog_start(context):
    """The day of the earliest sighting of any anomaly, or None when there is none."""
    days = [day for a in context.anomalies for line in a.sightings if (day := records.sighting_day(line))]
    return min(days, default=None)


def first_judgeable_fix_day(context):
    """The first fix day whose BASELINE_DAYS before it the backlog covers, or None without a backlog."""
    began = backlog_start(context)
    return None if began is None else began + timedelta(days=BASELINE_DAYS)


def sighting_counts(context, lines, rows, days, kind, skill=''):
    """The trends.Window of sightings: the distinct sighting lines dated in `days`, each counted
    for the session of `rows` it names (metrics rows are keyed by session, so each session id has
    one slot). A line whose session is not in `rows`
    (it was not measured, or it started outside the window) is left out of the per-session counts
    but still counts in the rate, which is (counts + left out) / sessions. With a kind, a sighting
    from a measured session of another kind is left out of both. With a `skill` (a switch-over,
    whose two sides share their days) only a sighting from a session in `rows` counts: any other
    belongs to the other side, a fall-back, the fix day or no known side, so it is on neither side
    and nothing is left out. The window is not known without sessions, or when it starts before
    the backlog began (backlog_start)."""
    first, last = days
    kinds = {row.get('session_id'): trends.context_session_kind(context, row) for row in context.metrics_rows}
    slots = {}
    for index, row in enumerate(rows):
        slots.setdefault(row.get('session_id'), index)
    counts, left_out = [0] * len(rows), 0
    for line in dict.fromkeys(lines):
        day = records.sighting_day(line)
        session = records.sighting_session(line)
        if day is None or not first <= day <= last or (kind and kinds.get(session, kind) != kind):
            continue
        if skill and session not in slots:
            continue
        if session in slots:
            counts[slots[session]] += 1
        else:
            left_out += 1
    began = backlog_start(context)
    return trends.Window(counts, left_out, bool(rows) and began is not None and first >= began)
