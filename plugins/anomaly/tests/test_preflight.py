"""`preflight`: write probes, tool versions, the Windows case and no file left behind, run in-process against
a temporary home, git repository and temp folder. Tools are stub scripts put first on PATH."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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

    def preflight(self):
        """Run `preflight`; PATH has the stub folder first, TMPDIR is the temp folder."""
        path = f'{self.stubs}{os.pathsep}{os.environ["PATH"]}'
        environ = {'PATH': path, 'TMPDIR': str(self.temp)}
        with mock.patch.dict(os.environ, environ):
            code, out, err = run_cli('preflight', '--home', str(self.home), '--repo', str(self.repo.root),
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
        self.profile('mr_tool: fake-mr --flag', 'ci: denied-ci')
        code, lines, err = self.preflight()
        self.assertEqual((code, err), (0, ''))
        for name in ('home', 'project', 'temp', 'worktrees'):
            self.assertIn(f'writable: {name} {DASH} yes', lines)
        self.assertIn('tool: fake-mr 9.9.9', lines)
        self.assertIn(f'tool: denied-ci {DASH} denied', lines)
        self.assertTrue(any(line.startswith('tool: git ') and DASH not in line for line in lines))
        self.assertTrue(any(line.startswith('tool: python3 ') and DASH not in line for line in lines))

    def test_a_tool_that_is_on_no_path_is_not_found(self):
        self.profile('mr_tool: no-such-mr-tool', 'ci: denied-ci')
        _, lines, _ = self.preflight()
        self.assertIn(f'tool: no-such-mr-tool {DASH} not found', lines)

    def test_a_read_only_home_project_and_temp_folder_each_say_no(self):
        for name, folder in (('home', self.home), ('project', self.repo.root), ('temp', self.temp)):
            with self.subTest(name):
                self.make_read_only(folder)
                _, lines, _ = self.preflight()
                self.assertIn(f'writable: {name} {DASH} no', lines)
                folder.chmod(0o755)
                _, lines, _ = self.preflight()
                self.assertIn(f'writable: {name} {DASH} yes', lines)

    def test_a_read_only_worktrees_folder_says_no(self):
        worktrees = self.repo.root / '.git' / 'worktrees'
        worktrees.mkdir()
        self.make_read_only(worktrees)
        _, lines, _ = self.preflight()
        self.assertIn(f'writable: worktrees {DASH} no', lines)

    def test_on_native_windows_it_prints_sandbox_none_and_no_card(self):
        with mock.patch.object(sys, 'platform', 'win32'):
            code, lines, _ = self.preflight()
        self.assertEqual(code, 0)
        self.assertIn('sandbox: none', lines)
        self.assertEqual([l for l in lines if l.startswith(('writable:', 'tool:'))], [])

    def test_no_file_is_left_in_any_probed_folder_and_a_made_worktrees_folder_is_removed(self):
        before = self.snapshots()
        self.assertFalse((self.repo.root / '.git' / 'worktrees').exists())
        _, lines, _ = self.preflight()
        self.assertIn(f'writable: worktrees {DASH} yes', lines)
        self.assertEqual(self.snapshots(), before)
        self.assertFalse((self.repo.root / '.git' / 'worktrees').exists())


if __name__ == '__main__':
    unittest.main()
