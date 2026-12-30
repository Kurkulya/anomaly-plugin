"""Which experiments are due, and the digest section that shows them.

`experiment_due(context, anomaly)` is the one rule for "an experiment is due"; the digest, the
nudge and calibrate all call it. Like every digest section, `experiments_due_section` costs no
model tokens and only reads the context.
"""
from datetime import date

from . import trends, verdict_metrics
from .constants import EXPERIMENT_CHECK_SESSIONS, EXPERIMENT_CHECK_TICKETS, VERDICT_MIN_UNITS
from .records import fix_date, is_date, is_due

DUE_BY_DATE = 'check date reached'                     # experiment_due reasons
DUE_FOR_DECISION = 'still inconclusive: the user decides'


def moved_date_come(anomaly, today):
    """True when the anomaly's experiment is `inconclusive`, its fix recorded, and its moved check date is `today`
    or earlier: due for the user's decision (DUE_FOR_DECISION in experiment_due)."""
    experiment = anomaly.experiment
    return (experiment is not None and experiment.result == 'inconclusive' and bool(anomaly.fixed_by.strip())
            and is_date(experiment.check_by) and date.fromisoformat(experiment.check_by) <= today)


def experiment_due(context, anomaly):
    """Why the anomaly's experiment is due, or None. The one owner of "due" for the digest, the
    nudge and calibrate. Due means the fix has landed (`fixed_by` is set), and then either
      - no result yet, and the check date has come (records.is_due: DUE_BY_DATE), or
        EXPERIMENT_CHECK_SESSIONS sessions of the experiment's kind came after the fix day (this
        needs a kind and a date-first `fixed_by`, records.fix_date); for the metric
        verdict_metrics.FIX_ROUNDS_PER_TICKET, in place of sessions, EXPERIMENT_CHECK_TICKETS counted tickets
        of VERDICT_MIN_UNITS work units or more that began after the fix day (verdict_metrics.ticket_sides),
        whatever the kind; or
      - the result is `inconclusive` and its moved check date has come (DUE_FOR_DECISION).
    A switch-over (an experiment with a `skill`, ADR-0013) is due by sessions only: the check date
    alone never makes it due, and only the after side of trends.fix_windows, the sessions that ran the
    new skill, counts. An adopt draft (no `fixed_by`) is never due."""
    experiment = anomaly.experiment
    if experiment is None or not anomaly.fixed_by.strip():
        return None
    if experiment.result == 'inconclusive':
        return DUE_FOR_DECISION if moved_date_come(anomaly, context.today) else None
    if is_due(anomaly, context.today) and not experiment.skill:
        return DUE_BY_DATE
    fix_day = fix_date(anomaly)
    if experiment.result or fix_day is None:
        return None
    if verdict_metrics.is_fix_rounds_metric(experiment.metric):
        tickets, units = verdict_metrics.ticket_samples(
            verdict_metrics.ticket_sides(context.home, fix_day, context.today)[1])
        due = tickets.n >= EXPERIMENT_CHECK_TICKETS and units.n >= VERDICT_MIN_UNITS
        return f'{tickets.n} counted tickets since the fix' if due else None
    if not experiment.kind:
        return None
    sessions = len(trends.fix_windows(context, fix_day, experiment.kind, experiment.skill)[1])
    if sessions >= EXPERIMENT_CHECK_SESSIONS:
        return f'{sessions} {experiment.skill or experiment.kind} sessions since the fix'
    return None


def due_experiments(context):
    """(anomaly, reason) for every due experiment, the earliest check date first."""
    due = ((a, experiment_due(context, a)) for a in context.anomalies)
    return sorted(((a, reason) for a, reason in due if reason),
                  key=lambda item: (item[0].experiment.check_by, item[0].signature))


STALLED = f'stalled: due only after {EXPERIMENT_CHECK_SESSIONS} new-skill sessions'


def stalled_switch_overs(context):
    """Switch-overs whose check date has come but that are not due (fewer than
    EXPERIMENT_CHECK_SESSIONS new-skill sessions, ADR-0013), the earliest check date first, the
    same order as due_experiments: the check date only orders them, it never makes them due."""
    stalled = (a for a in context.anomalies
               if a.experiment is not None and a.experiment.skill and is_due(a, context.today)
               and experiment_due(context, a) is None)
    return sorted(stalled, key=lambda a: (a.experiment.check_by, a.signature))


def experiments_due_section(context):
    """The due experiments, then the stalled switch-overs, so a switch-over that never reaches its
    sessions still shows (with its progress, trends.experiment_line)."""
    lines = [trends.experiment_line(context, a) + ('' if reason == DUE_BY_DATE else f' · {reason}')
             for a, reason in due_experiments(context)]
    lines += [f'{trends.experiment_line(context, a)} · {STALLED}' for a in stalled_switch_overs(context)]
    return ['## Experiments due'] + lines if lines else []
