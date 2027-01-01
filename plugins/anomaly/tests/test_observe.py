import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from anomaly_loop import addenda, constants, files, observe, records, records_lines
from tests.fixtures import (NOW, SID, GitFixture, anomaly_text, bulk_problems, denied_writes, observed, run_cli,
                            write_anomaly_text, write_batch, write_experiment_anomaly, write_text)

TODAY = NOW.date().isoformat()
OTHER_SID = '22222222-aaaa-bbbb-cccc-000000000002'


class ObserveCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.home = self.root / 'home'
        self.batch_path = self.root / 'data' / 'batch.json'

    def apply(self, *sightings, now=NOW, lower=False, **batch):
        write_batch(self.batch_path, sightings=list(sightings), **batch)
        flags = ['--lower'] if lower else []
        return run_cli('observe', 'apply', '--home', str(self.home), '--file', str(self.batch_path), *flags, now=now)

    def anomaly(self, signature='slow-check'):
        return records.read_anomaly(records.anomaly_path(self.home, signature))

    def stored(self):
        """Every file under home with its bytes."""
        return {path: path.read_bytes() for path in self.home.rglob('*') if path.is_file()}



class CategorySplitTest(unittest.TestCase):
    def test_seven_environment_and_six_workflow_categories_cover_the_thirteen_exactly(self):
        self.assertEqual(len(constants.ENVIRONMENT_CATEGORIES), 7)
        self.assertEqual(len(constants.WORKFLOW_CATEGORIES), 6)
        both = constants.ENVIRONMENT_CATEGORIES + constants.WORKFLOW_CATEGORIES
        self.assertEqual(both, constants.CATEGORIES)
        self.assertEqual(len(set(both)), 13)
        self.assertIn('tool-economy', constants.ENVIRONMENT_CATEGORIES)
        self.assertIn('late-catch', constants.WORKFLOW_CATEGORIES)


class NewAnomalyTest(ObserveCase):
    def test_a_new_signature_creates_one_anomaly_with_one_sighting(self):
        code, out, err = self.apply(observed(), observed('small-one', effort=' S '), observed('large-one', effort='L'))
        self.assertEqual((code, err), (0, ''))
        self.assertIn('logged: slow-check (new)', out.splitlines())
        found = self.anomaly()
        self.assertEqual((found.kind, found.category, found.target, found.scope, found.impact),
                         ('problem', 'automated-checks', 'scripts/check.sh', 'repo:demo', 2))
        self.assertEqual((found.occurrences, found.status, found.effort, found.fixed_by), (1, 'open', 'M', ''))
        self.assertEqual((self.anomaly('small-one').effort, self.anomaly('large-one').effort), ('S', 'L'))
        self.assertEqual((found.first_seen, found.last_seen), (TODAY, TODAY))
        self.assertEqual((found.summary, found.proposed_fix),
                         ('The check runs every test twice.', 'Run the fast suite first.'))
        self.assertEqual(found.sightings, [f'{TODAY} · demo · {SID} · the check took long again'])

    def test_a_new_win_needs_no_fix_and_no_effort(self):
        code, _, _ = self.apply(observed('review-caught-race', kind='win', category='late-catch', fix='',
                                         summary='The review found a race before merge.'))
        self.assertEqual(code, 0)
        found = self.anomaly('review-caught-race')
        self.assertEqual((found.kind, found.proposed_fix, found.effort), ('win', '', ''))

    def test_a_new_problem_without_an_effort_is_refused_and_nothing_is_written(self):
        bare = {key: value for key, value in observed('no-effort').items() if key != 'effort'}
        code, out, err = self.apply(observed('a-first'), bare,
                                    lenses=[dict(session=SID, lens='reviewer-a', accepted=1, rejected=0)],
                                    kind=dict(session=SID, kind='build'))
        self.assertEqual(code, 2, out)
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertIn('effort is required for a new problem', err)
        self.assertFalse(self.home.exists())

    def test_a_new_problem_without_a_fix_is_refused_and_nothing_is_written(self):
        code, out, err = self.apply(observed('a-first'), observed('no-fix', fix=''))
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith('anomaly: '))
        self.assertIn('no-fix', err)
        self.assertFalse((self.home / 'anomalies').exists())
        self.assertFalse((self.home / 'INDEX.md').exists())

    def test_an_invalid_field_names_the_anomaly_and_blocks_the_whole_batch(self):
        for change in ({'category': 'speed'}, {'kind': 'bug'}, {'impact': 4}, {'impact': '2'},
                       {'signature': 'Not A Slug'}, {'summary': ''}, {'scope': ''}):
            with self.subTest(change=change):
                code, _, err = self.apply(observed('fine-one'), {**observed('bad-one'), **change})
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith('anomaly: '))
                self.assertFalse((self.home / 'anomalies').exists())

    def test_an_invalid_anomaly_writes_no_lens_or_kind_line_either(self):
        code, _, err = self.apply({**observed('bad-one'), 'category': 'speed'},
                                  lenses=[dict(session=SID, lens='reviewer-a', accepted=1, rejected=0)],
                                  kind=dict(session=SID, kind='build'))
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith('anomaly: '))
        self.assertFalse(self.home.exists())

    def test_a_hand_edited_check_by_that_is_not_a_date_blocks_the_batch(self):
        path = write_experiment_anomaly(self.home, 'slow-check', check_by='2026-10-25')
        write_text(path, path.read_text(encoding='utf-8').replace('check_by: 2026-10-25', 'check_by: soon'))
        code, _, err = self.apply(observed(session=OTHER_SID))
        self.assertEqual(code, 2)
        self.assertIn('check_by', err)
        self.assertEqual(self.anomaly().occurrences, 1)

    def test_a_backlog_over_the_limit_still_takes_a_new_problem(self):
        for anomaly in bulk_problems(151):
            records.write_anomaly(self.home, anomaly)
        code, out, err = self.apply(observed('one-more'))
        self.assertEqual((code, err), (0, ''))
        self.assertIn('logged: one-more (new)', out.splitlines())
        self.assertEqual(self.anomaly('one-more').status, 'open')


class SeenAgainTest(ObserveCase):
    def setUp(self):
        super().setUp()
        write_anomaly_text(self.home, 'slow-check', 1, 2, last_seen='2026-09-20', category='automated-checks',
                  sightings=('2026-09-20 · demo · s2 · again', '2026-09-10 · demo · s1 · first'))

    def test_a_match_adds_one_occurrence_updates_last_seen_and_prepends_the_sighting(self):
        code, out, _ = self.apply(observed(impact=1, text='slow once more'))
        self.assertEqual(code, 0)
        self.assertIn('logged: slow-check (seen 3 times, score 3)', out.splitlines())
        found = self.anomaly()
        self.assertEqual((found.occurrences, found.last_seen, found.first_seen), (3, TODAY, '2026-09-01'))
        self.assertEqual(found.sightings, [f'{TODAY} · demo · {SID} · slow once more',
                                           '2026-09-20 · demo · s2 · again', '2026-09-10 · demo · s1 · first'])

    def test_a_worse_sighting_raises_impact_and_a_milder_one_never_lowers_it(self):
        self.apply(observed(impact=3))
        self.assertEqual(self.anomaly().impact, 3)
        self.apply(observed(impact=1, session=OTHER_SID))
        self.assertEqual(self.anomaly().impact, 3)

    def test_the_text_of_the_existing_anomaly_is_kept(self):
        self.apply(observed(summary='A different paragraph.', fix='A different fix.', category='rework',
                            target='other', scope='global'))
        found = self.anomaly()
        self.assertEqual((found.summary, found.proposed_fix, found.category, found.target, found.scope),
                         ('What went wrong.', 'Change the thing.', 'automated-checks', '', 'global'))

    def test_a_fixed_or_stale_anomaly_is_reopened_and_the_user_is_told(self):
        for status in ('fixed', 'stale'):
            with self.subTest(status=status):
                write_anomaly_text(self.home, 'slow-check', 2, 1, status=status, category='automated-checks')
                code, out, _ = self.apply(observed())
                self.assertEqual(code, 0)
                found = self.anomaly()
                self.assertEqual((found.status, found.occurrences), ('reopened', 2))
                reopened = [line for line in out.splitlines() if line.startswith('reopened: ')]
                self.assertEqual(len(reopened), 1)
                self.assertIn('slow-check', reopened[0])

    def test_a_wontfix_anomaly_keeps_its_status_gets_the_sighting_and_is_mentioned(self):
        write_anomaly_text(self.home, 'slow-check', 2, 1, status='wontfix', category='automated-checks')
        code, out, _ = self.apply(observed())
        self.assertEqual(code, 0)
        found = self.anomaly()
        self.assertEqual((found.status, found.occurrences, len(found.sightings)), ('wontfix', 2, 2))
        mentioned = [line for line in out.splitlines() if line.startswith('wontfix: ')]
        self.assertEqual(len(mentioned), 1)
        self.assertIn('slow-check', mentioned[0])

    def test_a_second_sighting_from_the_same_session_is_not_counted_again(self):
        self.apply(observed(session=OTHER_SID))
        code, out, _ = self.apply(observed(session=OTHER_SID, text='same session, said twice'))
        self.assertEqual(code, 0)
        self.assertIn('skipped: slow-check already has a sighting from this session', out.splitlines())
        found = self.anomaly()
        self.assertEqual((found.occurrences, len(found.sightings)), (3, 3))

    def test_two_sessions_in_one_batch_each_count_and_the_file_is_written_once(self):
        self.apply(observed(session=SID), observed(session=OTHER_SID, text='second session'))
        found = self.anomaly()
        self.assertEqual((found.occurrences, len(found.sightings)), (4, 4))
        self.assertTrue(found.sightings[0].endswith('second session'))

    def test_a_new_signature_twice_in_one_batch_creates_it_once_then_counts_the_second_session(self):
        self.apply(observed('fresh-one'), observed('fresh-one', session=OTHER_SID))
        self.assertEqual(self.anomaly('fresh-one').occurrences, 2)

    def test_an_effort_that_is_not_allowed_is_refused_with_the_allowed_ones_named_and_nothing_is_written(self):
        before = self.stored()
        for signature in ('fresh-one', 'slow-check'):
            for value in ('XL', 1):
                with self.subTest(signature=signature, value=value):
                    code, out, err = self.apply(observed('a-first'), observed(signature, effort=value),
                                                lenses=[dict(session=SID, lens='reviewer-a', accepted=1, rejected=0)],
                                                kind=dict(session=SID, kind='build'))
                    self.assertEqual(code, 2, out)
                    self.assertTrue(err.startswith('anomaly: '), err)
                    for allowed in constants.EFFORTS:
                        self.assertRegex(err, rf'\b{allowed}\b')
                    self.assertEqual(self.stored(), before)

    def test_an_effort_on_a_win_is_refused_and_nothing_is_written(self):
        write_anomaly_text(self.home, 'good-call', 1, 1, kind='win', category='late-catch')
        before = self.stored()
        new_win = observed('new-win', kind='win', category='late-catch', effort='S')
        seen_win = observed('good-call', kind='win', effort='S')
        no_kind = {key: value for key, value in seen_win.items() if key != 'kind'}
        called_a_problem = observed('good-call', effort='S')   # the stored kind decides, not the sighting's
        for name, sighting in (('new', new_win), ('existing', seen_win), ('no kind', no_kind),
                               ('called a problem', called_a_problem)):
            with self.subTest(name):
                code, out, err = self.apply(observed('a-first'), sighting,
                                            lenses=[dict(session=SID, lens='reviewer-a', accepted=1, rejected=0)],
                                            kind=dict(session=SID, kind='build'))
                self.assertEqual(code, 2, out)
                self.assertTrue(err.startswith('anomaly: '), err)
                self.assertIn('effort is only for a problem', err)
                self.assertEqual(self.stored(), before)

    def test_a_counted_sighting_fills_a_blank_effort_and_never_changes_a_stored_one(self):
        def sighting(session, effort=None):
            """A sighting of the existing problem as it can be handed over: no `kind`, `effort` only when given."""
            values = observed(session=session, effort=effort)
            del values['kind']
            if effort is None:
                del values['effort']
            return values

        for label, session, effort, expected in (('without effort', SID, None, (3, '')),
                                                 ('skipped', 's2', 'L', (3, '')),
                                                 ('fills', OTHER_SID, 'S', (4, 'S')),
                                                 ('keeps', 's4', 'L', (5, 'S'))):
            with self.subTest(label):
                code, out, err = self.apply(sighting(session, effort))
                self.assertEqual((code, err), (0, ''), out)
                found = self.anomaly()
                self.assertEqual((found.occurrences, found.effort), expected)


class PrivacyTest(ObserveCase):
    def test_text_with_a_url_query_an_email_a_secret_or_several_lines_is_refused(self):
        bad = ('opened https://example.com/page?code=abc123 and failed', 'asked jane.doe@example.com',
               'the token: example and failed', 'line one\nline two', 'word ' * 130,
               'key ' + 'A1b2C3d4' * 5)
        for text in bad:
            for field in ('text', 'summary', 'fix'):
                with self.subTest(text=text[:25], field=field):
                    code, _, err = self.apply(observed(**{field: text}))
                    self.assertEqual(code, 2)
                    self.assertTrue(err.startswith('anomaly: '))
                    self.assertIn(field, err)
                    self.assertFalse((self.home / 'anomalies').exists())

    def test_plain_process_wording_with_paths_and_a_bare_url_is_accepted(self):
        code, _, _ = self.apply(observed(text='read plugins/anomaly/anomaly_loop/cli.py and https://example.com/docs'))
        self.assertEqual(code, 0)

    def test_target_and_scope_get_the_same_privacy_check(self):
        for field in ('target', 'scope'):
            for value in ('https://x.example/a?sig=abc&user=jane@example.com', 'jane.doe@example.com', 'a\nb'):
                with self.subTest(field=field, value=value[:20]):
                    code, _, err = self.apply(observed(**{field: value}))
                    self.assertEqual(code, 2)
                    self.assertIn(field, err)
                    self.assertFalse((self.home / 'anomalies').exists())

    def test_repo_and_session_must_be_single_line_identifiers_without_the_separator(self):
        for field in ('repo', 'session'):
            for value in ('x\n- injected · line', 'a · b', 'two words', 'a?b=c', 'x' * 81):
                with self.subTest(field=field, value=value[:20]):
                    code, _, err = self.apply(observed(**{field: value}))
                    self.assertEqual(code, 2)
                    self.assertIn(field, err)
                    self.assertFalse((self.home / 'anomalies').exists())

    def test_real_looking_targets_are_accepted(self):
        for number, target in enumerate(('~/.config/skills/build/SKILL.md', 'plugins/anomaly/skills/observe/SKILL.md',
                                         'useResizeObserverCallbackHandler',
                                         'https://git.example/group/project/-/merge_requests/123')):
            with self.subTest(target=target):
                code, _, _ = self.apply(observed(f'target-{number}', target=target))
                self.assertEqual(code, 0)
                self.assertEqual(self.anomaly(f'target-{number}').target, target)

    def test_ordinary_identifiers_are_accepted(self):
        code, _, _ = self.apply(observed(session=SID, repo='my-repo.v2'))
        self.assertEqual(code, 0)
        self.assertEqual(self.anomaly().sightings, [f'{TODAY} · my-repo.v2 · {SID} · the check took long again'])

    def test_wording_the_old_gate_refused_is_accepted_now(self):
        for text in ('token cost grew after the review', f'run {SID} was long', 'fixed in ' + 'ab' * 20):
            with self.subTest(text=text[:20]):
                code, _, _ = self.apply(observed(text=text, session=OTHER_SID))
                self.assertEqual(code, 0)


class LensTest(ObserveCase):
    def lenses(self):
        return records_lines.load_lenses(self.home)

    def test_one_line_per_lens_in_the_shared_format(self):
        code, out, _ = self.apply(lenses=[
            dict(session=SID, lens='reviewer-a', accepted=3, rejected=1, revised=1),
            dict(session=SID, lens='reviewer-b', accepted=0, rejected=2)])
        self.assertEqual(code, 0)
        self.assertEqual(self.lenses(), [
            dict(session_id=SID, date=TODAY, lens='reviewer-a', accepted=3, rejected=1, revised=1),
            dict(session_id=SID, date=TODAY, lens='reviewer-b', accepted=0, rejected=2)])
        self.assertIn('lens: reviewer-a logged (accepted 3, rejected 1, revised 1)', out.splitlines())
        self.assertIn('lens: reviewer-b logged (accepted 0, rejected 2)', out.splitlines())

    def test_a_larger_total_for_a_logged_lens_replaces_the_session_line_in_place(self):
        """AC-1, AC-2: the new values and the apply date; the other lines and their order stay."""
        before = NOW - timedelta(days=3)
        self.apply(lenses=[dict(session=SID, lens='reviewer-a', accepted=3, rejected=1, revised=1),
                           dict(session=SID, lens='reviewer-b', accepted=1, rejected=1),
                           dict(session=OTHER_SID, lens='reviewer-a', accepted=2, rejected=0)], now=before)
        code, out, err = self.apply(lenses=[dict(session=SID, lens='reviewer-a', accepted=5, rejected=1, revised=2),
                                            dict(session=OTHER_SID, lens='reviewer-c', accepted=1, rejected=0)])
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lenses(), [
            dict(session_id=SID, date=TODAY, lens='reviewer-a', accepted=5, rejected=1, revised=2),
            dict(session_id=SID, date=before.date().isoformat(), lens='reviewer-b', accepted=1, rejected=1),
            dict(session_id=OTHER_SID, date=before.date().isoformat(), lens='reviewer-a', accepted=2, rejected=0),
            dict(session_id=OTHER_SID, date=TODAY, lens='reviewer-c', accepted=1, rejected=0)])
        self.assertIn('lens: reviewer-a replaced (accepted 5, rejected 1, revised 2)', out.splitlines())
        self.assertIn('lens: reviewer-c logged (accepted 1, rejected 0)', out.splitlines())

    def test_a_replaced_key_missing_from_the_file_is_appended_and_the_other_lines_stay_byte_for_byte(self):
        """Review round 2: `rewrite_lenses` meets a replaced key whose line vanished since the batch was read."""
        damaged = 'not json'
        spaced = (f'{{"lens": "reviewer-b",  "session_id": "{SID}", "date": "2026-09-01", '
                  f'"rejected": 1, "accepted": 1}}')
        write_text(self.home / 'lenses.jsonl', damaged + '\n' + spaced + '\n')
        record = dict(session_id=SID, date=TODAY, lens='reviewer-a', accepted=4, rejected=1)
        observe.rewrite_lenses(self.home, {(SID, 'reviewer-a'): record}, [])
        lines = (self.home / 'lenses.jsonl').read_bytes().decode('utf-8').split('\n')
        self.assertEqual(lines[:2], [damaged, spaced])
        self.assertEqual(json.loads(lines[2]), record)
        self.assertEqual(lines[3:], [''])

    def test_a_replace_keeps_every_other_line_byte_for_byte_a_damaged_one_included(self):
        """AC-1 (review round 1): only the matched line changes; a line that is not JSON and a hand-written line
        with its own spacing and key order stay exactly as they were, in place."""
        damaged = 'not json'
        spaced = (f'{{"lens": "reviewer-b",  "session_id": "{SID}", "date": "2026-09-01", '
                  f'"rejected": 1, "accepted": 1}}')
        stored = f'{{"session_id":"{SID}","date":"2026-09-01","lens":"reviewer-a","accepted":3,"rejected":1}}'
        write_text(self.home / 'lenses.jsonl', '\n'.join([stored, damaged, spaced]) + '\n')
        code, out, err = self.apply(lenses=[dict(session=SID, lens='reviewer-a', accepted=4, rejected=1)])
        self.assertEqual((code, err), (0, ''), out)
        lines = (self.home / 'lenses.jsonl').read_bytes().decode('utf-8').split('\n')
        self.assertEqual(lines[1:], [damaged, spaced, ''])
        self.assertEqual(json.loads(lines[0]), dict(session_id=SID, date=TODAY, lens='reviewer-a',
                                                    accepted=4, rejected=1))

    def test_a_larger_accepted_rejected_or_revised_alone_replaces_the_line(self):
        """AC-1: one larger value is enough when none is smaller; a missing stored `revised` counts as 0."""
        for number, change in enumerate((dict(accepted=4), dict(rejected=2), dict(revised=1), dict(serious=1))):
            lens = f'reviewer-{number}'
            with self.subTest(change=change):
                self.apply(lenses=[dict(session=SID, lens=lens, accepted=3, rejected=1)])
                counts = {**dict(accepted=3, rejected=1), **change}
                code, out, _ = self.apply(lenses=[dict(session=SID, lens=lens, **counts)])
                self.assertEqual(code, 0)
                lines = [row for row in self.lenses() if row['lens'] == lens]
                self.assertEqual(lines, [dict(session_id=SID, date=TODAY, lens=lens, **counts)])
                self.assertTrue(any(line.startswith(f'lens: {lens} replaced') for line in out.splitlines()), out)

    def test_a_smaller_value_refuses_the_whole_batch_and_names_the_session_and_the_lens(self):
        """AC-4, with the Amended line: any smaller value refuses, also beside a larger one."""
        stored = dict(session=SID, lens='reviewer-a', accepted=3, rejected=2, revised=1, serious=1)
        for change in (dict(accepted=2), dict(rejected=1), dict(revised=0), dict(revised=None), dict(serious=0),
                       dict(accepted=5, rejected=1), dict(accepted=5, revised=0)):
            with self.subTest(change=change):
                shutil.rmtree(self.home, ignore_errors=True)
                self.apply(lenses=[stored])
                lenses_before = (self.home / 'lenses.jsonl').read_bytes()
                index_before = (self.home / 'INDEX.md').read_bytes()
                smaller = {key: value for key, value in {**stored, **change}.items() if value is not None}
                code, out, err = self.apply(observed('slow-check'), lenses=[
                    dict(session=SID, lens='reviewer-b', accepted=1, rejected=0), smaller])
                self.assertEqual(code, 2, out)
                self.assertTrue(err.startswith('anomaly: '), err)
                self.assertIn(SID, err)
                self.assertIn('reviewer-a', err)
                self.assertEqual((self.home / 'lenses.jsonl').read_bytes(), lenses_before)
                self.assertEqual((self.home / 'INDEX.md').read_bytes(), index_before)
                self.assertFalse(records.anomaly_path(self.home, 'slow-check').exists())

    def test_lower_replaces_the_session_line_in_place_for_a_smaller_record_and_for_a_mix_of_smaller_and_larger(self):
        """AC-23 (D-41, Amended 2026-12-08): one smaller count is lowering, also beside a larger one."""
        damaged = 'not json'
        stored = dict(session=SID, lens='reviewer-a', accepted=3, rejected=2, revised=1)
        for change, shown in ((dict(accepted=2), '(accepted 2, rejected 2, revised 1)'),
                              (dict(accepted=5, rejected=1), '(accepted 5, rejected 1, revised 1)')):
            with self.subTest(change=change):
                shutil.rmtree(self.home, ignore_errors=True)
                self.apply(lenses=[stored, dict(session=OTHER_SID, lens='reviewer-a', accepted=2, rejected=0)])
                path = self.home / 'lenses.jsonl'
                first, other = path.read_bytes().decode('utf-8').split('\n')[:2]
                write_text(path, '\n'.join([first, damaged, other]) + '\n')
                code, out, err = self.apply(lenses=[{**stored, **change}], lower=True)
                self.assertEqual((code, err), (0, ''), out)
                lines = path.read_bytes().decode('utf-8').split('\n')
                self.assertEqual(lines[1:], [damaged, other, ''])
                self.assertEqual(json.loads(lines[0]), dict(session_id=SID, date=TODAY, lens='reviewer-a',
                                                            **{key: value for key, value in {**stored, **change}.items()
                                                               if key not in ('session', 'lens')}))
                self.assertIn(f'lens: reviewer-a lowered to {shown}', out.splitlines())

    def test_a_severity_key_is_written_into_the_lens_line(self):
        """p1-17 AC-9, D-18."""
        severity = dict(first=[1, 1, 0, 0, 0], fix=[0, 0, 1, 0, 0])
        code, out, err = self.apply(lenses=[dict(session=SID, lens='reviewer-a', accepted=3, rejected=0, severity=severity),
                                            dict(session=SID, lens='reviewer-b', accepted=1, rejected=0)])
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lenses(), [
            dict(session_id=SID, date=TODAY, lens='reviewer-a', accepted=3, rejected=0, severity=severity),
            dict(session_id=SID, date=TODAY, lens='reviewer-b', accepted=1, rejected=0)])

    def test_a_smaller_severity_count_is_refused_naming_the_severity_counts_and_lower_replaces_the_line(self):
        """p1-17 AC-10, D-16: accepted and rejected are equal, so only the severity counts differ."""
        stored = dict(session=SID, lens='reviewer-a', accepted=2, rejected=0,
                      severity=dict(first=[1, 1, 0, 0, 0], fix=[0, 0, 0, 0, 0]))
        smaller = {**stored, 'severity': dict(first=[0, 2, 0, 0, 0], fix=[0, 0, 0, 0, 0])}
        self.apply(lenses=[stored])
        before = (self.home / 'lenses.jsonl').read_bytes()
        code, out, err = self.apply(lenses=[smaller])
        self.assertEqual(code, 2, out)
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertIn('severity count', err)
        self.assertIn('severity first [0, 2, 0, 0, 0] fix [0, 0, 0, 0, 0]', err)
        self.assertEqual((self.home / 'lenses.jsonl').read_bytes(), before)
        code, out, err = self.apply(lenses=[smaller], lower=True)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lenses(), [dict(session_id=SID, date=TODAY, lens='reviewer-a', accepted=2, rejected=0,
                                              severity=smaller['severity'])])

    def test_a_larger_record_without_a_severity_key_replaces_a_line_that_has_one(self):
        """p1-17 D-16 (Amended): a record with no key compares on its flat counts only, so a lens whose kept lines are
        mixed (no key from the sum, D-22) is not refused; the new line has no key."""
        stored = dict(session=SID, lens='reviewer-a', accepted=2, rejected=0,
                      severity=dict(first=[1, 1, 0, 0, 0], fix=[0, 0, 0, 0, 0]))
        self.apply(lenses=[stored])
        code, out, err = self.apply(lenses=[dict(session=SID, lens='reviewer-a', accepted=3, rejected=0)])
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lenses(), [dict(session_id=SID, date=TODAY, lens='reviewer-a', accepted=3, rejected=0)])

    def test_a_malformed_severity_key_is_ignored_and_the_lines_counts_are_written(self):
        """p1-17 AC-13, D-19, D-22: ten counts that sum to 5 on a line of 2 are malformed."""
        bad = dict(first=[1, 1, 1, 1, 0], fix=[1, 0, 0, 0, 0])
        code, out, err = self.apply(lenses=[dict(session=SID, lens='reviewer-a', accepted=2, rejected=0, severity=bad)])
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lenses(), [dict(session_id=SID, date=TODAY, lens='reviewer-a', accepted=2, rejected=0)])

    def test_an_equal_record_for_a_logged_lens_is_skipped_without_lower(self):
        """AC-24: the line names the lens; the stored line stays as it is."""
        stored = dict(session=SID, lens='reviewer-a', accepted=3, rejected=1, revised=1)
        self.apply(lenses=[stored])
        before = (self.home / 'lenses.jsonl').read_bytes()
        code, out, err = self.apply(lenses=[stored])
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn('skipped: lens reviewer-a already logged for this session', out.splitlines())
        self.assertEqual((self.home / 'lenses.jsonl').read_bytes(), before)

    def test_a_logged_lens_with_no_decisions_is_still_skipped_not_refused_as_smaller(self):
        """AC-5: the zero-count skip comes first, so 0 and 0 under a stored 3 and 1 is a skip."""
        stored = dict(session=SID, lens='reviewer-a', accepted=3, rejected=1, revised=1)
        self.apply(lenses=[stored])
        before = (self.home / 'lenses.jsonl').read_bytes()
        code, out, err = self.apply(lenses=[dict(session=SID, lens='reviewer-a', accepted=0, rejected=0)])
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn('skipped: lens reviewer-a has no accepted or rejected findings', out.splitlines())
        self.assertEqual((self.home / 'lenses.jsonl').read_bytes(), before)

    def test_a_lens_with_no_decisions_is_skipped_and_bad_counts_are_refused(self):
        _, out, _ = self.apply(lenses=[dict(session=SID, lens='reviewer-a', accepted=0, rejected=0)])
        self.assertEqual(self.lenses(), [])
        self.assertIn('skipped: lens reviewer-a has no accepted or rejected findings', out.splitlines())
        for bad in (dict(accepted=-1), dict(accepted='2'), dict(rejected=None), dict(lens=''), dict(session=''),
                    dict(lens='Jane Doe'), dict(lens='a · b'), dict(session='x\ny'), dict(revised=-1),
                    dict(serious=2), dict(revised=2)):
            with self.subTest(bad=bad):
                code, _, err = self.apply(lenses=[{**dict(session=SID, lens='r', accepted=1, rejected=1), **bad}])
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith('anomaly: '))
        self.assertTrue(err.startswith('anomaly: lens 1: revised 2'), err)   # the last bad entry, named as the batch names it
        self.assertEqual(self.lenses(), [])


class SessionKindTest(ObserveCase):
    def test_an_override_is_appended_and_the_last_line_wins(self):
        self.apply(kind=dict(session=SID, kind='build'))
        code, out, _ = self.apply(kind=dict(session=SID, kind='debug'))
        self.assertEqual(code, 0)
        self.assertIn(f'kind: {SID} is now debug', out.splitlines())
        lines = (self.home / 'session-kinds.jsonl').read_text(encoding='utf-8').splitlines()
        self.assertEqual([json.loads(line) for line in lines],
                         [dict(session_id=SID, kind='build', set_on=TODAY),
                          dict(session_id=SID, kind='debug', set_on=TODAY)])
        self.assertEqual(records_lines.load_session_kinds(self.home)[SID]['kind'], 'debug')

    def test_the_plan_and_loop_kinds_are_accepted(self):
        for kind in ('plan', 'loop'):
            with self.subTest(kind=kind):
                code, out, err = self.apply(kind=dict(session=SID, kind=kind))
                self.assertEqual((code, err), (0, ''))
                self.assertIn(f'kind: {SID} is now {kind}', out.splitlines())
                self.assertEqual(records_lines.load_session_kinds(self.home)[SID]['kind'], kind)

    def test_the_same_kind_again_adds_no_line(self):
        self.apply(kind=dict(session=SID, kind='build'))
        _, out, _ = self.apply(kind=dict(session=SID, kind='build'))
        self.assertIn(f'kind: {SID} is already build', out.splitlines())
        self.assertEqual(len((self.home / 'session-kinds.jsonl').read_text(encoding='utf-8').splitlines()), 1)

    def test_an_unknown_kind_or_a_missing_session_is_refused(self):
        for bad in (dict(session=SID, kind='fun'), dict(session='', kind='build'), dict(session=SID),
                    dict(session='a b', kind='build'), dict(session='x\ny', kind='build')):
            with self.subTest(bad=bad):
                code, _, err = self.apply(kind=bad)
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith('anomaly: '))
        self.assertFalse((self.home / 'session-kinds.jsonl').exists())


class BatchShapeTest(ObserveCase):
    def test_a_file_that_is_not_a_json_object_or_has_unknown_keys_is_refused(self):
        for text in ('not json', '[]', '{"sightings": {}}', '{"sighting": []}', '{"sightings": [1]}',
                     '{"sightings": [{"signature": "a-b", "oops": 1}]}'):
            with self.subTest(text=text):
                write_text(self.batch_path, text)
                code, _, err = run_cli('observe', 'apply', '--home', str(self.home), '--file', str(self.batch_path))
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith('anomaly: '))

    def test_a_missing_batch_file_is_one_anomaly_error(self):
        code, _, err = run_cli('observe', 'apply', '--home', str(self.home), '--file', str(self.root / 'none.json'))
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith('anomaly: '))

    def test_a_bare_batch_file_name_is_read_from_the_data_folder(self):
        write_text(self.batch_path, 'not json')
        code, _, err = run_cli('observe', 'apply', '--home', str(self.home), '--file', self.batch_path.name,
                               '--data', str(self.batch_path.parent))
        self.assertEqual(code, 2)
        self.assertIn('not valid JSON', err)

    def test_a_batch_at_the_scratch_path_is_applied_with_no_data_folder(self):
        code, out, err = run_cli('scratch', 'observe-batch.json', environ={'TMPDIR': str(self.root / 'temp')})
        self.assertEqual((code, err), (0, ''))
        batch = Path(out.strip())
        self.assertEqual(batch, self.root / 'temp' / 'anomaly' / 'observe-batch.json')
        write_batch(batch, sightings=[observed()])
        code, out, err = run_cli('observe', 'apply', '--home', str(self.home), '--file', str(batch), environ={})
        self.assertEqual((code, err), (0, ''))
        self.assertIn('logged: slow-check (new)', out.splitlines())

    def test_an_empty_batch_writes_nothing(self):
        code, out, _ = self.apply()
        self.assertEqual(code, 0)
        self.assertIn('nothing to record', out)
        self.assertFalse(self.home.exists())

    def from_stdin(self, payload, encoding='utf-8'):
        # A text stream that decodes with another code page, like standard input on Windows.
        stream = io.TextIOWrapper(io.BytesIO(payload), encoding=encoding)
        with mock.patch.object(sys, 'stdin', stream):
            return run_cli('observe', 'apply', '--home', str(self.home), '--file', '-')

    def test_the_batch_can_come_from_standard_input(self):
        code, out, _ = self.from_stdin(json.dumps(dict(sightings=[observed()])).encode('utf-8'))
        self.assertEqual(code, 0)
        self.assertIn('logged: slow-check (new)', out.splitlines())

    def test_standard_input_is_read_as_utf8_whatever_the_console_code_page(self):
        payload = json.dumps(dict(sightings=[observed(text='the café check took long')]), ensure_ascii=False)
        code, _, err = self.from_stdin(payload.encode('utf-8'), encoding='cp1252')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.anomaly().sightings, [f'{TODAY} · demo · {SID} · the café check took long'])

    def test_standard_input_that_is_not_utf8_is_one_anomaly_error(self):
        code, _, err = self.from_stdin(b'{"sightings": [{"text": "caf\xe9"}]}', encoding='latin-1')
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith('anomaly: '))
        self.assertIn('not UTF-8', err)


class IndexAndCommitTest(ObserveCase):
    def test_the_index_is_regenerated_after_writing(self):
        _, out, _ = self.apply(observed())
        index = (self.home / 'INDEX.md').read_text(encoding='utf-8')
        self.assertIn('slow-check', index)
        self.assertIn('index: 1 open, 0 closed', out.splitlines())

    def test_the_reply_lists_the_top_three_open_anomalies_by_score(self):
        write_anomaly_text(self.home, 'low-one', 1, 1)
        write_anomaly_text(self.home, 'high-one', 3, 3)
        write_anomaly_text(self.home, 'mid-one', 2, 2)
        write_anomaly_text(self.home, 'fourth-one', 1, 2)
        write_anomaly_text(self.home, 'closed-one', 3, 9, status='fixed')
        _, out, _ = self.apply(observed('fresh-one', impact=1))
        self.assertEqual([line for line in out.splitlines() if line.startswith('top: ')],
                         ['top: 9 high-one', 'top: 4 mid-one', 'top: 2 fourth-one'])

    def test_outside_a_git_repository_nothing_is_committed_and_it_says_so(self):
        _, out, _ = self.apply(observed())
        self.assertIn('commit: none, home is not in a git repository', out.splitlines())


class CommitTest(ObserveCase):
    def setUp(self):
        super().setUp()
        self.repo = GitFixture(self.root / 'repo')
        self.home = self.repo.root / 'anomaly-home'
        self.repo.write('README.md', 'x\n')
        self.repo.write('anomaly-home/anomalies/older.md', anomaly_text('older', 1, 1))
        self.repo.commit(['README.md', 'anomaly-home/anomalies/older.md'], 'chore: start', NOW.date())

    def last_commit_files(self):
        return sorted(self.repo.git('show', '--name-only', '--format=', 'HEAD').split())

    def test_only_the_written_home_paths_are_committed_and_foreign_edits_stay_out(self):
        self.repo.write('README.md', 'edited elsewhere\n')
        self.repo.write('anomaly-home/anomalies/older.md', anomaly_text('older', 3, 9))
        self.repo.write('anomaly-home/ideas/unrelated.md', 'draft\n')
        before = self.repo.git('rev-parse', 'HEAD').strip()
        code, out, _ = self.apply(observed(), lenses=[dict(session=SID, lens='reviewer-a', accepted=1, rejected=0)],
                                  kind=dict(session=SID, kind='build'))
        self.assertEqual(code, 0)
        self.assertNotEqual(self.repo.git('rev-parse', 'HEAD').strip(), before)
        self.assertEqual(self.last_commit_files(), ['anomaly-home/INDEX.md', 'anomaly-home/anomalies/slow-check.md',
                                                    'anomaly-home/lenses.jsonl', 'anomaly-home/session-kinds.jsonl'])
        self.assertEqual(sorted(self.repo.status()),
                         [' M README.md', ' M anomaly-home/anomalies/older.md', '?? anomaly-home/ideas/unrelated.md'])
        commit_line = [line for line in out.splitlines() if line.startswith('commit: ')]
        self.assertEqual(len(commit_line), 1)
        self.assertIn(self.repo.git('rev-parse', '--short', 'HEAD').strip()[:7], commit_line[0])

    def test_the_commit_message_follows_the_angular_style(self):
        self.apply(observed())
        subject = self.repo.git('log', '-1', '--format=%s').strip()
        self.assertRegex(subject, r'^chore\(anomaly\): log slow-check$')
        self.apply(observed('another-one'), observed('third-one'))
        self.assertEqual(self.repo.git('log', '-1', '--format=%s').strip(), 'chore(anomaly): log 2 sightings')

    def test_a_run_that_changes_nothing_new_reports_no_new_commit(self):
        self.apply(observed())
        head = self.repo.git('rev-parse', 'HEAD').strip()
        _, out, _ = self.apply(observed())
        self.assertEqual(self.repo.git('rev-parse', 'HEAD').strip(), head)
        self.assertIn('commit: none, nothing changed', out.splitlines())


class CommitFailureTest(ObserveCase):
    def test_a_failing_commit_keeps_the_written_files_and_reports_one_line(self):
        repo = GitFixture(self.root / 'repo')
        self.home = repo.root / 'anomaly-home'
        repo.write('README.md', 'x\n')
        repo.commit(['README.md'], 'chore: start', NOW.date())
        hook = repo.root / '.git' / 'hooks' / 'pre-commit'
        write_text(hook, '#!/bin/sh\nexit 1\n')
        hook.chmod(0o755)
        code, out, _ = self.apply(observed())
        self.assertEqual(code, 0)
        self.assertTrue((self.home / 'anomalies' / 'slow-check.md').is_file())
        failed = [line for line in out.splitlines() if line.startswith('commit: failed')]
        self.assertEqual(len(failed), 1)
        self.assertIn('files are written', failed[0])


class ListTest(ObserveCase):
    def test_list_shows_every_anomaly_with_what_matching_needs_and_closed_ones_too(self):
        write_anomaly_text(self.home, 'open-one', 2, 3, category='rework')
        write_anomaly_text(self.home, 'done-one', 1, 1, status='fixed')
        code, out, _ = run_cli('observe', 'list', '--home', str(self.home))
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertIn('anomalies: 2 (1 open, 1 closed)', lines)
        open_line = next(line for line in lines if line.startswith('open-one'))
        for part in ('problem', 'rework', 'global', 'open', 'impact 2', 'seen 3', 'What went wrong.'):
            self.assertIn(part, open_line)
        self.assertTrue(any(line.startswith('done-one') and 'fixed' in line for line in lines))
        write_anomaly_text(self.home, 'old-one', 1, 1, status='stale')
        _, out, _ = run_cli('observe', 'list', '--home', str(self.home))
        self.assertIn('anomalies: 3 (1 open, 2 closed (1 stale))', out.splitlines())

    def test_list_of_an_empty_home_says_so(self):
        _, out, _ = run_cli('observe', 'list', '--home', str(self.home))
        self.assertIn('anomalies: none yet', out.splitlines())

    def test_the_missing_profile_is_reported_once_and_a_complete_one_is_silent(self):
        _, out, _ = run_cli('observe', 'list', '--home', str(self.home))
        profile_lines = [line for line in out.splitlines() if line.startswith('profile:')]
        self.assertEqual(len(profile_lines), 1)
        self.assertEqual(out.splitlines()[0], profile_lines[0])
        self.assertIn('tracker', profile_lines[0])
        write_text(self.home / 'profile.md', '---\ntracker: a\nglossary_file: b\nticket_key: C\\d+\n'
                   'branch_pattern: d\ncommit_style: e\nimplementers:\n  s: f\nmr_tool: g\nverify_ui: h\n'
                   'issue_source: i\n---\n')
        _, out, _ = run_cli('observe', 'list', '--home', str(self.home))
        self.assertNotIn('profile:', out)

    def test_the_addendum_of_observe_comes_after_all_the_existing_output(self):
        """AC-12: the output without an addenda file stays as it was, profile line first, and the addendum follows."""
        write_anomaly_text(self.home, 'open-one', 2, 3)
        write_experiment_anomaly(self.home, 'slow-check')
        _, before, _ = run_cli('observe', 'list', '--home', str(self.home))
        addenda.append_line(addenda.addendum_path(self.home, 'observe'), 'Ask which repo before logging.',
                            'slow-check', '0a1b2c3d')
        _, after, _ = run_cli('observe', 'list', '--home', str(self.home))
        self.assertTrue(before.startswith('profile: '), before)
        self.assertTrue(after.startswith(before), after)
        self.assertIn('Ask which repo before logging.', after[len(before):])

    def test_a_profile_that_is_not_utf8_does_not_stop_the_command(self):
        self.home.mkdir(parents=True)
        (self.home / 'profile.md').write_bytes(b'---\ntracker: caf\xe9\n---\n')
        code, out, err = run_cli('observe', 'list', '--home', str(self.home))
        self.assertEqual((code, err), (0, ''))
        self.assertIn('not UTF-8 text', out.splitlines()[0])
        self.assertIn('anomalies: none yet', out.splitlines())

    def test_a_long_summary_is_cut_to_one_short_line(self):
        write_anomaly_text(self.home, 'open-one', 2, 3)
        path = records.anomaly_path(self.home, 'open-one')
        found = records.read_anomaly(path)
        found.summary = 'Word ' * 80 + '\n\nSecond paragraph.'
        records.write_anomaly(self.home, found)
        _, out, _ = run_cli('observe', 'list', '--home', str(self.home))
        line = next(line for line in out.splitlines() if line.startswith('open-one'))
        self.assertNotIn('Second paragraph', line)
        self.assertLess(len(line), 300)


class DeniedApplyTest(ObserveCase):
    """The calm route of `observe apply` under a denied home (calm-writes ticket 02, D-1, D-3, D-10)."""

    def saved_lines(self, out):
        return [line for line in out.splitlines() if line.startswith('saved later: ')]

    def apply_full(self):
        return self.apply(observed(), lenses=[dict(session=SID, lens='reviewer-a', accepted=1, rejected=0)],
                          kind=dict(session=SID, kind='build'))

    def written(self):
        return sorted(path.name for path in self.home.rglob('*')) if self.home.exists() else []

    def test_a_denied_home_prints_the_saved_later_line_with_the_batch_path_and_writes_no_file(self):
        """AC-4 (D-1): the path is printed bare, not JSON-quoted."""
        with denied_writes(self.home):
            code, out, err = self.apply_full()
        self.assertEqual((code, err), (0, ''), out)
        self.assertNotIn('[Errno', out)
        self.assertEqual(self.saved_lines(out), [f'saved later: observe batch {self.batch_path}'])
        self.assertEqual(self.written(), [])

    def test_a_home_below_a_regular_file_keeps_the_anomaly_line_and_exit_2(self):
        """AC-7: the probe fails with errno 20 (not a denial), so it is no saved-later line."""
        write_batch(self.batch_path, sightings=[observed()])
        blocker = self.root / 'a-file'
        blocker.write_text('x')
        code, out, err = run_cli('observe', 'apply', '--home', str(blocker / 'home'),
                                 '--file', str(self.batch_path), now=NOW)
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertEqual(self.saved_lines(out), [])

    def test_every_target_is_probed_before_the_first_write_so_no_half_batch_is_written(self):
        """AC-4 (D-3): only the home folder itself is denied (the index, the lens and kind files); the anomaly
        folder below it is writable, and it is not written either."""
        real = files.writable
        with mock.patch('sys.platform', 'linux'), \
                mock.patch('anomaly_loop.files.writable',
                           lambda folder, kind='folder', strict=False: Path(folder) != self.home and real(folder, kind, strict)):
            code, out, err = self.apply_full()
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.saved_lines(out), [f'saved later: observe batch {self.batch_path}'])
        self.assertEqual(self.written(), [])

    def test_a_denied_first_write_after_the_probe_exits_2_with_no_saved_later_line(self):
        """AC-4 (D-3 Amended): errno 1, 13 and 30 on the first write the batch makes (the probe passes) keep the
        `anomaly: [Errno N]` line and exit 2, so backfill never replays a half batch."""
        for number in (1, 13, 30):
            with self.subTest(errno=number), \
                    mock.patch('anomaly_loop.records.write_anomaly', side_effect=OSError(number, 'denied')):
                code, out, err = self.apply_full()
                self.assertEqual(code, 2, (out, err))
                self.assertTrue(err.startswith(f'anomaly: [Errno {number}]'), err)
                self.assertEqual(self.saved_lines(out), [])

    def test_a_batch_from_standard_input_has_no_path_to_save_so_the_denied_write_exits_2(self):
        """AC-4: `--file -` leaves nothing to run later; the error goes on to the `anomaly:` line."""
        text = json.dumps(dict(sightings=[observed()]))
        with mock.patch('sys.stdin', io.TextIOWrapper(io.BytesIO(text.encode()))), denied_writes(self.home):
            code, out, err = run_cli('observe', 'apply', '--home', str(self.home), '--file', '-', now=NOW)
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertEqual(self.saved_lines(out), [])
        self.assertEqual(self.written(), [])

    def test_a_denied_home_with_lower_exits_2_and_saves_nothing_for_later(self):
        """Audit 2026-12 ticket 09: backfill replays a saved batch without --lower, so the lowering would be lost."""
        with denied_writes(self.home):
            code, out, err = self.apply(lenses=[dict(session=SID, lens='reviewer-a', accepted=1, rejected=0)], lower=True)
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertEqual(self.saved_lines(out), [])
        self.assertEqual(self.written(), [])

    def test_the_saved_later_line_names_the_resolved_path_of_a_bare_file_name(self):
        """AC-4: a bare name found in the data folder is printed as that folder's path."""
        write_batch(self.batch_path, sightings=[observed()])
        with denied_writes(self.home):
            code, out, err = run_cli('observe', 'apply', '--home', str(self.home), '--data', str(self.batch_path.parent),
                                     '--file', self.batch_path.name, now=NOW)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.saved_lines(out), [f'saved later: observe batch {self.batch_path}'])

    def test_the_saved_later_line_names_the_absolute_path_of_a_relative_file(self):
        """AC-4: a relative --file value is printed as the absolute path, whatever the current folder."""
        write_batch(self.batch_path, sightings=[observed()])
        before = os.getcwd()
        os.chdir(self.batch_path.parent)
        try:
            with denied_writes(self.home):
                code, out, err = run_cli('observe', 'apply', '--home', str(self.home),
                                         '--file', os.path.join('.', self.batch_path.name), now=NOW)
        finally:
            os.chdir(before)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.saved_lines(out), [f'saved later: observe batch {os.path.abspath(self.batch_path)}'])

    @unittest.skipIf(sys.platform == 'win32', 'a symlink needs rights on Windows')
    def test_the_saved_later_line_keeps_a_symlinked_folder_as_written(self):
        """AC-4: backfill finds the batch by the path of the Write, so the line must not follow the link."""
        write_batch(self.batch_path, sightings=[observed()])
        link = self.root / 'link'
        link.symlink_to(self.batch_path.parent)
        with denied_writes(self.home):
            code, out, err = run_cli('observe', 'apply', '--home', str(self.home),
                                     '--file', str(link / self.batch_path.name), now=NOW)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.saved_lines(out), [f'saved later: observe batch {link / self.batch_path.name}'])

    @unittest.skipIf(sys.platform == 'win32', 'a file name cannot hold a newline on Windows')
    def test_a_batch_path_with_a_newline_cannot_be_one_line_so_the_denied_write_exits_2(self):
        """AC-4: the saved-later line stays one line; a path that would break it keeps the `anomaly:` exit 2."""
        self.batch_path = self.root / 'data' / 'ba\ntch.json'
        with denied_writes(self.home):
            code, out, err = self.apply_full()
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertEqual(self.saved_lines(out), [])

    def test_another_errno_keeps_the_anomaly_line_and_exit_2(self):
        """AC-7: errno 2 on an anomaly write."""
        with mock.patch('anomaly_loop.records.write_anomaly', side_effect=OSError(2, 'missing')):
            code, out, err = self.apply_full()
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertEqual(self.saved_lines(out), [])

    def test_every_oserror_on_win32_keeps_the_anomaly_line_and_exit_2(self):
        """AC-7 (D-10): Windows has no sandbox."""
        for number in (1, 13, 30):
            with self.subTest(errno=number), denied_writes(self.home, number=number, platform='win32'):
                code, out, err = self.apply_full()
                self.assertEqual(code, 2, (out, err))
                self.assertTrue(err.startswith('anomaly: '), err)
                self.assertEqual(self.saved_lines(out), [])
                self.assertEqual(self.written(), [])

    def test_an_invalid_batch_or_a_missing_file_under_a_denied_home_keeps_the_refusal_and_prints_no_saved_later_line(self):
        """AC-8: the batch is checked before the probe."""
        with denied_writes(self.home):
            code, out, err = self.apply(observed('a-first'), observed('no-fix', fix=''))
            self.assertEqual(code, 2, (out, err))
            self.assertTrue(err.startswith('anomaly: ') and 'no-fix' in err, err)
            self.assertEqual(self.saved_lines(out), [])
            code, out, err = run_cli('observe', 'apply', '--home', str(self.home),
                                     '--file', str(self.root / 'no-such-batch.json'), now=NOW)
            self.assertEqual(code, 2, (out, err))
            self.assertTrue(err.startswith('anomaly: '), err)
            self.assertEqual(self.saved_lines(out), [])


class SaveAnomaliesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = GitFixture(Path(self.tmp.name).resolve() / 'repo')
        self.home = self.repo.root / 'anomaly-home'
        self.repo.write('README.md', 'x\n')
        self.repo.write('anomaly-home/anomalies/older.md', anomaly_text('older', 1, 1))
        self.repo.write('anomaly-home/anomalies/other.md', anomaly_text('other', 1, 1))
        self.repo.commit(['README.md', 'anomaly-home/anomalies/older.md', 'anomaly-home/anomalies/other.md'],
                         'chore: start', NOW.date())

    def loaded(self):
        return {a.signature: a for a in records.load_anomalies(self.home, strict=True)}

    def test_only_the_changed_records_and_the_index_are_written_and_committed(self):
        anomalies = self.loaded()
        anomalies['older'].effort = 'S'
        self.repo.write('README.md', 'edited elsewhere\n')
        line = observe.save_anomalies(self.home, NOW.date(), anomalies, ['older', 'older'], 'chore(anomaly): test')
        self.assertTrue(line.startswith('commit: '))
        files = sorted(self.repo.git('show', '--name-only', '--format=', 'HEAD').split())
        self.assertEqual(files, ['anomaly-home/INDEX.md', 'anomaly-home/anomalies/older.md'])
        self.assertEqual(self.repo.git('log', '-1', '--format=%s').strip(), 'chore(anomaly): test')
        self.assertEqual(self.repo.status(), [' M README.md'])

    def test_an_invalid_record_stops_everything_before_any_write(self):
        anomalies = self.loaded()
        anomalies['older'].effort = 'S'
        anomalies['other'].impact = 9
        with self.assertRaises(records.RecordError):
            observe.save_anomalies(self.home, NOW.date(), anomalies, ['older', 'other'], 'chore(anomaly): test')
        self.assertEqual(records.read_anomaly(self.home / 'anomalies' / 'older.md').effort, '')
        self.assertFalse((self.home / 'INDEX.md').exists())


class ObserveSkillTest(unittest.TestCase):
    """Loop-skill rules ticket 14, AC-26, D-35: the observe skill text, key words inside one sentence of `rule_sentences`."""
    SKILL = Path(__file__).resolve().parent.parent / 'skills' / 'observe' / 'SKILL.md'

    def test_a_decision_is_explained_from_zero_with_the_reason_for_the_pick(self):
        from tests.test_cli import assert_explains_before_a_decision
        assert_explains_before_a_decision(self, self.SKILL.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
