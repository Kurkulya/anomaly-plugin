"""calibrate_plan: the weekly plan, `anomaly calibrate plan`: the missing profile keys, the profile file path,
housekeeping, the backlog section, the open problems in batches, the metric names, the allowed guards and the sessions
per kind. `calibrate` registers run_plan as the handler of `plan`.

Batches. Open and reopened problems are grouped: a `repo:` or `plugin:` scope is one batch;
any other scope (`global` and the like) is split by target, and problems without a target share one
`untargeted` batch. The groups are ranked by the summed score of the problems that can be fixed
now; inside a group the order is score, then the lower effort (S, M, L, then not set). A
workflow-category problem can be fixed only with score WORKFLOW_MIN_SCORE or more, or the
highest impact (calibrate_common.workflow_gate): below that it is shown as waiting and adds nothing
to the sum. A problem that already had a reverted experiment, or whose target had one, says so; a problem
with a drafted experiment says that too; and a target that a win with 2 or more sightings is about is
marked as protected from removal (flags.protected_by_win). With no plugin checkout (gitrepo.plugin_repo
is None), a problem whose target is a skill or agent of this plugin names its addenda file as the fix home
(calibrate_common.fix_home); a skill in addenda.NO_ADDENDA has none, and any other plugin target (code,
docs, or a `<plugin>:...` that names no skill or agent) has none (calibrate_common.NO_PART).
"""
from collections import namedtuple
from datetime import date

from . import calibrate_common, digest, due, flags, gitrepo, profile, records, trends, verdict_metrics
from .constants import (BACKLOG_LIMIT, BACKLOG_QUIET_DAYS, BASELINE_DAYS, EFFORT_WINDOW_DAYS, EFFORTS, QUALITY_GUARDS,
                        SESSION_KINDS)

WHOLE_SCOPES = ('repo:', 'plugin:')   # scopes that are one batch each; any other scope is split by target
UNTARGETED = 'untargeted'


# ---------- batches ----------

ScopeBatch = namedtuple('ScopeBatch', 'scope total problems')


def effort_rank(anomaly):
    return EFFORTS.index(anomaly.effort) if anomaly.effort in EFFORTS else len(EFFORTS)


def batch_key(anomaly):
    """The batch a problem belongs to (see the module doc)."""
    scope, target = anomaly.scope.strip(), anomaly.target.strip()
    if scope.startswith(WHOLE_SCOPES):
        return scope
    return f'target: {target}' if target else UNTARGETED


def batches(context):
    """Open and reopened problems in batches, best batch first."""
    groups = {}
    for anomaly in records.ranked(context.anomalies):
        if anomaly.kind == 'problem':
            groups.setdefault(batch_key(anomaly), []).append(anomaly)
    found = []
    for scope, problems in groups.items():
        problems.sort(key=lambda a: (-a.score, effort_rank(a), a.signature))
        total = sum(a.score for a in problems if calibrate_common.workflow_gate(a) is None)
        found.append(ScopeBatch(scope, total, problems))
    return sorted(found, key=lambda batch: (-batch.total, batch.scope))


def problem_line(context, anomaly, plugin):
    """The plan's line of one problem; `plugin` is gitrepo.plugin_repo's answer."""
    marks = []
    gate = calibrate_common.workflow_gate(anomaly)
    if gate:
        marks.append(f'waits: {gate}')
    experiment = anomaly.experiment
    if experiment is not None and not experiment.result and not anomaly.fixed_by.strip():
        marks.append(f'experiment drafted (metric {experiment.metric or "?"})')
    marks += [f'tried before: {text}' for text in calibrate_common.tried_before(context.anomalies, anomaly)]
    target = anomaly.target.strip()
    wins = flags.protected_by_win(context, target, target) if target else 0
    if wins:
        marks.append(f'protected: a win with {wins} sightings is about this target; never remove it '
                     'without an explicit override')
    home = calibrate_common.fix_home(context, target, plugin)
    if home:
        marks.append(home)
    head = (f'  - {anomaly.score} {anomaly.signature} · {anomaly.category} · effort {anomaly.effort or "?"}'
            f' · {anomaly.target or "no target"}')
    return ' · '.join([head] + marks)


HOUSEKEEPING = (flags.near_duplicates, flags.stale, due.experiments_due_section, flags.unused_skills)


def plan_lines(context):
    """The plan's lines."""
    lines = ['## Housekeeping']
    tidy = digest.render(context, HOUSEKEEPING)
    lines += [f'#{line}' if line.startswith('## ') else line for line in tidy] or ['- nothing to tidy']
    lines += ['', '## Backlog', *backlog_lines(context),
              '', '## Batches (summed score of the problems that can be fixed now)']
    found = batches(context)
    plugin = gitrepo.plugin_repo(context.plugin_root, context.profile)
    for number, batch in enumerate(found, start=1):
        count = flags.plural(len(batch.problems), 'problem')
        lines.append(f'{number}. {batch.scope} · score {batch.total} · {count}')
        lines += [problem_line(context, a, plugin) for a in batch.problems]
    if not found:
        lines.append('- no open problems')
    counts = calibrate_common.recent_sessions_by_kind(context)
    lines += ['', 'metrics: ' + ', '.join(verdict_metrics.METRIC_NAMES), 'guards: ' + ', '.join(QUALITY_GUARDS),
              f'sessions in the last {BASELINE_DAYS} days: '
              + (', '.join(f'{kind} {counts[kind]}' for kind in SESSION_KINDS if counts[kind]) or 'none')]
    return lines


def run_plan(args, environ):
    context = digest.context_from_args(args, environ)
    message = profile.missing_message(context.profile)
    lines = (([message] if message else []) + [f'profile file: {context.profile.path}', '']
             + plan_lines(context))
    print('\n'.join(lines))
    return 0


# ---------- the backlog section of the plan ----------

def effort_line(context):
    """How many of the problems first seen in the last EFFORT_WINDOW_DAYS days, of any status, have an effort."""
    since = trends.window_start(context.today, EFFORT_WINDOW_DAYS)
    new = [a for a in context.anomalies if a.kind == 'problem' and records.is_date(a.first_seen)
           and since <= date.fromisoformat(a.first_seen) <= context.today]
    count = (f'{sum(a.effort in EFFORTS for a in new)} of {flags.plural(len(new), "problem")}' if new
             else 'no problems')
    return f'effort: {count} first seen in the last {EFFORT_WINDOW_DAYS} days'


def backlog_lines(context):
    """The effort line, the backlog line and, over BACKLOG_LIMIT, one line per problem to offer as `stale` besides
    those of the stale section: quiet for more than BACKLOG_QUIET_DAYS days, lowest score then longest quiet first,
    and no more than the excess less the stale section's."""
    problems, over = flags.backlog_size(context.anomalies)
    line = f'backlog: {flags.plural(problems, "open problem")}, limit {BACKLOG_LIMIT}'
    if not over:
        return [effort_line(context), line]
    stale = {a.signature for a in flags.stale_problems(context)}
    wanted = max(0, over - len(stale))
    quiet = sorted((a for a in context.anomalies if flags.may_be_offered(a) and a.signature not in stale
                    and flags.quiet_days(context, a) > BACKLOG_QUIET_DAYS),
                   key=lambda a: (a.score, -flags.quiet_days(context, a), a.signature))
    offered = quiet[:wanted]
    line += f': {over} over; '
    if not wanted:
        line += f'the {len(stale)} offered as stale above {"is" if len(stale) == 1 else "are"} enough'
    else:
        if stale:
            line += f'{len(stale)} {"is" if len(stale) == 1 else "are"} offered as stale above; '
        if not offered:
            line += 'no other can be offered yet' if stale else 'none can be offered yet'
        else:
            if len(offered) < wanted:
                line += f'only {len(offered)}{" more" if stale else ""} can be offered; '
            line += f'offer to close the {len(offered)} below as stale'
    return [effort_line(context), line] + [
        f'- {a.signature}: score {a.score}, last on {a.last_seen} ({flags.quiet_days(context, a)} days ago); '
        'offer stale' for a in offered]
