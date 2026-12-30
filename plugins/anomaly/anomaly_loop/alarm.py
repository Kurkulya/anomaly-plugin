"""The quality alarm: a digest section that reads the sighting guards as a weekly alarm (ADR-0054).

`read_alarms(context)` is the one read: for each watched guard (ALARM_GUARDS) and each session kind that a
candidate experiment declares, the sighting rate of the last ALARM_DAYS days against the BASELINE_DAYS days
before them (ADR-0009's one-way test, trends.real_change). It gives one `Alarm` per tested line: its state
(`alarm`, `thin`, `quiet` or `unknown`), the two samples, the change, the sightings of the last window and the
candidates a firing line names. A candidate is an experiment, one per batch, whose result is not `revert`, with a
fix day in the last ALARM_CANDIDATE_DAYS days. `quality_alarm_section(context)` renders the read for the digest;
calibrate_verdict calls the read too. The alarm never writes and never reverts by itself.
"""
from collections import namedtuple
from datetime import timedelta
from statistics import fmean

from . import permutation, trends, verdict, verdict_metrics
from .constants import (ALARM_CANDIDATE_DAYS, ALARM_DAYS, ALARM_GUARDS, ALARM_NAMES, BASELINE_DAYS,
                        SESSION_KINDS)
from .records import fix_date, one_per_batch

ALARM, THIN, QUIET, UNKNOWN = 'alarm', 'thin', 'quiet', 'unknown'   # the state of an Alarm

# One tested line: `before` and `after` are trends.Sample, `change` the trends.Change, `sightings` the sightings of
# the last window, `since` the first day of that window, `names` the candidates (anomalies) of an ALARM or THIN line.
Alarm = namedtuple('Alarm', 'guard kind state before after change sightings since names')


def candidates(context):
    """The experiments with a fix day in the last ALARM_CANDIDATE_DAYS days, one per batch (records.one_per_batch),
    leaving out those whose result is already `revert`."""
    first = trends.window_start(context.today, ALARM_CANDIDATE_DAYS)
    experiments = (a for a in context.anomalies if a.experiment is not None and a.experiment.result != 'revert')
    return [a for a in one_per_batch(experiments)
            if (day := fix_date(a)) is not None and first <= day <= context.today]


def named_for(found, guard, kind):
    """The candidates a line of `guard` and `kind` names: those of the kind or of no kind, the ones guarded by
    `guard` first, then the earliest fix day, then the signature."""
    return sorted((a for a in found if a.experiment.kind in (kind, '')),
                  key=lambda a: (a.experiment.guard != guard, fix_date(a), a.signature))


def sessions_by_kind(context):
    """{kind: (rows of the last window, rows of the window before)} for the kinds that have a session in either."""
    last_first = trends.window_start(context.today, ALARM_DAYS)
    rows = trends.rows_in_window(context, trends.window_start(context.today, ALARM_DAYS + BASELINE_DAYS))
    by_kind = {}
    for day, row in rows:
        by_kind.setdefault(trends.context_session_kind(context, row), ([], []))[0 if day >= last_first else 1].append(row)
    return by_kind


def read_alarms(context):
    """One Alarm for each watched guard and each kind a candidate declares (ALARM_GUARDS order, then
    SESSION_KINDS order); empty without a candidate."""
    return read_with(context, candidates(context), sessions_by_kind(context))


def read_with(context, found, by_kind):
    """read_alarms for the `found` candidates and the sessions `by_kind` already read."""
    last_first = trends.window_start(context.today, ALARM_DAYS)
    before_last = last_first - timedelta(days=1)
    before_days = (trends.window_start(before_last, BASELINE_DAYS), before_last)
    declared = {a.experiment.kind for a in found}
    alarms = []
    for guard in ALARM_GUARDS:
        lines = verdict_metrics.category_sightings(verdict.guard_category(guard))(context, None)
        for kind in (kind for kind in SESSION_KINDS if kind in declared):
            after_rows, before_rows = by_kind.get(kind, ([], []))
            before = trends.sample(fmean,
                                   verdict_metrics.sighting_counts(context, lines, before_rows, before_days, kind))
            after = trends.sample(fmean, verdict_metrics.sighting_counts(context, lines, after_rows,
                                                                         (last_first, context.today), kind))
            change = trends.real_change(before, after, fmean, permutation.WORSE)
            look = verdict.guard_look(verdict.Reading(guard, before, after, after.total, change))
            state = {'worse': ALARM, 'thin': THIN, 'unknown': UNKNOWN, 'same': QUIET, 'better': QUIET}[look]
            names = named_for(found, guard, kind) if state in (ALARM, THIN) else []
            alarms.append(Alarm(guard, kind, state, before, after, change, after.total, last_first, names))
    return alarms


def full_line(alarm, candidates_since):
    before, after = alarm.before, alarm.after
    line = (f'- {alarm.guard}, {alarm.kind}: {trends.plain(before.value, fmean)} (n={before.n}) → '
            f'{trends.plain(after.value, fmean)} (n={after.n}) since {alarm.since.isoformat()}')
    text = trends.relative_change(after.value, before.value)
    line += f', {text}' if text else ''
    line += f'; {verdict.chance_percent(alarm.change.chance)}% of random splits rise this much → {alarm.state}'
    if alarm.state == THIN:
        return f'{line}: {verdict.THIN_TEXT}'
    shown = ', '.join(a.signature for a in alarm.names[:ALARM_NAMES])
    rest = len(alarm.names) - ALARM_NAMES
    return (f'{line}; {alarm.sightings} sightings; {len(alarm.names)} experiments landed since '
            f'{candidates_since.isoformat()}: {shown}{f", +{rest}" if rest > 0 else ""} '
            f'(calibrate: pick which to revert)')


def all_named(alarm):
    """The `all named:` line after an ALARM line that hides names behind `+N`, else None."""
    if alarm.state == ALARM and len(alarm.names) > ALARM_NAMES:
        return f'  all named: {", ".join(a.signature for a in alarm.names)}'
    return None


def folded(alarms, state):
    """The kinds of the alarms in `state` as `<guard> (<kinds>), …`, in the order of `alarms`."""
    guards = {}
    for alarm in alarms:
        if alarm.state == state:
            guards.setdefault(alarm.guard, []).append(alarm.kind)
    return ', '.join(f'{guard} ({", ".join(kinds)})' for guard, kinds in guards.items())


def quality_alarm_section(context):
    found = candidates(context)
    if not found:
        return []
    by_kind = sessions_by_kind(context)
    alarms = read_with(context, found, by_kind)
    since = trends.window_start(context.today, ALARM_CANDIDATE_DAYS)
    lines = []
    for a in alarms:
        if a.state in (ALARM, THIN):
            lines += [full_line(a, since)] + ([extra] if (extra := all_named(a)) else [])
    if quiet := folded(alarms, QUIET):
        lines.append(f'- quiet: {quiet}')
    reasons = {}
    for alarm in alarms:
        if alarm.state == UNKNOWN:
            reasons.setdefault(trends.why_unknown(alarm.before, alarm.after), []).append(alarm)
    lines += [f'- cannot judge, {reason}: {folded(group, UNKNOWN)}' for reason, group in reasons.items()]
    declared = {a.experiment.kind for a in found}
    untested = [kind for kind in SESSION_KINDS if kind in by_kind and kind not in declared]
    if untested:
        lines.append(f'- not tested, no experiment of the kind landed since {since.isoformat()}: '
                     f'{", ".join(untested)}')
    heading = (f'## Quality alarms: last {ALARM_DAYS} days vs the {BASELINE_DAYS} before '
               f'(sightings per session, a rise only)')
    return [heading] + lines
