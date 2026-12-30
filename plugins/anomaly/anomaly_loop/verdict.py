"""The verdict of an experiment (ADR-0002), for calibrate. Its metric registry, sighting windows and ticket
sides are in verdict_metrics.

Verdict (ADR-0002, its gate replaced by ADR-0009). Sessions are split by trends.fix_windows: the
BASELINE_DAYS days before the fix day against the days after it, only sessions of the experiment's
kind when it has one; for a switch-over (an experiment with a `skill`) the sessions that did not run
the new skill against those since the fix that ran it and no other build skill, fall-backs counted
apart (trends.fix_windows, ADR-0013). Each reading carries the trends.Change of its two windows;
what a real change is, and when a reading is unknown, is decided by trends.real_change (see
there), and for ticket sides first by their own limits (Ticket sides in verdict_metrics). Weighted tokens below
means any tokens metric (verdict_metrics.is_token_metric). Here the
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
The sightings of the anomaly since the fix (kind-filtered, counted once by verdict_metrics.sighting_counts)
are always shown, and so are its sightings on the fix day: they are in neither window, so the verdict does not
count them, even when one of them is the sighting that reopened the anomaly. `revert` reopens the
anomaly. Every reason ends with the rule that produced it, VERDICT_RULE (RARE_EVENT_RULE for the
rare-event primary, SHARED_GUARD_RULE for an inconclusive from a shared guard), so a result written under the older 15% rule can be told apart.
"""
from collections import namedtuple
from math import ceil
from statistics import median

from . import permutation, records, trends, verdict_metrics, worklog
from .constants import (ALARM_GUARDS, BASELINE_DAYS, GUARD_MIN_SIGHTINGS, RARE_EVENT_RULE, SHARED_GUARD_NAMES,
                        SHARED_GUARD_RULE, VERDICT_MIN_TICKETS, VERDICT_MIN_UNITS, VERDICT_RULE)
from .files import RecordError

THIN_TEXT = f'rose by fewer than {GUARD_MIN_SIGHTINGS} sightings'


def ticket_facts(sides):
    """The TicketFacts of the two sides of verdict_metrics.ticket_sides."""
    counted = [[t for unit in side for t in unit if t.fix_rounds is not None] for side in sides]
    shares = [worklog.share_of_two_or_more([t.fix_rounds for t in side]) if side else None for side in counted]
    changed = [[t.changed_lines for t in side if t.changed_lines is not None] for side in counted]
    left_out = sum(t.fix_rounds is None for side in sides for unit in side for t in unit)
    return TicketFacts(shares, [median(values) if values else None for values in changed], left_out)


def ticket_reading(context, name, fix_day, direction):
    """(Reading, TicketFacts) of the ticket metric `name` around `fix_day`; under the limits the reading is
    unknown with verdict_metrics.TICKETS_UNDER_LIMIT, else trends.real_change tests the units."""
    sides = verdict_metrics.ticket_sides(context.home, fix_day, context.today)
    (before, before_units), (after, after_units) = map(verdict_metrics.ticket_samples, sides)
    if min(before.n, after.n) < VERDICT_MIN_TICKETS or min(before_units.n, after_units.n) < VERDICT_MIN_UNITS:
        change, why = trends.Change(trends.UNKNOWN, None, False), verdict_metrics.TICKETS_UNDER_LIMIT
    else:
        change, why = trends.real_change(before_units, after_units, verdict_metrics.mean_of_units, direction), None
    return Reading(name, before, after, None, change, why), ticket_facts(sides)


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
    return name == verdict_metrics.SIGHTINGS_SINCE_FIX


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
        return 'revert', (f'the anomaly came back after the fix ({verdict_metrics.SIGHTINGS_SINCE_FIX}: '
                          f'{primary.sightings}){named}')
    if peers:
        return 'inconclusive', shared_guard_reason(guard, peers)
    return 'unproven', f'no recurrence{f" in {kind} sessions" if kind else ""} since the fix{named}'


def judge(primary, guard, time=None, kind='', peers=()):
    """(result, reason) from the readings, in the order of the module doc (ADR-0002); a rare-event
    primary goes on to judge_rare_event once the guard is not worse, or is worse and shared. `time` is
    the active-minutes reading, given when the primary is a tokens metric (verdict_metrics.is_token_metric); `kind` is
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
        return 'revert', f'{verdict_metrics.TIME} got worse; time comes before tokens{note}'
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
        return 'inconclusive', f'{verdict_metrics.TIME} cannot be judged yet: {why}; time comes before tokens{note}'
    for reading, look in ((primary, looks['primary']), (guard, looks['guard'])):
        if look == 'unknown':
            why = reading.why or trends.why_unknown(reading.before, reading.after)
            return 'inconclusive', f'{reading.name} cannot be judged yet: {why}{note}'
    return 'inconclusive', f'{primary.name} is {trends.NOT_MOVED}{note}'


def verdict_inputs(anomaly):
    """(fix day, primary, guard) of the anomaly's experiment, its metric and guard as verdict_metrics.resolve_metric
    names them: the refusals a verdict makes before its readings. RecordError when the anomaly has no experiment, its
    fixed_by has no fix date or verdict_metrics.resolve_metric refuses its metric or guard."""
    experiment = anomaly.experiment
    if experiment is None:
        raise RecordError(f'anomaly {anomaly.signature} has no experiment')
    fix_day = records.fix_date(anomaly)
    if fix_day is None:
        raise RecordError(f'anomaly {anomaly.signature}: fixed_by {anomaly.fixed_by!r} has no fix date, so '
                          'there is no before and after; the user decides')
    return (fix_day, verdict_metrics.resolve_metric(experiment.metric),
            verdict_metrics.resolve_metric(experiment.guard))


def verdict(context, anomaly):
    """The Verdict for the anomaly's experiment; RecordError when it cannot be measured (verdict_inputs)."""
    fix_day, primary, guard = verdict_inputs(anomaly)
    experiment = anomaly.experiment
    metrics = [primary, guard] + (
        [verdict_metrics.REGISTRY[verdict_metrics.TIME]]
        if verdict_metrics.is_token_metric(primary.name) and guard.name != verdict_metrics.TIME else [])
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
        sightings = since.total if verdict_metrics.is_sighting_metric(metric.name) else None
        rare = metric is primary and is_rare_event(metric.name)
        tested = None if rare else trends.real_change(then, since, metric.statistic, direction)
        readings.append(Reading(metric.name, then, since, sightings, tested))
    peers = [] if is_watched(guard) else guard_peers(context, anomaly, fix_day)
    result, reason = judge(*readings, kind=experiment.kind, peers=peers)
    shared = result == 'inconclusive' and bool(peers) and guard_look(readings[1]) == 'worse'
    judgeable = verdict_metrics.first_judgeable_fix_day(context)
    uncovered = judgeable is None or fix_day < judgeable
    if result == 'inconclusive' and not shared and uncovered and verdict_metrics.is_sighting_metric(primary.name):
        reason = f'{trends.BACKLOG_GAP} the {BASELINE_DAYS} days before the fix' + (
            f' (it starts on {verdict_metrics.backlog_start(context)})' if judgeable else ' (it has no sightings yet)'
        ) + watched_note(guard)
    own = (readings[0].sightings if is_rare_event(primary.name)
           else verdict_metrics.REGISTRY[verdict_metrics.SIGHTINGS_SINCE_FIX].read(
               context, anomaly, after, after_days).total)
    on_fix_day = [records.sighting_day(line)
                  for line in dict.fromkeys(verdict_metrics.own_sightings(context, anomaly))].count(fix_day)
    rule = SHARED_GUARD_RULE if shared else RARE_EVENT_RULE if is_rare_event(primary.name) else VERDICT_RULE
    skipped = (len(trends.fall_backs(context, fix_day, experiment.kind, experiment.skill))
               if experiment.skill else None)
    agent = verdict_metrics.per_dispatch_agent(primary.name)
    no_factor = None if agent is None else verdict_metrics.skipped_for_model(before + after, agent)
    no_meta = None if agent is None else verdict_metrics.skipped_for_spawn(before + after, agent)
    return Verdict(result, f'{reason}; {rule}', readings, own, on_fix_day, skipped, no_factor, no_meta, tickets)


def fix_day_line(anomaly, found):
    """The line about the sightings on the fix day (in neither window; for a batch, of every member:
    verdict_metrics.own_sightings), or None without any. A reopened anomaly with no sighting of its own of any kind
    after the fix day was reopened by one of them: that is what observe reopens on, so the kind filter of
    found.sightings_since does not apply."""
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
    if name == verdict_metrics.FIX_ROUNDS_PER_TICKET:
        return f'{value:.1f}'
    return (trends.size(value) if verdict_metrics.is_token_metric(name)
            else trends.plain(value, verdict_metrics.REGISTRY[name].statistic))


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
        return f'{line}; {verdict_metrics.SIGHTINGS_SINCE_FIX}: {reading.sightings}'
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
