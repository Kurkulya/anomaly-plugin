"""backfill: rebuild the `work-units.jsonl` rows that a sandboxed `worklog add`, `build close` or
`review close` could not write, and the batches of a sandboxed `observe apply`, from the session transcripts
(ADR-0061).

A denied call is a tool result with `is_error: true`, a line `anomaly: [Errno N]` with N in
denied.DENIED_ERRNOS and no `work unit:` line. It reads each session's main transcript and every
`<session>/subagents/agent-*.jsonl` (the readers of metrics.py) and appends one row per denied call:

  feature, ticket, mode  from the call's arguments; stage `build` or `review` for a bundle
  session                from `--session`, else the `sessionId` of the call's entry
  date, ended            from the call entry's timestamp, in local time (what `worklog add` writes)
  call                   the tool_use id; a later run skips every id already in home

No `started` and no `doc_bytes`. Each denied bundle call is its own row; bare `worklog add` calls collapse
on feature + stage + ticket + session, also against the rows already in home (conduct retries the add).
A run holds `backfill.lock` in home, as `measure` holds `metrics.lock`, and commits the work-units file it wrote in one commit.

A denied `observe apply` is rebuilt from the `content` of the last Write before it to its `--file` path:
observe.parse_batch and observe.apply_batch take it (each batch makes its own commit; a sighting already
recorded for its session is skipped). A refused batch, or one with no earlier Write, writes nothing and counts
as not rebuilt (D-11).
"""
import json
import ntpath
import posixpath
import re
import shlex
import sys
from datetime import datetime

from . import constants, denied, files, metrics, observe, paths, privacy, records
from .constants import COMMIT_SCOPE, TICKET_TIME_FORMAT, WORK_UNITS_FILE
from .files import RecordError

LOCK_FILE = 'backfill.lock'
CLI_NAMES = ('anomaly', 'anomaly.py')   # `anomaly <cmd>` and `python "<root>/scripts/anomaly.py" <cmd>` (D-24)
BUNDLE_STAGES = {('build', 'close'): 'build', ('review', 'close'): 'review'}
DENIED_LINE = re.compile(r'^anomaly: \[Errno (\d+)\]', re.M)
OPERATOR_CHARS = set(';&|()<>')   # shlex's default punctuation_chars: a word made of these ends a simple command
KEY_FIELDS = ('feature', 'stage', 'ticket', 'session')


def register(commands, common):
    command = commands.add_parser('backfill', parents=[common],
                                  help='rebuild work-unit rows and observe batches that a sandboxed call could '
                                       'not write, from the session transcripts')
    command.add_argument('--projects', help='transcript root (default: env ANOMALY_PROJECTS, '
                                            f'then {paths.DEFAULT_PROJECTS})')
    command.add_argument('--quiet', action='store_true',
                         help='print nothing on success; errors still go to stderr')
    command.set_defaults(handler=run_backfill)


# ---------- matching a call ----------

def command_words(command):
    """The words of a shell command, one list per simple command (split at ; & | and the like); [] when the
    text does not parse."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        words = list(lexer)
    except ValueError:
        return []
    segments, current = [], []
    for word in words:
        if set(word) <= OPERATOR_CHARS:
            segments.append(current)
            current = []
        else:
            current.append(word)
    return segments + [current]


def options_of(words):
    """The `--name value` and `--name=value` options among `words` (a flag has the value True)."""
    found, index = {}, 0
    while index < len(words):
        word = words[index]
        index += 1
        if not word.startswith('--'):
            continue
        name, equals, value = word[2:].partition('=')
        if not equals and index < len(words) and not words[index].startswith('--'):
            value, index = words[index], index + 1
        found[name] = value if (equals or value) else True
    return found


def cli_calls(command):
    """((command, subcommand), options) of each CLI call in the shell command `command`, in both forms (D-24)."""
    for words in command_words(command) if isinstance(command, str) else []:
        for index, word in enumerate(words):
            if word.rsplit('/', 1)[-1] in CLI_NAMES and index + 2 < len(words):
                yield (words[index + 1], words[index + 2]), options_of(words[index + 3:])


def match_call(command):
    """(stage, options, bundle) of the first `worklog add`, `build close` or `review close` in the shell
    command `command`, or None. `bundle` is True for `build close` and `review close`."""
    for pair, rest in cli_calls(command):
        if pair == ('worklog', 'add'):
            return rest.get('stage'), rest, False
        if pair in BUNDLE_STAGES:
            return BUNDLE_STAGES[pair], rest, True
    return None


def match_apply(command):
    """The `--file` path of the first `observe apply` in the shell command `command`, or None."""
    for pair, rest in cli_calls(command):
        if pair == ('observe', 'apply'):
            return text_option(rest, 'file')
    return None


def is_denied_result(text):
    """True when a failed call's result text has a line `anomaly: [Errno N]` of a denied write (N in
    denied.DENIED_ERRNOS) and no `work unit:` line."""
    if any(line.startswith('work unit:') for line in text.splitlines()):
        return False
    return any(denied.is_denied(OSError(int(number), '')) for number in DENIED_LINE.findall(text))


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


def build_row(call_id, stage, options, entry):
    """The row of one denied call, or None when its arguments do not make a valid one."""
    times = local_times(entry.get('timestamp'))
    feature = text_option(options, 'feature')
    session = text_option(options, 'session') or entry.get('sessionId')
    if times is None or not all(privacy.is_identifier(value) for value in (feature, stage, session)):
        return None
    try:
        return records.work_unit_record(feature, stage, session, times[0], ended=times[1],
                                        ticket=text_option(options, 'ticket'),
                                        mode=text_option(options, 'mode'), call=call_id)
    except RecordError:
        return None


def denied_events(path):
    """(call id, command, call entry, writes) of each denied Bash call in the transcript `path`, in file order,
    each id once. `writes` maps each path of a Write so far to its last `content`; use it before the next step."""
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
                        writes[tool_input.get('file_path')] = tool_input['content']
            elif entry.get('type') == 'user':
                for block in blocks:
                    call_id = block.get('tool_use_id')
                    if (block.get('type') != 'tool_result' or not block.get('is_error') or call_id in seen
                            or call_id not in pending or not is_denied_result(metrics.result_text(block))):
                        continue
                    seen.add(call_id)
                    yield call_id, *pending[call_id], writes
    except OSError:
        return


def denied_calls(path):
    """(call id, row, bundle) of each denied call in the transcript `path`, in file order, each id once."""
    for call_id, command, call_entry, _ in denied_events(path):
        matched = match_call(command)
        row = build_row(call_id, *matched[:2], call_entry) if matched else None
        if row:
            yield call_id, row, matched[2]


def denied_batches(path):
    """The batch text of each denied `observe apply` in the transcript `path`: the `content` of the last Write
    to the call's `--file` path before it (a relative path is taken from the call entry's `cwd`), or None when
    there is none (D-11)."""
    for _, command, call_entry, writes in denied_events(path):
        file_path = match_apply(command)
        if file_path:
            cwd = call_entry.get('cwd')
            if not (posixpath.isabs(file_path) or ntpath.isabs(file_path)) and isinstance(cwd, str):
                flavor = ntpath if ntpath.splitdrive(cwd)[0] or '\\' in cwd else posixpath
                file_path = flavor.normpath(flavor.join(cwd, file_path))
            yield writes.get(file_path)


# ---------- the command ----------

def key_of(row):
    return tuple(row.get(name) for name in KEY_FIELDS)


def rebuilt_rows(projects, home_rows):
    """The rows to add, from every transcript under `projects`: none whose call id is in `home_rows`, and a
    bare `worklog add` row only when no row of home (or of this run) has its feature, stage, ticket and session."""
    known_ids = {row.get('call') for row in home_rows}
    known_keys = {key_of(row) for row in home_rows}
    found = []
    for _, main, subs in metrics.list_sessions(projects):
        for path in (main, *subs):
            for call_id, row, bundle in denied_calls(path):
                if call_id in known_ids or (not bundle and key_of(row) in known_keys):
                    continue
                known_ids.add(call_id)
                known_keys.add(key_of(row))
                found.append(row)
    return found


def rebuilt_batches(projects, home, today):
    """Apply each denied `observe apply` batch of every transcript under `projects` through observe.parse_batch
    and observe.apply_batch (each makes its own commit); a sighting already recorded for its session is skipped
    there. Returns (batches applied, batches not rebuilt: refused, not JSON, or with no earlier Write)."""
    applied = not_rebuilt = 0
    for _, main, subs in metrics.list_sessions(projects):
        for path in (main, *subs):
            for text in denied_batches(path):
                try:
                    if text is None:
                        raise RecordError('no earlier Write to the batch file')
                    lines = observe.apply_batch(home, observe.parse_batch(json.loads(text), today), today)
                    applied += 1
                    for line in lines:
                        if line.startswith('commit: failed'):
                            print(line, file=sys.stderr)
                except (RecordError, ValueError):
                    not_rebuilt += 1
    return applied, not_rebuilt


def run_backfill(args, environ):
    home = paths.resolve_home(args.home, environ)
    projects = paths.resolve_projects(args.projects, environ)
    if not projects.is_dir():
        raise paths.PathError(f'transcript folder not found: {projects}')
    lock_path = home / LOCK_FILE
    with files.file_lock(lock_path, constants.METRICS_LOCK_WAIT_SECONDS, constants.METRICS_LOCK_STALE_SECONDS) as held:
        if not held:
            if not args.quiet:
                print(f'backfill: skipped, another run holds {lock_path}')
            return 0
        rows = rebuilt_rows(projects, records.load_work_units(home))
        for row in rows:
            records.append_work_unit(home, row)
        line = (observe.commit_home(home, [home / WORK_UNITS_FILE],
                                    f'chore({COMMIT_SCOPE}): backfill {len(rows)} work units') if rows else None)
        batches, not_rebuilt = rebuilt_batches(projects, home, args.today)
    if line and line.startswith('commit: failed'):
        print(line, file=sys.stderr)
        line = None
    if not args.quiet:
        print(f'backfill: {len(rows)} work units rebuilt')
        if line:
            print(line)
    return 0
