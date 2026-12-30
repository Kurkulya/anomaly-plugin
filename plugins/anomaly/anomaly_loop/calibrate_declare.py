"""calibrate_declare: the code that declares an experiment before a change and records the change after it landed.
`calibrate` registers run_declare and run_fix as the handlers of `declare` and `fix`.

  declare  write the experiment BEFORE the change: expect, one metric, one guard, check_by, kind,
           and for a switch-over the new skill (ADR-0013); several `--signature` values make one batch
           experiment: the same block, with one `batch` id, in each anomaly (ADR-0031); `--effort` sets the effort
           of every named anomaly; with a plugin checkout the block's `commit` is its HEAD; a guard the quality
           alarm watches (ADR-0054) is said so, and the `backlog:` warning covers only a primary metric that counts
           sightings, other than `sightings since the fix`; refused while more than OVERDUE_LIMIT experiments are past
           their check date with no verdict (check_overdue); an option left out keeps the draft of the first anomaly,
           except a drafted check_by that is past or not a date; also refused for an unknown signature, an anomaly
           that is not an active problem, a workflow fix below the gate (calibrate_common.workflow_gate), an
           experiment in flight, only part of an open batch, a draft that differs from the first one
           (check_same_draft), an addenda line of the last experiment still in its file (archive_for_declare), or a
           missing or wrong value; prints the `declared:` line, then what applies: the watched guard, the switch-over,
           the sessions of the kind, the `backlog:` warning and each reverted attempt (`tried before:`), then the
           `commit:` line and the `next:` step
  fix      record the change AFTER it landed: `fixed_by` = `YYYY-MM-DD · <ref>`, status fixed, in every
           anomaly of a batch experiment with any member's signature; `--ref` names the commit or file that holds
           the change; a commit that adds more lines than it removes in a plugin SKILL.md is refused unless
           `--budget` says what goes or why nothing can (check_skill_budget); the `--budget` text goes into the
           `## Addenda log` of each anomaly; with `--addendum` the CLI makes the change itself, a line in an addenda
           file in home (ADR-0023); refused when a plugin checkout is set (calibrate_common.ADDENDUM_CHECKOUT_SET);
           `--date` is the day it landed (default today), not in the future; refused for an unknown signature, with no
           open declared experiment or a fix already recorded (check_fixable), for a metric or guard that
           verdict_metrics.resolve_metric does not know, for a wrong `--date`, `--ref` or `--budget`, for an addendum
           that fails checked_addendum, and for an addenda file that is full or already holds a line of this
           experiment (addenda.append_line); prints the `addendum:` line with its own `commit:` line, the `fixed:` line
           with when the experiment is due, the switch-over, BUDGET_SKIPPED with no commit to count, and the `commit:`
           line

Declaring (ADR-0002). An experiment is declared before the change: one metric, one guard from
constants.QUALITY_GUARDS, and `declared_on` = today; `fix` refuses a fix dated before it, and sets a blank
check_by to the fix day + EXPERIMENT_CHECK_DAYS. A target that is this plugin (`<plugin>:<anything>` in any case,
or a path inside the plugin folder or its checkout) needs --approved.
"""
import secrets
import sys
from collections import namedtuple
from datetime import date, timedelta
from pathlib import Path, PurePosixPath

from . import (addenda, calibrate_common, digest, due, flags, gitrepo, hosts, observe, privacy, profile, records, scans,
               verdict, verdict_metrics)
from .constants import (BASELINE_DAYS, EFFORTS, EXPERIMENT_CHECK_DAYS, EXPERIMENT_CHECK_SESSIONS,
                        EXPERIMENT_CHECK_TICKETS, SESSION_KINDS, SIGHTING_MAX_CHARS, VERDICT_MIN_UNITS)
from .files import RecordError

BATCH_ID_BYTES = 4   # a batch id is this many random bytes in hex, drawn again while an anomaly holds it (new_batch_id)
BUDGET_SKIPPED = ('budget: skipped, no commit of the plugin checkout to count: the ref names none, or no plugin checkout is '
                  'set')
OVERDUE_LIMIT = 10   # `declare` is refused while more experiments than this are past their check date with no verdict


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


Addendum = namedtuple('Addendum', 'path unit line')   # the addenda file, the skill folder or agent file, the rule


def checked_addendum(context, anomaly, label, line, environ):
    """The addendum `fix --addendum` writes for this anomaly, after its checks: no plugin checkout is set
    (gitrepo.plugin_repo; with one the skill itself is changed there), the target is one skill (not one in
    addenda.NO_ADDENDA) or agent of this plugin, and the line is one clean line (privacy.check_text) of printable
    characters only (str.isprintable) that no live deny rule fully matches (scans.deny_regex)."""
    target = anomaly.target.strip()
    plugin = gitrepo.plugin_repo(context.plugin_root, context.profile)
    if plugin is not None:
        raise RecordError(f'{label}: {calibrate_common.ADDENDUM_CHECKOUT_SET}')
    part = addenda.plugin_part(context, target, plugin)
    if part is None or part.unit is None:
        raise RecordError(f'{label}: an addendum adds to one skill or agent of this plugin; the target '
                          f'{target or "(none)"} is not `<plugin>:<skill>`, `<plugin>:<agent>` or a path inside one '
                          'skill folder or agent file')
    if calibrate_common.takes_no_addenda(part):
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
    gate = calibrate_common.workflow_gate(anomaly)
    if gate:
        raise RecordError(f'{label}: {anomaly.category} is a workflow category, score {anomaly.score}; {gate}')
    current = anomaly.experiment
    if current is not None and not records.has_verdict(current) and anomaly.fixed_by.strip():
        raise RecordError(in_flight_text(label, anomaly))
    if calibrate_common.changes_this_plugin(context, anomaly.target) and not approved:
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
    due.experiment_due), or `inconclusive` and a moved check date on or before `today` (due.moved_date_come,
    waiting on `decide`); each with a fix recorded. A switch-over (an experiment with a `skill`, ADR-0013) is left
    out: its check date alone never makes it due, so `verify` and `decide` refuse it and it must not block a
    declare. A batch counts once (records.one_per_batch)."""
    overdue = len(records.one_per_batch(
        anomaly for anomaly in anomalies if anomaly.experiment is not None and not anomaly.experiment.skill
        and (records.is_due(anomaly, today) or due.moved_date_come(anomaly, today))))
    if overdue > OVERDUE_LIMIT:
        raise RecordError(f'{label}: {overdue} experiments are past their check date with no verdict, more than '
                          f'{OVERDUE_LIMIT}; verify or decide them first (`calibrate verify`, `calibrate decide`)')


def plugin_head(context):
    """The full sha of the plugin checkout's HEAD (gitrepo.plugin_repo), or '' with no checkout or no commit."""
    plugin = gitrepo.plugin_repo(context.plugin_root, context.profile)
    return '' if plugin is None else gitrepo.resolve_commit(plugin[0], 'HEAD') or ''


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
    earlier = list(dict.fromkeys(text for member in members
                                 for text in calibrate_common.tried_before(anomalies.values(), member)))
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
        lines.append(f'switch-over: {calibrate_common.switch_over_text(kind, skill)}')
    if kind:
        sessions = calibrate_common.recent_sessions_by_kind(context)[kind]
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
    calibrate_common.require_writable(home, signatures)
    lines.append(observe.save_anomalies(home, today, anomalies, signatures,
                                        calibrate_common.COMMIT_PREFIX + f'declare {", ".join(signatures)}'))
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
    calibrate_common.require_writable(home, signatures, *([] if addendum is None else [addendum.path]))
    written = [] if addendum is None else calibrate_common.write_addendum(home, anomaly, addendum)
    if experiment.skill:
        lines = [f'fixed: {", ".join(signatures)} · fixed_by {anomaly.fixed_by} · due after '
                 f'{EXPERIMENT_CHECK_SESSIONS} {experiment.skill} sessions (the check date alone does not make a '
                 'switch-over due)',
                 f'switch-over: {calibrate_common.switch_over_text(experiment.kind, experiment.skill)}']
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
                                        calibrate_common.COMMIT_PREFIX + f'fix {", ".join(signatures)}'))
    print('\n'.join(written + lines))
    return 0
