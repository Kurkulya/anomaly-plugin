"""The compare of a bench run with an earlier one: the calls a history of rows holds, the base call of a compare and
the words of its line. `compare_with_last` makes the `vs last` line of `bench run`, `compare_with_before` the
`vs before` line of a holdout run, both by the ids found in at least half of the runs of a call, and `looks_line` the
`holdout looks` line. `last_rows` gives the last row of each agent, for the `bench stale` lines. The `vs last` line of
`bench skill` is built in bench_skill, with the call time, the clean calls, the names held in at least half of the
runs, the lost and gained items and the words for the base call that are here."""
import re
from datetime import datetime

AGENT_NAME = re.compile(r'[\w-]+')           # an agent name is one file name: `agents/<name>.md`
BASE_KEYS = ('set', 'agent', 'mode', 'fixture_sha', 'prompt_sha')   # equal in a call and in the base of its compare


def call_time(call):
    """The datetime (datetime.fromisoformat) of a call key, or None when it is missing, unreadable or has no
    timezone."""
    try:
        when = datetime.fromisoformat(call)
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo is not None else None


def clean_calls(rows):
    """call key -> its `rows`, for the calls with no capped or crashed row: only such a call is the base of a compare
    or the last row of an agent. A row with no call time (call_time) is skipped."""
    calls = {}
    for row in rows:
        if call_time(row.get('call')) is not None:
            calls.setdefault(row['call'], []).append(row)
    return {call: group for call, group in calls.items()
            if not any(past.get('capped') or past.get('crashed') for past in group)}


def last_rows(history):
    """agent -> the first row of its latest call, from the `history` rows: the call with the greatest call time
    across all sets, with no capped or crashed row of the same set and agent in the call; a row of a holdout run, a row
    with no `agent_sha` or no call time (call_time) and a row with an agent that is not an AGENT_NAME are skipped."""
    groups = {}
    for row in history:
        if not row.get('holdout') and isinstance(row.get('agent'), str) and AGENT_NAME.fullmatch(row['agent']):
            groups.setdefault((row.get('set'), row['agent']), []).append(row)
    latest = {}
    for group in groups.values():
        clean = clean_calls(group)
        for row in group:
            when = call_time(row.get('call'))
            if when is None or row['call'] not in clean or not row.get('agent_sha'):
                continue
            if row['agent'] not in latest or when > latest[row['agent']][0]:
                latest[row['agent']] = when, row
    return {agent: row for agent, (_, row) in latest.items()}


def held_names(names, held):
    """The `names`, in order, that are in at least half of `held`, one collection of held names per run (a tie
    counts)."""
    return [name for name in names if 2 * sum(name in run for run in held) >= len(held)]


def lost_and_gained(old, new):
    """(the items of `old` that are not in `new`, the items of `new` that are not in `old`), each in its order."""
    return [name for name in old if name not in new], [name for name in new if name not in old]


def call_ids(fixture, rows):
    """The planted ids, in defects.json order, found in at least half of `rows` (a tie counts)."""
    return held_names([defect.id for defect in fixture.defects], [row.get('found_ids') or [] for row in rows])


def changed_ids(fixture, base_rows, rows):
    """(lost ids, gained ids): the call_ids of `rows` against those of `base_rows`."""
    return lost_and_gained(call_ids(fixture, base_rows), call_ids(fixture, rows))


def row_ids(rows):
    """The exact model ids of all of `rows`, from their `model_ids` lists; a value that is not a list, and an item
    that is not text, give none."""
    return {model for row in rows if isinstance(row.get('model_ids'), list)
            for model in row['model_ids'] if isinstance(model, str)}


def base_words(call, base_rows, ids, model):
    """The words of a compare line that name its base call: the day, the sha of its first row and the brackets. With
    ids in both calls (`ids` are those of this one), the brackets name the base ids when the two sets differ and are
    left out when they are equal; else they name the base model word when it is not `model`."""
    row, base_ids = base_rows[0], row_ids(base_rows)
    if base_ids and ids:
        brackets = f' ({", ".join(sorted(base_ids))})' if base_ids != set(ids) else ''
    else:
        brackets = f' ({row["model"]})' if row.get('model') != model else ''
    return f'{call[:10]} {(row.get("sha") or "no-git")[:8]}{brackets}'


def verdict_words(lost):
    """The end of a compare line, by the count of `lost` ids."""
    return '' if len(lost) == 0 else ' (within noise)' if len(lost) == 1 else ' — regression'


def base_call(history, wanted):
    """(call key, rows) of the latest clean call (clean_calls) whose rows have the values of `wanted`, or None."""
    calls = clean_calls(past for past in history if all(past.get(key) == value for key, value in wanted.items()))
    if not calls:
        return None
    latest = max(calls, key=call_time)
    return latest, calls[latest]


def compare_with_before(fixture, base, stamp, rows):
    """The `vs before` line of the written `rows` of this call against `base` (base_call): counts, no defect ids."""
    call, base_rows = base
    lost, gained = changed_ids(fixture, base_rows, rows)
    return (f'vs before {base_words(call, base_rows, row_ids(rows), stamp["model"])}: lost {len(lost)}, '
            f'gained {len(gained)}{verdict_words(lost)}')


def looks_line(history, stamp):
    """The `holdout looks` line: how many calls in `history`, of any agent, have a scored row of a holdout run on the
    set and fixture of `stamp`, and the day of the first of them. A row with no call time (call_time) is skipped."""
    calls = {row['call'] for row in history
             if row.get('holdout') and row.get('set') == stamp['set']
             and row.get('fixture_sha') == stamp['fixture_sha'] and row.get('found_ids') is not None
             and call_time(row.get('call')) is not None}
    return f'holdout looks: {len(calls)} since {min(calls, key=call_time)[:10]}'


def compare_with_last(fixture, history, stamp, rows):
    """(the `vs last` line, the lost ids or None) of the written `rows` of this call against `history`: the base is
    that of base_call for the BASE_KEYS values of `stamp`."""
    base = base_call(history, {key: stamp[key] for key in BASE_KEYS})
    if base is None:
        uncapped = clean_calls(
            past for past in history if all(past.get(key) == stamp[key] for key in BASE_KEYS[:3]))
        if not uncapped:
            return f'vs last: none (first row for {stamp["set"]}, {stamp["agent"]})', None
        latest = max(uncapped, key=call_time)
        word = 'fixture' if uncapped[latest][0].get('fixture_sha') != stamp['fixture_sha'] else 'prompt'
        return f'vs last: none ({word} changed since {latest[:10]}; no compare)', None
    call, base_rows = base
    lost, gained = changed_ids(fixture, base_rows, rows)
    return (f'vs last {base_words(call, base_rows, row_ids(rows), stamp["model"])}: lost {" ".join(lost) or "none"}, '
            f'gained {" ".join(gained) or "none"}{verdict_words(lost)}'), lost
