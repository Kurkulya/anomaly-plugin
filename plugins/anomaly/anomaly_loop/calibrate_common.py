"""What the calibrate commands share: the commit prefix, the workflow gate, the reverted attempts, the sessions of each
kind, whether a target is this plugin and where its fix goes, the words of a switch-over, the addenda line writes, the
write probe of an action and the write of a result. `calibrate`, calibrate_declare, calibrate_plan and
calibrate_verdict use it."""
from collections import Counter
from pathlib import Path

from . import addenda, denied, gitrepo, observe, records, trends
from .constants import BASELINE_DAYS, COMMIT_SCOPE, IMPACT_RANGE, WORKFLOW_CATEGORIES, WORKFLOW_MIN_SCORE
from .files import RecordError

NO_PART = 'fix home: none, not one skill or agent of the plugin'
ADDENDUM_CHECKOUT_SET = 'a plugin checkout is set: change the skill there'
COMMIT_PREFIX = f'chore({COMMIT_SCOPE}): calibrate '


def workflow_gate(anomaly):
    """Why a workflow-category fix must wait, or None when it may be made."""
    if anomaly.category not in WORKFLOW_CATEGORIES or anomaly.score >= WORKFLOW_MIN_SCORE \
            or anomaly.impact == IMPACT_RANGE[1]:
        return None
    return f'a workflow fix needs score {WORKFLOW_MIN_SCORE} or more, or impact {IMPACT_RANGE[1]}'


def reverted_attempts(anomalies):
    """(anomaly, text) for every reverted experiment, the current one and the archived ones."""
    found = []
    for anomaly in anomalies:
        experiment = anomaly.experiment
        if experiment is not None and experiment.result == 'revert':
            day = records.fix_date(anomaly)
            text = f'{experiment.metric}, fixed {day.isoformat() if day else "?"}'
            found.append((anomaly, text + (f'; {experiment.reason}' if experiment.reason else '')))
        found += [(anomaly, line) for line in records.archived_reverts(anomaly)]
    return found


def tried_before(anomalies, anomaly):
    """The reverted attempts on this anomaly or on its target."""
    target = anomaly.target.strip()
    return [f'{other.signature} reverted ({text})' for other, text in reverted_attempts(anomalies)
            if other.signature == anomaly.signature or (target and other.target.strip() == target)]


def recent_sessions_by_kind(context):
    """Kind -> number of sessions that started in the last BASELINE_DAYS days."""
    since = trends.window_start(context.today, BASELINE_DAYS)
    return Counter(trends.context_session_kind(context, row) for _, row in trends.rows_in_window(context, since))


def changes_this_plugin(context, target):
    """True when the target is this plugin (addenda.plugin_part)."""
    if not target.strip():
        return False
    return addenda.plugin_part(context, target, gitrepo.plugin_repo(context.plugin_root, context.profile)) is not None


def takes_no_addenda(part):
    return not part.agent and part.name in addenda.NO_ADDENDA


def fix_home(context, target, plugin):
    """The plan's fix-home mark of a target with no plugin checkout (ADR-0023), or None: the addenda file
    (relative to home), or why there is none (NO_PART when not one skill or agent of the plugin).
    With a checkout (`plugin` set) there is no mark."""
    part = None if plugin is not None else addenda.plugin_part(context, target, plugin)
    if part is None:
        return None
    if part.unit is None:
        return NO_PART
    if takes_no_addenda(part):
        return f'fix home: none, {part.name} takes no addenda'
    path = addenda.addendum_path(context.home, part.name, part.agent)
    return f'fix home: {addenda.home_relative(context.home, path)}'


def switch_over_text(kind, skill):
    """Which sessions a switch-over to `skill` compares (trends.fix_windows), as declare, fix and verify say it."""
    return (f'{kind} sessions since the fix that ran {skill} and no other build skill, against the {kind} '
            f'sessions that did not run it, from {BASELINE_DAYS} days before the fix to today; a fall-back '
            f'({skill} beside another build skill), the fix day and a sighting of no session on a side are '
            'in neither')


def check_record(anomaly):
    """Validate the changed anomaly record as observe.write_anomalies does, before an addenda file changes, so a
    record that cannot be saved leaves the addenda file as it was."""
    problems = records.validate_anomaly(anomaly)
    if problems:
        raise RecordError(f'anomaly {anomaly.signature}: ' + '; '.join(problems))


def write_addendum(home, anomaly, addendum):
    """Append the tagged line to its addenda file and commit that file alone; returns the lines to print.
    The fixed anomaly record is validated first (check_record)."""
    check_record(anomaly)
    tagged = addenda.append_line(addendum.path, addendum.line, anomaly.signature, addenda.stamp(addendum.unit))
    return [f'addendum: {tagged}',
            observe.commit_home(home, [addendum.path], COMMIT_PREFIX + f'addendum for {anomaly.signature}')]


def remove_addendum(home, anomaly, path):
    """Remove the anomaly's tagged line from the addenda file `path` and commit that file alone; returns the lines
    to print, [] when the file holds no such line. The changed anomaly record is validated first (check_record)."""
    check_record(anomaly)
    removed = addenda.remove_line(path, anomaly.signature)
    if removed is None:
        return []
    return [f'removed: {removed}',
            observe.commit_home(home, [path], COMMIT_PREFIX + f'remove the addendum of {anomaly.signature}')]


def require_writable(home, signatures, *extra):
    """Before the first write of an action: probe the anomaly files of `signatures`, the index and the `extra` paths
    (denied.require_writable), so a denied target leaves every file as it was."""
    denied.require_writable([*(records.anomaly_path(home, signature) for signature in signatures),
                             Path(home) / observe.INDEX_FILE, *extra])


def addendum_files(home, anomalies, result):
    """The addenda files a result writes: a revert removes the line of each anomaly whose fix names one."""
    if result != 'revert':
        return []
    return [path for path in (addenda.addendum_file(home, anomaly) for anomaly in anomalies) if path is not None]


def write_result(home, anomaly, result, reason):
    """Write the experiment's result; a revert also reopens the anomaly and removes its line from the addenda file
    its fix names (remove_addendum). Returns the lines to print."""
    anomaly.experiment.result = result
    anomaly.experiment.reason = reason
    if result != 'revert':
        return []
    anomaly.status = 'reopened'
    path = addenda.addendum_file(home, anomaly)
    return [] if path is None else remove_addendum(home, anomaly, path)
