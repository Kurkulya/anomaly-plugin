"""The weekly nudge: one line for the user, in the first session of an ISO week, when something needs them.
At every start, before that line, it adds the backfill line from the status in home (backfill.nudge_text),
joined by one space in the one message; a status that cannot be read adds nothing. Between the two, on a host with
hooks, it adds the upgrade notice (upgrade.claim_version, upgrade.notice_line) on the first start of a new version;
its marker LAST_SEEN_VERSION_FILE sits in the data folder beside the week marker, a separate line from the weekly one.

The plugin's SessionStart hook (hooks/hooks.json, startup|resume|clear|compact) runs `anomaly nudge`. It says
something when an open or reopened problem has a score of NUDGE_MIN_SCORE or more, an
experiment is due (trends.experiment_due, the same rule as the digest), or the open and reopened
problems are over BACKLOG_LIMIT (the line then starts with the excess), and otherwise prints
nothing. No model is involved. The question is asked of a digest Context, so the anomalies, the
metrics rows and the session kinds are read only when the week is new.

The week is marked in NUDGE_MARKER_FILE under the data folder (never in home) the first time the
command runs in that ISO week, whether or not it had anything to say, so the question is asked
once a week. A marker that cannot be read counts as not set. The week is marked before the
anomalies are read, so a file that cannot be read is reported once a week, not at every startup.

After the weekly line it adds the `bench stale` lines (stale_lines): one per agent of the plugin folder whose
file or models role value differs from its last row in home's bench history. They show outside the score gate, once
per ISO week, and claim their own week marker BENCH_STALE_MARKER_FILE only when a line prints (never the week marker).

Output: a single JSON object combining `{"systemMessage": "<line>"}` (shown to the user when
the backfill line or a weekly nudge is set) and/or `{"hookSpecificOutput": ...}` (on Claude, injecting the session id
from hook stdin JSON and the plugin read rule via `additionalContext` without adding plain stdout to the model's context).
"""
import hashlib
import json
import sys

from . import bench_run, digest, files, hosts, paths, ports, profile, records, trends, upgrade
from .hosts.claude import backfill, session_name
from .constants import (BACKLOG_LIMIT, BENCH_RUNS_FILE, BENCH_STALE_MARKER_FILE, LAST_SEEN_VERSION_FILE, NUDGE_MARKER_FILE,
                        NUDGE_MIN_SCORE)
from .files import RecordError, write_lines
from .flags import backlog_size, plural


def iso_week(day):
    year, week, _ = day.isocalendar()
    return f'{year}-W{week:02d}'


def week_marked(today, marker):
    """True when `marker` already holds the ISO week of `today`."""
    try:
        return marker.read_text(encoding='utf-8').strip() == iso_week(today)
    except (OSError, ValueError):
        return False


def claim_week(today, marker):
    """True the first time it is called in an ISO week, and marks the week in `marker` (see the
    module doc); False when the week is already marked."""
    if week_marked(today, marker):
        return False
    write_lines(marker, [iso_week(today)])
    return True


def summary_line(context):
    """The line for the context's anomalies, or None when nothing needs the user. A due batch experiment counts
    once (records.one_per_batch)."""
    hot = [a for a in records.ranked(context.anomalies) if a.kind == 'problem' and a.score >= NUDGE_MIN_SCORE]
    due = records.one_per_batch(a for a, _ in trends.due_experiments(context))
    problems, over = backlog_size(context.anomalies)
    parts = [f'{problems} open problems, {over} over the limit of {BACKLOG_LIMIT}'] if over else []
    if hot:
        parts.append(f'{plural(len(hot), "open problem")} with score >= {NUDGE_MIN_SCORE} '
                     f'(top: {hot[0].signature} ({hot[0].score}))')
    if due:
        parts.append(f'{plural(len(due), "experiment")} due')
    return f'anomaly: {"; ".join(parts)}. Say "calibrate" to review.' if parts else None


def nudge_line(context, marker):
    """The line to show, or None. Marks the week in `marker` as a side effect (see the module doc)."""
    return summary_line(context) if claim_week(context.today, marker) else None


def stale_lines(home, plugin_root, host):
    """One `bench stale` line per agent of the plugin folder, sorted by agent name, whose file hash or models role
    value differs from its last row of `host` in home's bench history (bench_run.last_rows; a row of another host does
    not count); an agent with no row or no file in the plugin folder has none. The models value is the home profile's
    alone, with no repo override layer. A history that cannot be read gives no line; a bad models value compares as
    its host default."""
    try:
        last = bench_run.last_rows([row for row in files.load_lines(home / BENCH_RUNS_FILE) if row.get('host') == host])
        models = {}
        lines = []
        for agent, row in sorted(last.items()):
            try:
                sha = hashlib.sha256((plugin_root / 'agents' / f'{agent}.md').read_bytes()).hexdigest()
            except OSError:
                continue
            if not models:
                models = ports.profile_models(home, host)
            reasons = []
            if sha != row['agent_sha']:
                reasons.append('agent file')
            if bench_run.model_words(None, models, agent) != (row.get('model'), row.get('effort')):
                reasons.append('model')
            if reasons:
                lines.append(f'bench stale: {agent} ({" and ".join(reasons)} changed) since {row["call"][:10]}; '
                             'run anomaly bench run')
        return lines
    except (RecordError, OSError):
        return []


def bench_stale_line(context, home, host, marker):
    """The `bench stale` lines joined by one space, or None. Outside the score gate; marks its own week in `marker`
    only when it has a line to show; with the week already marked it reads nothing."""
    if week_marked(context.today, marker):
        return None
    lines = stale_lines(home, context.plugin_root, host)
    return ' '.join(lines) if lines and claim_week(context.today, marker) else None


# ---------- the nudge subcommand ----------

def register(commands, common):
    command = commands.add_parser('nudge', parents=[common, digest.folder_options()],
                                  help='print the backfill line, the upgrade notice, the once-a-week reminder and the `bench stale` lines as a user-only message (for the hook)')
    command.set_defaults(handler=run_nudge)
    title = commands.add_parser('session-name', parents=[common],
                                help='the UserPromptSubmit hook: print the session title the transcript wants '
                                     '(reads the hook JSON on stdin)')
    title.set_defaults(handler=run_session_name)
    note = commands.add_parser('subagent-note', parents=[common],
                               help='the SubagentStart hook: print the plugin read rule as context for the subagent')
    note.set_defaults(handler=run_subagent_note)


def _read_stdin(stream):
    """Read optional hook JSON from `stream` without blocking on TTYs or open idle pipes."""
    try:
        if stream is None or stream.isatty():
            return ''
        try:
            fd = stream.fileno()
        except (AttributeError, OSError, ValueError):
            return stream.read()
        if sys.platform == 'win32':
            import ctypes
            from ctypes import wintypes
            import msvcrt
            kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
            get_file_type = kernel32.GetFileType
            get_file_type.argtypes = [wintypes.HANDLE]
            get_file_type.restype = wintypes.DWORD
            peek_named_pipe = kernel32.PeekNamedPipe
            peek_named_pipe.argtypes = [
                wintypes.HANDLE,
                wintypes.LPVOID,
                wintypes.DWORD,
                ctypes.POINTER(wintypes.DWORD),
                ctypes.POINTER(wintypes.DWORD),
                ctypes.POINTER(wintypes.DWORD),
            ]
            peek_named_pipe.restype = wintypes.BOOL
            handle = wintypes.HANDLE(msvcrt.get_osfhandle(fd))
            if get_file_type(handle) == 3:
                avail = wintypes.DWORD()
                if peek_named_pipe(handle, None, 0, None, ctypes.byref(avail), None) and avail.value == 0:
                    return ''
        else:
            import select
            ready, _, _ = select.select([fd], [], [], 0)
            if not ready:
                return ''
        return stream.read()
    except Exception:
        return ''


def run_session_name(args, environ):
    """The `session-name` hook command: print the hook JSON of the Claude session-name rule (D-32), else nothing."""
    try:
        output = session_name.hook_output(sys.stdin.read())
    except Exception:   # a hook never blocks a prompt (D-32)
        return 0
    if output:
        print(json.dumps(output))
    return 0


def run_subagent_note(args, environ):
    """The `subagent-note` hook command: print the host's SubagentStart hook JSON, else nothing."""
    host = hosts.get_host(paths.resolve_host(args.host, environ))
    output = host.hooks.subagent_note() if host.hooks is not None else None
    if output:
        print(json.dumps(output))
    return 0


def run_nudge(args, environ):
    home, home_source = paths.home_with_source(args.home, environ)
    data = paths.resolve_data(args.data, environ, home)
    context = digest.context_from_args(args, environ, data=data)
    weekly = nudge_line(context, data / NUDGE_MARKER_FILE)
    stdin_text = _read_stdin(sys.stdin)
    host_name = paths.resolve_host(args.host, environ, profile.default_host(context.profile))
    host = hosts.get_host(host_name)
    failed_line = None
    if host.hooks is None or host.hooks.keeps_backfill_line(stdin_text):   # ADR-0073
        try:
            status = backfill.load_status(home)
            failed_line = backfill.nudge_text(status)
        except OSError:
            failed_line = None
        if failed_line:
            try:
                backfill.mark_shown(home, status)
            except OSError:   # the line shows again at the next start
                pass
    notice = None
    home_exported = host.hooks is not None and host.hooks.session_env(environ)   # read by the upgrade notice (ADR-0071, D-23)
    if host.hooks is not None:
        last_seen = upgrade.claim_version(data / LAST_SEEN_VERSION_FILE, context.profile.exists)
        if last_seen is not None:
            problems = upgrade.problem_count(upgrade.doctor_lines(args.home, args.host, environ))
            hook_only = host.hooks.hook_only_findings(environ, home, home_source, home_exported, data)
            notice = upgrade.notice_line(last_seen, problems, hook_only)
    stale = bench_stale_line(context, home, host_name, data / BENCH_STALE_MARKER_FILE)
    line = ' '.join(filter(None, (failed_line, notice, weekly, stale)))
    if host.hooks is not None:
        payload = host.hooks.session_start(line, stdin_text)
        if payload:
            print(json.dumps(payload))
    elif line:
        print(json.dumps({'systemMessage': line}))
    return 0
