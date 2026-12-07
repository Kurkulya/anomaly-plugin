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
import re
import shutil
import subprocess

from . import paths, profile
from .files import RecordError, read_input

VERSION = '0.2.0'

VERSION_TABLE = {
    '0.2.0': 'removed `worklog report`, `conduct status`, the `upstream` command and port, and the `/anomaly:pilot` skill',
}

DASH = '—'
MIN_PYTHON = (3, 13)
PYTHON_TIMEOUT = 10   # seconds `python --version` may take before python counts as not answering
PYTHON_VERSION = re.compile(r'Python\s+((\d+)\.(\d+)\S*)')
INSTALL_PYTHON = f'install Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or later as python'
NOT_CHECKED = f'not checked: home option, old data folder {DASH} only the session-start hook sees them'


def register(commands, common):
    text = ('check the install: version, python, home and profile.md keys, saving no file; '
            'the sandbox fence card is `preflight`')
    command = commands.add_parser('doctor', parents=[common], help=text, description=text)
    command.set_defaults(handler=run_doctor)


def check_python():
    """The lines for the `python` on PATH: ok, older than MIN_PYTHON, not found, or no answer to `--version`."""
    found = shutil.which('python')
    if found is None:
        return [f'fix: python not found on PATH {DASH} {INSTALL_PYTHON}']
    unanswered = f'fix: python at {found} did not answer --version {DASH} {INSTALL_PYTHON}'
    try:
        done = subprocess.run([found, '--version'], capture_output=True, text=True, encoding='utf-8',
                              errors='replace', stdin=subprocess.DEVNULL, timeout=PYTHON_TIMEOUT)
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
        text = read_input(path)
    except FileNotFoundError:
        return profile.Profile(values={}, exists=False, path=path), [
            f'fix: no profile.md at {path} {DASH} run /anomaly:setup']
    except (OSError, RecordError) as error:
        why = getattr(error, 'strerror', None) or error
        return profile.Profile(values={}, exists=True, path=path, unreadable=str(why)), [
            f'fix: profile.md at {path} cannot be read: {why} {DASH} fix or replace the file']
    loaded = profile.Profile(values=profile.parse_profile(text), exists=True, path=path)
    stale = [key for key in loaded.values if key not in profile.PROFILE_KEYS + profile.OPTIONAL_KEYS]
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
    if paths.resolve_host(host_option, environ, profile.default_host(loaded)) == 'claude':
        lines.append(NOT_CHECKED)
    return lines


def run_doctor(args, environ):
    lines = doctor_lines(args.home, args.host, environ)
    for line in lines:
        print(line)
    return 1 if any(line.startswith('fix:') for line in lines) else 0
