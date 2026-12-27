"""`build start | verify | close` and `review start | close` through the CLI, in-process: each bundle runs
its steps in a fixed order, stops at the first step that exits nonzero, and runs the optional parts only when
their arguments are given. Each test sets up the way the tests of its steps do (test_ticket, test_worklog,
test_lens, test_ports, test_risk, test_ci). The steps alone are covered by those tests (AC-5)."""
import contextlib
import json
import re
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from anomaly_loop import records
from tests.fixtures import SID, GitFixture, assert_cli_error, denied_writes, run_cli, write_text
from tests.test_ticket import TICKET_TEXT

STARTED_TEXT = TICKET_TEXT.replace('Status: ready-for-agent',
                                   'Status: in-progress\nMetrics: started 2026-10-04 11:00')


class BundleCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / 'home'
        self.home.mkdir()
        self.data = self.root / 'data'
        self.repo = GitFixture(self.root / 'demo')
        self.repo.write('a.txt', 'one\n')
        self.first = self.repo.commit(['a.txt'], 'one', date(2026, 10, 1))
        self.repo.write('b.txt', 'two\n')
        self.second = self.repo.commit(['b.txt'], 'two', date(2026, 10, 2))
        self.ticket = self.root / '.anomaly' / 'unit' / 'tickets' / '02-ticket-commands.md'

    def write_ticket(self, text=TICKET_TEXT):
        write_text(self.ticket, text)
        return str(self.ticket)

    def read_ticket(self):
        return self.ticket.read_bytes().decode('utf-8')

    def options(self):
        return ['--home', str(self.home), '--data', str(self.data), '--repo', str(self.repo.root)]

    def jsonl(self, folder, name):
        path = folder / name
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_bytes().decode('utf-8').splitlines()]

    def positions(self, out, *fragments):
        """The index in `out` of each fragment, failing when one is missing."""
        found = []
        for fragment in fragments:
            self.assertIn(fragment, out)
            found.append(out.index(fragment))
        return found


class BuildStartTest(BundleCase):
    def test_runs_worklog_start_ports_ticket_show_and_ticket_gate_in_order_and_writes_no_status(self):
        """AC-1 (D-40)."""
        path = self.write_ticket()
        code, out, err = run_cli('build', 'start', path, '--feature', 'unit', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        started, ports, shown = self.positions(out, 'start: unit build', 'port implementer', 'Status: ready-for-agent')
        self.assertLess(started, ports)
        self.assertLess(ports, shown)
        self.assertEqual(len(self.jsonl(self.data, 'worklog-starts.jsonl')), 1)
        self.assertEqual(self.read_ticket(), TICKET_TEXT)

    def test_prints_the_session_name_with_the_ticket_number_and_session_names_off_drops_it(self):
        """AC-5, AC-6 (D-9): the number in `<unit> · build · 02` comes from `--ticket`."""
        path = self.write_ticket()
        code, out, err = run_cli('build', 'start', path, '--feature', 'unit', '--ticket', '02', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn('session name: unit · build · 02', out.splitlines())
        write_text(self.home / 'profile.md', '---\nsession_names: off\n---\n')
        code, out, err = run_cli('build', 'start', path, '--feature', 'unit', '--ticket', '02', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        self.assertNotIn('session name:', out)


class BuildStartDeniedTest(BundleCase):
    def test_goes_on_to_ports_and_ticket_show_after_a_denied_worklog_start(self):
        """AC-4 (D-29): review start shares the step and is not tested again."""
        path = self.write_ticket()
        error = OSError(30, 'Read-only file system')
        with mock.patch('anomaly_loop.worklog.files.append_line', side_effect=error), \
                mock.patch('sys.platform', 'linux'):
            code, out, err = run_cli('build', 'start', path, '--feature', 'unit', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        started, ports, shown = self.positions(out, 'start: unit build not recorded', 'port implementer',
                                               'Status: ready-for-agent')
        self.assertLess(started, ports)
        self.assertLess(ports, shown)


class BuildVerifyTest(BundleCase):
    def test_runs_ticket_verified_then_ci_log(self):
        """AC-2: a repo with no CI adapter makes `ci log` print `no CI gate`."""
        path = self.write_ticket()
        code, out, err = run_cli('build', 'verify', path, self.second, '--integration', self.second, *self.options())
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn(f'\nVerified: {self.second}\n', self.read_ticket())
        self.assertIn('no CI gate', out)

    def test_with_green_runs_ticket_green_then_ci_log(self):
        """AC-3: `--green` writes the `Green:` line in place of `Verified:`."""
        path = self.write_ticket()
        code, out, err = run_cli('build', 'verify', path, self.second, '--integration', self.second, '--green',
                                 *self.options())
        self.assertEqual((code, err), (0, ''), out)
        text = self.read_ticket()
        self.assertIn(f'\nGreen: {self.second}\n', text)
        self.assertNotIn('Verified:', text)
        self.assertIn('no CI gate', out)


class BuildCloseTest(BundleCase):
    def close(self, *extra):
        path = self.write_ticket(STARTED_TEXT)
        return run_cli('build', 'close', path, '--feature', 'unit', '--session', SID, '--branch', 'feat/x',
                       '--merge', self.second, '--changed-lines', '1', *extra, *self.options())

    def test_without_counts_runs_ticket_result_and_worklog_add_and_no_model_pick_tally(self):
        """AC-3, D-36."""
        code, out, err = self.close()
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn('Status: done', self.read_ticket())
        self.assertEqual([row['stage'] for row in self.jsonl(self.home, 'work-units.jsonl')], ['build'])
        self.assertEqual(self.jsonl(self.data, 'lens-tally.jsonl'), [])

    def test_with_its_counts_adds_the_model_pick_or_model_pick_wide_tally_between_ticket_result_and_worklog_add(self):
        """AC-3, D-36; cost-levers ticket 02, AC-7 (the wide counts)."""
        for case, flags, lens, accepted, rejected in (
                ('model_pick', ('--model-pick-accepted', '1', '--model-pick-rejected', '0'), 'model_pick', 1, 0),
                ('model_pick_wide', ('--model-pick-wide-accepted', '0', '--model-pick-wide-rejected', '1'),
                 'model_pick_wide', 0, 1)):
            with self.subTest(case=case):
                (self.data / 'lens-tally.jsonl').unlink(missing_ok=True)
                (self.home / 'work-units.jsonl').unlink(missing_ok=True)
                code, out, err = self.close(*flags)
                self.assertEqual((code, err), (0, ''), out)
                self.assertIn('Status: done', self.read_ticket())
                self.assertEqual([(row['lens'], row['accepted'], row['rejected'])
                                  for row in self.jsonl(self.data, 'lens-tally.jsonl')], [(lens, accepted, rejected)])
                tallied, logged = self.positions(out, f'tally: {lens}', 'work unit: unit build')
                self.assertLess(tallied, logged)

    def test_the_model_pick_lines_carry_the_review_mark_feature_and_ticket(self):
        """AC-21, D-44: the stored field `review` is `<feature>#<ticket>`."""
        code, out, err = self.close('--ticket', '02', '--model-pick-accepted', '1', '--model-pick-rejected', '0',
                                    '--model-pick-wide-accepted', '0', '--model-pick-wide-rejected', '1')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual([(row['lens'], row.get('review')) for row in self.jsonl(self.data, 'lens-tally.jsonl')],
                         [('model_pick', 'unit#02'), ('model_pick_wide', 'unit#02')])

    def test_denied_home_and_data_writes_run_every_step_print_no_stop_line_and_exit_0(self):
        """AC-5 (D-3): the worklog line and the tally line are denied; each is printed as a saved-later line."""
        with denied_writes(self.home, self.data):
            code, out, err = self.close('--model-pick-accepted', '1', '--model-pick-rejected', '0', '--fix-rounds', '2')
        self.assertEqual((code, err), (0, ''), out)
        self.assertNotIn('stopped at', out + err)
        self.assertIn('Status: done', self.read_ticket())
        saved = [line for line in out.splitlines() if line.startswith('saved later: work unit ')]
        self.assertEqual(len(saved), 1)
        record = json.loads(saved[0].removeprefix('saved later: work unit '))
        self.assertEqual((record.get('fix_rounds'), record.get('changed_lines')), (2, 1))
        self.assertEqual(len([line for line in out.splitlines() if line.startswith('saved later: lens tally ')]), 1)
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])
        self.assertEqual(self.jsonl(self.data, 'lens-tally.jsonl'), [])

    def test_the_build_line_holds_the_typed_fix_rounds_and_the_changed_lines_of_the_metrics_line(self):
        """No `--fix-rounds` leaves the key out and 0 is stored; without `--changed-lines` the count is read from
        the merge commit."""
        for case, flags, expected in (('typed', ('--fix-rounds', '2', '--changed-lines', '140'), (2, 140)),
                                      ('zero', ('--fix-rounds', '0'), (0, 1))):
            with self.subTest(case=case):
                code, out, err = self.close(*flags)
                self.assertEqual((code, err), (0, ''), out)
                row = self.jsonl(self.home, 'work-units.jsonl')[-1]
                self.assertEqual((row.get('fix_rounds'), row.get('changed_lines')), expected)
                self.assertIn(f'changed lines {expected[1]}\n', self.read_ticket())
        with self.subTest(case='counted from the merge'):
            self.repo.write('c.txt', 'one\ntwo\nthree\n')
            third = self.repo.commit(['c.txt'], 'three', date(2026, 10, 3))
            path = self.write_ticket(STARTED_TEXT)
            code, out, err = run_cli('build', 'close', path, '--feature', 'unit', '--session', SID, '--branch', 'feat/x',
                                     '--merge', third, *self.options())
            self.assertEqual((code, err), (0, ''), out)
            row = self.jsonl(self.home, 'work-units.jsonl')[-1]
            self.assertNotIn('fix_rounds', row)
            self.assertEqual(row.get('changed_lines'), 3)
            self.assertIn('changed lines 3\n', self.read_ticket())

    def test_warns_only_when_fix_rounds_is_lower_than_the_delta_reviews_logged_for_the_ticket(self):
        """The seed holds two delta reviews of this ticket and one line each of another work unit, another ticket
        and another review mode; the line is written and the exit code is 0 either way."""
        for feature, ticket, mode in (('unit', '02', 'delta'), ('unit', '02', 'delta'), ('other', '02', 'delta'),
                                      ('unit', '03', 'delta'), ('unit', '02', 'ticket')):
            records.append_work_unit(self.home, records.work_unit_record(feature, 'review', SID, '2026-10-04',
                                                                         ticket=ticket, mode=mode))
        for case, flags in (('equal', ('--fix-rounds', '2')), ('not given', ())):
            with self.subTest(case=case):
                code, out, err = self.close('--ticket', '02', *flags)
                self.assertEqual(code, 0, (out, err))
                self.assertNotIn('warning: --fix-rounds', out + err)
        with self.subTest(case='lower'):
            code, out, err = self.close('--ticket', '02', '--fix-rounds', '1')
            self.assertEqual(code, 0, (out, err))
            self.assertIn('warning: --fix-rounds 1 is lower than the 2 delta reviews logged for this ticket', out + err)
            self.assertEqual([row['stage'] for row in self.jsonl(self.home, 'work-units.jsonl')].count('build'), 3)
        for feature in ('solo', 'solo', 'unit', 'unit'):
            records.append_work_unit(self.home, records.work_unit_record(feature, 'review', SID, '2026-10-04',
                                                                         mode='delta'))
        with self.subTest(case='no ticket, a unit with no ticket number on any line'):
            code, out, err = self.close('--feature', 'solo', '--fix-rounds', '1')
            self.assertEqual(code, 0, (out, err))
            self.assertIn('warning: --fix-rounds 1 is lower than the 2 delta reviews logged for this ticket', out + err)
        with self.subTest(case='no ticket, a unit with a line that names a ticket'):
            code, out, err = self.close('--fix-rounds', '1')
            self.assertEqual(code, 0, (out, err))
            self.assertNotIn('warning: --fix-rounds', out + err)

    def test_a_home_file_that_is_not_utf_8_skips_the_fix_round_check_and_still_gets_the_line(self):
        (self.home / 'work-units.jsonl').write_bytes(b'\xff\n')
        code, out, err = self.close('--ticket', '02', '--fix-rounds', '1')
        self.assertEqual(code, 0, (out, err))
        row = json.loads((self.home / 'work-units.jsonl').read_bytes().splitlines()[-1])
        self.assertEqual((row['stage'], row['ticket'], row['fix_rounds']), ('build', '02', 1))

    def test_a_value_ticket_result_refuses_stops_the_close_and_writes_no_line_in_home(self):
        """`--suites` never reaches `worklog add`, so only the stop after `ticket result` keeps the line out."""
        for flag, bad in (('--fix-rounds', '-1'), ('--fix-rounds', '1.5'), ('--suites', '-1')):
            with self.subTest(flag=flag, bad=bad):
                code, out, err = self.close(f'{flag}={bad}')
                self.assertNotEqual(code, 0, (out, err))
                self.assertIn(flag, err)
                self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])

    def test_with_ticket_the_start_and_the_worklog_line_share_it_and_docs_and_open_reach_their_steps(self):
        """Decision A (Amended 2026-10-26, user decision A at review): `--ticket` reaches `worklog start` and
        `worklog add`, so the line carries `ticket` and the start it consumed; `--docs` adds `doc_bytes`; an
        `--open` value that starts with `-` reaches `ticket result`."""
        path = self.write_ticket()
        code, out, err = run_cli('build', 'start', path, '--feature', 'unit', '--ticket', '02', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        write_text(self.root / 'docs' / 'a.md', 'text\n')
        code, out, err = self.close('--ticket', '02', '--docs', str(self.root / 'docs'), '--open=-x')
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn('Open: -x', self.read_ticket())
        rows = self.jsonl(self.home, 'work-units.jsonl')
        self.assertEqual([(row['stage'], row['ticket'], 'started' in row, row.get('doc_bytes')) for row in rows],
                         [('build', '02', True, 5)])

    def test_one_model_pick_count_alone_is_refused_before_any_step_runs(self):
        """Amended 2026-10-26 (user decision A at review): a lone count would fail inside `lens tally add`, after `ticket result` had written."""
        code, out, err = self.close('--model-pick-accepted', '1')
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(self.read_ticket(), STARTED_TEXT)
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])

    def test_one_model_pick_wide_count_alone_is_refused_before_any_step_runs(self):
        """Cost-levers ticket 02, AC-7: the pair is checked before `ticket result` writes."""
        code, out, err = self.close('--model-pick-wide-accepted', '1')
        self.assertEqual(code, 2, (out, err))
        self.assertNotIn('unrecognized', err)
        self.assertIn('--model-pick-wide-rejected', err)
        self.assertEqual(self.read_ticket(), STARTED_TEXT)
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])

    def test_a_docs_path_that_is_not_a_folder_is_refused_before_any_step_runs(self):
        """`--docs` would fail inside `worklog add`, after `ticket result` had written `Status: done`."""
        code, out, err = self.close('--docs', str(self.root / 'missing'))
        self.assertEqual(code, 2, (out, err))
        self.assertIn('--docs is not a folder', err)
        self.assertEqual(self.read_ticket(), STARTED_TEXT)

    def test_a_malformed_ticket_number_is_refused_before_any_step_runs(self):
        """`--ticket` would fail inside `worklog add`, after `ticket result` had written `Status: done`."""
        code, out, err = self.close('--ticket', '2')
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(self.read_ticket(), STARTED_TEXT)


class BundleStopTest(BundleCase):
    def test_a_step_that_exits_1_is_named_with_its_code_and_is_the_bundle_exit_code(self):
        """AC-4: `ticket gate` of a ticket that waits for a person exits 1."""
        path = self.write_ticket(TICKET_TEXT.replace('Status: ready-for-agent', 'Status: needs-info'))
        code, out, err = run_cli('build', 'start', path, '--feature', 'unit', *self.options())
        self.assertEqual(code, 1, (out, err))
        self.assertRegex(out + err, r'ticket gate.*\b1\b')

    def test_a_failed_step_stops_the_bundle_before_its_later_steps(self):
        """AC-4: `ticket verified` refuses `HEAD` (exit 2), so `ci log` never runs. Assumes a step's raised
        error counts as exit 2, the code `cli.main` gives it."""
        path = self.write_ticket()
        code, out, err = run_cli('build', 'verify', path, 'HEAD', '--integration', self.second, *self.options())
        self.assertEqual(code, 2, (out, err))
        self.assertRegex(out + err, r'ticket verified.*\b2\b')
        self.assertNotIn('no CI gate', out)
        self.assertNotIn('Verified:', self.read_ticket())


class ReviewStartTest(BundleCase):
    def test_with_a_range_runs_worklog_start_risk_and_ports_in_order(self):
        """AC-6 (D-35)."""
        code, out, err = run_cli('review', 'start', '--feature', 'unit', '--range', f'{self.first}..{self.second}',
                                 *self.options())
        self.assertEqual((code, err), (0, ''), out)
        started, risk, ports = self.positions(out, 'start: unit review', 'risk area', 'port implementer')
        self.assertLess(started, risk)
        self.assertLess(risk, ports)

    def test_without_a_range_runs_worklog_start_and_ports_only(self):
        """AC-6 (D-35)."""
        code, out, err = run_cli('review', 'start', '--feature', 'unit', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        started, ports = self.positions(out, 'start: unit review', 'port implementer')
        self.assertLess(started, ports)
        self.assertNotIn('risk area', out)

    def test_prints_the_session_name_and_session_names_off_drops_it(self):
        """AC-5, AC-6."""
        code, out, err = run_cli('review', 'start', '--feature', 'unit', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn('session name: unit · review', out.splitlines())
        code, out, err = run_cli('review', 'start', '--feature', 'unit', '--ticket', '02', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn('session name: unit · review', out.splitlines())
        write_text(self.home / 'profile.md', '---\nsession_names: off\n---\n')
        code, out, err = run_cli('review', 'start', '--feature', 'unit', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        self.assertNotIn('session name:', out)


class ReviewCloseTest(BundleCase):
    def close(self, *extra):
        return run_cli('review', 'close', '--feature', 'unit', '--session', SID, '--mode', 'ticket', *extra,
                       *self.options())

    def test_with_reviewed_and_items_runs_ticket_reviewed_worklog_add_and_one_tally_line_per_item(self):
        """AC-7, D-36."""
        path = self.write_ticket()
        code, out, err = self.close('--reviewed', path, self.second, '--item', 'code:2:1', '--item', 'feature:1:0')
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn(f'\nReviewed: {self.second}\n', self.read_ticket())
        self.assertEqual([row['stage'] for row in self.jsonl(self.home, 'work-units.jsonl')], ['review'])
        self.assertEqual([(row['lens'], row['accepted'], row['rejected'])
                          for row in self.jsonl(self.data, 'lens-tally.jsonl')], [('code', 2, 1), ('feature', 1, 0)])
        logged, tallied = self.positions(out, 'work unit: unit review', 'tally: code')
        self.assertLess(logged, tallied)

    def unit_ticket(self, unit='unit', name='02-ticket-commands.md'):
        """A ticket file of the unit in the main checkout of the fixture repository."""
        path = self.repo.root / '.anomaly' / unit / 'tickets' / name
        write_text(path, TICKET_TEXT)
        return path

    def close_bare(self, repo=None, feature='unit'):
        """`review close --reviewed 02`, with `--repo` only when `repo` is given."""
        return run_cli('review', 'close', '--feature', feature, '--session', SID, '--mode', 'ticket',
                       '--reviewed', '02', self.second, '--item', 'code:1:0', '--home', str(self.home),
                       '--data', str(self.data), *([] if repo is None else ['--repo', str(repo)]))

    def assert_refused_and_nothing_written(self, result, tickets, *fragments):
        assert_cli_error(self, result, *fragments)
        for path in tickets:
            self.assertEqual(path.read_bytes().decode('utf-8'), TICKET_TEXT)
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])
        self.assertEqual(self.jsonl(self.data, 'lens-tally.jsonl'), [])

    def test_a_bare_number_writes_the_ticket_of_the_feature_in_the_main_checkout_from_any_of_its_folders(self):
        path = self.unit_ticket()
        sub = self.repo.root / 'sub'
        sub.mkdir()
        linked = self.root / 'linked'
        self.repo.git('worktree', 'add', '-q', '-b', 'side', str(linked))
        for case, repo, cwd in (('--repo the checkout', self.repo.root, self.root),
                                ('--repo a folder of it', sub, self.root),
                                ('--repo a linked worktree', linked, self.root),
                                ('working folder a folder of it', None, sub),
                                ('working folder a linked worktree', None, linked)):
            with self.subTest(case=case):
                write_text(path, TICKET_TEXT)
                with contextlib.chdir(cwd):
                    code, out, err = self.close_bare(repo)
                self.assertEqual((code, err), (0, ''), out)
                self.assertIn(f'\nReviewed: {self.second}\n', path.read_bytes().decode('utf-8'))

    def test_for_a_bare_number_the_feature_wins_over_the_unit_of_the_working_folder(self):
        here = self.unit_ticket('unit-a')
        named = self.unit_ticket('unit-b')
        self.repo.write('.git/info/exclude', '.anomaly/\n')
        with contextlib.chdir(here.parents[1]):
            code, out, err = self.close_bare(feature='unit-b')
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn(f'\nReviewed: {self.second}\n', named.read_bytes().decode('utf-8'))
        self.assertEqual(here.read_bytes().decode('utf-8'), TICKET_TEXT)

    def test_for_a_bare_number_from_inside_a_unit_folder_the_lenses_come_from_the_repo_override(self):
        write_text(self.home / 'repos' / 'demo.md', '---\nreviewers:\n  security: org-sec\n---\n')
        here = self.unit_ticket()
        self.repo.write('.git/info/exclude', '.anomaly/\n')
        with contextlib.chdir(here.parents[1]):
            code, out, err = self.close_bare()
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual([row.get('lenses') for row in self.jsonl(self.home, 'work-units.jsonl')],
                         ['security=org-sec'])

    def test_a_bare_number_with_no_ticket_file_or_two_names_the_folder_and_writes_nothing(self):
        folder = self.repo.root / '.anomaly' / 'unit'
        for case, names in (('no ticket file', ()), ('two ticket files', ('02-one.md', '02-two.md'))):
            with self.subTest(case=case):
                tickets = [self.unit_ticket(name=name) for name in names]
                result = self.close_bare(self.repo.root)
                self.assert_refused_and_nothing_written(result, tickets, str(folder))
                self.assertIn('02', result[2].replace(str(folder), ''))

    def test_a_bare_number_outside_a_repository_is_refused_and_writes_nothing(self):
        outside = self.root / 'outside'
        path = outside / '.anomaly' / 'unit' / 'tickets' / '02-ticket-commands.md'
        write_text(path, TICKET_TEXT)
        for case, repo, cwd in (('--repo', outside, self.root), ('working folder', None, outside)):
            with self.subTest(case=case):
                with contextlib.chdir(cwd):
                    result = self.close_bare(repo)
                self.assert_refused_and_nothing_written(result, [path], 'git repository')

    def test_a_feature_that_is_not_one_word_is_refused_for_a_bare_number_before_any_write(self):
        path = self.repo.root / 'other' / 'tickets' / '02-ticket-commands.md'
        write_text(path, TICKET_TEXT)
        (self.repo.root / '.anomaly').mkdir()
        for feature, fragment in (('../other', 'feature'), ('D:x', 'feature must not hold ":"')):
            with self.subTest(feature=feature):
                result = self.close_bare(self.repo.root, feature=feature)
                self.assert_refused_and_nothing_written(result, [path], fragment)

    def test_a_unit_folder_and_number_names_that_folders_ticket_whatever_the_feature_is(self):
        self.write_ticket()
        code, out, err = self.close('--feature', 'another', '--reviewed', str(self.ticket.parents[1] / '02'),
                                    self.second)
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn(f'\nReviewed: {self.second}\n', self.read_ticket())

    def marks(self):
        return [row.get('review') for row in self.jsonl(self.data, 'lens-tally.jsonl')]

    def test_each_tally_line_carries_the_review_mark_feature_and_ticket_else_feature_and_mode_and_the_two_never_compare_equal(self):
        """AC-21, D-44. The mark is the stored field `review`: `<feature>#<ticket>` with `--ticket`, else
        `<feature>:<mode>` (the `--of` value on a `--mode delta` close)."""
        self.write_ticket()
        code, out, err = self.close('--ticket', '02', '--item', 'code:2:1', '--item', 'feature:1:0')
        self.assertEqual((code, err), (0, ''), out)
        ticket_marks = self.marks()
        self.assertEqual(ticket_marks, ['unit#02', 'unit#02'])
        (self.data / 'lens-tally.jsonl').unlink()
        code, out, err = self.close('--item', 'code:2:1')
        self.assertEqual((code, err), (0, ''), out)
        mode_marks = self.marks()
        self.assertEqual(mode_marks, ['unit:ticket'])
        self.assertNotEqual(ticket_marks[0], mode_marks[0])

    def test_a_delta_close_with_an_item_and_of_and_no_ticket_marks_its_lines_with_the_feature_and_the_of_value(self):
        """AC-21, D-44."""
        self.write_ticket()
        code, out, err = self.close('--mode', 'delta', '--of', 'spec', '--item', 'plan:1:0:0:1')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.marks(), ['unit:spec'])

    def test_a_light_path_delta_close_with_of_combined_and_no_ticket_marks_its_lines_feature_and_combined(self):
        """AC-21, D-44, fix round 1: the light path reviews in combined mode with no ticket."""
        self.write_ticket()
        code, out, err = self.close('--mode', 'delta', '--of', 'combined', '--item', 'code:1:0')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.marks(), ['unit:combined'])

    def test_a_delta_close_with_an_item_and_neither_ticket_nor_of_is_refused_before_any_step_runs(self):
        """AC-21, D-44."""
        path = self.write_ticket()
        code, out, err = self.close('--mode', 'delta', '--reviewed', path, self.second, '--item', 'plan:1:0:0:1')
        self.assertEqual(code, 2, (out, err))
        self.assertIn('--of', err)
        self.assertNotIn('Reviewed:', self.read_ticket())
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])
        self.assertEqual(self.jsonl(self.data, 'lens-tally.jsonl'), [])

    def test_denied_home_and_data_writes_run_every_step_print_no_stop_line_and_exit_0(self):
        """AC-5 (D-3): the worklog line and both tally lines are denied; each is printed as a saved-later line."""
        path = self.write_ticket()
        with denied_writes(self.home, self.data):
            code, out, err = self.close('--reviewed', path, self.second, '--item', 'code:2:1', '--item', 'feature:1:0')
        self.assertEqual((code, err), (0, ''), out)
        self.assertNotIn('stopped at', out + err)
        self.assertIn(f'\nReviewed: {self.second}\n', self.read_ticket())
        self.assertEqual(len([line for line in out.splitlines() if line.startswith('saved later: work unit ')]), 1)
        self.assertEqual(len([line for line in out.splitlines() if line.startswith('saved later: lens tally ')]), 2)
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])
        self.assertEqual(self.jsonl(self.data, 'lens-tally.jsonl'), [])

    def test_with_ticket_after_review_start_with_ticket_the_worklog_line_carries_it_and_the_start(self):
        """Decision A (Amended 2026-10-26, user decision A at review): `--ticket` reaches `worklog start` and
        `worklog add` of the review bundles."""
        code, out, err = run_cli('review', 'start', '--feature', 'unit', '--ticket', '02', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        code, out, err = self.close('--ticket', '02')
        self.assertEqual((code, err), (0, ''), out)
        rows = self.jsonl(self.home, 'work-units.jsonl')
        self.assertEqual([(row['stage'], row['ticket'], 'started' in row) for row in rows], [('review', '02', True)])

    def test_without_reviewed_and_items_runs_worklog_add_alone(self):
        """AC-7, D-36."""
        self.write_ticket()
        code, out, err = self.close()
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.read_ticket(), TICKET_TEXT)
        self.assertEqual([row['stage'] for row in self.jsonl(self.home, 'work-units.jsonl')], ['review'])
        self.assertEqual(self.jsonl(self.data, 'lens-tally.jsonl'), [])
        self.assertIsNone(re.search(r'tally:', out))

    def test_a_malformed_item_fails_before_ticket_reviewed_and_worklog_add_write(self):
        """The `--item` text is checked when the bundle's command line is parsed (Amended 2026-10-26: a malformed
        `--item` is refused before any step runs)."""
        path = self.write_ticket()
        code, out, err = self.close('--reviewed', path, self.second, '--item', 'code:x:1')
        self.assertEqual(code, 2, (out, err))
        self.assertNotIn('Reviewed:', self.read_ticket())
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])

    def test_a_bad_mode_fails_before_ticket_reviewed_writes_with_the_work_unit_message(self):
        """`--mode` is checked when the bundle's command line is parsed, by the work-unit record's own check."""
        path = self.write_ticket()
        code, out, err = self.close('--reviewed', path, self.second, '--mode', 'bogus')
        self.assertEqual(code, 2, (out, err))
        self.assertIn('a work-unit mode is one of', err)
        self.assertNotIn('Reviewed:', self.read_ticket())
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])

    def test_a_swapped_lens_in_the_profile_is_written_as_the_lenses_field_of_the_review_row(self):
        """AC-1: `security: org-sec` under `reviewers:` gives `lenses: security=org-sec`."""
        write_text(self.home / 'profile.md', '---\nreviewers:\n  security: org-sec\n---\n')
        self.write_ticket()
        code, out, err = self.close()
        self.assertEqual((code, err), (0, ''), out)
        rows = self.jsonl(self.home, 'work-units.jsonl')
        self.assertEqual([(row['stage'], row.get('lenses')) for row in rows], [('review', 'security=org-sec')])

    def test_a_profile_agent_with_a_space_is_refused_before_any_step_writes(self):
        """Fix round: `check_lenses` runs before the steps, so no `Reviewed:` line and no row."""
        write_text(self.home / 'profile.md', '---\nreviewers:\n  security: org sec\n---\n')
        path = self.write_ticket()
        code, out, err = self.close('--reviewed', path, self.second)
        self.assertEqual(code, 2, (out, err))
        self.assertIn('lenses', err)
        self.assertNotIn('Reviewed:', self.read_ticket())
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])

    def test_a_repo_that_is_not_a_folder_is_refused_before_any_step_writes(self):
        """Fix round: close resolves the ports first; a failure is the normal exit 2, nothing written."""
        code, out, err = run_cli('review', 'close', '--feature', 'unit', '--session', SID, '--mode', 'ticket',
                                 '--home', str(self.home), '--data', str(self.data),
                                 '--repo', str(self.home / 'no-such-folder'))
        self.assertEqual(code, 2, (out, err))
        self.assertIn('anomaly:', err)
        self.assertNotIn('Traceback', err)
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])

    def test_no_lens_line_in_the_profile_writes_no_lenses_field(self):
        """AC-1 (choice 2): with no lens line the row has no `lenses` field."""
        write_text(self.home / 'profile.md', '---\nreviewers: team-a\n---\n')
        self.write_ticket()
        code, out, err = self.close()
        self.assertEqual((code, err), (0, ''), out)
        rows = self.jsonl(self.home, 'work-units.jsonl')
        self.assertEqual([(row['stage'], 'lenses' in row) for row in rows], [('review', False)])


class BundleSessionAndHostTest(BundleCase):
    """AC-7, AC-9, D-6: fallback session tokens on start bundles, session env fallback on close bundles,
    and --host forwarding through bundles."""

    def test_build_start_and_review_start_print_fallback_session_token_only_when_no_session_env_is_set(self):
        path = self.write_ticket()
        for label, argv in (('build start', ('build', 'start', path, '--feature', 'unit')),
                            ('review start', ('review', 'start', '--feature', 'unit'))):
            with self.subTest(bundle=label, case='no_env'):
                code, out, err = run_cli(*argv, *self.options(), environ={})
                self.assertEqual((code, err), (0, ''), out)
                session_lines = [line for line in out.splitlines() if line.startswith('session: ')]
                self.assertEqual(len(session_lines), 1, out)
                self.assertRegex(session_lines[0], r'^session: [^\s:]+$')
            with self.subTest(bundle=label, case='env_set'):
                code, out, err = run_cli(*argv, *self.options(), environ={'ANOMALY_SESSION_ID': SID})
                self.assertEqual((code, err), (0, ''), out)
                self.assertFalse([line for line in out.splitlines() if line.startswith('session:')], out)
            with self.subTest(bundle=label, case='option'):
                code, out, err = run_cli(*argv, '--session', SID, *self.options(), environ={})
                self.assertEqual((code, err), (0, ''), out)
                self.assertFalse([line for line in out.splitlines() if line.startswith('session:')], out)
            with self.subTest(bundle=label, case='unfilled_option'):
                code, out, err = run_cli(*argv, '--session', '${CLAUDE_SESSION_ID}', *self.options(), environ={})
                self.assertEqual((code, err), (0, ''), out)
                self.assertEqual(len([line for line in out.splitlines() if line.startswith('session: ')]), 1, out)

    def test_build_start_and_review_start_refuse_a_session_that_is_not_one_word_before_their_first_step(self):
        path = self.write_ticket()
        for label, argv in (('build start', ('build', 'start', path, '--feature', 'unit')),
                            ('review start', ('review', 'start', '--feature', 'unit'))):
            with self.subTest(bundle=label):
                result = run_cli(*argv, '--session', 'two words', *self.options())
                assert_cli_error(self, result, 'session')
                self.assertNotIn('unrecognized', result[2])
                self.assertEqual(result[1], '')
                self.assertEqual(self.jsonl(self.data, 'worklog-starts.jsonl'), [])

    def test_build_close_falls_back_to_session_env_when_omitted_or_unfilled_and_errors_without_session(self):
        for case, extra, environ, expected in (
            ('omitted_anomaly_env', (), {'ANOMALY_SESSION_ID': 'sess-anomaly'}, 'sess-anomaly'),
            ('unfilled_antigravity_env', ('--session', '${CLAUDE_SESSION_ID}'),
             {'ANTIGRAVITY_CONVERSATION_ID': 'sess-ag'}, 'sess-ag'),
            ('omitted_claude_env', (), {'CLAUDE_SESSION_ID': 'sess-claude'}, 'sess-claude'),
        ):
            with self.subTest(case=case):
                path = self.write_ticket(STARTED_TEXT)
                code, out, err = run_cli('build', 'close', path, '--feature', 'unit', '--branch', 'feat/x',
                                         '--merge', self.second, '--changed-lines', '1',
                                         '--model-pick-accepted', '1', '--model-pick-rejected', '0',
                                         *extra, *self.options(), environ=environ)
                self.assertEqual((code, err), (0, ''), out)
                self.assertEqual(self.jsonl(self.home, 'work-units.jsonl')[-1]['session'], expected)
                self.assertEqual(self.jsonl(self.data, 'lens-tally.jsonl')[-1]['session'], expected)

        for case, extra in (('omitted_no_env', ()), ('unfilled_no_env', ('--session', '${CLAUDE_SESSION_ID}'))):
            with self.subTest(case=case):
                path = self.write_ticket(STARTED_TEXT)
                code, out, err = run_cli('build', 'close', path, '--feature', 'unit', '--branch', 'feat/x',
                                         '--merge', self.second, '--changed-lines', '1',
                                         *extra, *self.options(), environ={})
                self.assertEqual(code, 2, (out, err))
                self.assertIn('session', err)
                self.assertEqual(self.read_ticket(), STARTED_TEXT)

    def test_review_close_falls_back_to_session_env_when_omitted_or_unfilled_and_errors_without_session(self):
        for case, extra, environ, expected in (
            ('omitted_anomaly_env', (), {'ANOMALY_SESSION_ID': 'sess-anomaly'}, 'sess-anomaly'),
            ('unfilled_antigravity_env', ('--session', '${CLAUDE_SESSION_ID}'),
             {'ANTIGRAVITY_CONVERSATION_ID': 'sess-ag'}, 'sess-ag'),
            ('omitted_claude_env', (), {'CLAUDE_SESSION_ID': 'sess-claude'}, 'sess-claude'),
        ):
            with self.subTest(case=case):
                code, out, err = run_cli('review', 'close', '--feature', 'unit', '--mode', 'ticket',
                                         '--item', 'code:1:0', *extra, *self.options(), environ=environ)
                self.assertEqual((code, err), (0, ''), out)
                self.assertEqual(self.jsonl(self.home, 'work-units.jsonl')[-1]['session'], expected)
                self.assertEqual(self.jsonl(self.data, 'lens-tally.jsonl')[-1]['session'], expected)

        for case, extra in (('omitted_no_env', ()), ('unfilled_no_env', ('--session', '${CLAUDE_SESSION_ID}'))):
            with self.subTest(case=case):
                path = self.write_ticket()
                code, out, err = run_cli('review', 'close', '--feature', 'unit', '--mode', 'ticket',
                                         '--reviewed', path, self.second, *extra, *self.options(), environ={})
                self.assertEqual(code, 2, (out, err))
                self.assertIn('session', err)
                self.assertNotIn('Reviewed:', self.read_ticket())

    def test_close_bundles_refuse_colon_session_from_env_before_mutating_ticket(self):
        """When tally/item steps require a file-token session, ANOMALY_SESSION_ID='local:7' exits 2 with no ticket edit."""
        path = self.write_ticket(STARTED_TEXT)
        code, out, err = run_cli('build', 'close', path, '--feature', 'unit', '--branch', 'feat/x',
                                 '--merge', self.second, '--changed-lines', '1',
                                 '--model-pick-accepted', '1', '--model-pick-rejected', '0',
                                 *self.options(), environ={'ANOMALY_SESSION_ID': 'local:7'})
        self.assertEqual(code, 2, (out, err))
        self.assertIn('session', err)
        self.assertEqual(self.read_ticket(), STARTED_TEXT)
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])
        self.assertEqual(self.jsonl(self.data, 'lens-tally.jsonl'), [])

        path = self.write_ticket(TICKET_TEXT)
        code, out, err = run_cli('review', 'close', '--feature', 'unit', '--mode', 'ticket',
                                 '--reviewed', path, self.second, '--item', 'code:1:0',
                                 *self.options(), environ={'ANOMALY_SESSION_ID': 'local:7'})
        self.assertEqual(code, 2, (out, err))
        self.assertIn('session', err)
        self.assertEqual(self.read_ticket(), TICKET_TEXT)
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])
        self.assertEqual(self.jsonl(self.data, 'lens-tally.jsonl'), [])

    def test_start_bundles_forward_host_flag_to_ports(self):
        path = self.write_ticket()
        code, out, err = run_cli('build', 'start', path, '--feature', 'unit', '--host', 'generic', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn('host subagent_resume = false', out)
        self.assertIn('host nested_subagents = false', out)

        code, out, err = run_cli('review', 'start', '--feature', 'unit', '--host', 'antigravity', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        self.assertNotIn('model implement = sonnet medium', out)


class ReviewCloseSeverityTest(BundleCase):
    """`review close --severity <lens>:<first|fix>:<B>,<H>,<M>,<L>,<N>` (p1-17 ticket 01: AC-2, AC-4, AC-5, AC-6,
    AC-23, D-11, D-14). The checks and the stored shape are covered through `lens tally add` in test_lens.py."""

    def close(self, *extra):
        return run_cli('review', 'close', '--feature', 'unit', '--session', SID, '--mode', 'ticket', *extra,
                       *self.options())

    def assert_nothing_written(self):
        self.assertNotIn('Reviewed:', self.read_ticket())
        self.assertEqual(self.jsonl(self.home, 'work-units.jsonl'), [])
        self.assertEqual(self.jsonl(self.data, 'lens-tally.jsonl'), [])

    def test_the_tally_line_of_the_lens_gets_the_severity_key_and_the_other_lens_does_not(self):
        """AC-2, AC-6: the other step results stay."""
        path = self.write_ticket()
        code, out, err = self.close('--reviewed', path, self.second, '--item', 'code:2:1', '--item', 'feature:1:0',
                                    '--severity', 'code:first:1,1,0,0,0', '--severity', 'code:fix:0,0,0,1,0')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual([(row['lens'], row['accepted'], row['rejected'], row.get('severity'))
                          for row in self.jsonl(self.data, 'lens-tally.jsonl')],
                         [('code', 2, 1, dict(first=[1, 1, 0, 0, 0], fix=[0, 0, 0, 1, 0])), ('feature', 1, 0, None)])
        self.assertNotIn('severity', self.jsonl(self.data, 'lens-tally.jsonl')[1])
        self.assertIn(f'\nReviewed: {self.second}\n', self.read_ticket())
        self.assertEqual([row['stage'] for row in self.jsonl(self.home, 'work-units.jsonl')], ['review'])

    def test_an_item_without_a_severity_flag_writes_the_line_without_the_key(self):
        """AC-6."""
        self.write_ticket()
        code, out, err = self.close('--item', 'code:2:1')
        self.assertEqual((code, err), (0, ''), out)
        self.assertNotIn('severity', self.jsonl(self.data, 'lens-tally.jsonl')[0])

    def test_a_sum_mismatch_exits_2_with_one_line_naming_both_sums_and_writes_nothing(self):
        """AC-4, D-14: accepted 2 + rejected 1 is 3; the ten counts sum to 5."""
        path = self.write_ticket()
        code, out, err = self.close('--reviewed', path, self.second, '--item', 'code:2:1', '--item', 'feature:1:0',
                                    '--severity', 'code:first:2,1,0,0,0', '--severity', 'code:fix:0,0,1,1,0')
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertTrue(err.startswith('anomaly: '), err)
        for fragment in ('code', '3', '5'):
            self.assertIn(fragment, err)
        self.assert_nothing_written()

    def test_a_refused_severity_writes_no_tally_line_no_reviewed_line_and_no_worklog_row(self):
        """AC-5, AC-23."""
        path = self.write_ticket()
        for name, item, flags in (
            ('four counts', 'code:1:0', ('code:first:1,0,0,0',)),
            ('round name', 'code:1:0', ('code:second:1,0,0,0,0',)),
            ('negative', 'code:1:0', ('code:first:2,-1,0,0,0',)),
            ('lens with no item', 'code:1:0', ('feature:first:1,0,0,0,0',)),
            ('same lens and round twice', 'code:2:0', ('code:first:1,0,0,0,0', 'code:first:0,1,0,0,0')),
            ('interview', 'interview:1:0', ('interview:first:1,0,0,0,0',)),
            ('model_pick', 'model_pick:1:0', ('model_pick:first:1,0,0,0,0',)),
            ('model_pick_wide', 'model_pick_wide:1:0', ('model_pick_wide:first:1,0,0,0,0',)),
        ):
            with self.subTest(case=name):
                argv = ['--reviewed', path, self.second, '--item', item]
                for flag in flags:
                    argv += ['--severity', flag]
                code, out, err = self.close(*argv)
                self.assertEqual(code, 2, (out, err))
                self.assertEqual(len(err.strip().splitlines()), 1, err)
                self.assertIn('--severity', err)
                self.assert_nothing_written()

