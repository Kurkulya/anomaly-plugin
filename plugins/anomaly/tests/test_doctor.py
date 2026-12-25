"""`doctor`: the neutral install checks (version, python, home and its source, profile.md keys), its exit code and
its no-write promise, run in-process through the CLI against a temporary home. `python` is a stub script put first
on PATH, like the tool stubs of `PreflightTest`."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from anomaly_loop import cli, upgrade
from anomaly_loop.profile import PROFILE_KEYS
from tests.fixtures import run_cli, write_text

DASH = '—'
INSTALL = 'install Python 3.13 or later as python'


def listing(folder):
    """Every path under `folder`, relative, folders included."""
    return sorted(str(p.relative_to(folder)) for p in Path(folder).rglob('*'))


class DoctorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'home'
        self.stubs = self.root / 'stubs'
        self.empty = self.root / 'empty'
        for folder in (self.home, self.stubs, self.empty):
            folder.mkdir()
        self.python('3.13.1')
        self.profile(*[f'{key}: x' for key in PROFILE_KEYS])

    def python(self, version):
        path = self.stubs / 'python'
        write_text(path, f'#!/bin/sh\necho Python {version}\n')
        path.chmod(0o755)

    def script(self, body):
        path = self.stubs / 'python'
        write_text(path, body)
        path.chmod(0o755)

    def profile(self, *lines):
        write_text(self.home / 'profile.md', '\n'.join(['---', *lines, '---', '']))

    def doctor(self, *argv, path=None, **env):
        """Run `doctor`; PATH has the stub folder first (or is `path`), HOME and USERPROFILE are `user`. Returns
        (code, lines, err)."""
        search = path if path is not None else f'{self.stubs}{os.pathsep}{os.environ["PATH"]}'
        user = str(self.root / 'user')   # Windows reads the home folder from USERPROFILE
        environ = {'PATH': str(search), 'HOME': user, 'USERPROFILE': user, **env}
        with mock.patch.dict(os.environ, environ):
            code, out, err = run_cli('doctor', *argv, environ=environ)
        return code, out.splitlines(), err

    def test_the_report_starts_with_the_version_from_the_version_module(self):
        """AC-3."""
        _, lines, _ = self.doctor('--home', str(self.home))
        self.assertEqual(lines[:1], [f'version: {upgrade.VERSION}'])

    def test_python_line_per_case(self):
        """AC-4: ok, older, not found, and a probe that fails, prints nothing or times out."""
        if sys.platform == 'win32':
            self.skipTest('the python stub is a shell script that shutil.which does not find on native Windows')
        where = self.stubs / 'python'
        cases = {
            'new enough': ('3.13.0', f'ok: python 3.13.0 at {where}'),
            'newer': ('3.14.2', f'ok: python 3.14.2 at {where}'),
            'older': ('3.12.9', f'fix: python 3.12.9 at {where} is older than 3.13 {DASH} {INSTALL}'),
        }
        for name, (version, line) in cases.items():
            with self.subTest(name):
                self.python(version)
                _, lines, _ = self.doctor('--home', str(self.home))
                self.assertIn(line, lines)
        answer = f'fix: python at {where} did not answer --version {DASH} {INSTALL}'
        for name, body in {'fails': '#!/bin/sh\nexit 1\n', 'no version': '#!/bin/sh\nexit 0\n'}.items():
            with self.subTest(name):
                self.script(body)
                _, lines, _ = self.doctor('--home', str(self.home))
                self.assertIn(answer, lines)
        with self.subTest('timeout'):
            self.python('3.13.1')
            stop = subprocess.TimeoutExpired(cmd='python', timeout=1)
            with mock.patch('subprocess.run', side_effect=stop):
                _, lines, _ = self.doctor('--home', str(self.home))
            self.assertIn(answer, lines)
        with self.subTest('not found'):
            _, lines, _ = self.doctor('--home', str(self.home), path=self.empty)
            self.assertIn(f'fix: python not found on PATH {DASH} {INSTALL}', lines)

    def test_python_is_looked_up_in_the_folders_of_path_and_an_empty_entry_is_the_current_folder(self):
        """AC-4 (Amended): Windows searches the current folder first; a repo's own python must not run at session
        start unless PATH names the current folder."""
        if sys.platform == 'win32':
            self.skipTest('the python stub is a shell script that shutil.which does not find on native Windows')
        here = self.root / 'repo'
        here.mkdir()
        write_text(here / 'python', '#!/bin/sh\necho Python 3.14.0\n')
        (here / 'python').chmod(0o755)
        previous = os.getcwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(here)
        with self.subTest('only in the current folder, which is not on PATH'):
            with mock.patch('subprocess.run') as run:
                self.assertEqual(self.check(self.empty), [f'fix: python not found on PATH {DASH} {INSTALL}'])
            run.assert_not_called()
        with self.subTest('in the current folder and in a PATH folder'):
            self.assertEqual(self.check(self.empty, self.stubs), [f'ok: python 3.13.1 at {self.stubs / "python"}'])
        with self.subTest('an empty PATH entry is the current folder'):
            [line] = self.check(self.empty, '')
            self.assertTrue(line.startswith('ok: python 3.14.0 at '), line)

    def test_an_empty_path_entry_is_not_the_current_folder_on_windows(self):
        """AC-4 (Amended): Windows ignores empty PATH entries, so one must not bring back the current folder's python."""
        here = self.root / 'repo'
        here.mkdir()
        write_text(here / 'python', '#!/bin/sh\necho Python 3.14.0\n')
        (here / 'python').chmod(0o755)
        previous = os.getcwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(here)
        with mock.patch.object(upgrade, 'sys', mock.Mock(platform='win32')), mock.patch('subprocess.run') as run:
            self.assertEqual(self.check(self.empty, ''), [f'fix: python not found on PATH {DASH} {INSTALL}'])
        run.assert_not_called()

    def check(self, *folders):
        with mock.patch.dict(os.environ, {'PATH': os.pathsep.join(str(folder) for folder in folders)}):
            return upgrade.check_python()

    def test_the_python_probe_times_out_before_the_session_start_nudge_hook_does(self):
        """The host kills the nudge hook at its timeout; a probe as long would lose the one-time upgrade notice."""
        config = json.loads((Path(__file__).resolve().parents[1] / 'hooks' / 'hooks.json').read_text(encoding='utf-8'))
        nudge_hook = config['hooks']['SessionStart'][0]['hooks'][0]
        self.assertLess(upgrade.PYTHON_TIMEOUT, nudge_hook['timeout'])

    def test_home_line_names_the_source_that_won(self):
        """AC-5: --home, ANOMALY_HOME, plugin option, default."""
        other = self.root / 'other'
        placeholder = '${user_config.home}'
        cases = {
            '--home': (('--home', str(self.home)), {'ANOMALY_HOME': str(other),
                                                   'CLAUDE_PLUGIN_OPTION_HOME': str(other)}, self.home),
            'ANOMALY_HOME': ((), {'ANOMALY_HOME': str(self.home), 'CLAUDE_PLUGIN_OPTION_HOME': str(other)}, self.home),
            'plugin option': ((), {'CLAUDE_PLUGIN_OPTION_HOME': str(self.home)}, self.home),
            'default': ((), {}, self.root / 'user' / '.claude' / 'anomaly'),
        }
        for source, (argv, env, home) in cases.items():
            with self.subTest(source):
                _, lines, _ = self.doctor(*argv, **env)
                self.assertIn(f'ok: home {home} (from: {source})', lines)
        with self.subTest('unfilled option falls through'):
            _, lines, _ = self.doctor('--home', placeholder, ANOMALY_HOME=str(self.home))
            self.assertIn(f'ok: home {self.home} (from: ANOMALY_HOME)', lines)

    def test_stale_keys_are_reported_with_the_file_to_edit(self):
        """AC-6."""
        self.profile(*[f'{key}: x' for key in PROFILE_KEYS], 'upstream_tool: gh', 'upstream_repo: a/b')
        _, lines, _ = self.doctor('--home', str(self.home))
        found = [line for line in lines if line.startswith('fix: profile.md has keys anomaly no longer reads: ')]
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].endswith(f' {DASH} delete them from {self.home / "profile.md"}'), found[0])
        self.assertIn('upstream_tool', found[0])
        self.assertIn('upstream_repo', found[0])
        self.assertNotIn('ok: profile.md keys', lines)

    def test_profile_cases_missing_keys_no_file_unreadable_file_and_clean(self):
        """AC-7."""
        if sys.platform == 'win32':
            self.skipTest('the python stub is a shell script that shutil.which does not find on native Windows')
        path = self.home / 'profile.md'
        with self.subTest('missing keys'):
            self.profile('tracker: x')
            _, lines, _ = self.doctor('--home', str(self.home))
            found = [line for line in lines if line.startswith('fix: profile.md misses keys: ')]
            self.assertEqual(len(found), 1)
            self.assertTrue(found[0].endswith(f' {DASH} run /anomaly:setup'), found[0])
            self.assertIn('mr_tool', found[0])
            self.assertNotIn('tracker', found[0])
            self.assertNotIn('ok: profile.md keys', lines)
        with self.subTest('no file'):
            path.unlink()
            _, lines, _ = self.doctor('--home', str(self.home))
            self.assertIn(f'fix: no profile.md at {path} {DASH} run /anomaly:setup', lines)
            self.assertFalse([line for line in lines if line.startswith('fix: profile.md misses keys')])
        with self.subTest('cannot be read'):
            path.mkdir()
            self.addCleanup(lambda: path.is_dir() and path.rmdir())
            _, lines, _ = self.doctor('--home', str(self.home))
            found = [line for line in lines if line.startswith(f'fix: profile.md at {path} cannot be read: ')]
            self.assertEqual(len(found), 1)
            self.assertTrue(found[0].endswith(f' {DASH} fix or replace the file'), found[0])
            self.assertFalse([line for line in lines if line.startswith('fix: profile.md misses keys')])
            self.assertFalse([line for line in lines if line.startswith('fix: no profile.md')])
        if path.is_dir():
            path.rmdir()
        with self.subTest('not UTF-8'):
            path.write_bytes(b'\xff')
            _, lines, _ = self.doctor('--home', str(self.home))
            self.assertIn(f'fix: profile.md at {path} cannot be read: not UTF-8 text (byte 0) {DASH} '
                          'fix or replace the file', lines)
            self.assertFalse([line for line in lines if line.startswith('fix: profile.md misses keys')])
        with self.subTest('clean'):
            self.profile(*[f'{key}: x' for key in PROFILE_KEYS])
            _, lines, _ = self.doctor('--home', str(self.home))
            self.assertIn('ok: profile.md keys', lines)
            self.assertFalse([line for line in lines if line.startswith('fix:')])

    def test_the_not_checked_line_prints_on_claude_only(self):
        """AC-8."""
        line = f'not checked: home option, old data folder {DASH} only the session-start hook sees them'
        for host, printed in (('claude', True), ('codex', False), ('antigravity', False), ('generic', False)):
            with self.subTest(host):
                _, lines, _ = self.doctor('--home', str(self.home), ANOMALY_HOST=host)
                self.assertEqual(line in lines, printed)
                self.assertFalse(not printed and any('old data folder' in found for found in lines))
        with self.subTest('default_host typed with capitals'):
            self.profile(*[f'{key}: x' for key in PROFILE_KEYS], 'default_host: Claude')
            _, lines, _ = self.doctor('--home', str(self.home))
            self.assertIn(line, lines)

    def test_exit_code_is_1_with_any_fix_line_and_0_without(self):
        """AC-9."""
        if sys.platform == 'win32':
            self.skipTest('the python stub is a shell script that shutil.which does not find on native Windows')
        code, lines, _ = self.doctor('--home', str(self.home))
        self.assertEqual((code, [line for line in lines if line.startswith('fix:')]), (0, []))
        self.python('3.12.0')
        code, lines, _ = self.doctor('--home', str(self.home))
        self.assertEqual((code, len([line for line in lines if line.startswith('fix:')])), (1, 1))
        self.python('3.13.0')
        (self.home / 'profile.md').unlink()
        code, _, _ = self.doctor('--home', str(self.home))
        self.assertEqual(code, 1)

    def test_it_writes_no_file_and_its_help_names_preflight(self):
        """AC-10."""
        absent = self.root / 'absent'
        before = listing(self.root)
        self.doctor('--home', str(self.home))
        self.doctor('--home', str(absent))
        self.assertEqual(listing(self.root), before)
        out = io.StringIO()   # `--help` makes cli.main raise SystemExit, which run_cli does not catch
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            cli.main(['doctor', '--help'], environ={})
        self.assertEqual(stop.exception.code, 0)
        self.assertIn('preflight', out.getvalue())


if __name__ == '__main__':
    unittest.main()
