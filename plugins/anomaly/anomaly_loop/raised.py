"""`raised label` stores the label rows of a labeller in home, or in the project's pending file when home is
read-only.
`raised batch` writes the rows that have no model label of a kind as a file (cause) or ticket packets (origin); a cause
batch leaves out a row whose reviewer gave a cause unless it has a hand label of the cause. It and `raised hand-sample`,
which takes the rows with a reviewer cause first, need the text, so they run only with the profile key
`finding_text: on`.
`raised collect` is in `raised_rows`. The parser is in `raised_cli`; `raised report` and `raised forget-text` are in
`raised_report`."""
import contextlib
import hashlib
import json
import os
import re
from pathlib import Path

from . import constants, denied, files, paths, privacy, profile, records, ticket
from .constants import (METRICS_FILE, RAISED_CAUSES, RAISED_FINDINGS_FILE, RAISED_LABELS_FILE, RAISED_LOCK_FILE,
                        RAISED_ORIGINS, RAISED_PENDING_LABELS_FILE, RAISED_PENDING_LOCK_FILE, RAISED_PROJECT_DIR,
                        RAISED_TEXT_FILE, TICKET_NUMBER_DIGITS)

OFF_LINE = 'raised: off (set finding_text: on in the profile)'
UNIT_NAME = re.compile(r'\w[\w.-]*')
NUMBER = rf'\d{{{TICKET_NUMBER_DIGITS}}}'
# the runner prompt wording `Ticket: <path>` gives the unit and the ticket number
RUNNER_TICKET = re.compile(rf'Ticket:\s*\S*?[\\/]\.anomaly[\\/](?P<unit>{UNIT_NAME.pattern})[\\/]tickets[\\/]'
                           rf'(?P<ticket>{NUMBER})-')
LABEL_CONFIDENCE = ('sure', 'unsure')
LABEL_FIELDS = frozenset(('id', 'kind', 'value', 'by', 'model', 'confidence', 'evidence', 'alt'))
LABEL_VALUES = {'cause': RAISED_CAUSES, 'origin': RAISED_ORIGINS}
ALT_PREFIX = 'alt: '
ALT_NONE = 'none'
HAND_FILE = 'hand-labels.md'   # in the project's `.anomaly/raised/`
HAND_SAMPLE_LIMIT = 30
HAND_HEADING = re.compile(r'## (\S.*?)[ \t]*')
HAND_FIELD = re.compile(r'(cause|origin):[ \t]*(.*?)[ \t]*')


def holds_text(row):
    """True for a stored row not split yet: it still holds its text (it has a `problem`)."""
    return 'problem' in row


def with_text(home, rows):
    """Those of the stored `rows` whose id the text file of home holds, each with the path, line, problem and fix of
    that id, and those not split yet (holds_text), which hold their own."""
    texts = {row.get('id'): row for row in files.load_lines(home / RAISED_TEXT_FILE)}
    return [{**row, **texts.get(row.get('id'), {})} for row in rows if row.get('id') in texts or holds_text(row)]


def name_of(value):
    """The value when it is a text that is safe as a folder name of a unit, else ''."""
    return value if isinstance(value, str) and UNIT_NAME.fullmatch(value) else ''


def unit_folder(cwd, unit):
    """The folder of the unit `unit` in the project folder `cwd`."""
    return Path(cwd) / '.anomaly' / unit


def ticket_file(unit_dir, number):
    """The first ticket file `<number>-*.md` of the unit folder, or None."""
    return ticket.find_blocker(unit_dir / 'tickets', number)


def row_ticket_key(row, folders):
    """`(cwd, unit, number)` of a stored row: the project folder of its session in `folders`, its safe unit name and
    its ticket number of NUMBER digits; None when any of the three is missing or wrong."""
    cwd, unit, number = folders.get(row.get('session')), name_of(row.get('unit')), row.get('ticket')
    return (cwd, unit, number) if cwd and unit and re.fullmatch(NUMBER, str(number)) else None


def metric_rows(home):
    """The rows of `metrics.jsonl` of home; [] when the file cannot be read."""
    try:
        return files.load_lines(home / METRICS_FILE)
    except (OSError, files.RecordError):
        return []


def session_folders(home, rows=None):
    """session id -> `cwd_first` of its metrics row (the first row of a session) of `rows` (default: the metrics rows
    of home); {} when the file cannot be read."""
    rows = metric_rows(home) if rows is None else rows
    folders = {}
    for row in rows:
        if isinstance(row.get('cwd_first'), str) and row['cwd_first']:
            folders.setdefault(row.get('session_id'), row['cwd_first'])
    return folders


def pending_row(raw):
    """The label row of a pending line, or None when the line is not a valid one: a JSON object of known fields with
    text values, a kind and a value of its list, a giver of `model` or `hand`, and no text the privacy check refuses."""
    try:
        row = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(row, dict) or not set(row) <= LABEL_FIELDS or not all(isinstance(one, str) for one in row.values()):
        return None
    if not row.get('id') or row.get('value') not in LABEL_VALUES.get(row.get('kind'), ()) \
            or row.get('by') not in ('model', 'hand'):
        return None
    try:
        for key, one in row.items():
            privacy.check_text('raised collect', key, one)
    except files.RecordError:
        return None
    return row


def home_has(row, raw, known, same):
    """True when the label file already holds the pending label `row` (its line `raw`): a model row when `known`, the
    `(id, kind)` of the model labels of the file, holds its id and kind; a hand row when `same`, the lines of the file,
    holds its line."""
    return (row['id'], row['kind']) in known if row['by'] == 'model' else raw in same


def pending_file(folder):
    """The pending label file of the project folder `folder`."""
    return Path(folder) / RAISED_PROJECT_DIR / RAISED_PENDING_LABELS_FILE


def hand_file(folder):
    """The hand-labels file of the project folder `folder`."""
    return Path(folder) / RAISED_PROJECT_DIR / HAND_FILE


def require_project(target, pending, command):
    """Refuse the command `command` when its label write goes to the pending file `pending` (`target`) and the current
    folder holds no `.anomaly` folder, where `raised collect` would never look for it."""
    if target == pending and not (Path.cwd() / '.anomaly').is_dir():
        raise files.RecordError(f'{command}: {Path.cwd()} has no .anomaly folder, so the pending file would never be '
                                'collected; run it from the project folder; nothing was written')


def read_label_rows(path):
    """`(raw line, row)` for each line of a label file, the text file or the findings file, the row None when the line
    is no JSON object; [] when the file is missing. A file that cannot be read raises OSError or RecordError."""
    try:
        text = files.read_input(path, keep_bom=True)
    except FileNotFoundError:
        return []
    lines = text.split('\n')
    if lines[-1] == '':
        lines.pop()
    rows = []
    for raw in lines:
        try:
            row = json.loads(raw)
        except ValueError:
            row = None
        rows.append((raw, row if isinstance(row, dict) else None))
    return rows


def model_keys(rows, giver='model'):
    """The `(id, kind)` of each label row of `rows` given by `giver` (`model` or `hand`)."""
    return {(row.get('id'), row.get('kind')) for _, row in rows if row and row.get('by') == giver}


def valid_rows(rows):
    """`rows` of `read_label_rows` with the row of each line that pending_row refuses as None, so it counts as no label."""
    return [(raw, pending_row(raw)) for raw, _ in rows]


def is_other_cause(row):
    return bool(row) and (row.get('by'), row.get('kind'), row.get('value')) == ('model', 'cause', 'other')


def parse_label(line):
    """The label fields of a label line (`id`, `kind`, `value`, `confidence`, and for an origin `evidence` and `alt`),
    or None when its shape is wrong, its value is outside its list or its evidence is refused."""
    parts = line.split(' · ')
    kind, _, value = parts[1].partition(': ') if len(parts) > 1 else ('', '', '')
    if len(parts) < 3 or not parts[0] or value not in LABEL_VALUES.get(kind, ()) or parts[2] not in LABEL_CONFIDENCE:
        return None
    label = {'id': parts[0], 'kind': kind, 'value': value, 'confidence': parts[2]}
    if kind == 'cause':
        return label if len(parts) == 3 else None
    alt = parts[-1][len(ALT_PREFIX):]
    if len(parts) < 5 or not parts[-1].startswith(ALT_PREFIX) or alt != ALT_NONE and alt not in RAISED_ORIGINS:
        return None
    evidence = ' · '.join(parts[3:-1])
    try:
        evidence = records.require_one_line('evidence', evidence)
        privacy.check_text('raised label', 'evidence', evidence)
    except files.RecordError:
        return None
    return {**label, 'evidence': evidence, 'alt': alt}


def store_labels(target, blocked, lines, model, findings, relabel):
    """Check each of `lines` and store the good ones as model rows in the label file `target`; returns `(stored,
    skipped)`. A line is skipped when it is no label line, its id is not in `findings`, or its id and kind already
    have a model label, in `target` or in `blocked` (a set of `(id, kind)`). With `relabel` a cause label replaces a
    model cause of `other` of `target` (not one of `blocked`): the file is written again in one step without that
    row, every other row as it was; else the rows are appended."""
    existing = read_label_rows(target)
    seen = blocked | model_keys(valid_rows(existing))
    replaceable = {(row.get('id'), 'cause') for _, row in existing if is_other_cause(row)} - blocked if relabel else set()
    rows, replaced, skipped = [], set(), 0
    for line in lines:
        label = parse_label(line)
        key = (label['id'], label['kind']) if label else None
        replacing = key in replaceable
        if label is None or label['id'] not in findings or key in seen and not replacing:
            skipped += 1
            continue
        replaceable.discard(key)
        seen.add(key)
        if replacing:
            replaced.add(key)
        rows.append({'id': label['id'], 'kind': label['kind'], 'value': label['value'], 'by': 'model',
                     'model': model, **{name: label[name] for name in ('confidence', 'evidence', 'alt') if name in label}})
    text = ''.join(files.dump(row) + '\n' for row in rows)
    if replaced:
        kept = [raw for raw, row in existing if not (is_other_cause(row) and (row.get('id'), 'cause') in replaced)]
        files.write_text_single_link(target, ''.join(raw + '\n' for raw in kept) + text, 'raised label')
    elif rows:
        files.append_single_link(target, text, 'raised label')
    return len(rows), skipped


def hold(stack, lock, command='raised label'):
    """Hold the lock file `lock` until `stack` closes; a lock that another run still holds after the wait refuses
    the command `command` with the lock path named, before anything is written."""
    if not stack.enter_context(files.file_lock(lock, constants.METRICS_LOCK_WAIT_SECONDS,
                                               constants.METRICS_LOCK_STALE_SECONDS)):
        raise files.RecordError(f'{command}: another run holds {lock}; nothing was written')


def label_route(labels_path, pending, giver):
    """`(target, lock, blocked)` for a label write: home when it is writable, else the pending file of the project,
    where `blocked` holds the `(id, kind)` that home already has from `giver`."""
    try:
        denied.require_writable([labels_path])
        return labels_path, labels_path.with_name(RAISED_LOCK_FILE), set()
    except OSError as error:
        if not denied.is_sandbox_denied(error):
            raise
        return pending, pending.with_name(RAISED_PENDING_LOCK_FILE), model_keys(valid_rows(read_label_rows(labels_path)), giver)


def run_label(args, environ):
    home = paths.resolve_home(args.home, environ)
    model = records.require_one_line('--model', args.model)
    privacy.check_text('raised label', 'model', model)
    lines = files.read_input(args.file).splitlines()
    findings = {row.get('id') for row in files.load_lines(home / RAISED_FINDINGS_FILE)}
    labels_path = home / RAISED_LABELS_FILE
    pending = pending_file(Path.cwd())
    target, lock, blocked = label_route(labels_path, pending, 'model')
    require_project(target, pending, 'raised label')
    with contextlib.ExitStack() as stack:
        hold(stack, lock)
        stored, skipped = store_labels(target, blocked, lines, model, findings, args.relabel_other)
    print(f'labels stored: {stored}')
    print(f'lines skipped: {skipped}')
    if target == pending and stored:
        print(f'pending file: {pending}')
    return 0


def batch_limit(text, default):
    """The `--limit` text as a whole number of 1 or more; `default` when there is none; else a RecordError."""
    if text is None:
        return default
    if not re.fullmatch(r'[0-9]+', text) or int(text) < 1:
        raise files.RecordError(f'raised batch: --limit must be a whole number of 1 or more, got {text}')
    return int(text)


def batch_target(out, folder):
    """Refuse an `--out` that is taken: a folder (`folder`) may exist only when it is empty; a file may not exist."""
    if folder and out.is_dir():
        if any(out.iterdir()):
            raise files.RecordError(f'raised batch: {out} already holds files; nothing was written')
    elif os.path.lexists(out):
        raise files.RecordError(f'raised batch: {out} already exists; nothing was written')


def place_text(path, line):
    """The `<path>:<line>` text of a place, the one the `place` fingerprint is made of."""
    return f'{path}:{line}'


def place(row):
    return place_text(row.get('path'), row.get('line'))


def sample_order(name):
    """Sort key that mixes what `name` (a row's id, a ticket's key) names over all dates and units: its sha256, so the
    order looks random, is the same on each run and does not depend on the file order (ADR-0105)."""
    return hashlib.sha256(str(name).encode('utf-8')).hexdigest()


def waiting_rows(home, kind):
    """`(rows, by_hand)`: the stored rows that have their text (with_text) and no model label of `kind` in home or in
    the project's pending file, in `sample_order`, except that a row with a hand label of `kind` comes first; and the
    ids of the hand labels. For `cause`, a row with a reviewer cause and no hand label of it is left out too."""
    labels = valid_rows(read_label_rows(home / RAISED_LABELS_FILE) + read_label_rows(pending_file(Path.cwd())))
    labelled = model_keys(labels)
    by_hand = {id_ for id_, label_kind in model_keys(labels, 'hand') if label_kind == kind}
    rows = [row for row in files.load_lines(home / RAISED_FINDINGS_FILE) if (row.get('id'), kind) not in labelled]
    if kind == 'cause':
        rows = [row for row in rows if not row.get('cause') or row.get('id') in by_hand]
    order = sorted(rows, key=lambda row: (row.get('id') not in by_hand, sample_order(row.get('id'))))
    return with_text(home, order), by_hand


def cause_batch(rows):
    header = ['Cause list. Give each finding one value:', *(f'- {name}: {meaning}' for name, meaning in RAISED_CAUSES.items()),
              '', 'Findings, one JSON object per line:']
    fields = ('id', 'lens', 'severity', 'round')
    lines = [files.dump({**{name: row.get(name) for name in fields}, 'at': place(row),
                         'problem': row.get('problem'), 'fix': row.get('fix')}) for row in rows]
    return '\n'.join(header + lines) + '\n'


def packet_text(ticket_text, rows):
    lines = [f'{row.get("id")} · {row.get("lens")} · {row.get("severity")} · r{row.get("round")} · {place(row)} — '
             f'{row.get("problem")} — fix: {row.get("fix")}' for row in rows]
    return f'# Ticket\n\n{ticket_text}\n\n# Findings\n\n' + '\n'.join(lines) + '\n'


def origin_packets(rows, by_hand, home, limit):
    """`(packets, unreadable)`: the text of at most `limit` packets, one per ticket that has a row of `rows` and a
    ticket file at `<cwd_first of the row's session>/.anomaly/<unit>/tickets/<NN>-*.md`, and how many ticket files
    could not be read (each gives no packet). A ticket with a row of `by_hand` comes first; the rest are in the
    `sample_order` of the ticket, so its count of rows does not move it."""
    folders, tickets = session_folders(home), {}
    for row in rows:
        key = row_ticket_key(row, folders)
        if key:
            tickets.setdefault(key, []).append(row)
    packets, unreadable = [], 0
    order = sorted(tickets, key=lambda key: (all(row.get('id') not in by_hand for row in tickets[key]), sample_order(key)))
    for cwd, unit, number in order:
        if len(packets) == limit:
            break
        found = ticket_file(unit_folder(cwd, unit), number)
        if found is None:
            continue
        try:
            packets.append(packet_text(ticket.read_text(found), tickets[cwd, unit, number]))
        except (OSError, files.RecordError):
            unreadable += 1
    return packets, unreadable


def run_batch(args, environ):
    home = paths.resolve_home(args.home, environ)
    if not profile.finding_text(profile.load_profile(home)):
        print(OFF_LINE)
        return 0
    origin = args.kind == 'origin'
    limit = batch_limit(args.limit, constants.RAISED_ORIGIN_BATCH_LIMIT if origin else constants.RAISED_CAUSE_BATCH_LIMIT)
    out = Path(args.out)
    batch_target(out, origin)
    rows, by_hand = waiting_rows(home, args.kind)
    unreadable = 0
    if origin:
        packets, unreadable = origin_packets(rows, by_hand, home, limit)
        count = len(packets)
        if packets:
            for number, text in enumerate(packets, start=1):
                files.write_text(out / f'{number:03d}.md', text)
            files.write_text(out / 'rules.md', constants.RAISED_ORIGIN_RULES)
    else:
        count = min(len(rows), limit)
        if count:
            files.write_text(out, cause_batch(rows[:limit]))
    print(count)
    if unreadable:
        print(f'ticket files unreadable: {unreadable}')
    return 0


def hand_block(row, ticket_path):
    return '\n'.join([f'## {row.get("id")}',
                      f'lens: {row.get("lens")} · severity: {row.get("severity")} · round: {row.get("round")}',
                      f'at: {place(row)}', f'ticket: {ticket_path}', f'problem: {row.get("problem")}',
                      'cause:', 'origin:']) + '\n'


def hand_header():
    lines = ['# Hand labels', '']
    for kind, values in LABEL_VALUES.items():
        lines += [f'Values of `{kind}:`, one per block:', *(f'- {name}: {meaning}' for name, meaning in values.items()), '']
    return '\n'.join(lines) + '\n'


def run_hand_sample(args, environ):
    home = paths.resolve_home(args.home, environ)
    if not profile.finding_text(profile.load_profile(home)):
        print(OFF_LINE)
        return 0
    out = hand_file(Path.cwd())
    if os.path.lexists(out):
        raise files.RecordError(f'raised hand-sample: {out} already exists; nothing was written')
    labels = valid_rows(read_label_rows(home / RAISED_LABELS_FILE) + read_label_rows(pending_file(Path.cwd())))
    labelled = {id_ for id_, _ in model_keys(labels, 'hand')}
    folders, blocks = session_folders(home), []
    stored = sorted(files.load_lines(home / RAISED_FINDINGS_FILE),
                    key=lambda row: (not row.get('cause'), sample_order(row.get('id'))))   # a reviewer cause first
    for row in with_text(home, stored):
        if len(blocks) == HAND_SAMPLE_LIMIT:
            break
        key = row_ticket_key(row, folders)
        if row.get('id') in labelled or not key:
            continue
        found = ticket_file(unit_folder(key[0], key[1]), key[2])
        if found is not None:
            blocks.append(hand_block(row, found))
    if blocks:
        files.write_text(out, hand_header() + '\n'.join(blocks))
    print(len(blocks))
    return 0


def hand_blocks(text):
    """`(id, {'cause': value, 'origin': value})` for each `## <id>` block of the hand-labels text, a field the block
    leaves out or empty as ''; a value on any field line of a block that is outside its list, or a block that names a
    field twice, refuses the whole text, naming the block."""
    blocks, named = [], set()
    for line in text.splitlines():
        heading = HAND_HEADING.fullmatch(line)
        field = HAND_FIELD.fullmatch(line)
        if heading:
            blocks.append((heading[1], {'cause': '', 'origin': ''}))
            named = set()
        elif field and blocks:
            kind, value = field[1], field[2]
            if value and value not in LABEL_VALUES[kind]:
                raise files.RecordError(f'raised hand-apply: block {blocks[-1][0]}: {value} is not in the {kind} '
                                        'list; nothing was written')
            if kind in named:
                raise files.RecordError(f'raised hand-apply: block {blocks[-1][0]} names {kind}: twice; '
                                        'nothing was written')
            named.add(kind)
            blocks[-1][1][kind] = value
    return blocks


def store_hand(target, blocked, blocks, findings):
    """Store each filled field of `blocks` (see hand_blocks) as a hand row in the label file `target`; returns
    `(stored, skipped)`. A block whose id is not in `findings` and a block with an empty field are skipped as one; a kind whose id already has a hand label, in
    `target` or in `blocked` (a set of `(id, kind)`), is skipped as one."""
    seen = blocked | model_keys(valid_rows(read_label_rows(target)), 'hand')
    rows, skipped = [], 0
    for one, values in blocks:
        if one not in findings or not all(values.values()):
            skipped += 1
            continue
        for kind, value in values.items():
            if (one, kind) in seen:
                skipped += 1
                continue
            seen.add((one, kind))
            rows.append({'id': one, 'kind': kind, 'value': value, 'by': 'hand'})
    if rows:
        files.append_single_link(target, ''.join(files.dump(row) + '\n' for row in rows), 'raised hand-apply')
    return len(rows), skipped


def run_hand_apply(args, environ):
    home = paths.resolve_home(args.home, environ)
    blocks = hand_blocks(files.read_input(hand_file(Path.cwd())))
    pending = pending_file(Path.cwd())
    target, lock, blocked = label_route(home / RAISED_LABELS_FILE, pending, 'hand')
    with contextlib.ExitStack() as stack:
        hold(stack, lock, 'raised hand-apply')
        if target != pending:   # a hand row still waiting in the pending file blocks its kind, read under its lock
            hold(stack, pending.with_name(RAISED_PENDING_LOCK_FILE), 'raised hand-apply')
            blocked = model_keys(valid_rows(read_label_rows(pending)), 'hand')
        stored, skipped = store_hand(target, blocked, blocks,
                                     {row.get('id') for row in files.load_lines(home / RAISED_FINDINGS_FILE)})
    print(f'labels stored: {stored}')
    print(f'skipped: {skipped}')
    if target == pending and stored:
        print(f'pending file: {pending}')
    return 0
