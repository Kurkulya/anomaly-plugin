"""The installed version and the table of what each version changed (ADR-0072), and `doctor`, the install checks.

VERSION equals the plugin.json version; a test in tests/test_pipeline_files.py keeps them equal and keeps each
VERSION_TABLE key a `## v<version>` section of CHANGELOG.md.

  doctor   print one line per check, saving no file; exit 1 when a `fix:` line printed, else 0:
             version: <VERSION>
             ok: python <ver> at <path> | fix: python ... (older, not found, or no answer to --version)
             ok: home <path> (from: --home | ANOMALY_HOME | plugin option | default)
             fix: profile.md has keys anomaly no longer reads: <keys> | fix: profile.md misses keys: <keys>
               | fix: no profile.md at <path> | fix: profile.md at <path> cannot be read: <why> | ok: profile.md keys
             not checked: home option, old data folder   (on the Claude host only)
The check functions return their lines, so a caller can count the `fix:` lines without printing them.
"""
import os
import re
import shutil
import subprocess
import sys

from . import files, hosts, paths, profile, programs
from .files import RecordError, write_lines
from .flags import plural

VERSION = '0.24.0'

VERSION_TABLE = {
    '0.2.0': 'removed `worklog report`, `conduct status`, the `upstream` command and port, and the `/anomaly:pilot` skill',
    '0.3.0': ('one data folder for every process (the old plugin data folder is no longer read), sessions get anomaly '
              'names (session_names: off to stop), and the new `anomaly doctor` and `anomaly --version`'),
    '0.4.0': 'setup explains each profile key, and a profile none keeps the core default',
    '0.5.0': ('started sessions are detached, specify and slice are model-invocable, and denied record writes '
              'are saved later'),
    '0.5.1': 'the new `anomaly bench run` records bench runs, and the security and code bench sets are rewritten',
    '0.6.0': ('conduct merges each ticket on its touched tests with a `Green:` line and runs the full suite once '
              'at the finish, a profile reviewer can replace the core code or security reviewer, and lens '
              'tallies count findings by severity'),
    '0.7.0': ('under conduct, Lows and Nits wait for the finish, and slice aims tickets at 100 to 400 changed '
              'lines'),
    '0.8.0': ('a held finding has a kind, `held add` needs `--kind`, `held close` has no `--open`, the finish asks '
              'one batch question, and `mr ready` refuses an unanswered held line'),
    '0.9.0': 'the spec gate asks an edge table of each behaviour AC, answered in the AC or an `Edge:` decision',
    '0.9.1': 'evidence lines in the build briefs and the go-ahead line in the editing agents',
    '0.9.2': ('fixable lows are fixed at the ticket again, the build input is renamed `asks: at finish`, and '
              'medium fix rounds stay warm'),
    '0.9.3': ('every reviewer gets the open held lines as known items, and ticket-level reviewers leave stale doc '
              'files to the finish docs pass'),
    '0.10.0': ('the new `anomaly finding add` and `anomaly finding list` record fixed findings for later briefs, '
               'and slice names existing helpers in a `Reuse:` line'),
    '0.11.0': ('the new `anomaly raised` commands record and label every raised finding (finding_text: on to start), '
               'with `raised report` and the `anomaly:findings` skill'),
    '0.12.0': ('a unit can carry outside references in `references.md` (the new optional `reference_source` port), '
               'and `check stories` and `check slice` refuse a missing or unused reference'),
    '0.13.0': ('conduct starts each ticket when its blockers are merged, up to `parallel_tickets` (the user stop '
               '`parallel_pick` is gone), `conduct next` prints schema 2, `Blocked by:` numbers need a reason, and '
               'conduct with runners needs git 2.38'),
    '0.13.1': ('transcripts are read from the active Claude profile (`CLAUDE_CONFIG_DIR`), and calls on Opus 5.6, '
               'Sonnet 5.6 and Fable 5.2 get a price'),
    '0.14.0': ('the new `anomaly roadmap check` and the `/anomaly:roadmap` skill read, check and draw '
               '`.anomaly/roadmap.md`'),
    '0.15.0': ('the new `anomaly bench skill` compares a skill with and without the plugin, the first interview reply '
               'holds round 1, and a `glab` that the sandbox blocks gives exit 6'),
    '0.16.0': ('the digest shows your minutes, prompts and approvals per merged ticket (run `measure --full` once to '
               'fill older rows), and one broken session log no longer stops `measure`'),
    '0.17.0': ('the new experiment metric `fix rounds per ticket`, stored at `build close` and shown in the digest, '
               'and calibrate asks for a benchmark run before a reviewer change merges'),
    '0.18.0': 'the ticket review stops a ticket that leaves out a result its test must check',
    '0.19.0': ('a new problem needs an `effort`, the backlog has a limit of 150 open problems, and the new '
               '`bench run --holdout` judges a reviewer change on sets that are never used for tuning'),
    '0.20.0': ('`bench run` does 3 runs by default (pass `--runs 1` for one), bench reports show the spread of the runs, '
               'and a test set has the same fingerprint on every system'),
    '0.21.0': ('the bench commands refuse to start when the eval spend of the month reaches `eval_month_usd` '
               '(75 dollars by default, `--over-cap` runs them anyway), `mr put` also sends the title, and '
               '`bench skill` keeps a history'),
    '0.22.0': ('the new `anomaly trace` writes one work unit as a timeline, and ticket runners no longer load the '
               'merge and close steps'),
    '0.23.0': 'a stricter brief for the fix rounds after a review',
    '0.24.0': ('the digest shows review dollars and median changed lines per merged ticket, and a refused shell '
               'write tells a subagent how to go on'),
}

DASH = '—'
MIN_PYTHON = (3, 13)
PYTHON_TIMEOUT = 3   # seconds `python --version` may take; keep below the SessionStart hook timeout in hooks/hooks.json
PYTHON_VERSION = re.compile(r'Python\s+((\d+)\.(\d+)\S*)')
VERSION_TEXT = re.compile(r'\d+\.\d+\.\d+')
INSTALL_PYTHON = f'install Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or later as python'
NOT_CHECKED = f'not checked: home option, old data folder {DASH} only the session-start hook sees them'


def register(commands, common):
    text = ('check the install: version, python, home and profile.md keys, saving no file; '
            'the sandbox fence card is `preflight`')
    command = commands.add_parser('doctor', parents=[common], help=text, description=text)
    command.set_defaults(handler=run_doctor)


def _python_on_path():
    """The first `python` in a folder of PATH, or None. On POSIX an empty entry is the current folder; Windows
    ignores empty entries, so they are skipped there. Each folder is passed to `shutil.which` as a path, so Windows
    does not add the current folder on its own to the search."""
    for folder in os.environ.get('PATH', '').split(os.pathsep):
        if not folder and sys.platform == 'win32':
            continue
        found = shutil.which(os.path.join(folder or os.curdir, 'python'))
        if found is not None:
            return found
    return None


def check_python():
    """The lines for the `python` on PATH: ok, older than MIN_PYTHON, not found, or no answer to `--version`."""
    found = _python_on_path()
    if found is None:
        return [f'fix: python not found on PATH {DASH} {INSTALL_PYTHON}']
    unanswered = f'fix: python at {found} did not answer --version {DASH} {INSTALL_PYTHON}'
    try:
        done = programs.version_call(found, PYTHON_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return [unanswered]
    seen = PYTHON_VERSION.search(done.stdout + done.stderr)
    if done.returncode != 0 or seen is None:
        return [unanswered]
    if (int(seen.group(2)), int(seen.group(3))) < MIN_PYTHON:
        return [f'fix: python {seen.group(1)} at {found} is older than {MIN_PYTHON[0]}.{MIN_PYTHON[1]} '
                f'{DASH} {INSTALL_PYTHON}']
    return [f'ok: python {seen.group(1)} at {found}']


def check_home(option, environ):
    """The home folder and its `ok:` line naming the source that won."""
    home, source = paths.home_with_source(option, environ)
    return home, [f'ok: home {home} (from: {source})']


def check_profile(home):
    """The loaded profile (empty when the file is missing or unreadable) and the lines for its keys. A key outside
    PROFILE_KEYS and OPTIONAL_KEYS is stale; the missing keys are the profile's own `missing`."""
    path = home / profile.PROFILE_FILE
    try:
        loaded = profile.read_profile(home)
    except FileNotFoundError:
        return profile.Profile(values={}, exists=False, path=path), [
            f'fix: no profile.md at {path} {DASH} run /anomaly:setup']
    except (OSError, RecordError) as error:
        why = getattr(error, 'strerror', None) or str(error).removeprefix(f'{path}: ')
        return profile.Profile(values={}, exists=True, path=path, unreadable=str(why)), [
            f'fix: profile.md at {path} cannot be read: {why} {DASH} fix or replace the file']
    stale = [key for key in loaded.values if key not in profile.KNOWN_KEYS]
    lines = []
    if stale:
        lines.append(f'fix: profile.md has keys anomaly no longer reads: {", ".join(stale)} '
                     f'{DASH} delete them from {path}')
    if loaded.missing:
        lines.append(f'fix: profile.md misses keys: {", ".join(loaded.missing)} {DASH} run /anomaly:setup')
    return loaded, lines or ['ok: profile.md keys']


def doctor_lines(home_option, host_option, environ):
    """Every line `doctor` prints, in order; the caller counts the ones that start with `fix:`."""
    lines = [f'version: {VERSION}', *check_python()]
    home, home_lines = check_home(home_option, environ)
    loaded, profile_lines = check_profile(home)
    lines += home_lines + profile_lines
    if hosts.get_host(paths.resolve_host(host_option, environ, profile.default_host(loaded))).name == 'claude':
        lines.append(NOT_CHECKED)
    return lines


def _version_key(text):
    """The numbers of a version text like `0.2.0`, or None when the text is not a version."""
    return tuple(int(part) for part in text.split('.')) if VERSION_TEXT.fullmatch(text) else None


def claim_version(marker, has_profile):
    """The last seen version the upgrade notice reports changes since, or None when there is no notice (AC-15 to
    AC-18, D-12, D-29). A marker that is missing, cannot be read or is not a version counts as no marker: with
    a profile that is an upgrade from 0.1.0, without one a fresh install. VERSION is saved in the marker; a write
    that fails changes nothing about the result (AC-23)."""
    try:
        seen = text = files.read_text(marker).strip()
    except (OSError, ValueError):
        seen = text = ''
    if _version_key(seen) is None:
        seen = '0.1.0' if has_profile else None
    if text != VERSION:
        try:
            write_lines(marker, [VERSION])
        except OSError:
            pass
    if seen is None or _version_key(seen) >= _version_key(VERSION):
        return None
    return seen


def notice_line(last_seen, problems, hook_only=()):
    """The upgrade notice (T-1): the table entries newer than `last_seen` up to VERSION, oldest first, then the
    tail of AC-19 for `problems` doctor findings (no tail when only `hook_only` sentences exist), then each
    hook-only sentence (AC-20)."""
    seen, now = _version_key(last_seen), _version_key(VERSION)
    changes = '; '.join(VERSION_TABLE[version] for version in sorted(VERSION_TABLE, key=_version_key)
                        if seen < _version_key(version) <= now)
    head = f'anomaly: updated to {VERSION}. Changes since {last_seen}: {changes}.'
    if problems:
        tail = f'{plural(problems, "problem")} on this install: run "anomaly doctor".'
    else:
        tail = None if hook_only else 'No problems found on this install.'
    return ' '.join(filter(None, (head, tail, *hook_only)))


def problem_count(lines):
    """The number of problems in `doctor_lines`: the lines that start with `fix:`."""
    return sum(line.startswith('fix:') for line in lines)


def run_doctor(args, environ):
    lines = doctor_lines(args.home, args.host, environ)
    for line in lines:
        print(line)
    return 1 if problem_count(lines) else 0
