"""`lens tally add` and `lens tally sum` through the CLI, in-process: one review run's counts per lens go
to `lens-tally.jsonl` in the data folder (never in home); `sum` writes one batch for a session into the
data folder, in the shape `observe apply` reads, so home `lenses.jsonl` keeps one line per lens per session."""
import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from anomaly_loop import cli, lens, records_lines
from tests.fixtures import NOW, SID, assert_cli_error, denied_writes, run_cli, write_text

OTHER_SID = '22222222-aaaa-bbbb-cccc-000000000002'
TODAY = NOW.date().isoformat()


class LensCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / 'home'
        self.data = self.root / 'data'
        self.tally_path = self.data / 'lens-tally.jsonl'

    def options(self):
        return ['--home', str(self.home), '--data', str(self.data)]

    def add(self, lens='code', accepted=1, rejected=0, session=SID, revised=None, serious=None):
        extra = [] if revised is None else ['--revised', str(revised)]
        extra += [] if serious is None else ['--serious', str(serious)]
        return run_cli('lens', 'tally', 'add', '--session', session, '--lens', lens, '--accepted', str(accepted),
                       '--rejected', str(rejected), *extra, *self.options())

    def add_ok(self, *args, **kwargs):
        code, out, err = self.add(*args, **kwargs)
        self.assertEqual((code, err), (0, ''), out)
        return out

    def add_items(self, *items, session=SID, extra=()):
        """`lens tally add` in the batch form: one `--item lens:accepted:rejected[:revised]` per lens."""
        argv = ['lens', 'tally', 'add', '--session', session]
        for item in items:
            argv += ['--item', item]
        return run_cli(*argv, *extra, *self.options())

    def add_items_ok(self, *args, **kwargs):
        code, out, err = self.add_items(*args, **kwargs)
        self.assertEqual((code, err), (0, ''), out)
        return out

    def sum(self, session=SID, *extra):
        return run_cli('lens', 'tally', 'sum', '--session', session, *self.options(), *extra)

    def summed(self, session=SID):
        """The path `sum` printed (the only stdout line) and the batch in it."""
        code, out, err = self.sum(session)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(len(out.splitlines()), 1, out)
        path = Path(out.strip())
        return path, json.loads(path.read_bytes().decode('utf-8'))

    def tally_lines(self):
        return [json.loads(line) for line in self.tally_path.read_bytes().decode('utf-8').splitlines()]


class RegistryTest(LensCase):
    def help_actions(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main([*argv, '--help'], environ={})
        return re.findall(r'^ {4}([\w-]+)\s{2,}\S', out.getvalue(), re.M)

    def test_lens_is_registered_with_tally_and_tally_with_add_and_sum(self):
        self.assertEqual(self.help_actions('lens'), ['tally'])
        self.assertEqual(sorted(self.help_actions('lens', 'tally')), ['add', 'sum'])

    def test_a_missing_action_is_a_usage_error_on_one_line(self):
        assert_cli_error(self, run_cli('lens'))
        assert_cli_error(self, run_cli('lens', 'tally'))

    def test_every_option_of_add_and_the_session_of_sum_is_required(self):
        base = ['lens', 'tally', 'add', '--session', SID, '--lens', 'code', '--accepted', '1', '--rejected', '0']
        for drop in ('--session', '--lens', '--accepted', '--rejected'):
            with self.subTest(missing=drop):
                argv = list(base)
                at = argv.index(drop)
                del argv[at:at + 2]
                assert_cli_error(self, run_cli(*argv, *self.options()), drop.lstrip('-'))
        assert_cli_error(self, run_cli('lens', 'tally', 'sum', *self.options()), 'session')
        self.assertFalse(self.data.exists())


class AddTest(LensCase):
    def test_one_run_appends_one_line_with_the_counts_in_the_data_folder(self):
        out = self.add_ok('code', 3, 1)
        self.assertEqual(self.tally_lines(), [dict(session=SID, lens='code', accepted=3, rejected=1)])
        self.assertEqual(out.splitlines(), ['tally: code accepted 3, rejected 1'])

    def test_each_run_adds_a_line_and_earlier_lines_stay_as_they_were(self):
        self.add_ok('code', 3, 1)
        first = self.tally_path.read_bytes()
        self.add_ok('code', 2, 0)
        self.add_ok('security', 0, 2, session=OTHER_SID)
        self.assertTrue(self.tally_path.read_bytes().startswith(first))
        self.assertEqual(len(self.tally_lines()), 3)

    def test_the_file_uses_line_feeds_and_ends_with_one(self):
        self.add_ok()
        data = self.tally_path.read_bytes()
        self.assertTrue(data.endswith(b'\n'))
        self.assertNotIn(b'\r', data)

    def test_nothing_is_written_in_home(self):
        self.add_ok()
        self.add_ok('feature', 1, 1)
        self.assertFalse(self.home.exists())

    def test_the_counts_may_be_zero(self):
        self.add_ok('feature', 0, 0)
        self.assertEqual(self.tally_lines()[0]['accepted'], 0)

    def test_without_a_data_folder_it_uses_os_cache_outside_home(self):
        cache_root = self.root / 'cache'
        environ = {'LOCALAPPDATA': str(cache_root), 'XDG_CACHE_HOME': str(cache_root)}
        expected_data = cache_root / 'anomaly' / 'data' if sys.platform == 'win32' else cache_root / 'anomaly'
        code, out, err = run_cli('lens', 'tally', 'add', '--session', SID, '--lens', 'code', '--accepted', '1',
                                 '--rejected', '0', '--home', str(self.home), environ=environ)
        self.assertEqual((code, err), (0, ''), out)
        self.assertTrue((expected_data / 'lens-tally.jsonl').is_file())
        self.assertFalse(self.home.exists())

    def test_a_data_folder_inside_home_is_refused(self):
        inside = self.home / 'data'
        result = run_cli('lens', 'tally', 'add', '--session', SID, '--lens', 'code', '--accepted', '1',
                         '--rejected', '0', '--home', str(self.home), '--data', str(inside))
        assert_cli_error(self, result, 'inside home')
        self.assertFalse(inside.exists())

    def test_the_data_folder_may_come_from_the_environment(self):
        environ = {'ANOMALY_DATA': str(self.data)}
        code, out, err = run_cli('lens', 'tally', 'add', '--session', SID, '--lens', 'code', '--accepted', '1',
                                 '--rejected', '0', '--home', str(self.home), environ=environ)
        self.assertEqual((code, err), (0, ''), out)
        self.assertTrue(self.tally_path.is_file())

    def test_a_session_or_lens_that_is_not_one_token_is_refused_and_nothing_is_written(self):
        for key, bad in (('session', 'two words'), ('session', 'line\nbreak'), ('session', 'x' * 81),
                         ('lens', 'code review'), ('lens', 'a · b'), ('lens', '.code')):
            with self.subTest(key=key, value=bad):
                kwargs = {key: bad}
                assert_cli_error(self, self.add(**kwargs), key)
        self.assertFalse(self.data.exists())

    def test_a_review_mark_that_is_not_one_short_clean_line_is_refused_and_nothing_is_written(self):
        for bad in ('x' * 200, 'two\nlines'):
            with self.subTest(review=bad[:10]):
                assert_cli_error(self, self.add_items('code:1:0', extra=['--review', bad]), 'review')
        self.assertFalse(self.data.exists())

    def test_a_colon_in_the_session_is_refused_because_the_session_names_a_file(self):
        assert_cli_error(self, self.add(session='local:7'), 'session', ':')
        self.assertFalse(self.data.exists())

    def test_the_plan_lens_is_accepted_without_a_profile_and_summed_like_a_core_lens(self):
        """Workflow-plan ticket 07, AC-14: the plan agent's counts go through `lens tally` under `plan`."""
        self.add_ok(lens.PLAN_LENS, 3, 1)
        self.assertEqual([row['lens'] for row in self.tally_lines()], [lens.PLAN_LENS])
        _, batch = self.summed()
        self.assertEqual(batch, {'lenses': [dict(session=SID, lens=lens.PLAN_LENS, accepted=3, rejected=1)]})

    def test_the_interview_lens_is_accepted_without_a_profile_like_the_plan_lens(self):
        """Workflow-plan ticket 09: the interview's recommendation counts go through `lens tally` under `interview`."""
        self.assertEqual(lens.INTERVIEW_LENS, 'interview')
        self.add_ok(lens.INTERVIEW_LENS, 2, 1)
        self.assertEqual([row['lens'] for row in self.tally_lines()], [lens.INTERVIEW_LENS])

    def test_a_lens_name_outside_the_allowed_set_is_refused_with_the_allowed_names_and_nothing_is_written(self):
        """AC-97: on an empty profile the allowed lens names are the three core lenses, `plan`, `interview` and `model_pick`."""
        assert_cli_error(self, self.add('naming'), 'code', 'feature', 'security', lens.PLAN_LENS, lens.INTERVIEW_LENS,
                         'model_pick')
        self.assertFalse(self.data.exists())

    def test_the_model_pick_lens_is_accepted_without_a_profile_like_the_interview_lens_and_summed_into_the_batch(self):
        """Model-roles ticket 07, AC-18: `build` counts an `implement` ticket's pick under `model_pick`."""
        self.assertEqual(lens.MODEL_PICK_LENS, 'model_pick')
        self.add_ok('model_pick', 0, 1)
        self.add_ok('code', 2, 0)
        self.assertEqual([row['lens'] for row in self.tally_lines()], ['model_pick', 'code'])
        _, batch = self.summed()
        self.assertEqual(batch, {'lenses': [dict(session=SID, lens='model_pick', accepted=0, rejected=1),
                                            dict(session=SID, lens='code', accepted=2, rejected=0)]})

    def test_an_environment_reviewer_from_the_reviewers_port_is_a_lens_under_its_adapter_name(self):
        """AC-97: the allowed names follow the profile's reviewers port, so the refusal lists the environment name too."""
        write_text(self.home / 'profile.md', '---\nreviewers: environment-reviewer\n---\n')
        self.add_ok('environment-reviewer', 2, 1)
        self.assertEqual(self.tally_lines()[0]['lens'], 'environment-reviewer')
        assert_cli_error(self, self.add('other-reviewer'), 'environment-reviewer', 'security')

    def test_a_lens_adapter_is_counted_under_its_lens_name_and_its_own_name_is_refused(self):
        """AC-15 (ticket 02 of lens-adapters): a `reviewers.code` line makes `code` the lens, not `org-code`."""
        write_text(self.home / 'profile.md', '---\nreviewers:\n  code: org-code\n---\n')
        self.add_ok('code', 2, 1)
        self.assertEqual(self.tally_lines()[0]['lens'], 'code')
        code, out, err = self.add('org-code')
        assert_cli_error(self, (code, out, err), 'org-code', 'code', 'security')
        allowed = err.split('use one of: ', 1)[1]
        self.assertNotIn('org-code', allowed)
        self.assertIn('code', allowed.replace(',', ' ').split())

    def test_a_revised_count_greater_than_the_accepted_count_is_refused_naming_both(self):
        """AC-97: revised counts accepted findings whose fix differed from the proposed one, so it is a subset."""
        assert_cli_error(self, self.add('code', 4, 0, revised=7), 'revised', 'accepted', '7', '4')
        self.assertFalse(self.data.exists())

    def test_a_serious_count_is_stored_on_the_line_and_printed_with_or_without_a_revised_count(self):
        """AC-37, D-31: `--serious` is optional beside `--revised`; a line without it keeps its shape."""
        out = self.add_ok('code', 5, 1, revised=2, serious=3)
        self.add_ok('feature', 4, 0, serious=0)
        self.assertEqual(self.tally_lines(), [dict(session=SID, lens='code', accepted=5, rejected=1, revised=2, serious=3),
                                              dict(session=SID, lens='feature', accepted=4, rejected=0, serious=0)])
        self.assertIn('serious 3', out)

    def test_a_serious_count_greater_than_the_accepted_count_is_refused_naming_both_and_nothing_is_written(self):
        """AC-37: serious counts accepted Blocker and High findings, so it is a subset of accepted."""
        assert_cli_error(self, self.add('code', 4, 0, serious=7), 'serious', 'accepted', '7', '4')
        self.assertFalse(self.data.exists())

    def test_a_serious_count_that_is_not_a_whole_number_of_zero_or_more_is_refused(self):
        self.add_ok('code', 4, 0, serious=1)
        before = self.tally_path.read_bytes()
        for bad in ('-1', '1.5', 'many'):
            with self.subTest(value=bad):
                assert_cli_error(self, self.add('code', 4, 0, serious=bad), 'serious')
        self.assertEqual(self.tally_path.read_bytes(), before)

    def test_the_item_form_takes_a_serious_count_as_the_fifth_part_and_one_above_accepted_writes_none(self):
        """AC-37, D-11: `--item lens:accepted:rejected:revised:serious`; a bad item refuses the whole call."""
        out = self.add_items_ok('code:13:0:2:5', 'feature:9:1')
        self.assertEqual(self.tally_lines(), [dict(session=SID, lens='code', accepted=13, rejected=0, revised=2, serious=5),
                                              dict(session=SID, lens='feature', accepted=9, rejected=1)])
        self.assertEqual(out.splitlines()[0], 'tally: code accepted 13, rejected 0, revised 2, serious 5')
        before = self.tally_path.read_bytes()
        assert_cli_error(self, self.add_items('security:1:0', 'code:3:1:1:4'), 'serious', 'accepted')
        self.assertEqual(self.tally_path.read_bytes(), before)

    def test_mixing_item_with_the_serious_option_is_refused_and_nothing_is_written(self):
        assert_cli_error(self, self.add_items('code:3:1', extra=('--serious', '1')), '--item', '--serious')
        self.assertFalse(self.data.exists())

    def test_a_count_that_is_not_a_whole_number_of_zero_or_more_is_refused(self):
        for bad in ('-1', '1.5', 'many', ''):
            for key in ('accepted', 'rejected'):
                with self.subTest(key=key, value=bad):
                    kwargs = {key: bad}
                    assert_cli_error(self, self.add(**kwargs))
        self.assertFalse(self.data.exists())

    def test_several_items_write_one_line_per_lens_in_order_and_print_one_tally_line_each(self):
        """AC-30, D-11: `--item lens:accepted:rejected[:revised]` repeats; `revised` is optional per item."""
        out = self.add_items_ok('code:13:0:2', 'feature:9:1', 'security:0:2')
        self.assertEqual(self.tally_lines(), [dict(session=SID, lens='code', accepted=13, rejected=0, revised=2),
                                              dict(session=SID, lens='feature', accepted=9, rejected=1),
                                              dict(session=SID, lens='security', accepted=0, rejected=2)])
        self.assertEqual(out.splitlines(), ['tally: code accepted 13, rejected 0, revised 2',
                                            'tally: feature accepted 9, rejected 1',
                                            'tally: security accepted 0, rejected 2'])
        self.assertFalse(self.home.exists())

    def test_one_invalid_item_among_several_refuses_the_call_and_nothing_is_written(self):
        """AC-30: a bad count, an unknown lens, revised above accepted or a malformed item writes none of the items."""
        self.add_items_ok('security:1:0')
        before = self.tally_path.read_bytes()
        for bad, fragments in (('feature:x:0', ('feature:x:0',)), ('feature:1:-1', ()), ('naming:1:0', ('known lens',)),
                               ('feature:1:0:2', ('revised', 'accepted')), ('feature', ()), ('feature:1', ())):
            with self.subTest(item=bad):
                assert_cli_error(self, self.add_items('code:3:1', bad, 'plan:2:0'), *fragments)
                self.assertEqual(self.tally_path.read_bytes(), before)

    def test_mixing_item_with_the_lens_option_is_refused_and_nothing_is_written(self):
        """AC-30, D-11: the `--lens` form takes one lens; combined with `--item` in one call the call is refused."""
        self.add_items_ok('security:1:0')
        before = self.tally_path.read_bytes()
        assert_cli_error(self, self.add_items('code:3:1', extra=('--lens', 'feature', '--accepted', '1', '--rejected', '0')),
                         '--item', '--lens')
        self.assertEqual(self.tally_path.read_bytes(), before)
        assert_cli_error(self, self.add_items('code:3:1', extra=('--revised', '1')), '--item', '--revised')
        self.assertEqual(self.tally_path.read_bytes(), before)


class DeniedAddTest(LensCase):
    """The calm route of `lens tally add` under a denied data folder (calm-writes ticket 01, D-1, D-10, D-14)."""
    SAVED = 'saved later: lens tally '

    def saved_lines(self, out):
        return [line for line in out.splitlines() if line.startswith('saved later: ')]

    def test_a_denied_data_write_prints_one_saved_later_line_per_lens_and_writes_nothing(self):
        """AC-2: errno 1, 13 and 30."""
        for number in (1, 13, 30):
            with self.subTest(errno=number), denied_writes(self.data, number=number):
                code, out, err = self.add_items('code:3:1', 'feature:2:0:1')
                self.assertEqual((code, err), (0, ''), out)
                self.assertNotIn('[Errno', out)
                saved = self.saved_lines(out)
                self.assertEqual(len(saved), 2, out)
                self.assertTrue(all(line.startswith(self.SAVED) for line in saved), saved)
                rows = [json.loads(line[len(self.SAVED):]) for line in saved]
                self.assertEqual(rows, [dict(session=SID, lens='code', accepted=3, rejected=1),
                                        dict(session=SID, lens='feature', accepted=2, rejected=0, revised=1)])
                self.assertFalse(self.tally_path.exists())

    def test_another_errno_keeps_the_anomaly_line_and_exit_2(self):
        """AC-7: errno 2 is not a denied write."""
        with denied_writes(self.data, number=2):
            code, out, err = self.add_items('code:3:1')
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertEqual(self.saved_lines(out), [])

    def test_every_oserror_on_win32_keeps_the_anomaly_line_and_exit_2(self):
        """AC-7 (D-10): Windows has no sandbox."""
        for number in (1, 13, 30):
            with self.subTest(errno=number), denied_writes(self.data, number=number, platform='win32'):
                code, out, err = self.add_items('code:3:1')
                self.assertEqual(code, 2, (out, err))
                self.assertTrue(err.startswith('anomaly: '), err)
                self.assertEqual(self.saved_lines(out), [])

    def test_an_invalid_batch_under_a_denied_data_folder_keeps_the_refusal_and_prints_no_saved_later_line(self):
        """AC-8: one bad item among valid ones refuses the whole call."""
        with denied_writes(self.data):
            result = self.add_items('code:3:1', 'naming:1:0')
            assert_cli_error(self, result, 'known lens')
            self.assertEqual(self.saved_lines(result[1]), [])


class DeniedSumTest(LensCase):
    """The calm route of `lens tally sum` under a denied data folder (calm-writes ticket 02, D-1, D-10, D-17)."""

    def saved_lines(self, out):
        return [line for line in out.splitlines() if line.startswith('saved later: ')]

    def assert_saved_later(self, result):
        code, out, err = result
        self.assertEqual((code, err), (0, ''), out)
        self.assertNotIn('[Errno', out)
        self.assertEqual(self.saved_lines(out), [f'saved later: lens sum {SID}'])
        self.assertFalse((self.data / f'lens-batch-{SID}.json').exists())
        self.assertEqual([path.name for path in self.data.glob('*') if path.name != 'lens-tally.jsonl'], [])

    def test_a_denied_data_folder_prints_the_saved_later_line_and_writes_no_batch(self):
        """AC-3: the line holds the bare session id, not JSON-quoted."""
        self.add_ok('code', 3, 1)
        with denied_writes(self.data):
            self.assert_saved_later(self.sum())

    def test_a_denied_data_folder_with_no_tally_line_of_the_session_still_prints_the_saved_later_line(self):
        """AC-3 (D-17): the probe runs before the empty check, so no `no lens runs` refusal."""
        self.add_ok('code', 3, 1, session=OTHER_SID)
        with denied_writes(self.data):
            self.assert_saved_later(self.sum())

    def test_a_denied_batch_write_after_the_probe_prints_the_saved_later_line(self):
        """AC-3: errno 1, 13 and 30 on the write itself (the probe passes)."""
        self.add_ok('code', 3, 1)
        for number in (1, 13, 30):
            with self.subTest(errno=number), denied_writes(self.data, number=number, probe=False), \
                    mock.patch('anomaly_loop.files.write_text', side_effect=OSError(number, 'denied')):
                self.assert_saved_later(self.sum())

    def test_another_errno_keeps_the_anomaly_line_and_exit_2(self):
        """AC-7: errno 2 on the batch write."""
        self.add_ok('code', 3, 1)
        with mock.patch('anomaly_loop.files.write_text', side_effect=OSError(2, 'missing')):
            code, out, err = self.sum()
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertEqual(self.saved_lines(out), [])

    def test_every_oserror_on_win32_keeps_the_anomaly_line_and_exit_2(self):
        """AC-7 (D-10): Windows has no sandbox."""
        self.add_ok('code', 3, 1)
        for number in (1, 13, 30):
            with self.subTest(errno=number), denied_writes(self.data, number=number, platform='win32'), \
                    mock.patch('anomaly_loop.files.write_text', side_effect=OSError(number, 'denied')):
                code, out, err = self.sum()
                self.assertEqual(code, 2, (out, err))
                self.assertTrue(err.startswith('anomaly: '), err)
                self.assertEqual(self.saved_lines(out), [])

    def test_invalid_arguments_under_a_denied_data_folder_keep_the_refusal_and_print_no_saved_later_line(self):
        """AC-8: no session."""
        self.add_ok('code', 3, 1)
        with denied_writes(self.data):
            result = run_cli('lens', 'tally', 'sum', *self.options(), environ={})
        assert_cli_error(self, result, 'session')
        self.assertEqual(self.saved_lines(result[1]), [])


class SumTest(LensCase):
    def test_a_sessions_runs_become_one_batch_with_one_line_per_lens(self):
        self.add_ok('code', 3, 1)
        self.add_ok('feature', 2, 0)
        self.add_ok('code', 1, 2)
        self.add_ok('security', 0, 1)
        path, batch = self.summed()
        self.assertEqual(batch, {'lenses': [
            dict(session=SID, lens='code', accepted=4, rejected=3),
            dict(session=SID, lens='feature', accepted=2, rejected=0),
            dict(session=SID, lens='security', accepted=0, rejected=1)]})

    def test_two_lines_of_one_review_and_one_lens_sum_to_the_last_line(self):
        """AC-22: a second close of one review does not count its lens twice. A line with no mark adds as in the first test."""
        mark = lens.review_mark('feat', '01')
        self.add_items_ok('code:3:1', 'feature:2:0', extra=['--review', mark])
        self.add_items_ok('code:4:2', extra=['--review', mark])
        _, batch = self.summed()
        self.assertEqual(batch, {'lenses': [dict(session=SID, lens='code', accepted=4, rejected=2),
                                            dict(session=SID, lens='feature', accepted=2, rejected=0)]})

    def test_lines_of_two_reviews_add(self):
        """AC-22: the last line of each review is kept and the reviews add."""
        first, second = lens.review_mark('feat', '01'), lens.review_mark('feat', '02')
        self.add_items_ok('code:3:1', extra=['--review', first])
        self.add_items_ok('code:1:0', extra=['--review', first])
        self.add_items_ok('code:2:2', extra=['--review', second])
        _, batch = self.summed()
        self.assertEqual(batch, {'lenses': [dict(session=SID, lens='code', accepted=3, rejected=2)]})

    def test_the_batch_is_written_into_the_data_folder_never_into_home(self):
        self.add_ok()
        path, _ = self.summed()
        self.assertTrue(path.is_absolute(), path)
        self.assertEqual(path.parent, self.data)
        self.assertFalse(self.home.exists())

    def test_each_session_has_its_own_batch_file_so_two_sessions_never_overwrite_each_other(self):
        self.add_ok('code', 3, 1)
        self.add_ok('security', 1, 0, session=OTHER_SID)
        path, batch = self.summed(SID)
        other_path, other_batch = self.summed(OTHER_SID)
        self.assertNotEqual(path, other_path)
        self.assertIn(SID, path.name)
        self.assertEqual(json.loads(path.read_bytes().decode('utf-8')), batch)
        self.assertEqual([row['lens'] for row in other_batch['lenses']], ['security'])

    def test_only_the_named_session_is_summed(self):
        self.add_ok('code', 3, 1)
        self.add_ok('code', 5, 5, session=OTHER_SID)
        self.add_ok('security', 1, 0, session=OTHER_SID)
        _, batch = self.summed(SID)
        self.assertEqual(batch, {'lenses': [dict(session=SID, lens='code', accepted=3, rejected=1)]})
        _, batch = self.summed(OTHER_SID)
        self.assertEqual([(row['lens'], row['accepted']) for row in batch['lenses']], [('code', 5), ('security', 1)])

    def test_summing_again_gives_the_same_batch_and_leaves_the_tally_alone(self):
        self.add_ok('code', 3, 1)
        tally = self.tally_path.read_bytes()
        path, first = self.summed()
        again_path, again = self.summed()
        self.assertEqual((again_path, again), (path, first))
        self.assertEqual(self.tally_path.read_bytes(), tally)

    def test_a_run_added_after_a_sum_is_in_the_next_sum(self):
        self.add_ok('code', 1, 0)
        self.summed()
        self.add_ok('code', 1, 1)
        _, batch = self.summed()
        self.assertEqual(batch['lenses'][0]['accepted'], 2)

    def test_a_run_without_revised_counts_0_there_and_a_lens_with_no_revised_run_has_no_revised(self):
        self.add_ok('code', 3, 1, revised=1)
        self.add_ok('code', 2, 0)
        self.add_ok('feature', 1, 0)
        _, batch = self.summed()
        self.assertEqual(batch['lenses'], [dict(session=SID, lens='code', accepted=5, rejected=1, revised=1),
                                           dict(session=SID, lens='feature', accepted=1, rejected=0)])

    def test_a_run_without_serious_counts_0_there_and_a_lens_with_no_serious_run_has_no_serious(self):
        """AC-37, D-31: `sum` keeps the serious count the way it keeps revised."""
        self.add_ok('code', 3, 1, serious=2)
        self.add_ok('code', 2, 0)
        self.add_ok('code', 1, 0, serious=1)
        self.add_ok('feature', 1, 0)
        _, batch = self.summed()
        self.assertEqual(batch['lenses'], [dict(session=SID, lens='code', accepted=6, rejected=1, serious=3),
                                           dict(session=SID, lens='feature', accepted=1, rejected=0)])

    def test_the_batch_file_uses_line_feeds(self):
        self.add_ok()
        path, _ = self.summed()
        self.assertNotIn(b'\r', path.read_bytes())

    def test_a_session_with_no_runs_is_an_error_naming_it(self):
        self.add_ok('code', 1, 0, session=OTHER_SID)
        assert_cli_error(self, self.sum(SID), SID)

    def test_with_no_tally_file_at_all_it_is_the_same_error(self):
        assert_cli_error(self, self.sum(SID), SID)

    def test_a_session_that_is_not_one_token_is_refused(self):
        assert_cli_error(self, self.sum('two words'), 'session')

    def test_a_colon_in_the_session_is_refused_before_any_batch_file_is_made(self):
        self.data.mkdir()
        self.tally_path.write_bytes(b'{"session":"local:7","lens":"code","accepted":1,"rejected":0}\n')
        assert_cli_error(self, self.sum('local:7'), 'session', ':')
        self.assertEqual([path.name for path in self.data.iterdir()], ['lens-tally.jsonl'])

    def test_without_a_data_folder_it_uses_os_cache_outside_home(self):
        cache_root = self.root / 'cache'
        environ = {'LOCALAPPDATA': str(cache_root), 'XDG_CACHE_HOME': str(cache_root)}
        expected_data = cache_root / 'anomaly' / 'data' if sys.platform == 'win32' else cache_root / 'anomaly'
        code, out, err = run_cli('lens', 'tally', 'add', '--session', SID, '--lens', 'code', '--accepted', '1',
                                 '--rejected', '0', '--home', str(self.home), environ=environ)
        self.assertEqual((code, err), (0, ''), out)
        code, out, err = run_cli('lens', 'tally', 'sum', '--session', SID, '--home', str(self.home), environ=environ)
        self.assertEqual((code, err), (0, ''), out)
        batch_path = Path(out.strip())
        self.assertTrue(batch_path.is_file())
        self.assertTrue(batch_path.resolve().is_relative_to(expected_data.resolve()))
        self.assertFalse(self.home.exists())

    def test_a_damaged_line_in_the_tally_is_skipped_and_the_rest_is_summed(self):
        self.add_ok('code', 2, 0)
        with open(self.tally_path, 'a', encoding='utf-8', newline='\n') as f:
            f.write('not json\n')
        self.add_ok('code', 1, 1)
        _, batch = self.summed()
        self.assertEqual(batch['lenses'], [dict(session=SID, lens='code', accepted=3, rejected=1)])


class SumSeverityTest(unittest.TestCase):
    """`lens.sum_runs` and the `severity` key (p1-17 ticket 02: AC-8, AC-13, D-6, D-18, D-19, D-22)."""

    def row(self, lens_name='code', accepted=2, rejected=0, severity=None, review=None):
        row = dict(session=SID, lens=lens_name, accepted=accepted, rejected=rejected)
        if severity is not None:
            row['severity'] = severity
        if review is not None:
            row['review'] = review
        return row

    def test_the_lists_add_per_lens_and_round_over_the_last_line_of_each_review(self):
        """AC-8: ADR-0082 keeps the last line of a review; the lists of two reviews add position by position."""
        first, second = lens.review_mark('feat', '01'), lens.review_mark('feat', '02')
        rows = [self.row(accepted=3, rejected=1, severity=dict(first=[1, 1, 1, 0, 0], fix=[0, 0, 0, 1, 0]), review=first),
                self.row(accepted=1, rejected=0, severity=dict(first=[0, 0, 1, 0, 0], fix=[0, 0, 0, 0, 0]), review=first),
                self.row(accepted=2, rejected=2, severity=dict(first=[0, 1, 0, 1, 0], fix=[1, 0, 0, 0, 1]), review=second)]
        self.assertEqual(lens.sum_runs(rows, SID), [
            dict(session=SID, lens='code', accepted=3, rejected=2,
                 severity=dict(first=[0, 1, 1, 1, 0], fix=[1, 0, 0, 0, 1]))])

    def test_a_lens_with_no_line_carrying_severity_gets_no_key_beside_one_that_has_it(self):
        """AC-8 (D-6)."""
        rows = [self.row('code', 2, 0, severity=dict(first=[1, 1, 0, 0, 0], fix=[0, 0, 0, 0, 0])),
                self.row('feature', 1, 0)]
        batch = lens.sum_runs(rows, SID)
        self.assertEqual(batch[0]['severity'], dict(first=[1, 1, 0, 0, 0], fix=[0, 0, 0, 0, 0]))
        self.assertNotIn('severity', batch[1])

    def test_a_lens_with_a_kept_line_lacking_a_well_formed_key_gets_no_key_and_its_counts_still_add(self):
        """D-22: a list summed over only some lines would not sum to accepted plus rejected, so the batch has no key."""
        good = dict(first=[1, 1, 0, 0, 0], fix=[0, 0, 0, 0, 0])
        bad = dict(first=[1, 1, 1, 1, 0], fix=[1, 0, 0, 0, 0])
        for name, other in (('no key', self.row(accepted=1, rejected=0, review=lens.review_mark('feat', '02'))),
                            ('malformed key', self.row(accepted=1, rejected=0, severity=bad,
                                                       review=lens.review_mark('feat', '02')))):
            with self.subTest(other=name):
                rows = [self.row(accepted=2, rejected=0, severity=good, review=lens.review_mark('feat', '01')), other]
                self.assertEqual(lens.sum_runs(rows, SID), [dict(session=SID, lens='code', accepted=3, rejected=0)])

    def test_a_keyless_line_with_no_findings_counts_as_zeros_beside_a_keyed_line(self):
        """A keyless 0/0 line adds ten zeros; the keyed line's lists stay the key."""
        keyed = dict(first=[1, 1, 0, 0, 0], fix=[0, 0, 0, 0, 0])
        rows = [self.row(accepted=2, rejected=0, severity=keyed, review=lens.review_mark('feat', '01')),
                self.row(accepted=0, rejected=0, review=lens.review_mark('feat', '02'))]
        self.assertEqual(lens.sum_runs(rows, SID), [dict(session=SID, lens='code', accepted=2, rejected=0, severity=keyed)])

    def test_a_lens_with_only_keyless_empty_lines_gets_no_key(self):
        """An `interview` lens with a 0/0 line alone has no keyed line, so no ten-zeros key."""
        self.assertEqual(lens.sum_runs([self.row('interview', 0, 0)], SID),
                         [dict(session=SID, lens='interview', accepted=0, rejected=0)])

    def test_a_malformed_key_is_ignored_while_the_lines_counts_still_add(self):
        """AC-13 (D-19, D-22): a key with a wrong sum drops from the batch; accepted and rejected still count."""
        bad = dict(first=[1, 1, 1, 1, 0], fix=[1, 0, 0, 0, 0])
        self.assertEqual(lens.sum_runs([self.row(accepted=2, rejected=1, severity=bad)], SID),
                         [dict(session=SID, lens='code', accepted=2, rejected=1)])


class ObserveHandOffTest(LensCase):
    """The review skill's sequence: tally add per run, tally sum, then one `observe apply --file <path>`."""

    def apply(self, path):
        return run_cli('observe', 'apply', '--home', str(self.home), '--file', str(path))

    def lens_rows(self):
        return [(row['session_id'], row['lens'], row['accepted'], row['rejected'])
                for row in records_lines.load_lenses(self.home)]

    def test_apply_puts_each_lens_once_into_home_with_the_summed_counts(self):
        self.add_ok('code', 3, 1)
        self.add_ok('feature', 2, 0)
        self.add_ok('code', 1, 2)
        path, _ = self.summed()
        code, out, err = self.apply(path)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lens_rows(), [(SID, 'code', 4, 3), (SID, 'feature', 2, 0)])
        self.assertIn('lens: code logged (accepted 4, rejected 3)', out.splitlines())
        self.assertEqual(records_lines.load_lenses(self.home)[0]['date'], TODAY)

    def test_the_model_pick_wide_lens_is_accepted_and_apply_logs_it_like_model_pick(self):
        """Cost-levers ticket 02, AC-6: `build` counts an `implement_wide` ticket's pick under `model_pick_wide`, apart from `model_pick`."""
        self.add_ok('model_pick_wide', 0, 1)
        self.add_ok('model_pick', 1, 0)
        path, _ = self.summed()
        code, out, err = self.apply(path)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lens_rows(), [(SID, 'model_pick_wide', 0, 1), (SID, 'model_pick', 1, 0)])
        self.assertIn('lens: model_pick_wide logged (accepted 0, rejected 1)', out.splitlines())

    def test_a_revised_count_is_summed_and_reaches_home_beside_the_two_counts(self):
        """AC-97: `--revised` adds `revised` to the tally line, the summed batch line and the home line."""
        self.add_ok('code', 3, 1, revised=1)
        self.add_ok('code', 2, 0, revised=2)
        self.assertEqual(self.tally_lines()[0], dict(session=SID, lens='code', accepted=3, rejected=1, revised=1))
        path, batch = self.summed()
        self.assertEqual(batch, {'lenses': [dict(session=SID, lens='code', accepted=5, rejected=1, revised=3)]})
        code, out, err = self.apply(path)
        self.assertEqual((code, err), (0, ''), out)
        row = records_lines.load_lenses(self.home)[0]
        self.assertEqual((row['accepted'], row['rejected'], row['revised']), (5, 1, 3))

    def test_a_serious_count_reaches_home_beside_the_other_counts(self):
        """AC-37, D-31: the summed `serious` passes `observe apply` and is stored on the home line."""
        self.add_ok('code', 3, 1, serious=2)
        self.add_ok('code', 2, 0, serious=1)
        path, _ = self.summed()
        code, out, err = self.apply(path)
        self.assertEqual((code, err), (0, ''), out)
        row = records_lines.load_lenses(self.home)[0]
        self.assertEqual((row['accepted'], row['rejected'], row['serious']), (5, 1, 3))

    def test_without_revised_the_home_line_keeps_its_two_counts(self):
        """AC-97: two-count lines stay as they were (the tally and batch lines are pinned by AddTest and SumTest)."""
        self.add_ok('code', 3, 1)
        path, _ = self.summed()
        self.apply(path)
        self.assertEqual(set(records_lines.load_lenses(self.home)[0]),
                         {'session_id', 'date', 'lens', 'accepted', 'rejected'})

    def test_applying_the_same_batch_again_changes_nothing(self):
        self.add_ok('code', 3, 1)
        path, _ = self.summed()
        self.apply(path)
        before = (self.home / 'lenses.jsonl').read_bytes()
        code, out, err = self.apply(path)
        self.assertEqual((code, err), (0, ''))
        self.assertIn('skipped: lens code already logged for this session', out.splitlines())
        self.assertEqual((self.home / 'lenses.jsonl').read_bytes(), before)

    def test_the_tally_itself_never_reaches_home(self):
        self.add_ok('code', 3, 1)
        path, _ = self.summed()
        self.apply(path)
        self.assertEqual(sorted(p.name for p in self.home.iterdir() if p.is_file()), ['INDEX.md', 'lenses.jsonl'])
        self.assertNotIn(b'lens-tally', (self.home / 'lenses.jsonl').read_bytes())

    def test_a_lens_with_no_findings_is_skipped_by_observe_not_by_the_tally(self):
        self.add_ok('code', 0, 0)
        self.add_ok('feature', 1, 0)
        path, batch = self.summed()
        self.assertEqual(len(batch['lenses']), 2)
        code, out, err = self.apply(path)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lens_rows(), [(SID, 'feature', 1, 0)])
        self.assertIn('skipped: lens code has no accepted or rejected findings', out.splitlines())


class SessionFallbackTest(LensCase):
    """AC-7, D-6: `lens tally add` and `lens tally sum` resolve session from env when --session is omitted or unfilled."""

    def test_lens_tally_add_and_sum_fall_back_to_session_env_vars_when_omitted_or_unfilled(self):
        cases = (
            ('anomaly_env', (), {'ANOMALY_SESSION_ID': 'sess-anomaly', 'ANTIGRAVITY_CONVERSATION_ID': 'sess-ag',
                                 'CLAUDE_SESSION_ID': 'sess-claude'}, 'sess-anomaly'),
            ('antigravity_env', (), {'ANTIGRAVITY_CONVERSATION_ID': 'sess-ag', 'CLAUDE_SESSION_ID': 'sess-claude'},
             'sess-ag'),
            ('claude_env', (), {'CLAUDE_SESSION_ID': 'sess-claude'}, 'sess-claude'),
            ('unfilled_placeholder', ('--session', '${CLAUDE_SESSION_ID}'), {'ANTIGRAVITY_CONVERSATION_ID': 'sess-ag'},
             'sess-ag'),
        )
        for name, extra, environ, expected in cases:
            with self.subTest(case=name):
                code, out, err = run_cli('lens', 'tally', 'add', *extra, '--lens', 'code', '--accepted', '1',
                                         '--rejected', '0', *self.options(), environ=environ)
                self.assertEqual((code, err), (0, ''), out)
                self.assertEqual(self.tally_lines()[-1]['session'], expected)

                code, out, err = run_cli('lens', 'tally', 'sum', *extra, *self.options(), environ=environ)
                self.assertEqual((code, err), (0, ''), out)
                batch_path = Path(out.strip())
                self.assertEqual(batch_path.name, f'lens-batch-{expected}.json')
                batch = json.loads(batch_path.read_bytes().decode('utf-8'))
                self.assertEqual(batch['lenses'][0]['session'], expected)

    def test_lens_tally_add_and_sum_error_cleanly_when_session_is_missing_or_unfilled_with_no_env(self):
        for case, extra in (('omitted', ()), ('unfilled', ('--session', '${CLAUDE_SESSION_ID}'))):
            with self.subTest(case=case):
                add_res = run_cli('lens', 'tally', 'add', *extra, '--lens', 'code', '--accepted', '1',
                                  '--rejected', '0', *self.options(), environ={})
                assert_cli_error(self, add_res, 'session')
                sum_res = run_cli('lens', 'tally', 'sum', *extra, *self.options(), environ={})
                assert_cli_error(self, sum_res, 'session')
        self.assertFalse(self.data.exists())


class SeverityAddTest(LensCase):
    """`lens tally add --severity <lens>:<first|fix>:<B>,<H>,<M>,<L>,<N>` (p1-17 ticket 01: AC-1 to AC-3, AC-5, AC-7,
    AC-11, AC-23, D-11, D-14, D-18). `review close` shares the checks; its own tests are in test_bundle.py."""
    SAVED = 'saved later: lens tally '

    def severe(self, *items, flags=()):
        extra = []
        for flag in flags:
            extra += ['--severity', flag]
        return self.add_items(*items, extra=extra)

    def test_both_rounds_are_stored_as_two_lists_in_severity_order_and_the_other_counts_stay(self):
        """AC-1, AC-2, AC-7, D-18."""
        code, out, err = self.severe('code:3:1:1:2', 'feature:1:0',
                                     flags=('code:first:1,1,1,0,0', 'code:fix:0,0,0,1,0'))
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(out.splitlines(), [
            'tally: code accepted 3, rejected 1, revised 1, serious 2, severity first [1, 1, 1, 0, 0] fix [0, 0, 0, 1, 0]',
            'tally: feature accepted 1, rejected 0'])
        self.assertEqual(self.tally_lines(), [
            dict(session=SID, lens='code', accepted=3, rejected=1, revised=1, serious=2,
                 severity=dict(first=[1, 1, 1, 0, 0], fix=[0, 0, 0, 1, 0])),
            dict(session=SID, lens='feature', accepted=1, rejected=0)])

    def test_the_lens_form_takes_the_same_flag_and_writes_the_same_key(self):
        """AC-7."""
        code, out, err = run_cli('lens', 'tally', 'add', '--session', SID, '--lens', 'plan', '--accepted', '2',
                                 '--rejected', '0', '--severity', 'plan:first:0,1,0,1,0', *self.options())
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.tally_lines(), [dict(session=SID, lens='plan', accepted=2, rejected=0,
                                                   severity=dict(first=[0, 1, 0, 1, 0], fix=[0, 0, 0, 0, 0]))])

    def test_a_round_that_is_not_passed_is_five_zeros(self):
        """AC-3: either round alone."""
        self.severe('code:2:0', 'security:1:0', flags=('code:first:1,0,1,0,0', 'security:fix:0,0,0,0,1'))
        self.assertEqual([line['severity'] for line in self.tally_lines()],
                         [dict(first=[1, 0, 1, 0, 0], fix=[0, 0, 0, 0, 0]),
                          dict(first=[0, 0, 0, 0, 0], fix=[0, 0, 0, 0, 1])])

    def test_an_item_without_a_severity_flag_writes_no_severity_key(self):
        """AC-6 for the same writer."""
        self.severe('code:2:0', 'feature:1:0', flags=('code:first:2,0,0,0,0',))
        self.assertNotIn('severity', self.tally_lines()[1])

    def test_a_refused_severity_writes_nothing_and_leaves_the_file_as_it_was(self):
        """AC-5, AC-23, D-14: one line on stderr in each case, valid items of the call not written either."""
        self.add_items_ok('security:1:0')
        before = self.tally_path.read_bytes()
        good = 'code:first:1,0,0,0,0'
        for name, flags, fragments in (
            ('four counts', ('code:first:1,0,0,0',), ('code:first:1,0,0,0',)),
            ('six counts', ('code:first:1,0,0,0,0,0',), ()),
            ('round name', ('code:second:1,0,0,0,0',), ('first', 'fix')),
            ('negative', ('code:first:2,-1,0,0,0',), ()),
            ('not a number', ('code:first:x,0,0,0,0',), ()),
            ('no round or counts', ('code',), ()),
            ('lens with no item', (good, 'feature:first:1,0,0,0,0'), ('feature',)),
            ('same lens and round twice', (good, 'code:first:0,1,0,0,0'), ('code', 'first')),
            ('sum above', ('code:first:1,1,1,1,0',), ('4', '2')),
            ('sum below', ('code:first:0,0,0,0,0',), ('0', '2')),
            ('sum over both rounds', ('code:first:1,0,0,0,0', 'code:fix:1,1,0,0,0'), ('3', '2')),
        ):
            with self.subTest(case=name):
                assert_cli_error(self, self.severe('code:2:0', 'plan:1:0', flags=flags), '--severity', *fragments)
                self.assertEqual(self.tally_path.read_bytes(), before)
        with self.subTest(case='lens with two items'):
            assert_cli_error(self, self.severe('code:2:0', 'code:1:0', flags=(good,)), '--severity', 'code')
            self.assertEqual(self.tally_path.read_bytes(), before)

    def test_a_sum_that_differs_from_accepted_plus_rejected_names_both_sums(self):
        """AC-7, D-14: accepted 3 + rejected 1 is 4; the ten counts sum to 7."""
        assert_cli_error(self, self.severe('code:3:1', flags=('code:first:3,2,0,0,0', 'code:fix:0,0,1,1,0')),
                         'code', '4', '7')
        self.assertFalse(self.data.exists())

    def test_the_same_lens_in_both_rounds_is_not_a_duplicate(self):
        """AC-5 counts a repeat of one lens and one round only."""
        code, out, err = self.severe('code:2:0', flags=('code:first:1,0,0,0,0', 'code:fix:0,1,0,0,0'))
        self.assertEqual((code, err), (0, ''), out)

    def test_a_lens_that_is_not_a_reviewer_is_refused_in_both_forms_and_nothing_is_written(self):
        """AC-23, D-1 (Amended 2026-12-09: model_pick_wide too)."""
        for name in ('interview', 'model_pick', 'model_pick_wide'):
            with self.subTest(lens=name, form='item'):
                assert_cli_error(self, self.severe(f'{name}:1:0', flags=(f'{name}:first:1,0,0,0,0',)), name, '--severity')
                self.assertFalse(self.data.exists())
            with self.subTest(lens=name, form='lens'):
                result = run_cli('lens', 'tally', 'add', '--session', SID, '--lens', name, '--accepted', '1',
                                 '--rejected', '0', '--severity', f'{name}:first:1,0,0,0,0', *self.options())
                assert_cli_error(self, result, name, '--severity')
                self.assertFalse(self.data.exists())

    def test_those_lenses_still_write_their_line_without_a_severity_flag(self):
        """D-1 only refuses the flag."""
        self.add_items_ok('interview:1:0', 'model_pick_wide:1:0')
        self.assertTrue(all('severity' not in line for line in self.tally_lines()))

    def test_a_denied_write_prints_the_severity_key_in_its_saved_later_line(self):
        """AC-11, ADR-0076."""
        with denied_writes(self.data):
            code, out, err = self.severe('code:2:0', flags=('code:first:1,1,0,0,0',))
        self.assertEqual((code, err), (0, ''), out)
        saved = [line for line in out.splitlines() if line.startswith(self.SAVED)]
        self.assertEqual([json.loads(line[len(self.SAVED):]) for line in saved],
                         [dict(session=SID, lens='code', accepted=2, rejected=0,
                               severity=dict(first=[1, 1, 0, 0, 0], fix=[0, 0, 0, 0, 0]))])
        self.assertFalse(self.tally_path.exists())


class SeverityWellFormedTest(unittest.TestCase):
    """`lens.severity_well_formed(line) -> bool` (D-22): True when the line's `severity` key has both rounds, five
    counts of 0 or more in each, and ten counts that sum to the line's accepted plus rejected."""

    def line(self, severity):
        return dict(session=SID, lens='code', accepted=3, rejected=1, severity=severity)

    def test_a_key_with_both_rounds_five_counts_each_and_the_right_sum_is_well_formed(self):
        self.assertIs(lens.severity_well_formed(self.line(dict(first=[1, 1, 1, 0, 0], fix=[0, 0, 0, 1, 0]))), True)
        self.assertIs(lens.severity_well_formed(self.line(dict(first=[0, 0, 0, 0, 0], fix=[0, 0, 2, 2, 0]))), True)

    def test_each_malformed_shape_is_not_well_formed(self):
        good = [1, 1, 1, 0, 0]
        for name, severity in (
            ('no fix round', dict(first=good)),
            ('no first round', dict(fix=[1, 1, 1, 1, 0])),
            ('an extra round', dict(first=good, fix=[1, 0, 0, 0, 0], later=[0, 0, 0, 0, 0])),
            ('four counts', dict(first=[1, 1, 1, 0], fix=[1, 0, 0, 0, 0])),
            ('six counts', dict(first=[1, 1, 1, 0, 0, 0], fix=[1, 0, 0, 0, 0])),
            ('a negative count', dict(first=[2, 2, 1, 0, -1], fix=[1, 0, 0, 0, 0])),
            ('a text count', dict(first=['1', 1, 1, 0, 0], fix=[1, 0, 0, 0, 0])),
            ('a fraction', dict(first=[1.5, 0.5, 1, 0, 0], fix=[1, 0, 0, 0, 0])),
            ('a list instead of a map', [good, good]),
            ('a text', 'first'),
            ('null', None),
            ('a round that is not a list', dict(first=5, fix=[0, 0, 0, 0, 0])),
        ):
            with self.subTest(case=name):
                self.assertIs(lens.severity_well_formed(self.line(severity)), False)

    def test_a_sum_that_is_not_accepted_plus_rejected_is_not_well_formed(self):
        for name, severity in (('above', dict(first=[1, 1, 1, 1, 0], fix=[1, 0, 0, 0, 0])),
                               ('below', dict(first=[1, 0, 0, 0, 0], fix=[0, 0, 0, 0, 0]))):
            with self.subTest(case=name):
                self.assertIs(lens.severity_well_formed(self.line(severity)), False)


class SeverityDocsTest(unittest.TestCase):
    """AC-22: ADR-0087 records the decision and closes the second open item of ADR-0082."""
    ADR_DIR = Path(__file__).resolve().parents[3] / 'docs' / 'adr'

    def read(self, name):
        return (self.ADR_DIR / name).read_bytes().decode('utf-8')

    def test_adr_0087_has_its_decision_why_and_revisit_lines(self):
        text = self.read('0087-a-lens-line-counts-findings-by-severity-and-round.md')
        for label in ('Decision:', 'Why:', 'Revisit:'):
            with self.subTest(label=label):
                self.assertTrue([line for line in text.splitlines() if line.startswith(label) and line[len(label):].strip()])

    def test_the_second_open_box_of_adr_0082_is_ticked_with_a_pointer_to_adr_0087(self):
        text = self.read('0082-a-lens-line-names-its-review-and-a-count-can-be-lowered.md')
        boxes = [line for line in text.split('\n## Open', 1)[1].splitlines() if re.match(r'- \[[ xX]\]', line)]
        self.assertGreaterEqual(len(boxes), 2)
        self.assertRegex(boxes[1], r'^- \[[xX]\]')
        self.assertIn('ADR-0087', boxes[1])


class SeverityReferenceTest(unittest.TestCase):
    """AC-21: docs/reference.md and the CONTEXT.md lens row describe the severity key, the flag, the sum check and the digest tail."""
    ROOT = Path(__file__).resolve().parents[3]

    def reference(self):
        return (self.ROOT / 'docs' / 'reference.md').read_bytes().decode('utf-8')

    def test_reference_names_the_severity_key_the_flag_and_the_sum_check_in_one_block(self):
        from tests.test_cli import assert_one_sentence_of_text
        assert_one_sentence_of_text(self, self.reference(),
                                    [r'--severity\b', r'\bseverity key\b', r'\bfirst\b.*\bfix\b', r'accepted plus rejected'],
                                    'no one block of docs/reference.md names the --severity flag, the severity key and the sum check')

    def test_reference_names_the_fix_rounds_tail_in_the_digest_block(self):
        from tests.test_cli import assert_one_sentence_of_text
        assert_one_sentence_of_text(self, self.reference(), [r'## Lenses', r'fix rounds:', r'Low/Nit'],
                                    'no one block of docs/reference.md names the Lenses heading and the fix rounds tail')

    def test_the_lens_row_of_the_glossary_names_severity_and_round(self):
        rows = [row for row in (self.ROOT / 'CONTEXT.md').read_text(encoding='utf-8').splitlines()
                if row.startswith('| **lens** |')]
        self.assertEqual(len(rows), 1)
        self.assertRegex(rows[0], r'severity')
        self.assertRegex(rows[0], r'\bround\b')

