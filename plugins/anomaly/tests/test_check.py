"""`check pre-merge` through the CLI, in-process, against a temp git repository and a temp `.anomaly`:
exit 0 only when `Reviewed:` and one of `Green:` or `Verified:` equal the head being merged and the acceptance test is
unchanged since its red commit (or the ticket holds a `Red-changed:` line). Each failed invariant is
one line on stdout and the exit code is 1; an error is one `anomaly:` line and exit 2."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from anomaly_loop import check, cli
from anomaly_loop.hosts.claude import hooks
from tests.fixtures import PLUGIN, GitFixture, assert_cli_error, run_cli, write_text

TEST_PATH = 'tests/test_a.py'
TICKET_TEXT = """# 06: A ticket

Key: no-ticket
Covers: AC-1
Blocked by: None
Status: in-progress

- [ ] AC-1: a criterion
"""


class CheckTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / 'home'
        self.home.mkdir()
        self.repo = GitFixture(self.root / 'repo')
        self.repo.write(TEST_PATH, 'test v1\n')
        self.red = self.repo.commit([TEST_PATH], 'test: red', date(2026, 10, 1))
        self.repo.write('src/a.py', 'code v1\n')
        self.code = self.repo.commit(['src/a.py'], 'feat: code', date(2026, 10, 2))
        self.ticket = self.repo.root / '.anomaly' / 'unit' / 'tickets' / '06-a-ticket.md'
        write_text(self.ticket, TICKET_TEXT)

    def ticket_cmd(self, *argv, ticket=None):
        repo = () if '--changed' in argv else ('--repo', str(self.repo.root))
        code, out, err = run_cli('ticket', argv[0], str(ticket or self.ticket), *argv[1:], *repo, '--home', str(self.home))
        self.assertEqual((code, err), (0, ''), out)

    def record(self, reviewed='head', verified='head', red=True, ticket=None):
        """Write the ticket lines through the ticket command; 'head' means the current head."""
        head = self.repo.git('rev-parse', 'HEAD').strip()
        if red:
            self.ticket_cmd('red', self.red, TEST_PATH, ticket=ticket)
        for name, value in (('reviewed', reviewed), ('verified', verified)):
            if value:
                self.ticket_cmd(name, head if value == 'head' else value, ticket=ticket)

    def write_ids(self, reviewed, verified):
        """Put these ids into the ticket lines as they are: the ticket command resolves an id to a commit, so
        an old short id, or one that names no commit, can only get there by hand."""
        text = self.ticket.read_text(encoding='utf-8')
        self.ticket.write_text(text.replace('Reviewed: ' + self.code, 'Reviewed: ' + reviewed).replace(
            'Verified: ' + self.code, 'Verified: ' + verified), encoding='utf-8', newline='\n')

    def edit_test(self):
        """Edit the acceptance test after its red commit; returns the new head."""
        self.repo.write(TEST_PATH, 'test v2\n')
        return self.repo.commit([TEST_PATH], 'test: edit', date(2026, 10, 3))

    def check(self, *extra, ticket=None):
        return run_cli('check', 'pre-merge', str(ticket or self.ticket), '--repo', str(self.repo.root),
                       '--home', str(self.home), *extra)

    def problems(self, result):
        code, out, err = result
        self.assertEqual((code, err), (1, ''), (out, err))
        return out.splitlines()

    def run_fix(self, line, **fill):
        """Run the fix command a failed line ends with, as printed: the tail of the line from `ticket|mr
        reviewed|verified|red`. A `<name>` token takes its value from `fill` (the value the user supplies);
        only `--home` is added (the test environment)."""
        found = re.search(r'; fix: (.*)$', line)
        self.assertIsNotNone(found, f'no fix command in: {line}')
        argv = [re.sub(r'<(\w+)>', lambda m: fill.get(m.group(1), m.group(0)), token.strip("'"))
                for token in re.findall(r"'[^']*'|\S+", found.group(1))]
        self.assertFalse([a for a in argv if re.search(r'<\w+>', a)], f'unfilled placeholder in: {line}')
        code, out, err = run_cli(*argv, '--home', str(self.home))
        self.assertEqual((code, err), (0, ''), (line, out))


class RegistryTest(CheckTestCase):
    def test_check_is_registered_and_lists_pre_merge(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(['check', '--help'], environ={})
        self.assertEqual(re.findall(r'^    ([a-z-]+)\s{2,}\S', out.getvalue(), re.M), ['pre-merge', 'pre-push', 'stories', 'slice', 'subagent-bash'])

    def test_a_failure_prints_one_anomaly_line_and_exits_2(self):
        assert_cli_error(self, self.check(ticket=self.repo.root / '.anomaly' / '99-none.md'), '99-none.md')

    def test_a_head_that_is_not_a_commit_is_an_error(self):
        self.record()
        assert_cli_error(self, self.check('--head', 'no-such-branch'), 'no-such-branch')

    def test_a_folder_that_is_not_a_repository_is_an_error(self):
        plain = self.root / 'plain'
        plain.mkdir()
        self.record()
        code, out, err = run_cli('check', 'pre-merge', str(self.ticket), '--repo', str(plain), '--home', str(self.home))
        assert_cli_error(self, (code, out, err))


class PreMergeTest(CheckTestCase):
    def test_passes_when_reviewed_and_verified_are_the_head_and_the_test_is_unchanged(self):
        """The pass line names the ticket file, also for a `<unit folder>/NN` reference (D-5)."""
        self.record()
        code, out, err = self.check()
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn(self.code[:12], out)
        self.assertEqual(len(out.splitlines()), 1, out)
        code, out, err = self.check(ticket=self.ticket.parent.parent / '06')
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn(f'passed for {self.ticket.name} at', out)

    def test_no_reviewed_line_fails_and_names_reviewed_only(self):
        self.record(reviewed=None)
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Reviewed:'), lines)
        self.run_fix(lines[0], sha=self.code)
        self.assertEqual(self.check()[0], 0)

    def test_a_ticket_path_with_a_space_gets_a_quoted_fix_command_that_runs_as_printed(self):
        spaced = self.repo.root / '.anomaly' / 'my unit' / 'tickets' / '06-a-ticket.md'
        write_text(spaced, TICKET_TEXT)
        self.record(reviewed=None, ticket=spaced)
        lines = self.problems(self.check(ticket=spaced))
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Reviewed:'), lines)
        self.run_fix(lines[0], sha=self.code)
        self.assertEqual(self.check(ticket=spaced)[0], 0)

    def test_a_verified_older_than_the_head_fails_and_names_verified_only(self):
        self.record(verified=self.red)
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Verified:'), lines)
        self.assertIn(self.red[:7], lines[0])
        self.run_fix(lines[0], sha=self.code)
        self.assertEqual(self.check()[0], 0)

    def test_green_on_the_head_passes_without_a_verified_line(self):
        """AC-4."""
        self.record(verified=None)
        self.ticket_cmd('green', self.code)
        code, out, err = self.check()
        self.assertEqual((code, err), (0, ''), out)

    def test_verified_on_the_head_passes_when_green_is_stale(self):
        self.record(verified=self.code)
        self.ticket_cmd('green', self.red)
        code, out, err = self.check()
        self.assertEqual((code, err), (0, ''), out)

    def test_neither_green_nor_verified_fails_and_names_both_lines(self):
        """AC-5."""
        self.record(verified=None)
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('Green:', lines[0])
        self.assertIn('Verified:', lines[0])
        self.assertIn('ticket green ', lines[0])
        self.assertIn(' or ticket verified ', lines[0])

    def test_a_green_that_is_not_the_head_fails_and_names_green(self):
        """AC-6."""
        self.record(verified=None)
        self.ticket_cmd('green', self.red)
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('Green:', lines[0])
        self.assertIn(self.red[:7], lines[0])

    def test_a_stale_green_and_a_stale_verified_fail_with_one_line_each(self):
        self.record(verified=self.red)
        self.ticket_cmd('green', self.red)
        lines = self.problems(self.check())
        self.assertEqual([line.split(':')[0] for line in lines], ['Green', 'Verified'], lines)

    def test_a_test_file_edited_after_the_red_commit_fails_and_names_the_file(self):
        head = self.edit_test()
        self.record(reviewed=head, verified=head)
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Test:'), lines)
        self.assertIn(TEST_PATH, lines[0])
        self.assertIn(self.red[:7], lines[0])
        self.run_fix(lines[0], reason='the seam moved')
        self.assertEqual(self.check()[0], 0)

    def test_a_red_path_not_in_the_red_commit_fails_and_its_fix_command_records_the_right_path(self):
        self.record(red=False)
        self.ticket_cmd('red', self.red, 'tests/test_missing.py')
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Red:'), lines)
        self.run_fix(lines[0], sha=self.red, paths=TEST_PATH)
        self.assertEqual(self.check()[0], 0)

    def test_an_edited_test_file_passes_when_the_ticket_holds_a_red_changed_line(self):
        head = self.edit_test()
        self.record(reviewed=head, verified=head)
        self.ticket_cmd('red', '--changed', 'the seam moved from the CLI to the module')
        code, out, err = self.check()
        self.assertEqual((code, err), (0, ''), out)
        notes = [line for line in out.splitlines() if line.startswith('note:')]
        self.assertEqual(len(notes), 1, out)
        self.assertIn(TEST_PATH, notes[0])
        self.assertIn('the seam moved from the CLI to the module', notes[0])

    def test_a_red_path_written_with_backslashes_is_read_with_forward_slashes(self):
        self.record()
        self.ticket_cmd('red', self.red, TEST_PATH.replace('/', '\\'))
        code, out, err = self.check()
        self.assertEqual((code, err), (0, ''), out)

    def test_a_red_commit_with_several_test_files_records_each_and_checks_each(self):
        other = 'tests/test_other.py'
        self.repo.write(other, 'other v1\n')
        red = self.repo.commit([other], 'test: second red file', date(2026, 10, 3))
        self.repo.write(other, 'other v2\n')
        head = self.repo.commit([other], 'test: edit', date(2026, 10, 4))
        self.record(reviewed=head, verified=head, red=False)
        self.ticket_cmd('red', red, TEST_PATH, other)
        self.assertIn(f'{TEST_PATH} · {other}', self.ticket.read_text(encoding='utf-8'))
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Test:') and other in lines[0], lines)

    def test_a_value_that_is_not_a_commit_id_says_so(self):
        self.record()
        self.ticket.write_text(self.ticket.read_text(encoding='utf-8').replace(
            'Reviewed: ' + self.code, 'Reviewed: main'), encoding='utf-8', newline='\n')
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('main is not a commit id', lines[0])
        self.run_fix(lines[0], sha=self.code)
        self.assertEqual(self.check()[0], 0)

    def test_a_red_changed_line_does_not_excuse_a_wrong_reviewed_or_verified(self):
        head = self.edit_test()
        self.record(reviewed=self.red, verified=head)
        self.ticket_cmd('red', '--changed', 'why')
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Reviewed:'), lines)

    def edit_test_twice(self):
        """Edit the test, note why, edit it again; returns (first edit, head)."""
        first = self.edit_test()
        self.repo.write(TEST_PATH, 'test v3\n')
        return first, self.repo.commit([TEST_PATH], 'test: edit again', date(2026, 10, 4))

    def test_a_newer_red_sha_drops_the_earlier_notes_so_a_later_edit_needs_its_own(self):
        self.record()
        self.ticket_cmd('red', '--changed', 'the first reason')
        first, head = self.edit_test_twice()
        self.record(reviewed=head, verified=head, red=False)
        self.ticket_cmd('red', first, TEST_PATH)
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Test:'), lines)
        self.ticket_cmd('red', '--changed', 'the second reason')
        self.assertEqual(self.check()[0], 0)

    def test_the_same_red_sha_recorded_again_keeps_the_notes(self):
        self.record()
        self.ticket_cmd('red', '--changed', 'the first reason')
        _, head = self.edit_test_twice()
        self.record(reviewed=head, verified=head)
        self.assertEqual(self.check()[0], 0)

    def test_a_red_changed_line_excuses_a_missing_red_line_and_prints_the_reason(self):
        self.record(red=False)
        self.ticket_cmd('red', '--changed', 'a docs-only ticket has no acceptance test')
        code, out, err = self.check()
        self.assertEqual((code, err), (0, ''), out)
        notes = [line for line in out.splitlines() if line.startswith('note:')]
        self.assertEqual(len(notes), 1, out)
        self.assertIn('no Red: line', notes[0])
        self.assertIn('a docs-only ticket has no acceptance test', notes[0])

    def test_every_failed_invariant_is_named_on_its_own_line(self):
        head = self.edit_test()
        self.record(reviewed=None, verified=self.red)
        lines = self.problems(self.check())
        self.assertEqual([line.split(':')[0] for line in lines], ['Reviewed', 'Verified', 'Test'], lines)
        self.assertEqual(head, self.repo.git('rev-parse', 'HEAD').strip())

    def test_short_and_full_commit_ids_are_normalised_before_they_are_compared(self):
        for reviewed, verified in ((self.code[:7], self.code[:12]), (self.code, self.code[:40])):
            with self.subTest(reviewed=len(reviewed), verified=len(verified)):
                self.record()
                self.write_ids(reviewed, verified)
                code, out, err = self.check()
                self.assertEqual((code, err), (0, ''), out)

    def test_a_commit_id_that_is_not_in_the_repository_fails(self):
        self.record()
        self.write_ids('deadbeef', self.code)
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Reviewed:') and 'deadbeef' in lines[0], lines)

    def test_a_ticket_without_a_red_line_fails_because_the_test_cannot_be_checked(self):
        self.record(red=False)
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Red:'), lines)

    def proof_ticket(self, kinds, *proofs, red=False):
        """Rewrite the ticket with one AC per entry of `kinds` (None: an untagged copy) and one `Proof:` line
        per entry of `proofs`, written as `ticket proof` writes them; a `Red:` line is recorded only with `red`."""
        acs = ''.join(f'- [ ] AC-{n}{"" if kind is None else f" [{kind}]"}: criterion {n}\n'
                      for n, kind in enumerate(kinds, 1))
        text = TICKET_TEXT.replace('Covers: AC-1', 'Covers: ' + ', '.join(f'AC-{n}' for n in range(1, len(kinds) + 1)))
        text = text.replace('Status: in-progress\n', 'Status: in-progress\n' + ''.join(f'Proof: {p}\n' for p in proofs))
        write_text(self.ticket, text.replace('- [ ] AC-1: a criterion\n', acs))
        self.record(red=red)

    def test_a_behaviour_ticket_with_a_red_line_and_a_look_or_measure_ac_fails_naming_the_proof_line_it_lacks(self):
        """AC-17, Amended 2026-10-23: the Proof: check runs for every ticket with a look or measure AC, a Red: line or not."""
        for kind in ('measure', 'look'):
            with self.subTest(kind=kind):
                self.proof_ticket(('behaviour', kind), red=True)
                lines = self.problems(self.check())
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith('Proof:') and f'Proof: {kind}' in lines[0], lines)

    def test_a_behaviour_ticket_with_a_red_line_and_a_measure_ac_passes_with_its_proof_measure_line(self):
        self.proof_ticket(('behaviour', 'measure'), 'measure wc -l a.py = 412', red=True)
        code, out, err = self.check()
        self.assertEqual((code, err), (0, ''), out)

    def test_a_look_ticket_with_a_red_changed_line_and_no_proof_look_line_fails_naming_it(self):
        self.proof_ticket(('look',))
        self.ticket_cmd('red', '--changed', 'the look ticket edited a shared test')
        lines = self.problems(self.check())
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Proof:') and 'Proof: look' in lines[0], lines)

    def test_a_ticket_with_no_behaviour_ac_passes_with_a_proof_line_for_each_look_and_measure_kind_it_uses(self):
        look, measure = 'look reports/ui.md', 'measure wc -l a.py = 412'
        for kinds, proofs in ((('look',), (look,)), (('measure',), (measure,)), (('look', 'measure', 'look'), (look, measure)),
                              (('look',), ('look wave 3',)), (('look', 'docs'), (look,)), (('docs',), ())):
            with self.subTest(kinds=kinds, proofs=proofs):
                self.proof_ticket(kinds, *proofs)
                code, out, err = self.check()
                self.assertEqual((code, err), (0, ''), out)
        with self.subTest('an untagged AC example in a fenced code block is not an AC'):
            self.proof_ticket(('look',), look)
            write_text(self.ticket, self.ticket.read_text(encoding='utf-8') + '```\n- [ ] AC-9: an example\n```\n')
            code, out, err = self.check()
            self.assertEqual((code, err), (0, ''), out)

    def test_a_ticket_with_no_behaviour_ac_fails_naming_the_proof_line_it_lacks(self):
        look, measure = 'look reports/ui.md', 'measure wc -l a.py = 412'
        for kinds, proofs, missing in ((('look',), (), 'Proof: look'), (('measure',), (look,), 'Proof: measure'),
                                       (('look', 'measure'), (look,), 'Proof: measure'),
                                       (('look', 'measure'), (measure,), 'Proof: look')):
            with self.subTest(kinds=kinds, proofs=proofs):
                self.proof_ticket(kinds, *proofs)
                lines = self.problems(self.check())
                self.assertEqual(len(lines), 1, lines)
                self.assertIn(missing, lines[0])

    def test_proof_lines_do_not_stand_in_for_red_when_an_ac_is_behaviour_or_untagged(self):
        proofs = ('look reports/ui.md', 'measure wc -l a.py = 412')
        for kinds in ((None,), ('behaviour',), ('behaviour', 'look', 'measure'), (None, 'look'), ('Look',)):
            with self.subTest(kinds=kinds):
                self.proof_ticket(kinds, *proofs)
                lines = self.problems(self.check())
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith('Red:'), lines)
        for tag in ('AC-1[look]', 'AC-1\t[look]', 'AC-1  [look]'):   # a tag is one space after the id, as in stories.md
            with self.subTest(tag=tag):
                self.proof_ticket(('look',), *proofs)
                write_text(self.ticket, self.ticket.read_text(encoding='utf-8').replace('AC-1 [look]', tag))
                lines = self.problems(self.check())
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith('Red:'), lines)

    def test_a_deleted_test_file_fails_unless_the_ticket_notes_why(self):
        self.repo.git('rm', '-q', '--', TEST_PATH)
        self.repo.git('commit', '-q', '-m', 'test: remove', when=date(2026, 10, 3))
        head = self.repo.git('rev-parse', 'HEAD').strip()
        self.record(reviewed=head, verified=head)
        lines = self.problems(self.check())
        self.assertTrue(lines[0].startswith('Test:'), lines)
        self.ticket_cmd('red', '--changed', 'the test moved to another file')
        self.assertEqual(self.check()[0], 0)

    def test_head_names_the_commit_that_is_merged_instead_of_the_checked_out_one(self):
        self.record()
        self.edit_test()
        self.assertEqual(self.check()[0], 1)
        self.assertEqual(self.check('--head', self.code)[0], 0)

    def test_the_check_changes_nothing(self):
        self.record(reviewed=None)
        before = (self.ticket.read_bytes(), self.repo.status(), self.repo.git('rev-parse', 'HEAD'))
        self.check()
        self.assertEqual((self.ticket.read_bytes(), self.repo.status(), self.repo.git('rev-parse', 'HEAD')), before)


class KeptReviewTest(CheckTestCase):
    """A review older than the head is kept when only clean merges of the integration branch came after it."""
    SHARED = 'src/shared.py'
    LINES = ('one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine')

    def setUp(self):
        super().setUp()
        self.base = self.commit_file(self.SHARED, '\n'.join(self.LINES) + '\n')
        self.repo.git('branch', 'integration')
        self.repo.git('switch', '-q', '-c', 'ticket')
        self.reviewed = self.commit_file('src/ticket.py', 'ticket work\n')

    def head(self):
        return self.repo.git('rev-parse', 'HEAD').strip()

    def commit_file(self, path, text):
        self.repo.write(path, text)
        return self.repo.commit([path], f'change {path}', date(2026, 10, 3))

    def commit_on(self, branch, path, text):
        """Commit a file on `branch`, then go back to the ticket branch; returns the commit."""
        self.repo.git('switch', '-q', branch)
        sha = self.commit_file(path, text)
        self.repo.git('switch', '-q', 'ticket')
        return sha

    def merge(self, branch='integration'):
        self.repo.git('merge', '--no-ff', '-q', '-m', f'merge {branch}', branch, when=date(2026, 10, 4))
        return self.head()

    def merge_tip(self, path, text='tip work\n'):
        """A new commit on the integration branch, merged cleanly into the ticket branch; returns the merge."""
        self.commit_on('integration', path, text)
        return self.merge()

    def review(self, sha=None):
        """Record the red commit and a review of `sha` (default: the ticket's own work), before any later commit."""
        self.record(reviewed=sha or self.reviewed, verified=None)

    def green(self):
        self.ticket_cmd('green', self.head())

    def kept(self, *extra):
        return self.check('--onto', 'integration', *extra)

    def assert_passes(self, result):
        code, out, err = result
        self.assertEqual((code, err), (0, ''), out)

    def assert_review_refused(self, result, *named):
        lines = self.problems(result)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Reviewed:'), lines)
        for text in named:
            self.assertIn(text, lines[0])

    def test_one_and_then_two_clean_merges_of_the_integration_branch_keep_the_review(self):
        self.review()
        for path in ('src/other.py', 'src/third.py'):
            with self.subTest(path=path):
                self.merge_tip(path)
                self.green()
                self.assert_passes(self.kept())

    def test_a_green_or_verified_older_than_the_head_fails_though_the_review_is_kept(self):
        self.review()
        self.merge_tip('src/other.py')
        for name in ('green', 'verified'):
            self.ticket_cmd(name, self.reviewed)
        lines = self.problems(self.kept())
        self.assertEqual([line.split(':')[0] for line in lines], ['Green', 'Verified'], lines)

    def test_without_onto_the_branch_checked_out_in_the_repo_is_the_integration_branch(self):
        self.review()
        self.merge_tip('src/other.py')
        self.green()
        self.repo.git('switch', '-q', 'integration')
        self.assert_passes(self.check('--head', 'ticket'))

    def test_an_integration_branch_that_already_holds_the_head_refuses_the_older_review(self):
        self.review()
        self.merge_tip('src/other.py')
        self.green()
        self.assert_passes(self.kept())
        self.repo.git('branch', '-f', 'integration', 'ticket')
        refused = self.kept()
        self.assert_review_refused(refused)
        self.assertNotIn('--onto', refused[1])

    def test_without_onto_on_the_ticket_branch_the_refused_review_says_to_name_the_integration_branch(self):
        self.review()
        self.merge_tip('src/other.py')
        self.green()
        self.assert_review_refused(self.check(), '--onto')

    def test_an_onto_branch_that_does_not_exist_is_an_error(self):
        self.review()
        self.merge_tip('src/other.py')
        self.green()
        self.assert_passes(self.kept())
        assert_cli_error(self, self.check('--onto', 'no-such-branch'), 'no-such-branch')

    def test_a_plain_commit_after_the_review_is_refused_and_named(self):
        self.review()
        plain = self.commit_file('src/late.py', 'unreviewed\n')
        self.merge_tip('src/other.py')
        self.green()
        self.assert_review_refused(self.kept(), plain[:7])

    def test_a_merge_of_another_branch_is_refused_and_named(self):
        self.review()
        self.repo.git('branch', 'other', 'integration')
        self.commit_on('other', 'src/foreign.py', 'unreviewed\n')
        foreign = self.merge('other')
        self.merge_tip('src/other.py')
        self.green()
        self.assert_review_refused(self.kept(), foreign[:7])

    def test_a_merge_that_had_a_conflict_is_refused_and_named(self):
        self.commit_file(self.SHARED, 'ticket version\n')
        reviewed = self.head()
        self.review(reviewed)
        self.commit_on('integration', self.SHARED, 'tip version\n')
        with self.assertRaises(subprocess.CalledProcessError):
            self.merge()
        conflicted = self.commit_file_in_merge(self.SHARED, 'resolved by hand\n')
        self.merge_tip('src/other.py')
        self.green()
        self.assert_review_refused(self.kept(), conflicted[:7])

    def commit_file_in_merge(self, path, text):
        """End a stopped merge with this file as its resolution; returns the merge commit."""
        self.repo.write(path, text)
        self.repo.git('add', '--', path)
        self.repo.git('commit', '-q', '--no-edit', when=date(2026, 10, 4))
        return self.head()

    def test_a_hand_edited_merge_between_two_clean_ones_is_refused_and_named(self):
        self.review()
        self.merge_tip('src/first.py')
        self.merge_tip('src/second.py')
        self.repo.write('src/ticket.py', 'ticket work, edited in the merge\n')
        self.repo.git('add', '--', 'src/ticket.py')
        self.repo.git('commit', '-q', '--amend', '--no-edit', when=date(2026, 10, 4))
        edited = self.head()
        self.merge_tip('src/third.py')
        self.green()
        self.assert_review_refused(self.kept(), edited[:7])

    def test_a_merge_that_git_cannot_repeat_fails_with_the_reason_of_git(self):
        """The merge base's copy of a file both sides changed is gone from the object store."""
        blob = self.repo.git('rev-parse', f'{self.base}:{self.SHARED}').strip()
        self.commit_file(self.SHARED, '\n'.join(('ticket', *self.LINES[1:])) + '\n')
        self.review(self.head())
        self.merge_tip(self.SHARED, '\n'.join((*self.LINES[:-1], 'tip')) + '\n')
        self.green()
        self.assert_passes(self.kept())
        stored = self.repo.root / '.git' / 'objects' / blob[:2] / blob[2:]
        stored.chmod(0o644)   # git writes objects read-only, which stops the delete on Windows
        stored.unlink()
        self.assert_review_refused(self.kept(), blob)

    def test_a_test_file_the_merge_changed_is_not_a_failure(self):
        self.review()
        self.merge_tip(TEST_PATH, 'test v1\nanother ticket\n')
        self.green()
        self.assert_passes(self.kept())

    def test_a_test_file_changed_before_the_review_still_fails_after_a_clean_merge(self):
        self.review(self.commit_file(TEST_PATH, 'test v2\n'))
        self.merge_tip('src/other.py')
        self.green()
        lines = self.problems(self.kept())
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('Test:') and TEST_PATH in lines[0], lines)


class StatOnlyDirtyTest(CheckTestCase):
    """AC-102: `git update-index --refresh` runs before the checks, so a file that is dirty by its stat
    only (same bytes, new modification time; the line-ending case reads the same) cannot make the later
    merge refuse. The check reads git objects only, so the effect shows in the index."""

    def dirty(self):
        return self.repo.git('diff-index', 'HEAD', '--').strip()

    def test_a_file_dirty_by_its_stat_only_is_refreshed_and_a_real_edit_is_not_hidden(self):
        self.record()
        path = self.repo.root / 'src' / 'a.py'
        later = path.stat().st_mtime + 60
        write_text(path, 'code v1\n')   # the same bytes as the commit
        os.utime(path, (later, later))
        self.assertTrue(self.dirty(), 'the fixture should leave the file dirty by its stat only')
        code, out, err = self.check()
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.dirty(), '')
        write_text(path, 'code v2\n')
        self.check()
        self.assertIn('src/a.py', self.dirty())

    def test_a_locked_index_is_one_anomaly_line_and_not_a_pass(self):
        self.record()
        path = self.repo.root / 'src' / 'a.py'
        later = path.stat().st_mtime + 60
        write_text(path, 'code v1\n')   # the same bytes as the commit
        os.utime(path, (later, later))
        self.assertTrue(self.dirty(), 'the fixture should leave the file dirty by its stat only')
        (self.repo.root / '.git' / 'index.lock').write_text('', encoding='utf-8')
        assert_cli_error(self, self.check(), 'update-index')


class AdhocTicketTest(CheckTestCase):
    """AC-7: an adhoc ticket file is checked like any other ticket."""

    def setUp(self):
        super().setUp()
        code, out, err = run_cli('ticket', 'adhoc', 'a small task', '--repo', str(self.repo.root),
                                 '--home', str(self.home))
        self.assertEqual((code, err), (0, ''))
        self.ticket = Path(out.strip())
        self.assertEqual(self.ticket.parent.name, 'adhoc')

    def test_an_adhoc_ticket_passes(self):
        self.record()
        code, out, err = self.check()
        self.assertEqual((code, err), (0, ''), out)


class PrePushTest(CheckTestCase):
    """AC-47, AC-48: `check pre-push <unit folder or ad-hoc ticket>`. A unit keeps its `Reviewed:` and `Verified:`
    lines in `mr.md` (written by `mr reviewed` and `mr verified`), the light path in the ad-hoc ticket itself
    (written by `ticket reviewed` and `ticket verified`); the check passes only when both name the current head.
    Each failed line is one stdout line that starts with its label, and the exit code is 1."""

    def setUp(self):
        super().setUp()
        self.unit = self.repo.root / '.anomaly' / 'demo-unit'
        write_text(self.unit / 'stories.md', '# A unit\n')

    def unit_record(self, reviewed='head', verified='head'):
        """Write the unit's mr.md lines through `mr reviewed` and `mr verified`; 'head' means the current head."""
        head = self.repo.git('rev-parse', 'HEAD').strip()
        for action, value in (('reviewed', reviewed), ('verified', verified)):
            if value:
                code, out, err = run_cli('mr', action, str(self.unit), head if value == 'head' else value,
                                         '--repo', str(self.repo.root), '--home', str(self.home))
                self.assertEqual((code, err), (0, ''), out)

    def adhoc_record(self):
        """An ad-hoc ticket with its own Reviewed and Verified lines on the head; returns its path."""
        code, out, err = run_cli('ticket', 'adhoc', 'a small task', '--repo', str(self.repo.root),
                                 '--home', str(self.home))
        self.assertEqual((code, err), (0, ''), out)
        path = Path(out.strip())
        self.record(red=False, ticket=path)
        return path

    def push_check(self, target):
        return run_cli('check', 'pre-push', str(target), '--repo', str(self.repo.root), '--home', str(self.home))

    def move_head(self):
        """Commit after the review; returns the new head."""
        self.repo.write('src/b.py', 'code v2\n')
        return self.repo.commit(['src/b.py'], 'feat: more code', date(2026, 10, 3))

    def test_a_unit_whose_mr_md_has_reviewed_and_verified_on_the_head_passes(self):
        self.unit_record()
        code, out, err = self.push_check(self.unit)
        self.assertEqual((code, err), (0, ''), out)

    def test_an_adhoc_ticket_with_its_own_reviewed_and_verified_on_the_head_passes(self):
        path = self.adhoc_record()
        code, out, err = self.push_check(path)
        self.assertEqual((code, err), (0, ''), out)

    def test_an_adhoc_ticket_with_green_on_the_head_and_no_verified_fails_and_names_verified(self):
        """AC-7."""
        code, out, err = run_cli('ticket', 'adhoc', 'a small task', '--repo', str(self.repo.root),
                                 '--home', str(self.home))
        self.assertEqual((code, err), (0, ''), out)
        path = Path(out.strip())
        self.record(verified=None, red=False, ticket=path)
        self.ticket_cmd('green', self.code, ticket=path)
        lines = self.problems(self.push_check(path))
        self.assertEqual([line.split(':')[0] for line in lines], ['Verified'], lines)

    def test_a_missing_reviewed_or_verified_line_fails_and_names_that_line(self):
        for missing, kept in (('Reviewed', {'reviewed': None}), ('Verified', {'verified': None})):
            with self.subTest(missing=missing):
                (self.unit / 'mr.md').unlink(missing_ok=True)
                self.unit_record(**kept)
                lines = self.problems(self.push_check(self.unit))
                self.assertEqual([line.split(':')[0] for line in lines], [missing], lines)
                self.run_fix(lines[0], ref=self.code, sha=self.code)
                self.assertEqual(self.push_check(self.unit)[0], 0)

    def test_a_reviewed_line_that_is_not_a_commit_fails_and_its_fix_runs_as_printed(self):
        self.unit_record(reviewed=None)
        mr_file = self.unit / 'mr.md'
        write_text(mr_file, 'Reviewed: main\n' + mr_file.read_text(encoding='utf-8'))
        lines = self.problems(self.push_check(self.unit))
        self.assertEqual([line.split(':')[0] for line in lines], ['Reviewed'], lines)
        self.assertIn('main is not a commit id', lines[0])
        self.run_fix(lines[0], ref=self.code)
        self.assertEqual(self.push_check(self.unit)[0], 0)

    def test_a_head_that_moved_after_the_review_fails_and_names_both_stale_lines(self):
        path = self.adhoc_record()
        self.unit_record()
        head = self.move_head()
        for name, target in (('unit', self.unit), ('light path', path)):
            with self.subTest(layout=name):
                lines = self.problems(self.push_check(target))
                self.assertEqual(sorted(line.split(':')[0] for line in lines), ['Reviewed', 'Verified'], lines)
        for line in self.problems(self.push_check(self.unit)):
            self.run_fix(line, ref=head, sha=head)
        self.assertEqual(self.push_check(self.unit)[0], 0)

    def test_a_target_that_cannot_be_checked_is_an_error_not_a_failed_line(self):
        for name, target, fragment in (('unit without mr.md', self.unit, 'mr.md'),
                                       ('ticket outside the ad-hoc folder', self.ticket, 'ad-hoc ticket')):
            with self.subTest(case=name):
                assert_cli_error(self, self.push_check(target), fragment)


GOOD_STORIES = """# A unit
Sources: chat · Gathered: 2026-10-01
Why: a reason
Rules for all stories: none

## 1. As a dev, I want a, so that b.
- AC-1: first criterion
- AC-2: second criterion (verbatim chat)
Amended 2026-10-02: AC-3 withdrawn — not needed

## 2. As a dev, I want c, so that d.
- AC-3: third criterion

## Out of scope
- the thing — owner: ticket 05
"""
GOOD_DECISIONS = """- D-1: pick x. Why: simple. Source: user, 2026-10-01
- D-2: pick y. Why: cheap. Source: docs/formats.md:30 ADR?
- T-1: **term** — a meaning. Avoid: other.
Amended 2026-10-02: reworded
"""
GOOD_LOG = '2026-10-01 10:00 specify: ACs: AC-1, AC-2, AC-3; claim check passed\n'


class CheckStoriesTest(unittest.TestCase):
    """AC-8, AC-9: `check stories <folder>`. Unit API assumed: `check_stories.stories(folder)` takes a Path and
    returns `(errors, warnings)`, two lists of one-line strings. Each error names the file and the line
    (`stories.md:7: ...`) and the allowed shape."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / '.anomaly' / 'unit'
        self.folder.mkdir(parents=True)
        write_text(self.folder / 'tickets' / '05-x.md', '# 05: x\n')
        write_text(self.root / 'docs' / 'formats.md', 'x\n' * 30)
        self.put(stories=GOOD_STORIES, decisions=GOOD_DECISIONS, log=GOOD_LOG)

    def put(self, **texts):
        for key, name in (('stories', 'stories.md'), ('decisions', 'decisions.md'), ('log', 'log.md')):
            if key in texts:
                write_text(self.folder / name, texts[key])

    def stories(self):
        from anomaly_loop import check_stories
        self.assertTrue(hasattr(check_stories, 'stories'),
                        'check_stories.stories(folder) -> (errors, warnings) is missing')
        return check_stories.stories(self.folder)

    def assert_error(self, line_number, *fragments, file_name=None):
        errors, _ = self.stories()
        hits = [e for e in errors if re.search(rf':{line_number}\b', e) and (not file_name or file_name in e)]
        self.assertTrue(hits, (line_number, errors))
        for fragment in fragments:
            self.assertTrue(any(fragment in e for e in hits), (fragment, hits))

    def test_good_folder_has_no_errors_and_no_warnings(self):
        self.assertEqual(self.stories(), ([], []))

    def test_a_duplicate_ac_id_is_an_error_naming_the_line(self):
        self.put(stories=GOOD_STORIES.replace('- AC-3: third', '- AC-2: third'))
        self.assert_error(12, 'AC-2', file_name='stories.md')

    def test_an_ac_named_by_an_earlier_specify_line_but_gone_is_an_error(self):
        self.put(stories=GOOD_STORIES.replace('- AC-3: third', '- AC-4: third'))
        errors, _ = self.stories()
        self.assertTrue(any('AC-3' in e and e.startswith('log.md:1:') for e in errors), errors)

    def test_a_decision_without_source_is_an_error_with_the_allowed_shape(self):
        self.put(decisions=GOOD_DECISIONS.replace(' Source: user, 2026-10-01', ''))
        self.assert_error(1, 'Source:', file_name='decisions.md')

    def test_an_out_of_scope_line_without_owner_is_an_error_with_the_allowed_shape(self):
        for owner in ('', ' owner: ticket 05'):
            with self.subTest(owner=owner):
                self.put(stories=GOOD_STORIES.replace(' — owner: ticket 05', owner))
                self.assert_error(15, 'needs the marker', 'owner:', file_name='stories.md')

    def test_an_out_of_scope_line_whose_owner_is_a_d_n_is_an_error(self):
        for owner in (' — owner: export D-3', ' — owner: D-3'):
            with self.subTest(owner=owner):
                self.put(stories=GOOD_STORIES.replace(' — owner: ticket 05', owner))
                self.assert_error(15, 'owner:', 'D-', file_name='stories.md')

    def test_a_decision_that_leaves_an_item_out_of_scope_with_a_d_n_as_owner_is_an_error(self):
        """Adhoc 2026-10-08-fix-the-10-findings-of-the-eval-fixes-cu, AC-1 (the `owner_before_why_and_source` row)."""
        for case, line in (
                ('owner_last', '- D-3: leave xlsx out. Why: later. Source: user, 2026-10-08 — owner: D-3\n'),
                ('owner_before_why_and_source', '- D-4: leave xlsx out — owner: D-3. Why: x. Source: user\n')):
            with self.subTest(case=case):
                self.put(decisions=GOOD_DECISIONS + line)
                self.assert_error(5, 'D-', file_name='decisions.md')

    def test_a_d_n_outside_the_owner_value_of_a_decision_or_in_brackets_after_it_is_not_an_error(self):
        for case, line in (
                ('d_n_outside_the_owner_value', '- D-3: the owner: field is required, see D-2. Why: x. '
                                                'Source: user, 2026-10-08 — owner: ticket 05\n'),
                ('bracketed_d_n_after_the_owner', '- D-3: leave xlsx out. Why: later. '
                                                  'Source: user, 2026-10-08 — owner: ticket 05 (D-2)\n')):
            with self.subTest(case=case):
                self.put(decisions=GOOD_DECISIONS + line)
                self.assertEqual(self.stories(), ([], []))

    def test_a_bracketed_d_n_after_an_out_of_scope_owner_is_a_citation_not_an_error(self):
        """Adhoc 2026-10-08-check-stories-owner-must-exist, AC-1: the owners resolve, so only the bracket is tested."""
        (self.root / '.anomaly' / 'workflow-conduct').mkdir(parents=True)
        owners = (
            'owner: phase 2 `workflow-conduct` (D-11)',
            'owner: a later work unit, TODO(VK, revisit 2099-01-01) (D-5)',
            'owner: ticket 05 [D-3]',
        )
        for owner in owners:
            with self.subTest(owner=owner):
                self.put(stories=GOOD_STORIES.replace('owner: ticket 05', owner))
                self.assertEqual(self.stories(), ([], []))

    DECISION_WITH_OWNER = '- D-3: leave xlsx out. Why: later. Source: user, 2026-10-08 — owner: {}\n'

    def test_an_out_of_scope_owner_that_exists_or_carries_a_todo_key_passes(self):
        """Adhoc 2026-10-08-check-stories-owner-must-exist, AC-1: in stories.md and in decisions.md."""
        write_text(self.root / 'docs' / 'adr' / '0003-x.md', '# 3\n')
        write_text(self.folder / 'adr' / '0005-y.md', '# 5\n')
        write_text(self.root / '.anomaly' / 'adhoc' / '2026-10-08-x.md', '# x\n')
        write_text(self.root / '.anomaly' / 'workflow-conduct' / 'tickets' / '03-z.md', '# 3\n')
        owners = (
            'ticket 05',
            'ticket 03 of `workflow-conduct`',
            'ticket 3 of `.anomaly/workflow-conduct`',
            'ticket 5',
            'ticket 05, `.anomaly/unit/tickets/05-x.md`',
            'the `export` part of ticket 05',
            'ADR-0003',
            'ADR-0005',
            'workflow-conduct',
            '`.anomaly/workflow-conduct`',
            '.anomaly/unit/tickets/05-x.md',
            '`.anomaly/adhoc/2026-10-08-x.md`',
            '.anomaly/workflow-conduct/tickets/03-z.md',
            'docs/adr/0003-x.md',
            '.anomaly/unit/adr/0005-y.md',
            'phase 2 `workflow-conduct` (D-11)',
            'a later work unit, TODO(VK, revisit 2099-01-01) (D-5)',
            'tags-edit, TODO(VK, revisit 2099-01-01)',
        )
        for owner in owners:
            with self.subTest(owner=owner):
                self.put(stories=GOOD_STORIES.replace('ticket 05', owner),
                         decisions=GOOD_DECISIONS + self.DECISION_WITH_OWNER.format(owner))
                self.assertEqual(self.stories(), ([], []))

    def test_an_out_of_scope_owner_that_is_a_placeholder_a_person_a_skill_or_not_found_is_an_error(self):
        """Adhoc 2026-10-08-check-stories-owner-must-exist, AC-1: the error names the file and the line."""
        write_text(self.root / 'docs' / 'adr' / '0003-x.md', '# 3\n')
        write_text(self.root / 'README.md', '# readme\n')
        write_text(self.root / '.anomaly' / 'adhoc' / '2026-10-08-x.md', '# x\n')
        write_text(self.root / '.anomaly' / 'workflow-conduct' / 'tickets' / '03-z.md', '# 3\n')
        write_text(self.root / 'plugins' / 'anomaly' / 'skills' / 'calibrate' / 'SKILL.md', '# calibrate\n')
        owners = (
            'OWNER-NEEDED (D-3)',
            'tags-edit (D-14)',
            '`anomaly:calibrate` (D-10)',
            'VK, after phase 2 ships (D-3)',
            'ADR-0004',
            'README.md',
            '`plugins/anomaly/skills/calibrate/SKILL.md`',
            'ticket 05 of `other-unit`',
            '`workflow-conduct`, ticket 03',
            'ticket 05 of `workflow-conduct`',
            'adhoc',
            '`.anomaly/adhoc`',
            '`.anomaly/missing`',
            '',
            '`.anomaly/../docs/adr/0003-x.md`',
            str(self.root / 'docs' / 'adr' / '0003-x.md'),
        )
        for owner in owners:
            with self.subTest(owner=owner, file='stories.md'):
                self.put(stories=GOOD_STORIES.replace('ticket 05', owner), decisions=GOOD_DECISIONS)
                self.assert_error(15, 'must exist', file_name='stories.md')
            with self.subTest(owner=owner, file='decisions.md'):
                self.put(stories=GOOD_STORIES, decisions=GOOD_DECISIONS + self.DECISION_WITH_OWNER.format(owner))
                self.assert_error(5, 'must exist', file_name='decisions.md')

    def test_a_unit_is_never_its_own_owner_but_another_existing_unit_is(self):
        """Adhoc 2026-10-09-cumulative-review-fixes-eval-fixes-2, AC-1: `unit`, `.anomaly/unit` and a bare
        unit name all name the checked unit and fail; `workflow-conduct` is another unit and passes."""
        (self.root / '.anomaly' / 'workflow-conduct').mkdir(parents=True)
        for owner in ('`unit`', '`.anomaly/unit`', 'unit'):
            with self.subTest(owner=owner, file='stories.md'):
                self.put(stories=GOOD_STORIES.replace('ticket 05', owner), decisions=GOOD_DECISIONS)
                self.assert_error(15, 'must exist', file_name='stories.md')
            with self.subTest(owner=owner, file='decisions.md'):
                self.put(stories=GOOD_STORIES, decisions=GOOD_DECISIONS + self.DECISION_WITH_OWNER.format(owner))
                self.assert_error(5, 'must exist', file_name='decisions.md')
        self.put(stories=GOOD_STORIES.replace('ticket 05', '`workflow-conduct`'), decisions=GOOD_DECISIONS)
        self.assertEqual(self.stories(), ([], []))

    def test_a_bare_unit_name_of_the_checked_unit_fails_even_when_the_old_home_has_that_name(self):
        """Adhoc 2026-10-09-cumulative-review-fixes-eval-fixes-2, AC-1: `.scratch/unit` (the dropped old home)
        exists beside the checked `.anomaly/unit`; the bare name `unit` still names the checked unit."""
        (self.root / '.scratch' / 'unit').mkdir(parents=True)
        for owner in ('`unit`', 'unit'):
            with self.subTest(owner=owner):
                self.put(stories=GOOD_STORIES.replace('ticket 05', owner), decisions=GOOD_DECISIONS)
                self.assert_error(15, 'must exist', file_name='stories.md')

    def test_the_old_scratch_layout_names_no_owner(self):
        """ADR-0011, old layout dropped: a `.scratch` unit, its `issues/` and `tickets/` files and its `adr/` are no
        owner, and an `issues/` folder of a `.anomaly` unit holds no ticket."""
        write_text(self.root / '.anomaly' / 'other' / 'issues' / '01-a.md', '# 1\n')
        write_text(self.root / '.scratch' / 'old' / 'issues' / '01-a.md', '# 1\n')
        write_text(self.root / '.scratch' / 'old' / 'tickets' / '02-b.md', '# 2\n')
        write_text(self.root / '.scratch' / 'old' / 'adr' / '0007-z.md', '# 7\n')
        for owner in ('ticket 01 of `other`', 'ticket 01 of `old`', 'ticket 02 of `.scratch/old`', 'old',
                      '`.scratch/old`', '.scratch/old/issues/01-a.md', '.scratch/old/tickets/02-b.md',
                      '.scratch/old/adr/0007-z.md', 'ADR-0007'):
            with self.subTest(owner=owner):
                self.put(stories=GOOD_STORIES.replace('ticket 05', owner), decisions=GOOD_DECISIONS)
                self.assert_error(15, 'must exist', file_name='stories.md')

    def test_the_ticket_nn_in_unit_form_is_dropped(self):
        """Adhoc 2026-10-09-cumulative-review-fixes-eval-fixes-2, AC-1: only "ticket NN of `unit`" names a
        ticket of another unit; "in `unit`" fails even when that unit has the ticket, and also when the checked
        unit has ticket NN (`ticket 05`) and the named unit has not."""
        write_text(self.root / '.anomaly' / 'workflow-conduct' / 'tickets' / '03-z.md', '# 3\n')
        for owner in ('ticket 03 in `workflow-conduct`', 'ticket 03 in `.anomaly/workflow-conduct`',
                      'ticket 05 in `workflow-conduct`'):
            with self.subTest(owner=owner):
                self.put(stories=GOOD_STORIES.replace('ticket 05', owner), decisions=GOOD_DECISIONS)
                self.assert_error(15, 'must exist', file_name='stories.md')

    def test_an_owner_with_a_path_anchor_is_refused_even_when_a_folder_of_that_name_exists(self):
        """Adhoc 2026-10-09-cumulative-review-fixes-eval-fixes-2, AC-1: a Windows root or drive anchor is no
        owner on any platform. On POSIX the anchor text is one path part, so a folder with that exact name is
        made to prove the code refuses it by its text, not by a missing folder."""
        for owner in ('\\', 'C:', 'C:\\x'):
            with self.subTest(owner=owner):
                try:
                    (self.root / '.anomaly' / owner).mkdir()
                except OSError:
                    self.skipTest('the file system cannot hold a folder named ' + owner)
                self.put(stories=GOOD_STORIES.replace('ticket 05', f'`{owner}`'), decisions=GOOD_DECISIONS)
                self.assert_error(15, 'must exist', file_name='stories.md')

    def test_a_todo_key_needs_a_real_date(self):
        """Adhoc 2026-10-09-cumulative-review-fixes-eval-fixes-2, AC-1: month 13 and day 45 are no date. The
        real date `2026-11-08` passes in the pass test above."""
        for date in ('2026-13-45', '2026-02-30'):
            with self.subTest(date=date):
                owner = f'tags-edit, TODO(VK, revisit {date})'
                self.put(stories=GOOD_STORIES.replace('ticket 05', owner), decisions=GOOD_DECISIONS)
                self.assert_error(15, 'must exist', file_name='stories.md')

    def test_a_work_unit_folder_outside_the_known_layout_gets_one_layout_error(self):
        """Adhoc 2026-10-09-cumulative-review-fixes-eval-fixes-2, AC-1: a folder not at `<root>/.anomaly/<unit>`
        gets one error that names that home and not the dropped `.scratch`, not an error per owner. The copy
        names a missing unit as owner in both files, so a per-owner error would show."""
        import shutil
        from anomaly_loop import check_stories
        stray = self.root / 'unit'
        shutil.copytree(self.folder, stray)
        write_text(stray / 'stories.md', GOOD_STORIES.replace('ticket 05', '`missing-unit`'))
        write_text(stray / 'decisions.md', GOOD_DECISIONS + self.DECISION_WITH_OWNER.format('`missing-unit`'))
        errors, _ = check_stories.stories(stray)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn('.anomaly', errors[0])
        self.assertNotIn('.scratch', errors[0])

    def test_the_owner_value_ends_at_the_first_why_or_source(self):
        """Adhoc 2026-10-08-fix-the-10-findings-of-the-eval-fixes-cu, AC-1: a D-n in the Why or Source text
        after the owner is not the owner."""
        lines = (
            '- D-4: Export is out of scope \u2014 owner: ticket 05. Why: D-2 covers export. Source: user\n',
            '- D-4: Export is out of scope \u2014 owner: ticket 05. Source: D-2 follow-up. Why: cheap\n',
            '- D-5: The owner: field stays free text. Why: D-2 set it. Source: user\n',
            '- D-4: X out \u2014 owner: ticket 05. Why: its owner: D-2 said so. Source: user\n',
        )
        for line in lines:
            with self.subTest(line=line):
                self.put(decisions=GOOD_DECISIONS + line)
                errors, _ = self.stories()
                self.assertFalse([e for e in errors if 'owner' in e or 'D-' in e], errors)

    def test_oversize_files_only_warn(self):
        self.put(stories=GOOD_STORIES + 'x' * (6 * 1024), decisions=GOOD_DECISIONS + 'x' * (8 * 1024))
        errors, warnings = self.stories()
        self.assertEqual(errors, [])
        self.assertTrue(any('stories.md' in w for w in warnings), warnings)
        self.assertTrue(any('decisions.md' in w for w in warnings), warnings)

    def test_cli_exit_codes_and_output(self):
        run = lambda: run_cli('check', 'stories', str(self.folder))
        code, out, err = run()
        self.assertEqual((code, err), (0, ''), out)
        self.put(decisions=GOOD_DECISIONS.replace(' Source: user, 2026-10-01', ''))
        code, out, err = run()
        self.assertEqual((code, err), (1, ''), out)
        self.assertIn('decisions.md:1', out)
        self.put(decisions=GOOD_DECISIONS + 'x' * (8 * 1024))
        code, out, err = run()
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn('decisions.md', out)
        missing = self.folder / 'missing'
        assert_cli_error(self, run_cli('check', 'stories', str(missing)), f'anomaly: {missing}: not a folder\n')

    def test_the_adr_folder_port_names_the_folder_where_an_adr_owner_is_found(self):
        """AC-10, through the CLI: a profile `adr_folder: decisions/` makes `ADR-0003` resolve to
        `decisions/0003-*.md` and not to `docs/adr/0003-*.md`; the `adr/` of a unit folder is searched too.
        The core default `docs/adr/` is covered by the pass and fail tests above."""
        home = self.root / 'home'
        home.mkdir()
        write_text(home / 'profile.md', '---\nadr_folder: decisions/\n---\n')
        write_text(self.root / 'docs' / 'adr' / '0003-x.md', '# 3\n')
        write_text(self.folder / 'adr' / '0005-y.md', '# 5\n')

        def check(owner):
            self.put(stories=GOOD_STORIES.replace('ticket 05', owner), decisions=GOOD_DECISIONS)
            return run_cli('check', 'stories', str(self.folder), '--home', str(home))

        code, out, err = check('ADR-0003')
        self.assertEqual((code, err), (1, ''), out)
        self.assertIn('must exist', out)
        write_text(self.root / 'decisions' / '0003-z.md', '# 3\n')
        for owner in ('ADR-0003', 'decisions/0003-z.md', 'ADR-0005'):
            with self.subTest(owner=owner):
                code, out, err = check(owner)
                self.assertEqual((code, err), (0, ''), out)

    def test_the_adr_folder_of_the_override_file_of_the_folders_repo_is_read_from_another_working_folder(self):
        """AC-13: the `adr_folder` is only in `<home>/repos/<repo>.md` of the repo that holds the unit folder, and the
        command runs from a working folder in another repository, so only the folder it checks names the repo."""
        repo = GitFixture(self.root)
        home = self.root / 'home'
        write_text(home / 'repos' / f'{self.root.name}.md', '---\nadr_folder: decisions/\n---\n')
        write_text(repo.root / 'decisions' / '0003-z.md', '# 3\n')
        self.put(stories=GOOD_STORIES.replace('ticket 05', 'ADR-0003'), decisions=GOOD_DECISIONS)
        code, out, err = run_cli('check', 'stories', str(self.folder), '--home', str(home))
        self.assertEqual((code, err), (0, ''), out)

    def test_an_adr_folder_outside_the_repo_falls_back_to_the_core_folder(self):
        """ADR-0017's accepted risk: an absolute, `..`, `.` or URL value names no folder of the repo, so the
        lookup uses the core folder `docs/adr`; a relative value is normalized (no slash, no `./`)."""
        from anomaly_loop import check_stories
        for value, folder in (('/abs/adr', 'docs/adr'), ('../adr', 'docs/adr'), ('.', 'docs/adr'),
                              ('https://wiki.example/adr', 'docs/adr'), ('docs/adr/', 'docs/adr'),
                              ('./docs/adr', 'docs/adr'), ('decisions/', 'decisions')):
            with self.subTest(value=value):
                self.assertEqual(check_stories.adr_folder_path(value), folder)

    def test_a_specify_line_without_the_ids_shape_is_an_error_naming_the_shape(self):
        self.put(log=GOOD_LOG + '2026-10-02 10:00 specify: ACs: AC-1, AC-2 claim check passed\n')
        self.assert_error(2, 'ACs: AC-1, AC-2, …;', file_name='log.md')

    def test_a_specify_line_that_log_line_rejects_is_not_read(self):
        """The log.md line reader is log.LINE: a line with no `<YYYY-MM-DD HH:MM>` time names no AC and has no shape
        to check, so neither the gone AC-9 nor the missing ids are errors."""
        self.put(log=GOOD_LOG + 'yesterday 10:00 specify: ACs: AC-9; claim check passed\n'
                                'yesterday 11:00 specify: no ids here\n')
        self.assertEqual(self.stories(), ([], []))

    def test_a_missing_stories_file_is_an_error_and_missing_decisions_and_log_are_empty(self):
        (self.folder / 'stories.md').unlink()
        errors, _ = self.stories()
        self.assertEqual(len(errors), 1, errors)
        self.assertTrue(errors[0].startswith('stories.md: '), errors)
        self.put(stories=GOOD_STORIES)
        (self.folder / 'decisions.md').unlink()
        (self.folder / 'log.md').unlink()
        self.assertEqual(self.stories(), ([], []))

    def test_the_shapes_in_the_errors_are_the_text_of_formats_md(self):
        from anomaly_loop import check_slice, check_stories
        from tests.fixtures import PLUGIN
        formats = (PLUGIN / 'docs' / 'formats.md').read_text(encoding='utf-8')
        shapes = {name: value for module in (check_slice, check_stories)
                  for name, value in vars(module).items() if name.endswith('_SHAPE')}
        self.assertGreaterEqual(len(shapes), 10)
        for name, shape in shapes.items():
            with self.subTest(name=name):
                self.assertIn(shape, formats)

    def test_a_stories_file_of_exactly_6_kb_does_not_warn(self):
        size = len(GOOD_STORIES.encode('utf-8'))
        self.put(stories=GOOD_STORIES + 'x' * (6 * 1024 - size))
        self.assertEqual((self.folder / 'stories.md').stat().st_size, 6 * 1024)
        self.assertEqual(self.stories(), ([], []))

    def test_an_ac_line_may_carry_one_of_the_four_proof_kind_tags_or_none(self):
        """AC-9: `- AC-n [behaviour|look|measure|docs]: ...` and an untagged line are accepted. A tag the line
        reader skipped would leave AC-3 gone, which log.md:1 names, so a clean result also proves the id is read."""
        for tag in ('behaviour', 'look', 'measure', 'docs'):
            with self.subTest(tag=tag):
                self.put(stories=GOOD_STORIES.replace('- AC-3: third', f'- AC-3 [{tag}]: third'))
                self.assertEqual(self.stories(), ([], []))

    def test_an_ac_line_with_another_bracket_word_is_an_error_naming_the_line_and_the_four_words(self):
        """AC-9: any other word, or a tag of another shape, is refused with the stories.md line and every allowed
        word named. The line still counts as AC-3, so log.md:1 does not name AC-3 as gone."""
        for start in ('- AC-3 [looks]:', '- AC-3 [test]:', '- AC-3 [Behaviour]:', '- AC-3 [look][docs]:',
                      '- AC-3 [look] :', '- AC-3[look]:', '- AC-3 look:'):
            with self.subTest(start=start):
                self.put(stories=GOOD_STORIES.replace('- AC-3:', start))
                self.assert_error(12, 'behaviour', 'look', 'measure', 'docs', file_name='stories.md')
                self.assertFalse([e for e in self.stories()[0] if e.startswith('log.md:1:')])

    def cite_decisions(self, text, lines=10, name='src/mod.py'):
        """A repo file `name` of `lines` lines (`line 1`, `line 2`, ...) and a decisions.md of one `- D-1:` line
        holding `text`; returns the warnings."""
        write_text(self.root / name, ''.join(f'line {n}\n' for n in range(1, lines + 1)))
        self.put(decisions=f'- D-1: {text}\n')
        errors, warnings = self.stories()
        self.assertEqual(errors, [])
        return warnings

    def test_a_cite_to_a_missing_file_or_a_short_name_not_at_the_root_is_a_warning_naming_the_d_n_and_the_cite(self):
        """AC-13: the path is read from the repo root (`self.root`)."""
        write_text(self.root / 'pkg' / 'check.py', 'x\n' * 10)
        for cite in ('src/gone.py:3', 'check.py:3'):
            with self.subTest(cite=cite):
                self.put(decisions=f'- D-1: see {cite}. Why: x. Source: user\n')
                _, warnings = self.stories()
                self.assertTrue(any('D-1' in w and cite in w for w in warnings), warnings)

    def test_a_cite_past_the_end_of_the_file_is_a_warning(self):
        """AC-14; line 0 is no line, so it warns the same way."""
        for cite in ('src/mod.py:11', 'src/mod.py:0'):
            with self.subTest(cite=cite):
                warnings = self.cite_decisions(f'see {cite}. Why: x. Source: user')
                self.assertTrue(any('D-1' in w and cite in w for w in warnings), warnings)

    def test_a_bare_number_after_a_cite_to_a_missing_file_does_not_repeat_the_warning(self):
        warnings = self.cite_decisions('see src/gone.py:3 and :5. Why: x. Source: user')
        self.assertEqual(len(warnings), 1, warnings)

    def test_a_bare_colon_number_after_a_path_cite_is_checked_against_the_last_full_path_cite_before_it(self):
        """AC-15."""
        write_text(self.root / 'src' / 'other.py', 'x\n' * 50)
        warnings = self.cite_decisions('see src/other.py:40 and :45, then src/mod.py:3 and :11. Why: x. Source: user')
        self.assertTrue(any(':11' in w for w in warnings), warnings)
        self.assertFalse(any(':45' in w for w in warnings), warnings)

    def test_a_backticked_token_right_before_a_cite_not_within_2_lines_is_a_warning(self):
        """AC-16 (amended): the token is directly followed by ` (` and the cite; exact text, case included."""
        write_text(self.root / 'src' / 'mod.py', ''.join(f'line {n}\n' for n in range(1, 21)) + 'def wave_step():\n')
        for case, text in (
                ('far', '`wave_step` (`src/mod.py:3`)'),
                ('case_differs', '`Wave_Step` (`src/mod.py:21`)'),
                ('bare', 'src/mod.py:21, `wave_step` (`:3`)')):
            with self.subTest(case=case):
                self.put(decisions=f'- D-1: calls {text}. Why: x. Source: user\n')
                _, warnings = self.stories()
                self.assertTrue(any('D-1' in w and 'src/mod.py:' in w for w in warnings), warnings)

    def test_a_cite_after_a_host_prefix_is_skipped_and_a_bare_number_after_it_is_not_checked(self):
        """D-19: a cite after `://` or `@` is no repo path; a bare `:NN` after it has no full path cite to follow."""
        for case, text in (
                ('scheme', 'see https://host/src/gone.py:3. Why: x. Source: user'),
                ('at', 'see git@host/src/gone.py:3. Why: x. Source: user'),
                ('bare_after_host', 'see src/mod.py:3, https://example.com/b.py:9 :99. Why: x. Source: user')):
            with self.subTest(case=case):
                self.assertEqual(self.cite_decisions(text), [])

    def test_a_token_after_a_cite_is_not_checked(self):
        """AC-16 (amended)."""
        warnings = self.cite_decisions('see `src/mod.py:3` for `wave_step`. Why: x. Source: user')
        self.assertEqual(warnings, [])

    def test_a_line_that_names_a_commit_hash_has_none_of_its_cites_checked(self):
        """AC-17 (amended): 7 to 40 hex characters; the whole `- D-n:` line is skipped."""
        for hash_ in ('716cffc', 'a' * 40):
            with self.subTest(hash=hash_):
                warnings = self.cite_decisions(f'see src/gone.py:3 and src/mod.py:99. Source: {hash_}:src/mod.py:99')
                self.assertEqual(warnings, [])

    def test_a_hex_word_shorter_than_7_characters_does_not_skip_the_line(self):
        """AC-17 (amended)."""
        warnings = self.cite_decisions('see src/mod.py:99, beef. Why: x. Source: user')
        self.assertTrue(any('src/mod.py:99' in w for w in warnings), warnings)

    def test_an_indented_amended_line_is_not_checked(self):
        """AC-17."""
        write_text(self.root / 'src' / 'mod.py', 'x\n' * 10)
        self.put(decisions='- D-1: pick x. Why: y. Source: user\n  Amended 2026-10-02: was src/mod.py:99\n')
        self.assertEqual(self.stories(), ([], []))

    def test_a_cite_to_an_existing_line_with_a_token_within_2_lines_gives_no_warning(self):
        """AC-18: the token sits on the cited line, 2 lines before it and 2 lines after it."""
        write_text(self.root / 'src' / 'mod.py', 'a\nb\nc\ndef wave_step():\nd\ne\nf\n')
        for cite_line in (2, 4, 6):
            with self.subTest(cite_line=cite_line):
                self.put(decisions=f'- D-1: `wave_step` (`src/mod.py:{cite_line}`). Why: x. Source: user\n')
                self.assertEqual(self.stories(), ([], []))
        self.put(decisions='- D-1: see src/mod.py:7 and src/mod.py:1. Why: x. Source: user\n')
        self.assertEqual(self.stories(), ([], []))

    ORIGIN = 'Origin: design tool · version 12 · saved 2026-12-19\n'
    A_LINE = 'Reference: reference/a.png — the screen; values: reference/canvas/a.html\n'

    def put_references(self, text=None, files=('reference/a.png', 'reference/canvas/a.html'), named_by_ac=True):
        """A unit that names `reference/a.png` in AC-1 (unless `named_by_ac` is False), with the given files
        on disk and `references.md` (none when `text` is None)."""
        for name in files:
            write_text(self.folder / name, 'x')
        if named_by_ac:
            self.put(stories=GOOD_STORIES.replace('first criterion', 'first criterion, see `reference/a.png`'))
        if text is not None:
            write_text(self.folder / 'references.md', text)

    def reference_errors(self, *fragments):
        errors, _ = self.stories()
        self.assertTrue(errors, 'no error')
        for fragment in fragments:
            self.assertTrue(any(fragment in e for e in errors), (fragment, errors))

    def test_an_ac_naming_a_missing_reference_file_is_an_error_naming_the_ac_and_the_path(self):
        for case, text in (('without_references_md', None), ('with_references_md', self.ORIGIN + self.A_LINE)):
            with self.subTest(case=case):
                self.put_references(text, files=())
                errors, _ = self.stories()
                self.assertTrue([e for e in errors if 'AC-1' in e and 'reference/a.png' in e], errors)

    def test_an_ac_naming_a_reference_path_that_leaves_the_unit_folder_is_refused_like_a_missing_file(self):
        write_text(self.root / '.anomaly' / 'outside.md', 'x')
        write_text(self.folder / 'reference' / 'keep.txt', 'x')
        self.put(stories=GOOD_STORIES.replace('first criterion', 'first criterion, see `reference/../../outside.md`'))
        errors, _ = self.stories()
        self.assertTrue([e for e in errors if 'AC-1' in e and 'outside.md' in e], errors)

    def test_a_reference_with_its_files_named_by_an_ac_passes_with_and_without_references_md(self):
        self.put_references(None)
        self.assertEqual(self.stories(), ([], []))
        self.put_references(self.ORIGIN + self.A_LINE)
        self.assertEqual(self.stories(), ([], []))

    def test_a_backticked_folder_or_a_span_with_other_text_is_not_a_reference_path(self):
        self.put(stories=GOOD_STORIES.replace('first criterion', 'first criterion in `reference/` and `explore/` '
                                              'and `Reference: reference/x.png — a screen`'))
        self.assertEqual(self.stories(), ([], []))

    def test_a_reference_line_named_by_no_ac_and_no_out_of_scope_line_is_an_error_naming_the_file(self):
        self.put_references(self.ORIGIN + self.A_LINE, named_by_ac=False)
        self.reference_errors('references.md', 'reference/a.png')

    def test_a_reference_line_named_only_by_an_out_of_scope_line_with_an_owner_passes(self):
        self.put_references(self.ORIGIN + self.A_LINE, named_by_ac=False)
        self.put(stories=GOOD_STORIES.replace('the thing', 'the thing `reference/a.png`'))
        self.assertEqual(self.stories(), ([], []))

    def test_a_reference_line_named_only_by_an_out_of_scope_line_without_an_owner_is_an_error(self):
        self.put_references(self.ORIGIN + self.A_LINE, named_by_ac=False)
        self.put(stories=GOOD_STORIES.replace('the thing', 'the thing `reference/a.png`').replace(' — owner: ticket 05', ''))
        self.reference_errors('references.md', 'named by no AC')

    def test_a_line_of_no_known_shape_is_an_error_naming_its_line_number(self):
        self.put_references(self.ORIGIN + 'some notes\n' + self.A_LINE)
        self.reference_errors('references.md:2')
        self.put_references(self.ORIGIN + 'Reference:reference/a.png — x\n')
        self.reference_errors('references.md:2', 'no known shape')

    def test_an_origin_line_missing_a_field_is_a_line_of_no_known_shape(self):
        self.put_references('Origin: design tool · saved 2026-12-19\n' + self.A_LINE)
        self.reference_errors('references.md:1', 'no known shape')

    def test_an_origin_line_with_no_version_is_a_line_of_a_known_shape(self):
        self.put_references('Origin: x · no version · saved 2026-12-19\n' + self.A_LINE)
        self.assertEqual(self.stories(), ([], []))

    def test_a_reference_line_with_no_text_part_is_a_line_of_no_known_shape(self):
        self.put_references(self.ORIGIN + 'Reference: reference/a.png\n')
        self.reference_errors('references.md:2', 'no known shape')

    def test_references_none_with_a_reference_line_refuses_the_file(self):
        self.put_references('References: none\n' + self.ORIGIN + self.A_LINE)
        self.reference_errors('references.md')

    def test_a_reference_line_above_any_origin_line_is_an_error_naming_its_line_number(self):
        self.put_references('\n' + self.A_LINE + self.ORIGIN + 'Reference: reference/b.png — other\n')
        self.reference_errors('references.md:2')

    def test_an_origin_line_with_no_reference_line_under_it_is_an_error_naming_its_line_number(self):
        for case, text, fragment in (('at_the_end', self.ORIGIN + self.A_LINE + self.ORIGIN, 'references.md:3'),
                                     ('before_another_origin', self.ORIGIN + self.ORIGIN + self.A_LINE, 'references.md:1')):
            with self.subTest(case=case):
                self.put_references(text)
                self.reference_errors(fragment)

    def test_a_reference_line_with_no_file_is_an_error_naming_its_line_number(self):
        self.put_references(self.ORIGIN + 'Reference: — the screen\n')
        self.reference_errors('references.md:2', 'has no file')

    def test_a_reference_line_whose_file_is_missing_is_an_error_naming_the_file_whoever_names_it(self):
        line = 'Reference: reference/b.png — other\n'
        for case, named_by_ac in (('named_by_an_ac', True), ('named_only_by_out_of_scope', False)):
            with self.subTest(case=case):
                self.put_references(self.ORIGIN + line, files=(), named_by_ac=named_by_ac)
                text = GOOD_STORIES.replace('the thing', 'the thing `reference/b.png`')
                if named_by_ac:
                    text = text.replace('first criterion', 'first criterion, see `reference/b.png`')
                self.put(stories=text)
                self.reference_errors('reference/b.png')

    def test_a_values_file_that_is_missing_is_an_error_naming_the_file(self):
        self.put_references(self.ORIGIN + self.A_LINE, files=('reference/a.png',))
        self.reference_errors('reference/canvas/a.html')

    def test_references_none_alone_passes(self):
        write_text(self.folder / 'references.md', 'References: none\n')
        self.assertEqual(self.stories(), ([], []))


def slice_ticket(number, covers='AC-1', blocked='none', status='ready-for-agent', key='no-ticket',
                 tests='unit tests', body='', key_line='Key', size='~200 lines'):
    """A ticket whose lines sit at fixed numbers: Covers 3, Blocked by 4, Status 5, key line 6, Tests 7.
    The key line is `Key:` unless `key_line` names another. The `Size:` line follows the body, so the body's
    line numbers stay; it reads `Size: <size>`, and `size=None` leaves it out."""
    text = (f'# {number}: A ticket\n\nCovers: {covers}\nBlocked by: {blocked}\nStatus: {status}\n'
            f'{key_line}: {key}\nTests: {tests}\n{body}')
    if size is None:
        return text
    return f'{text}{"" if text.endswith("\n") else "\n"}Size: {size}\n'


class CheckSliceTest(unittest.TestCase):
    """AC-10, AC-11: `check slice <work-unit folder>`. Unit API assumed: `check_slice.slice(folder)` takes a Path
    and returns `(errors, warnings)` as `check_stories.stories` does. Each error starts `<file>:<line>:` and names
    the allowed shape or values in brackets. Story ACs are the `- AC-<n>:` lines of stories.md."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve() / 'unit'
        write_text(self.folder / 'stories.md', GOOD_STORIES)
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2'))
        self.put('02-second', slice_ticket('02', covers='AC-3', blocked='01 (uses its code)', status='done'))
        self.put('03-third', slice_ticket('03', covers='none', status='ready-for-human (needs a key)'))

    def put(self, slug, text):
        write_text(self.folder / 'tickets' / f'{slug}.md', text)

    def slice(self):
        from anomaly_loop import check_slice
        self.assertTrue(hasattr(check_slice, 'slice'), 'check_slice.slice(folder) -> (errors, warnings) is missing')
        return check_slice.slice(self.folder)

    def assert_error(self, prefix, *fragments):
        errors, _ = self.slice()
        hits = [e for e in errors if re.match(rf'(tickets/)?{re.escape(prefix)}', e)]
        self.assertTrue(hits, (prefix, errors))
        for fragment in fragments:
            self.assertTrue(any(fragment in e for e in hits), (fragment, hits))

    def test_a_clean_set_with_a_covers_none_ticket_has_no_errors_and_no_warnings(self):
        self.assertEqual(self.slice(), ([], []))

    def test_a_story_ac_in_no_covers_line_is_an_error_naming_the_story_line(self):
        self.put('02-second', slice_ticket('02', covers='none', blocked='01 (uses its code)'))
        self.assert_error('stories.md:12:', 'AC-3', 'Covers:')

    def test_each_missing_ticket_line_is_an_error_naming_the_file_and_the_allowed_values(self):
        for key, fragment in (('Status', 'ready-for-agent'), ('Blocked by', '01 (<reason>), 03 (<reason>)'), ('Covers', 'none'),
                              ('Tests', 'Tests:'), ('Key', 'no-ticket')):
            with self.subTest(key=key):
                text = slice_ticket('01', covers='AC-1, AC-2')
                self.put('01-first', ''.join(l for l in text.splitlines(True) if not l.startswith(f'{key}:')))
                self.assert_error('01-first.md:', f'{key}:', fragment, '(')
                self.put('01-first', text)

    def test_a_status_outside_the_triage_words_and_run_states_is_an_error_listing_them(self):
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', status='wip'))
        self.assert_error('01-first.md:5:', 'ready-for-agent', 'ready-for-human', 'in-progress', 'done')

    def test_a_blocker_with_no_ticket_file_is_an_error_on_the_blocked_by_line(self):
        self.put('03-third', slice_ticket('03', covers='none', blocked='09 (uses its code)'))
        self.assert_error('03-third.md:4:', '09')

    def test_a_blocker_cycle_is_an_error_naming_the_tickets(self):
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', blocked='02 (uses its code)'))
        errors, _ = self.slice()
        hits = [e for e in errors if 'cycle' in e]
        self.assertTrue(hits, errors)
        self.assertTrue(any('01' in e and '02' in e for e in hits), hits)
        self.assertTrue(all(re.match(r'(tickets/)?\d\d-\w+\.md:4:', e) for e in hits), hits)

    def test_a_path_with_a_line_number_in_the_body_is_an_error_naming_the_line(self):
        for case, body, cite in (
                ('path', '\nSee plugins/anomaly/anomaly_loop/check.py:42 for it.\n', 'check.py:42'),
                ('dotted_file_name', '\nSee app.module.ts:5 for it.\n', 'app.module.ts:5'),
                ('after_host_and_port', '\nServe it on https://example.com:8080, see check.py:42.\n', 'check.py:42'),
                ('known_host_suffix', '\nSee notes.org:12 for it.\n', 'notes.org:12')):
            with self.subTest(case=case):
                self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body=body))
                self.assert_error('01-first.md:9:', cite, 'path')

    def test_a_reuse_line_of_path_and_symbol_passes_and_one_with_a_path_anchor_is_refused(self):
        """ticket-reuse-line: `Reuse: <path> (<symbol>)` is no anchor; `<path>:NN` in it is."""
        body = '\nTouches: a/new.py\nReuse: plugins/anomaly/anomaly_loop/check.py (line_anchor)\n'
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body=body))
        self.assertEqual(self.slice(), ([], []))
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body=body.replace(' (line_anchor)', ':42')))
        self.assert_error('01-first.md:10:', 'check.py:42', 'path')

    def test_a_host_and_port_after_a_scheme_or_an_at_sign_is_not_a_path_with_a_line_number(self):
        for host in ('https://example.com:8080', 'postgres://db.internal:5432', 'user@example.co.uk:443'):
            with self.subTest(host=host):
                self.put('01-first', slice_ticket('01', covers='AC-1, AC-2',
                                                  body=f'\nServe it on {host} for the demo.\n'))
                self.assertEqual(self.slice(), ([], []))

    def test_line_anchor_is_linear_on_a_very_long_line_and_keeps_its_anchors(self):
        """Adhoc 2026-10-08-fix-the-10-findings-of-the-eval-fixes-cu, AC-1: the time grows about 8x for 8x the
        input (16000 vs 128000 repeats of the unit, ratio under 24), on a run of `a.a/` and on a run of `-`."""
        from anomaly_loop import check_slice

        def best(text):
            times = []
            for _ in range(3):
                started = time.perf_counter()
                check_slice.line_anchor(text)
                times.append(time.perf_counter() - started)
            return min(times)

        for unit in ('a.a/', '-'):
            with self.subTest(unit=repr(unit)):
                small, large = best(unit * 16000), best(unit * 128000)
                self.assertLess(large / small, 24, (small, large))
        self.assertIsNone(check_slice.line_anchor('-' * 16000))
        self.assertTrue(check_slice.line_anchor('see .eslintrc.js:4').group(0).endswith('eslintrc.js:4'))
        self.assertTrue(check_slice.line_anchor('/abs/p.py:9').group(0).endswith('p.py:9'))
        self.assertIsNone(check_slice.line_anchor('https://example.com/x/check.py:42'))

    def test_an_oversize_ticket_only_warns(self):
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body='x' * (5 * 1024)))
        errors, warnings = self.slice()
        self.assertEqual(errors, [])
        self.assertTrue(any('01-first.md' in w for w in warnings), warnings)

    def size_warnings(self, **ticket):
        self.put('01-first', slice_ticket('01', covers=ticket.pop('covers', 'AC-1, AC-2'), **ticket))
        errors, warnings = self.slice()
        self.assertEqual(errors, [])
        return [w for w in warnings if '01-first.md' in w]

    def test_a_size_outside_the_band_with_no_reason_a_missing_size_line_or_another_shape_only_warns(self):
        """AC-21, AC-22, D-11: a reason on the line allows an out-of-band number; every case is a warning."""
        for size in ('~99 lines', '~401 lines'):
            with self.subTest(size=size):
                mine = self.size_warnings(size=size)
                self.assertEqual(len(mine), 1, mine)
                self.assertIn(f'01-first.md: Size {size.split(" ")[0]} lines is outside 100-400, with no reason', mine[0])
        for size in ('~100 lines', '~400 lines', '~60 lines — spike, must run first'):
            with self.subTest(size=size):
                self.assertEqual(self.size_warnings(size=size), [])
        mine = self.size_warnings(size=None)
        self.assertEqual(len(mine), 1, mine)
        self.assertIn('01-first.md: no Size line', mine[0])
        for size in ('200 lines', '~200', 'big'):
            with self.subTest(size=size):
                mine = self.size_warnings(size=size)
                self.assertEqual(len(mine), 1, mine)
                self.assertIn("01-first.md: Size line is not '~<n> lines'", mine[0])

    def test_a_ready_for_human_or_all_docs_or_look_ticket_has_no_size_warning_and_a_covers_none_ticket_has(self):
        """AC-23 and the Amended line of 2026-12-10: zero covered ACs is not all docs."""
        write_text(self.folder / 'stories.md', GOOD_STORIES.replace('- AC-1:', '- AC-1 [docs]:')
                   .replace('- AC-2:', '- AC-2 [look]:'))
        for case, ticket in (('human', dict(status='ready-for-human (needs a key)', covers='AC-1, AC-2, AC-3')),
                             ('docs and look', dict(covers='AC-1, AC-2'))):
            for size in (None, '~20 lines', 'big'):
                with self.subTest(case=case, size=size):
                    self.assertEqual(self.size_warnings(size=size, **ticket), [])
        mixed = self.size_warnings(size=None, covers='AC-1, AC-2, AC-3')
        self.assertEqual(len(mixed), 1, mixed)
        self.put('04-fourth', slice_ticket('04', covers='AC-1, AC-2', status='done'))
        none = self.size_warnings(size=None, covers='none')
        self.assertEqual(len(none), 1, none)
        self.assertIn('no Size line', none[0])

    def test_the_size_warning_leaves_copied_blocks_out_of_the_count_and_says_so(self):
        """AC-11, AC-12 (with the Amended line of AC-11): copied D-n and T-n blocks, AC lines and the Amended
        lines under them are not counted."""
        filler = 'x' * 2700
        copied = (f'\n- D-3: {filler}. Why: y.\n  Amended 2026-10-12: {filler}.\n'
                  f'- T-2: {filler}.\n  Amended 2026-10-12: {filler}.\n'
                  f'- [ ] AC-1 [behaviour]: {filler}.\nAmended 2026-10-12: {"x" * 5200}.\n')
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body=copied))
        self.assertGreater((self.folder / 'tickets' / '01-first.md').stat().st_size, 5 * 1024)
        self.assertEqual(self.slice(), ([], []))
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body=copied + '\n' + 'x' * (5 * 1024)))
        errors, warnings = self.slice()
        self.assertEqual(errors, [])
        mine = [w for w in warnings if '01-first.md' in w]
        self.assertEqual(len(mine), 1, warnings)
        self.assertIn('copied', mine[0])
        self.assertIn('not counted', mine[0])

    def test_cli_exit_codes_and_output(self):
        run = lambda: run_cli('check', 'slice', str(self.folder))
        code, out, err = run()
        self.assertEqual((code, err), (0, ''), out)
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body='x' * (5 * 1024)))
        code, out, err = run()
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn('warning: ', out)
        lines = out.splitlines()
        plan = ('at the start: ', 'after ', 'critical path:')
        first_plan = next((i for i, l in enumerate(lines) if l.startswith('at the start: ')), None)
        self.assertIsNotNone(first_plan, out)
        self.assertLess(max(i for i, l in enumerate(lines) if l.startswith('warning: ')), first_plan, out)
        self.assertTrue(lines[-1].startswith('slice check passed'), out)
        self.assertLess(max(i for i, l in enumerate(lines) if l.startswith(plan)), len(lines) - 1, out)
        self.put('03-third', slice_ticket('03', covers='none', blocked='09 (uses its code)'))
        code, out, err = run()
        self.assertEqual((code, err), (1, ''), out)
        self.assertIn('03-third.md:4:', out)
        self.assertFalse([l for l in out.splitlines() if l.startswith(plan)], out)

    def plan_output(self):
        """Every stdout line that is not a warning or the passed line."""
        code, out, err = run_cli('check', 'slice', str(self.folder))
        self.assertEqual((code, err), (0, ''), out)
        return [l for l in out.splitlines() if not l.startswith(('warning: ', 'slice check passed'))]

    def assert_plan(self, start, after, waits, critical):
        """The four parts in this order; the `after` lines in the order given, the order of the `waits for` lines
        is free."""
        lines = self.plan_output()
        split = 1 + len(after)
        self.assertEqual([lines[:1], lines[1:split], sorted(lines[split:-1]), lines[-1:]],
                         [[start], after, sorted(waits), [critical]], lines)

    def test_the_plan_lists_one_line_per_set_of_one_two_or_three_blockers_and_a_shared_file_alone_makes_no_wait(self):
        """02 and 03 list the same file and share no seam helper."""
        same_file = 'Touches: skills/x.md\n'
        write_text(self.folder / 'seams.md', '- parser · `src/parser.py` (`parse`) · replaces nothing (ticket 01)\n')
        self.put('02-second', slice_ticket('02', covers='AC-3', blocked='01 (uses its code)', status='done',
                                           body=same_file))
        self.put('03-third', slice_ticket('03', covers='none', blocked='01 (uses its code)', body=same_file))
        self.put('04-fourth', slice_ticket('04', covers='none', blocked='01 (uses its code)'))
        self.put('05-fifth', slice_ticket(
            '05', covers='none', blocked='01 (uses its code), 02 (uses its code), 03 (uses its code)'))
        self.put('06-sixth', slice_ticket('06', covers='none', blocked='02 (uses its code), 03 (uses its code)'))
        self.assert_plan('at the start: 01',
                         ['after 01: 02, 03, 04', 'after 02 and 03: 06', 'after 01, 02 and 03: 05'],
                         [], 'critical path: 01 → 02 → 05 (3 of 6 tickets)')

    def test_a_pair_with_shared_helpers_and_no_blocker_chain_gets_one_waits_line_naming_them_in_ledger_order(self):
        """01, 02 and 03 share `cache` and are ordered by blockers, 01 and 03 only through 02. 04 and 05 share two
        helpers, `parser` through two owner files, and have chains of one length."""
        write_text(self.folder / 'seams.md',
                   '- writer · `src/writer.py` (`write`) · replaces nothing (ticket 01)\n'
                   '- parser · `src/parser.py` (`parse`), `src/lexer.py` (`lex`) · replaces nothing (ticket 01)\n'
                   '- cache · `src/cache.py` (`get`) · replaces nothing (ticket 01)\n')
        cache = 'Touches: src/cache.py\n'
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body=cache))
        self.put('02-second', slice_ticket('02', covers='AC-3', blocked='01 (uses its code)', body=cache))
        self.put('03-third', slice_ticket('03', covers='none', blocked='02 (uses its code)', body=cache))
        self.put('04-fourth', slice_ticket('04', covers='none', blocked='01 (uses its code)',
                                           body='Touches: src/parser.py, src/writer.py\n'))
        self.put('05-fifth', slice_ticket('05', covers='none', blocked='01 (uses its code)',
                                          body='Touches: src/lexer.py, src/writer.py\n'))
        self.assert_plan('at the start: 01', ['after 01: 02, 04, 05', 'after 02: 03'],
                         ['05 waits for 04 (same helper: writer, parser)'],
                         'critical path: 01 → 02 → 03 (3 of 5 tickets)')

    def test_the_ticket_with_the_longer_blocker_chain_waits_even_when_its_number_is_lower(self):
        write_text(self.folder / 'seams.md', '- parser · `src/parser.py` (`parse`) · replaces nothing (ticket 01)\n')
        parser = 'Touches: src/parser.py\n'
        (self.folder / 'tickets' / '03-third.md').unlink()
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', blocked='05 (uses its code)', body=parser))
        self.put('02-second', slice_ticket('02', covers='AC-3', body=parser))
        self.put('05-fifth', slice_ticket('05', covers='none'))
        self.assert_plan('at the start: 02, 05', ['after 05: 01'], ['01 waits for 02 (same helper: parser)'],
                         'critical path: 05 → 01 (2 of 3 tickets)')

    def test_on_equal_blocker_chains_the_ticket_with_the_shorter_chain_behind_it_waits(self):
        write_text(self.folder / 'seams.md', '- parser · `src/parser.py` (`parse`) · replaces nothing (ticket 01)\n')
        parser = 'Touches: src/parser.py\n'
        (self.folder / 'tickets' / '01-first.md').unlink()
        self.put('02-second', slice_ticket('02', covers='AC-1, AC-2', body=parser))
        self.put('03-third', slice_ticket('03', covers='AC-3', body=parser))
        self.put('04-fourth', slice_ticket('04', covers='none', blocked='03 (uses its code)'))
        self.assert_plan('at the start: 02, 03', ['after 03: 04'], ['02 waits for 03 (same helper: parser)'],
                         'critical path: 03 → 04 (2 of 3 tickets)')

    def test_a_critical_path_tie_goes_to_the_lower_numbers_and_a_one_ticket_unit_is_one_of_one(self):
        """AC-8."""
        self.put('02-second', slice_ticket('02', covers='AC-3', blocked='01 (uses its code)'))
        self.put('03-third', slice_ticket('03', covers='none', blocked='01 (uses its code)'))
        self.assertIn('critical path: 01 → 02 (2 of 3 tickets)', self.plan_output())
        (self.folder / 'tickets' / '02-second.md').unlink()
        (self.folder / 'tickets' / '03-third.md').unlink()
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2, AC-3'))
        self.assertEqual(self.plan_output()[-1], 'critical path: 01 (1 of 1 tickets)')

    def test_a_unit_with_no_ticket_files_and_no_story_acs_prints_only_the_passed_line(self):
        for path in (self.folder / 'tickets').glob('*.md'):
            path.unlink()
        write_text(self.folder / 'stories.md', '# Stories\n')
        code, out, err = run_cli('check', 'slice', str(self.folder))
        self.assertEqual((code, err), (0, ''), out)
        self.assertTrue(out.startswith('slice check passed'), out)
        self.assertEqual(len(out.splitlines()), 1, out)

    def test_a_line_anchor_in_a_fenced_block_or_a_copied_decision_line_is_not_an_error(self):
        body = '\n- D-3: x. Why: y. Source: a.py:3\n```\na.py:10\n```\nSee ticket.py:199 here.\n'
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body=body))
        errors, _ = self.slice()
        self.assertEqual(len(errors), 1, errors)
        self.assertTrue(errors[0].startswith('tickets/01-first.md:13:'), errors)

    def test_a_line_anchor_in_a_copied_term_line_is_not_an_error(self):
        body = '\n- T-1: a term. Source: src/x.py:3\n'
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body=body))
        self.assertEqual(self.slice(), ([], []))

    def test_an_amended_line_under_a_copied_decision_line_or_under_another_such_amended_line_is_not_an_error(self):
        body = ('\n- D-3: x. Why: y. Source: check.py:42\n  Amended 2026-10-12: moved. Source: ticket.py:480\n'
                '  Amended 2026-10-13: moved again. Source: seams.py:62\n')
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body=body))
        self.assertEqual(self.slice(), ([], []))

    def test_an_amended_line_under_no_decision_line_is_still_an_error_naming_the_line(self):
        for label, body, line in (
                ('under an AC line', '\n- [ ] AC-1: a criterion\n  Amended 2026-10-12: moved. Source: ticket.py:480\n', 10),
                ('after a blank line', '\n- D-3: x. Why: y.\n\n  Amended 2026-10-12: moved. Source: ticket.py:480\n', 11)):
            with self.subTest(label):
                self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body=body))
                self.assert_error(f'01-first.md:{line}:', 'ticket.py:480', 'path')

    def test_an_unreadable_blocked_by_value_is_an_error_on_its_line(self):
        self.put('03-third', slice_ticket('03', covers='none', blocked='soon'))
        self.assert_error('03-third.md:4:', 'soon', 'Blocked by: none | 01 (<reason>), 03 (<reason>)')

    def test_a_blocker_with_no_reason_right_after_it_is_an_error_naming_the_line_and_the_shape(self):
        shape = 'Blocked by: none | 01 (<reason>), 03 (<reason>)'
        self.put('03-third', slice_ticket('03', covers='none', blocked='01 (calls parse_x), 02 (documents its command)'))
        self.assertEqual(self.slice(), ([], []))
        for blocked in ('01', '01 (calls parse_x), 02', '01, 02 (documents its command)', '(calls parse_x) 01'):
            with self.subTest(blocked=blocked):
                self.put('03-third', slice_ticket('03', covers='none', blocked=blocked))
                self.assert_error('03-third.md:4:', shape)
                code, out, err = run_cli('check', 'slice', str(self.folder))
                self.assertEqual((code, err), (1, ''), out)
                self.assertTrue(any('03-third.md:4:' in line and shape in line for line in out.splitlines()), out)

    def test_an_empty_reason_or_one_that_holds_a_parenthesis_is_an_error_naming_the_blocker(self):
        for blocked in ('02 ()', '02 ( )', '02 (calls parse_x())', '02 (uses (the) parser)', '02 (step a) of parse_x)',
                        '02 (calls f(x), none of the rest)', '02 (calls f(x) 100 times)'):
            with self.subTest(blocked=blocked):
                value = f'01 (calls parse_x), {blocked}'
                self.put('03-third', slice_ticket('03', covers='none', blocked=value))
                errors, _ = self.slice()
                hits = [e for e in errors if re.match(r'(tickets/)?03-third\.md:4:', e)]
                # The echoed value and the shape hold numbers too, so they do not count as naming the blocker.
                told = [e.replace(value, '').replace('01 (<reason>), 03 (<reason>)', '') for e in hits]
                self.assertTrue(any(re.search(r'\b02\b', e) for e in told), errors)
                code, out, err = run_cli('check', 'slice', str(self.folder))
                self.assertEqual((code, err), (1, ''), out)

    def test_a_missing_stories_file_is_an_error(self):
        (self.folder / 'stories.md').unlink()
        self.assert_error('stories.md:', 'missing')

    def test_a_missing_folder_is_a_cli_error(self):
        missing = self.folder / 'missing'
        assert_cli_error(self, run_cli('check', 'slice', str(missing)), f'anomaly: {missing}: not a folder\n')

    def test_an_empty_tests_or_key_value_is_an_error_on_its_own_line(self):
        for key, line in (('Tests', 7), ('Key', 6)):
            with self.subTest(key=key):
                self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', **{key.lower(): ''}))
                self.assert_error(f'01-first.md:{line}:', f'{key}: is empty')

    def test_a_model_line_other_than_implement_or_implement_wide_is_an_error_naming_the_two_values(self):
        """AC-14: a ticket without a `Model:` line runs on `implement`, so the clean set of setUp (no line) stays
        error-free; the line sits after Tests, at line 8."""
        for value in ('implement', 'implement_wide'):
            with self.subTest(value=value):
                self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body=f'Model: {value}\n'))
                self.assertEqual(self.slice(), ([], []))
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body='Model: opus\n'))
        self.assert_error('01-first.md:8:', 'Model:', 'opus', 'implement |', 'implement_wide')
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body='Model: \n'))
        self.assert_error('01-first.md:8:', 'Model: is empty')

    def test_the_key_line_is_key_in_core_or_the_line_the_key_line_port_names_and_a_jira_line_is_not_read(self):
        """AC-9, through the CLI; the `Jira:` line is no longer read in place of the key line (ADR-0017)."""
        home = self.folder.parent / 'home'
        home.mkdir()
        run = lambda: run_cli('check', 'slice', str(self.folder), '--home', str(home))
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', key='ABC-1'))
        code, out, err = run()
        self.assertEqual((code, err), (0, ''), out)
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', key_line='Jira', key='ABC-1'))
        code, out, err = run()
        self.assertEqual(code, 1, out)
        self.assertIn('no Key: line', out)
        self.assertNotIn('Jira: line is read', out)
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', key_line='Story', key='ABC-3'))
        code, out, err = run()
        self.assertEqual(code, 1, out)
        self.assertIn('no Key: line', out)
        write_text(home / 'profile.md', '---\nkey_line: Story\n---\n')
        code, out, err = run()
        self.assertEqual(code, 1, out)
        self.assertEqual([line.split(':', 1)[0] for line in out.splitlines()],
                         ['tickets/02-second.md', 'tickets/03-third.md'], out)
        self.put('02-second', slice_ticket('02', covers='AC-3', blocked='01 (uses its code)', status='done', key_line='Story',
                                           key='ABC-2'))
        self.put('03-third', slice_ticket('03', covers='none', status='ready-for-human (needs a key)',
                                          key_line='Story'))
        code, out, err = run()
        self.assertEqual((code, err), (0, ''), out)
        with self.subTest('the override file of the folder (outside git: its own name) wins over the profile'):
            write_text(home / 'profile.md', '---\nkey_line: Key\n---\n')
            write_text(home / 'repos' / f'{self.folder.name}.md', '---\nkey_line: Story\n---\n')
            code, out, err = run()
            self.assertEqual((code, err), (0, ''), out)

    def hub_warnings(self, home):
        code, out, err = run_cli('check', 'slice', str(self.folder), '--home', str(home))
        self.assertEqual((code, err), (0, ''), out)
        return [line for line in out.splitlines() if line.startswith('warning:')]

    def test_a_ticket_that_names_readme_or_the_glossary_file_without_a_docs_ac_gets_a_warning_naming_both(self):
        """AC-3 and D-22: the glossary file is the profile's `glossary_file`, `CONTEXT.md` when unset or a placeholder."""
        home = self.folder.parent / 'home'
        home.mkdir()
        for case, profile, touched, named in (
                ('readme', None, 'README.md', 'README.md'),
                ('default glossary', None, 'CONTEXT.md', 'CONTEXT.md'),
                ('placeholder glossary', '---\nglossary_file: <glossary file>\n---\n', 'CONTEXT.md', 'CONTEXT.md'),
                ('profile glossary', '---\nglossary_file: GLOSSARY.md\n---\n', 'docs/GLOSSARY.md', 'GLOSSARY.md')):
            with self.subTest(case=case):
                if profile:
                    write_text(home / 'profile.md', profile)
                self.put('02-second', slice_ticket('02', covers='AC-3', blocked='01 (uses its code)', status='done',
                                                   body=f'Touches: plugins/x.py, {touched}\n'))
                hits = [w for w in self.hub_warnings(home) if '02-second.md' in w and named in w]
                self.assertTrue(hits, (case, hits))

    def test_a_profile_glossary_name_replaces_context_md_and_a_ticket_without_a_hub_file_gets_no_warning(self):
        """AC-3 and D-22: `CONTEXT.md` is not the glossary file once the profile names another."""
        home = self.folder.parent / 'home'
        home.mkdir()
        write_text(home / 'profile.md', '---\nglossary_file: GLOSSARY.md\n---\n')
        self.put('02-second', slice_ticket('02', covers='AC-3', blocked='01 (uses its code)', status='done',
                                           body='Touches: CONTEXT.md, plugins/x.py\n'))
        self.assertEqual([w for w in self.hub_warnings(home) if '02-second.md' in w], [])

    def test_a_ticket_that_names_readme_and_covers_a_docs_ac_gets_no_warning(self):
        """AC-4."""
        home = self.folder.parent / 'home'
        home.mkdir()
        write_text(self.folder / 'stories.md', GOOD_STORIES.replace('- AC-3:', '- AC-3 [docs]:'))
        self.put('02-second', slice_ticket('02', covers='AC-3', blocked='01 (uses its code)', status='done',
                                           body='Touches: README.md, CONTEXT.md\n'))
        self.put('01-first', slice_ticket('01', covers='AC-1, AC-2', body='Touches: README.md\n'))
        warnings = self.hub_warnings(home)
        self.assertEqual([w for w in warnings if '02-second.md' in w], [])
        self.assertTrue([w for w in warnings if '01-first.md' in w and 'README.md' in w], warnings)

    def test_ready_for_human_without_a_reason_is_an_error_quoting_the_value(self):
        self.put('03-third', slice_ticket('03', covers='none', status='ready-for-human'))
        self.assert_error('03-third.md:5:', '"ready-for-human"', '(<why>)')

    def named_reference_errors(self, path):
        write_text(self.folder / 'stories.md', GOOD_STORIES.replace('first criterion', f'first criterion, see `{path}`'))
        errors, _ = self.slice()
        return [e for e in errors if 'AC-1' in e and path in e]

    def test_an_ac_naming_a_missing_reference_file_is_an_error_naming_the_ac_and_the_path(self):
        self.assertTrue(self.named_reference_errors('reference/a.png'))
        self.assertTrue(self.named_reference_errors('explore/a.html'))

    def test_an_ac_naming_a_reference_file_that_exists_passes(self):
        write_text(self.folder / 'reference' / 'a.png', 'x')
        self.assertEqual(self.named_reference_errors('reference/a.png'), [])
        self.assertEqual(self.slice(), ([], []))

    def test_a_references_md_that_breaks_its_shape_is_not_read_by_slice(self):
        write_text(self.folder / 'references.md', 'some notes\nReference: — x\n')
        self.assertEqual(self.slice(), ([], []))


def hook_input(command, **fields):
    """The PreToolUse hook JSON of a Bash call made by a subagent; `fields` add or replace top-level keys."""
    data = {'agent_id': 'a1', 'agent_type': 'anomaly:code', 'tool_name': 'Bash', 'tool_input': {'command': command}}
    data.update(fields)
    return data


class SubagentBashVerdictTest(unittest.TestCase):
    def assert_denied(self, command, **fields):
        verdict = check.subagent_bash(hook_input(command, **fields))
        self.assertIsNotNone(verdict, command)
        output = verdict['hookSpecificOutput']
        self.assertEqual(output['hookEventName'], 'PreToolUse')
        self.assertEqual(output['permissionDecision'], 'deny')
        self.assertIn('Write', output['permissionDecisionReason'])
        self.assertIn('Edit', output['permissionDecisionReason'])
        return output['permissionDecisionReason']

    def assert_allowed(self, command, **fields):
        self.assertIsNone(check.subagent_bash(hook_input(command, **fields)), command)

    def test_a_file_write_in_a_subagent_is_denied_naming_write_and_edit(self):
        """AC-21."""
        for command in ('cat <<EOF\nx\nEOF', 'cat <<-EOF\nx\nEOF', "python3 - <<'EOF'\nprint(1)\nEOF",
                        "sed -i 's/a/b/' f", 'echo x | tee f', 'echo x > f', 'echo x >> f', 'echo x &> f',
                        'echo x >| f', 'curl -o f http://host', 'wget -O f http://host'):
            with self.subTest(command=command):
                self.assert_denied(command)

    def test_the_deny_reason_says_how_to_go_on(self):
        reason = self.assert_denied('git log > log.txt')
        self.assertTrue(reason.endswith(
            ' To read a command\'s output, run it again without the write: the output comes back in the tool '
            'result. This refusal is not a `blocked:` stop.'), reason)

    def test_a_stream_copy_or_a_redirect_to_dev_null_is_allowed(self):
        """AC-22 and its Amended line."""
        for command in ('ls 2>&1', 'ls >/dev/null', 'ls 2>/dev/null', 'echo e >&2'):
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_a_redirect_or_heredoc_sign_inside_a_quoted_argument_is_allowed(self):
        """AC-23."""
        for command in ("grep '->' file", 'echo "a > b"'):
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_a_pipe_chain_and_inline_code_are_allowed_also_when_the_code_writes_a_file(self):
        """AC-24."""
        for command in ('git log | head', "python3 -c 'print(1)'", """python3 -c 'open("f", "w").write("x")'"""):
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_a_here_string_is_allowed(self):
        """AC-29."""
        self.assert_allowed('grep x <<< "$v"')

    def test_input_without_agent_id_is_allowed_whatever_the_command(self):
        """AC-25: the main window, also a session started with `--agent` (it has an `agent_type`)."""
        data = hook_input('echo x > f')
        del data['agent_id']
        self.assertIsNone(check.subagent_bash(data))
        del data['agent_type']
        self.assertIsNone(check.subagent_bash(data))

    def test_the_survey_agent_is_denied_like_all_other_subagents(self):
        """Fix 15: `anomaly:survey` exemption is removed; it is denied like any other subagent."""
        self.assertFalse(hasattr(hooks, 'SUBAGENT_BASH_EXEMPT'))
        self.assert_denied('echo x > f', agent_type='anomaly:survey')

    def test_a_command_it_cannot_parse_or_a_missing_command_is_allowed(self):
        """AC-27, the verdict half; input that is not JSON is a CLI test."""
        self.assert_allowed('echo "a > b')
        self.assertIsNone(check.subagent_bash(hook_input('', tool_input={})))
        data = hook_input('echo x > f')
        del data['tool_input']
        self.assertIsNone(check.subagent_bash(data))

    def test_a_write_command_after_a_shell_keyword_or_a_wrapper_with_options_is_denied(self):
        """AC-21: the command name is found past `do`, `then`, `!`, `{`, `sudo -u root` and the like."""
        for command in ("for f in *.py; do sed -i 's/a/b/' \"$f\"; done", 'if [ -f x ]; then tee x; fi', '{ tee f; }',
                        '! tee f', 'sudo -u root tee f', 'nice -n 10 tee f', 'xargs -n 1 sed -i s/a/b/',
                        'timeout 5 tee f', 'sudo tee f', 'FOO=1 sed -i s/a/b/ f', "xargs -i sed -i 's/a/b/' {}",
                        'command tee f', 'command -p tee f'):
            with self.subTest(command=command):
                self.assert_denied(command)

    def test_a_wrapper_long_option_with_a_separate_value_is_skipped_and_one_without_is_not_a_value(self):
        """AC-21: `sudo --user root tee f` finds `tee`; `sudo --preserve-env tee f` has no value to skip."""
        for command in ('sudo --user root tee f', 'sudo --preserve-env tee f', 'sudo --user=root tee f',
                        'sudo --host h tee f', 'sudo --chroot /r tee f', 'sudo --close-from 5 tee f',
                        'sudo --command-timeout 5 tee f',
                        'nice --adjustment 5 tee f', 'timeout --signal KILL 5 tee f',
                        'xargs --max-args 1 sed -i s/a/b/', 'env --unset X tee f', 'env --ignore-signal tee f'):
            with self.subTest(command=command):
                self.assert_denied(command)
        for command in ('sudo --user root grep tee f', 'sudo --preserve-env grep tee f'):
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_a_both_streams_redirect_to_dev_null_is_allowed_and_to_a_file_is_denied(self):
        """AC-22: `>&` takes /dev/null like `>`; `>&f` writes a file."""
        for command in ('cmd >& /dev/null', 'cmd >&/dev/null'):
            with self.subTest(command=command):
                self.assert_allowed(command)
        self.assert_denied('cmd >&f')

    def test_curl_and_wget_output_to_stdout_or_dev_null_is_allowed_and_to_a_file_is_denied(self):
        """AC-21 Amended: the target `-` or /dev/null, attached or the next argument, writes no file."""
        for command in ('wget -qO- http://host', 'wget -O - http://host', 'wget -O/dev/null http://host',
                        "curl -s -o /dev/null -w '%{http_code}' http://host", 'curl -o- http://host',
                        'curl --output - http://host', 'curl --output=/dev/null http://host'):
            with self.subTest(command=command):
                self.assert_allowed(command)
        for command in ('curl -o f http://host', 'wget -O f http://host', 'wget -qOf http://host',
                        'curl -sSLo f http://host', 'curl --output f http://host', 'curl --output=f http://host',
                        'curl -ovideo http://host', 'curl http://host -ovideo', 'curl -o"a\nb" http://host'):
            with self.subTest(command=command):
                self.assert_denied(command)

    def test_a_write_before_an_unclosed_quote_is_denied_and_an_unclosed_quote_alone_is_allowed(self):
        """AC-27 Amended: the scan stops at the unclosed quote, a write before it still counts."""
        for command in ("echo x > f 'oops", "echo x > f'oops", "cat <<EOF\ndon't\nEOF", "sed -i 's/a/b/ f"):
            with self.subTest(command=command):
                self.assert_denied(command)
        for command in ('echo "a > b', "echo 'a > b", 'echo "$(tee f', 'echo "$((1', 'echo "`tee f'):
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_a_command_substitution_and_a_newline_start_a_new_command(self):
        """AC-21: `$(` and a newline end the simple command before them."""
        for command in ('echo $(tee f)', 'ls\ntee f'):
            with self.subTest(command=command):
                self.assert_denied(command)

    def test_a_comment_an_escaped_sign_and_a_chain_without_a_write_are_allowed(self):
        """AC-23, AC-24: a `#` comment and a backslash-escaped `>` are text."""
        for command in ('ls # > f', 'echo \\> f', 'git status && git log'):
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_a_substitution_inside_double_quotes_and_an_ansi_c_string_are_read(self):
        """AC-21, AC-23: `$(...)` and backticks run inside double quotes; `$'...'` has backslash escapes."""
        for command in ('echo "$(cat x > f)"', 'echo "`tee f`"', "echo $'a\\'b' > f", 'echo "$(echo "a" > f)"',
                        'x="$(cat a > "f")"', 'out="$(curl -o "f" url)"', 'echo "$(echo ")" > f)"'):
            with self.subTest(command=command):
                self.assert_denied(command)
        for command in ('echo "$(date)"', 'echo "\\$(tee f)"', "echo $'a>b'", 'echo "a > $(date)"',
                        'echo "$(echo "a > b")"', 'echo "$(echo ")")"'):
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_a_write_command_name_as_an_argument_is_allowed(self):
        """AC-24: `tee` after a command that is not a wrapper is a plain argument."""
        for command in ('grep tee f', 'sudo grep tee f', 'sudo -E grep tee f', 'command -v tee', 'command -V tee',
                        'command -pv tee'):
            with self.subTest(command=command):
                self.assert_allowed(command)


class SubagentBashCliTest(unittest.TestCase):
    def run_check(self, stdin_text):
        with mock.patch('sys.stdin', io.StringIO(stdin_text)):
            return run_cli('check', 'subagent-bash')

    def test_a_denied_write_prints_the_deny_json_and_exits_0(self):
        """AC-21, the wiring."""
        code, out, err = self.run_check(json.dumps(hook_input('echo x > f')))
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(json.loads(out)['hookSpecificOutput']['permissionDecision'], 'deny')

    def test_input_without_agent_id_prints_nothing_and_exits_0(self):
        """AC-25, the wiring."""
        data = hook_input('echo x > f')
        del data['agent_id']
        self.assertEqual(self.run_check(json.dumps(data)), (0, '', ''))

    def test_input_that_is_not_json_prints_nothing_and_exits_0(self):
        """AC-27, the input-parse path."""
        self.assertEqual(self.run_check('not json {'), (0, '', ''))

    def test_pre_tool_use_json_wrapper_is_owned_by_claude_hooks_not_shell(self):
        """AC-11: hosts/claude/hooks.py owns the PreToolUse subagent-bash JSON wrapper, not shell.py."""
        import importlib
        from anomaly_loop import shell
        importlib.import_module('anomaly_loop.hosts.claude.hooks')
        shell_src = Path(shell.__file__).read_text(encoding='utf-8')
        self.assertNotIn('hookSpecificOutput', shell_src)
        self.assertNotIn('PreToolUse', shell_src)
        verdict = check.subagent_bash(hook_input('echo x > f'))
        self.assertEqual(verdict['hookSpecificOutput']['hookEventName'], 'PreToolUse')
        self.assertEqual(verdict['hookSpecificOutput']['permissionDecision'], 'deny')


class ScriptImportsTest(unittest.TestCase):
    """`scripts/anomaly.py` as a real subprocess; a runner reports which `anomaly_loop` modules it imported."""
    SCRIPT = PLUGIN / 'scripts' / 'anomaly.py'
    RUNNER = ('import json, os, runpy, sys\n'
              'script = sys.argv[1]\n'
              'sys.argv = sys.argv[1:]\n'
              'code = 0\n'
              'try:\n'
              '    runpy.run_path(script, run_name="__main__")\n'
              'except SystemExit as stop:\n'
              '    code = stop.code or 0\n'
              'with open(os.environ["IMPORTS_FILE"], "w", encoding="utf-8") as out:\n'
              '    json.dump(sorted(m for m in sys.modules if m.startswith("anomaly_loop")), out)\n'
              'sys.exit(code)\n')

    def run_script(self, *argv, stdin=''):
        """Returns (exit code, stdout, stderr, the `anomaly_loop` modules imported)."""
        with tempfile.TemporaryDirectory() as tmp:
            dump = Path(tmp) / 'imports.json'
            env = {**os.environ, 'IMPORTS_FILE': str(dump), 'PYTHONUTF8': '1'}
            done = subprocess.run([sys.executable, '-c', self.RUNNER, str(self.SCRIPT), *argv], input=stdin,
                                  capture_output=True, text=True, encoding='utf-8', env=env, cwd=tmp)
            imported = json.loads(dump.read_text(encoding='utf-8')) if dump.exists() else None
        return done.returncode, done.stdout, done.stderr, imported

    def command_modules_imported(self, imported):
        return {name for name in (f'anomaly_loop.{c}' for c in cli.COMMANDS) if name in imported}

    def test_a_call_imports_only_its_own_command_module(self):
        """AC-15."""
        with tempfile.TemporaryDirectory() as home:
            code, out, err, imported = self.run_script('ports', '--home', home)
        self.assertIsNotNone(imported, err)
        self.assertEqual(self.command_modules_imported(imported), {'anomaly_loop.ports_cli'})

    def test_the_hook_without_agent_id_or_with_non_json_exits_0_importing_no_command_module(self):
        """AC-18 & Fix 15."""
        no_agent = hook_input('echo x > f')
        del no_agent['agent_id']
        for label, text in (('no agent_id', json.dumps(no_agent)), ('not JSON', 'not json {')):
            with self.subTest(label):
                code, out, err, imported = self.run_script('check', 'subagent-bash', stdin=text)
                self.assertEqual((code, out, err), (0, '', ''))
                self.assertEqual(self.command_modules_imported(imported), set())

        survey_write = hook_input('echo x > f', agent_type='anomaly:survey')
        code, out, err, _ = self.run_script('check', 'subagent-bash', stdin=json.dumps(survey_write))
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(json.loads(out)['hookSpecificOutput']['permissionDecision'], 'deny')

    def test_the_hook_with_a_subagent_heredoc_prints_the_deny(self):
        """AC-19, through the script: the stdin the early exit read is passed on to the check."""
        code, out, err, imported = self.run_script('check', 'subagent-bash',
                                                   stdin=json.dumps(hook_input('cat <<EOF\nx\nEOF')))
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(json.loads(out)['hookSpecificOutput']['permissionDecision'], 'deny')


@unittest.skipIf(sys.platform == 'win32', 'Windows cannot start a sh script directly')
class PluginBinAnomalyTest(unittest.TestCase):
    """`bin/anomaly` as a real subprocess, run from a folder outside the plugin."""
    BIN = PLUGIN / 'bin' / 'anomaly'
    SCRIPT = PLUGIN / 'scripts' / 'anomaly.py'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / 'work'
        self.work.mkdir()

    def path_with(self, *tools):
        """A PATH folder holding only the named tools, each a link to the real one."""
        folder = self.root / 'path'
        folder.mkdir(exist_ok=True)
        for tool in tools:
            target = Path(sys.executable) if tool == 'python' else shutil.which(tool)
            if target and not (folder / tool).exists():
                (folder / tool).symlink_to(target)
        return str(folder)

    def run_bin(self, *argv, path):
        self.assertTrue(self.BIN.is_file(), 'plugins/anomaly/bin/anomaly is missing')
        env = {**os.environ, 'PATH': path, 'PYTHONUTF8': '1'}
        done = subprocess.run([str(self.BIN), *argv], capture_output=True, text=True, encoding='utf-8',
                              env=env, cwd=self.work)
        return done.returncode, done.stdout, done.stderr

    def run_direct(self, *argv):
        done = subprocess.run([sys.executable, str(self.SCRIPT), *argv], capture_output=True, text=True,
                              encoding='utf-8', env={**os.environ, 'PYTHONUTF8': '1'}, cwd=self.work)
        return done.returncode, done.stdout, done.stderr

    def with_python_path(self):
        return self.path_with('python', 'sh', 'dirname', 'env')

    def test_it_gives_the_same_stdout_and_exit_code_as_the_script(self):
        """AC-3."""
        home = self.root / 'home'
        home.mkdir()
        for argv in (('ports', '--home', str(home)), ('nosuchcommand',)):
            with self.subTest(argv):
                code, out, _ = self.run_bin(*argv, path=self.with_python_path())
                direct_code, direct_out, _ = self.run_direct(*argv)
                self.assertEqual((code, out), (direct_code, direct_out))

    def test_it_passes_every_argument_unchanged(self):
        """AC-4: an argument with a space and one with a `'` reach the script as they are."""
        home = self.root / "it's a b"
        home.mkdir()
        argv = ('ports', '--home', str(home))
        self.assertEqual(self.run_bin(*argv, path=self.with_python_path()), self.run_direct(*argv))

    def test_with_no_python_on_path_it_exits_non_zero_and_names_python(self):
        """AC-5."""
        code, out, err = self.run_bin('ports', path=self.path_with('sh', 'dirname', 'env'))
        self.assertNotEqual(code, 0)
        self.assertIn('python', err)
