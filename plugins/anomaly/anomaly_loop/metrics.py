"""Session metrics scanner and shared metrics row helpers.

Dispatches transcript scanning to the active host's plug-3 `TranscriptImporter`
(`hosts.get_host(...).transcript`) and upserts validated rows into `<home>/metrics.jsonl`
keyed by `(host, session_id)`. Legacy rows without `host` read as `'claude'`.
Hosts without a transcript importer (such as `antigravity` or `generic`) no-op cleanly.

Core fields required on every row in `metrics.jsonl`: `host`, `session_id`, `first_ts`,
`last_ts`, `wall_min`, and `active_min`. Malformed rows missing any core field are dropped
on scan.

Backward-compatible Claude transcript helpers (`summarize_session`, `list_sessions`,
`normalize_shape`, `redact`, `MAX_TRIGRAMS`, etc.) are re-exported from
`anomaly_loop.hosts.claude.transcript`.
"""
import contextlib
from collections import Counter
from datetime import datetime, timedelta, timezone

from . import constants, denied, hosts, paths, profile
from .constants import METRICS_FILE, METRICS_LOCK_FILE, PROMPT_CACHE_DAYS, PROMPT_CACHE_FILE, STATE_FILE
from .files import dump, file_lock, load_lines, write_lines
from .hosts.claude.transcript import (
    BEARER,
    COMMAND_NAME,
    CREDENTIAL,
    EMAIL,
    HEX_ID,
    INTERRUPT_PREFIX,
    LONG_RUN,
    MAX_BRANCHES,
    MAX_SHAPES,
    MAX_TRIGRAMS,
    NOT_PROMPT_PREFIXES,
    NUMBER,
    PROMPT_CHARS,
    PROMPT_SOURCE_CHARS,
    SECRET_KEYWORD,
    SPLIT_FIELDS,
    SUBSTITUTED_VALUE,
    URL_QUERY,
    USAGE_FIELDS,
    WEIGHTS,
    WORDY_RUN,
    Accumulator,
    active_seconds,
    add_bucket,
    bucket_for,
    build_row,
    call_dollars,
    content_blocks,
    file_stamp,
    human_prompt_text,
    iter_entries,
    list_sessions,
    load_json,
    long_prompt,
    meta_path,
    model_factor,
    new_bucket,
    normalize_atom,
    normalize_path,
    normalize_shape,
    normalize_word,
    ranked,
    read_call,
    read_results,
    read_tool_uses,
    read_user,
    redact,
    result_text,
    scan_file,
    scrub_runs,
    session_stamp,
    span_seconds,
    subagent_files,
    subagent_summary,
    summarize_session,
    weighted,
    with_weighted,
)
from .records import number

CORE_FIELDS = ('host', 'session_id', 'first_ts', 'last_ts', 'wall_min', 'active_min')
CORE_TEXT_FIELDS = ('session_id', 'first_ts', 'last_ts')
CORE_NUMBER_FIELDS = ('wall_min', 'active_min')


# ---------- row validation and host normalization ----------

def parse_ts(value):
    """Parse an ISO timestamp string into UTC epoch seconds, or None when invalid."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def row_host(row):
    """Return the normalized lowercase host name of a metrics row: legacy rows without `host`
    read as 'claude'; rows with a blank or non-string explicit `host` return None."""
    if not isinstance(row, dict):
        return None
    if 'host' not in row:
        return paths.DEFAULT_HOST
    host = row.get('host')
    return host.strip().lower() if isinstance(host, str) and host.strip() else None


def all_host_rows(home):
    """The metrics rows of `home`, of every host, without those that name no host (row_host)."""
    return [row for row in load_lines(home / METRICS_FILE) if row_host(row) is not None]


def normalize_row(row):
    """Validate the 6 core fields of `row` and return a row with `host` populated (legacy -> 'claude'),
    or None if any core field is missing or malformed."""
    host = row_host(row)
    if host is None:
        return None
    for field in CORE_TEXT_FIELDS:
        value = row.get(field)
        if not isinstance(value, str) or not value.strip():
            return None
    for field in CORE_NUMBER_FIELDS:
        value = number(row.get(field))
        if value is None or value < 0:
            return None
    return row if row.get('host') == host else {**row, 'host': host}


# ---------- incremental scan ----------

def prune_prompts(prompts, replaced, now):
    cutoff = (now - timedelta(days=PROMPT_CACHE_DAYS)).timestamp()
    kept = [p for p in prompts if p.get('session_id') not in replaced]
    return [p for p in kept if (parse_ts(p.get('ts')) or 0) >= cutoff]


def scan(projects, out_path, state_path, cache_path, *, now, ticket_key, full=False, host=None,
         prompt_excerpts=None):
    host_obj = hosts.get_host(host or paths.DEFAULT_HOST)
    importer = host_obj.transcript
    rows = {}
    for loaded_row in load_lines(out_path):
        normalized = normalize_row(loaded_row)
        if normalized is not None:
            rows[(normalized['host'], normalized['session_id'])] = normalized
    if importer is None:
        return {'processed': 0, 'skipped': 0, 'rows': len(rows), 'unreadable': []}
    old_state = {} if full else load_json(state_path, {})
    if not isinstance(old_state, dict):
        old_state = {}
    new_state, replaced, new_prompts, unreadable = {}, set(), [], []
    processed = skipped = 0
    for project_dir, main, subs in importer.list_sessions(projects):
        session_id = main.stem
        try:
            stamp = importer.session_stamp(main, subs)
        except OSError:
            continue
        previous = old_state.get(str(main))
        if (isinstance(previous, dict) and previous.get('files') == stamp
                and (not previous.get('row') or (host_obj.name, session_id) in rows)):
            new_state[str(main)] = previous
            skipped += 1
            continue
        try:
            row, prompts = importer.summarize(session_id, project_dir, main, subs, ticket_key, prompt_excerpts)
            for record in (row, *prompts):
                dump(record).encode('utf-8')   # raises here for a lone surrogate, not at the write of all sessions
        except OSError:
            raise
        except Exception as error:   # broad on purpose: a broken value in one transcript must not stop the others
            unreadable.append((session_id, type(error).__name__))
            continue
        if row:
            normalized = normalize_row({**row, 'host': row.get('host') or host_obj.name})
            if normalized is not None:
                rows[(normalized['host'], normalized['session_id'])] = normalized
        replaced.add(session_id)
        new_prompts += prompts
        new_state[str(main)] = {'files': stamp, 'row': row is not None}
        processed += 1
    ordered = sort_rows(rows.values())
    write_lines(out_path, [dump(r) for r in ordered])
    cache = (prune_prompts(load_lines(cache_path), replaced, now) + prune_prompts(new_prompts, set(), now)
             if prompt_excerpts == 'on' else [])
    write_lines(cache_path, [dump(p) for p in cache])
    write_lines(state_path, [dump(new_state)])
    return {'processed': processed, 'skipped': skipped, 'rows': len(ordered), 'unreadable': unreadable}


def sort_rows(rows):
    """Metrics rows in file order: oldest first_ts first, rows without one last."""
    return sorted(rows, key=lambda r: (r.get('first_ts') is None, r.get('first_ts') or '',
                                       r.get('host') or '', r.get('session_id') or ''))


def sum_subagent_seconds(rows, key):
    """The seconds of `subagents.<key>` (`seconds_by_type` or `seconds_by_model`) added up per name over the
    rows that carry it; a value that is not a number is left out."""
    total = Counter()
    for r in rows:
        subagents = r.get('subagents')
        seconds_by = subagents.get(key) if isinstance(subagents, dict) else None
        if isinstance(seconds_by, dict):
            total.update({name: seconds for name, seconds in seconds_by.items() if number(seconds) is not None})
    return dict(total)


def summarize_rows(rows):
    """Row count, first and last timestamp, total weighted tokens and subagent seconds by agent
    type and by model (each summed over the rows that carry `subagents.seconds_by_type` or
    `subagents.seconds_by_model`), and the entries and spawns measure could not read
    (`skipped_entries`, `skipped_spawns`; a row without the field adds 0) of the metrics rows."""
    starts = [r['first_ts'] for r in rows if r.get('first_ts')]
    ends = [r['last_ts'] for r in rows if r.get('last_ts')]
    return {'rows': len(rows), 'first_ts': min(starts) if starts else None,
            'last_ts': max(ends) if ends else None,
            'weighted': round(sum(number(r.get('weighted')) or 0 for r in rows), 2),
            'seconds_by_type': sum_subagent_seconds(rows, 'seconds_by_type'),
            'seconds_by_model': sum_subagent_seconds(rows, 'seconds_by_model'),
            'skipped_entries': sum(number(r.get('skipped_entries')) or 0 for r in rows),
            'skipped_spawns': sum(number(r.get('skipped_spawns')) or 0 for r in rows)}


def skills_used_each(row):
    """The name forms of each skill a session used, one frozenset per name of `skills_invoked`
    and `slash_commands` in row order, by the rule of skills_used (that set is their union). For
    telling one skill from another the session ran beside it, e.g. a switch-over's fall-back."""
    found = []
    for field in ('skills_invoked', 'slash_commands'):
        raw = row.get(field)
        if isinstance(raw, dict):
            names = [k for k, v in raw.items() if v is not None]
        elif isinstance(raw, (list, tuple, set, frozenset)):
            names = raw
        else:
            names = ()
        for name in names:
            text = name.strip().lstrip('/').strip() if isinstance(name, str) else ''
            if text:
                found.append(frozenset((text, text.rpartition(':')[2])) - {''})
    return found


def skills_used(row):
    """The skills a session used, as one set of names: `skills_invoked` plus `slash_commands`.

    A name is written without its leading `/`, so `/name` and `name` are the same skill. A
    plugin-qualified `plugin:name` is in the set as written and also as the bare `name`, so a
    bare name (a profile build_skills entry) matches the skill from any plugin, while a
    qualified name matches only that plugin's skill. Rows without the fields give an empty set.

    For membership checks only ("was this skill used"): the set holds both name forms and the
    built-in commands too, so it must not be counted or ranked. Rank skills by the row's
    `tokens_by_skill`."""
    return frozenset().union(*skills_used_each(row))


# ---------- the measure subcommand ----------

def register(commands, common):
    measure = commands.add_parser('measure', parents=[common],
                                  help='scan transcripts into per-session metrics under home')
    measure.add_argument('--full', action='store_true', help='re-read every session, not only changed ones')
    measure.add_argument('--projects', help='transcript root (default: env ANOMALY_PROJECTS, '
                                            f'then $CLAUDE_CONFIG_DIR/projects, then {paths.DEFAULT_PROJECTS})')
    measure.add_argument('--quiet', action='store_true',
                         help='print nothing on success (no summary, warning or home notice); '
                              'errors still go to stderr')
    measure.set_defaults(handler=run_measure)


def day(timestamp):
    try:
        return datetime.fromisoformat(timestamp).date().isoformat()
    except (TypeError, ValueError):
        return 'none'


def run_measure(args, environ):
    home = paths.resolve_home(args.home, environ)
    data = paths.resolve_data(args.data, environ, home)
    loaded = profile.load_profile(home)
    active_host = paths.resolve_host(getattr(args, 'host', None), environ, profile.default_host(loaded))
    host_obj = hosts.get_host(active_host)
    if host_obj.transcript is None:
        if not args.quiet:
            print(f'measure: skipped, host {host_obj.name} has no transcript importer')
        return 0
    projects = paths.resolve_projects(args.projects, environ)
    out_path = home / METRICS_FILE
    lock_path = home / METRICS_LOCK_FILE
    result, reason, error = refresh(home, data, host_obj, projects, loaded, now=args.now, full=args.full)
    if error is not None:
        if not denied.is_sandbox_denied(error):
            raise error
        if not args.quiet:
            print('measure: skipped, home is read-only; the session-start hook measures')
        return 0
    if reason is not None:
        if not args.quiet:
            print(f'measure: skipped, another run holds {lock_path}')
        return 0
    if args.quiet:
        return 0
    totals = summarize_rows([r for r in load_lines(out_path) if row_host(r) == host_obj.name])
    print(f"metrics: processed {result['processed']}, skipped {result['skipped']}, rows {totals['rows']}")
    unreadable = result['unreadable']
    if unreadable:
        shown = constants.MEASURE_UNREADABLE_SHOWN
        named = [f'{session_id} ({error_name})' for session_id, error_name in unreadable[:shown]]
        if len(unreadable) > shown:
            named.append(f'and {len(unreadable) - shown} more')
        print(f"not readable: {len(unreadable)} session{'' if len(unreadable) == 1 else 's'}, "
              f"any older row stays: {', '.join(named)}")
    print(f"range: {day(totals['first_ts'])} to {day(totals['last_ts'])}")
    print(f"weighted tokens: {totals['weighted']:,.0f}")
    if totals['seconds_by_type']:
        by_seconds = sorted(totals['seconds_by_type'].items(), key=lambda item: (-item[1], item[0]))
        print('subagent seconds: ' + ', '.join(f'{name} {seconds}' for name, seconds in by_seconds))
    if totals['seconds_by_model']:
        by_seconds = sorted(totals['seconds_by_model'].items(), key=lambda item: (-item[1], item[0]))
        print('subagent seconds by model: ' + ', '.join(f'{name} {seconds}' for name, seconds in by_seconds))
    if totals['skipped_entries'] or totals['skipped_spawns']:
        print(f"not measured: {totals['skipped_entries']} assistant entries without model or usage, "
              f"{totals['skipped_spawns']} spawns without .meta.json")
    print(f'file: {out_path}')
    message = profile.missing_message(loaded)
    if message:
        print(message)
    return 0


def refresh(home, data, host_obj, projects, loaded, *, now, full=False):
    """Scan the transcripts of `host_obj` in `projects` into the metrics of `home`, under the metrics lock, with
    the profile `loaded`. Returns (the result of scan, None, None), or (None, why nothing was scanned, the error
    behind it, None when another run holds the lock). An error of the scan itself is raised."""
    if not projects.is_dir():
        missing = paths.PathError(f'transcript folder not found: {projects}')
        return None, 'the transcript folder is missing', missing
    out_path = home / METRICS_FILE
    lock_path = home / METRICS_LOCK_FILE
    with contextlib.ExitStack() as stack:
        try:   # the home only: the probe and the lock, not the scan
            denied.require_writable([out_path, lock_path])
            held = stack.enter_context(file_lock(lock_path, constants.METRICS_LOCK_WAIT_SECONDS,
                                                 constants.METRICS_LOCK_STALE_SECONDS))
        except OSError as error:
            return None, 'the home is read-only' if denied.is_denied(error) else str(error), error
        if not held:
            return None, 'another run holds the metrics lock', None
        result = scan(projects=projects, out_path=out_path, state_path=data / STATE_FILE,
                      cache_path=data / PROMPT_CACHE_FILE, full=full, now=now,
                      ticket_key=profile.ticket_key_pattern(loaded), host=host_obj.name,
                      prompt_excerpts=profile.prompt_excerpts(loaded))
    return result, None, None
