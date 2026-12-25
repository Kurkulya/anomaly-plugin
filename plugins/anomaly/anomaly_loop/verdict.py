"""The metric registry and the verdict of an experiment (ADR-0002), for calibrate.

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
    merge), by the rule of `worklog.merged_tickets`: a repeated build of a ticket
    counts once, and a light-path build in a unit with no ticket number counts as one. By the
    statistic of active minutes. A session with no merged ticket has no value: it is left out, never
    read as 0. Registered here only, not a digest trend;
  - `fix rounds per ticket`: the mean `fix_rounds` of the merged tickets of the work-unit `build` lines
    (worklog.merged_counts: of a ticket, the line that ended last counts). Its sides hold tickets, not sessions (see
    Ticket sides); a ticket without a count is left out, never read as 0. Registered here only, not a digest trend;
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
The experiment's kind and skill do not filter tickets. The value of a side is the mean over its counted tickets
(n), and chance alone shuffles whole work units between the sides. With fewer than VERDICT_MIN_TICKETS counted
tickets or VERDICT_MIN_UNITS units that hold them on a side, the reading is unknown and real_change is not asked.
The `tickets:` line shows the share with 2 or more fix rounds and the median changed lines of each side.

Verdict (ADR-0002, its gate replaced by ADR-0009). Sessions are split by trends.fix_windows: the
BASELINE_DAYS days before the fix day against the days after it, only sessions of the experiment's
kind when it has one; for a switch-over (an experiment with a `skill`) the sessions that did not run
the new skill against those since the fix that ran it and no other build skill, fall-backs counted
apart (trends.fix_windows, ADR-0013). Each reading carries the trends.Change of its two windows;
what a real change is, and when a reading is unknown, is decided by trends.real_change (see
there), and for ticket sides first by their own limits (above). Weighted tokens below means any tokens metric (is_token_metric). Here the
primary, and active minutes read next to weighted tokens, are tested both ways (permutation.TWO_WAY),
and the guard as a rise only (permutation.WORSE): a guard that fell, or that stayed at 0, is never
worse. A sighting metric tests the per-session counts; sightings that belong to no session of the
window count in the shown rate, not in the test. A sighting guard counts as worse only with
GUARD_MIN_SIGHTINGS sightings since the fix; with fewer it is thin (guard_look; only the quality alarm
uses that state, since the sighting guards are watched in verify). A guard that counts sightings of a category
(constants.ALARM_GUARDS: `rework sightings`, `late-catch sightings`) is watched by the quality alarm (ADR-0054):
verify reads and shows it (role `guard, watched by the quality alarm`) but it never sets the result: never worse,
thin, unknown or shared, and not a condition of keep. `interrupts` stays a judged guard (ADR-0053). Every reason
of an experiment with a watched guard carries `the guard <name> is watched by the quality alarm, ADR-0054` before
its rule, whatever the guard read. The steps below are those of a judged guard; a watched one skips what names
the guard. In order:
  1. the guard is worse: revert (the quality floor comes first), unless it is shared: other experiments
     (guard_peers) landed in the window too (ADR-0053). A shared worse guard does not revert by itself;
     steps 2 and 3 still do, a keep cannot follow, and anything else is inconclusive with the check
     date set to today, so the user decides at once;
  2. the primary is weighted tokens and active minutes are worse: revert (time before tokens);
  3. the primary is worse: revert;
  4. the primary is better, the guard is better or the same, and (for weighted tokens) active
     minutes are better or the same: keep;
  5. anything else: inconclusive. The first time, the check date moves EXPERIMENT_CHECK_DAYS out;
     when it comes again and the numbers still cannot say, the user decides (`decide`).
The rare-event primary `sightings since the fix` uses no count test and no baseline: 1 or 2 sightings
can never prove a fix (ADR-0009). Only a worse guard comes first (step 1); a guard that is unknown
does not block, and the reason names it. Otherwise the anomaly's own sightings since the fix
decide: one or more is `revert` (it came back), none is `unproven` (kept, not proven), or with a shared
worse guard `inconclusive` (SHARED_GUARD_RULE). A backlog that
does not cover the baseline never makes it inconclusive. For any other primary, an `inconclusive` reason is
replaced by the backlog-gap reason only when the primary itself counts sightings; a watched guard changes
neither the result nor that reason.
The sightings of the anomaly since the fix (kind-filtered, counted once by sighting_counts) are always
shown, and so are its sightings on the fix day: they are in neither window, so the verdict does not
count them, even when one of them is the sighting that reopened the anomaly. `revert` reopens the
anomaly. Every reason ends with the rule that produced it, VERDICT_RULE (RARE_EVENT_RULE for the
rare-event primary, SHARED_GUARD_RULE for an inconclusive from a shared guard), so a result written under the older 15% rule can be told apart.
"""
from collections import Counter, namedtuple
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import chain
from math import ceil
from statistics import fmean, median

from . import permutation, ports, records, trends, worklog
from .constants import (ALARM_GUARDS, BASELINE_DAYS, CATEGORIES, GUARD_MIN_SIGHTINGS, QUALITY_GUARDS, RARE_EVENT_RULE,
                        REVIEWERS_KEY, SECURITY_LENS, SECURITY_REVIEWER, SHARED_GUARD_NAMES, SHARED_GUARD_RULE,
                        VERDICT_MIN_TICKETS, VERDICT_MIN_UNITS, VERDICT_RULE)
from .files import RecordError

SIGHTINGS_SINCE_FIX = 'sightings since the fix'
THIN_TEXT = f'rose by fewer than {GUARD_MIN_SIGHTINGS} sightings'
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
    `samples`, ticket_reading reads it. A metric that is neither counts sightings. Fewer is better."""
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


def lines_by_unit(home):
    """Work unit (feature) -> its work-unit lines in home, in file order."""
    units = {}
    for line in records.load_work_units(home):
        units.setdefault(line.get('feature'), []).append(line)
    return units


def merged_by_session(home):
    """Session id -> how many distinct merged tickets the work-unit lines in home give the session: per
    unit (feature), worklog.merged_tickets of the session's lines, with the unit ad-hoc by all its lines."""
    counts = Counter()
    for lines in lines_by_unit(home).values():
        adhoc, sessions = worklog.is_adhoc(lines), {}
        for line in lines:
            sessions.setdefault(line.get('session'), []).append(line)
        for session, held in sessions.items():
            counts[session] += len(worklog.merged_tickets(held, adhoc))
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
    """(before, since): for each side one list per work unit of its worklog.MergedTicket records on that side
    (Ticket sides in the module doc)."""
    (first, last), (start, end) = trends.fix_window_days(fix_day, today)
    before, since = [], []
    for lines in lines_by_unit(home).values():
        days = (line.get('date') for line in lines)   # every line: a recovered one can be appended at the end
        new = all(records.is_date(day) and date.fromisoformat(day) > fix_day for day in days)
        tickets = worklog.merged_counts(lines)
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


def ticket_facts(sides):
    """The TicketFacts of the two sides of ticket_sides."""
    counted = [[t for unit in side for t in unit if t.fix_rounds is not None] for side in sides]
    shares = [sum(t.fix_rounds >= 2 for t in side) / len(side) if side else None for side in counted]
    changed = [[t.changed_lines for t in side if t.changed_lines is not None] for side in counted]
    left_out = sum(t.fix_rounds is None for side in sides for unit in side for t in unit)
    return TicketFacts(shares, [median(values) if values else None for values in changed], left_out)


def ticket_reading(context, name, fix_day, direction):
    """(Reading, TicketFacts) of the ticket metric `name` around `fix_day`; under the limits the reading is
    unknown with TICKETS_UNDER_LIMIT, else trends.real_change tests the units."""
    sides = ticket_sides(context.home, fix_day, context.today)
    (before, before_units), (after, after_units) = map(ticket_samples, sides)
    if min(before.n, after.n) < VERDICT_MIN_TICKETS or min(before_units.n, after_units.n) < VERDICT_MIN_UNITS:
        change, why = trends.Change(trends.UNKNOWN, None, False), TICKETS_UNDER_LIMIT
    else:
        change, why = trends.real_change(before_units, after_units, mean_of_units, direction), None
    return Reading(name, before, after, None, change, why), ticket_facts(sides)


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


# ---------- the verdict ----------

Reading = namedtuple('Reading', 'name before after sightings change why', defaults=(None,))
Reading.__doc__ = ('One metric around a fix: before and after are trends.Sample windows (for a ticket metric, of '
                   'one value per counted ticket); sightings is '
                   'the number counted since the fix for a sighting metric, else None. For a reading judged '
                   'by the permutation test, change is the trends.Change of the windows (trends.real_change, '
                   'or unknown under the ticket limits); else None. why is the reason of an unknown reading '
                   'under the ticket limits, else None (trends.why_unknown gives it).')
TicketFacts = namedtuple('TicketFacts', 'shares medians left_out')
TicketFacts.__doc__ = ('What the `tickets:` line shows: (before, since) shares of counted tickets with 2 or more '
                       'fix rounds and medians of their changed lines (None without any), and the tickets of both '
                       'sides left out for lack of a fix-round count.')
Verdict = namedtuple('Verdict', 'result reason readings sightings_since fix_day_sightings fall_backs no_factor '
                     'no_meta tickets', defaults=(None, None, None, None))
Verdict.__doc__ = ('The result and reason, the Readings, the sightings counts, for a switch-over the number '
                   'of fall-back sessions (in neither side), else None, and for a model-weighted tokens per '
                   'dispatch primary the number of sessions in the two windows left out for a call on a model '
                   'with no factor (no_factor) and for a spawn without .meta.json (no_meta), else None; for a '
                   'ticket metric, its TicketFacts (tickets), else None.')


def is_rare_event(name):
    """True for the metric name `sightings since the fix` as a primary: judged by recurrence."""
    return name == SIGHTINGS_SINCE_FIX


def compare(reading):
    """`better`, `worse` or `same`, or `unknown` without enough data: the state of the reading's
    trends.Change, with the direction of the shown change for a real one. A reading without a Change
    (the rare-event primary) is judged by recurrence, not by this."""
    state = reading.change.state
    if state == trends.UNKNOWN:
        return 'unknown'
    if state == trends.NOT_MOVED:
        return 'same'
    return 'better' if reading.after.value < reading.before.value else 'worse'


def guard_look(guard):
    """compare() for the guard, except that a sighting guard with fewer than GUARD_MIN_SIGHTINGS
    sightings since the fix cannot be worse yet: it is `thin`."""
    look = compare(guard)
    if look == 'worse' and guard.sightings is not None and guard.sightings < GUARD_MIN_SIGHTINGS:
        return 'thin'
    return look


def why_guard_unjudged(guard, look):
    """Why the guard cannot be judged (for a `look` of `unknown`), else None."""
    return trends.why_unknown(guard.before, guard.after) if look == 'unknown' else None


def guard_peers(context, anomaly, fix_day):
    """The signatures of the other experiments whose fix landed from `fix_day` to today, of the anomaly's
    experiment kind or of none (either side without a kind matches any), outside its batch
    (records.same_batch_id), the earliest fix first: a worse guard is shared with them (ADR-0053)."""
    kind = anomaly.experiment.kind
    ours = {anomaly.signature} | {other.signature for other in records.same_batch_id(context.anomalies, anomaly)}
    found = []
    for other in context.anomalies:
        day = records.fix_date(other)
        if other.signature in ours or other.experiment is None or day is None or not fix_day <= day <= context.today:
            continue
        if not kind or not other.experiment.kind or other.experiment.kind == kind:
            found.append((day, other.signature))
    return [signature for _, signature in sorted(found)]


def other_experiments(peers):
    return f'{len(peers)} other experiment{"" if len(peers) == 1 else "s"}'


def shared_guard_reason(guard, peers):
    """The reason of a worse guard shared with `peers`: it names the first SHARED_GUARD_NAMES of them."""
    named = peers[:SHARED_GUARD_NAMES] + ([f'+{len(peers) - SHARED_GUARD_NAMES}']
                                          if len(peers) > SHARED_GUARD_NAMES else [])
    return (f'the guard {guard.name} got worse, but {other_experiments(peers)} landed in the same window '
            f'({", ".join(named)}): the rise cannot be blamed on this one; the user decides')


def is_watched(guard):
    """True for a guard the quality alarm watches (constants.ALARM_GUARDS): verify reads and shows it, and it never
    sets the result (ADR-0054)."""
    return guard.name in ALARM_GUARDS


def guard_category(name):
    """The category of a sighting guard name: `rework sightings` -> `rework`."""
    return name.removesuffix(' sightings')


def watched_note(guard):
    """The phrase every reason of an experiment with a watched guard carries before its rule, else ''."""
    return f'; the guard {guard.name} is watched by the quality alarm, ADR-0054' if is_watched(guard) else ''


def judge_rare_event(primary, guard, look, kind='', peers=()):
    """(result, reason) for the primary `sightings since the fix`, whose guard is not worse (`look` is
    the guard_look) or is worse and shared with `peers`: `revert` when the anomaly came back, else
    `unproven`, or with a shared guard `inconclusive`. The reading's sightings are the kind-filtered
    count since the fix, so with a `kind` the reason says which sessions were watched. A guard that
    could not be judged is named in either reason, not a block. A watched guard is named by
    watched_note instead, whatever it read."""
    why = why_guard_unjudged(guard, look)
    named = f'; the guard {guard.name} could not be judged ({why})' if why else ''
    if peers:
        named = f'; the guard {guard.name} also rose, shared with {other_experiments(peers)}'
    named = watched_note(guard) or named
    if primary.sightings:
        return 'revert', f'the anomaly came back after the fix ({SIGHTINGS_SINCE_FIX}: {primary.sightings}){named}'
    if peers:
        return 'inconclusive', shared_guard_reason(guard, peers)
    return 'unproven', f'no recurrence{f" in {kind} sessions" if kind else ""} since the fix{named}'


def judge(primary, guard, time=None, kind='', peers=()):
    """(result, reason) from the readings, in the order of the module doc (ADR-0002); a rare-event
    primary goes on to judge_rare_event once the guard is not worse, or is worse and shared. `time` is
    the active-minutes reading, given when the primary is a tokens metric (is_token_metric); `kind` is
    the experiment's session kind; `peers` the guard_peers, which make a worse guard shared (ADR-0053). A watched
    guard (is_watched) is not looked at: it is never worse, thin, unknown or shared, and every reason carries
    watched_note before the rule (ADR-0054)."""
    watched, note = is_watched(guard), watched_note(guard)
    looks = {'primary': None if is_rare_event(primary.name) else compare(primary),
             'guard': None if watched else guard_look(guard), 'time': compare(time) if time else None}
    shared = list(peers) if looks['guard'] == 'worse' else []
    if looks['guard'] == 'worse' and not shared:
        return 'revert', f'the guard {guard.name} got worse; quality comes first'
    if is_rare_event(primary.name):
        return judge_rare_event(primary, guard, looks['guard'], kind, shared)
    if looks['time'] == 'worse':
        return 'revert', f'{TIME} got worse; time comes before tokens{note}'
    if looks['primary'] == 'worse':
        return 'revert', f'{primary.name} got worse{note}'
    if shared:
        return 'inconclusive', shared_guard_reason(guard, shared)
    held = (watched or looks['guard'] in ('better', 'same')) and looks['time'] in (None, 'better', 'same')
    if looks['primary'] == 'better' and held:
        if watched:
            return 'keep', f'{primary.name} made a {trends.MOVED} for the better{note}'
        return 'keep', f'{primary.name} made a {trends.MOVED} for the better and the guard held'
    if looks['time'] == 'unknown':
        why = trends.why_unknown(time.before, time.after)
        return 'inconclusive', f'{TIME} cannot be judged yet: {why}; time comes before tokens{note}'
    for reading, look in ((primary, looks['primary']), (guard, looks['guard'])):
        if look == 'unknown':
            why = reading.why or trends.why_unknown(reading.before, reading.after)
            return 'inconclusive', f'{reading.name} cannot be judged yet: {why}{note}'
    return 'inconclusive', f'{primary.name} is {trends.NOT_MOVED}{note}'


def verdict_inputs(anomaly):
    """(fix day, primary, guard) of the anomaly's experiment, its metric and guard as resolve_metric names them: the
    refusals a verdict makes before its readings. RecordError when the anomaly has no experiment, its fixed_by has
    no fix date or resolve_metric refuses its metric or guard."""
    experiment = anomaly.experiment
    if experiment is None:
        raise RecordError(f'anomaly {anomaly.signature} has no experiment')
    fix_day = records.fix_date(anomaly)
    if fix_day is None:
        raise RecordError(f'anomaly {anomaly.signature}: fixed_by {anomaly.fixed_by!r} has no fix date, so '
                          'there is no before and after; the user decides')
    return fix_day, resolve_metric(experiment.metric), resolve_metric(experiment.guard)


def verdict(context, anomaly):
    """The Verdict for the anomaly's experiment; RecordError when it cannot be measured (verdict_inputs)."""
    fix_day, primary, guard = verdict_inputs(anomaly)
    experiment = anomaly.experiment
    metrics = [primary, guard] + ([REGISTRY[TIME]] if is_token_metric(primary.name) and guard.name != TIME else [])
    before, after = trends.fix_windows(context, fix_day, experiment.kind, experiment.skill)
    before_days, after_days = trends.fix_window_days(fix_day, context.today, experiment.skill)
    readings, tickets = [], None
    for metric in metrics:
        direction = permutation.WORSE if metric is guard else permutation.TWO_WAY
        if metric.per_ticket:
            reading, tickets = ticket_reading(context, metric.name, fix_day, direction)
            readings.append(reading)
            continue
        then = metric.read(context, anomaly, before, before_days)
        since = metric.read(context, anomaly, after, after_days)
        sightings = since.total if is_sighting_metric(metric.name) else None
        rare = metric is primary and is_rare_event(metric.name)
        tested = None if rare else trends.real_change(then, since, metric.statistic, direction)
        readings.append(Reading(metric.name, then, since, sightings, tested))
    peers = [] if is_watched(guard) else guard_peers(context, anomaly, fix_day)
    result, reason = judge(*readings, kind=experiment.kind, peers=peers)
    shared = result == 'inconclusive' and bool(peers) and guard_look(readings[1]) == 'worse'
    judgeable = first_judgeable_fix_day(context)
    uncovered = judgeable is None or fix_day < judgeable
    if result == 'inconclusive' and not shared and uncovered and is_sighting_metric(primary.name):
        reason = f'{trends.BACKLOG_GAP} the {BASELINE_DAYS} days before the fix' + (
            f' (it starts on {backlog_start(context)})' if judgeable else ' (it has no sightings yet)'
        ) + watched_note(guard)
    own = (readings[0].sightings if is_rare_event(primary.name)
           else REGISTRY[SIGHTINGS_SINCE_FIX].read(context, anomaly, after, after_days).total)
    on_fix_day = [records.sighting_day(line) for line in dict.fromkeys(own_sightings(context, anomaly))].count(fix_day)
    rule = SHARED_GUARD_RULE if shared else RARE_EVENT_RULE if is_rare_event(primary.name) else VERDICT_RULE
    skipped = (len(trends.fall_backs(context, fix_day, experiment.kind, experiment.skill))
               if experiment.skill else None)
    agent = per_dispatch_agent(primary.name)
    no_factor = None if agent is None else skipped_for_model(before + after, agent)
    no_meta = None if agent is None else skipped_for_spawn(before + after, agent)
    return Verdict(result, f'{reason}; {rule}', readings, own, on_fix_day, skipped, no_factor, no_meta, tickets)


def fix_day_line(anomaly, found):
    """The line about the sightings on the fix day (in neither window; for a batch, of every member: own_sightings),
    or None without any. A reopened anomaly with no sighting of its own of any kind after the fix day was reopened by
    one of them: that is what observe reopens on, so the kind filter of found.sightings_since does not apply."""
    if not found.fix_day_sightings:
        return None
    fix_day = records.fix_date(anomaly)
    later = any(day is not None and day > fix_day for day in map(records.sighting_day, anomaly.sightings))
    reopened = anomaly.status == 'reopened' and not later
    return (f'- sightings on the fix day ({records.fix_date(anomaly)}): {found.fix_day_sightings}; in neither '
            'window, so the verdict does not count them' + ('; one of them reopened the anomaly' if reopened else ''))


def format_value(name, value):
    if value is None:
        return '-'
    if name == FIX_ROUNDS_PER_TICKET:
        return f'{value:.1f}'
    return trends.size(value) if is_token_metric(name) else trends.plain(value, REGISTRY[name].statistic)


def chance_percent(chance):
    """The share of random splits as a whole percent, rounded up, so chance alone above its level never
    shows as the level or less."""
    return ceil(round(chance * 100, 6))


def reading_line(reading, role):
    """The values and sample sizes. A reading without a Change (the rare-event primary) adds the
    sightings since the fix and nothing else: no count test is used for it. For any other reading
    with enough sessions also the
    change (none from 0 to 0), the share of random splits (rounded up, so chance alone above
    its level never shows as the level or less), the verdict word, whether the tested
    sessions moved against the shown change, and how many sightings were left out of the test.
    An unknown reading under the ticket limits adds its `why`."""
    before, after = reading.before, reading.after
    line = (f'- {reading.name} ({role}): {format_value(reading.name, before.value)} (n={before.n}) before, '
            f'{format_value(reading.name, after.value)} (n={after.n}) since')
    found = reading.change
    if found is None:
        return f'{line}; {SIGHTINGS_SINCE_FIX}: {reading.sightings}'
    if found.state == trends.UNKNOWN:
        return f'{line}; {reading.why}' if reading.why else line
    text = trends.relative_change(after.value, before.value)
    line += f', {text}' if text else ''
    line += f'; {chance_percent(found.chance)}% of random splits change this much → {found.state}'
    if found.opposed:
        line += '; the tested sessions moved the other way'
    left_out = before.left_out + after.left_out
    return line + (f'; sightings left out of the test: {left_out}' if left_out else '')


READING_ROLES = ('primary', 'guard', 'time before tokens')   # the role of each Verdict reading, in order
WATCHED_ROLE = 'guard, watched by the quality alarm'   # the role of the guard reading when is_watched


def tickets_line(facts):
    """The `tickets:` line of a TicketFacts."""
    before, since = (trends.shown(share, '{:.0%}'.format) for share in facts.shares)
    then, now = (trends.shown(value, trends.plain) for value in facts.medians)
    left_out = f'; left out, no fix-round count: {facts.left_out}' if facts.left_out else ''
    return (f'- tickets: 2+ fix rounds {before} before, {since} since; median changed lines {then} before, '
            f'{now} since{left_out}')


def reading_lines(found):
    """reading_line of each reading of the Verdict `found`, with its role (READING_ROLES; the guard's is
    WATCHED_ROLE when it is watched), and after the primary's line the tickets_line of a ticket metric."""
    roles = [WATCHED_ROLE if role == 'guard' and is_watched(reading) else role
             for reading, role in zip(found.readings, READING_ROLES)]
    lines = [reading_line(reading, role) for reading, role in zip(found.readings, roles)]
    if found.tickets:
        lines.insert(1, tickets_line(found.tickets))
    return lines
