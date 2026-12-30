"""calibrate_verdict: the code that judges an experiment from the numbers and writes the user's decision.
`calibrate` registers run_verify and run_decide as the handlers of `verify` and `decide`.

  verify   judge a due experiment from the numbers and write its result; a batch experiment is judged
           once, from any member, and the result is written into every member; an experiment with a `commit`
           also gets the count of commits to the plugin's PLUGIN_CODE folders since it, a warning only; a worse
           `interrupts` guard shared with other experiments (ADR-0053) never reverts by itself: with no other reason
           to revert, the first result is `inconclusive` with the check date set to today, so the user decides at once;
           a sighting-category guard is watched by the quality alarm (ADR-0054), shown but never setting the result;
           `--again` clears a result verify wrote and judges it again (check_again), and a non-revert result sets a
           reopened member with no sighting after the fix day back to `fixed`; a `revert` reopens the anomaly and
           removes its addenda line; any other first `inconclusive` moves the check date once, and after it the user
           decides; refused for an unknown signature, an experiment that is not due or one that cannot be measured
           (verdict.verdict_inputs), and `--again` for a result verify did not write or for the revert of an addenda
           line; prints the `verify:` line, the switch-over, the readings (with the `tickets:` line of a ticket
           metric), the sessions left out, the sightings since the fix and on the fix day, the plugin commits, the
           `result:` line, what was written, each addenda line removed with its own `commit:` line, and the `commit:`
           line of the records; a result that is still `inconclusive` after the moved check date prints that the user
           decides and writes nothing
  decide   the user's result for an experiment the numbers could not judge, into every member of a batch; with
           `--alarm <category>` a revert of an experiment a firing quality alarm line names (firing_alarm), whatever
           its result, with the old result in the reason (ADR-0054); `--result` is keep or revert, and `--alarm`
           takes only revert; refused for an unknown signature; without `--alarm`, also refused while a member is not
           due or the numbers can still judge it; a revert reopens the anomaly and removes its addenda line; `--alarm`
           is refused for an unknown category or when no firing line names the experiment; prints the `decided:` line,
           each addenda line removed with its own `commit:` line, and the `commit:` line of the records
"""
from datetime import timedelta
from pathlib import Path

from . import addenda, alarm, calibrate_common, digest, due, flags, gitrepo, observe, records, verdict, verdict_metrics
from .constants import (ADDENDA_DIR, ALARM_GUARDS, EXPERIMENT_CHECK_DAYS, FIXED_BY_SEPARATOR, PLUGIN_CODE,
                        RARE_EVENT_RULE, SHARED_GUARD_RULE, VERDICT_RULE)
from .files import RecordError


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
    reason = due.experiment_due(context, seen)
    if reason is None:
        raise RecordError(f'the experiment of {seen.signature} is not due')
    found = verdict.verdict(context, seen)
    signatures = [member.signature for member in members]
    lines = [f'verify: {", ".join(signatures)} ({reason})']
    if seen.experiment.skill:
        lines.append(f'switch-over: {calibrate_common.switch_over_text(seen.experiment.kind, seen.experiment.skill)}')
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
    if found.result != 'inconclusive' or reason != due.DUE_FOR_DECISION:
        calibrate_common.require_writable(context.home, signatures,
                                          *calibrate_common.addendum_files(context.home, members, found.result))
    if found.result != 'inconclusive':
        removed = [line for member in members
                   for line in calibrate_common.write_result(context.home, member, found.result, found.reason)]
        reopened = ('' if found.result != 'revert' else
                    '; the anomaly is reopened' if len(members) == 1 else '; the anomalies are reopened')
        lines += [f'written: result {found.result}{reopened}'] + removed
    elif reason == due.DUE_FOR_DECISION:
        still = ('still inconclusive: the guard rise is still shared;' if found.reason.endswith(SHARED_GUARD_RULE)
                 else 'still inconclusive after the moved check date:')
        lines.append(f'{still} the user decides (`calibrate decide --signature {seen.signature} --result keep|revert`)')
        print('\n'.join(lines))
        return 0
    else:
        shared = found.reason.endswith(SHARED_GUARD_RULE)
        check_by = (args.today + timedelta(days=0 if shared else EXPERIMENT_CHECK_DAYS)).isoformat()
        for member in members:
            calibrate_common.write_result(context.home, member, 'inconclusive', found.reason)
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
                                        calibrate_common.COMMIT_PREFIX + f'verify {", ".join(signatures)}'))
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
            why = due.experiment_due(context, member)
            if why is None:
                raise RecordError(f'the experiment of {member.signature} is not due')
            if why != due.DUE_FOR_DECISION and measurable(member):
                raise RecordError(f'the numbers can still judge {member.signature}: run `calibrate verify` first')
    signatures = [member.signature for member in members]
    calibrate_common.require_writable(context.home, signatures,
                                      *calibrate_common.addendum_files(context.home, members, args.result))
    removed = [line for member in members
               for line in calibrate_common.write_result(context.home, member, args.result, reason)]
    print('\n'.join([f'decided: {", ".join(signatures)} result {args.result}{on_alarm}'
                     + ('; reopened' if args.result == 'revert' else '')] + removed))
    print(observe.save_anomalies(context.home, args.today, anomalies, signatures,
                                 calibrate_common.COMMIT_PREFIX + f'decide {", ".join(signatures)}'))
    return 0
