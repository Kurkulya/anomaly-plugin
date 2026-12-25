"""backfill: rebuild the `work-units.jsonl` rows that a sandboxed `worklog add`, `build close` or
`review close` could not write, and the batches of a sandboxed `observe apply`, from the session transcripts
(ADR-0061).

A denied call is a tool result with `is_error: true`, whose last `anomaly:` line, not counting a bundle's stop line, is `anomaly: [Errno N]` with N in
denied.DENIED_ERRNOS, and no `work unit:` line. It reads each session's main transcript and every
`<session>/subagents/agent-*.jsonl` (the readers of metrics.py) and appends one row per denied call:

  feature, ticket, mode  from the call's arguments, as are `lenses`, `fix_rounds` and `changed_lines`; stage `build` or `review` for a bundle
  session                from `--session`, else the `sessionId` of the call's entry
  date, ended            from the call entry's timestamp, in local time (what `worklog add` writes)
  call                   the tool_use id (`<id>#<n>` for the second and later CLI calls of one Bash call); a later run skips every id already in home

No `started` and no `doc_bytes`. Each denied bundle call is its own row; bare `worklog add` calls collapse
on feature + stage + ticket + session, also against the rows already in home (conduct retries the add).
A run holds `backfill.lock` in home, as `measure` holds `metrics.lock`, and commits the work-units file it wrote in one commit.
It keeps its counts, its failed records, its last failure and the seen mark of `backfill --status` in
constants.BACKFILL_STATUS_FILE in home, rewritten and committed only when they change; the nudge reads it.
The data folder keeps, in constants.BACKFILL_STAMPS_FILE and never committed, the size, mtime and counts of each
transcript at the last good run; a run reads only the transcripts that differ, and a failed run leaves the saved
state of the transcripts it did not finish.
Each run first commits the work-units file when an earlier run left it uncommitted, and the observe files (anomalies,
index, lens and kind files, as observe.batch_paths names them) of a batch whose commit failed, which the status keeps
in `uncommitted`; a stored commit failure clears only after that commit succeeds.
The status also keeps `since`, the time of the first run: a denied call older than it is never rebuilt (D-1), and
`applied`, the call ids of the observe batches applied, which a run does not apply again (D-11).

The lens tally of a denied close bundle is rebuilt too, in the data folder (where `lens tally add` writes it): from the call's own `--item` arguments (`review close`, stopped at `worklog add` or at
`lens tally add`; its repeated `--severity` flags, read beside `--item`, give the `severity` key of the line) or its `--model-pick-*` and `--model-pick-wide-*` arguments (`build close`, stopped at
`lens tally add`, without a pick whose `tally:` line its result holds), through lens.tally_runs, with the same
`call: <tool_use_id>` field and the `review` mark of the call's own `--feature`, `--ticket`, `--mode` and `--of`
(lens.review_mark; none without them); a rerun skips every id already in the tally file. A review close stopped at `lens
tally add` is read although its result holds `work unit:`. Each such session is then summed (lens.sum_runs) and
recorded in home like an `observe apply` batch of lenses. A call whose lens `lens tally add` refuses writes no
tally and counts as not rebuilt (key `<id>#lens`). A `severity` key (from the flags, or from a `saved later:` line
below) that is malformed (lens.severity_well_formed), whose flag does not parse, or that tally_runs refuses (a wrong sum)
is dropped and the line's counts are rebuilt without it, so the key never fails the call; a bad `--severity` flag
drops every severity key of that call while the counts stay; a saved line's malformed key drops only that line's key,
a key tally_runs refuses drops every key of the call; a call with no `--severity` rebuilds as before.

A denied `observe apply` is rebuilt from the `content` of the last Write before it to its `--file` path:
observe.parse_batch and observe.apply_batch take it (each batch makes its own commit; a sighting already
recorded for its session is skipped; a new problem without effort is recorded with a blank one). A refused
batch, or one with no earlier Write, writes nothing and counts as not rebuilt (D-11).

A calm command that met a denied write prints `saved later: <kind> <payload>` lines (denied.SAVED_LATER) and exits 0, so
its result may have is_error true or false. Such a line is rebuilt, next to the `anomaly: [Errno N]` rule above (which
stays for sessions from before it), only when the same Bash command holds the matching call: `work unit <record JSON>`
from `worklog add`, `build close` or `review close` (a row with the fields of the line and `call`); `lens tally <line
JSON>` from `lens tally add` or a close bundle (a tally line with `call`); `lens sum <session>`, the session bare, from
`lens tally sum`; `observe batch <absolute path>` from `observe apply` (the last Write to that path, applied through
the checks above). A session with a tally line or a sum line is summed as above; a sum line whose session name the CLI
would refuse, or whose session has no tally run, is a failed record (`<session>#lens`). The calls of one Bash command are
numbered like match_call numbers them (part_id); a call both rules match is rebuilt once under one `call` id, with the
record of the line. A line whose JSON does not parse or whose record fails the record checks is a failed record and
writes nothing; so is a `work unit` line whose feature, stage, ticket or session is not the call's own, and an
`observe batch` path that is not the call's own `--file` (both made absolute with normpath, never realpath). A result
that holds a `work unit:` line has its row written, so its `work unit` lines are not read. A batch with no earlier
Write is rebuilt from the session's tally lines (lens.sum_runs) only when its path is the data folder's lens batch
file (constants.LENS_BATCH_FILE); any other path with no Write is a failed record. Known limits: the `work unit`
lines are numbered, not matched to their calls, so when an earlier call of the Bash command prints no such line (its
row was written), a later line takes the earlier call's part id and bundle, and when any call of the command wrote its
row (a `work unit:` line) a saved line of another call is not read; all `lens tally` lines of one Bash command go to
its first call that writes them, so two `lens tally add` calls with different sessions make a failed record.
"""
import argparse
import json
import ntpath
import os
import posixpath
import re
import shlex
from datetime import datetime, timezone
from pathlib import Path

from ... import constants, denied, files, gitrepo, lens, metrics, observe, paths, privacy, records
from ...constants import (ANOMALIES_DIR, BACKFILL_STAMPS_FILE, BACKFILL_STATUS_FILE, COMMIT_SCOPE, INDEX_FILE, LENSES_FILE,
                          LENS_TALLY_FILE, SESSION_KINDS_FILE, TICKET_TIME_FORMAT, WORK_UNITS_FILE)
from ...files import RecordError

LOCK_FILE = 'backfill.lock'
CLI_NAMES = ('anomaly', 'anomaly.py')   # `anomaly <cmd>` and `python "<root>/scripts/anomaly.py" <cmd>` (D-24)
BUNDLE_STAGES = {('build', 'close'): 'build', ('review', 'close'): 'review'}
ROW_STEPS = ('worklog add', 'lens tally add')   # the steps of a close bundle that stand for its row (the rest write ticket lines)
DENIED_EXIT = 2   # bundle.run_step gives an OSError the exit 2
DENIED_LINE = re.compile(r'^anomaly: \[Errno (\d+)\]', re.M)
STOP_LINE = re.compile('^' + re.escape(constants.BUNDLE_STOP).replace(r'\{bundle\}', '.+').replace(r'\{step\}', '.+')
                       .replace(r'\{code\}', r'\d+') + '$')   # the stop line of a bundle, as constants.BUNDLE_STOP writes it
OPERATOR_CHARS = set(';&|()<>\n')   # shlex's default punctuation_chars and the newline: a word made of these ends a simple command
WORK_UNIT, LENS_TALLY, LENS_SUM, OBSERVE_BATCH = (denied.SAVED_WORK_UNIT, denied.SAVED_LENS_TALLY, denied.SAVED_LENS_SUM,
                                                   denied.SAVED_OBSERVE_BATCH)
SAVED_KINDS = (WORK_UNIT, LENS_TALLY, LENS_SUM, OBSERVE_BATCH)   # the kinds of saved-later line (D-1)
SAVED_CALLS = {('worklog', 'add'): (WORK_UNIT,), ('build', 'close'): (WORK_UNIT, LENS_TALLY),
               ('review', 'close'): (WORK_UNIT, LENS_TALLY), ('lens', 'tally', 'add'): (LENS_TALLY,),
               ('lens', 'tally', 'sum'): (LENS_SUM,), ('observe', 'apply'): (OBSERVE_BATCH,)}   # call -> its kinds (D-2)
KEY_FIELDS = ('feature', 'stage', 'ticket', 'session')
RUNNING_LINE = 'backfill: a backfill is running'   # `backfill --status` finds the lock of a run held


def note(lines, stream, text):
    """Add the output line `text` for `stream` ('out' or 'err') to the list `lines` (None drops it); the command
    module anomaly_loop/backfill.py prints the list, in order: this module prints nothing."""
    if lines is not None:
        lines.append((stream, text))


# ---------- matching a call ----------

def command_words(command):
    """The words of a shell command, one list per simple command (split at ; & | and the like, and at a newline
    outside quotes); [] when the text does not parse."""
    def tokens(posix):
        lexer = shlex.shlex(command, posix=posix, punctuation_chars=''.join(sorted(OPERATOR_CHARS)))
        lexer.whitespace = ' \t\r'
        lexer.whitespace_split = True
        lexer.commenters = ''   # shlex would eat the newline that ends a comment line
        return list(lexer)
    try:
        words = tokens(True)
    except ValueError:
        return []
    try:
        quoted = tokens(False)   # the second pass keeps the quotes of a word
    except ValueError:   # it reads no backslash escape
        quoted = []
    if len(quoted) != len(words):   # the passes do not line up: no word is taken as a comment
        quoted = [''] * len(words)
    segments, current, commented = [], [], False
    for word, source in zip(words, quoted):
        operator = set(word) <= OPERATOR_CHARS
        if commented and not (operator and '\n' in word):
            continue
        commented = False
        if operator:
            segments.append(current)
            current = []
        elif source.startswith('#'):   # an unquoted `#` word; a `#` inside a word is no comment
            commented = True
        else:
            current.append(word)
    return segments + [current]


class Options(dict):
    """The options of one call, by name (the last value of a repeated option); `repeated` holds every value of each."""

    def __init__(self):
        super().__init__()
        self.repeated = {}


def options_of(words):
    """The `--name value` and `--name=value` options among `words` (a flag has the value True), as Options."""
    found, index = Options(), 0
    while index < len(words):
        word = words[index]
        index += 1
        if not word.startswith('--'):
            continue
        name, equals, value = word[2:].partition('=')
        if not equals and index < len(words) and not words[index].startswith('--'):
            value, index = words[index], index + 1
        found[name] = value if (equals or value) else True
        found.repeated.setdefault(name, []).append(found[name])
    return found


def cli_words(command):
    """The words after the CLI name of each CLI call in the shell command `command`, in both forms (D-24)."""
    for words in command_words(command) if isinstance(command, str) else []:
        for index, word in enumerate(words):
            if word.rsplit('/', 1)[-1] in CLI_NAMES and index + 2 < len(words):
                yield words[index + 1:]


def cli_calls(command):
    """((command, subcommand), options) of each CLI call in the shell command `command`, in both forms (D-24)."""
    for rest in cli_words(command):
        yield (rest[0], rest[1]), options_of(rest[2:])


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
    record checks (records.work_unit_record, and the identifier check build_row makes), or has another feature,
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
        return records.work_unit_record(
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
    epoch = metrics.parse_ts(stamp)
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
        return records.work_unit_record(feature, stage, session, times[0], ended=times[1],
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
    since_epoch = metrics.parse_ts(since)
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
                    called = metrics.parse_ts(pending[call_id][1].get('timestamp'))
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
    path of that name, and `bare` is then the name, which rebuilt_batches checks against the data folder. Only the last Write per path is held while it reads.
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
                file_paths[number], in_data[number] = saved_path, name   # rebuilt_batches checks the folder is the data folder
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


# ---------- the command ----------

def key_of(row):
    return tuple(row.get(name) for name in KEY_FIELDS)


def transcript_paths(projects):
    """The main transcript and the subagent files of every session under `projects`, in file order."""
    return [path for _, main, subs in metrics.list_sessions(projects) for path in (main, *subs)]


def transcript_key(projects, path):
    """The key of the transcript `path` in the status: its path inside `projects`, in forward-slash form."""
    return path.relative_to(projects).as_posix()


def stamp_of(path):
    """{size, mtime} of the transcript `path` (mtime in nanoseconds), or None when it cannot be read."""
    try:
        found = path.stat()
    except OSError:
        return None
    return {'size': found.st_size, 'mtime': found.st_mtime_ns}


def entry_of(per, projects, path):
    """The entry {rebuilt, failed, calls} of the transcript `path` in `per` (key: transcript_key), made when missing.
    `calls` holds the ids of the denied calls rebuilt from it, each counted in `rebuilt`."""
    return per.setdefault(transcript_key(projects, path), {'rebuilt': 0, 'failed': [], 'calls': []})


def rebuilt_rows(projects, home_rows, only=None, per=None, scanned=None, since=None):
    """(rows to add, ids of the denied calls rebuilt, ids of those not rebuilt), from every transcript under
    `projects`, or only from those in the set `only`. No row for a call id in `home_rows`, and a bare `worklog add`
    row only when no row of home (or of this run) has its feature, stage, ticket and session; both kinds still
    count as rebuilt. The dict `per` gets, for each transcript read, its entry (entry_of): a call id found in two
    transcripts is in the entry of each, and counted once in the sum (status_counts). A denied call older than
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


def rebuilt_tallies(projects, home, data, today, only=None, per=None, scanned=None, failures=None,
                    uncommitted_paths=None, since=None, lines=None):
    """Write to LENS_TALLY_FILE in the data folder `data` the tally lines of each denied close bundle (tally_of),
    as `lens tally add` stores them (lens.tally_runs) plus `call: <tool_use_id>`, skipping each id already in the
    file. Then, for each session with such a call, sum its runs in the file (lens.sum_runs, as `lens tally sum`)
    and record the lens lines in home like a batch of `observe apply` (apply_new: larger totals replace the
    session's line, the same totals write nothing). A call whose arguments `lens tally add` refuses writes
    nothing and its key `<call id>#lens` goes to the `failed` of its transcript's entry in `per`; a session whose
    sum home refuses (a smaller count) fails as `<session>#lens`. `failures` and `uncommitted_paths` are as for
    rebuilt_batches. Only the transcripts in the set `only` are
    read (all when it is None). A denied call older than the time `since` is skipped (D-1). Returns the number of lines written."""
    data = Path(data)
    path = data / LENS_TALLY_FILE
    done = {line.get('call') for line in files.load_lines(path)}
    per = {} if per is None else per
    scanned = {} if scanned is None else scanned
    written, sessions = 0, {}
    for transcript in transcript_paths(projects):
        if only is not None and transcript not in only:
            continue
        entry = entry_of(per, projects, transcript)
        for call_id, row, _, tally in scanned_transcript(scanned, transcript, since)[0]:
            if tally is None:
                continue
            try:
                session, runs, review, severity = tally
                if runs is None:
                    raise RecordError('lens tally: an argument does not parse')
                try:
                    lines, _ = lens.tally_runs(home, session, runs, review, severity)
                except RecordError:   # the severity key never fails the call: rebuild the counts without it (D-19)
                    lines, _ = lens.tally_runs(home, session, runs, review)
            except RecordError:
                if f'{call_id}#lens' not in entry['failed']:
                    entry['failed'].append(f'{call_id}#lens')
                continue
            sessions.setdefault(session, entry)
            if lines and call_id not in done:   # a lens sum call has no runs to write
                lens.append_tally(data, [{**line, 'call': call_id} for line in lines])
                done.add(call_id)
                written += len(lines)
    for session, entry in sessions.items():
        try:
            batch = lens_batch(data, session, today)
            apply_new(home, batch, today, failures, uncommitted_paths, lines)
        except RecordError:
            if f'{session}#lens' not in entry['failed']:
                entry['failed'].append(f'{session}#lens')
    return written


def lens_batch(data, session, today):
    """The observe batch of the lens lines of `session`, parsed from the runs in the tally file of the data folder
    `data`: what `lens tally sum` writes to its batch file (lens.run_sum, checked the same way). A refused session name,
    or no run of the session, raises RecordError, as the command does."""
    lens.check_names(session)
    lenses = lens.sum_runs(files.load_lines(Path(data) / LENS_TALLY_FILE), session)
    if not lenses:
        raise RecordError(f'no lens runs for session {session} in {Path(data) / LENS_TALLY_FILE}')
    return observe.parse_batch({'lenses': lenses}, today)


def lens_batch_of_file(data, file_path, today):
    """lens_batch for the batch file `file_path`, only when it is the lens batch file of the data folder `data`
    (constants.LENS_BATCH_FILE, which `lens tally sum` wrote through the CLI, so no Write holds it); any other
    path, or no data folder, raises RecordError. No file is read from disk but the tally file."""
    prefix, suffix = constants.LENS_BATCH_FILE.split('{session}')
    flavor = ntpath if ntpath.splitdrive(file_path or '')[0] or '\\' in (file_path or '') else posixpath
    name = flavor.basename(file_path or '')
    session = name[len(prefix):len(name) - len(suffix)] if name.startswith(prefix) and name.endswith(suffix) else ''
    if data is None or not session or norm_path(file_path) != norm_path(str(Path(data) / name)):
        raise RecordError('no earlier Write to the batch file')
    return lens_batch(data, session, today)


def apply_new(home, batch, today, failures=None, uncommitted_paths=None, lines=None):
    """Apply `batch` through observe.apply_batch (it makes its own commit) when it would record something new, and
    return True; return False when it records nothing. A failed commit line goes to `lines` as an `err` line and to
    the list `failures`, its paths (relative to home) to `uncommitted_paths`.
    A new problem without effort is accepted here; a refused batch raises RecordError as in apply_batch."""
    checked = observe.check_batch(home, batch, today, require_effort=False)
    if not records_something(checked):
        return False
    for line in observe.apply_batch(home, batch, today, require_effort=False):
        if line.startswith('commit: failed'):
            note(lines, 'err', line)
            if failures is not None:
                failures.append(line)
            if uncommitted_paths is not None:
                uncommitted_paths += [path.relative_to(home).as_posix() for path in observe.batch_paths(home, checked)]
    return True


def records_something(checked):
    """True when applying a batch would write a record, `checked` being its observe.check_batch result: a sighting
    not yet counted for its session, a lens line with larger totals, or a session kind that differs."""
    _, (_, changed, _), (lens_records, lens_replaced, _), (kind_record, _) = checked
    return bool(changed or lens_records or lens_replaced or kind_record)


def rebuilt_batches(projects, home, today, failures=None, failed=None, only=None, per=None, scanned=None,
                    uncommitted_paths=None, applied_ids=None, since=None, lines=None, data=None):
    """Apply each denied `observe apply` batch of every transcript under `projects` through observe.parse_batch
    and observe.apply_batch (each makes its own commit); a batch that records nothing new (a second run) is
    counted and not applied, since apply_batch would rewrite INDEX.md with today's date and commit it (AC-12).
    Each failed commit line is added to `lines` as an `err` line and to the list `failures`; the key (batch_key) of each
    batch not rebuilt (n counts the denied batches of a transcript from 0) is added to the list `failed`.
    Only the transcripts in the set `only` are read (all when it is None); the dict `per` gets the counts of
    each, as for rebuilt_rows; so does `scanned`, the transcripts already read. The paths of a batch whose commit
    failed are added, relative to home, to the list `uncommitted_paths`. A batch whose call id is in the list
    `applied_ids` is counted and not applied again (D-11); the id of each batch applied is added to it. A denied
    call older than the time `since` is skipped (D-1). A batch with no earlier Write is rebuilt from the tally
    lines in the data folder `data` when its file is that folder's lens batch file (lens_batch_of_file).
    Returns (batches applied: those that recorded something, batches not rebuilt: refused, not JSON, or with no
    earlier Write and no lens batch file)."""
    applied = not_rebuilt = 0
    per = {} if per is None else per
    scanned = {} if scanned is None else scanned
    applied_ids = [] if applied_ids is None else applied_ids
    for path in transcript_paths(projects):
        if only is not None and path not in only:
            continue
        entry = entry_of(per, projects, path)
        for number, (call_id, text, file_path, bare) in enumerate(scanned_transcript(scanned, path, since)[1]):
            if call_id in applied_ids:
                entry['rebuilt'] += 1
                continue
            try:
                if bare and (data is None or norm_path(folder_name(file_path)[0]) != norm_path(str(data))):
                    raise RecordError('the batch file of a bare name is not in the data folder')
                if text is None:
                    batch = lens_batch_of_file(data, file_path, today)
                else:
                    batch = observe.parse_batch(json.loads(text), today)
                applied += apply_new(home, batch, today, failures, uncommitted_paths, lines)
                applied_ids.append(call_id)
                entry['rebuilt'] += 1
            except (RecordError, ValueError):
                not_rebuilt += 1
                entry['failed'].append(batch_key(projects, path, number))
                if failed is not None:
                    failed.append(batch_key(projects, path, number))
    return applied, not_rebuilt


def batch_key(projects, path, number):
    """The key of the `number`-th denied batch of the transcript `path`: its path inside `projects`, in
    forward-slash form, so the status holds no absolute path and the key is the same on POSIX and Windows."""
    return f'{path.relative_to(projects).as_posix()}#{number}'


# ---------- the status in home (D-33, D-38) ----------

def load_status(home):
    """The status of home: {rebuilt, failed, seen, failure, uncommitted, applied, since, unshown}, `unshown` being the
    count (an int) of the rebuilt records (work-unit rows and observe batches) the start message has not shown yet,
    `uncommitted` being the observe
    files (relative to home) of a batch whose commit failed, `applied` the sorted call ids of the observe batches
    applied, `since` the ISO time (UTC) of the first run, '' before it (D-1),
    `failed` and `seen` being sorted ids (a call
    id, or `<transcript path inside the projects folder>#<n>` for the n-th denied batch of a transcript);
    `rebuilt` and `failed` are the sums over the per-transcript state of load_stamps. A missing or damaged
    file is all zero. Any other OSError (a denied read) is raised."""
    status = {'rebuilt': 0, 'failed': [], 'seen': [], 'failure': '', 'uncommitted': [], 'applied': [],
              'since': '', 'unshown': 0}
    try:
        stored = json.loads((Path(home) / BACKFILL_STATUS_FILE).read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError):
        return status
    if isinstance(stored, dict):
        for name, value in stored.items():
            if name in status and type(value) is type(status[name]):
                status[name] = value
    for name in ('failed', 'seen', 'uncommitted', 'applied'):
        status[name] = [item for item in status[name] if isinstance(item, str)]
    return status


def status_lines(status):
    """The lines of `backfill --status`: only the failure when the last run failed, else the `backfilled:` line
    and the not rebuilt line, each when its count is not 0."""
    if status['failure']:
        return [f'backfill: last run failed: {status["failure"]}']
    lines = []
    if status['rebuilt']:
        lines.append(f'backfilled: {status["rebuilt"]} rows from sandboxed sessions')
    if status['failed']:
        lines.append(f'backfill: {len(status["failed"])} failed records not rebuilt')
    return lines


def nudge_text(status):
    """The nudge line of the status, or None: the failure while the last run failed, else the count of the
    rebuilt records not shown yet (`unshown`) and the count of the failed records that are not in the seen ids
    (D-34), each while there are any, in one line when both are (D-6)."""
    if status['failure']:
        return f'anomaly: backfill failed: {status["failure"]}'
    new = set(status['failed']) - set(status['seen'])
    saved = f'anomaly: backfill saved {status["unshown"]} records from sandboxed sessions'
    if status['unshown'] > 0 and new:
        return f'{saved}; {len(new)} failed records it could not rebuild — run backfill --status'
    if status['unshown'] > 0:
        return saved
    if new:
        return (f'anomaly: backfill found {len(new)} failed records it could not rebuild '
                '— run backfill --status')
    return None


def mark_shown(home, status):
    """Mark the `unshown` count of `status` as shown after nudge_text printed it: nothing when the last run failed
    or the count is 0. Written only under the backfill lock, as run_status does, so it never overwrites a count a
    running backfill is adding; when the lock is held nothing is written and the line shows at the next start.
    The count is lowered by the shown value from the reloaded status, so a count added since the first read stays."""
    if status['failure'] or status['unshown'] == 0:
        return
    with files.file_lock(Path(home) / LOCK_FILE, 0, constants.METRICS_LOCK_STALE_SECONDS) as held:
        if held:
            current = load_status(home)
            store_status(home, {**current, 'unshown': max(0, current['unshown'] - status['unshown'])})


def uncommitted(home, path):
    """True when `path` is untracked or modified in the git repository of home (False without one)."""
    repo = gitrepo.find_repo(home)
    if repo is None:
        return False
    try:
        return bool(gitrepo.run(repo, 'status', '--porcelain', '--', str(path)).stdout.strip())
    except gitrepo.GitError:
        return False


def store_status(home, status, lines=None):
    """Write the status when it differs from the stored one, then commit it when it was written or is still
    uncommitted from an earlier run; a commit failure goes to `lines` as an `err` line."""
    path = Path(home) / BACKFILL_STATUS_FILE
    written = status != load_status(home)
    if written:
        files.write_lines(path, [files.dump(status)])
    if written or uncommitted(home, path):
        line = observe.commit_home(home, [path], f'chore({COMMIT_SCOPE}): backfill status')
        if line.startswith('commit: failed'):
            note(lines, 'err', line)


def commit_failure_reason(line):
    """The reason stored for a failed commit `line`, with no git detail (it holds the repository path):
    `commit failed (git <subcommand>)`, or `commit failed` when the line names no subcommand."""
    found = re.search(r'\(git (\S+) failed in ', line)
    return f'commit failed (git {found.group(1)})' if found else 'commit failed'


def failure_reason(error):
    """The reason stored for `error`, with no absolute path: an OSError gives its strerror (not its filename), a
    PathError its message up to the first `: ` (the path follows it), a RecordError `not UTF-8 text` when it
    names a file that is not UTF-8 (files.load_lines puts the path first); the other RecordError messages
    hold no path."""
    if isinstance(error, OSError):
        return error.strerror or type(error).__name__
    if isinstance(error, paths.PathError):
        return str(error).partition(': ')[0]
    if isinstance(error, RecordError) and str(error).endswith(': not UTF-8 text'):
        return 'not UTF-8 text'
    return str(error)


def keep_failure(home, error, lines=None):
    """Store `error` as the last run's failure, keeping the other fields; a denied write does not mask it."""
    try:
        store_status(home, {**load_status(home), 'failure': ' '.join(failure_reason(error).split())}, lines)
    except OSError:
        pass


def run_status(args, environ, lines):
    """Add the status lines to `lines`, then mark the current failed records as seen (D-34): the write comes last,
    so a denied one (denied.routed in the command module) leaves the lines above it."""
    home = paths.resolve_home(args.home, environ)
    status = load_status(home)
    for line in status_lines(status):   # before the lock: a read-only home cannot create it
        note(lines, 'out', line)
    if status['failure'] or status['seen'] == status['failed']:   # nothing to write: no lock needed
        return 0
    with files.file_lock(home / LOCK_FILE, 0, constants.METRICS_LOCK_STALE_SECONDS) as held:   # no wait: a run may take long
        if not held:
            note(lines, 'out', RUNNING_LINE)
            return 0
        status = load_status(home)   # a run may have written since the first read
        if not status['failure'] and status['seen'] != status['failed']:
            store_status(home, {**status, 'seen': status['failed']}, lines)
    return 0


def run_backfill(args, environ, lines):
    home = paths.resolve_home(args.home, environ)
    try:
        return rebuild(args, environ, home, lines)
    except (paths.PathError, OSError) as error:   # an OSError of the run is kept inside the lock too, and again here
        keep_failure(home, error, lines)
        raise


def load_stamps(data, home):
    """The per-transcript state of the last good run, {transcript key: {size, mtime, rebuilt, failed}}, from
    BACKFILL_STAMPS_FILE in the data folder; {} with a missing or damaged file, or when the
    file was written for another home (the data folder is resolved apart from home, so two homes can share it)."""
    try:
        stored = json.loads((Path(data) / BACKFILL_STAMPS_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(stored, dict) or stored.get('home') != str(Path(home).resolve()):
        return {}
    return stored['transcripts'] if isinstance(stored.get('transcripts'), dict) else {}


def store_stamps(data, home, transcripts):
    """Write the per-transcript state, with the home it belongs to, when it differs from the stored one. It is
    throwaway state (ADR-0001): never committed, and a data folder that cannot be written only means the next run
    reads every transcript."""
    if transcripts == load_stamps(data, home):
        return
    try:
        files.write_lines(Path(data) / BACKFILL_STAMPS_FILE,
                          [files.dump({'home': str(Path(home).resolve()), 'transcripts': transcripts})])
    except OSError:
        pass


def unchanged(entry, stamp):
    """True when the stored `entry` of a transcript (see load_stamps) has the size and mtime of `stamp`."""
    return (stamp is not None and isinstance(entry, dict) and entry.get('size') == stamp['size']
            and entry.get('mtime') == stamp['mtime'] and type(entry.get('rebuilt')) is int
            and isinstance(entry.get('failed'), list) and isinstance(entry.get('calls'), list))


def total_rebuilt(transcripts):
    """The number of records rebuilt over the per-transcript entries: each call id once, whatever the number of
    transcripts that hold it, and each batch (an entry's `rebuilt` less its call ids) as counted."""
    calls = {call_id for entry in transcripts.values() for call_id in entry['calls']}
    return len(calls) + sum(entry['rebuilt'] - len(entry['calls']) for entry in transcripts.values())


def leftover_path(home, name):
    """The path in home of `name`, one of the files observe writes for a batch (observe.batch_paths: an anomaly
    file, the index, the lens file, the session kinds file), or None for any other name."""
    if '\\' in name:   # a Windows separator would pass the checks below and climb out of the folder
        return None
    parts = name.split('/')
    if name in (INDEX_FILE, LENSES_FILE, SESSION_KINDS_FILE) or (
            len(parts) == 2 and parts[0] == ANOMALIES_DIR and parts[1] not in ('', '.', '..')
            and parts[1].endswith('.md')):
        return Path(home) / name
    return None


def commit_leftover(home, names=()):
    """Commit the work-units file, and the observe files `names` of a batch whose commit failed, when an earlier
    run left them uncommitted (the only paths of home that backfill writes outside the status file, ADR-0001);
    the line of commit_home, or '' when there was nothing to commit."""
    wanted = [home / WORK_UNITS_FILE] + [path for path in (leftover_path(home, name) for name in names) if path]
    left = [path for path in wanted if uncommitted(home, path)]
    if not left:
        return ''
    return observe.commit_home(home, left, f'chore({COMMIT_SCOPE}): backfill leftover files')


def rebuild(args, environ, home, lines):
    projects = paths.resolve_projects(args.projects, environ)
    if not projects.is_dir():
        raise paths.PathError(f'transcript folder not found: {projects}')
    data = paths.resolve_data(args.data, environ, home)
    lock_path = home / LOCK_FILE
    with files.file_lock(lock_path, constants.METRICS_LOCK_WAIT_SECONDS, constants.METRICS_LOCK_STALE_SECONDS) as held:
        if not held:
            if not args.quiet:
                note(lines, 'out', f'backfill: skipped, another run holds {lock_path}')
            return 0
        try:
            before = load_status(home)
            names = before['uncommitted']
            applied_ids = list(before['applied'])
            since = before['since'] or args.now.astimezone(timezone.utc).isoformat(timespec='seconds')
            if not before['since']:   # kept by a failure later in the run too (D-1)
                store_status(home, {**before, 'since': since}, lines)
            leftover = commit_leftover(home, names)
            leftover_failed = leftover.startswith('commit: failed')
            stored = load_stamps(data, home)
            stamps = {path: stamp_of(path) for path in transcript_paths(projects)}
            changed = {path for path, stamp in stamps.items()
                       if not unchanged(stored.get(transcript_key(projects, path)), stamp)}
            per, scanned = {}, {}
            for path in changed:
                scanned_transcript(scanned, path, since)
                os.utime(lock_path)   # a long run keeps its lock past the stale age (D-12)
            rows, _, _ = rebuilt_rows(projects, records.load_work_units(home), changed, per, scanned, since)
            for row in rows:
                records.append_work_unit(home, row)
            line = (observe.commit_home(home, [home / WORK_UNITS_FILE],
                                        f'chore({COMMIT_SCOPE}): backfill {len(rows)} work units') if rows else None)
            failures = []
            if not rows and leftover_failed:   # a commit of the rows commits the leftover work units too
                line = leftover
            if line and line.startswith('commit: failed'):
                note(lines, 'err', line)
                failures.append(line)
                line = None
            pending = list(names) if leftover_failed else []
            applied_now, _ = rebuilt_batches(projects, home, args.today, failures, only=changed, per=per,
                                             scanned=scanned, uncommitted_paths=pending, applied_ids=applied_ids,
                                             since=since, lines=lines, data=data)
            rebuilt_tallies(projects, home, data, args.today, changed, per, scanned, failures, pending, since, lines)
            transcripts = {}
            for path, stamp in stamps.items():
                key = transcript_key(projects, path)
                entry = (per.get(key, {'rebuilt': 0, 'failed': [], 'calls': []})   # a transcript deleted since the stamps
                         if path in changed else stored[key])
                transcripts[key] = {**(stamp or {}), 'rebuilt': entry['rebuilt'],
                                    'failed': sorted({item for item in entry['failed'] if isinstance(item, str)}),
                                    'calls': sorted({item for item in entry['calls'] if isinstance(item, str)})}
            failed = sorted({item for entry in transcripts.values() for item in entry['failed']})
            reason = commit_failure_reason(failures[0]) if failures else ''
            current = load_status(home)
            store_status(home, {'rebuilt': total_rebuilt(transcripts),
                                'failed': failed,
                                'seen': [item for item in failed if item in current['seen']],
                                'failure': reason,
                                'uncommitted': sorted(set(pending)),
                                'applied': sorted(set(applied_ids)),
                                'since': since,
                                'unshown': current['unshown'] + len(rows) + applied_now}, lines)
            store_stamps(data, home, transcripts)
        except (RecordError, OSError) as error:
            keep_failure(home, error, lines)
            raise
    if not args.quiet:
        note(lines, 'out', f'backfill: {len(rows)} work units rebuilt')
        if line:
            note(lines, 'out', line)
    return 0


# ---------- the repair of rows stored under a random session id (ADR-0081) ----------

BOM = '\ufeff'   # a byte order mark that leads a work-units file is kept in front of its first line


def called_session_ids(path):
    """Each value of a `--session` option of an `anomaly` call in a Bash command of the transcript `path`."""
    for entry in metrics.iter_entries(path):
        if entry.get('type') != 'assistant':
            continue
        for block in metrics.content_blocks(entry.get('message')):
            tool_input = block.get('input')
            if block.get('type') == 'tool_use' and block.get('name') == 'Bash' and isinstance(tool_input, dict):
                for _, options in cli_calls(tool_input.get('command')):
                    yield from (value for value in options.repeated.get('session', []) if isinstance(value, str))


def transcript_sessions(projects):
    """(known, holders) of the transcripts under `projects`: `known` is the set of their sessions (a session is its
    main transcript file's stem); `holders` maps each id that a `--session` option names to the set of sessions
    whose transcripts hold such a call, a subagent transcript counting for its parent session."""
    known, holders = set(), {}
    for _, main, subs in metrics.list_sessions(projects):
        known.add(main.stem)
        for path in (main, *subs):
            for session in called_session_ids(path):
                holders.setdefault(session, set()).add(main.stem)
    return known, holders


def work_units_text(home):
    """The text of the work-units file of `home` (a leading byte order mark kept); '' when there is no file."""
    path = records.work_units_path(home)
    return files.read_input(path, keep_bom=True) if path.exists() else ''


def repair_plan(sessions, home):
    """(text, pieces, moves, unknown) of the work-units file of `home`: its text, the text split at each LF, the
    mappable rows as {index in pieces: the session to move the row to}, and the number of rows under an unknown
    session id (the session of no transcript). `sessions` is transcript_sessions' answer. A row is mappable when the
    transcripts of exactly one session hold an `anomaly` call with `--session <its id>`."""
    known, holders = sessions
    text = work_units_text(home)
    pieces, moves, unknown = text.split('\n'), {}, 0
    for index, piece in enumerate(pieces):
        try:
            row = json.loads(piece.removeprefix(BOM))
        except ValueError:
            continue
        session = row.get('session') if isinstance(row, dict) else None
        if isinstance(session, str) and session not in known:
            unknown += 1
            if len(holders.get(session, ())) == 1:
                target = next(iter(holders[session]))
                if not privacy.is_identifier(target):
                    continue   # a transcript file stem that is no valid session id cannot be mapped to
                moves[index] = target
    return text, pieces, moves, unknown


def repair_backup_path(home, now):
    """The backup copy of the work-units file, next to it, named with the date and time `now` of the run."""
    return Path(home) / f'{WORK_UNITS_FILE}.{now:%Y%m%d-%H%M%S}.bak'


def write_repair(home, sessions, plan, now, lines):
    """Write the backup copy of the work-units file, then the file with the `session` of each mappable row set (every
    other line byte for byte), then commit it in one commit; a commit failure goes to `lines` as an `err` line.
    `plan` is repair_plan's answer. `worklog add` does not take the lock, so the file is read again after the backup
    is written and the plan is made again when its text changed: the backup then holds the text that is replaced, and
    when no row is left to move the backup is removed and nothing else is written. The file is read once more right
    before the write: when its text differs from the text the rows are set in, the backup is removed, nothing is
    written and a RecordError says so: a row appended before that last read is never lost, but one appended between
    it and the rename of files.write_text still is. Returns (backup path, number of rows
    moved); (None, 0) when nothing was written."""
    text, pieces, moves, _ = plan
    backup = repair_backup_path(home, now)
    files.write_text(backup, text)
    if work_units_text(home) != text:
        text, pieces, moves, _ = repair_plan(sessions, home)
        if not moves:
            backup.unlink()
            return None, 0
        files.write_text(backup, text)
    for index, session in moves.items():
        bom = BOM if pieces[index].startswith(BOM) else ''
        pieces[index] = bom + files.dump({**json.loads(pieces[index].removeprefix(BOM)), 'session': session})
    if work_units_text(home) != text:
        backup.unlink()
        raise RecordError('backfill: work-units.jsonl changed while the repair ran; nothing was written, run it again')
    files.write_text(records.work_units_path(home), '\n'.join(pieces))
    line = observe.commit_home(home, [records.work_units_path(home)], f'chore({COMMIT_SCOPE}): repair work-unit sessions')
    if line.startswith('commit: failed'):
        note(lines, 'err', line)
    return backup, len(moves)


def run_repair(args, environ, lines):
    """`backfill --repair-sessions`: the dry run line, or with `--write` the repair and its line."""
    home = paths.resolve_home(args.home, environ)
    projects = paths.resolve_projects(args.projects, environ)
    if not projects.is_dir():
        raise paths.PathError(f'transcript folder not found: {projects}')
    sessions = transcript_sessions(projects)   # the slow scan comes before the work-units file is read
    if not args.write:
        _, _, moves, unknown = repair_plan(sessions, home)
        if not moves:
            note(lines, 'out', 'repair: nothing to repair')
        else:
            note(lines, 'out', f'repair: {unknown} work-unit rows under unknown session ids; {len(moves)} can be '
                               f'mapped, {unknown - len(moves)} cannot be mapped (dry run, nothing written)')
        return 0
    lock_path = home / LOCK_FILE
    with files.file_lock(lock_path, constants.METRICS_LOCK_WAIT_SECONDS, constants.METRICS_LOCK_STALE_SECONDS) as held:
        if not held:
            note(lines, 'out', f'backfill: skipped, another run holds {lock_path}')
            return 0
        plan = repair_plan(sessions, home)   # the lock keeps a backfill run from appending rows meanwhile
        if not plan[2]:
            note(lines, 'out', 'repair: nothing to repair')
            return 0
        backup, moved = write_repair(home, sessions, plan, args.now, lines)
    if not moved:
        note(lines, 'out', 'repair: nothing to repair')
        return 0
    note(lines, 'out', f'repair: {moved} work-unit rows moved to their session '
                       f'(delete the backup once the repair looks right); backup: {backup}')
    return 0
