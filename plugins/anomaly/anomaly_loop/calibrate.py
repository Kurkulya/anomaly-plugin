"""calibrate: the deterministic half of the weekly review. The skill talks with the user; the CLI
ranks, records and judges, so the numbers never depend on the conversation.

  plan     the missing profile keys, the profile file path, housekeeping (near-duplicates, stale anomalies, due
           experiments, unused plugin skills, each from its owner's digest section), the backlog limit
           (calibrate_plan.backlog_lines) and the open problems by scope, then the metric names, the allowed guards
           and the sessions per kind
  effort   set the effort of one or more anomalies (`--set signature=S`)
  declare  write the experiment BEFORE the change (calibrate_declare)
  fix      record the change AFTER it landed (calibrate_declare)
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

The code of `plan` lives in calibrate_plan.py, that of `declare` and `fix` in calibrate_declare.py, the helpers
that the commands share in calibrate_common.py, the metric registry in verdict_metrics.py and the verdict in verdict.py.
"""
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path
from statistics import median

from . import (addenda, alarm, calibrate_common, calibrate_declare, calibrate_plan, denied, digest, due, files, flags,
               gitrepo, observe, privacy, records, records_lines, trends, unit_report, verdict, verdict_metrics)
from .constants import (ADDENDA_DIR, ALARM_GUARDS, EFFORTS, EXPERIMENT_CHECK_DAYS, FIXED_BY_SEPARATOR, GUARD_HELP,
                        PLUGIN_CODE, RARE_EVENT_RULE, SESSION_KINDS, SHARED_GUARD_RULE, SIGHTING_MAX_CHARS,
                        USAGE_DAYS, USAGE_FILE, USAGE_MEDIAN_MIN_LINES, USAGE_PCT_RANGE, VERDICT_RULE)
from .files import RecordError

MERGED_HEADING = 'Merged'


# ---------- the subcommands ----------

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
    calibrate_common.require_writable(home, changed)
    print('\n'.join(f'effort: {s} is {anomalies[s].effort}' for s in dict.fromkeys(changed)))
    print(observe.save_anomalies(home, args.today, anomalies, changed,
                                 calibrate_common.COMMIT_PREFIX + 'set effort'))
    return 0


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


def run_close(args, environ):
    context = digest.context_from_args(args, environ, strict=True)
    home, anomalies = context.home, addenda.writable(context)
    status = 'stale' if args.stale else 'wontfix'
    for signature in args.signature:
        anomaly = addenda.find(anomalies, signature)
        if not anomaly.active:
            raise RecordError(f'anomaly {signature} is already {anomaly.status}')
        anomaly.status = status
    calibrate_common.require_writable(home, args.signature)
    print('\n'.join(f'closed: {s} is {status}' for s in args.signature))
    print(observe.save_anomalies(home, args.today, anomalies, args.signature,
                                 calibrate_common.COMMIT_PREFIX + 'close ' + ', '.join(args.signature)))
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
    calibrate_common.require_writable(home, [kept.signature, folded.signature])
    folded.status = 'wontfix'
    folded.sections.append((MERGED_HEADING, f'Merged into {kept.signature} on {args.today.isoformat()}.'))
    print(f'merged: {folded.signature} into {kept.signature} (seen {kept.occurrences} times, score {kept.score})')
    print(observe.save_anomalies(home, args.today, anomalies, [kept.signature, folded.signature],
                                 calibrate_common.COMMIT_PREFIX + f'merge {folded.signature} into {kept.signature}'))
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
    calibrate_common.require_writable(home, [anomaly.signature], path)
    addenda.log_line(anomaly, f'dropped {today.isoformat()} · {reason}')
    lines = calibrate_common.remove_addendum(home, anomaly, path)
    lines.append(f'dropped: {anomaly.signature}; the result {experiment.result} stays')
    lines.append(observe.save_anomalies(home, today, anomalies, [anomaly.signature],
                                        calibrate_common.COMMIT_PREFIX + f'drop the addendum of {anomaly.signature}'))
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
        lines.append(observe.commit_home(context.home, [path],
                                         calibrate_common.COMMIT_PREFIX + f'usage {args.pct}% on {context.today}'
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

    action('plan', calibrate_plan.run_plan, 'housekeeping and the open problems grouped by scope',
           routed=False)   # plan only reads
    effort = action('effort', run_effort, 'set the effort of anomalies')
    effort.add_argument('--set', action='append', required=True, help='signature=S|M|L (repeatable)')
    declare = action('declare', calibrate_declare.run_declare, 'record an experiment before the change')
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
    fix = action('fix', calibrate_declare.run_fix,'record the change after it landed')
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
