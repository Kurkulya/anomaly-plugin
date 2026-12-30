"""backfill_rows: find the calls in the session transcripts whose write was denied or saved for later, and build from
them the `work-units.jsonl` rows, the lens tally runs and the observe batch texts (ADR-0061). It writes nothing:
backfill.py writes and commits what it returns.

A denied call is a tool result with `is_error: true`, whose last `anomaly:` line, not counting a bundle's stop line, is
`anomaly: [Errno N]` with N in denied.DENIED_ERRNOS, and no `work unit:` line. A review close stopped at
`lens tally add` is read although its result holds `work unit:`. The module reads each session's main transcript
and every `<session>/subagents/agent-*.jsonl` (the readers of metrics.py) and builds one row per denied call:

  feature, ticket, mode  from the call's arguments, as are `lenses`, `fix_rounds` and `changed_lines`; stage `build` or `review` for a bundle
  session                from `--session`, else the `sessionId` of the call's entry
  date, ended            from the call entry's timestamp, in local time (what `worklog add` writes)
  call                   the tool_use id (`<id>#<n>` for the second and later CLI calls of one Bash call); a later run skips every id already in home

No `started` and no `doc_bytes`. Each denied bundle call is its own row; bare `worklog add` calls collapse
on feature + stage + ticket + session, also against the rows already in home (conduct retries the add).

A calm command that met a denied write prints `saved later: <kind> <payload>` lines (denied.SAVED_LATER) and exits 0, so
its result may have is_error true or false. Such a line is rebuilt, next to the `anomaly: [Errno N]` rule above (which
stays for sessions from before it), only when the same Bash command holds the matching call:
`work unit <record JSON>` from `worklog add`, `build close` or `review close` (a row with the fields of the line and
`call`); `lens tally <line JSON>` from `lens tally add` or a close bundle (a tally line with `call`);
`lens sum <session>`, the session bare, from `lens tally sum`; `observe batch <absolute path>` from `observe apply`
(the last Write to that path, which backfill.py applies). The calls of one Bash command are numbered like match_call
numbers them (part_id); a call both rules match is rebuilt once under one `call` id, with the record of the line. A line
whose JSON does not parse or whose record fails the record checks is a failed record and writes nothing; so is a
`work unit` line whose feature, stage, ticket or session is not the call's own, and an `observe batch` path that is not
the call's own `--file` (both made absolute with normpath, never realpath), unless `--file` is a bare name and the
path has that file name: backfill.rebuilt_batches then checks that its folder is the data folder. A result that holds
a `work unit:` line has its row written, so its `work unit` lines are not read. Known limits: the `work unit` lines are
numbered, not matched to their calls, so when an earlier call of the Bash command prints no such line (its row was
written), a later line takes the earlier call's part id and bundle, and when any call of the command wrote its row (a
`work unit:` line) a saved `work unit` line of another call is not read; all `lens tally` lines of one Bash command go
to its first call that writes them, so two `lens tally add` calls with different sessions make a failed record.
"""
import argparse
import json
import ntpath
import posixpath
import re
from datetime import datetime

from ... import constants, denied, lens, metrics, privacy, records, records_lines
from ...constants import TICKET_TIME_FORMAT
from ...files import RecordError
from .backfill_calls import cli_calls, cli_words

BUNDLE_STAGES = {('build', 'close'): 'build', ('review', 'close'): 'review'}
ROW_STEPS = ('worklog add', 'lens tally add')   # the steps of a close bundle that stand for its row (the rest write ticket lines)
DENIED_EXIT = 2   # bundle.run_step gives an OSError the exit 2
DENIED_LINE = re.compile(r'^anomaly: \[Errno (\d+)\]', re.M)
STOP_LINE = re.compile('^' + re.escape(constants.BUNDLE_STOP).replace(r'\{bundle\}', '.+').replace(r'\{step\}', '.+')
                       .replace(r'\{code\}', r'\d+') + '$')   # the stop line of a bundle, as constants.BUNDLE_STOP writes it
WORK_UNIT, LENS_TALLY, LENS_SUM, OBSERVE_BATCH = (denied.SAVED_WORK_UNIT, denied.SAVED_LENS_TALLY, denied.SAVED_LENS_SUM,
                                                   denied.SAVED_OBSERVE_BATCH)
SAVED_KINDS = (WORK_UNIT, LENS_TALLY, LENS_SUM, OBSERVE_BATCH)   # the kinds of saved-later line (D-1)
SAVED_CALLS = {('worklog', 'add'): (WORK_UNIT,), ('build', 'close'): (WORK_UNIT, LENS_TALLY),
               ('review', 'close'): (WORK_UNIT, LENS_TALLY), ('lens', 'tally', 'add'): (LENS_TALLY,),
               ('lens', 'tally', 'sum'): (LENS_SUM,), ('observe', 'apply'): (OBSERVE_BATCH,)}   # call -> its kinds (D-2)
KEY_FIELDS = ('feature', 'stage', 'ticket', 'session')


# ---------- matching a call ----------

def saved_calls(command):
    """The kinds of saved-later line (SAVED_KINDS) that each `worklog add`, `build close`, `review close`,
    `lens tally add`, `lens tally sum` and `observe apply` in the shell command `command` can print, one tuple per
    such call, in order (D-2)."""
    for rest in cli_words(command):
        kinds = SAVED_CALLS.get(tuple(rest[:3])) or SAVED_CALLS.get(tuple(rest[:2]))
        if kinds:
            yield kinds


def match_call(command):
    """(stage, options, bundle) of each `worklog add`, `build close` and `review close` in the shell command
    `command`, in order. `bundle` is `build close` or `review close` for a bundle, else None."""
    for pair, rest in cli_calls(command):
        if pair == ('worklog', 'add'):
            yield rest.get('stage'), rest, None
        elif pair in BUNDLE_STAGES:
            yield BUNDLE_STAGES[pair], rest, ' '.join(pair)


def stopped_step(bundle, text):
    """The row step (`worklog add` or `lens tally add`) whose stop line the result `text` of a denied close bundle
    holds, or None. A stop at a ticket write (`ticket result`, `ticket reviewed`) wrote no ticket line, so a row
    would say merged or reviewed with no line in the ticket."""
    lines = text.splitlines()
    for step in ROW_STEPS:
        if constants.BUNDLE_STOP.format(bundle=bundle, step=step, code=DENIED_EXIT) in lines:
            return step
    return None


def tally_of(bundle, options, step, entry, text=''):
    """What a denied close bundle stopped at `step` did not write to the lens tally, as (session, runs, review,
    severity), `runs` being the (lens, accepted, rejected, revised, serious) of `lens tally add` (None when an argument
    does not parse), `severity` the (lens, round, counts) of each repeated `--severity` of a `review close` (lens.severity_option;
    none when a flag does not parse) and `review` the mark of the call's own --feature, --ticket, --mode and --of (lens.review_mark); None
    when it had no tally to write or had written it. `review close` runs `lens tally add` after `worklog add`, so a
    stop at either lost it; `build close` runs it first, so only a stop at it did, and not for a pick whose
    `tally: <lens> ` line the result `text` holds (that step succeeded)."""
    if bundle == 'review close' and step in ROW_STEPS:
        items, make = [item for item in options.repeated.get('item', []) if isinstance(item, str)], lens.item_option
    elif bundle == 'build close' and step == 'lens tally add':
        picks = [(name, text_option(options, f'{dest}-accepted'), text_option(options, f'{dest}-rejected'))
                 for name, dest in ((lens.MODEL_PICK_LENS, 'model-pick'), (lens.MODEL_PICK_WIDE_LENS, 'model-pick-wide'))]
        written = [line for line in text.splitlines() if line.startswith('tally: ')]
        items, make = [pick for pick in picks if pick[1] is not None and pick[2] is not None
                       and not any(line.startswith(f'tally: {pick[0]} ') for line in written)], pick_run
    else:
        return None
    if not items:
        return None
    session = text_option(options, 'session') or entry.get('sessionId')
    feature = text_option(options, 'feature')
    review = lens.review_mark(feature, text_option(options, 'ticket'), text_option(options, 'mode'),
                              text_option(options, 'of')) if feature else None
    try:
        runs = [make(item) for item in items]
    except argparse.ArgumentTypeError:
        return session, None, review, []
    flags = [flag for flag in options.repeated.get('severity', []) if isinstance(flag, str)] if make is lens.item_option else []
    try:
        return session, runs, review, [lens.severity_option(flag) for flag in flags]
    except argparse.ArgumentTypeError:
        return session, runs, review, []   # a malformed flag is dropped, the counts stay (D-19)


def pick_run(pick):
    """The tally run (lens, accepted, rejected, revised, serious) of one (lens, accepted text, rejected text) pick."""
    name, accepted, rejected = pick
    return name, records.count_option(accepted), records.count_option(rejected), None, None


def match_apply(command):
    """(the `--file` path or None, whether `--lower` is given) of each `observe apply` in the shell command `command`,
    in order."""
    for pair, rest in cli_calls(command):
        if pair == ('observe', 'apply'):
            yield text_option(rest, 'file'), bool(rest.get('lower'))


def part_id(call_id, number):
    """The id of the `number`-th (from 0) CLI call of one Bash call: the tool_use id for the first, `<id>#<n+1>` for
    the others, so each of them is its own row and its own batch id."""
    return call_id if not number else f'{call_id}#{number + 1}'


def has_work_unit(text):
    """True when the result `text` has a line `work unit:` (a `worklog add` wrote its row)."""
    return any(line.startswith('work unit:') for line in text.splitlines())


def is_denied_result(text):
    """True when the last `anomaly:` line of a failed call's result text, not counting a bundle's stop line
    (constants.BUNDLE_STOP), is an `anomaly: [Errno N]` line of a denied write (N in denied.DENIED_ERRNOS), and the
    text has no `work unit:` line, unless a `review close` stopped at `lens tally add` (its `worklog add` ran first
    and printed that line). Lines after it (a bundle's stdout, which the tool result puts after stderr) do not
    matter; a denied line earlier than another `anomaly:` line (a `cat` of a log) does not count."""
    if has_work_unit(text) and stopped_step('review close', text) != 'lens tally add':
        return False
    lines = [line.rstrip() for line in text.splitlines() if line.startswith('anomaly:')]
    if lines and STOP_LINE.match(lines[-1]):
        lines.pop()
    found = DENIED_LINE.match(lines[-1]) if lines else None
    return bool(found) and denied.is_denied(OSError(int(found.group(1)), ''))


def saved_lines(text):
    """{kind: [payload, ...]} of the `saved later: <kind> <payload>` lines of the result `text` (denied.SAVED_LATER,
    SAVED_KINDS), each list in line order."""
    found = {}
    for line in text.splitlines():
        if line.startswith(denied.SAVED_LATER):
            rest = line[len(denied.SAVED_LATER):].rstrip()
            for kind in SAVED_KINDS:
                if rest.startswith(f'{kind} '):
                    found.setdefault(kind, []).append(rest[len(kind) + 1:])
                    break
    return found


def saved_object(payload):
    """The dict of the JSON `payload` of a saved-later line, or None when it does not parse or is no object."""
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def saved_row(call_id, payload, stage, options, entry):
    """The row of a `saved later: work unit` line, with `call_id`, or None when it does not parse, fails the
    record checks (records_lines.work_unit_record, and the identifier check build_row makes), or has another feature,
    stage, ticket or session than its call (`stage`, `options` and the call `entry`, as build_row reads them)."""
    data = saved_object(payload)
    if data is None:
        return None
    if (data.get('feature'), data.get('stage'), data.get('ticket'), data.get('session')) != (
            text_option(options, 'feature'), stage, text_option(options, 'ticket'),
            text_option(options, 'session') or entry.get('sessionId')):
        return None
    names = [data.get(name) for name in ('feature', 'stage', 'session')]
    if not all(privacy.is_identifier(value) for value in names):
        return None
    try:
        return records_lines.work_unit_record(
            *names, data.get('date'), call=call_id, **{key: data.get(key) for key in (
                'started', 'ended', 'doc_bytes', 'ticket', 'mode', 'lenses', 'fix_rounds', 'changed_lines')})
    except RecordError:
        return None


def saved_tally(payloads):
    """(session, runs, review, severity) of the `saved later: lens tally` payloads of one call, in the shape of tally_of;
    `runs` is None when a line does not parse, is no tally line (lens.is_run), names another session than the
    first, or holds a `review` that is no text or differs from the others; `review` is the one mark the lines
    hold, else None. `severity` is the (lens, round, counts) of each line whose `severity` key passes
    lens.severity_well_formed; a key that fails is dropped and its line's counts stay (D-19, D-22)."""
    objects = [saved_object(payload) for payload in payloads]
    session = objects[0].get('session') if objects[0] else None
    if not isinstance(session, str) or not all(item and item.get('session') == session and lens.is_run(item)
                                               for item in objects):
        return session, None, None, []
    marks = [item.get('review') for item in objects]
    review = marks[0]
    if any(mark != review for mark in marks) or review is not None and not isinstance(review, str):
        return session, None, None, []
    severity = [(item['lens'], round_name, item['severity'][round_name]) for item in objects
                if 'severity' in item and lens.severity_well_formed(item) for round_name in lens.SEVERITY_ROUNDS]
    return session, [(item['lens'], item['accepted'], item['rejected'], item.get('revised'), item.get('serious'))
                     for item in objects], review, severity


def local_times(stamp):
    """(`date`, `ended`) of a transcript timestamp, in local time; None when it does not parse."""
    epoch = records.parse_ts(stamp)
    if epoch is None:
        return None
    when = datetime.fromtimestamp(epoch).astimezone()
    return when.strftime('%Y-%m-%d'), when.strftime(TICKET_TIME_FORMAT)


def text_option(options, name):
    value = options.get(name)
    return value if isinstance(value, str) else None


def count_of(options, name):
    """The count of the `--name` option, or None when it is absent or records.count_option refuses it."""
    try:
        return records.count_option(text_option(options, name) or '')
    except argparse.ArgumentTypeError:
        return None


def build_row(call_id, stage, options, entry):
    """The row of one denied call, or None when its arguments do not make a valid one; a count that count_of does
    not read is left out of the row."""
    times = local_times(entry.get('timestamp'))
    feature = text_option(options, 'feature')
    session = text_option(options, 'session') or entry.get('sessionId')
    if times is None or not all(privacy.is_identifier(value) for value in (feature, stage, session)):
        return None
    try:
        return records_lines.work_unit_record(feature, stage, session, times[0], ended=times[1],
                                              ticket=text_option(options, 'ticket'),
                                              mode=text_option(options, 'mode'), lenses=text_option(options, 'lenses'),
                                              call=call_id, fix_rounds=count_of(options, 'fix-rounds'),
                                              changed_lines=count_of(options, 'changed-lines'))
    except RecordError:
        return None


def path_key(path):
    """The key of a Write path in `writes`: a Windows drive path (`C:` and a slash) is normalised, so `C:/w/b.json`
    and `c:\\w\\b.json` match; any other path is kept as written."""
    if isinstance(path, str) and re.match(r'[A-Za-z]:[\\/]', path):
        return ntpath.normcase(ntpath.normpath(path))
    return path


def denied_events(path, since=None):
    """(call id, command, call entry, writes, result text, denied) of each Bash call in the transcript `path` whose
    result is denied (is_denied_result, with is_error) or holds a saved-later line (saved_lines, with is_error true
    or false), in file order, each id once; `denied` tells the first. `writes` maps each path of a Write so far to
    its last `content`; use it before the next step.
    A call whose entry is older than `since` (an ISO time text, D-1) is left out; a call whose time does not parse is kept."""
    since_epoch = records.parse_ts(since)
    pending, writes, seen = {}, {}, set()
    try:
        for entry in metrics.iter_entries(path):
            blocks = metrics.content_blocks(entry.get('message'))
            if entry.get('type') == 'assistant':
                for block in blocks:
                    tool_input = block.get('input')
                    if block.get('type') != 'tool_use' or not isinstance(tool_input, dict):
                        continue
                    if block.get('name') == 'Bash' and isinstance(block.get('id'), str):
                        pending[block['id']] = (tool_input.get('command'), entry)
                    elif block.get('name') == 'Write' and isinstance(tool_input.get('content'), str):
                        writes[path_key(tool_input.get('file_path'))] = tool_input['content']
            elif entry.get('type') == 'user':
                for block in blocks:
                    call_id = block.get('tool_use_id')
                    text = metrics.result_text(block) if block.get('type') == 'tool_result' else ''
                    if block.get('type') != 'tool_result' or call_id in seen or call_id not in pending:
                        continue
                    old = bool(block.get('is_error')) and is_denied_result(text)
                    if not (old or denied.SAVED_LATER in text and saved_lines(text)):
                        continue
                    seen.add(call_id)
                    called = records.parse_ts(pending[call_id][1].get('timestamp'))
                    if since_epoch is not None and called is not None and called < since_epoch:
                        continue
                    yield call_id, *pending[call_id], writes, text, old
    except OSError:
        return


def scan_transcript(path, since=None):
    """(calls, batches) of the transcript `path`, read in one pass; a call older than `since` is left out (denied_events). `calls` holds (call id, row, bundle, tally) of
    each denied CLI call, in file order (several in one Bash call get part_id ids), and of each call with a saved-later
    line (a lens sum call has the tally (session, [], None, []): its session is only summed); `row` is None when build_row or saved_row drops the call or a close bundle
    stopped at a step that is not a row step, and False when its row exists (a `review close` stopped at
    `lens tally add`); `tally` is tally_of's answer. `batches` holds (id, batch text, file path, bare name) of each denied `observe apply`: the
    `content` of the last Write to the call's `--file` path before it (a relative path is taken from the call
    entry's `cwd`), or None when there is none (D-11); a saved `observe batch` path other than the call's own
    `--file` gives (id, None, None, None), a failed record; a bare `--file` name (paths.resolve_input) also takes a saved
    path of that name, and `bare` is then the name, which backfill.rebuilt_batches checks against the data folder. Only the last Write per path is held while it reads.
    The saved-later rule has the known limits the module docstring names."""
    calls, batches = [], []
    for call_id, command, call_entry, writes, text, old in denied_events(path, since):
        saved, kinds, matches = saved_lines(text), list(saved_calls(command)), list(match_call(command))
        found, extra = {}, []   # found: part id -> [row, bundle, tally] of a call match_call finds
        for number, (stage, options, bundle) in enumerate(matches if old else []):
            part = part_id(call_id, number)
            step = stopped_step(bundle, text) if bundle else None
            keep = not bundle or step
            row = False if keep and has_work_unit(text) else build_row(part, stage, options, call_entry) if keep else None
            found[part] = [row, bundle, tally_of(bundle, options, step, call_entry, text) if keep else None]
        for number, payload in enumerate([] if has_work_unit(text) else saved.get(WORK_UNIT, [])[:len(matches)]):
            part = part_id(call_id, number)   # the line is the record (D-1), when it matches its call and no row was written
            stage, options, bundle = matches[number]
            found[part] = [saved_row(part, payload, stage, options, call_entry), bundle,
                           found[part][2] if part in found else None]
        first = next((number for number, kind in enumerate(kinds) if LENS_TALLY in kind), None)   # all lines go to it
        if first is not None and saved.get(LENS_TALLY):
            if WORK_UNIT in kinds[first]:   # a close bundle: its part id is match_call's
                number = sum(WORK_UNIT in kind for kind in kinds[:first])
                part = part_id(call_id, number)
                found.setdefault(part, [False, matches[number][2], None])[2] = saved_tally(saved[LENS_TALLY])
            else:
                extra.append((call_id, False, None, saved_tally(saved[LENS_TALLY])))
        sums = sum(LENS_SUM in kind for kind in kinds)
        for number, session in enumerate(saved.get(LENS_SUM, [])[:sums]):   # no runs to write: the session is summed
            extra.append((part_id(call_id, number), False, None, (session, [], None, [])))
        calls += [(part, *item) for part, item in found.items()] + extra
        applies = list(match_apply(command))
        given = [file_path for file_path, _ in applies]
        own = [absolute_path(file_path, call_entry.get('cwd')) if file_path and not lower else None
               for file_path, lower in applies]
        file_paths, in_data = (dict(enumerate(own)) if old else {}), {}
        plain = [number for number, (_, lower) in enumerate(applies) if not lower]   # a `--lower` call prints no line
        for line, saved_path in enumerate(saved.get(OBSERVE_BATCH, [])[:sum(OBSERVE_BATCH in kind for kind in kinds)]):
            number = plain[line] if line < len(plain) else len(applies) + line - len(plain)
            name = given[number] if number < len(given) else None
            if number < len(own) and own[number] and norm_path(own[number]) == norm_path(saved_path):
                file_paths[number] = own[number]   # the line names the call's own --file, no other path (ADR-0076)
            elif name and is_bare_name(name) and folder_name(saved_path)[1] == name:
                file_paths[number], in_data[number] = saved_path, name   # backfill.rebuilt_batches checks the folder is the data folder
            else:
                batches.append((part_id(call_id, number), None, None, None))   # another path: a failed record
                file_paths.pop(number, None)
        for number, file_path in sorted(file_paths.items()):
            if file_path:
                batches.append((part_id(call_id, number), writes.get(path_key(file_path)), file_path, in_data.get(number)))
    return calls, batches


def is_bare_name(name):
    """True for a `--file` value that paths.resolve_input may send to the data folder: no folder part, and not `-`,
    empty, `.` or `..`."""
    return name not in ('-', '', '.', '..') and posixpath.basename(name) == name and ntpath.basename(name) == name


def folder_name(path):
    """(folder, file name) of `path`, split in its own flavour (ntpath for a drive or a backslash)."""
    flavor = ntpath if ntpath.splitdrive(path)[0] or '\\' in path else posixpath
    return flavor.split(path)


def absolute_path(file_path, cwd):
    """`file_path` as the call's `--file` names it, a relative one joined to the call's `cwd` (normpath, no symlink
    followed); an absolute path stays as written."""
    if not (posixpath.isabs(file_path) or ntpath.isabs(file_path)) and isinstance(cwd, str):
        flavor = ntpath if ntpath.splitdrive(cwd)[0] or '\\' in cwd else posixpath
        return flavor.normpath(flavor.join(cwd, file_path))
    return file_path


def norm_path(path):
    """`path` in comparison form: normpath of its own flavour (ntpath for a drive or a backslash, which also folds
    case and slashes), never realpath."""
    flavor = ntpath if ntpath.splitdrive(path)[0] or '\\' in path else posixpath
    return flavor.normcase(flavor.normpath(path))


def scanned_transcript(scanned, path, since=None):
    """scan_transcript(path, since), kept in the dict `scanned` so a run reads each transcript once."""
    if path not in scanned:
        scanned[path] = scan_transcript(path, since)
    return scanned[path]


# ---------- building the rows ----------

def key_of(row):
    return tuple(row.get(name) for name in KEY_FIELDS)


def transcript_paths(projects):
    """The main transcript and the subagent files of every session under `projects`, in file order."""
    return [path for _, main, subs in metrics.list_sessions(projects) for path in (main, *subs)]


def transcript_key(projects, path):
    """The key of the transcript `path` in the status: its path inside `projects`, in forward-slash form."""
    return path.relative_to(projects).as_posix()


def entry_of(per, projects, path):
    """The entry {rebuilt, failed, calls} of the transcript `path` in `per` (key: transcript_key), made when missing.
    `calls` holds the ids of the denied calls rebuilt from it, each counted in `rebuilt`."""
    return per.setdefault(transcript_key(projects, path), {'rebuilt': 0, 'failed': [], 'calls': []})


def rebuilt_rows(projects, home_rows, only=None, per=None, scanned=None, since=None):
    """(rows to add, ids of the denied calls rebuilt, ids of those not rebuilt), from every transcript under
    `projects`, or only from those in the set `only`. No row for a call id in `home_rows`, and a bare `worklog add`
    row only when no row of home (or of this run) has its feature, stage, ticket and session; both kinds still
    count as rebuilt. The dict `per` gets, for each transcript read, its entry (entry_of): a call id found in two
    transcripts is in the entry of each, and counted once in the sum (backfill.total_rebuilt). A denied call older than
    the time `since` is skipped (D-1)."""
    known_ids = {row.get('call') for row in home_rows}
    known_keys = {key_of(row) for row in home_rows}
    found, rebuilt, not_rebuilt = [], set(), set()
    per = {} if per is None else per
    scanned = {} if scanned is None else scanned
    for path in transcript_paths(projects):
        if only is not None and path not in only:
            continue
        entry = entry_of(per, projects, path)
        for call_id, row, bundle, _ in scanned_transcript(scanned, path, since)[0]:
            if row is False:   # its row was written by the worklog add that ran before the stop
                continue
            if row is None:
                if call_id not in entry['failed']:
                    entry['failed'].append(call_id)
                not_rebuilt.add(call_id)
                continue
            if call_id not in entry['calls']:
                entry['calls'].append(call_id)
                entry['rebuilt'] += 1
            rebuilt.add(call_id)
            if call_id in known_ids or (not bundle and key_of(row) in known_keys):
                continue
            known_ids.add(call_id)
            known_keys.add(key_of(row))
            found.append(row)
    return found, rebuilt, not_rebuilt
