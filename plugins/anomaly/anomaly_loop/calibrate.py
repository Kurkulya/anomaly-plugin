"""calibrate: the deterministic half of the weekly review. The skill talks with the user; the CLI
ranks, records and judges, so the numbers never depend on the conversation.

  plan     the missing profile keys, the profile file path, housekeeping (near-duplicates, stale anomalies, due
           experiments, unused plugin skills, each from its owner's digest section), the backlog limit
           (calibrate_plan.backlog_lines) and the open problems by scope, then the metric names, the allowed guards
           and the sessions per kind
  effort   set the effort of one or more anomalies (`--set signature=S`); refused for an unknown signature or effort;
           prints one `effort:` line each and the `commit:` line
  declare  write the experiment BEFORE the change (calibrate_declare)
  fix      record the change AFTER it landed (calibrate_declare)
  verify   judge a due experiment from the numbers and write its result (calibrate_verdict)
  decide   the user's result for an experiment the numbers could not judge, or a revert on a quality alarm
           (calibrate_verdict)
  close    mark anomalies wontfix, or `stale` with --stale (the stale offers of `plan`); refused for an unknown
           signature or one not active; prints one `closed:` line each and the `commit:` line
  merge    fold a near-duplicate into the anomaly that stays; refused for an unknown signature, or unless the two
           differ, are active and have the same kind; prints the `merged:` and `commit:` lines
  drop     remove the addenda line of an experiment that has a verdict, keep the result, log why; refused for an
           unknown signature, no tagged line, no verdict, or a wrong `--reason`; prints the `removed:` and `dropped:`
           lines, each with its `commit:` line
  usage    the list-price dollars of the last USAGE_DAYS days by model; `--pct` stores the week's /usage plan
           percentage in USAGE_FILE in home, and from USAGE_MEDIAN_MIN_LINES lines on the median dollars per
           plan percent is printed; models with no price are on an `unpriced` line; refused for a `--pct` outside
           USAGE_PCT_RANGE; `--pct` also prints the `stored:` and `commit:` lines

The code of `plan` lives in calibrate_plan.py, that of `declare` and `fix` in calibrate_declare.py, that of `verify`
and `decide` in calibrate_verdict.py, the helpers that the commands share in calibrate_common.py, the metric registry in
verdict_metrics.py and the verdict in verdict.py.
"""
import json
from collections import Counter
from statistics import median

from . import (addenda, calibrate_common, calibrate_declare, calibrate_plan, calibrate_verdict, denied, digest, files,
               flags, observe, privacy, records, records_lines, trends, unit_report)
from .constants import (EFFORTS, EXPERIMENT_CHECK_DAYS, GUARD_HELP, SESSION_KINDS, SIGHTING_MAX_CHARS, USAGE_DAYS,
                        USAGE_FILE, USAGE_MEDIAN_MIN_LINES, USAGE_PCT_RANGE)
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
    fix = action('fix', calibrate_declare.run_fix, 'record the change after it landed')
    fix.add_argument('--signature', required=True)
    change = fix.add_mutually_exclusive_group(required=True)
    change.add_argument('--ref', help='the commit or file that holds the change')
    change.add_argument('--addendum', help="the rule line to append to the target skill's or agent's addenda file "
                                           'in home; that file becomes the ref')
    fix.add_argument('--budget', help='for a commit that adds more lines than it removes in a plugin SKILL.md: the line '
                                      'removed or merged, or why none can go; recorded with the fix')
    fix.add_argument('--date', help='the day it landed (default today)')
    verify = action('verify', calibrate_verdict.run_verify, 'judge a due experiment and write its result')
    verify.add_argument('--signature', required=True)
    verify.add_argument('--again', action='store_true',
                        help='judge again a result verify wrote, under the rules of today (ADR-0053)')
    decide = action('decide', calibrate_verdict.run_decide,
                    "write the user's result for an experiment the numbers cannot judge")
    decide.add_argument('--signature', required=True)
    decide.add_argument('--result', required=True, choices=('keep', 'revert'))
    decide.add_argument('--alarm', help='revert an experiment a firing quality alarm line names (ADR-0054): '
                                        f'{calibrate_verdict.ALARM_CATEGORIES}; '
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
