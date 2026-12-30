"""calibrate: the deterministic half of the weekly review. The skill talks with the user; this
module ranks, records and judges, so the numbers never depend on the conversation.

  plan     housekeeping (near-duplicates, stale anomalies, due experiments, unused plugin skills,
           each from its owner's digest section), the backlog limit (backlog_lines) and the open problems by scope
  effort   set the effort of one or more anomalies (`--set signature=S`)
  declare  write the experiment BEFORE the change: expect, one metric, one guard, check_by, kind,
           and for a switch-over the new skill (ADR-0013); several `--signature` values make one batch
           experiment: the same block, with one `batch` id, in each anomaly (ADR-0031); with a plugin checkout
           the block's `commit` is its HEAD; a guard the quality alarm watches (ADR-0054) is said so, and the
           `backlog:` warning covers only a primary metric that counts sightings
  fix      record the change AFTER it landed: `fixed_by` = `YYYY-MM-DD · <ref>`, status fixed, in every
           anomaly of a batch experiment with any member's signature; a commit that adds more lines than it
           removes in a plugin SKILL.md is refused unless `--budget` says what goes or why nothing can
           (check_skill_budget); with `--addendum` the CLI makes the change itself, a line in an addenda
           file in home (ADR-0023); refused when a plugin checkout is set (ADDENDUM_CHECKOUT_SET)
  verify   judge a due experiment from the numbers and write its result; a batch experiment is judged
           once, from any member, and the result is written into every member; an experiment with a `commit`
           also gets the count of commits to the plugin's PLUGIN_CODE folders since it, a warning only; a worse
           `interrupts` guard shared with other experiments (ADR-0053) is `inconclusive` with the check date set to
           today, so the user decides at once; a sighting-category guard is watched by the quality alarm (ADR-0054),
           shown but never setting the result; `--again` clears a result verify wrote and judges it again
           (check_again), and a non-revert result sets a reopened member with no sighting after the fix day back to
           `fixed`
  decide   the user's result for an experiment the numbers could not judge, into every member of a batch; with
           `--alarm <category>` a revert of an experiment a firing quality alarm line names (firing_alarm), whatever
           its result, with the old result in the reason (ADR-0054)
  close    mark anomalies wontfix, or `stale` with --stale (the stale offers of `plan`)
  merge    fold a near-duplicate into the anomaly that stays
  drop     remove the addenda line of an experiment that has a verdict, keep the result, log why
  usage    the list-price dollars of the last USAGE_DAYS days by model; `--pct` stores the week's /usage plan
           percentage in USAGE_FILE in home, and from USAGE_MEDIAN_MIN_LINES lines on the median dollars per
           plan percent is printed

Batches. Open and reopened problems are grouped: a `repo:` or `plugin:` scope is one batch;
any other scope (`global` and the like) is split by target, and problems without a target share one
`untargeted` batch. The groups are ranked by the summed score of the problems that can be fixed
now; inside a group the order is score, then the lower effort (S, M, L, then not set). A
workflow-category problem can be fixed only with score WORKFLOW_MIN_SCORE or more, or the
highest impact (workflow_gate): below that it is shown
as waiting and adds nothing to the sum. A problem whose target already had a reverted experiment
says so, and a target that a win with 2 or more sightings is about is marked as protected
from removal (flags.protected_by_win). With no plugin checkout (gitrepo.plugin_repo is None), a problem
whose target is a skill or agent of this plugin names its addenda file as the fix home (fix_home); a
skill in addenda.NO_ADDENDA has none, and any other plugin target (code, docs, or a `<plugin>:...` that
names no skill or agent) has none (NO_PART).

Declaring (ADR-0002). An experiment is declared before the change: one metric, one guard from
QUALITY_GUARDS, and `declared_on` = today; `fix` refuses a fix dated before it, and sets a blank
check_by to the fix day + EXPERIMENT_CHECK_DAYS. A target that is this plugin (`<plugin>:<skill>` in
any case, or a path inside the plugin folder or its checkout) needs --approved.

The metric registry lives in verdict_metrics.py, the verdict in verdict.py.
"""
import json
import secrets
import sys
from collections import Counter, namedtuple
from datetime import date, timedelta
from pathlib import Path, PurePosixPath
from statistics import median

from . import (addenda, alarm, denied, digest, files, flags, gitrepo, hosts, observe, privacy, profile, records,
               records_lines, scans, trends, unit_report, verdict, verdict_metrics)
from .constants import (ADDENDA_DIR, ALARM_GUARDS, BACKLOG_LIMIT, BACKLOG_QUIET_DAYS, BASELINE_DAYS, COMMIT_SCOPE,
                        EFFORT_WINDOW_DAYS, EFFORTS, EXPERIMENT_CHECK_DAYS,
                        EXPERIMENT_CHECK_SESSIONS, EXPERIMENT_CHECK_TICKETS, FIXED_BY_SEPARATOR, GUARD_HELP,
                        IMPACT_RANGE, PLUGIN_CODE, QUALITY_GUARDS, RARE_EVENT_RULE, SESSION_KINDS, SHARED_GUARD_RULE,
                        SIGHTING_MAX_CHARS, USAGE_DAYS, USAGE_FILE, USAGE_MEDIAN_MIN_LINES, USAGE_PCT_RANGE,
                        VERDICT_MIN_UNITS, VERDICT_RULE, WORKFLOW_CATEGORIES, WORKFLOW_MIN_SCORE)
from .files import RecordError

MERGED_HEADING = 'Merged'
WHOLE_SCOPES = ('repo:', 'plugin:')   # scopes that are one batch each; any other scope is split by target
UNTARGETED = 'untargeted'
NO_PART = 'fix home: none, not one skill or agent of the plugin'
ADDENDUM_CHECKOUT_SET = 'a plugin checkout is set: change the skill there'
COMMIT_PREFIX = f'chore({COMMIT_SCOPE}): calibrate '
BATCH_ID_BYTES = 4   # a batch id is this many random bytes in hex, drawn again while an anomaly holds it (new_batch_id)
BUDGET_SKIPPED = ('budget: skipped, no commit of the plugin checkout to count: the ref names none, or no plugin checkout is '
                  'set')
OVERDUE_LIMIT = 10   # `declare` is refused while more experiments than this are past their check date with no verdict


# ---------- batches ----------

ScopeBatch = namedtuple('ScopeBatch', 'scope total problems')


def workflow_gate(anomaly):
    """Why a workflow-category fix must wait, or None when it may be made."""
    if anomaly.category not in WORKFLOW_CATEGORIES or anomaly.score >= WORKFLOW_MIN_SCORE \
            or anomaly.impact == IMPACT_RANGE[1]:
        return None
    return f'a workflow fix needs score {WORKFLOW_MIN_SCORE} or more, or impact {IMPACT_RANGE[1]}'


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
        total = sum(a.score for a in problems if workflow_gate(a) is None)
        found.append(ScopeBatch(scope, total, problems))
    return sorted(found, key=lambda batch: (-batch.total, batch.scope))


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


def problem_line(context, anomaly, plugin):
    """The plan's line of one problem; `plugin` is gitrepo.plugin_repo's answer."""
    marks = []
    gate = workflow_gate(anomaly)
    if gate:
        marks.append(f'waits: {gate}')
    experiment = anomaly.experiment
    if experiment is not None and not experiment.result and not anomaly.fixed_by.strip():
        marks.append(f'experiment drafted (metric {experiment.metric or "?"})')
    marks += [f'tried before: {text}' for text in tried_before(context.anomalies, anomaly)]
    target = anomaly.target.strip()
    wins = flags.protected_by_win(context, target, target) if target else 0
    if wins:
        marks.append(f'protected: a win with {wins} sightings is about this target; never remove it '
                     'without an explicit override')
    home = fix_home(context, target, plugin)
    if home:
        marks.append(home)
    head = (f'  - {anomaly.score} {anomaly.signature} · {anomaly.category} · effort {anomaly.effort or "?"}'
            f' · {anomaly.target or "no target"}')
    return ' · '.join([head] + marks)


HOUSEKEEPING = (flags.near_duplicates, flags.stale, trends.experiments_due_section, flags.unused_skills)


def recent_sessions_by_kind(context):
    """Kind -> number of sessions that started in the last BASELINE_DAYS days."""
    since = trends.window_start(context.today, BASELINE_DAYS)
    return Counter(trends.context_session_kind(context, row) for _, row in trends.rows_in_window(context, since))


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
    counts = recent_sessions_by_kind(context)
    lines += ['', 'metrics: ' + ', '.join(verdict_metrics.METRIC_NAMES), 'guards: ' + ', '.join(QUALITY_GUARDS),
              f'sessions in the last {BASELINE_DAYS} days: '
              + (', '.join(f'{kind} {counts[kind]}' for kind in SESSION_KINDS if counts[kind]) or 'none')]
    return lines


# ---------- writing ----------

def check_date(label, value, today):
    if not records.is_date(value):
        raise RecordError(f'{label}: check_by {value!r} must be a date like {today.isoformat()}')
    if date.fromisoformat(value) < today:
        raise RecordError(f'{label}: check_by {value} has passed')
    return value


def only_one(values, what):
    values = [v for v in (values or []) if v is not None]
    if len(values) > 1:
        raise RecordError(f'name exactly one {what}, not {len(values)}: one experiment, one {what}')
    return values[0] if values else None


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


Addendum = namedtuple('Addendum', 'path unit line')   # the addenda file, the skill folder or agent file, the rule


def checked_addendum(context, anomaly, label, line, environ):
    """The addendum `fix --addendum` writes for this anomaly, after its checks: no plugin checkout is set
    (gitrepo.plugin_repo; with one the skill itself is changed there), the target is one skill (not one in
    addenda.NO_ADDENDA) or agent of this plugin, and the line is one clean line (privacy.check_text) of printable
    characters only (str.isprintable) that no live deny rule fully matches (scans.deny_regex)."""
    target = anomaly.target.strip()
    plugin = gitrepo.plugin_repo(context.plugin_root, context.profile)
    if plugin is not None:
        raise RecordError(f'{label}: {ADDENDUM_CHECKOUT_SET}')
    part = addenda.plugin_part(context, target, plugin)
    if part is None or part.unit is None:
        raise RecordError(f'{label}: an addendum adds to one skill or agent of this plugin; the target '
                          f'{target or "(none)"} is not `<plugin>:<skill>`, `<plugin>:<agent>` or a path inside one '
                          'skill folder or agent file')
    if takes_no_addenda(part):
        raise RecordError(f'{label}: {part.name} takes no addenda')
    if not line.strip():
        raise RecordError(f'{label}: --addendum is empty; give the rule in one line')
    privacy.check_text(label, 'addendum', line, SIGHTING_MAX_CHARS)
    if not line.isprintable():
        raise RecordError(f'{label}: the addendum holds a character that is not printable (a control character or '
                          'a line or paragraph separator); write the rule as one plain line')
    line = line.strip()
    rules = scans.deny_rules(scans.settings_files(environ, sys.platform, Path.home(), host=context.host))
    found = scans.denying_rules(line, rules)
    if found:
        raise RecordError(f'{label}: the addendum is a whole command that the deny rule {found[0]} denies; '
                          'write the rule in words')
    return Addendum(addenda.addendum_path(context.home, part.name, part.agent), part.unit, line)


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


# ---------- the subcommands ----------

def run_plan(args, environ):
    context = digest.context_from_args(args, environ)
    message = profile.missing_message(context.profile)
    lines = (([message] if message else []) + [f'profile file: {context.profile.path}', '']
             + plan_lines(context))
    print('\n'.join(lines))
    return 0


def run_effort(args, environ):
    context = digest.context_from_args(args, environ, strict=True)
    home, anomalies = context.home, addenda.writable(context)
    changed = []
    for pair in args.set:
        signature, equals, effort = pair.partition('=')
        if not equals or effort not in EFFORTS:
            raise RecordError(f'--set {pair!r}: write signature=effort, the effort one of {", ".join(EFFORTS)}')
        addenda.find(anomalies, signature).effort = effort
        changed.append(signature)
    require_writable(home, changed)
    print('\n'.join(f'effort: {s} is {anomalies[s].effort}' for s in dict.fromkeys(changed)))
    print(observe.save_anomalies(home, args.today, anomalies, changed, COMMIT_PREFIX + 'set effort'))
    return 0


def in_flight_text(label, anomaly):
    return (f'{label}: an experiment is in flight since {anomaly.fixed_by}; verify it (`calibrate verify`, '
            'or `calibrate decide`) first')


def check_declarable(context, anomaly, approved):
    """Refuse an experiment for the anomaly: not an active problem, a workflow fix below the gate, an experiment in
    flight, or a target that is this plugin without `approved`."""
    label = f'experiment for {anomaly.signature}'
    if anomaly.kind != 'problem':
        raise RecordError(f'{label}: only a problem gets a fix; {anomaly.signature} is a {anomaly.kind}')
    if not anomaly.active:
        raise RecordError(f'{label}: the anomaly is {anomaly.status}')
    gate = workflow_gate(anomaly)
    if gate:
        raise RecordError(f'{label}: {anomaly.category} is a workflow category, score {anomaly.score}; {gate}')
    current = anomaly.experiment
    if current is not None and not records.has_verdict(current) and anomaly.fixed_by.strip():
        raise RecordError(in_flight_text(label, anomaly))
    if changes_this_plugin(context, anomaly.target) and not approved:
        raise RecordError(f'{label}: {anomaly.target} is part of this plugin; change it only after the '
                          "user's explicit yes, then pass --approved")


def archive_for_declare(home, anomaly):
    """Archive the anomaly's last experiment (records.archive_experiment) when it has a result or a fix, unless
    the addenda file its fix names still holds its line."""
    current = anomaly.experiment
    if not ((current is not None and current.result) or anomaly.fixed_by.strip()):
        return
    label = f'experiment for {anomaly.signature}'
    path = addenda.addendum_file(home, anomaly)
    if path is not None and addenda.tagged_line(path, anomaly.signature) is not None:
        if not records.has_verdict(current):
            raise RecordError(in_flight_text(label, anomaly))
        held = addenda.home_relative(home, path)
        raise RecordError(f'{label}: {held} still holds the line of the last experiment; '
                          f"remove it first with `calibrate drop {anomaly.signature} --reason '<text>'`")
    records.archive_experiment(anomaly)


def check_whole_batch(anomalies, anomaly, signatures):
    """Refuse a declare that names only part of the batch whose open experiment the anomaly holds: the members left
    out would keep the old batch id while the named ones get a new one."""
    current = anomaly.experiment
    if current is None or current.result or not current.batch:
        return
    missing = [member.signature for member in records.batch_members(anomalies, anomaly)
               if member.signature not in signatures]
    if missing:
        raise RecordError(f'experiment for {anomaly.signature}: it is one batch with {", ".join(missing)}; '
                          'name every member of the batch in this declare')


DRAFT_FIELDS = ('expect', 'metric', 'guard', 'kind', 'skill', 'check_by')   # the values a declare takes from a draft


def check_same_draft(label, anomaly, draft, given):
    """Refuse a batch whose later member holds an undeclared draft (no result, no declared_on) that differs from
    `draft`, the first member's, in a field of DRAFT_FIELDS the command line leaves out (not in `given`): the batch
    takes that value from the first one, so the other draft's would be lost."""
    current = anomaly.experiment
    if current is None or current.result or current.declared_on:
        return
    if any(getattr(current, key) != getattr(draft, key) for key in DRAFT_FIELDS if key not in given):
        raise RecordError(f'{label}: {anomaly.signature} holds a draft that differs from the first one; '
                          f'name {anomaly.signature} first, declare it alone, or make the drafts match')


def new_batch_id(anomalies):
    """BATCH_ID_BYTES random bytes in hex that no experiment of `anomalies` holds as its batch id."""
    used = {anomaly.experiment.batch for anomaly in anomalies if anomaly.experiment is not None}
    while True:
        batch = secrets.token_hex(BATCH_ID_BYTES)
        if batch not in used:
            return batch


def check_overdue(anomalies, today, label):
    """Refuse a new experiment while more than OVERDUE_LIMIT experiments are past their check date with no verdict:
    no result and a check date on or before `today` (records.is_due; not the session trigger of
    trends.experiment_due), or `inconclusive` and a moved check date on or before `today` (trends.moved_date_come,
    waiting on `decide`); each with a fix recorded. A switch-over (an experiment with a `skill`, ADR-0013) is left
    out: its check date alone never makes it due, so `verify` and `decide` refuse it and it must not block a
    declare. A batch counts once (records.one_per_batch)."""
    overdue = len(records.one_per_batch(
        anomaly for anomaly in anomalies if anomaly.experiment is not None and not anomaly.experiment.skill
        and (records.is_due(anomaly, today) or trends.moved_date_come(anomaly, today))))
    if overdue > OVERDUE_LIMIT:
        raise RecordError(f'{label}: {overdue} experiments are past their check date with no verdict, more than '
                          f'{OVERDUE_LIMIT}; verify or decide them first (`calibrate verify`, `calibrate decide`)')


def plugin_head(context):
    """The full sha of the plugin checkout's HEAD (gitrepo.plugin_repo), or '' with no checkout or no commit."""
    plugin = gitrepo.plugin_repo(context.plugin_root, context.profile)
    return '' if plugin is None else gitrepo.resolve_commit(plugin[0], 'HEAD') or ''


def plugin_commits_line(context, experiment):
    """Verify's line with the number of commits to the plugin's PLUGIN_CODE folders since the experiment's `commit`, a
    warning only; a `not counted` line when that commit is not an ancestor of HEAD; None when it has no `commit`, there
    is no plugin checkout, or the sha names no commit there."""
    plugin = gitrepo.plugin_repo(context.plugin_root, context.profile) if experiment.commit else None
    if plugin is None:
        return None
    repo, folder = plugin
    lead = f'- plugin changes since the declare ({gitrepo.short(experiment.commit)}):'
    try:
        count = gitrepo.commits_since(repo, experiment.commit, [Path(folder) / name for name in PLUGIN_CODE])
    except gitrepo.NotAncestor:
        return f'{lead} not counted, the commit is not an ancestor of HEAD (a warning only)'
    if count is None:
        return None
    return (f'{lead} {flags.plural(count, "commit")} to {" and ".join(f"{name}/" for name in PLUGIN_CODE)} '
            '(a warning only)')


def run_declare(args, environ):
    """One experiment for every `--signature`: with several, each anomaly gets the same block and one new `batch`
    id (ADR-0031); options left out keep the draft of the first one."""
    context = digest.context_from_args(args, environ, strict=True)
    home, today = context.home, args.today
    anomalies = addenda.writable(context)
    members = [addenda.find(anomalies, signature) for signature in dict.fromkeys(args.signature)]
    signatures = [member.signature for member in members]
    label = f'experiment for {", ".join(signatures)}'
    for member in members:
        check_declarable(context, member, args.approved)
        check_whole_batch(anomalies.values(), member, signatures)
    check_overdue(list(anomalies.values()), today, label)
    anomaly = members[0]
    current = anomaly.experiment
    draft = current if current is not None and not current.result else records.Experiment()
    given = {key for key in DRAFT_FIELDS if getattr(args, key) is not None}   # the values the command line gives
    for member in members[1:]:
        check_same_draft(label, member, draft, given)
    expect = (args.expect if args.expect is not None else draft.expect).strip()
    metric = only_one(args.metric, 'primary metric') or draft.metric
    guard = only_one(args.guard, 'guard metric') or draft.guard
    if not expect:
        raise RecordError(f'{label}: --expect is required: the effect you expect, in one line')
    if not metric.strip():
        raise RecordError(f'{label}: --metric is required: exactly one primary metric')
    if not guard.strip():
        raise RecordError(f'{label}: --guard is required: exactly one guard metric that must not get worse')
    metric, guard = verdict_metrics.experiment_metrics(label, metric, guard)
    privacy.check_text(label, 'expect', expect, SIGHTING_MAX_CHARS)
    kind = args.kind if args.kind is not None else draft.kind
    if kind not in ('',) + SESSION_KINDS:
        raise RecordError(f'{label}: kind {kind!r} must be one of {", ".join(SESSION_KINDS)}')
    skill = (args.skill if args.skill is not None else draft.skill).strip()
    if skill and verdict_metrics.resolve_metric(metric).per_ticket:
        raise RecordError(f'{label}: the metric {metric} takes no skill, got {skill} (clear a drafted one with '
                          "--skill ''): a switch-over compares sessions, not tickets")
    build_skills = profile.build_skills(context.profile)
    if skill and kind != 'build':
        named = '--skill' if args.skill is not None else (f'the drafted skill {skill} (clear it with '
                                                         "--skill '')")
        raise RecordError(f'{label}: {named} needs --kind build: a switch-over compares build sessions')
    if skill and skill not in build_skills:
        raise RecordError(f"{label}: --skill {skill} is not in the profile's build_skills "
                          f'({", ".join(build_skills) or "none"}); add it beside the old skill first')
    check_by = check_date(label, args.check_by, today) if args.check_by else (
        draft.check_by if records.is_date(draft.check_by) and draft.check_by >= today.isoformat() else '')
    if args.effort is not None:
        if args.effort not in EFFORTS:
            raise RecordError(f'{label}: effort {args.effort!r} must be one of {", ".join(EFFORTS)}')
        for member in members:
            member.effort = args.effort
    earlier = list(dict.fromkeys(text for member in members for text in tried_before(anomalies.values(), member)))
    batch = new_batch_id(anomalies.values()) if len(members) > 1 else ''
    commit = plugin_head(context)
    for member in members:
        archive_for_declare(home, member)
        member.experiment = records.Experiment(expect=expect, metric=metric, guard=guard, kind=kind, skill=skill,
                                               batch=batch, declared_on=today.isoformat(), commit=commit,
                                               check_by=check_by)
    lines = [f'declared: {", ".join(signatures)} · metric {metric} · guard {guard} · kind {kind or "any"} · '
             + (f'skill {skill} · due after {EXPERIMENT_CHECK_SESSIONS} {skill} sessions' if skill else
                f'check by {check_by or f"the fix day + {EXPERIMENT_CHECK_DAYS} days"}')
             + (f' · batch {batch}' if batch else '')]
    if verdict.is_watched(verdict_metrics.resolve_metric(guard)):
        lines.append(f'guard: {guard} is watched by the quality alarm of the digest, not judged per experiment '
                     '(ADR-0054)')
    if skill:
        lines.append(f'switch-over: {switch_over_text(kind, skill)}')
    if kind:
        sessions = recent_sessions_by_kind(context)[kind]
        lines.append(f'kind: {sessions} {kind} sessions in the last {BASELINE_DAYS} days'
                     + ('' if sessions >= EXPERIMENT_CHECK_SESSIONS else
                        f'; fewer than {EXPERIMENT_CHECK_SESSIONS}, so before and after will be thin: '
                        "leave --kind out (declare again with --kind '') unless the user wants this kind"))
    judgeable = verdict_metrics.first_judgeable_fix_day(context)
    if (verdict_metrics.is_sighting_metric(metric) and not verdict.is_rare_event(metric)
            and (judgeable is None or judgeable > today)):
        began = verdict_metrics.backlog_start(context)
        lines.append(f'backlog: {metric} counts sightings, and '
                     + (f'the backlog starts on {began}, so a fix can be judged on it only from {judgeable}'
                        if began else 'the backlog has no sightings yet, so it cannot be judged')
                     + '; until then the verdict stays inconclusive. Consider the guard interrupts, '
                       'and a number such as active minutes as the metric')
    lines += [f'tried before: {text}' for text in earlier]
    require_writable(home, signatures)
    lines.append(observe.save_anomalies(home, today, anomalies, signatures,
                                        COMMIT_PREFIX + f'declare {", ".join(signatures)}'))
    lines.append(f'next: make the change, then record it with `calibrate fix --signature {anomaly.signature} '
                 '--ref <commit or file>`')
    print('\n'.join(lines))
    return 0


def check_fixable(anomaly):
    """Refuse a fix for the anomaly: no open experiment, a fix already recorded, or an experiment that
    `calibrate declare` did not write."""
    label = f'fix for {anomaly.signature}'
    experiment = anomaly.experiment
    if experiment is None or experiment.result:
        raise RecordError(f'{label}: no open experiment; declare one before the change (`calibrate declare`)')
    if anomaly.fixed_by.strip():
        raise RecordError(f'{label}: the fix is already recorded ({anomaly.fixed_by})')
    if not records.is_date(experiment.declared_on):
        raise RecordError(f'{label}: the experiment was not declared with `calibrate declare`; declare it first, '
                          'before the change')


def check_skill_budget(context, label, ref, budget):
    """Refuse a fix whose ref is a commit of the plugin checkout that adds more lines than it removes in a plugin
    `SKILL.md`, unless `budget` (the line removed or merged, or why none can go) is given. Returns BUDGET_SKIPPED when
    there is no commit to count: no plugin checkout (gitrepo.plugin_repo), or a ref that names no commit there, such as
    a file; else None."""
    plugin = gitrepo.plugin_repo(context.plugin_root, context.profile)
    commit = None if plugin is None else gitrepo.resolve_commit(plugin[0], ref.strip())
    if commit is None:
        return BUDGET_SKIPPED
    repo, folder = plugin
    skill_dirs = [folder / 'skills', *hosts.extra_skill_dirs(folder)]
    skill_roots = {PurePosixPath(spec) for spec in gitrepo.relative_specs(repo, skill_dirs)}
    changes = gitrepo.line_changes(repo, gitrepo.merge_range(commit))
    grown = [f'{path} (+{added - deleted})' for added, deleted, path in changes
             if added > deleted and PurePosixPath(path).name == flags.SKILL_FILE
             and PurePosixPath(path).parent.parent in skill_roots]
    if grown and not budget:
        raise RecordError(f'{label}: {gitrepo.short(commit)} adds more lines than it removes in {", ".join(grown)}; '
                          "pass --budget '<the line removed or merged, or why none can go>'")
    return None


def run_fix(args, environ):
    """Record the fix in the anomaly and, for a batch experiment, in every member (records.batch_members): the
    same ref and date in each, and the `--budget` text (check_skill_budget) in each one's `## Addenda log`."""
    context = digest.context_from_args(args, environ, strict=True)
    home, today, anomalies = context.home, args.today, addenda.writable(context)
    anomaly = addenda.find(anomalies, args.signature)
    members = records.batch_members(anomalies.values(), anomaly)
    for member in members:
        check_fixable(member)
    signatures = [member.signature for member in members]
    label = f'fix for {anomaly.signature}'
    experiment = anomaly.experiment
    for value in (experiment.metric, experiment.guard):
        verdict_metrics.resolve_metric(value)
    day = date.fromisoformat(args.date) if args.date and records.is_date(args.date) else None
    if args.date and day is None:
        raise RecordError(f'{label}: --date {args.date!r} must be a date like {today.isoformat()}')
    day = day or today
    if day > today:
        raise RecordError(f'{label}: --date {day} is in the future')
    if day < date.fromisoformat(experiment.declared_on):
        raise RecordError(f'{label}: --date {day} is before the experiment was declared '
                          f'({experiment.declared_on}); a fix is declared before the change')
    addendum = None if args.addendum is None else checked_addendum(context, anomaly, label, args.addendum, environ)
    ref = args.ref if addendum is None else addenda.home_relative(home, addendum.path)
    privacy.check_text(label, 'ref', ref.strip(), SIGHTING_MAX_CHARS)
    budget = (args.budget or '').strip()
    if budget:
        privacy.check_text(label, 'budget', budget, SIGHTING_MAX_CHARS)
    fixed_by = records.fixed_by_text(day, ref)
    skipped = check_skill_budget(context, label, ref, budget)
    for member in members:
        member.fixed_by = fixed_by
        member.status = 'fixed'
        if budget:
            addenda.log_line(member, f'budget {day.isoformat()} · {budget}')
        if not records.is_date(member.experiment.check_by):
            member.experiment.check_by = (day + timedelta(days=EXPERIMENT_CHECK_DAYS)).isoformat()
    require_writable(home, signatures, *([] if addendum is None else [addendum.path]))
    written = [] if addendum is None else write_addendum(home, anomaly, addendum)
    if experiment.skill:
        lines = [f'fixed: {", ".join(signatures)} · fixed_by {anomaly.fixed_by} · due after '
                 f'{EXPERIMENT_CHECK_SESSIONS} {experiment.skill} sessions (the check date alone does not make a '
                 'switch-over due)', f'switch-over: {switch_over_text(experiment.kind, experiment.skill)}']
    else:
        if verdict_metrics.is_fix_rounds_metric(experiment.metric):
            after = f' or after {EXPERIMENT_CHECK_TICKETS} counted tickets of {VERDICT_MIN_UNITS} or more units'
        else:
            after = f' or after {EXPERIMENT_CHECK_SESSIONS} {experiment.kind} sessions' if experiment.kind else ''
        lines = [f'fixed: {", ".join(signatures)} · fixed_by {anomaly.fixed_by} · check by {experiment.check_by}'
                 + after]
    if skipped:
        lines.append(skipped)
    lines.append(observe.save_anomalies(home, today, anomalies, signatures,
                                        COMMIT_PREFIX + f'fix {", ".join(signatures)}'))
    print('\n'.join(written + lines))
    return 0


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


VERIFY_RULES = (VERDICT_RULE, RARE_EVENT_RULE, SHARED_GUARD_RULE)   # a reason that ends with one was written by verify


def check_again(anomaly):
    """Refuse `verify --again` for a result verify did not write (none, or the user's), and for a revert of a fix
    that is a line of an addenda file: the revert removed that line, and a new verdict would not bring it back."""
    label = f'verify --again for {anomaly.signature}'
    experiment = anomaly.experiment
    if experiment is None or not experiment.result or not experiment.reason.endswith(VERIFY_RULES):
        raise RecordError(f'{label}: verify did not write its result '
                          f'({getattr(experiment, "reason", "") or "no result"})')
    ref = anomaly.fixed_by.partition(FIXED_BY_SEPARATOR)[2].strip()
    if experiment.result == 'revert' and ref.startswith(f'{ADDENDA_DIR}/'):
        raise RecordError(f'{label}: its fix was a line of {ref}, which the revert removed; declare it again instead')


def came_back(anomaly):
    """True when the anomaly has a sighting dated after its fix day."""
    fix_day = records.fix_date(anomaly)
    return any(day is not None and day > fix_day for day in map(records.sighting_day, anomaly.sightings))


def run_verify(args, environ):
    context = digest.context_from_args(args, environ, strict=True)
    anomalies = addenda.writable(context)
    seen = next((a for a in context.anomalies if a.signature == args.signature), None)
    if seen is None:
        raise RecordError(f'no anomaly {args.signature!r} in home')
    members = records.batch_members(anomalies.values(), anomalies[seen.signature])
    if args.again:
        check_again(seen)
        for experiment in [seen.experiment] + [member.experiment for member in members]:
            experiment.result = experiment.reason = ''
    reason = trends.experiment_due(context, seen)
    if reason is None:
        raise RecordError(f'the experiment of {seen.signature} is not due')
    found = verdict.verdict(context, seen)
    signatures = [member.signature for member in members]
    lines = [f'verify: {", ".join(signatures)} ({reason})']
    if seen.experiment.skill:
        lines.append(f'switch-over: {switch_over_text(seen.experiment.kind, seen.experiment.skill)}')
    lines += verdict.reading_lines(found)
    if found.fall_backs is not None:
        lines.append(f'- fall-backs: {found.fall_backs} (in neither side)')
    if found.no_factor:
        lines.append(f'- sessions skipped for a model with no factor: {found.no_factor}')
    if found.no_meta:
        lines.append(f'- sessions skipped for a spawn without .meta.json: {found.no_meta}')
    if not verdict.is_rare_event(found.readings[0].name):
        lines.append(f'- {verdict_metrics.SIGHTINGS_SINCE_FIX}: {found.sightings_since}')
    on_fix_day = verdict.fix_day_line(seen, found)
    if on_fix_day:
        lines.append(on_fix_day)
    changes = plugin_commits_line(context, seen.experiment)
    if changes:
        lines.append(changes)
    lines.append(f'result: {found.result} ({found.reason})')
    if found.result != 'inconclusive' or reason != trends.DUE_FOR_DECISION:
        require_writable(context.home, signatures, *addendum_files(context.home, members, found.result))
    if found.result != 'inconclusive':
        removed = [line for member in members for line in write_result(context.home, member, found.result,
                                                                       found.reason)]
        reopened = ('' if found.result != 'revert' else
                    '; the anomaly is reopened' if len(members) == 1 else '; the anomalies are reopened')
        lines += [f'written: result {found.result}{reopened}'] + removed
    elif reason == trends.DUE_FOR_DECISION:
        still = ('still inconclusive: the guard rise is still shared;' if found.reason.endswith(SHARED_GUARD_RULE)
                 else 'still inconclusive after the moved check date:')
        lines.append(f'{still} the user decides (`calibrate decide --signature {seen.signature} --result keep|revert`)')
        print('\n'.join(lines))
        return 0
    else:
        shared = found.reason.endswith(SHARED_GUARD_RULE)
        check_by = (args.today + timedelta(days=0 if shared else EXPERIMENT_CHECK_DAYS)).isoformat()
        for member in members:
            write_result(context.home, member, 'inconclusive', found.reason)
            member.experiment.check_by = check_by
        lines.append('written: result inconclusive; ' + (
            f'the user decides (`calibrate decide --signature {seen.signature} --result keep|revert`)' if shared
            else f'check date moved once, to {check_by}'))
    if args.again and found.result != 'revert':
        fixed = [member for member in members if member.status == 'reopened' and not came_back(member)]
        for member in fixed:
            member.status = 'fixed'
        if fixed:
            lines.append(f'written: status fixed again for {", ".join(m.signature for m in fixed)} '
                         '(no sighting after the fix day)')
    lines.append(observe.save_anomalies(context.home, args.today, anomalies, signatures,
                                        COMMIT_PREFIX + f'verify {", ".join(signatures)}'))
    print('\n'.join(lines))
    return 0


def measurable(anomaly):
    try:
        verdict.verdict_inputs(anomaly)
    except RecordError:
        return False
    return True


ALARM_CATEGORIES = ', '.join(verdict.guard_category(name) for name in ALARM_GUARDS)


def firing_alarm(context, members, category, signature):
    """The first firing Alarm (alarm.read_alarms) of the watched guard `category` (`rework` or `rework sightings`)
    whose names include a member of the batch; RecordError for an unknown category or when no firing line names one;
    `signature` is the one the user passed, named in the refusals."""
    label = f'decide --alarm {category} for {signature}'
    guard = next((name for name in ALARM_GUARDS if category in (name, verdict.guard_category(name))), None)
    if guard is None:
        raise RecordError(f'{label}: no alarm of that name; the alarms are: {ALARM_CATEGORIES}')
    signatures = {member.signature for member in members}
    for found in alarm.read_alarms(context):
        if found.guard == guard and found.state == alarm.ALARM and signatures & {a.signature for a in found.names}:
            return found
    raise RecordError(f'{label}: no firing {guard} alarm names it; see the quality alarms of the digest')


def run_decide(args, environ):
    """Write the user's result into the anomaly and, for a batch experiment, into every member
    (records.batch_members); each member must be due and beyond the numbers. With `--alarm` the result is a revert
    that a firing alarm line names (firing_alarm), whatever the result and the due state of the experiment (D-9)."""
    if args.alarm and args.result != 'revert':
        raise RecordError(f'decide --alarm {args.alarm} for {args.signature}: --alarm takes only --result revert')
    context = digest.context_from_args(args, environ, strict=True)
    anomalies = addenda.writable(context)
    anomaly = addenda.find(anomalies, args.signature)
    members = records.batch_members(anomalies.values(), anomaly)
    reason, on_alarm = 'decided by the user', ''
    if args.alarm:
        found = firing_alarm(context, members, args.alarm, args.signature)
        where = f'on the {found.guard} alarm ({found.kind})'
        on_alarm = f' {where}'
        reason = f'reverted by the user {where}; it was {anomaly.experiment.result or "pending"}; ADR-0054'
    else:
        for member in members:
            due = trends.experiment_due(context, member)
            if due is None:
                raise RecordError(f'the experiment of {member.signature} is not due')
            if due != trends.DUE_FOR_DECISION and measurable(member):
                raise RecordError(f'the numbers can still judge {member.signature}: run `calibrate verify` first')
    signatures = [member.signature for member in members]
    require_writable(context.home, signatures, *addendum_files(context.home, members, args.result))
    removed = [line for member in members for line in write_result(context.home, member, args.result, reason)]
    print('\n'.join([f'decided: {", ".join(signatures)} result {args.result}{on_alarm}'
                     + ('; reopened' if args.result == 'revert' else '')] + removed))
    print(observe.save_anomalies(context.home, args.today, anomalies, signatures,
                                 COMMIT_PREFIX + f'decide {", ".join(signatures)}'))
    return 0


def run_close(args, environ):
    context = digest.context_from_args(args, environ, strict=True)
    home, anomalies = context.home, addenda.writable(context)
    status = 'stale' if args.stale else 'wontfix'
    for signature in args.signature:
        anomaly = addenda.find(anomalies, signature)
        if not anomaly.active:
            raise RecordError(f'anomaly {signature} is already {anomaly.status}')
        anomaly.status = status
    require_writable(home, args.signature)
    print('\n'.join(f'closed: {s} is {status}' for s in args.signature))
    print(observe.save_anomalies(home, args.today, anomalies, args.signature,
                                 COMMIT_PREFIX + 'close ' + ', '.join(args.signature)))
    return 0


def run_merge(args, environ):
    context = digest.context_from_args(args, environ, strict=True)
    home, anomalies = context.home, addenda.writable(context)
    kept, folded = addenda.find(anomalies, args.into), addenda.find(anomalies, args.source)
    if kept.signature == folded.signature or kept.kind != folded.kind or not (kept.active and folded.active):
        raise RecordError('merge needs two different open or reopened anomalies of the same kind')
    merged = records.merge_anomalies(kept, folded)
    if merged is not None:
        anomalies[kept.signature] = kept = merged
    require_writable(home, [kept.signature, folded.signature])
    folded.status = 'wontfix'
    folded.sections.append((MERGED_HEADING, f'Merged into {kept.signature} on {args.today.isoformat()}.'))
    print(f'merged: {folded.signature} into {kept.signature} (seen {kept.occurrences} times, score {kept.score})')
    print(observe.save_anomalies(home, args.today, anomalies, [kept.signature, folded.signature],
                                 COMMIT_PREFIX + f'merge {folded.signature} into {kept.signature}'))
    return 0


def run_drop(args, environ):
    context = digest.context_from_args(args, environ, strict=True)
    home, today, anomalies = context.home, args.today, addenda.writable(context)
    anomaly = addenda.find(anomalies, args.signature)
    label = f'drop for {anomaly.signature}'
    path = addenda.addendum_file(home, anomaly)
    if path is None or addenda.tagged_line(path, anomaly.signature) is None:
        raise RecordError(f'{label}: no addenda line is tagged with {anomaly.signature} in the file its fix names '
                          f'({anomaly.fixed_by or "none"})')
    experiment = anomaly.experiment
    if not records.has_verdict(experiment):
        check_by = (experiment.check_by if experiment else '') or '?'
        raise RecordError(f'{label}: the experiment has no verdict yet; an experiment ends with a verdict, so judge '
                          f'it with `calibrate verify` once its check date {check_by} has come')
    reason = args.reason.strip()
    if not reason:
        raise RecordError(f'{label}: --reason is empty; say why the line goes, in one line')
    privacy.check_text(label, 'reason', reason, SIGHTING_MAX_CHARS)
    require_writable(home, [anomaly.signature], path)
    addenda.log_line(anomaly, f'dropped {today.isoformat()} · {reason}')
    lines = remove_addendum(home, anomaly, path)
    lines.append(f'dropped: {anomaly.signature}; the result {experiment.result} stays')
    lines.append(observe.save_anomalies(home, today, anomalies, [anomaly.signature],
                                        COMMIT_PREFIX + f'drop the addendum of {anomaly.signature}'))
    print('\n'.join(lines))
    return 0


def week_dollars(context):
    """(dollars, dollars by model, unpriced calls by model) of the metrics rows whose `last_ts` falls in the last
    USAGE_DAYS days (trends.window_start), the day in the clock of context.now; the dollars are each row's
    unit_report.dollars_of, and a row without them adds nothing."""
    since = trends.window_start(context.today, USAGE_DAYS)
    total, by_model, unpriced = 0.0, Counter(), Counter()
    for row in context.metrics_rows:
        day, dollars = trends.session_day(row, context.now.tzinfo, 'last_ts'), unit_report.dollars_of(row)
        if day is None or not since <= day <= context.today or dollars is None:
            continue
        total += dollars
        for key, into in (('by_model', by_model), ('unpriced_calls_by_model', unpriced)):
            values = row['cost_usd'].get(key)
            for model, value in (values.items() if isinstance(values, dict) else ()):
                if records.number(value) is not None:
                    into[model] += value
    return total, by_model, unpriced


def usage_median(path):
    """(median list-price dollars per plan percent, lines read) over the lines of the usage file `path` that hold a
    number `usd_7d` and a `usage_pct` above 0."""
    ratios = [line['usd_7d'] / line['usage_pct'] for line in files.load_lines(path)
              if records.number(line.get('usd_7d')) is not None and (records.number(line.get('usage_pct')) or 0) > 0]
    return (median(ratios) if ratios else None), len(ratios)


def store_usage(path, record):
    """Write the usage line `record` to the usage file `path`, one line per date so each date counts once in the
    median: the first line of its date becomes `record` and any later one of that date goes, every other line stays
    as it is (a damaged one included); with no line of its date it is appended. True when a line was replaced."""
    day = record['date']
    if not any(line.get('date') == day for line in files.load_lines(path)):
        files.append_line(path, record)
        return False
    kept = []
    for line in files.read_input(path).splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        if not (isinstance(row, dict) and row.get('date') == day):
            kept.append(line)
        elif record is not None:
            kept.append(files.dump(record))
            record = None
    files.write_lines(path, kept)
    return True


def run_usage(args, environ):
    """The last USAGE_DAYS days of list-price dollars by model, and the models with no price row; `--pct` stores
    {date, usd_7d, usage_pct} in USAGE_FILE in home (store_usage); from USAGE_MEDIAN_MIN_LINES lines on, the median dollars per
    plan percent."""
    low, high = USAGE_PCT_RANGE
    if args.pct is not None and not low <= args.pct <= high:
        raise RecordError(f'--pct {args.pct}: the /usage percentage is a whole number from {low} to {high}')
    context = digest.context_from_args(args, environ)
    total, by_model, unpriced = week_dollars(context)
    since = trends.window_start(context.today, USAGE_DAYS)
    lines = [f'usage: {total:.2f} list-price dollars of the sessions that ended from {since} to {context.today}, '
             'by model:']
    lines += [f'- {model}: {dollars:.2f}' for model, dollars in by_model.most_common()]
    if unpriced:
        lines.append('unpriced (no price row, not in the dollars): '
                     + ', '.join(f'{model} {flags.plural(calls, "call")}' for model, calls in unpriced.most_common()))
    path = context.home / USAGE_FILE
    if args.pct is not None:
        replaced = store_usage(path, records_lines.usage_record(context.today.isoformat(), round(total, 6), args.pct))
        lines.append(f'stored: {context.today} · {total:.2f} dollars · {args.pct}% of the plan, in {USAGE_FILE}')
        lines.append(observe.commit_home(context.home, [path], COMMIT_PREFIX + f'usage {args.pct}% on {context.today}'
                                         + (' (replaced)' if replaced else '')))
    per_pct, count = usage_median(path)
    if count >= USAGE_MEDIAN_MIN_LINES:
        lines.append(f'median: {per_pct:.2f} list-price dollars per plan percent, over {count} lines of {USAGE_FILE}')
    print('\n'.join(lines))
    return 0


def register(commands, common):
    command = commands.add_parser('calibrate', help='plan, declare, fix and verify experiments for the weekly review')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    folders = digest.folder_options()

    def action(name, handler, help_text, routed=True):
        parser = actions.add_parser(name, parents=[common, folders], help=help_text)
        parser.set_defaults(handler=denied.routed(handler) if routed else handler)
        return parser

    action('plan', run_plan, 'housekeeping and the open problems grouped by scope', routed=False)   # plan only reads
    effort = action('effort', run_effort, 'set the effort of anomalies')
    effort.add_argument('--set', action='append', required=True, help='signature=S|M|L (repeatable)')
    declare = action('declare', run_declare, 'record an experiment before the change')
    declare.add_argument('--signature', action='append', required=True,
                         help='repeatable: several make one batch experiment, the same block in each anomaly')
    declare.add_argument('--expect', help='the effect you expect, one line')
    declare.add_argument('--metric', action='append', help='exactly one primary metric (see `plan`)')
    declare.add_argument('--guard', action='append',
                         help=GUARD_HELP)
    declare.add_argument('--kind', help=f'the session kind it is measured on: {", ".join(SESSION_KINDS)}')
    declare.add_argument('--skill', help='a switch-over (needs --kind build): the new skill, named in build_skills '
                                         'beside the old one; compares the sessions that ran it with those that did not')
    declare.add_argument('--check-by', dest='check_by',
                         help=f'date; default: set by `fix` to the fix day + {EXPERIMENT_CHECK_DAYS} days')
    declare.add_argument('--effort', help=f'{", ".join(EFFORTS)}')
    declare.add_argument('--approved', action='store_true',
                         help="only after the user's explicit yes to changing this plugin")
    fix = action('fix', run_fix, 'record the change after it landed')
    fix.add_argument('--signature', required=True)
    change = fix.add_mutually_exclusive_group(required=True)
    change.add_argument('--ref', help='the commit or file that holds the change')
    change.add_argument('--addendum', help="the rule line to append to the target skill's or agent's addenda file "
                                           'in home; that file becomes the ref')
    fix.add_argument('--budget', help='for a commit that adds more lines than it removes in a plugin SKILL.md: the line '
                                      'removed or merged, or why none can go; recorded with the fix')
    fix.add_argument('--date', help='the day it landed (default today)')
    verify = action('verify', run_verify, 'judge a due experiment and write its result')
    verify.add_argument('--signature', required=True)
    verify.add_argument('--again', action='store_true',
                        help='judge again a result verify wrote, under the rules of today (ADR-0053)')
    decide = action('decide', run_decide, "write the user's result for an experiment the numbers cannot judge")
    decide.add_argument('--signature', required=True)
    decide.add_argument('--result', required=True, choices=('keep', 'revert'))
    decide.add_argument('--alarm', help='revert an experiment a firing quality alarm line names (ADR-0054): '
                                        f'{ALARM_CATEGORIES}; '
                                        'takes only --result revert')
    close = action('close', run_close, 'mark anomalies wontfix, or stale with --stale')
    close.add_argument('--signature', action='append', required=True)
    close.add_argument('--stale', action='store_true',
                       help='write the status stale instead of wontfix (the stale offers of `plan`)')
    merge = action('merge', run_merge, 'fold a near-duplicate into the anomaly that stays')
    merge.add_argument('--into', required=True, help='the anomaly that stays')
    merge.add_argument('--from', dest='source', required=True, help='the anomaly folded in (becomes wontfix)')
    drop = action('drop', run_drop, 'remove the addenda line of an experiment that has a verdict; the result stays')
    drop.add_argument('signature', help='the experiment whose line goes')
    drop.add_argument('--reason', required=True, help="why the line goes, one line; logged under the anomaly's "
                                                      f'## {addenda.LOG_HEADING}')
    usage = action('usage', run_usage, f'the list-price dollars of the last {USAGE_DAYS} days by model; --pct stores '
                                       "the week's /usage plan percentage")
    usage.add_argument('--pct', type=int, help=f'the /usage plan percentage of the week, {USAGE_PCT_RANGE[0]} to '
                                               f'{USAGE_PCT_RANGE[1]}; one line in {USAGE_FILE} in home')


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

