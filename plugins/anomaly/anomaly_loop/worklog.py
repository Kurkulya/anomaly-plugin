"""worklog: one line per pipeline stage run, so the cost of one work unit can be read per stage.

  worklog start K S [--ticket NN] [--session ID]     stamp the start of stage S on work unit K; print the stage's addenda
  worklog name K S [--ticket NN]                     print the session name of stage S, starting at ticket NN when given; writes nothing
  worklog add --feature K --stage S --session ID     write the line when the stage ends
              [--docs FOLDER] [--ticket NN] [--mode M] [--lenses L] [--fix-rounds N] [--changed-lines N]

`add` appends {feature, stage, session, date, ended} to `work-units.jsonl` in home. The feature is
the work-unit key (the feature folder name, or the ad-hoc ticket's file name without `.md` on the
light path); the date is today's, from the clock the CLI hands every handler. Feature, stage and
session are single tokens (privacy.check_identifier, ADR-0003), so no value can add a line or a
separator. Earlier lines are never rewritten (but `backfill --repair-sessions --write` sets the `session` of a row
stored under an unknown id, ADR-0081), and a run that is repeated adds its line again: the
file records runs. When home is inside a git repository only that file is committed (ADR-0001),
through observe.commit_home, which prints the one `commit:` line. Under a sandbox-denied home, `add` prints
`saved later: work unit <record JSON>` and exits 0 (ADR-0076): no marker when the probe is denied, the marker kept when only the later record write is.

The measurement fields only add to that line, and no key of an earlier line is renamed (ADR-0012):

  ended      the CLI clock when `add` ran, in constants.TICKET_TIME_FORMAT, on every new line. The model
             passes no time, here or in `start`.
  started    the time `worklog start` stamped for the same key, stage and ticket. A start record is one
             {feature, stage, [ticket,] started} line in `worklog-starts.jsonl` in the data folder
             (throwaway, ADR-0001, like the lens tally), never in home. The file is append-only, like
             the tally: `add` writes a {feature, stage, [ticket,] consumed} line before the work-unit
             line (so a failed home write loses the start and the retry warns, and the home file never
             gets a line twice), and a start counts only when no such line follows it, so one start
             measures one `add`. After an `add`, a later `add` with no new `start` warns instead of
             reusing that start. A start that was never followed by an `add` (an abandoned one) is still
             read by the next `add` for the same key, stage and ticket, however long ago it was; see
             ADR-0012. Two `start`s in a row keep the later one. With no start record (or no data
             folder) the line is still written, without `started`, and stdout says
             constants.NO_START_WARNING; the exit code stays 0.
  doc_bytes  with `--docs FOLDER`: the byte total of the `.md` files (by file-name suffix, so case does
             not matter on Windows) in that folder and every sub-folder, summed here in Python (no shell
             pipe). A symbolic link is skipped.
  ticket     with `--ticket NN` (two digits, records_lines.is_ticket_number) on stage `build` or `review`
             (constants.WORKLOG_TICKET_STAGES). On `review` one line is one review round.
  mode       on stage `review` only, with `--mode M` (one of constants.REVIEW_MODES, the modes of the
             review skill).
  lenses     with `--lenses L` (`review close` passes it when a `reviewers.<lens>` line names an agent):
             `<lens>=<agent>` pairs joined by `,`, such as `code=org-code,security=org-sec`; absent
             otherwise.
  fix_rounds, changed_lines
             with `--fix-rounds N` and `--changed-lines N` (`build close` passes them): the ticket's counts. A
             `--fix-rounds` below the `delta` review lines of the same feature and ticket is warned about on
             stdout; without `--ticket`, the lines with no ticket count, and only for an ad-hoc unit
             (unit_report.is_adhoc). The line is still written, also when the file is not UTF-8 and the check is skipped.

Matching rule: a start and an `add` belong together when their feature, stage and ticket are equal; a
start with `--ticket` is read only by an `add` with the same `--ticket`, and a start without one only
by an `add` without one. So parallel tickets of one feature do not share a start. `start --ticket` takes
the same stages and the same number check as `add`. A refused `add` writes nothing and keeps the start.

The digest's section (per_ticket_section) pools the list-price dollars and the elapsed minutes per merged ticket of
the work units, as unit_report.py reads them (display only).
Right below the list-price dollars it shows the review dollars per merged ticket, the `cost_usd.by_agent` dollars of
the reviewers (reviewer_names), pooled as the list-price dollars are, and then the median changed lines of the merged
tickets that have a count (unit_report.merged_counts); a ticket without one is left out and counted (display only).
The digest also shows the user's minutes, prompts and approvals per merged ticket (`reply_min`, `human_prompts`,
`approvals` of the rows, ADR-0113; display only). Each pools apart: a unit with a session that has no metrics row or
lacks that number is left out of that number only, and a session adds it once per window.
The digest's last line of the section gives the fix rounds per merged ticket and the share of tickets with 2 or
more, from the `fix_rounds` of the `build` line of each ticket that ended last (unit_report.merged_counts; display
only); a ticket without a count is left out of both numbers, and the line says how many were left out.
"""
from datetime import datetime
from statistics import median
import uuid

from . import (addenda, denied, files, flags, gitrepo, hosts, observe, paths, ports, privacy, profile, records,
               records_lines, trends, unit_report)
from .constants import (COMMIT_SCOPE, NO_START_WARNING, REVIEW_MODES, REVIEWERS_KEY, SESSION_NAME_FROM,
                        SESSION_NAME_PREFIX, SESSION_NAME_SEPARATOR, TICKET_TIME_FORMAT, TREND_WINDOW_DAYS,
                        WORKLOG_BUILD_STAGE, WORKLOG_LABEL, WORKLOG_REVIEW_STAGE, WORKLOG_START_FILE,
                        WORKLOG_TICKET_STAGES)
from .files import RecordError

TICKET_STAGES = ', '.join(WORKLOG_TICKET_STAGES)
UNIT_FIELDS = ('feature', 'stage', 'ticket')   # what ties a start to its add
# the digest's lines of the user's cost per merged ticket, in print order: the label and the metrics row field
USER_NUMBERS = (('your minutes', 'reply_min'), ('your prompts', 'human_prompts'), ('your approvals', 'approvals'))
PLAN_REVIEWER = 'anomaly:plan'   # it reviews specs and tickets, no diff: its dollars are no review dollars
ASKING_LINE = ("asking: before a decision, say what it is about from zero (which part, what it does today, what goes wrong) "
               "and why the user's call is needed; give the reason for your pick in the recommendation; "
               "name a better way when one exists; a fact request needs none.")


def register(commands, common):
    command = commands.add_parser('worklog', help='record the pipeline stages run on a piece of work')
    actions = command.add_subparsers(dest='action', required=True, metavar='action')
    add = actions.add_parser('add', parents=[common], help='append one work-unit line to work-units.jsonl in home')
    add.add_argument('--feature', required=True,
                     help='the work-unit key: a feature folder name or an ad-hoc ticket file name without .md')
    add.add_argument('--stage', required=True, help='the pipeline stage, one word, such as build or review')
    add.add_argument('--session', help='the session id (one word; defaults to session env var)')
    add.add_argument('--docs', help='a folder: the line gains doc_bytes, the bytes of its .md files '
                                    '(matched by suffix: case-insensitive on Windows), sub-folders included, '
                                    'symbolic links skipped')
    add.add_argument('--ticket', help=f'stages {TICKET_STAGES}: the ticket number NN; reads the start made '
                                      'with the same --ticket')
    add.add_argument('--mode', help=f'stage {WORKLOG_REVIEW_STAGE} only: the review mode, one of '
                                    f'{", ".join(REVIEW_MODES)}')
    add.add_argument('--lenses', help='the agent of each swapped review lens, <lens>=<agent> pairs joined by `,` '
                                      '(`review close` passes it)')
    add.add_argument('--fix-rounds', type=records.count_option,
                     help="the ticket's fix rounds (`build close` passes it)")
    add.add_argument('--changed-lines', type=records.count_option,
                     help="the ticket's changed lines (`build close` passes it)")
    add.set_defaults(handler=run_add)
    start = actions.add_parser('start', parents=[common],
                               help='stamp the start time of a stage (CLI clock) for the next `add` of the same '
                                    'key, stage and ticket')
    start.add_argument('key', help='the work-unit key, as --feature of `add`')
    start.add_argument('stage', help='the pipeline stage, one word, as --stage of `add`')
    start.add_argument('--ticket', help=f'stages {TICKET_STAGES}: the ticket number NN; only an `add` with the '
                                        'same --ticket reads this start (parallel tickets of one feature)')
    start.add_argument('--session', help='the session id (one word); with it no `session:` line is printed')
    start.set_defaults(handler=run_start)
    name = actions.add_parser('name', parents=[common],
                              help='print the session name of a session about to start (writes no file)',
                              description='Prints the session name of a session about to start; writes no file.')
    name.add_argument('key', help='the work-unit key, as --feature of `add`')
    name.add_argument('stage', help='the pipeline stage, one word, as --stage of `add`')
    name.add_argument('--ticket',
                      help='the two-digit number NN of the first ticket the session runs; omit it when the '
                           'session starts at no ticket')
    name.set_defaults(handler=run_name)


def docs_folder(folder):
    """The `--docs` folder as a path, refused when it is not a folder."""
    root = paths.expand(folder)
    if not root.is_dir():
        raise RecordError(f'{WORKLOG_LABEL}: --docs is not a folder: {folder}')
    return root


def doc_bytes(folder):
    """The bytes of every `.md` file under `folder`, sub-folders included; symbolic links are skipped."""
    root = docs_folder(folder)
    return sum(path.stat().st_size for path in root.rglob('*.md') if path.is_file() and not path.is_symlink())


def check_ticket(stage, ticket):
    """--ticket of `start` and `add`: a stage that takes one, and a bare ticket number, refused with the same
    `worklog: --ticket` text in both (records_lines.work_unit_record checks the number again as a backstop)."""
    if ticket is None:
        return
    if stage not in WORKLOG_TICKET_STAGES:
        raise RecordError(f'{WORKLOG_LABEL}: --ticket is for stages {TICKET_STAGES} only, not {stage}')
    records_lines.check_ticket_number(f'{WORKLOG_LABEL}: --ticket', ticket)


def check_mode(stage, mode):
    if mode is not None and stage != WORKLOG_REVIEW_STAGE:
        raise RecordError(f'{WORKLOG_LABEL}: --mode is for stage {WORKLOG_REVIEW_STAGE} only, not {stage}')


def check_session(label, option):
    """Refuse the `--session` value of a start command when it is given and is not one plain word; an empty value
    or an unfilled `${...}` is not given."""
    session = paths.resolve_session(option, {})
    if session is not None:
        privacy.check_identifier(label, 'session', session)


def unit_key(feature, stage, ticket):
    """The fields that tie a `start` to its `add`; `ticket` is absent from a row that has none."""
    key = {'feature': feature, 'stage': stage}
    if ticket is not None:
        key['ticket'] = ticket
    return key


def started_at(rows, key):
    """The start time of `key` that no consumed line follows, or None. A later start replaces an earlier one."""
    started = None
    for row in rows:
        if tuple(row.get(name) for name in UNIT_FIELDS) == tuple(key.get(name) for name in UNIT_FIELDS):
            if 'consumed' in row:
                started = None
            elif records_lines.is_ticket_time(row.get('started')):
                started = row['started']
    return started


def session_name_line(key, stage, ticket):
    """The `session name:` line of a session of `stage` on work unit `key`, joined with the seam separator
    (constants.py). A build names its ticket bare, any other stage but review names it `from <NN>`, and no
    ticket (or a review) leaves the name at `<key> · <stage>`."""
    parts = [key, stage]
    if ticket is not None and stage != WORKLOG_REVIEW_STAGE:
        parts.append(ticket if stage == WORKLOG_BUILD_STAGE else SESSION_NAME_FROM + ticket)
    return SESSION_NAME_PREFIX + SESSION_NAME_SEPARATOR.join(parts)


def run_start(args, environ):
    home = paths.resolve_home(args.home, environ)
    privacy.check_identifier(WORKLOG_LABEL, 'key', args.key)
    privacy.check_identifier(WORKLOG_LABEL, 'stage', args.stage)
    check_ticket(args.stage, args.ticket)
    check_session(WORKLOG_LABEL, args.session)
    data = paths.resolve_data(args.data, environ, home)
    started = records.now_text(args)
    try:
        files.append_line(data / WORKLOG_START_FILE, {**unit_key(args.key, args.stage, args.ticket), 'started': started})
        print(f'start: {args.key} {args.stage} {started}')
    except OSError as error:
        if not denied.is_sandbox_denied(error):
            raise
        print(f'start: {args.key} {args.stage} not recorded (data folder is read-only); this row gets no start time')
    print(ASKING_LINE)
    loaded = profile.load_profile(home)
    if profile.session_names(loaded):
        print(session_name_line(args.key, args.stage, args.ticket))
    if paths.resolve_session(args.session, environ) is None:
        print(f'session: {uuid.uuid4()}')
    host_name = paths.resolve_host(args.host, environ, profile.default_host(loaded))
    host = hosts.get_host(host_name)
    if host.hooks is not None:
        for note in host.hooks.start_notes(args.stage):
            print(note)
    addenda.print_addenda(home, args.stage)
    return 0


def run_name(args, environ):
    home = paths.resolve_home(args.home, environ)
    privacy.check_identifier(WORKLOG_LABEL, 'key', args.key)
    privacy.check_identifier(WORKLOG_LABEL, 'stage', args.stage)
    if args.ticket is not None:
        records_lines.check_ticket_number(f'{WORKLOG_LABEL}: --ticket (two-digit)', args.ticket)
    if profile.session_names(profile.load_profile(home)):
        print(session_name_line(args.key, args.stage, args.ticket))
    return 0


def run_add(args, environ):
    home = paths.resolve_home(args.home, environ)
    session = records.require_session(WORKLOG_LABEL, args.session, environ)
    for key, value in (('feature', args.feature), ('stage', args.stage), ('session', session)):
        privacy.check_identifier(WORKLOG_LABEL, key, value)
    check_ticket(args.stage, args.ticket)
    check_mode(args.stage, args.mode)
    bytes_total = None if args.docs is None else doc_bytes(args.docs)
    data = paths.resolve_data(args.data, environ, home)
    start_path = data / WORKLOG_START_FILE
    key = unit_key(args.feature, args.stage, args.ticket)
    started = started_at(files.load_lines(start_path), key)
    ended = records.now_text(args)
    record = records_lines.work_unit_record(args.feature, args.stage, session, args.today.isoformat(),
                                            started=started, ended=ended, doc_bytes=bytes_total,
                                            ticket=args.ticket, mode=args.mode, lenses=args.lenses,
                                            fix_rounds=args.fix_rounds, changed_lines=args.changed_lines)
    if args.fix_rounds is not None:
        try:
            rows = [row for row in records_lines.load_work_units(home) if row.get('feature') == args.feature]
        except RecordError:
            rows = []   # the warning is advice only: an unreadable file must not lose the line
        if args.ticket is not None or unit_report.is_adhoc(rows):
            wanted = (WORKLOG_REVIEW_STAGE, args.ticket, 'delta')
            deltas = sum((row.get('stage'), row.get('ticket'), row.get('mode')) == wanted for row in rows)
            if args.fix_rounds < deltas:
                print(f'warning: --fix-rounds {args.fix_rounds} is lower than the '
                      f'{flags.plural(deltas, "delta review")} logged for this ticket')
    try:
        denied.require_writable([records_lines.work_units_path(home)])   # before the marker: denied home, no marker
    except OSError as error:
        denied.saved_later(error, denied.SAVED_WORK_UNIT, [record])
        return 0
    if started is not None:
        # the marker first: if it fails nothing is written and the start stays; if the home write fails
        # after it the start is lost and a retry warns, but the durable file never gets a line twice
        files.append_line(start_path, {**key, 'consumed': ended})
    try:
        path = records_lines.append_work_unit(home, record)
    except OSError as error:
        denied.saved_later(error, denied.SAVED_WORK_UNIT, [record])
        return 0
    print(f'work unit: {args.feature} {args.stage}')
    print(observe.commit_home(home, [path], f'chore({COMMIT_SCOPE}): log work unit {args.feature} {args.stage}'))
    if started is None:
        print(NO_START_WARNING)
    return 0


def priced_dollars(row):
    """The dollars of a metrics row for the digest's pool, or None when it is not priced (unit_report.is_priced)."""
    return unit_report.dollars_of(row) if unit_report.is_priced(row) else None


def reviewer_names(home):
    """The agents whose dollars are review dollars: the core reviewers, a replaced one included, and every agent the
    `reviewers` port and its lens lines resolved from `home` name, less the plan reviewer; the core ones alone when the
    ports cannot be read."""
    core = set(ports.core_default(REVIEWERS_KEY))
    try:
        resolution = ports.resolve(home)
    except (RecordError, OSError, gitrepo.GitError, paths.PathError):
        return core
    return core.union(*(line.values for line in resolution.ports if line.name == REVIEWERS_KEY)) - {PLAN_REVIEWER}


def review_dollars(row, reviewers):
    """The `cost_usd.by_agent` dollars of the agents `reviewers` in a metrics row, or None when it is not priced
    (priced_dollars) or has no `by_agent` split."""
    split = row['cost_usd'].get('by_agent') if priced_dollars(row) is not None else None
    if not isinstance(split, dict):
        return None
    return sum(records.number(split.get(agent)) or 0 for agent in reviewers)


def empty_pool():
    """One number of one window: its total, the merged tickets of the units it is in, the sessions already added
    and the count of the units left out."""
    return {'merged': 0, 'total': 0.0, 'sessions': set(), 'left_out': 0}


def pool_unit(pool, report, measured, read):
    """Add the unit of `report` to `pool`. `read` gives the number of a metrics row, or None. A unit with a session
    that has no row or no number is only counted as left out; a session already in the pool adds nothing again."""
    found = {session: read(measured.get(session, {})) for session in report.held}
    if None in found.values():
        pool['left_out'] += 1
        return
    pool['merged'] += report.merged
    pool['total'] += sum(value for session, value in found.items() if session not in pool['sessions'])
    pool['sessions'].update(found)


def per_ticket_section(context):
    """Digest: list-price dollars, review dollars, elapsed minutes, the user's minutes, prompts and approvals, and the
    fix rounds per merged ticket, and the median changed lines of the merged tickets, over the units whose last
    `build` line ended in the last TREND_WINDOW_DAYS days, against the TREND_WINDOW_DAYS before (display only,
    ADR-0039 and ADR-0113)."""
    recent_start, previous_start = trends.window_starts(context.today)
    measured = {row.get('session_id'): row for row in context.metrics_rows}
    # recent or not: all merged tickets, their elapsed minutes and unit_report.MergedTicket records, then one pool
    # (empty_pool) each for the list-price and the review dollars and one for each of the user's numbers, by row field
    pooled = {recent: {'merged': 0, 'elapsed': 0.0, 'tickets': [], 'dollars': empty_pool(), 'review': empty_pool(),
                       **{field: empty_pool() for _, field in USER_NUMBERS}}
              for recent in (True, False)}
    reviewers = reviewer_names(context.home)
    for unit, rows in unit_report.lines_by_unit(context.home).items():
        ends = [row['ended'] for row in rows
                if row.get('stage') == WORKLOG_BUILD_STAGE and records_lines.is_ticket_time(row.get('ended'))]
        day = max(datetime.strptime(end, TICKET_TIME_FORMAT) for end in ends).date() if ends else None
        if day is None or not previous_start <= day <= context.today:
            continue
        report = unit_report.unit_report(unit, rows, measured)
        totals = pooled[day >= recent_start]
        totals['merged'] += report.merged
        totals['elapsed'] += report.elapsed
        totals['tickets'] += unit_report.merged_counts(rows)
        pool_unit(totals['dollars'], report, measured, priced_dollars)
        pool_unit(totals['review'], report, measured, lambda row: review_dollars(row, reviewers))
        for _, field in USER_NUMBERS:
            pool_unit(totals[field], report, measured, lambda row: records.number(row.get(field)))
    if not pooled[True]['merged'] and not pooled[False]['merged']:
        return []
    lines = [f'## Per merged ticket: last {TREND_WINDOW_DAYS} days vs the {TREND_WINDOW_DAYS} before '
             '(n = merged tickets)']
    # dollars with two decimals and elapsed minutes with one, as unit_report.cost_line; the user's numbers with one
    now, before = (pooled_text(pooled[recent]['dollars'], '{:,.2f}', 'without a price') for recent in (True, False))
    lines.append(f'- list-price dollars {now} vs {before}')
    now, before = (pooled_text(pooled[recent]['review'], '{:,.2f}', 'without a price') for recent in (True, False))
    lines.append(f'- review dollars {now} vs {before}')
    now, before = (changed_lines_text(pooled[recent]['tickets']) for recent in (True, False))
    lines.append(f'- median changed lines {now} vs {before}')
    now, before = (trends.shown(totals['elapsed'] / totals['merged'] if totals['merged'] else None, '{:,.1f}'.format)
                   + f" (n={totals['merged']})" for totals in (pooled[True], pooled[False]))
    lines.append(f'- elapsed minutes {now} vs {before}')
    for label, field in USER_NUMBERS:
        now, before = (pooled_text(pooled[recent][field], '{:,.1f}', 'not measured') for recent in (True, False))
        lines.append(f'- {label} {now} vs {before}')
    now, before = (fix_rounds_text(pooled[recent]['tickets']) for recent in (True, False))
    lines.append(f'- fix rounds {now} vs {before}')
    return lines


def share_of_two_or_more(counts):
    """The share of the fix-round counts `counts`, at least one, that are 2 or more."""
    return sum(count >= 2 for count in counts) / len(counts)


def fix_rounds_text(tickets):
    """One window of the digest's fix rounds line from its unit_report.MergedTicket records: the mean, the tickets
    with a count as n and the share of them with 2 or more, then the tickets left out for lack of a count; `none`
    when none has a count, `-` when there is no ticket."""
    if not tickets:
        return '-'
    counts = [ticket.fix_rounds for ticket in tickets if ticket.fix_rounds is not None]
    text, parts = 'none', [f'n={len(counts)}']
    if counts:
        text = f'{sum(counts) / len(counts):.1f}'
        parts.append(f'2+ rounds {share_of_two_or_more(counts):.0%}')
    left_out = len(tickets) - len(counts)
    if left_out:
        parts.append(f"{flags.plural(left_out, 'ticket')} without a count left out")
    return f"{text} ({'; '.join(parts)})"


def changed_lines_text(tickets):
    """One window of the digest's median changed lines from its unit_report.MergedTicket records: the median of the
    tickets with a count and their number as n, then the tickets left out for lack of a count; `none` when none has a
    count, `-` when there is no ticket."""
    counts = [ticket.changed_lines for ticket in tickets if ticket.changed_lines is not None]
    text = f'{median(counts):,.0f}' if counts else 'none' if tickets else '-'
    without = len(tickets) - len(counts)
    left_out = f", {flags.plural(without, 'ticket')} without a count left out" if without else ''
    return f'{text} (n={len(counts)}{left_out})'


def pooled_text(pool, number_format, reason):
    """One window of a digest line that leaves units out: the total per merged ticket and the merged tickets as n,
    then the units left out and `reason`; `none` when units were left out and no merged ticket is in, `-` when
    there is neither."""
    value = pool['total'] / pool['merged'] if pool['merged'] else None
    text = 'none' if value is None and pool['left_out'] else trends.shown(value, number_format.format)
    left_out = f", {flags.plural(pool['left_out'], 'unit')} {reason} left out" if pool['left_out'] else ''
    return f"{text} (n={pool['merged']}{left_out})"
