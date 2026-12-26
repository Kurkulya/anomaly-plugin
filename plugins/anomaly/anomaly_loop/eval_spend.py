"""The eval spend: the list-price dollars of the paid bench sessions of one calendar month, told by the scratch
folder they started in, the digest section that shows it against the eval cap, and the check against that cap
that the bench commands make before their first run."""
import re
import sys
from datetime import timedelta
from typing import NamedTuple

from . import hosts, metrics, paths, ports, profile, trends, worklog
from .constants import EVAL_SCRATCH_PREFIXES, METRICS_FILE
from .files import RecordError, load_lines
from .flags import plural

# command -> one path part of its scratch folder: the prefix and the 8 characters tempfile.mkdtemp adds
SCRATCH_PARTS = {command: re.compile(re.escape(prefix) + '[a-z0-9_]{8}') for command, prefix in EVAL_SCRATCH_PREFIXES}


class MonthSpend(NamedTuple):
    """The eval spend of one month: all its dollars, the dollars of each command that has a session in it (in
    EVAL_SCRATCH_PREFIXES order), and how many sessions have no full price (worklog.is_priced)."""
    total: float
    split: dict
    unpriced: int


def eval_command(row):
    """The bench command whose scratch folder a metrics row started in (`cwd_first`), or None."""
    folder = row.get('cwd_first')
    if not isinstance(folder, str):
        return None
    parts = re.split(r'[\\/]', folder)
    return next((command for command, pattern in SCRATCH_PARTS.items() if any(map(pattern.fullmatch, parts))), None)


def eval_sessions(rows, tz):
    """(command, start day, row) for the eval sessions among metrics rows, the day in the clock `tz`; a session
    without a usable start time is in no month."""
    found = ((eval_command(row), trends.session_day(row, tz), row) for row in rows)
    return [(command, day, row) for command, day, row in found if command is not None and day is not None]


def month_spend(rows, day, tz):
    """The MonthSpend of the calendar month that holds `day`, from metrics rows of every host, a session's month
    being that of its start in the clock `tz`. The known dollars of a session without a full price count."""
    amounts = {command: [] for command, _ in EVAL_SCRATCH_PREFIXES}
    unpriced = 0
    for command, started, row in eval_sessions(rows, tz):
        if (started.year, started.month) == (day.year, day.month):
            amounts[command].append(worklog.dollars_of(row) or 0)
            unpriced += not worklog.is_priced(row)
    return MonthSpend(sum(amount for found in amounts.values() for amount in found),
                      {command: sum(found) for command, found in amounts.items() if found}, unpriced)


def dollars_text(spend):
    """The dollars of a MonthSpend as the digest shows them: `at least` when a session has no full price."""
    return f'{"at least " if spend.unpriced else ""}${spend.total:,.2f}'


def reached(spend, cap):
    """True when the dollars of a MonthSpend, rounded to the two decimals they print with, are at or above `cap`."""
    return round(spend.total, 2) >= cap


def check_cap(command, *, home, data, host_name, now, over_cap, environ):
    """The check of the bench command `command` against the eval cap of the profile in `home`: RecordError when
    that profile value is refused, and when the eval spend of the month of `now` reaches the cap (`reached`). The
    metrics of `home` are first refreshed from the transcripts of `host_name`; when that fails, one line on
    standard error says why and the known rows are checked. A call that may go on says on one more such line
    when the refresh could not read a session or a session of the month has no full price. `data` is the data
    option as paths.resolve_data takes it: a folder, or None for the default; a folder it refuses is one such
    failure of the refresh. With `over_cap` only the profile value is checked."""
    loaded = profile.load_profile(home)
    setting, problems = ports.resolve_eval_month_usd(loaded.values)
    if problems:
        raise RecordError('; '.join(problems))
    if over_cap:
        return
    result = None
    try:
        result, reason, _ = metrics.refresh(home, paths.resolve_data(data, environ, home), hosts.get_host(host_name),
                                            paths.resolve_projects(None, environ), loaded, now=now)
    except Exception as error:   # broad on purpose: no error of the refresh may stop the check of the known rows
        reason = str(error)
    if reason is not None:
        print(f'eval spend: not refreshed ({reason}); using the last known numbers', file=sys.stderr)
    rows = [row for row in load_lines(home / METRICS_FILE) if metrics.row_host(row) is not None]
    spend = month_spend(rows, now.date(), now.tzinfo)
    cap = float(setting.value)
    if reached(spend, cap):
        raise RecordError(f'{command}: the eval cap of {now:%B %Y} is used up ({dollars_text(spend)} of ${cap:,.2f}); '
                          'add --over-cap to run anyway')
    unreadable = result['unreadable'] if result else []
    gaps = [f'{plural(len(unreadable), "session")} not readable'] if unreadable else []
    if spend.unpriced:
        gaps.append(f'{plural(spend.unpriced, "run")} without a price')
    if gaps:
        print(f'eval spend: {", ".join(gaps)}; the amount can be too low', file=sys.stderr)


def eval_spend_section(context):
    """Digest: the eval spend of this month against the eval cap, split per command, and that of last month; left
    out with no eval session in any month. A refused or unreadable profile value gives the default cap."""
    rows, tz = context.all_metrics_rows, context.now.tzinfo
    if not eval_sessions(rows, tz):
        return []
    cap = float(ports.resolve_eval_month_usd(context.profile.values)[0].value)
    spend = month_spend(rows, context.today, tz)
    before = month_spend(rows, context.today.replace(day=1) - timedelta(days=1), tz)
    parts = [f'- {dollars_text(spend)} of ${cap:,.2f} ({100 * spend.total / cap:.0f}%)'
             + (', over the cap' if reached(spend, cap) else '')]
    parts += [f'{command} {dollars:,.2f}' for command, dollars in spend.split.items()]
    if spend.unpriced:
        parts.append(f'{plural(spend.unpriced, "run")} without a price')
    return [f'## Eval spend: {context.today:%B %Y}', ' · '.join(parts),
            f'- last month: {dollars_text(before) if before.split else "none"}']
