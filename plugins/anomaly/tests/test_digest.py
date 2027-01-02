import dataclasses
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

from anomaly_loop import (addenda, constants, digest, gitrepo, ideas, index, metrics, paths, ports, profile, records,
                          records_lines, unit_report, worklog)
from tests.fixtures import anomaly_text, context, run_cli, value_in, write_experiment_anomaly, write_text


class DigestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {'HOME': self.tmp.name, 'USERPROFILE': self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.home = Path(self.tmp.name) / 'home'
        self.context = context(self.home)


class RegistryTest(DigestCase):
    def test_ships_with_the_index_section_and_every_entry_resolves_to_a_function(self):
        self.assertIn(('index', 'digest_section'), digest.SECTIONS)
        self.assertIn(index.digest_section, digest.section_functions())
        self.assertIn(('addenda', 'recheck_section'), digest.SECTIONS)
        self.assertIn(addenda.recheck_section, digest.section_functions())
        self.assertTrue(all(callable(section) for section in digest.section_functions()))

    def test_sections_run_in_order_empty_ones_skipped_blank_line_between(self):
        def first(context):
            return ['## First', f'today {context.today}']

        def nothing(context):
            return []

        def last(context):
            return ['## Last']
        self.assertEqual(digest.render(self.context, (first, nothing, last)),
                         ['## First', 'today 2026-10-04', '', '## Last'])

    def test_context_is_read_only_and_loads_records_on_demand(self):
        write_text(self.home / 'anomalies' / 'a.md', anomaly_text('a', 2, 2))
        write_text(self.home / 'metrics.jsonl', '{"session_id":"s1"}\n')
        write_text(self.home / 'session-kinds.jsonl', '{"session_id":"s1","kind":"build","set_on":"2026-10-01"}\n')
        self.assertEqual([a.signature for a in self.context.anomalies], ['a'])
        self.assertIsInstance(self.context.anomalies, tuple)
        self.assertEqual(self.context.metrics_rows, ({'session_id': 's1'},))
        self.assertEqual(self.context.session_kinds['s1']['kind'], 'build')
        self.assertEqual((self.context.ideas, self.context.lenses), ((), ()))
        self.assertFalse(self.context.profile.exists)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            self.context.today = date(2000, 1, 1)
        with self.assertRaises(TypeError):
            self.context.session_kinds['s2'] = {}

    def test_each_kind_of_record_is_loaded_once(self):
        loaders = {'anomalies': (records, 'load_anomalies'), 'ideas': (ideas, 'load_ideas'),
                   'lenses': (records_lines, 'load_lenses'), 'session_kinds': (records_lines, 'load_session_kinds'),
                   'profile': (profile, 'load_profile'), 'metrics_rows': (metrics, 'load_lines'),
                   'rechecks': (addenda, 'scan_rechecks')}
        for attribute, (module, name) in loaders.items():
            with self.subTest(attribute=attribute), \
                    mock.patch.object(module, name, wraps=getattr(module, name)) as loader:
                getattr(self.context, attribute)
                getattr(self.context, attribute)
                self.assertEqual(loader.call_count, 1)

    def test_context_carries_the_user_config_and_plugin_folders(self):
        self.assertEqual(self.context.user_config, self.home.parent / 'user-config')
        self.assertEqual(self.context.plugin_root, self.home.parent / 'plugin')
        self.assertEqual(context(self.home, plugin_root=Path('elsewhere')).plugin_root, Path('elsewhere'))

    def test_context_carries_the_data_folder_and_it_may_be_absent(self):
        self.assertTrue(self.context.data.is_dir())
        self.assertNotEqual(self.context.data, self.home)
        self.assertIsNone(context(self.home, data=None).data)


class IndexSectionTest(DigestCase):
    def test_backlog_counts_and_top_three_by_score(self):
        for signature, impact, occurrences in (('a', 1, 1), ('b', 3, 2), ('c', 2, 2), ('d', 1, 3)):
            write_text(self.home / 'anomalies' / f'{signature}.md', anomaly_text(signature, impact, occurrences))
        write_text(self.home / 'anomalies' / 'z.md', anomaly_text('z', 3, 3, status='fixed'))
        self.assertEqual(index.digest_section(self.context),
                         ['## Backlog', '4 open · 1 closed', '**problems**', '- 6  b', '- 4  c', '- 3  d'])

    def test_backlog_count_line_shows_the_stale_anomalies(self):
        write_text(self.home / 'anomalies' / 'a.md', anomaly_text('a', 1, 1))
        write_text(self.home / 'anomalies' / 'z.md', anomaly_text('z', 3, 3, status='fixed'))
        write_text(self.home / 'anomalies' / 'old.md', anomaly_text('old', 1, 1, status='stale'))
        self.assertEqual(index.digest_section(self.context)[1], '1 open · 2 closed (1 stale)')

    def test_empty_backlog_says_so(self):
        self.assertEqual(index.digest_section(self.context), ['## Backlog', '0 open · 0 closed'])


class BacklogListsTest(DigestCase):
    def test_the_top_problems_and_the_top_wins_are_two_lists_of_at_most_digest_top_each(self):
        """AC-15: the wins score higher than every problem, yet all of the top problems are listed."""
        for signature, kind, impact, occurrences in (
                ('p1', 'problem', 3, 3), ('p2', 'problem', 3, 2), ('p3', 'problem', 2, 2), ('p4', 'problem', 1, 2),
                ('w1', 'win', 5, 4), ('w2', 'win', 5, 3), ('w3', 'win', 5, 2), ('w4', 'win', 4, 2)):
            write_text(self.home / 'anomalies' / f'{signature}.md',
                       anomaly_text(signature, impact, occurrences, kind=kind))
        lines = index.digest_section(self.context)
        self.assertEqual(lines[0], '## Backlog')
        listed = [name for line in lines for name in ('p1', 'p2', 'p3', 'p4', 'w1', 'w2', 'w3', 'w4')
                  if line.endswith(f'  {name}')]
        self.assertEqual(sorted(listed), ['p1', 'p2', 'p3', 'w1', 'w2', 'w3'], lines)
        self.assertEqual([n for n in listed if n[0] == 'p'], ['p1', 'p2', 'p3'])   # each list by score
        self.assertEqual([n for n in listed if n[0] == 'w'], ['w1', 'w2', 'w3'])


class ElapsedAndDollarsSectionTest(DigestCase):
    """AC-13: a unit counts in the window of its last `build` line's end. Last 14 days before the clock
    (2026-10-04): 09-21 to 10-04; the 14 days before: 09-07 to 09-20."""

    def build(self, unit, session, ticket, started, ended):
        return {'feature': unit, 'stage': 'build', 'session': session, 'date': ended[:10], 'ticket': ticket,
                'started': started, 'ended': ended}

    def write_units(self, rows, prices, user_fields=None):
        """`prices` maps a session to its cost_usd total; None writes no cost_usd, a pair (total, calls) a cost_usd
        with that many calls on a model with no price row. A dict in place of the total is the `by_agent` split, and
        its sum the total. `user_fields` maps a session to more fields of its row."""
        def cost(price):
            if price is None:
                return {}
            total, calls = price if isinstance(price, tuple) else (price, 0)
            split = {}
            if isinstance(total, dict):
                total, split = sum(total.values()), {'by_agent': total}
            return {'cost_usd': {'total': total, **split,
                                 'unpriced_calls_by_model': {'claude-opus-4-8': calls} if calls else {}}}
        write_text(self.home / 'work-units.jsonl', ''.join(json.dumps(row) + '\n' for row in rows))
        write_text(self.home / 'metrics.jsonl', ''.join(
            json.dumps({'session_id': session, 'weighted': 1.0, **cost(price), **(user_fields or {}).get(session, {}),
                        'first_ts': '2026-10-01T10:00:00.000Z', 'last_ts': '2026-10-01T10:30:00.000Z'}) + '\n'
            for session, price in prices.items()))

    def user_cost(self, reply_min, prompts, approvals):
        return {'reply_min': reply_min, 'human_prompts': prompts, 'approvals': approvals}

    def user_lines(self, rows, user_fields):
        """The digest lines below the elapsed minutes, for unpriced sessions with the fields `user_fields`."""
        self.write_units(rows, dict.fromkeys(user_fields), user_fields)
        lines = worklog.per_ticket_section(self.context)
        self.assertTrue(lines[4].startswith('- elapsed minutes '), lines)
        return lines[5:]

    def test_both_numbers_per_merged_ticket_are_pooled_per_window_and_older_units_are_left_out(self):
        self.write_units([
            # last window by its last build line, though its first one ended in the window before: two merged
            # tickets, 10 + 68 elapsed minutes, 13.0 dollars
            self.build('recent', 'r1', '01', '2026-09-15 10:00', '2026-09-15 10:10'),
            self.build('recent', 'r1', '01', '2026-10-01 10:00', '2026-10-01 10:34'),
            self.build('recent', 'r2', '02', '2026-10-01 10:34', '2026-10-01 11:08'),
            # ended on the first day of the last window: one merged ticket, 24 minutes, 3.5 dollars; with
            # `recent` that is 102 minutes and 16.5 dollars over 3 tickets: 34 minutes and 5.5 dollars
            self.build('edge-in', 'e1', '01', '2026-09-21 10:00', '2026-09-21 10:24'),
            # the 14 days before: one merged ticket, 53 minutes, 9.5 dollars
            self.build('prior', 'q1', '01', '2026-09-10 10:00', '2026-09-10 10:53'),
            # ended the day before the last window: 33 minutes, 4.5 dollars; with `prior` 43 minutes and 7 dollars
            self.build('edge-out', 'e2', '01', '2026-09-20 10:00', '2026-09-20 10:33'),
            # older than both windows: 457 minutes, 777 dollars
            self.build('ancient', 'o1', '01', '2026-08-01 10:00', '2026-08-01 17:37'),
        ], {'r1': 6.0, 'r2': 7.0, 'e1': 3.5, 'q1': 9.5, 'e2': 4.5, 'o1': 777.0})
        blocks, block = [], []
        for line in digest.render(self.context) + ['']:
            if line:
                block.append(line)
            else:
                blocks.append('\n'.join(block))
                block = []
        found = [text for text in blocks if value_in(text, '5.5') and value_in(text, '43')]
        self.assertEqual(len(found), 1, blocks)
        for number in ('5.5', '34', '7', '43'):
            self.assertTrue(value_in(found[0], number), found[0])
        for number in ('777', '457'):
            self.assertNotIn(number, found[0])

    def test_the_dollars_pool_only_units_whose_sessions_are_all_priced_and_each_window_names_the_units_left_out(self):
        """AC-13 amended: `gap` has a session with no cost_usd, so the last window's dollars stay 16.5 over 3 tickets
        while its minutes add gap's 10 (112 over 5); both units of the window before have an unpriced session (one
        with no cost_usd, one with a call on a model with no price row), so its dollars are none."""
        self.write_units([
            self.build('recent', 'r1', '01', '2026-10-01 10:00', '2026-10-01 10:34'),
            self.build('recent', 'r2', '02', '2026-10-01 10:34', '2026-10-01 11:08'),
            self.build('edge-in', 'e1', '01', '2026-09-21 10:00', '2026-09-21 10:34'),
            self.build('gap', 'g1', '01', '2026-10-02 10:00', '2026-10-02 10:05'),
            self.build('gap', 'g2', '02', '2026-10-02 10:05', '2026-10-02 10:10'),
            self.build('prior', 'q1', '01', '2026-09-10 10:00', '2026-09-10 10:53'),
            self.build('edge-out', 'e2', '01', '2026-09-20 10:00', '2026-09-20 10:33'),
        ], {'r1': 6.0, 'r2': 7.0, 'e1': 3.5, 'g1': 2.0, 'g2': None, 'q1': (9.5, 2), 'e2': None})
        lines = worklog.per_ticket_section(self.context)
        self.assertEqual([lines[1], lines[4]], [
            '- list-price dollars 5.50 (n=3, 1 unit without a price left out) '
            'vs none (n=0, 2 units without a price left out)',
            '- elapsed minutes 22.4 (n=5) vs 43.0 (n=2)'])

    def test_a_session_whose_lines_belong_to_two_units_of_a_window_adds_its_dollars_once(self):
        """s1 holds a build line of `alpha` and one of `beta`: 3.0 + 3.0 over 3 tickets is 2.00, not 3.00, and of
        the review dollars 1.5 + 1.5 over 3 tickets is 1.00, not 1.50."""
        self.write_units([
            self.build('alpha', 's1', '01', '2026-10-01 10:00', '2026-10-01 10:30'),
            self.build('beta', 's1', '01', '2026-10-01 10:30', '2026-10-01 11:00'),
            self.build('beta', 's2', '02', '2026-10-02 10:00', '2026-10-02 10:30'),
        ], dict.fromkeys(('s1', 's2'), {'anomaly:code': 1.5, 'main': 1.5}))
        self.assertEqual(worklog.per_ticket_section(self.context)[1:3], [
            '- list-price dollars 2.00 (n=3) vs - (n=0)',
            '- review dollars 1.00 (n=3) vs - (n=0)'])

    def test_the_review_dollars_and_the_median_changed_lines_follow_the_list_price_dollars(self):
        """The plan reviewer, the main loop and the implementer are in the split and are no review dollars."""
        self.write_units([
            self.closed('recent', '01', '2026-10-01 10:00', changed_lines=40),
            self.closed('recent', '02', '2026-10-01 11:00', changed_lines=60),
            self.closed('prior', '01', '2026-09-10 10:00', changed_lines=7),
        ], {'recent-01': {'anomaly:code': 1.0, 'anomaly:feature': 2.0, 'anomaly:plan': 8.0, 'main': 4.0},
            'recent-02': {'anomaly:security': 0.5, 'anomaly:implement': 16.0},
            'prior-01': {'anomaly:code': 0.25, 'anomaly:feature': 0.5, 'anomaly:security': 1.0, 'main': 2.0}})
        self.assertEqual(worklog.per_ticket_section(self.context)[1:5], [
            '- list-price dollars 15.75 (n=2) vs 3.75 (n=1)',
            '- review dollars 1.75 (n=2) vs 1.75 (n=1)',
            '- median changed lines 50 (n=2) vs 7 (n=1)',
            '- elapsed minutes 0.0 (n=2) vs 0.0 (n=1)'])

    def test_review_dollars_leave_out_a_unit_without_a_price_or_a_split_and_count_no_reviewer_as_zero(self):
        """`mixed` has one session with a split and one with a total only; `unpriced` has a split and a call on a
        model with no price row."""
        self.write_units([
            self.closed('paid', '01', '2026-10-01 10:00'),
            self.closed('free', '01', '2026-10-01 10:00'),
            self.closed('mixed', '01', '2026-10-01 10:00'),
            self.closed('mixed', '02', '2026-10-01 11:00'),
            self.closed('unpriced', '01', '2026-10-01 10:00'),
            self.closed('bare', '01', '2026-09-10 10:00'),
            self.closed('gone', '01', '2026-09-10 10:00'),
        ], {'paid-01': {'anomaly:code': 3.0}, 'free-01': {'main': 4.0}, 'mixed-01': {'anomaly:code': 50.0},
            'mixed-02': 5.0, 'unpriced-01': ({'anomaly:code': 70.0}, 2), 'bare-01': 5.0})
        self.assertEqual(worklog.per_ticket_section(self.context)[2],
                         '- review dollars 1.50 (n=2, 2 units without a price left out) '
                         'vs none (n=0, 2 units without a price left out)')

    def test_review_dollars_count_the_reviewers_the_profile_names_beside_the_core_three(self):
        """The plan reviewer stays out, also when the profile lists it."""
        write_text(self.home / 'profile.md', '---\nreviewers:\n  code: org-code\n  security: org-sec\n  team-x\n'
                   '  anomaly:plan\n---\n')
        self.write_units([self.closed('alpha', '01', '2026-10-01 10:00')],
                         {'alpha-01': {'anomaly:code': 1.0, 'anomaly:feature': 2.0, 'anomaly:security': 4.0,
                                       'org-code': 8.0, 'org-sec': 16.0, 'team-x': 32.0, 'anomaly:plan': 64.0,
                                       'stranger': 128.0}})
        self.assertEqual(worklog.per_ticket_section(self.context)[2], '- review dollars 63.00 (n=1) vs - (n=0)')
        for error in (OSError('unreadable'), records.RecordError('unreadable'), gitrepo.GitError('unreadable'),
                      paths.PathError('unreadable')):
            with self.subTest(error=error), mock.patch.object(ports, 'resolve', side_effect=error):
                self.assertEqual(worklog.per_ticket_section(self.context)[2],
                                 '- review dollars 7.00 (n=1) vs - (n=0)')

    def test_the_median_changed_lines_are_over_the_tickets_of_each_window_that_have_a_count(self):
        counted = [self.closed('alpha', '01', '2026-10-01 10:00', changed_lines=10),
                   self.closed('alpha', '02', '2026-10-01 11:00', changed_lines=500),
                   self.closed('beta', '01', '2026-10-02 10:00', changed_lines=20)]
        uncounted = [self.closed('bare', ticket, '2026-10-02 10:00') for ticket in ('01', '02', '03')]
        older = [self.closed('prior', f'{number:02}', '2026-09-10 10:00', changed_lines=value)
                 for number, value in enumerate((100, 200, 110, 90), 1)]
        for rows, now, before in (
                (counted + older, '20 (n=3)', '105 (n=4)'),
                (counted + uncounted[:1] + older, '20 (n=3, 1 ticket without a count left out)', '105 (n=4)'),
                (counted + uncounted + older, '20 (n=3, 3 tickets without a count left out)', '105 (n=4)'),
                (uncounted + older, 'none (n=0, 3 tickets without a count left out)', '105 (n=4)'),
                (older, '- (n=0)', '105 (n=4)'),
                (counted, '20 (n=3)', '- (n=0)')):
            with self.subTest(now=now, before=before):
                self.write_units(rows, {})
                self.assertEqual(worklog.per_ticket_section(self.context)[3],
                                 f'- median changed lines {now} vs {before}')

    def test_your_minutes_prompts_and_approvals_follow_the_elapsed_minutes_pooled_per_window(self):
        """Last window: 76.8 minutes, 11 prompts and 5 approvals over 3 merged tickets of 2 units and 2 sessions;
        the window before: 18.6, 5 and 3 over 2 merged tickets of 1 session."""
        self.assertEqual(self.user_lines([
            self.build('recent', 'a1', '01', '2026-10-01 10:00', '2026-10-01 10:30'),
            self.build('recent', 'a1', '02', '2026-10-01 10:30', '2026-10-01 11:00'),
            self.build('edge-in', 'b1', '01', '2026-09-21 10:00', '2026-09-21 10:30'),
            self.build('prior', 'q1', '01', '2026-09-10 10:00', '2026-09-10 10:30'),
            self.build('prior', 'q1', '02', '2026-09-10 10:30', '2026-09-10 11:00'),
        ], {'a1': self.user_cost(40.2, 7, 4), 'b1': self.user_cost(36.6, 4, 1), 'q1': self.user_cost(18.6, 5, 3)}), [
            '- your minutes 25.6 (n=3) vs 9.3 (n=2)',
            '- your prompts 3.7 (n=3) vs 2.5 (n=2)',
            '- your approvals 1.7 (n=3) vs 1.5 (n=2)',
            '- fix rounds none (n=0; 3 tickets without a count left out) '
            'vs none (n=0; 2 tickets without a count left out)'])

    def test_a_unit_with_a_session_without_a_number_is_left_out_of_that_line_only(self):
        """`nulls` has a session with null approvals; `old` has one without reply_min and approvals, as an older
        row; `gone`, in the window before, has a session with no metrics row."""
        rows = [
            self.build('full', 'f1', '01', '2026-10-01 10:00', '2026-10-01 10:30'),
            self.build('nulls', 'n1', '01', '2026-10-01 11:00', '2026-10-01 11:30'),
            self.build('nulls', 'n2', '02', '2026-10-01 11:30', '2026-10-01 12:00'),
            self.build('old', 'o1', '01', '2026-10-02 10:00', '2026-10-02 10:30'),
            self.build('old', 'o2', '01', '2026-10-02 10:30', '2026-10-02 11:00'),
            self.build('kept', 'p1', '01', '2026-09-10 10:00', '2026-09-10 10:30'),
            self.build('gone', 'z1', '01', '2026-09-11 10:00', '2026-09-11 10:30'),
            self.build('gone', 'z2', '02', '2026-09-11 10:30', '2026-09-11 11:00'),
        ]
        self.assertEqual(self.user_lines(rows, {
            'f1': self.user_cost(12.0, 3, 2),
            'n1': self.user_cost(10.0, 4, None), 'n2': self.user_cost(14.0, 2, 6),
            'o1': {'human_prompts': 5}, 'o2': self.user_cost(30.0, 2, 8),
            'p1': self.user_cost(9.0, 2, 1), 'z2': self.user_cost(50.0, 50, 50),
        }), [
            '- your minutes 12.0 (n=3, 1 unit not measured left out) vs 9.0 (n=1, 1 unit not measured left out)',
            '- your prompts 4.0 (n=4) vs 2.0 (n=1, 1 unit not measured left out)',
            '- your approvals 2.0 (n=1, 2 units not measured left out) '
            'vs 1.0 (n=1, 1 unit not measured left out)',
            '- fix rounds none (n=0; 4 tickets without a count left out) '
            'vs none (n=0; 3 tickets without a count left out)'])

    def test_a_window_with_none_measured_shows_none_and_one_with_no_merged_ticket_a_dash(self):
        self.assertEqual(self.user_lines([
            self.build('old', 'o1', '01', '2026-10-01 10:00', '2026-10-01 10:30'),
            self.build('older', 'o2', '01', '2026-10-02 10:00', '2026-10-02 10:30'),
        ], {'o1': {'human_prompts': 5}, 'o2': {'human_prompts': 2}}), [
            '- your minutes none (n=0, 2 units not measured left out) vs - (n=0)',
            '- your prompts 3.5 (n=2) vs - (n=0)',
            '- your approvals none (n=0, 2 units not measured left out) vs - (n=0)',
            '- fix rounds none (n=0; 2 tickets without a count left out) vs -'])

    def test_a_measured_total_of_zero_shows_as_zero(self):
        self.assertEqual(self.user_lines(
            [self.build('quiet', 's1', '01', '2026-10-01 10:00', '2026-10-01 10:30')],
            {'s1': self.user_cost(0.0, 0, 0)}), [
            '- your minutes 0.0 (n=1) vs - (n=0)',
            '- your prompts 0.0 (n=1) vs - (n=0)',
            '- your approvals 0.0 (n=1) vs - (n=0)',
            '- fix rounds none (n=0; 1 ticket without a count left out) vs -'])

    def test_a_session_of_two_units_of_a_window_adds_your_numbers_once(self):
        """s1 holds a build line of `alpha` and one of `beta`; `alpha` is left out of the approvals, so s1's
        approvals come in with `beta`."""
        self.assertEqual(self.user_lines([
            self.build('alpha', 's1', '01', '2026-10-01 10:00', '2026-10-01 10:30'),
            self.build('alpha', 's3', '01', '2026-10-01 10:30', '2026-10-01 11:00'),
            self.build('beta', 's1', '01', '2026-10-01 11:00', '2026-10-01 11:30'),
            self.build('beta', 's2', '02', '2026-10-02 10:00', '2026-10-02 10:30'),
        ], {'s1': self.user_cost(4.5, 3, 4), 's2': self.user_cost(1.5, 1, 1), 's3': self.user_cost(3.0, 2, None)}), [
            '- your minutes 3.0 (n=3) vs - (n=0)',
            '- your prompts 2.0 (n=3) vs - (n=0)',
            '- your approvals 2.5 (n=2, 1 unit not measured left out) vs - (n=0)',
            '- fix rounds none (n=0; 3 tickets without a count left out) vs -'])

    def closed(self, unit, ticket, ended, **counts):
        return self.build(unit, f'{unit}-{ticket}', ticket, ended, ended) | counts

    def fix_rounds_line(self, rows):
        self.write_units(rows, {})
        return worklog.per_ticket_section(self.context)[-1]

    def test_fix_rounds_are_the_mean_and_the_share_of_two_or_more_over_the_tickets_of_each_window(self):
        """`alpha` counts in the last window with all its tickets, the one that ended before it too."""
        self.assertEqual(self.fix_rounds_line([
            self.closed('alpha', '01', '2026-09-15 10:00', fix_rounds=0),
            self.closed('alpha', '02', '2026-10-01 10:00', fix_rounds=0),
            self.closed('alpha', '03', '2026-10-01 11:00', fix_rounds=1),
            self.closed('alpha', '04', '2026-10-01 12:00', fix_rounds=1),
            self.closed('beta', '01', '2026-10-02 10:00', fix_rounds=3),
            self.closed('prior', '01', '2026-09-10 10:00', fix_rounds=2),
            self.closed('prior', '02', '2026-09-10 11:00', fix_rounds=3),
            self.closed('prior', '03', '2026-09-10 12:00', fix_rounds=0),
            self.closed('prior', '04', '2026-09-10 13:00', fix_rounds=1),
            self.closed('ancient', '01', '2026-08-01 10:00', fix_rounds=9),
        ]), '- fix rounds 1.0 (n=5; 2+ rounds 20%) vs 1.5 (n=4; 2+ rounds 50%)')

    def test_fix_rounds_name_the_tickets_without_a_count_and_a_window_with_no_merged_ticket_is_a_dash(self):
        counted = [self.closed('new', '01', '2026-10-01 10:00', fix_rounds=0),
                   self.closed('new', '02', '2026-10-01 11:00', fix_rounds=2)]
        uncounted = [self.closed('bare', ticket, '2026-10-02 10:00') for ticket in ('01', '02', '03')]
        older = [self.closed('prior', '01', '2026-09-10 10:00', fix_rounds=1),
                 self.closed('prior', '02', '2026-09-10 11:00', fix_rounds=2)]
        before = '1.5 (n=2; 2+ rounds 50%)'
        for rows, now in (
                (counted + uncounted + older, '1.0 (n=2; 2+ rounds 50%; 3 tickets without a count left out)'),
                (counted + uncounted[:1] + older, '1.0 (n=2; 2+ rounds 50%; 1 ticket without a count left out)'),
                (uncounted + older, 'none (n=0; 3 tickets without a count left out)'),
                (older, '-')):
            with self.subTest(now=now):
                self.assertEqual(self.fix_rounds_line(rows), f'- fix rounds {now} vs {before}')

    def test_a_ticket_closed_twice_takes_the_fix_rounds_of_the_build_line_that_ended_last(self):
        """Ticket 01 has an older line at the end of the file, ticket 02 a later line with no readable end, ticket
        03 two lines with the same end; the line of ticket 04 that ended last has no count."""
        self.assertEqual(self.fix_rounds_line([
            self.closed('alpha', '01', '2026-10-02 10:00', fix_rounds=1),
            self.closed('alpha', '02', '2026-10-01 09:00', fix_rounds=0),
            self.closed('alpha', '03', '2026-10-01 10:00', fix_rounds=4),
            self.closed('alpha', '04', '2026-10-01 09:00', fix_rounds=3),
            self.closed('alpha', '04', '2026-10-01 11:00'),
            self.closed('alpha', '02', '2026-10-01 10:00', fix_rounds=5) | {'ended': 'soon'},
            self.closed('alpha', '03', '2026-10-01 10:00', fix_rounds=2),
            self.closed('alpha', '01', '2026-09-30 10:00', fix_rounds=4),
        ]), '- fix rounds 1.0 (n=3; 2+ rounds 33%; 1 ticket without a count left out) vs -')

    def test_a_unit_with_no_ticket_numbers_is_one_ticket_for_fix_rounds(self):
        self.assertEqual(self.fix_rounds_line([
            self.closed('solo', None, '2026-10-01 10:00', fix_rounds=5),
            self.closed('solo', None, '2026-10-01 11:00', fix_rounds=2),
        ]), '- fix rounds 2.0 (n=1; 2+ rounds 100%) vs -')

    def test_a_stored_fix_rounds_that_is_no_whole_number_of_zero_or_more_counts_as_missing(self):
        stored = (3, '2', -1, 2.0, 1.5, True)
        self.assertEqual(self.fix_rounds_line([
            self.closed('alpha', f'{number:02}', '2026-10-01 10:00', fix_rounds=value)
            for number, value in enumerate(stored, 1)
        ]), '- fix rounds 3.0 (n=1; 2+ rounds 100%; 5 tickets without a count left out) vs -')

    def test_a_merged_ticket_gives_its_date_and_changed_lines_and_a_bad_value_reads_as_missing(self):
        good = self.closed('alpha', '01', '2026-10-01 10:00', changed_lines=140)
        bad = self.closed('alpha', '02', '2026-10-01 11:00', changed_lines=-1) | {'date': 'soon'}
        self.assertEqual([(ticket.day, ticket.changed_lines) for ticket in unit_report.merged_counts([good, bad])],
                         [(date(2026, 10, 1), 140), (None, None)])

    def test_a_build_line_without_a_ticket_number_is_no_ticket_in_a_unit_with_numbered_tickets(self):
        self.assertEqual(self.fix_rounds_line([
            self.closed('alpha', '01', '2026-10-01 10:00', fix_rounds=1),
            self.closed('alpha', None, '2026-10-01 11:00'),
        ]), '- fix rounds 1.0 (n=1; 2+ rounds 0%) vs -')

    def test_the_eval_spend_against_the_cap_follows_the_per_ticket_section(self):
        self.write_units([self.build('recent', 'r1', '01', '2026-10-01 10:00', '2026-10-01 10:34')],
                         {'r1': 6.0, 'bench': 1.5}, {'bench': {'cwd_first': '/tmp/anomaly-bench-ab12cd34'}})
        lines = digest.render(self.context)
        headings = [line for line in lines if line.startswith('## ')]
        per_ticket = headings.index(worklog.per_ticket_section(self.context)[0])
        self.assertEqual(headings[per_ticket + 1:][:1], ['## Eval spend: October 2026'], headings)
        self.assertIn('- $1.50 of $75.00 (2%) · bench run 1.50', lines)


class RecheckSectionTest(DigestCase):
    """AC-16 and AC-17: an addenda line whose target changed since the line was written, or whose target
    is gone, is listed under re-check."""
    STALE = '0a1b2c3d'   # a stamp that is not the stamp of any file the tests write

    def setUp(self):
        super().setUp()
        self.plugin = self.home.parent / 'plugin'
        write_text(self.plugin / 'skills' / 'observe' / 'SKILL.md', '# observe\n')
        write_text(self.plugin / 'skills' / 'research' / 'SKILL.md', '# research\n')

    def line(self, name, text, signature, stamp, agent=False, check_by='2026-10-01', **experiment):
        """A line in the addenda file of the skill or agent `name`, with its experiment on record."""
        addenda.append_line(addenda.addendum_path(self.home, name, agent=agent), text, signature, stamp)
        write_experiment_anomaly(self.home, signature, target=f'anomaly:{name}', check_by=check_by,
                                 fixed_by=f'2026-09-10 · addenda/{"agents/" if agent else ""}{name}.md', **experiment)

    def section(self):
        return addenda.recheck_section(self.context)

    def test_a_line_whose_stamp_differs_from_its_targets_hash_is_listed_with_the_drop_command(self):
        current = addenda.stamp(self.plugin / 'skills' / 'observe')
        self.line('observe', 'Ask which repo first.', 'stale-one', self.STALE, result='keep')
        self.line('observe', 'Name the file first.', 'fresh-one', current, result='keep')
        addenda.append_line(addenda.addendum_path(self.home, 'observe'), 'Keep it short.', 'no-record', self.STALE)
        lines = self.section()
        out = '\n'.join(lines)
        self.assertIn('no anomaly no-record in home', out)
        self.assertIn('re-check', lines[0].lower())
        self.assertIn('Ask which repo first.', out)
        self.assertIn("calibrate drop stale-one --reason '<text>'", out)
        self.assertNotIn('fresh-one', out)
        self.assertNotIn('Name the file first.', out)

    def test_a_stale_line_whose_experiment_has_no_result_shows_its_check_date_not_the_drop_command(self):
        self.line('research', 'Cite the source.', 'in-flight', self.STALE, check_by='2026-10-25')
        lines = self.section()
        self.assertTrue(any('in-flight' in line and '2026-10-25' in line for line in lines), lines)
        self.assertNotIn('calibrate drop', '\n'.join(lines))

    def test_a_target_that_cannot_be_read_is_listed_with_why_and_does_not_stop_the_section(self):
        self.line('observe', 'Ask which repo first.', 'stale-one', self.STALE, result='keep')
        with mock.patch.object(addenda, 'stamp', side_effect=PermissionError(13, 'Permission denied')):
            out = '\n'.join(self.section())
        self.assertIn('the skill observe not read (Permission denied)', out)

    def test_an_addenda_file_whose_skill_or_agent_is_gone_is_listed_naming_the_missing_target(self):
        write_text(self.plugin / 'skills' / 'gone-skill' / 'notes.md', 'left over\n')   # a folder without SKILL.md
        self.line('gone-skill', 'Ask which repo first.', 'skill-line', self.STALE, result='keep')
        self.line('gone-agent', 'Name the file first.', 'agent-line', self.STALE, agent=True, result='keep')
        out = '\n'.join(self.section())
        self.assertIn('the skill gone-skill is gone from the plugin', out)
        self.assertIn('the agent gone-agent is gone from the plugin', out)


    def test_each_hidden_line_is_named_whether_or_not_its_stamp_is_current(self):
        """AC-23, D-19: a line without a recorded experiment and a line past the cap of 5, which print hides."""
        current = addenda.stamp(self.plugin / 'skills' / 'observe')
        path = addenda.addendum_path(self.home, 'observe')
        addenda.append_line(path, 'A rule with no record.', 'no-record', current)
        rules = [f'Rule number {number}.' for number in range(constants.ADDENDA_MAX_LINES + 1)]
        write_text(addenda.addendum_path(self.home, 'research'),
                   ''.join(f'{rule} [exp: sig-{number} · {addenda.stamp(self.plugin / "skills" / "research")}]\n'
                           for number, rule in enumerate(rules)))
        for number in range(len(rules)):
            write_experiment_anomaly(self.home, f'sig-{number}')
        out = '\n'.join(self.section())
        self.assertIn('A rule with no record.', out)
        self.assertEqual(sum(rule in out for rule in rules), 1, out)

    def test_a_line_both_stale_and_hidden_is_listed_once_under_stale_only(self):
        """D-19 Amended: a stale line with no recorded experiment is also hidden from print."""
        addenda.append_line(addenda.addendum_path(self.home, 'observe'), 'A stale rule with no record.',
                            'no-record', self.STALE)
        out = '\n'.join(self.section())
        self.assertEqual(out.count('A stale rule with no record.'), 1, out)
        self.assertNotIn('lines hidden from print', out)


class DigestCommandTest(DigestCase):
    def test_digest_prints_registered_sections_with_the_injected_date(self):
        def dated(context):
            return [f'home {context.home.name}, today {context.today}']
        with mock.patch.object(digest, 'SECTIONS', (('index', 'digest_section'),)), \
                mock.patch.object(index, 'digest_section', dated):
            code, out, err = run_cli('digest', '--home', str(self.home),
                                     now=datetime(2026, 11, 2, tzinfo=timezone.utc))
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(out, 'home home, today 2026-11-02\n')

    def test_digest_passes_the_user_config_and_plugin_folders_to_sections(self):
        def folders(context):
            return [context.user_config.name, context.plugin_root.name]
        environ = {'CLAUDE_PLUGIN_ROOT': str(Path(self.tmp.name) / 'env-plug')}
        with mock.patch.object(digest, 'SECTIONS', (('index', 'digest_section'),)), \
                mock.patch.object(index, 'digest_section', folders):
            _, out, _ = run_cli('digest', '--home', str(self.home), '--user-config',
                                str(Path(self.tmp.name) / 'opt-cfg'), environ=environ)
        self.assertEqual(out.splitlines(), ['opt-cfg', 'env-plug'])

    def test_digest_passes_the_data_folder_to_sections(self):
        def folder(context):
            return [context.data.name]
        with mock.patch.object(digest, 'SECTIONS', (('index', 'digest_section'),)), \
                mock.patch.object(index, 'digest_section', folder):
            _, from_option, _ = run_cli('digest', '--home', str(self.home), '--data',
                                        str(Path(self.tmp.name) / 'opt-data'))
            _, from_env, _ = run_cli('digest', '--home', str(self.home),
                                     environ={'ANOMALY_DATA': str(Path(self.tmp.name) / 'env-data')})
        self.assertEqual((from_option, from_env), ('opt-data\n', 'env-data\n'))

    def test_digest_without_a_data_folder_uses_os_cache_outside_home(self):
        cache_root = Path(self.tmp.name) / 'cache'
        expected_data = cache_root / 'anomaly' / 'data' if sys.platform == 'win32' else cache_root / 'anomaly'
        environ = {'LOCALAPPDATA': str(cache_root), 'XDG_CACHE_HOME': str(cache_root)}

        def folder(context):
            return [str(context.data)]
        with mock.patch.object(digest, 'SECTIONS', (('index', 'digest_section'),)), \
                mock.patch.object(index, 'digest_section', folder):
            code, out, _ = run_cli('digest', '--home', str(self.home), environ=environ)
        self.assertEqual((code, out), (0, f'{expected_data}\n'))

    def test_the_calibrate_addendum_is_the_last_thing_the_digest_prints(self):
        """AC-13: the output without an addenda file stays as it was, and the addendum follows it."""
        write_experiment_anomaly(self.home, 'skipped-top')
        _, before, _ = run_cli('digest', '--home', str(self.home))
        addenda.append_line(addenda.addendum_path(self.home, 'calibrate'), 'Read the backlog top down.',
                            'skipped-top', '0a1b2c3d')
        code, after, err = run_cli('digest', '--home', str(self.home))
        self.assertEqual((code, err), (0, ''))
        self.assertTrue(before.strip(), before)
        self.assertTrue(after.startswith(before), after)
        self.assertIn('Read the backlog top down.', after.rstrip().splitlines()[-1])

    def test_digest_refuses_a_data_folder_inside_home(self):
        code, out, err = run_cli('digest', '--home', str(self.home), '--data', str(self.home / 'state'))
        self.assertEqual((code, out), (2, ''))
        self.assertTrue(err.startswith('anomaly: data folder'))


class ContextBuilderTest(DigestCase):
    def args(self, *argv):
        import argparse
        parser = argparse.ArgumentParser(parents=[digest.folder_options()])
        for name in ('--home', '--data'):
            parser.add_argument(name)
        args = parser.parse_args(list(argv))
        args.now = datetime(2026, 10, 4, 12, tzinfo=timezone.utc)
        args.today = args.now.date()
        return args

    def test_the_folders_come_from_the_options_then_the_environment(self):
        root = Path(self.tmp.name)
        cache_root = root / 'cache'
        expected_data = cache_root / 'anomaly' / 'data' if sys.platform == 'win32' else cache_root / 'anomaly'
        args = self.args('--home', str(self.home), '--user-config', str(root / 'uc'))
        built = digest.context_from_args(args, {'CLAUDE_PLUGIN_ROOT': str(root / 'plug'),
                                                'LOCALAPPDATA': str(cache_root),
                                                'XDG_CACHE_HOME': str(cache_root)})
        self.assertEqual((built.home, built.user_config, built.plugin_root, built.data, built.today),
                         (self.home, root / 'uc', root / 'plug', expected_data, date(2026, 10, 4)))

    def test_a_resolved_data_folder_is_used_as_given(self):
        data = Path(self.tmp.name) / 'data'
        built = digest.context_from_args(self.args('--home', str(self.home)), {}, data=data)
        self.assertEqual(built.data, data)

    def test_a_strict_context_refuses_an_invalid_record(self):
        write_text(self.home / 'anomalies' / 'bad.md', anomaly_text('bad', 9, 1))
        loose = digest.context_from_args(self.args('--home', str(self.home)), {})
        self.assertEqual(len(loose.anomalies), 1)
        strict = digest.context_from_args(self.args('--home', str(self.home)), {}, strict=True)
        with self.assertRaises(records.RecordError):
            strict.anomalies


if __name__ == '__main__':
    unittest.main()
