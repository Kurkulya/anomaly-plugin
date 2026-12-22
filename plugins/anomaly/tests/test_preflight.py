"""`preflight`: write probes, tool versions, the Windows case and no file left behind, run in-process against
a temporary home, git repository and temp folder. Tools are stub scripts put first on PATH."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from anomaly_loop import preflight
from anomaly_loop.hosts.claude import settings_scan
from tests.fixtures import GitFixture, run_cli, write_text

DASH = '—'


def listing(folder):
    """Every path under `folder`, relative, folders included."""
    return sorted(str(p.relative_to(folder)) for p in Path(folder).rglob('*'))


class PreflightTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'home'
        self.temp = self.root / 'temp'
        self.stubs = self.root / 'stubs'
        for folder in (self.home, self.temp, self.stubs):
            folder.mkdir()
        self.repo = GitFixture(self.root / 'demo')
        self.stub('fake-mr', '9.9.9')
        # A file that exists but is not executable: running it fails with a permission error (denied).
        write_text(self.stubs / 'denied-ci', '#!/bin/sh\necho 1.0.0\n')
        (self.stubs / 'denied-ci').chmod(0o644)
        self.profile('mr_tool: fake-mr --flag', 'ci: denied-ci')

    def stub(self, name, version):
        path = self.stubs / name
        write_text(path, f'#!/bin/sh\necho {version}\n')
        path.chmod(0o755)

    def profile(self, *lines):
        write_text(self.home / 'profile.md', '\n'.join(['---', *lines, '---', '']))

    def preflight(self, home=None):
        """Run `preflight`; PATH has the stub folder first, TMPDIR is the temp folder, HOME is `user`."""
        path = f'{self.stubs}{os.pathsep}{os.environ["PATH"]}'
        environ = {'PATH': path, 'TMPDIR': str(self.temp), 'HOME': str(self.root / 'user')}
        with mock.patch.dict(os.environ, environ):
            code, out, err = run_cli('preflight', '--home', str(home or self.home), '--repo', str(self.repo.root),
                                     environ=environ)
        return code, out.splitlines(), err

    def snapshots(self):
        return [listing(f) for f in (self.home, self.repo.root, self.temp)]

    def make_read_only(self, folder):
        if os.geteuid() == 0:
            self.skipTest('root ignores folder modes')
        folder.chmod(0o555)
        self.addCleanup(folder.chmod, 0o755)

    def test_writable_folders_say_yes_and_tools_print_version_not_found_or_denied(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        code, lines, err = self.preflight()
        self.assertEqual((code, err), (0, ''))
        for name in ('home', 'project', 'temp', 'worktrees'):
            self.assertIn(f'writable: {name} {DASH} yes', lines)
        self.assertIn('tool: fake-mr 9.9.9', lines)
        self.assertIn(f'tool: denied-ci {DASH} denied', lines)
        self.assertTrue(any(line.startswith('tool: git ') and DASH not in line for line in lines))
        self.assertTrue(any(line.startswith('tool: python3 ') and DASH not in line for line in lines))

    def test_a_tool_that_is_on_no_path_is_not_found(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        self.profile('mr_tool: no-such-mr-tool', 'ci: denied-ci')
        _, lines, _ = self.preflight()
        self.assertIn(f'tool: no-such-mr-tool {DASH} not found', lines)

    def test_a_read_only_home_project_and_temp_folder_each_say_no(self):
        if sys.platform == 'win32':
            self.skipTest('make_read_only needs os.geteuid and POSIX folder modes')
        for name, folder in (('home', self.home), ('project', self.repo.root), ('temp', self.temp)):
            with self.subTest(name):
                self.make_read_only(folder)
                _, lines, _ = self.preflight()
                self.assertIn(f'writable: {name} {DASH} no', lines)
                folder.chmod(0o755)
                _, lines, _ = self.preflight()
                self.assertIn(f'writable: {name} {DASH} yes', lines)

    def test_a_probe_file_that_cannot_be_removed_is_named_by_folder_kind_and_file_name(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        with mock.patch('anomaly_loop.preflight.os.unlink', side_effect=OSError('no')):
            _, lines, _ = self.preflight()
        left = [l for l in lines if l.startswith('probe left behind:')]
        self.assertEqual(len(left), 5, lines)   # the fourth probe file leaves the `.git/worktrees` folder it made non-empty
        for kind, line in zip(('home', 'project', 'temp', 'worktrees'), left):
            self.assertRegex(line, rf'^probe left behind: {kind} anomaly-probe-\S+ {DASH} delete it$')
        self.assertEqual(left[4], f'probe left behind: worktrees .git/worktrees {DASH} delete it')
        self.assertIn(f'writable: home {DASH} no', lines)

    def test_a_worktrees_folder_the_probe_made_and_cannot_remove_is_named(self):
        """The module docstring: a `.git/worktrees` folder the probe made is removed, or named when that fails."""
        folder = self.repo.root / '.git' / 'worktrees'
        self.assertFalse(folder.exists())
        out = io.StringIO()
        with mock.patch('pathlib.Path.rmdir', side_effect=OSError('no')), contextlib.redirect_stdout(out):
            self.assertTrue(preflight.worktrees_writable(self.repo.root))
        self.assertEqual(out.getvalue().splitlines(), [f'probe left behind: worktrees .git/worktrees {DASH} delete it'])

    def test_a_read_only_worktrees_folder_says_no(self):
        if sys.platform == 'win32':
            self.skipTest('make_read_only needs os.geteuid and POSIX folder modes')
        worktrees = self.repo.root / '.git' / 'worktrees'
        worktrees.mkdir()
        self.make_read_only(worktrees)
        _, lines, _ = self.preflight()
        self.assertIn(f'writable: worktrees {DASH} no', lines)

    def script(self, name, body, mode=0o755):
        path = self.stubs / name
        write_text(path, body)
        path.chmod(mode)

    def test_a_tool_that_hangs_past_the_timeout_is_denied(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        self.script('slow-mr', '#!/bin/sh\nexec sleep 5\n')
        self.profile('mr_tool: slow-mr', 'ci: denied-ci')
        with mock.patch('anomaly_loop.preflight.VERSION_TIMEOUT', 0.3):
            _, lines, _ = self.preflight()
        self.assertIn(f'tool: slow-mr {DASH} denied', lines)

    def test_a_tool_that_exits_non_zero_is_denied(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        self.script('failing-mr', '#!/bin/sh\necho oops >&2\nexit 1\n')
        self.profile('mr_tool: failing-mr', 'ci: denied-ci')
        _, lines, _ = self.preflight()
        self.assertIn(f'tool: failing-mr {DASH} denied', lines)

    def test_a_tool_that_exits_zero_with_no_output_is_denied(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        self.script('silent-mr', '#!/bin/sh\nexit 0\n')
        self.profile('mr_tool: silent-mr', 'ci: denied-ci')
        _, lines, _ = self.preflight()
        self.assertIn(f'tool: silent-mr {DASH} denied', lines)

    def test_an_executable_file_the_system_cannot_run_is_denied_not_not_found(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        self.script('headerless-mr', 'not a script, no header\n')
        self.profile('mr_tool: headerless-mr', 'ci: denied-ci')
        _, lines, _ = self.preflight()
        self.assertIn(f'tool: headerless-mr {DASH} denied', lines)

    def test_a_missing_home_folder_probes_its_nearest_existing_parent_and_leaves_nothing(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        home = self.root / 'absent' / 'home'
        before = listing(self.root)
        _, lines, _ = self.preflight(home)
        self.assertIn(f'writable: home {DASH} yes', lines)
        self.assertEqual(listing(self.root), before)

    def test_a_missing_home_folder_under_a_read_only_parent_says_no(self):
        if sys.platform == 'win32':
            self.skipTest('make_read_only needs os.geteuid and POSIX folder modes')
        parent = self.root / 'locked'
        parent.mkdir()
        self.make_read_only(parent)
        _, lines, _ = self.preflight(parent / 'home')
        self.assertIn(f'writable: home {DASH} no', lines)

    def test_a_ci_port_set_to_none_names_no_tool(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        self.profile('mr_tool: fake-mr', 'ci: None')
        _, lines, _ = self.preflight()
        self.assertEqual([l for l in lines if l.startswith('tool: none') or l.startswith('tool: None')], [])

    def test_a_default_port_names_no_tool_and_a_repeated_tool_prints_once(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        self.profile('mr_tool: git')
        _, lines, _ = self.preflight()
        self.assertEqual(len([l for l in lines if l.startswith('tool: git ')]), 1)
        self.assertEqual([l for l in lines if l.startswith('tool: no')], [])

    def test_on_native_windows_it_prints_sandbox_none_and_no_card(self):
        with mock.patch.object(sys, 'platform', 'win32'):
            code, lines, _ = self.preflight()
        self.assertEqual(code, 0)
        self.assertIn('sandbox: none', lines)
        self.assertEqual([l for l in lines if l.startswith(('writable:', 'tool:'))], [])

    def deny_setup(self, cache, command='verify'):
        """A repo command that would make a marker file if run, and the console cache text (None: no cache)."""
        managed = {platform: self.root / 'managed' / platform for platform in settings_scan.MANAGED_DIRS}
        patcher = mock.patch.dict(settings_scan.MANAGED_DIRS, managed)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.marker = self.root / 'ran'
        write_text(self.home / 'repos' / 'demo.md', f'---\n{command}: touch {self.marker}\n---\n')
        if cache is not None:
            write_text(self.root / 'user' / '.claude' / 'remote-settings.json', cache)

    def test_a_deny_rule_of_the_console_cache_that_matches_a_command_prints_denied_and_runs_nothing(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        self.deny_setup('{"permissions": {"deny": ["Bash(touch *)"]}}')
        code, lines, err = self.preflight()
        self.assertEqual((code, err), (0, ''))
        denied = [l for l in lines if l.startswith('denied: ')]
        self.assertEqual(len(denied), 1)
        self.assertTrue(denied[0].endswith(' (rule Bash(touch *))'), denied[0])
        self.assertFalse(any('remote-settings.json' in l for l in lines if l.startswith('not checked: ')))
        self.assertFalse(self.marker.exists())

    def test_a_deny_rule_that_matches_the_wide_tests_command_prints_denied_and_runs_nothing(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        self.deny_setup('{"permissions": {"deny": ["Bash(touch *)"]}}', command='wide_tests')
        _, lines, _ = self.preflight()
        denied = [l for l in lines if l.startswith('denied: ')]
        self.assertEqual(len(denied), 1, lines)
        self.assertTrue(denied[0].endswith(' (rule Bash(touch *))'), denied[0])
        self.assertFalse(self.marker.exists())

    def test_a_rule_in_two_sources_prints_one_denied_line(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        self.deny_setup('{"permissions": {"deny": ["Bash(touch *)"]}}')
        write_text(self.root / 'user' / '.claude' / 'settings.json', '{"permissions": {"deny": ["Bash(touch *)"]}}')
        _, lines, _ = self.preflight()
        self.assertEqual(len([l for l in lines if l.startswith('denied: ')]), 1)

    def test_a_console_cache_with_no_matching_rule_prints_no_denied_line(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        self.deny_setup('{"permissions": {"deny": ["Bash(rm *)"]}}')
        _, lines, _ = self.preflight()
        self.assertEqual([l for l in lines if l.startswith('denied: ')], [])
        self.assertFalse(any('remote-settings.json' in l for l in lines if l.startswith('not checked: ')))
        self.assertFalse(self.marker.exists())

    def test_a_missing_or_unparsable_console_cache_prints_not_checked_and_runs_nothing(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        for cache in (None, '{not json', '[]'):
            with self.subTest(cache=cache):
                self.deny_setup(cache)
                _, lines, _ = self.preflight()
                self.assertTrue(any('remote-settings.json' in l for l in lines if l.startswith('not checked: ')), lines)
                self.assertEqual([l for l in lines if l.startswith('denied: ')], [])
                self.assertFalse(self.marker.exists())

    def test_outside_a_git_repo_the_project_probe_uses_the_folder_and_the_repo_checks_say_not_checked(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        plain = self.root / 'plain'
        plain.mkdir()
        path = f'{self.stubs}{os.pathsep}{os.environ["PATH"]}'
        environ = {'PATH': path, 'TMPDIR': str(self.temp), 'HOME': str(self.root / 'user')}
        with mock.patch.dict(os.environ, environ):
            code, out, err = run_cli('preflight', '--home', str(self.home), '--repo', str(plain), environ=environ)
        lines = out.splitlines()
        self.assertEqual((code, err), (0, ''))
        self.assertIn(f'writable: project {DASH} yes', lines)
        self.assertIn('not checked: repo commands', lines)
        self.assertIn('not checked: worktrees', lines)
        self.assertEqual([l for l in lines if l.startswith('denied: ')], [])
        self.assertEqual(listing(plain), [])

    def test_no_file_is_left_in_any_probed_folder_and_a_made_worktrees_folder_is_removed(self):
        if sys.platform == 'win32':
            self.skipTest('run_preflight prints the full card only off Windows')
        before = self.snapshots()
        self.assertFalse((self.repo.root / '.git' / 'worktrees').exists())
        _, lines, _ = self.preflight()
        self.assertIn(f'writable: worktrees {DASH} yes', lines)
        self.assertEqual(self.snapshots(), before)
        self.assertFalse((self.repo.root / '.git' / 'worktrees').exists())


if __name__ == '__main__':
    unittest.main()
