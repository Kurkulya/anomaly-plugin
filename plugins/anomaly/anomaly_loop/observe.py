"""The deterministic half of `observe`: record sightings, lens stats and a session-kind override.

The skill decides what happened and which existing anomaly (by root cause) a sighting belongs
to; this module makes the write safe. Two subcommands:

  observe list    one line per anomaly, so the skill can match by root cause (also prints the
                  missing-profile line, once, and the observe addenda last)
  observe apply   one batch from a JSON file (or `-` for standard input), recorded in one step

A batch is {"sightings": [...], "lenses": [...], "kind": {...}}; every key is optional.
  sighting  signature, text, session, repo (optional); for a new anomaly also kind, category,
            scope, impact, summary, fix (a problem needs one), effort (S, M or L; a new problem
            needs one, except in a batch `backfill` replays; a win takes none) and optionally
            target. For an existing signature only `impact` and `effort` can matter (`impact` may
            raise the anomaly's impact, `effort` fills a blank one); its other text stays as written.
  lens      session, lens, accepted, rejected; optionally revised and serious (each no more than accepted) and
            severity {first, fix} (a malformed one, lens.severity_well_formed, is dropped and the counts kept)
  kind      session, kind

The whole batch is checked before anything is written. Then: occurrences + 1, `last_seen` and a
new first line in `## Sightings` for a match (a `fixed` or `stale` anomaly becomes `reopened`, a
`wontfix` one keeps its status), a new file otherwise; new lens lines and the kind override are appended, a
replaced lens line rewrites the whole file in one step with every other line kept byte-for-byte
(re-read at write time, damaged lines included); the index is regenerated (the reply then
lists the top anomalies by score); and when home is inside a git repository only the paths
written, plus the index, are committed.

A session counts once per anomaly and once per lens: a second sighting from the same session is
skipped, and a later lens record of the session replaces its line when none of accepted, rejected,
revised, serious and the ten severity counts is smaller and one is larger (the session's newest cumulative sum, ADR-0021); the
severity counts are compared only when the record has a well-formed `severity` key, else its flat counts decide. The same
counts write nothing, so repeating a run does not inflate the counts; a smaller one refuses the batch,
unless `observe apply --lower` is given: then a record with a smaller count (others may be larger) replaces the line.

Free text (sighting, summary, fix, target, scope) is the writer's own process wording: one short
line that privacy.privacy_problems finds nothing in. Repository, session and lens names are
single tokens (privacy.is_identifier), so no value can add a line or a separator to a sighting.
Anything refused is reworded by the writer (the skill's auto mode drops it instead), never silently altered.
"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from . import addenda, denied, gitrepo, index, lens, paths, privacy, profile, records, records_lines
from .constants import (COMMIT_SCOPE, DIGEST_TOP, EFFORTS, FINDING_SEVERITIES, IMPACT_RANGE, INDEX_FILE,
                        LENSES_FILE, PARAGRAPH_MAX_CHARS, SESSION_KINDS_FILE, SIGHTING_MAX_CHARS, SUMMARY_CHARS,
                        UNKNOWN_REPO)
from .files import RecordError, dump, read_input, write_lines

SIGHTING_KEYS = ('signature', 'text', 'session', 'repo', 'kind', 'category', 'target', 'scope', 'impact',
                 'summary', 'fix', 'effort')
LENS_KEYS = ('session', 'lens', 'accepted', 'rejected', 'revised', 'serious', 'severity')   # revised, serious and severity are optional
KIND_KEYS = ('session', 'kind')
BATCH_KEYS = ('sightings', 'lenses', 'kind')


# ---------- reading a batch ----------

@dataclass
class Sighting:
    signature: str
    text: str
    session: str
    repo: str = UNKNOWN_REPO
    kind: str = ''
    category: str = ''
    target: str = ''
    scope: str = ''
    impact: int | None = None
    summary: str = ''
    fix: str = ''
    effort: str = ''


@dataclass
class Batch:
    sightings: list = field(default_factory=list)
    lenses: list = field(default_factory=list)
    kind: dict | None = None

    @property
    def empty(self):
        return not (self.sightings or self.lenses or self.kind)


def expect_object(value, label, keys):
    if not isinstance(value, dict):
        raise RecordError(f'{label} must be an object')
    unknown = sorted(set(value) - set(keys))
    if unknown:
        raise RecordError(f'{label} has unknown keys: {", ".join(unknown)} (known: {", ".join(keys)})')
    return value


def expect_text(item, key, label):
    value = item.get(key, '')
    if not isinstance(value, str):
        raise RecordError(f'{label}: {key} must be text')
    return value.strip()


def parse_sighting(item, number):
    label = f'sighting {number}'
    item = expect_object(item, label, SIGHTING_KEYS)
    text = {key: expect_text(item, key, label) for key in SIGHTING_KEYS if key not in ('impact', 'effort')}
    label = f'sighting {number} ({text["signature"] or "no signature"})'
    if not records.is_slug(text['signature']):
        raise RecordError(f'{label}: signature must be lowercase words joined by hyphens')
    for key in ('text', 'session'):
        if not text[key]:
            raise RecordError(f'{label}: {key} is required')
    for key, limit in (('text', SIGHTING_MAX_CHARS), ('summary', PARAGRAPH_MAX_CHARS),
                       ('fix', PARAGRAPH_MAX_CHARS), ('target', SIGHTING_MAX_CHARS),
                       ('scope', SIGHTING_MAX_CHARS)):
        privacy.check_text(label, key, text[key], limit)
    text['repo'] = text['repo'] or UNKNOWN_REPO
    for key in ('repo', 'session'):
        privacy.check_identifier(label, key, text[key])
    impact = item.get('impact')
    low, high = IMPACT_RANGE
    if impact is not None and not (records.is_whole(impact) and low <= impact <= high):
        raise RecordError(f'{label}: impact must be a whole number from {low} to {high}')
    effort = item.get('effort', '')
    if isinstance(effort, str):
        effort = effort.strip()
    if effort not in ('',) + EFFORTS:
        raise RecordError(f'{label}: effort must be one of {", ".join(EFFORTS)}')
    return Sighting(impact=impact, effort=effort, **text)


def parse_lens(item, number, today):
    label = f'lens {number}'
    item = expect_object(item, label, LENS_KEYS)
    for key in ('session', 'lens'):
        privacy.check_identifier(label, key, item.get(key))
    severity = item['severity'] if lens.severity_well_formed(item) else None   # a malformed key is dropped (D-19, D-22)
    return records_lines.lens_record(item.get('session'), today, item.get('lens'), item.get('accepted'),
                                     item.get('rejected'), label=label, severity=severity,
                                     **{key: item.get(key) for key in records_lines.PART_OF_ACCEPTED})


def parse_kind(item, today):
    item = expect_object(item, 'kind', KIND_KEYS)
    privacy.check_identifier('kind', 'session', item.get('session'))
    return records_lines.session_kind_record(item.get('session'), item.get('kind'), today)


def parse_batch(data, today):
    """A Batch from the decoded JSON; the lens and kind entries are ready-to-append records."""
    data = expect_object(data, 'the batch', BATCH_KEYS)
    for key in ('sightings', 'lenses'):
        if not isinstance(data.get(key, []), list):
            raise RecordError(f'{key} must be a list')
    return Batch(
        sightings=[parse_sighting(item, n) for n, item in enumerate(data.get('sightings', []), 1)],
        lenses=[parse_lens(item, n, today.isoformat()) for n, item in enumerate(data.get('lenses', []), 1)],
        kind=parse_kind(data['kind'], today.isoformat()) if 'kind' in data else None)


def read_batch(source):
    text = read_input(source)
    try:
        return json.loads(text)
    except ValueError as error:
        raise RecordError(f'the batch is not valid JSON: {error}') from None


# ---------- recording ----------

def create_anomaly(sighting, today, require_effort=True):
    problems = [f'{key} is required for a new anomaly' for key in ('kind', 'category', 'scope', 'summary')
                if not getattr(sighting, key)]
    if sighting.impact is None:
        problems.append('impact is required for a new anomaly')
    if sighting.kind == 'problem' and not sighting.fix:
        problems.append('fix is required for a new problem')
    if sighting.kind == 'problem' and require_effort and not sighting.effort:
        problems.append('effort is required for a new problem')
    if problems:
        raise RecordError(f'sighting for new anomaly {sighting.signature}: ' + '; '.join(problems))
    return records.Anomaly(
        signature=sighting.signature, kind=sighting.kind, category=sighting.category, target=sighting.target,
        scope=sighting.scope, impact=sighting.impact, occurrences=1, status='open', first_seen=today,
        last_seen=today, summary=sighting.summary, proposed_fix=sighting.fix, effort=sighting.effort, sightings=[])


def record_sightings(anomalies, sightings, today, require_effort=True):
    """Apply the sightings to `anomalies` (signature -> Anomaly, changed in place; new ones added). Effort on a
    win raises RecordError, and so does a new problem without one unless `require_effort` is off.

    Returns (lines to print, signatures written in order, number of sightings counted)."""
    lines, changed, counted = [], [], 0
    for sighting in sightings:
        anomaly = anomalies.get(sighting.signature)
        is_new = anomaly is None
        if sighting.effort and (sighting if is_new else anomaly).kind == 'win':
            raise RecordError(f'sighting for {sighting.signature}: effort is only for a problem')
        if is_new:
            anomaly = create_anomaly(sighting, today, require_effort)
        elif any(records.sighting_session(line) == sighting.session for line in anomaly.sightings):
            lines.append(f'skipped: {anomaly.signature} already has a sighting from this session')
            continue
        else:
            anomaly.occurrences += 1
            anomaly.last_seen = today
            if sighting.impact is not None and sighting.impact > anomaly.impact:
                anomaly.impact = sighting.impact
            anomaly.effort = anomaly.effort or sighting.effort
        anomaly.sightings.insert(0, records.sighting_line(today, sighting.repo, sighting.session, sighting.text))
        anomalies[anomaly.signature] = anomaly
        if anomaly.signature not in changed:
            changed.append(anomaly.signature)
        counted += 1
        if is_new:
            lines.append(f'logged: {anomaly.signature} (new)')
            continue
        lines.append(f'logged: {anomaly.signature} (seen {anomaly.occurrences} times, score {anomaly.score})')
        if anomaly.status == 'fixed':
            anomaly.status = 'reopened'
            by = f' by {anomaly.fixed_by}' if anomaly.fixed_by else ''
            lines.append(f'reopened: {anomaly.signature} was fixed{by}; the fix did not hold')
        elif anomaly.status == 'stale':
            anomaly.status = 'reopened'
            lines.append(f'reopened: {anomaly.signature} was stale; it is seen again')
        elif anomaly.status == 'wontfix':
            lines.append(f'wontfix: {anomaly.signature} keeps status wontfix; the sighting was added')
    return lines, changed, counted


def severity_counts(line):
    """The ten severity counts of a line, first round then fix round; zeros when the line has no well-formed key."""
    if not lens.severity_well_formed(line):
        return [0] * len(lens.SEVERITY_ROUNDS) * len(FINDING_SEVERITIES)
    return [count for name in lens.SEVERITY_ROUNDS for count in line['severity'][name]]


def lens_change(stored, record):
    """'smaller', 'same' or 'larger': the record's accepted, rejected, revised, serious and ten severity counts against
    the stored line's. A missing value (a stored line's missing or malformed key is ten zeros), or a stored one that is no
    count, counts as 0; one smaller value makes it 'smaller'. The severity counts are compared only when the record has
    a well-formed key."""
    pairs = [(record.get(key, 0), stored.get(key) if records.is_count(stored.get(key)) else 0)
             for key in ('accepted', 'rejected', *records_lines.PART_OF_ACCEPTED)]
    if lens.severity_well_formed(record):   # a record without a key compares on its flat counts only (D-16, Amended)
        pairs += zip(severity_counts(record), severity_counts(stored))
    if any(new < old for new, old in pairs):
        return 'smaller'
    return 'larger' if any(new > old for new, old in pairs) else 'same'


def record_lenses(home, lens_records, lower=False):
    """(new lens records to append, records that replace a stored line keyed by (session, lens), lines to
    print). One line per session and lens: a new one is appended, larger totals replace the stored line
    in place, the same totals write nothing, and a smaller value refuses the whole batch, unless `lower`
    (observe apply --lower) lets it replace the stored line in place."""
    stored = {}
    for row in records_lines.load_lenses(home):
        stored.setdefault((row.get('session_id'), row.get('lens')), row)
    appended, replaced, lines = {}, {}, []
    for record in lens_records:
        name, key = record['lens'], (record['session_id'], record['lens'])
        optional = ''.join(f', {part} {record[part]}' for part in records_lines.PART_OF_ACCEPTED if part in record)
        if 'severity' in record:
            first, fix = (record['severity'][round_name] for round_name in lens.SEVERITY_ROUNDS)
            optional += f', severity first {first} fix {fix}'
        counts = f'(accepted {record["accepted"]}, rejected {record["rejected"]}{optional})'
        if not record['accepted'] and not record['rejected']:
            lines.append(f'skipped: lens {name} has no accepted or rejected findings')
            continue
        current = appended.get(key) or replaced.get(key) or stored.get(key)
        if current is None:
            appended[key] = record
            lines.append(f'lens: {name} logged {counts}')
            continue
        change = lens_change(current, record)
        if change == 'smaller' and lower:
            (appended if key in appended else replaced)[key] = record
            lines.append(f'lens: {name} lowered to {counts}')
            continue
        if change == 'smaller':
            raise RecordError(f'lens {name}: session {record["session_id"]} already has a line with a larger '
                              f'accepted, rejected, revised, serious or severity count than {counts}; a later record of the same '
                              f'session and lens with a smaller count is refused')
        if change == 'same':
            lines.append(f'skipped: lens {name} already logged for this session')
            continue
        (appended if key in appended else replaced)[key] = record
        lines.append(f'lens: {name} replaced {counts}')
    return list(appended.values()), replaced, lines


def rewrite_lenses(home, replaced, appended):
    """Re-read lenses.jsonl and write it back in one step: the first line of each replaced (session, lens)
    key becomes its new record, every other line stays byte-for-byte (a damaged one included), and the
    `appended` records follow at the end. A replaced key no longer in the file is added at the end too."""
    path = Path(home) / LENSES_FILE
    lines = read_input(path, keep_bom=True).split('\n')
    if lines[-1] == '':
        lines.pop()
    left = dict(replaced)
    for number, line in enumerate(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        key = (row.get('session_id'), row.get('lens')) if isinstance(row, dict) else None
        if key in left:
            lines[number] = dump(left.pop(key))
    write_lines(path, lines + [dump(record) for record in [*left.values(), *appended]])


def record_kind(home, kind_record):
    """(record to append or None, line to print) for a session-kind override."""
    session, kind = kind_record['session_id'], kind_record['kind']
    current = records_lines.load_session_kinds(home).get(session)
    if current and current['kind'] == kind:
        return None, f'kind: {session} is already {kind}'
    return kind_record, f'kind: {session} is now {kind}'


def commit_message(counted, signatures, lens_written, kind_written):
    parts = []
    if counted:
        parts.append(signatures[0] if counted == 1 else f'{counted} sightings')
    if lens_written:
        parts.append('lens stats')
    if kind_written:
        parts.append('session kind')
    return f'chore({COMMIT_SCOPE}): ' + (f'log {", ".join(parts)}' if parts else 'refresh the index')


def commit_home(home, written, message):
    """One line saying what happened to the commit of the paths written (ADR-0001)."""
    repo = gitrepo.find_repo(home)
    if repo is None:
        return 'commit: none, home is not in a git repository'
    try:
        commit = gitrepo.commit_paths(repo, written, message)
    except gitrepo.GitError as error:
        return f'commit: failed ({error}); the files are written'
    return f'commit: {commit[:7]}' if commit else 'commit: none, nothing changed'


def write_anomalies(home, today, anomalies, changed):
    """Write the `changed` anomalies (signatures, from `anomalies`: signature -> Anomaly, every record
    of home) and regenerate the index; returns the paths written, the index last. Every changed
    record is validated before anything is written. The one writer of anomaly files and the index
    for a command; commit the paths with commit_home after writing any other file of the run."""
    changed = list(dict.fromkeys(changed))
    for signature in changed:
        problems = records.validate_anomaly(anomalies[signature])
        if problems:
            raise RecordError(f'anomaly {signature}: ' + '; '.join(problems))
    written = [records.write_anomaly(home, anomalies[signature]) for signature in changed]
    index.write_index(home, today, list(anomalies.values()))
    return written + [Path(home) / INDEX_FILE]


def save_anomalies(home, today, anomalies, changed, message):
    """write_anomalies, then commit only those paths with `message`; returns the `commit:` line."""
    return commit_home(home, write_anomalies(home, today, anomalies, changed), message)


def check_batch(home, batch, today, lower=False, require_effort=True):
    """Validate the batch against home and work out what it would record, writing nothing: (anomalies, sightings,
    lenses, kind) with the results of record_sightings, record_lenses and record_kind ((None, None) for no kind).
    A refused record (a lens line with a smaller count among them, unless `lower`) raises RecordError.
    `require_effort` is as for record_sightings."""
    anomalies = {a.signature: a for a in records.load_anomalies(home, strict=True)}
    sightings = record_sightings(anomalies, batch.sightings, today.isoformat(), require_effort)
    lenses = record_lenses(home, batch.lenses, lower)
    kind = record_kind(home, batch.kind) if batch.kind else (None, None)
    return anomalies, sightings, lenses, kind


def lens_kind_paths(home, lens_written, kind_record):
    """The lens file and the session kinds file of home, each when its flag says a record was written to it."""
    return [Path(home) / name for name, wrote in ((LENSES_FILE, lens_written),
                                                  (SESSION_KINDS_FILE, kind_record)) if wrote]


def batch_paths(home, checked):
    """The paths apply_batch writes for `checked`, the result of check_batch (call it before applying): the
    changed anomalies, the index, then the lens and session kinds files when they get a record."""
    _, (_, changed, _), (lens_records, lens_replaced, _), (kind_record, _) = checked
    anomaly_files = [records.anomaly_path(home, signature) for signature in dict.fromkeys(changed)]
    return anomaly_files + [Path(home) / INDEX_FILE] + lens_kind_paths(home, bool(lens_records or lens_replaced),
                                                                      kind_record)


def apply_batch(home, batch, today, checked=None, require_effort=True):
    """Record the whole batch, regenerate the index, commit the paths written; returns the lines to print.
    `checked` is the check_batch result for this batch when the caller has it (else it is made here, with
    `require_effort`).
    A refused record (a lens line with a smaller count among them, on the normal path) raises RecordError before
    anything is written."""
    if batch.empty:
        return ['nothing to record']
    anomalies, (lines, changed, counted), (lens_records, lens_replaced, lens_lines), (kind_record, kind_line) = \
        checked or check_batch(home, batch, today, require_effort=require_effort)

    written = write_anomalies(home, today, anomalies, changed)
    if lens_replaced:
        rewrite_lenses(home, lens_replaced, lens_records)
    else:
        for record in lens_records:
            records_lines.append_lens(home, record)
    lens_written = bool(lens_records or lens_replaced)
    if kind_record:
        records_lines.append_session_kind(home, kind_record)
    written += lens_kind_paths(home, lens_written, kind_record)

    ranked = records.ranked(anomalies.values())
    lines += lens_lines + ([kind_line] if kind_line else [])
    lines.append(index.backlog_line(anomalies.values()))
    lines += [f'top: {a.score} {a.signature}' for a in ranked[:DIGEST_TOP]]
    lines.append(commit_home(home, written, commit_message(counted, changed, lens_written, kind_record)))
    return lines


# ---------- the subcommands ----------

def summary_line(anomaly):
    first = anomaly.summary.splitlines()[0] if anomaly.summary else ''
    return first if len(first) <= SUMMARY_CHARS else first[:SUMMARY_CHARS].rstrip() + '...'


def list_lines(anomalies):
    active, done = records.ranked(anomalies), records.closed(anomalies)
    if not anomalies:
        return ['anomalies: none yet']
    lines = [f'anomalies: {len(anomalies)} ({index.backlog_summary(anomalies, ", ")})']
    for a in active + done:
        lines.append(' | '.join((a.signature, a.kind, a.category, a.target or '-', a.scope, a.status,
                                 f'impact {a.impact}', f'seen {a.occurrences}', summary_line(a))))
    return lines


def register(commands, common):
    observe = commands.add_parser('observe', help='record sightings, lens stats and session kinds')
    actions = observe.add_subparsers(dest='action', required=True, metavar='action')
    listing = actions.add_parser('list', parents=[common],
                                 help='one line per anomaly, for matching a sighting by root cause')
    listing.set_defaults(handler=run_list)
    apply = actions.add_parser('apply', parents=[common],
                               help='record a batch of sightings, lens stats and a session kind')
    apply.add_argument('--file', required=True, help='batch JSON file, or - for standard input')
    apply.add_argument('--lower', action='store_true',
                       help='let a lens record with a smaller count replace the session\'s line')
    apply.set_defaults(handler=run_apply)


def run_list(args, environ):
    home = paths.resolve_home(args.home, environ)
    message = profile.missing_message(profile.load_profile(home))
    if message:
        print(message)
    for line in list_lines(records.load_anomalies(home)):
        print(line)
    addenda.print_addenda(home, 'observe')
    return 0


def run_apply(args, environ):
    home = paths.resolve_home(args.home, environ)
    source = paths.resolve_input(args.file, args.data, environ, home)
    batch = parse_batch(read_batch(source), args.today)
    checked = None if batch.empty else check_batch(home, batch, args.today, args.lower)   # check the batch first (D-3)
    try:
        if checked:   # probe every target before the first write (D-3)
            denied.require_writable(batch_paths(home, checked))
    except OSError as error:
        if source == '-' or args.lower:   # no file to run later, or a replay without --lower would lose the lowering: the error stands
            raise
        denied.saved_later(error, denied.SAVED_OBSERVE_BATCH, [os.path.abspath(source)])
        return 0
    # a write denied after the probe keeps exit 2 with no saved-later line; backfill's Errno rule completes the batch
    # (a sighting already counted for the session is skipped)
    lines = apply_batch(home, batch, args.today, checked)
    for line in lines:
        print(line)
    return 0
