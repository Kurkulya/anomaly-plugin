"""raised_report: `anomaly raised report` and `anomaly raised forget-text`.

`raised report` prints counts only. `raised forget-text` counts the stored text and with `--write` removes it from home,
only with the profile key `finding_text` not on."""
import contextlib
import os
import statistics
from collections import Counter
from pathlib import Path

from . import (constants, denied, files, metrics, paths, profile, raised, raised_rows, records_lines, ticket,
               ticket_write, unit_report)
from .constants import RAISED_FINDINGS_FILE, RAISED_LABELS_FILE, RAISED_LOCK_FILE, RAISED_TEXT_FILE

CHECKED_ROWS = 30   # rows with a hand label and a giver's label of a kind before the report trusts that giver
CHECKED_PERCENT = 80   # share of those rows on which the two labels agree
LINK_LINE = 'a link, not a proof: tokens and dollars are unit averages'


def report_labels(home, rows):
    """`{kind: {id: {giver: value}}}` of the valid label rows (raised.pending_row) of home and then of the project's
    pending file, the first row of an id, kind and giver counting, and of the cause a reviewer gave in the stored `rows`
    (giver `reviewer`; a row with an empty or no `cause` has none). A pending row that home already holds
    (raised.home_has) is left out, the rule `raised collect` moves pending rows by."""
    home_rows = raised.read_label_rows(home / RAISED_LABELS_FILE)
    waiting = raised.read_label_rows(raised.pending_file(Path.cwd()))
    known, same = raised.model_keys(home_rows), {raw for raw, _ in home_rows}
    found = {kind: {} for kind in raised.LABEL_VALUES}
    for raw, is_waiting in [(raw, False) for raw, _ in home_rows] + [(raw, True) for raw, _ in waiting]:
        row = raised.pending_row(raw)
        if row and not (is_waiting and raised.home_has(row, raw, known, same)):
            found[row['kind']].setdefault(row['id'], {}).setdefault(row['by'], row['value'])
    for row in rows:
        if row.get('cause'):
            found['cause'].setdefault(row.get('id'), {})['reviewer'] = row['cause']
    return found


def label_of(givers):
    """The value of a label of one id and kind by its givers: the hand label, else the reviewer's cause, else the label
    of the label agent (giver `model`), else None."""
    return givers.get('hand') or givers.get('reviewer') or givers.get('model') if givers else None


def text_paths(home):
    """The files of home that hold finding texts only: the text file, and the temporary files a stopped write of it or
    of the findings file leaves."""
    text_path = home / RAISED_TEXT_FILE
    return [text_path, *(path.with_name(path.name + '.tmp') for path in (text_path, home / RAISED_FINDINGS_FILE))]


def stored_text(home):
    """`(rows, rewrite, ids, stored)`: the rows of the findings file; whether that file can hold text itself, so it has
    a row not split yet (raised.holds_text) or a non-blank line that is no JSON object; the ids of the findings with a
    text in such a row or in the text file; and whether home holds any text: `rewrite` or one of text_paths."""
    lines = raised.read_label_rows(home / RAISED_FINDINGS_FILE)
    rows = [row for _, row in lines if row]
    unsplit = {row.get('id') for row in rows if raised.holds_text(row)}
    rewrite = bool(unsplit) or any(row is None and raw.strip() for raw, row in lines)
    ids = unsplit | {row.get('id') for _, row in raised.read_label_rows(home / RAISED_TEXT_FILE) if row}
    return rows, rewrite, ids, rewrite or any(os.path.lexists(path) for path in text_paths(home))


def refuse_while_text_on(home):
    """Refuse `raised forget-text` while the profile of home has `finding_text: on`."""
    if profile.finding_text(profile.load_profile(home)):
        raise files.RecordError('raised forget-text: finding_text is on, so new text would be saved again; set it to '
                                'off first; nothing was written')


def run_forget_text(args, environ):
    """Print how many findings have their text in home (in the text file, or still in a row not split yet) and how
    many of those have no cause from the reviewer or a label. With `--write`, under `raised.lock`, turn each such row
    into its neutral row, drop each line of the findings file that is no JSON object and remove the text file and the
    temporary files a stopped write leaves."""
    home = paths.resolve_home(args.home, environ)
    refuse_while_text_on(home)
    out_path, text_files = home / RAISED_FINDINGS_FILE, text_paths(home)
    with contextlib.ExitStack() as stack:
        if args.write:
            lock_path = home / RAISED_LOCK_FILE
            denied.require_writable([out_path, *text_files, lock_path])
            raised.hold(stack, lock_path, 'raised forget-text')
            refuse_while_text_on(home)   # again after the lock wait, so a key turned on meanwhile removes nothing
        rows, rewrite, ids, stored = stored_text(home)
        if not stored:
            print('forget-text: no text stored')
        elif args.write:
            if rewrite:   # never through the text file, which would hold the text once more
                raised_rows.write_neutral(out_path, rows)
            for path in text_files:
                path.unlink(missing_ok=True)
            print(f'forget-text: removed {len(ids)} texts')
        else:
            labels = report_labels(home, rows)['cause']
            bare = sum(not label_of(labels.get(one)) for one in ids)
            print(f'forget-text: {len(ids)} texts stored; {bare} of these findings have no cause from any giver; '
                  'run again with --write to remove them')
    return 0


def agreement(labels, ids, giver):
    """`(both, agree)`: of the ids `ids`, how many have a hand label and one of `giver` in `labels` (one kind) and how
    many of those two labels are equal."""
    both = [givers for one, givers in labels.items() if one in ids and 'hand' in givers and giver in givers]
    return len(both), sum(givers['hand'] == givers[giver] for givers in both)


def unchecked(both, agree):
    """True when an agreement is too thin to trust: under CHECKED_ROWS rows, or under CHECKED_PERCENT of them equal."""
    return both < CHECKED_ROWS or agree * 100 < CHECKED_PERCENT * both


def cause_lines(causes, ids):
    """The lines that say who gave the causes of the ids `ids`: how many each giver named in `causes` (the `cause` part
    of report_labels), then for the reviewer and the label agent how far each agrees with the hand labels."""
    named = Counter(giver for one, givers in causes.items() if one in ids for giver in givers)
    lines = [f'causes given by: reviewer {named["reviewer"]}, label agent {named["model"]}, hand {named["hand"]}']
    for name, giver in (('reviewer', 'reviewer'), ('label agent', 'model')):
        both, agree = agreement(causes, ids, giver)
        lines.append(f'agreement cause, {name} and hand: both {both}, agree {agree}')
        if named[giver] and unchecked(both, agree):
            lines.append(f'cause, {name}: labels unchecked')
    return lines


def middle(values, template):
    """The median of the values that are not None as `template` formats it; `none` when there is no value."""
    values = [value for value in values if value is not None]
    return template.format(statistics.median(values)) if values else 'none'


def cached_ticket_file(cache, key):
    """`raised.ticket_file` of the ticket `key` (cwd, unit, number), looked up once per key in the dict `cache`."""
    if key not in cache:
        cache[key] = raised.ticket_file(raised.unit_folder(key[0], key[1]), key[2])
    return cache[key]


def ticket_facts(key, builds, found):
    """`(fix rounds, High count, elapsed minutes)` of the ticket `key` (cwd, unit, number) whose ticket file is `found`
    (or None): the counts of the `Metrics:` line of its ticket file and the elapsed minutes of its `build` lines; each
    None when its source has no value (no file, a file that cannot be read, no such count, no build line)."""
    counts = {}
    if found is not None:
        try:
            counts = ticket_write.metric_counts(ticket.parse(ticket.read_text(found)))
        except (OSError, files.RecordError):
            pass
    mine = [row for row in builds.get(key[1], ())
            if row.get('ticket') == key[2] and unit_report.minutes_of(row) is not None]
    return counts.get('fix_rounds'), counts.get('high'), unit_report.elapsed_minutes(mine) if mine else None


def ticket_line(kind, value, keys, facts, costs):
    """The `tickets <kind> <value>` line: the tickets `keys`, and the medians of their `facts` and, over the units
    that hold them, of their `costs` (weighted tokens, dollars per merged ticket and the count of sessions without a
    price); the dollars end `(N of M units without a full price)` when N of the M units that have a cost have one."""
    units = [costs[unit] for unit in {key[1] for key in keys} if unit in costs]
    dollars = middle([cost[1] for cost in units], "{:,.2f}")
    unpriced = sum(bool(cost[2]) for cost in units)
    if unpriced:
        dollars += f' ({unpriced} of {len(units)} units without a full price)'
    return ' · '.join([f'tickets {kind} {value}: {len(keys)}',
                       f'fix rounds {middle([facts[key][0] for key in keys], "{:g}")}',
                       f'High {middle([facts[key][1] for key in keys], "{:g}")}',
                       f'minutes {middle([facts[key][2] for key in keys], "{:,.1f}")}',
                       f'tokens {middle([cost[0] for cost in units], "{:,.0f}")}',
                       f'dollars {dollars}'])


def count_lines(name, counts):
    return [f'{name} {value}: {count}' for value, count in sorted(counts.items(), key=lambda item: (-item[1], str(item[0])))]


def reminder_lines(home):
    """The line that names `raised forget-text`, with the count it would give (stored_text), while home holds text and
    finding_text is not on; else no line. A file of the stored text that cannot be read gives a line that says so."""
    if profile.finding_text(profile.load_profile(home)):
        return []
    try:
        _, _, ids, stored = stored_text(home)
    except (OSError, files.RecordError) as error:   # only this line is lost, the report keeps its counts
        return [f'text stored: unknown, it could not be read: {error}']
    return [f'text stored: {len(ids)} findings; remove it with: anomaly raised forget-text --write'] if stored else []


def run_report(args, environ):
    home = paths.resolve_home(args.home, environ)
    rows = files.load_lines(home / RAISED_FINDINGS_FILE)
    if not rows:
        print('\n'.join(['raised report: no rows', *reminder_lines(home)]))
        return 0
    labels = report_labels(home, rows)
    ids = {row.get('id') for row in rows}
    lines = [f'rows: {len(rows)}', *count_lines('lens', Counter(row.get('lens') for row in rows)),
             *count_lines('severity', Counter(row.get('severity') for row in rows)),
             *count_lines('round', Counter('1' if row.get('round') == 1 else 'later' for row in rows)),
             *count_lines('outcome', Counter(row.get('outcome') for row in rows))]
    by_kind = {kind: [label_of(labels[kind].get(row.get('id'))) for row in rows] for kind in raised.LABEL_VALUES}
    causes, labelled = Counter(value for value in by_kind['cause'] if value), sum(bool(value) for value in by_kind['cause'])
    # read once: an unreadable file gives no cost, minutes or seconds line source
    measured_rows = raised.metric_rows(home)
    folders, found_files, can = raised.session_folders(home, measured_rows), {}, 0
    lines += count_lines('cause', causes)
    lines.append(f'other share: {round(100 * causes["other"] / labelled)}%' if labelled else 'other share: none')
    lines += [f'no cause label: {len(rows) - labelled}', *count_lines('origin', Counter(value for value in by_kind['origin'] if value))]
    for row in rows:
        key = raised.row_ticket_key(row, folders)
        if key and cached_ticket_file(found_files, key) is not None:
            can += 1
    lines += [f'can get origin: {can}', f'cannot get origin: {len(rows) - can}']
    lines += cause_lines(labels['cause'], ids)
    both, agree = agreement(labels['origin'], ids, 'model')   # no reviewer names an origin
    lines.append(f'agreement origin: both {both}, agree {agree}')
    if unchecked(both, agree):
        lines.append('origin: labels unchecked')
    lines += ticket_lines(home, rows, folders, by_kind, measured_rows, found_files)
    lines += reminder_lines(home)
    print('\n'.join(lines))
    return 0


def ticket_lines(home, rows, folders, by_kind, measured_rows, found_files):
    """The `tickets` lines of the causes and the origins, the line of the cost link and the `subagent seconds` lines;
    `measured_rows` are the metrics rows and `found_files` the ticket files found so far (see cached_ticket_file)."""
    measured = {row.get('session_id'): row for row in measured_rows}
    units, builds = {}, {}
    for row in records_lines.load_work_units(home):
        units.setdefault(row.get('feature'), []).append(row)
        if row.get('stage') == constants.WORKLOG_BUILD_STAGE:
            builds.setdefault(row.get('feature'), []).append(row)
    tickets = {kind: {} for kind in raised.LABEL_VALUES}
    for index, row in enumerate(rows):
        key = raised.row_ticket_key(row, folders)
        for kind in raised.LABEL_VALUES:
            if key and by_kind[kind][index]:
                tickets[kind].setdefault(by_kind[kind][index], set()).add(key)
    facts = {key: ticket_facts(key, builds, cached_ticket_file(found_files, key)) for found in tickets.values() for keys in found.values() for key in keys}
    costs = {}
    for unit in {key[1] for key in facts}:
        if unit in units:
            report = unit_report.unit_report(unit, units[unit], measured)
            costs[unit] = (unit_report.weighted_per_merged(report), unit_report.dollars_per_merged(report),
                           unit_report.unpriced_sessions(report))
    lines = [ticket_line(kind, value, keys, facts, costs)
             for kind, values in raised.LABEL_VALUES.items() for value in values for keys in [tickets[kind].get(value)] if keys]
    if lines:
        lines.append(LINK_LINE)
    seconds = metrics.sum_subagent_seconds([measured[session] for session in {row.get('session') for row in rows}
                                            if session in measured], 'seconds_by_type')
    return lines + [f'subagent seconds {name}: {value:.0f}' for name, value in sorted(seconds.items())]
