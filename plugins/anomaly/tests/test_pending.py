"""Tests for pending folder helpers and the drain command (ADR-0060, AC-3, AC-4, AC-5)."""
import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from anomaly_loop import constants, files, pending, records
from tests.fixtures import NOW, PLUGIN, GitFixture, run_cli

SCRIPT = PLUGIN / 'scripts' / 'anomaly.py'
HOOKS_FILE = PLUGIN / 'hooks' / 'hooks.json'


def sample_worklog_payload(**overrides):
    payload = {
        'feature': 'sandbox-support',
        'stage': 'build',
        'session': 's1',
        'date': '2026-10-04',
        'started': '2026-10-04 10:00',
        'ended': '2026-10-04 10:15',
        'ticket': '01',
    }
    payload.update(overrides)
    return payload


def sample_observe_payload(signature='slow-check', session='s1', **overrides):
    payload = {
        'sightings': [{
            'signature': signature,
            'text': 'the check ran twice in one turn',
            'session': session,
            'repo': 'demo',
            'kind': 'problem',
            'category': 'tool-economy',
            'scope': 'global',
            'impact': 2,
            'summary': 'The check runs twice when a command repeats.',
            'fix': 'Cache the check result per turn.',
        }],
        'lenses': [{
            'session': session,
            'lens': 'code',
            'accepted': 2,
            'rejected': 1,
        }],
    }
    payload.update(overrides)
    return payload


def fake_stat(mode, uid=1000):
    return types.SimpleNamespace(st_mode=mode, st_uid=uid)


class PendingDirTest(unittest.TestCase):
    def test_pending_dir_uses_tempdir_and_posix_uid(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(os, 'getuid', return_value=1042, create=True):
                folder = pending.pending_dir(tempdir=tmp)
            self.assertEqual(folder, Path(tmp) / 'anomaly-pending-1042')

    def test_pending_dir_sanitizes_windows_username_when_getuid_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(pending, 'current_uid', return_value=None), \
                    mock.patch('getpass.getuser', return_value='CORP\\Jane Doe!'):
                folder = pending.pending_dir(tempdir=tmp)
            self.assertEqual(folder.parent, Path(tmp))
            self.assertTrue(folder.name.startswith('anomaly-pending-'))
            self.assertNotIn('\\', folder.name)
            self.assertNotIn(' ', folder.name)
            self.assertNotIn('!', folder.name)


class FastPathTest(unittest.TestCase):
    def test_drain_exits_zero_without_heavy_imports_or_lock_when_folder_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'home'
            home.mkdir()
            temp_root = Path(tmp) / 'temp'
            temp_root.mkdir()
            with mock.patch.object(files, 'file_lock', side_effect=AssertionError('lock must not be taken')):
                err = io.StringIO()
                result = pending.drain(home, tempdir=temp_root, today=NOW.date(), stderr=err)
            self.assertEqual(result['drained'], 0)
            self.assertEqual(err.getvalue(), '')

    def test_drain_exits_zero_without_lock_when_folder_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'home'
            home.mkdir()
            temp_root = Path(tmp) / 'temp'
            temp_root.mkdir()
            folder = pending.ensure_pending_dir(tempdir=temp_root)
            self.assertTrue(folder.is_dir())
            with mock.patch.object(files, 'file_lock', side_effect=AssertionError('lock must not be taken')):
                err = io.StringIO()
                result = pending.drain(home, tempdir=temp_root, today=NOW.date(), stderr=err)
            self.assertEqual(result['drained'], 0)
            self.assertEqual(err.getvalue(), '')

    def test_script_fast_path_exits_zero_without_importing_heavy_modules_when_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, 'TMPDIR': tmp, 'TEMP': tmp, 'TMP': tmp}
            code = (
                f'import sys; sys.path.insert(0, {str(PLUGIN)!r}); '
                'import scripts.anomaly as entry; '
                'sys.argv = ["anomaly.py", "drain"]; '
                'rc = entry.run(); '
                'loaded = sorted(m for m in sys.modules if m.startswith("anomaly_loop.")); '
                'print(rc, "|", ",".join(loaded))'
            )
            proc = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=env, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            rc_text, loaded_text = proc.stdout.strip().split(' | ', 1)
            self.assertEqual(rc_text, '0')
            loaded = set(loaded_text.split(',')) if loaded_text else set()
            for heavy in ('anomaly_loop.observe', 'anomaly_loop.worklog', 'anomaly_loop.records',
                          'anomaly_loop.files', 'anomaly_loop.cli'):
                self.assertNotIn(heavy, loaded)


class DrainWorklogAndObserveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.temp_root = self.root / 'temp'
        self.temp_root.mkdir()
        self.home = self.root / 'home'
        self.home.mkdir()

    def test_park_and_drain_worklog_under_file_lock_without_git_commit(self):
        git = GitFixture(self.root / 'git-home')
        git.write('README.md', 'home\n')
        git.commit(['README.md'], 'chore: init', date(2026, 10, 1))
        before_commits = subprocess.run(
            ['git', '-C', str(git.root), 'rev-list', '--count', 'HEAD'],
            capture_output=True, text=True, check=True,
        ).stdout.strip()

        parked = pending.park('worklog', sample_worklog_payload(), tempdir=self.temp_root)
        self.assertTrue(parked.is_file())
        data = json.loads(parked.read_text(encoding='utf-8'))
        self.assertEqual(data['kind'], 'worklog')
        self.assertEqual(data['id'], parked.stem)

        lock_calls = []
        real_lock = files.file_lock

        @contextlib.contextmanager
        def spy_lock(path, wait, stale):
            lock_calls.append(Path(path))
            with real_lock(path, wait, stale) as held:
                yield held

        with mock.patch.object(files, 'file_lock', side_effect=spy_lock):
            err = io.StringIO()
            result = pending.drain(git.root, tempdir=self.temp_root, today=NOW.date(), stderr=err)

        self.assertEqual(err.getvalue(), '')
        self.assertEqual(result['drained'], 1)
        self.assertEqual(len(lock_calls), 1)
        self.assertEqual(lock_calls[0].parent, git.root)
        self.assertFalse(parked.exists())

        rows = records.load_work_units(git.root)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['feature'], 'sandbox-support')
        self.assertEqual(rows[0]['parked_id'], parked.stem)

        after_commits = subprocess.run(
            ['git', '-C', str(git.root), 'rev-list', '--count', 'HEAD'],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        self.assertEqual(after_commits, before_commits)

    def test_drain_skips_already_written_worklog_id_and_unlinks(self):
        parked = pending.park('worklog', sample_worklog_payload(), tempdir=self.temp_root)
        existing = sample_worklog_payload(parked_id=parked.stem)
        records.append_work_unit(self.home, existing)

        err = io.StringIO()
        result = pending.drain(self.home, tempdir=self.temp_root, today=NOW.date(), stderr=err)
        self.assertEqual(err.getvalue(), '')
        self.assertEqual(result['skipped'], 1)
        self.assertEqual(result['drained'], 0)
        self.assertFalse(parked.exists())
        self.assertEqual(len(records.load_work_units(self.home)), 1)

    def test_park_and_drain_observe_rebuilds_index_and_lenses_without_git_commit(self):
        git = GitFixture(self.root / 'git-home-observe')
        git.write('README.md', 'home\n')
        git.commit(['README.md'], 'chore: init', date(2026, 10, 1))
        before_commits = subprocess.run(
            ['git', '-C', str(git.root), 'rev-list', '--count', 'HEAD'],
            capture_output=True, text=True, check=True,
        ).stdout.strip()

        parked = pending.park('observe', sample_observe_payload(), day='2026-10-04', tempdir=self.temp_root)
        err = io.StringIO()
        result = pending.drain(git.root, tempdir=self.temp_root, today=NOW.date(), stderr=err)

        self.assertEqual(err.getvalue(), '')
        self.assertEqual(result['drained'], 1)
        self.assertFalse(parked.exists())
        anomalies = records.load_anomalies(git.root, strict=True)
        self.assertEqual([a.signature for a in anomalies], ['slow-check'])
        self.assertTrue((git.root / constants.INDEX_FILE).is_file())
        self.assertEqual(len(records.load_lenses(git.root)), 1)

        after_commits = subprocess.run(
            ['git', '-C', str(git.root), 'rev-list', '--count', 'HEAD'],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        self.assertEqual(after_commits, before_commits)

    def test_drain_observe_redrain_is_idempotent(self):
        parked = pending.park('observe', sample_observe_payload(), day='2026-10-04', tempdir=self.temp_root)
        raw = parked.read_text(encoding='utf-8')
        pending.drain(self.home, tempdir=self.temp_root, today=NOW.date(), stderr=io.StringIO())
        # Simulate crash-before-unlink by restoring the same parked file and draining again
        parked.write_text(raw, encoding='utf-8')
        err = io.StringIO()
        pending.drain(self.home, tempdir=self.temp_root, today=NOW.date(), stderr=err)
        self.assertEqual(err.getvalue(), '')
        self.assertFalse(parked.exists())
        anomalies = records.load_anomalies(self.home, strict=True)
        self.assertEqual(len(anomalies), 1)
        self.assertEqual(anomalies[0].occurrences, 1)
        self.assertEqual(len(records.load_lenses(self.home)), 1)

    def test_drain_leaves_files_parked_when_lock_is_held(self):
        parked = pending.park('worklog', sample_worklog_payload(), tempdir=self.temp_root)

        @contextlib.contextmanager
        def busy_lock(path, wait, stale):
            yield False

        with mock.patch.object(files, 'file_lock', side_effect=busy_lock):
            result = pending.drain(self.home, tempdir=self.temp_root, today=NOW.date(), stderr=io.StringIO())
        self.assertEqual(result['drained'], 0)
        self.assertTrue(parked.exists())


class RefusalAndSecurityTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.temp_root = self.root / 'temp'
        self.temp_root.mkdir()
        self.home = self.root / 'home'
        self.home.mkdir()
        self.folder = pending.ensure_pending_dir(tempdir=self.temp_root)

    def test_malformed_and_invalid_files_are_refused_without_blocking_valid_siblings(self):
        (self.folder / '001-bad-json.json').write_text('{not json', encoding='utf-8')
        (self.folder / '002-bad-worklog.json').write_text(json.dumps({
            'kind': 'worklog',
            'id': '002-bad-worklog',
            'payload': sample_worklog_payload(ticket='not-digits'),
        }), encoding='utf-8')
        (self.folder / '003-bad-observe.json').write_text(json.dumps({
            'kind': 'observe',
            'id': '003-bad-observe',
            'date': '2026-10-04',
            'payload': sample_observe_payload(signature='NOT_A_SLUG'),
        }), encoding='utf-8')
        (self.folder / '004-bad-id.json').write_text(json.dumps({
            'kind': 'worklog',
            'id': 'wrong-stem',
            'payload': sample_worklog_payload(),
        }), encoding='utf-8')
        valid = pending.park('worklog', sample_worklog_payload(feature='valid-sibling'), tempdir=self.temp_root)

        err = io.StringIO()
        result = pending.drain(self.home, tempdir=self.temp_root, today=NOW.date(), stderr=err)

        self.assertEqual(result['drained'], 1)
        self.assertEqual(result['refused'], 4)
        self.assertFalse(valid.exists())
        self.assertTrue((self.folder / '001-bad-json.json').exists())
        rows = records.load_work_units(self.home)
        self.assertEqual([r['feature'] for r in rows], ['valid-sibling'])
        self.assertIn('refused', err.getvalue())

    def test_never_writes_to_addenda_ideas_or_profile(self):
        for forbidden_kind in ('addenda', 'ideas', 'profile', 'profile.md', '../profile.md'):
            stem = f'bad-{forbidden_kind.replace("/", "_").replace(".", "_")}'
            (self.folder / f'{stem}.json').write_text(json.dumps({
                'kind': forbidden_kind,
                'id': stem,
                'payload': {'content': 'injected'},
            }), encoding='utf-8')

        err = io.StringIO()
        result = pending.drain(self.home, tempdir=self.temp_root, today=NOW.date(), stderr=err)
        self.assertEqual(result['drained'], 0)
        self.assertEqual(result['refused'], 5)
        self.assertFalse((self.home / constants.ADDENDA_DIR).exists())
        self.assertFalse((self.home / constants.IDEAS_DIR).exists())
        self.assertFalse((self.home / constants.PROFILE_FILE).exists())

    def test_posix_refuses_symlink_wrong_uid_or_wrong_mode_with_one_line(self):
        pending.park('worklog', sample_worklog_payload(), tempdir=self.temp_root)
        cases = (
            ('symlink', fake_stat(stat.S_IFLNK | 0o777, uid=1000)),
            ('wrong-uid', fake_stat(stat.S_IFDIR | 0o700, uid=9999)),
            ('wrong-mode', fake_stat(stat.S_IFDIR | 0o755, uid=1000)),
        )
        for label, st in cases:
            with self.subTest(case=label):
                err = io.StringIO()
                with mock.patch.object(pending, 'current_uid', return_value=1000), \
                        mock.patch.object(os, 'lstat', return_value=st):
                    result = pending.drain(self.home, tempdir=self.temp_root, today=NOW.date(), stderr=err)
                self.assertEqual(result['drained'], 0)
                lines = [line for line in err.getvalue().splitlines() if line.strip()]
                self.assertEqual(len(lines), 1, err.getvalue())
                self.assertEqual(records.load_work_units(self.home), [])

    def test_ensure_pending_dir_refuses_symlink_without_chmod(self):
        with mock.patch.object(pending, 'current_uid', return_value=1000), \
                mock.patch.object(os, 'lstat', return_value=fake_stat(stat.S_IFLNK | 0o777, uid=1000)), \
                mock.patch.object(os, 'chmod', side_effect=AssertionError('chmod must not follow symlink')):
            with self.assertRaises(PermissionError):
                pending.ensure_pending_dir(tempdir=self.temp_root)

    def test_refuses_symlinked_parked_file_while_draining_regular_sibling(self):
        symlink_file = self.folder / '001-link.json'
        symlink_file.write_text(json.dumps({
            'kind': 'worklog',
            'id': '001-link',
            'payload': sample_worklog_payload(feature='from-symlink'),
        }), encoding='utf-8')
        valid = pending.park('worklog', sample_worklog_payload(feature='regular-sibling'), tempdir=self.temp_root)

        real_lstat = os.lstat

        def fake_lstat(path, *args, **kwargs):
            if Path(path) == symlink_file:
                return fake_stat(stat.S_IFLNK | 0o777, uid=1000)
            return real_lstat(path, *args, **kwargs)

        err = io.StringIO()
        with mock.patch.object(os, 'lstat', side_effect=fake_lstat):
            result = pending.drain(self.home, tempdir=self.temp_root, today=NOW.date(), stderr=err)

        self.assertEqual(result['drained'], 1)
        self.assertEqual(result['refused'], 1)
        self.assertFalse(valid.exists())
        self.assertTrue(symlink_file.exists())
        self.assertEqual([r['feature'] for r in records.load_work_units(self.home)], ['regular-sibling'])


class DrainCliTest(unittest.TestCase):
    def test_drain_cli_runs_and_drains_parked_worklog(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'home'
            home.mkdir()
            temp_root = Path(tmp) / 'temp'
            temp_root.mkdir()
            parked = pending.park('worklog', sample_worklog_payload(feature='via-cli'), tempdir=temp_root)
            with mock.patch('tempfile.gettempdir', return_value=str(temp_root)):
                code, out, err = run_cli('drain', '--home', str(home))
            self.assertEqual(code, 0, err)
            self.assertEqual(out, '')
            self.assertEqual(err, '')
            self.assertFalse(parked.exists())
            self.assertEqual([r['feature'] for r in records.load_work_units(home)], ['via-cli'])


if __name__ == '__main__':
    unittest.main()
