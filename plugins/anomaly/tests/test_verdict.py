import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from anomaly_loop import constants, permutation, records, records_lines, trends, verdict, verdict_metrics
from tests.fixtures import context, metrics_row, write_anomaly_with, write_text, write_experiment_anomaly, write_metrics_rows
from tests.test_calibrate import FIX, CalibrateCase, build_lines, spread, units

RULE = '; permutation test, ADR-0009'   # every verdict reason ends with the rule that produced it
RARE_RULE = '; rare-event rule, ADR-0009'   # ... and a rare-event primary's with its own rule
SHARED_RULE = '; shared-guard rule, ADR-0053'   # ... and a worse guard shared with other experiments' with its rule


def shown(sample):
    """(value, sessions) of a Sample: what a reading line shows."""
    return sample.value, sample.n


PER_DISPATCH = 'model-weighted tokens per dispatch'   # the metric is this name and an agent name


def dispatch_row(session, dispatches, model_weighted, agent='anomaly:facts', unknown_models=None, **others):
    """A metrics row of a session that dispatched `agent` `dispatches` times, whose calls weigh
    `model_weighted`, as metrics.build_row names the fields (`subagents.by_type`,
    `model_weighted_by_agent`, `unknown_model_by_agent`). `others` maps other agents to
    (dispatches, model-weighted tokens)."""
    spawned = {agent: (dispatches, model_weighted), **others}
    return metrics_row(session, '2026-10-01', subagents={'by_type': {name: n for name, (n, _) in spawned.items()}},
                       model_weighted_by_agent={name: total for name, (_, total) in spawned.items()},
                       unknown_model_by_agent=unknown_models or {})


# ---------- the metric registry ----------

class RegistryTest(unittest.TestCase):
    def test_the_trend_metrics_and_the_sighting_metrics_are_registered(self):
        names = verdict_metrics.METRIC_NAMES
        for name in ('weighted tokens', 'active minutes', 'interrupts', 'denials', 'sightings since the fix',
                     'rework sightings', 'late-catch sightings'):
            self.assertIn(name, names)
        for category in constants.CATEGORIES:
            self.assertIn(f'{category} sightings', names)
        self.assertEqual(len(names), len(set(names)))

    def test_the_metric_list_is_exactly_the_current_names_so_a_new_name_fails_it(self):
        """AC-14: the calibrate experiment metrics gain no name for dollars or elapsed minutes (D-7)."""
        names = list(verdict_metrics.METRIC_NAMES)
        self.assertIn('fix rounds per ticket', names)
        names.remove('fix rounds per ticket')   # its place in the list is free
        self.assertEqual(
            names,
            ['weighted tokens', 'active minutes', 'interrupts', 'denials', 'weighted tokens without security',
             'active minutes per merged ticket', 'sightings since the fix',
             *(f'{category} sightings' for category in constants.CATEGORIES),
             'model-weighted tokens per dispatch <agent>'])

    def test_weighted_tokens_without_security_leave_the_security_reviewers_tokens_out(self):
        rows = [metrics_row('s1', '2026-10-01', weighted=1000.0, tokens_by_agent={
                    'anomaly:security': {'weighted': 300.0}, 'anomaly:code': {'weighted': 200.0}}),
                metrics_row('s2', '2026-10-01', weighted=900.0, tokens_by_agent={}),
                metrics_row('s3', '2026-10-01', weighted=800.0)]
        found = verdict_metrics.resolve_metric('weighted tokens without security').read(None, None, rows, None)
        self.assertEqual((found.values, found.value), ((700.0, 900.0, 800.0), 800.0))

    def test_weighted_tokens_without_security_leave_out_the_agent_that_holds_the_security_lens_in_the_contexts_home(self):
        """AC-16 (ticket 02 of lens-adapters): a `reviewers.security` line names the agent whose entry is subtracted."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / 'home'
            write_text(home / 'profile.md', '---\nreviewers:\n  security: org-sec\n---\n')
            rows = [metrics_row('s1', '2026-10-01', weighted=1000.0, tokens_by_agent={
                'anomaly:security': {'weighted': 300.0}, 'org-sec': {'weighted': 150.0}})]
            found = verdict_metrics.resolve_metric('weighted tokens without security').read(
                context(home), None, rows, None)
        self.assertEqual(found.values, (550.0,))

    def test_weighted_tokens_without_security_stop_when_the_ports_cannot_be_resolved(self):
        """An unreadable ports error from ports.resolve is not caught: it stops the metric, with no guessed agent."""
        rows = [metrics_row('s1', '2026-10-01', weighted=1000.0, tokens_by_agent={
            'anomaly:security': {'weighted': 300.0}, 'org-sec': {'weighted': 150.0}})]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(verdict_metrics.ports, 'resolve',
                                                                    side_effect=OSError('unreadable')):
            with self.assertRaises(OSError):
                verdict_metrics.resolve_metric('weighted tokens without security').read(
                    context(Path(tmp).resolve() / 'home'), None, rows, None)

    def test_weighted_tokens_without_security_leave_out_the_core_security_reviewer_when_the_reviewers_block_has_no_security_line(self):
        """AC-16, second half: a `reviewers:` block with no `security:` line subtracts the `anomaly:security` entry."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / 'home'
            write_text(home / 'profile.md', '---\nreviewers:\n  code: org-code\n---\n')
            rows = [metrics_row('s1', '2026-10-01', weighted=1000.0, tokens_by_agent={
                'anomaly:security': {'weighted': 300.0}, 'org-code': {'weighted': 150.0}})]
            found = verdict_metrics.resolve_metric('weighted tokens without security').read(
                context(home), None, rows, None)
        self.assertEqual(found.values, (700.0,))

    def test_weighted_tokens_without_security_treats_none_agent_table_or_bucket_as_unobserved(self):
        rows = [
            metrics_row('s1', '2026-10-01', weighted=1000.0, tokens_by_agent=None),
            metrics_row('s2', '2026-10-01', weighted=1000.0, tokens_by_agent={'anomaly:security': None}),
            metrics_row('s3', '2026-10-01', weighted=1000.0, tokens_by_agent={'anomaly:security': {'weighted': None}}),
            metrics_row('s4', '2026-10-01', weighted=1000.0, tokens_by_agent={'anomaly:security': {'weighted': 250.0}}),
        ]
        found = verdict_metrics.resolve_metric('weighted tokens without security').read(None, None, rows, None)
        self.assertEqual((found.values, found.value), ((750.0,), 750.0))

    def test_model_weighted_tokens_per_dispatch_resolves_for_any_agent_name_and_divides_by_its_dispatches(self):
        for agent in ('anomaly:facts', 'Explore'):
            with self.subTest(agent=agent):
                rows = [dispatch_row('s1', 4, 800.0, agent, other=(3, 9999.0)),
                        dispatch_row('s2', 2, 900.0, agent)]
                found = verdict_metrics.resolve_metric(f'{PER_DISPATCH} {agent}')
                self.assertEqual(found.name, f'{PER_DISPATCH} {agent}')   # the agent's case is kept
                self.assertEqual(found.read(None, None, rows, None).values, (200.0, 450.0))

    def test_a_session_with_no_dispatch_of_the_agent_has_no_value_rather_than_0(self):
        rows = [dispatch_row('s1', 2, 400.0),
                dispatch_row('s2', 1, 50.0, agent='anomaly:code'),
                metrics_row('s3', '2026-10-01')]
        found = verdict_metrics.resolve_metric(f'{PER_DISPATCH} anomaly:facts').read(None, None, rows, None)
        self.assertEqual(found.values, (200.0,))

    def test_a_session_with_a_call_of_the_agent_on_a_model_with_no_factor_has_no_value(self):
        rows = [dispatch_row('s1', 2, 400.0),
                dispatch_row('s2', 2, 400.0, unknown_models={'anomaly:facts': 1}),
                dispatch_row('s3', 2, 600.0, other=(1, 5.0), unknown_models={'other': 1})]   # another agent's call
        found = verdict_metrics.resolve_metric(f'{PER_DISPATCH} anomaly:facts').read(None, None, rows, None)
        self.assertEqual(found.values, (200.0, 300.0))

    def test_a_session_with_a_spawn_without_meta_has_no_value_since_its_calls_count_but_not_its_dispatch(self):
        short = {**dispatch_row('s2', 2, 400.0), 'skipped_spawns': 1}   # its dispatch is counted as `unknown`
        rows = [dispatch_row('s1', 2, 400.0), short, {**dispatch_row('s3', 2, 600.0), 'skipped_spawns': 0}]
        found = verdict_metrics.resolve_metric(f'{PER_DISPATCH} anomaly:facts').read(None, None, rows, None)
        self.assertEqual(found.values, (200.0, 300.0))

    def test_a_name_resolves_without_regard_to_case_or_outer_spaces(self):
        self.assertEqual(verdict_metrics.resolve_metric('  Active Minutes ').name, 'active minutes')
        self.assertEqual(verdict_metrics.resolve_metric('  Model-Weighted Tokens Per Dispatch anomaly:facts ').name,
                         f'{PER_DISPATCH} anomaly:facts')   # the prefix is read in any case, the agent keeps its own

    def test_an_unknown_or_double_name_is_a_clear_error_that_lists_the_known_ones(self):
        for name in ('active minutes per build session', 'active minutes, weighted tokens', '',
                     f'{PER_DISPATCH} a b', f'{PER_DISPATCH} <agent>'):
            with self.assertRaises(records.RecordError) as caught:
                verdict_metrics.resolve_metric(name)
            self.assertIn('unknown metric', str(caught.exception))
            self.assertIn('weighted tokens', str(caught.exception))


class SightingRateTest(CalibrateCase):
    DAYS = (date(2026, 9, 1), date(2026, 9, 10))

    def read(self, lines, rows, kind='build'):
        """The window Sample of the registered `sightings since the fix`, for an anomaly with `lines`."""
        anomaly = SimpleNamespace(sightings=lines, experiment=SimpleNamespace(kind=kind, skill=''))
        return verdict_metrics.REGISTRY[verdict_metrics.SIGHTINGS_SINCE_FIX].read(self.ctx(), anomaly, rows, self.DAYS)

    def rate(self, lines, kind='build'):
        rows = [metrics_row('b1', '2026-09-02', skills=['implement']), metrics_row('b2', '2026-09-03', skills=['implement'])]
        write_metrics_rows(self.home, rows + [metrics_row('u1', '2026-09-04'),
                                              metrics_row('o1', '2026-08-20', skills=['implement'])])
        self.backlog_started('2026-08-01')
        return self.read(lines, rows, kind)

    def test_a_sighting_from_a_measured_session_of_another_kind_is_left_out(self):
        self.assertEqual(self.rate(['2026-09-04 · demo · u1 · other kind']), (0, (0, 0), 0))
        self.assertEqual(self.rate(['2026-09-04 · demo · u1 · other kind'], kind=''), (0.5, (0, 0), 1))

    def test_a_sighting_from_a_session_that_was_not_measured_or_is_outside_the_window_counts_as_left_out(self):
        for case, line in (('not_measured', '2026-09-05 · demo · never-measured · seen'),
                           ('measured_of_the_kind_outside_the_window', '2026-09-05 · demo · o1 · seen')):
            with self.subTest(case=case):
                self.assertEqual(self.rate([line]), (0.5, (0, 0), 1))

    def test_an_identical_line_counts_once(self):
        line = '2026-09-02 · demo · b1 · seen'
        self.assertEqual(self.rate([line, line]), (0.5, (1, 0), 0))

    def test_a_sighting_on_the_first_day_of_the_window_counts_and_the_day_before_does_not(self):
        self.assertEqual(self.rate(['2026-09-01 · demo · b1 · first day', '2026-08-31 · demo · b1 · before']),
                         (0.5, (1, 0), 0))

    def test_a_window_that_starts_on_the_backlogs_first_day_is_known(self):
        rows = [metrics_row('b1', '2026-09-02', skills=['implement'])]
        write_metrics_rows(self.home, rows)
        self.backlog_started('2026-09-01')
        self.assertEqual(self.read([], rows), (0, (0,), 0))

    def test_a_window_that_starts_before_the_backlog_began_is_unknown(self):
        rows = [metrics_row('b1', '2026-09-02', skills=['implement'])]
        write_metrics_rows(self.home, rows)
        self.backlog_started('2026-09-05')
        self.assertEqual(self.read([], rows), (None, (0,), 0))


PER_TICKET = 'active minutes per merged ticket'   # AC-31


class MinutesPerTicketTest(CalibrateCase):
    def build_line(self, session, stage='build', ticket=None, ended='2026-10-01 10:40', feature='feat-a'):
        records_lines.append_work_unit(self.home, records_lines.work_unit_record(
            feature, stage, session, '2026-10-01', ended=ended, ticket=ticket))

    def values(self, rows):
        return verdict_metrics.resolve_metric(PER_TICKET).read(self.ctx(), None, rows, None)

    def test_a_session_value_is_its_active_minutes_divided_by_its_distinct_merged_tickets(self):
        rows = [metrics_row('s1', '2026-10-01', active_min=60.0),
                metrics_row('s2', '2026-10-01', active_min=40.0),
                metrics_row('s3', '2026-10-01', active_min=50.0)]
        for ticket in ('01', '02', '03'):
            self.build_line('s1', ticket=ticket)
        self.build_line('s1', ticket=None)             # a build line with no ticket adds none
        self.build_line('s1', stage='review', ticket='04')   # nor does another stage's line
        self.build_line('s2', ticket=None)             # s2 has only these two: no ticket, another stage
        self.build_line('s2', stage='review', ticket='01')
        for ticket in ('01', '02', '03', '04'):        # another session's lines are not s1's
            self.build_line('other-session', ticket=ticket)
        found = verdict_metrics.resolve_metric(PER_TICKET).read(self.ctx(), None, rows, None)
        self.assertEqual(found.values, (20.0,))        # s2 and s3 (no line at all) are left out, not 0

    def test_a_repeated_build_line_counts_once_and_the_same_number_in_another_unit_counts_apart(self):
        for ticket, feature in (('01', 'feat-a'), ('01', 'feat-a'), ('02', 'feat-a'), ('01', 'feat-b')):
            self.build_line('s1', ticket=ticket, feature=feature)
        self.assertEqual(self.values([metrics_row('s1', '2026-10-01', active_min=60.0)]).values, (20.0,))

    def test_a_session_with_only_an_ad_hoc_build_line_counts_one_merged_ticket(self):
        self.build_line('s1', ticket=None, feature='light')   # a unit with no ticket number on any line
        self.assertEqual(self.values([metrics_row('s1', '2026-10-01', active_min=30.0)]).values, (30.0,))

    def test_a_unit_is_ad_hoc_by_all_its_lines_not_by_one_sessions_lines(self):
        self.build_line('s1', ticket='01')
        self.build_line('s2', ticket=None)   # s2's only line is ticketless, but its unit is numbered
        rows = [metrics_row('s1', '2026-10-01', active_min=60.0), metrics_row('s2', '2026-10-01', active_min=40.0)]
        self.assertEqual(self.values(rows).values, (60.0,))   # s2 is left out

    def test_the_window_value_is_the_median_of_the_sessions(self):
        for session, tickets in (('s1', ('01', '02', '03')), ('s2', ('04',)), ('s3', ('05', '06', '07'))):
            for ticket in tickets:
                self.build_line(session, ticket=ticket)
        found = self.values([metrics_row('s1', '2026-10-01', active_min=60.0),
                             metrics_row('s2', '2026-10-01', active_min=60.0),
                             metrics_row('s3', '2026-10-01', active_min=90.0)])
        self.assertEqual((found.values, found.value), ((20.0, 60.0, 30.0), 30.0))   # the mean would be 36.7

    def test_the_metric_is_declared_as_a_primary_with_the_late_catch_guard(self):
        self.assertEqual(verdict_metrics.experiment_metrics('slow-check', PER_TICKET, 'late-catch sightings'),
                         (PER_TICKET, 'late-catch sightings'))
        self.assertTrue(verdict_metrics.resolve_metric(PER_TICKET).per_session)   # so declare gives no backlog warning


# ---------- the verdict ----------

class VerdictCase(CalibrateCase):
    def experiment(self, metric='active minutes', guard='interrupts', kind='build', fixed_by=FIX, **fields):
        write_experiment_anomaly(self.home, 'slow-check', metric=metric, guard=guard, kind=kind,
                                 fixed_by=fixed_by, check_by='2026-10-01', status='fixed', **fields)

    def interrupted(self, before, after, rows, count=1):
        """The sessions `rows` (of `before` or `after`) with `count` interrupts each: the guard `interrupts`
        rises or falls there. Rewrites the metrics file."""
        for row in rows:
            row['friction']['interrupts'] = count
        write_metrics_rows(self.home, before + after)

    def judged(self):
        ctx = self.ctx()
        [anomaly] = [a for a in ctx.anomalies if a.signature == 'slow-check']
        return verdict.verdict(ctx, anomaly)

    def redo(self, rows, day='2026-09-23', signature='redo'):
        """A rework problem seen once in each session of `rows` (by session id), on `day`."""
        lines = [f'{day} · demo · {row["session_id"]} · redone {n}' for n, row in enumerate(rows)]
        write_anomaly_with(self.home, signature, category='rework', occurrences=len(lines), sightings=lines)


class VerdictTest(VerdictCase):
    def test_a_real_change_for_the_better_gives_keep_and_names_the_rule(self):
        self.baseline_and_after(before_active=20, after_active=10)
        self.experiment()
        found = self.judged()
        self.assertEqual(found[:2], ('keep', 'active minutes made a real change for the better and the guard held'
                                     + RULE))
        primary, guard = found.readings[:2]
        self.assertEqual((shown(primary.before), shown(primary.after)), ((20, 6), (10, 5)))
        self.assertEqual((guard.before, guard.after), ((0, (0,) * 6, 0), (0, (0,) * 5, 0)))

    def test_too_few_sessions_on_a_side_is_inconclusive(self):
        for after_active in (10, 40):
            with self.subTest(after_active=after_active):
                self.baseline_and_after(before_active=20, after_active=after_active, after_n=4)
                self.experiment()
                found = self.judged()
                self.assertEqual(found.result, 'inconclusive')
                self.assertIn(f'active minutes cannot be judged yet: fewer than {constants.VERDICT_MIN_SAMPLES} '
                              'sessions on a side', found.reason)

    def test_the_same_data_gives_the_same_chance_alone_and_result_with_many_sessions(self):
        self.baseline_and_after(before_active=20, after_active=18, before_n=25, after_n=25)
        self.experiment()
        first, second = self.judged(), self.judged()
        lines = [verdict.reading_line(found.readings[0], 'primary') for found in (first, second)]
        self.assertEqual((lines[0], first.result), (lines[1], second.result))
        self.assertIn('(n=25) since, -10%; 13% of random splits change this much → within noise', lines[0])
        self.baseline_and_after(before_active=20, after_active=10, before_n=25, after_n=25)
        self.assertIn('-50%; 1% of random splits change this much → real change',
                      verdict.reading_line(self.judged().readings[0], 'primary'))

    def test_a_change_below_the_floor_is_within_noise_even_when_chance_alone_is_low(self):
        self.baseline_and_after(before_active=20, after_active=17.6, before_n=25, after_n=25)
        self.experiment()
        found = self.judged()
        self.assertIn('-12%; 6% of random splits change this much → within noise',
                      verdict.reading_line(found.readings[0], 'primary'))
        self.assertEqual(found.result, 'inconclusive')

    def test_left_out_sightings_cannot_turn_a_tested_rise_into_an_improvement(self):
        before, after = self.baseline_and_after()
        self.redo(before[:1] + [{'session_id': 'never-measured'}] * 8, day='2026-09-12', signature='redo-before')
        self.redo(after)
        self.experiment(metric='rework sightings')
        found = self.judged()
        line = verdict.reading_line(found.readings[0], 'primary')
        self.assertIn('1.5 (n=6) before, 1 (n=5) since, -33%; 2% of random splits change this much → within noise',
                      line)
        self.assertIn('→ within noise; the tested sessions moved the other way', line)
        self.assertEqual(found[:2], ('inconclusive', 'rework sightings is within noise' + RULE))

    def test_only_sessions_of_the_experiment_kind_count(self):
        self.baseline_and_after(before_active=20, after_active=10)
        rows = self.ctx().metrics_rows + tuple(self.rows(['2026-09-23'] * 5, active=90, skills=(), prefix='u'))
        write_metrics_rows(self.home, list(rows))
        self.experiment()
        self.assertEqual(shown(self.judged().readings[0].after), (10, 5))
        self.experiment(kind='')
        self.assertEqual(self.judged().readings[0].after.n, 10)

    def test_a_worse_primary_reverts(self):
        self.baseline_and_after(before_active=10, after_active=20)
        self.experiment()
        self.assertEqual(self.judged()[:2], ('revert', 'active minutes got worse' + RULE))

    def test_a_guard_that_fell_lets_a_better_primary_keep(self):
        before, after = self.baseline_and_after(before_active=20, after_active=10)
        self.interrupted(before, after, before[:3])
        self.experiment()
        found = self.judged()
        self.assertEqual((found.readings[1].before.value, found.readings[1].after.value), (0.5, 0))
        self.assertEqual(found.result, 'keep')
        self.assertEqual(verdict.reading_line(found.readings[1], 'guard'),
                         '- interrupts (guard): 0.5 (n=6) before, 0 (n=5) since, -100%; '
                         '100% of random splits change this much → within noise')

    def test_three_interrupts_after_the_fix_make_the_guard_worse(self):
        before, after = self.baseline_and_after(before_active=20, after_active=10)
        self.interrupted(before, after, after[1:4])
        self.experiment()
        found = self.judged()
        self.assertEqual(found.readings[1].after, (0.6, (0, 1, 1, 1, 0), 0))
        self.assertEqual(found[:2], ('revert', 'the guard interrupts got worse; quality comes first' + RULE))
        self.assertEqual(verdict.reading_line(found.readings[1], 'guard'),
                         '- interrupts (guard): 0 (n=6) before, 0.6 (n=5) since, from 0; '
                         '7% of random splits change this much → real change')

    def test_the_guard_reads_the_one_way_level_not_the_two_way_one(self):
        before, after = self.baseline_and_after(before_active=20, after_active=10)
        self.interrupted(before, after, after[1:4])
        self.experiment()
        self.assertEqual(self.judged().result, 'revert')   # chance alone for a rise is 7%, at or below 10%
        with mock.patch.dict(trends.LEVELS, {permutation.TWO_WAY: 0.10, permutation.WORSE: 0.05}):
            found = self.judged()
        self.assertEqual(verdict.compare(found.readings[1]), 'same')
        self.assertEqual(found[:2], ('keep', 'active minutes made a real change for the better and the guard held'
                                     + RULE))

    def test_two_interrupts_after_the_fix_are_within_noise_for_the_guard(self):
        before, after = self.baseline_and_after(before_active=20, after_active=10)
        self.interrupted(before, after, after[1:3])
        self.experiment()
        found = self.judged()
        self.assertEqual(found.result, 'keep')
        line = verdict.reading_line(found.readings[1], 'guard')
        self.assertIn('0.4 (n=5) since, from 0; ', line)
        self.assertIn('→ within noise', line)

    def test_one_interrupt_against_few_sessions_is_within_noise(self):
        before, after = self.baseline_and_after(before_active=20, after_active=10)
        self.interrupted(before, after, after[:1])
        self.experiment()
        found = self.judged()
        self.assertEqual(verdict.compare(found.readings[1]), 'same')
        self.assertEqual(found.result, 'keep')

    def test_a_guard_read_per_session_needs_no_sightings(self):
        before, after = self.baseline_and_after(before_active=20, after_active=10)
        for row in after:
            row['friction']['interrupts'] = 2
        write_metrics_rows(self.home, before + after)
        self.experiment(guard='interrupts')
        found = self.judged()
        self.assertEqual(found.result, 'revert')
        self.assertIn('the guard interrupts got worse', found.reason)

    def test_a_sighting_metric_named_as_the_guard_is_judged_like_any_other_guard(self):
        self.baseline_and_after(before_active=20, after_active=10)
        self.experiment(guard='sightings since the fix')
        found = self.judged()
        self.assertEqual(found.result, 'keep')
        self.assertEqual(verdict.reading_line(found.readings[1], 'guard'),
                         '- sightings since the fix (guard): 0 (n=6) before, 0 (n=5) since; '
                         '100% of random splits change this much → within noise')

    def rare_event(self, sightings=(), **fields):
        """The experiment of a fix judged by recurrence: the anomaly's own `sightings`."""
        self.experiment(metric='sightings since the fix', sightings=list(sightings), **fields)
        return self.judged()

    def test_a_rare_event_fix_that_did_not_come_back_is_unproven_and_its_line_has_no_test_part(self):
        before, after = self.baseline_and_after()
        found = self.rare_event([f'2026-09-1{n} · demo · {row["session_id"]} · seen'
                                 for n, row in enumerate(before[:3])])
        self.assertEqual(found.readings[0].before, (0.5, (1, 1, 1, 0, 0, 0), 0))
        self.assertEqual(found.readings[0].after, (0, (0,) * 5, 0))
        self.assertEqual(found[:2], ('unproven', 'no recurrence in build sessions since the fix' + RARE_RULE))
        self.assertEqual(found.sightings_since, 0)
        self.assertEqual(verdict.reading_line(found.readings[0], 'primary'),
                         '- sightings since the fix (primary): 0.5 (n=6) before, 0 (n=5) since; '
                         'sightings since the fix: 0')

    def test_a_rare_event_fix_that_came_back_reverts_and_the_line_shows_the_sightings(self):
        _, after = self.baseline_and_after()
        found = self.rare_event([f'2026-09-25 · demo · {after[0]["session_id"]} · back'])
        self.assertEqual(found[:2], ('revert', 'the anomaly came back after the fix (sightings since the fix: 1)'
                                     + RARE_RULE))
        self.assertEqual(verdict.reading_line(found.readings[0], 'primary'),
                         '- sightings since the fix (primary): 0 (n=6) before, 0.2 (n=5) since; '
                         'sightings since the fix: 1')

    def test_a_sighting_from_a_measured_session_of_another_kind_does_not_bring_a_rare_event_fix_back(self):
        self.baseline_and_after()
        write_metrics_rows(self.home, list(self.ctx().metrics_rows) + [metrics_row('u1', '2026-09-25')])
        lines = ['2026-09-25 · demo · u1 · another kind']
        found = self.rare_event(lines)
        self.assertEqual((found.result, found.sightings_since), ('unproven', 0))
        found = self.rare_event(lines, kind='')
        self.assertEqual((found.result, found.sightings_since), ('revert', 1))

    def test_a_sighting_of_any_member_of_a_batch_counts_as_a_sighting_of_the_batch(self):
        _, after = self.baseline_and_after()
        back = [f'2026-09-25 · demo · {after[0]["session_id"]} · back']
        for metric, guard in (('sightings since the fix', 'rework sightings'), ('active minutes', 'interrupts')):
            with self.subTest(metric=metric):
                shared = dict(metric=metric, guard=guard, kind='build', fixed_by=FIX, check_by='2026-10-01',
                              status='fixed')
                self.batch_members(signatures=('slow-check',), **shared)
                self.batch_members(signatures=('other-check',), sightings=back, **shared)
                self.assertEqual(self.judged().sightings_since, 1)

    def test_a_sighting_after_the_fix_of_a_member_closed_since_still_counts_for_the_batch(self):
        _, after = self.baseline_and_after()
        shared = dict(metric='sightings since the fix', guard='rework sightings', kind='build', fixed_by=FIX,
                      check_by='2026-10-01')
        self.batch_members(signatures=('slow-check',), status='fixed', **shared)
        self.batch_members(signatures=('other-check',), status='wontfix',
                           sightings=[f'2026-09-25 · demo · {after[0]["session_id"]} · back'], **shared)
        self.assertEqual(self.judged().sightings_since, 1)

    def test_a_closed_member_is_judged_on_its_own_sightings_only(self):
        _, after = self.baseline_and_after()
        shared = dict(metric='sightings since the fix', guard='rework sightings', kind='build', fixed_by=FIX,
                      check_by='2026-10-01')
        self.batch_members(signatures=('slow-check',), status='wontfix', **shared)
        self.batch_members(signatures=('other-check',), status='fixed',
                           sightings=[f'2026-09-25 · demo · {after[0]["session_id"]} · back'], **shared)
        self.assertEqual(self.judged().sightings_since, 0)

    def test_a_sighting_of_any_member_of_a_batch_on_the_fix_day_counts_for_the_batch(self):
        self.baseline_and_after()
        shared = dict(metric='active minutes', guard='rework sightings', kind='build', fixed_by=FIX,
                      check_by='2026-10-01', status='fixed')
        self.batch_members(signatures=('slow-check',), **shared)
        self.batch_members(signatures=('other-check',), sightings=['2026-09-20 · demo · x0 · on the fix day'],
                           **shared)
        self.assertEqual(self.judged().fix_day_sightings, 1)

    def test_the_unproven_reason_names_the_kind_only_when_the_experiment_has_one(self):
        self.baseline_and_after()
        self.assertEqual(self.rare_event(kind='')[:2], ('unproven', 'no recurrence since the fix' + RARE_RULE))

    def test_a_worse_guard_reverts_a_rare_event_fix_before_the_recurrence_is_read(self):
        before, after = self.baseline_and_after()
        self.interrupted(before, after, after[1:4])
        found = self.rare_event([f'2026-09-25 · demo · {after[0]["session_id"]} · back'])
        self.assertEqual(found[:2], ('revert', 'the guard interrupts got worse; quality comes first'
                                     + RARE_RULE))

    def test_a_guard_with_too_few_sessions_does_not_block_a_rare_event_fix_and_is_named(self):
        self.baseline_and_after(after_n=4)
        found = self.rare_event()
        self.assertEqual(found[:2], ('unproven', 'no recurrence in build sessions since the fix; the guard interrupts could '
                                     'not be judged (fewer than 5 sessions on a side)' + RARE_RULE))

    def peer(self, signature='peer-check', fixed_by='2026-09-20 · def5678', kind='build', **fields):
        """Another experiment whose fix landed on `fixed_by`: a peer of slow-check when that day is from
        slow-check's fix day to today and its kind is slow-check's or none (ADR-0053)."""
        write_experiment_anomaly(self.home, signature, metric='sightings since the fix', guard='rework sightings',
                                 kind=kind, fixed_by=fixed_by, check_by='2026-10-11', status='fixed', **fields)

    def test_a_worse_guard_shared_with_another_experiment_in_the_window_goes_to_the_user(self):
        before, after = self.baseline_and_after()
        self.interrupted(before, after, after[1:4])
        self.peer()
        self.assertEqual(self.rare_event()[:2], (
            'inconclusive', 'the guard interrupts got worse, but 1 other experiment landed in the same window '
                            '(peer-check): the rise cannot be blamed on this one; the user decides' + SHARED_RULE))

    def test_the_shared_guard_reason_names_the_first_two_peers_and_counts_the_rest(self):
        before, after = self.baseline_and_after()
        self.interrupted(before, after, after[1:4])
        for signature, day in (('c-peer', '2026-09-20'), ('a-peer', '2026-09-26'), ('b-peer', '2026-09-20')):
            self.peer(signature, fixed_by=f'{day} · def5678')
        self.assertIn('but 3 other experiments landed in the same window (b-peer, c-peer, +1):',
                      self.rare_event().reason)

    def test_a_rare_event_fix_that_came_back_reverts_even_when_its_worse_guard_is_shared(self):
        before, after = self.baseline_and_after()
        self.interrupted(before, after, after[1:4])
        self.peer()
        found = self.rare_event([f'2026-09-25 · demo · {after[0]["session_id"]} · back'])
        self.assertEqual(found[:2], ('revert', 'the anomaly came back after the fix (sightings since the fix: 1); the '
                                               'guard interrupts also rose, shared with 1 other experiment'
                                     + RARE_RULE))

    def test_a_worse_count_primary_reverts_even_when_the_worse_guard_is_shared(self):
        before, after = self.baseline_and_after(before_active=10, after_active=20)
        self.interrupted(before, after, after[1:4])
        self.peer()
        self.experiment()
        self.assertEqual(self.judged()[:2], ('revert', 'active minutes got worse' + RULE))

    def test_a_better_count_primary_with_a_shared_worse_guard_goes_to_the_user(self):
        before, after = self.baseline_and_after(before_active=20, after_active=10)
        self.interrupted(before, after, after[1:4])
        self.peer()
        self.experiment()
        found = self.judged()
        self.assertEqual(found.result, 'inconclusive')
        self.assertTrue(found.reason.endswith('the user decides' + SHARED_RULE), found.reason)

    def test_no_peer_from_the_same_batch_an_earlier_fix_or_another_kind(self):
        before, after = self.baseline_and_after()
        self.interrupted(before, after, after[1:4])
        for name, peer, batch in (('same batch', {'batch': 'batch-one'}, 'batch-one'),
                                  ('fixed the day before', {'fixed_by': '2026-09-19 · def5678'}, ''),
                                  ('another kind', {'kind': 'plan'}, '')):
            with self.subTest(name):
                self.peer(**peer)
                self.assertEqual(self.rare_event(batch=batch)[:2], (
                    'revert', 'the guard interrupts got worse; quality comes first' + RARE_RULE))

    def test_sightings_since_the_fix_are_always_reported(self):
        self.baseline_and_after()
        self.experiment(sightings=['2026-09-25 · demo · x1 · back', '2026-09-20 · demo · x0 · on the fix day',
                                   '2026-09-01 · demo · x2 · old'])
        self.assertEqual(self.judged().sightings_since, 1)

    def test_sightings_on_the_fix_day_are_counted_apart(self):
        self.baseline_and_after()
        self.experiment(sightings=['2026-09-20 · demo · x0 · on the fix day', '2026-09-20 · demo · x1 · again',
                                   '2026-09-01 · demo · x2 · old'])
        found = self.judged()
        self.assertEqual((found.sightings_since, found.fix_day_sightings), (0, 2))

    def test_weighted_tokens_as_primary_also_reads_active_minutes_and_time_comes_before_tokens(self):
        self.baseline_and_after(before_weighted=2000, after_weighted=1000, before_active=10, after_active=20)
        self.experiment(metric='weighted tokens')
        found = self.judged()
        self.assertEqual([r.name for r in found.readings], ['weighted tokens', 'interrupts', 'active minutes'])
        self.assertEqual(found[:2], ('revert', 'active minutes got worse; time comes before tokens' + RULE))
        self.baseline_and_after(before_weighted=2000, after_weighted=1000, before_active=10, after_active=10)
        self.assertEqual(self.judged().result, 'keep')

    def dispatch_fields(self, rows, model_weighted, unknown=()):
        """Give each of `rows` two dispatches of anomaly:facts weighing `model_weighted`; the rows at
        the indexes `unknown` have a call of it on a model with no factor. Rewrites the metrics file."""
        for index, row in enumerate(rows):
            fields = dispatch_row(row['session_id'], 2, model_weighted,
                                  unknown_models={'anomaly:facts': 1} if index in unknown else None)
            row.update({key: fields[key] for key in ('subagents', 'model_weighted_by_agent', 'unknown_model_by_agent')})

    def test_model_weighted_tokens_per_dispatch_also_reads_active_minutes_and_time_comes_before_tokens(self):
        before, after = self.baseline_and_after(before_active=10, after_active=20)
        self.dispatch_fields(before, 400.0)
        self.dispatch_fields(after, 200.0)
        write_metrics_rows(self.home, before + after)
        self.experiment(metric=f'{PER_DISPATCH} anomaly:facts')
        found = self.judged()
        self.assertEqual([r.name for r in found.readings],
                         [f'{PER_DISPATCH} anomaly:facts', 'interrupts', 'active minutes'])
        self.assertEqual(found[:2], ('revert', 'active minutes got worse; time comes before tokens' + RULE))

    def test_verify_says_how_many_sessions_it_skipped_for_a_model_with_no_factor(self):
        before, after = self.baseline_and_after(before_n=7, after_n=6)
        self.dispatch_fields(before, 400.0, unknown=(0,))
        self.dispatch_fields(after, 200.0, unknown=(0,))
        write_metrics_rows(self.home, before + after)
        self.experiment(metric=f'{PER_DISPATCH} anomaly:facts')
        code, out, err = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('(n=6) before', out)
        self.assertIn('(n=5) since', out)
        self.assertIn('- sessions skipped for a model with no factor: 2\n', out)
        self.assertNotIn('.meta.json', out)   # no row has a spawn without it
        self.dispatch_fields(before, 400.0)
        self.dispatch_fields(after, 200.0)
        write_metrics_rows(self.home, before + after)
        self.experiment(metric=f'{PER_DISPATCH} anomaly:facts')
        self.assertNotIn('no factor', self.cli('verify', '--signature', 'slow-check')[1])

    def test_verify_counts_sessions_with_a_spawn_without_meta_on_a_line_of_their_own(self):
        before, after = self.baseline_and_after(before_n=7, after_n=6)
        self.dispatch_fields(before, 400.0, unknown=(0, 1))
        self.dispatch_fields(after, 200.0)
        before[1]['skipped_spawns'] = 1   # also has a call on a model with no factor: counted on the spawn line only
        after[0]['skipped_spawns'] = 1
        # every spawn of the agent lacked .meta.json: its dispatch sits under `unknown`, its calls do not
        before[2].update(subagents={'by_type': {'unknown': 1}}, skipped_spawns=1)
        write_metrics_rows(self.home, before + after)
        self.experiment(metric=f'{PER_DISPATCH} anomaly:facts')
        code, out, err = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('(n=4) before', out)
        self.assertIn('(n=5) since', out)
        self.assertIn('- sessions skipped for a model with no factor: 1\n'
                      '- sessions skipped for a spawn without .meta.json: 3\n', out)

    def test_tokens_cannot_be_kept_while_active_minutes_cannot_be_judged(self):
        self.baseline_and_after(before_weighted=2000, after_weighted=1000, before_active=10,
                                after_active=[10, 10, 10, None, None])
        self.experiment(metric='weighted tokens')
        found = self.judged()
        self.assertEqual(found.result, 'inconclusive')
        self.assertEqual(found.reason, 'active minutes cannot be judged yet: fewer than '
                                       f'{constants.VERDICT_MIN_SAMPLES} sessions on a side; time comes before tokens' + RULE)

    def test_quality_comes_before_time(self):
        before, after = self.baseline_and_after(before_weighted=2000, after_weighted=1000, before_active=10,
                                                after_active=20)
        self.interrupted(before, after, after[:3])
        self.experiment(metric='weighted tokens')
        found = self.judged()
        self.assertEqual(found.result, 'revert')
        self.assertIn('the guard interrupts got worse', found.reason)

    def test_a_baseline_before_the_backlog_began_makes_a_sighting_primary_unknown(self):
        self.baseline_and_after(before_active=20, after_active=10)
        self.backlog_started('2026-09-01')
        self.experiment(metric='rework sightings')
        found = self.judged()
        self.assertEqual(found.readings[0].before.value, None)
        self.assertEqual(found.result, 'inconclusive')
        self.assertIn('the backlog does not cover the 28 days before the fix', found.reason)

    def test_a_fix_without_a_date_or_an_unknown_metric_is_a_clear_error(self):
        self.experiment(fixed_by='abc1234')
        with self.assertRaises(records.RecordError) as caught:
            self.judged()
        self.assertIn('fixed_by', str(caught.exception))
        self.experiment(metric='minutes per build')
        with self.assertRaises(records.RecordError):
            self.judged()


def watched(guard='rework sightings'):
    """The phrase every reason of an experiment with a watched guard carries before its rule (ADR-0054)."""
    return f'the guard {guard} is watched by the quality alarm, ADR-0054'


class WatchedGuardTest(VerdictCase):
    """A guard that counts sightings of a category is read and shown, and never sets the result (D-7)."""

    def test_the_category_of_a_sighting_guard_is_its_name_without_sightings(self):
        self.assertEqual(verdict.guard_category('rework sightings'), 'rework')

    def experiment(self, guard='rework sightings', **fields):
        super().experiment(guard=guard, **fields)

    def peer(self):
        write_experiment_anomaly(self.home, 'peer-check', metric='sightings since the fix', guard='rework sightings',
                                 kind='build', fixed_by='2026-09-20 · def5678', check_by='2026-10-11', status='fixed')

    def readings(self, before, after):
        """The ways the watched guard `rework sightings` can read, one after the other, each set up on the rows
        before and after: (name, a call that sets it up)."""
        return (('not moved', lambda: None),
                ('fell', lambda: self.redo(before[:3], day='2026-09-12')),
                ('rose', lambda: self.redo(after[1:4])),
                ('rose, shared with a peer', self.peer))

    def test_a_better_count_primary_keeps_whatever_the_watched_guard_read(self):
        before, after = self.baseline_and_after(before_active=20, after_active=10)
        for name, set_up in self.readings(before, after):
            with self.subTest(name):
                set_up()
                self.experiment()
                self.assertEqual(self.judged()[:2], ('keep', f'active minutes made a real change for the better; '
                                                             f'{watched()}' + RULE))

    def test_a_sighting_primary_is_unproven_or_reverted_by_its_own_recurrence_whatever_the_watched_guard_read(self):
        before, after = self.baseline_and_after()
        back = [f'2026-09-25 · demo · {after[0]["session_id"]} · back']
        for name, set_up in self.readings(before, after):
            with self.subTest(name):
                set_up()
                self.experiment(metric='sightings since the fix', sightings=[])
                self.assertEqual(self.judged()[:2], (
                    'unproven', f'no recurrence in build sessions since the fix; {watched()}' + RARE_RULE))
                self.experiment(metric='sightings since the fix', sightings=back)
                self.assertEqual(self.judged()[:2], (
                    'revert', 'the anomaly came back after the fix (sightings since the fix: 1); '
                              f'{watched()}' + RARE_RULE))

    def test_a_thin_unknown_or_shared_watched_guard_never_makes_the_result_inconclusive(self):
        for name, build in (
                ('thin', lambda: self.redo(self.baseline_and_after(
                    before_active=20, after_active=10, before_n=60, after_n=5)[1][:1])),
                ('before the backlog', lambda: (self.baseline_and_after(before_active=20, after_active=10),
                                                self.backlog_started('2026-09-01'))),
                ('shared with a peer', lambda: (self.redo(self.baseline_and_after(
                    before_active=20, after_active=10)[1][1:4]), self.peer()))):
            with self.subTest(name):
                for signature in ('redo', 'peer-check', 'backlog-start'):   # fresh state: nothing of the last subtest
                    records.anomaly_path(self.home, signature).unlink(missing_ok=True)
                build()
                self.experiment()
                self.assertEqual(self.judged()[:2], ('keep', f'active minutes made a real change for the better; '
                                                             f'{watched()}' + RULE))

    def test_a_count_primary_within_noise_is_inconclusive_for_its_own_reason_not_the_watched_guards(self):
        before, after = self.baseline_and_after(before_active=[10, 20, 12, 18, 11, 19],
                                                after_active=[11, 19, 10, 20, 12])
        for name, set_up in (('guard read', lambda: None),
                             ('guard shared with a peer', lambda: (self.redo(after[1:4]), self.peer())),
                             ('fix before the first judgeable day', lambda: self.backlog_started('2026-09-25'))):
            with self.subTest(name):
                set_up()
                self.experiment()
                self.assertEqual(self.judged()[:2], ('inconclusive', f'active minutes is within noise; '
                                                                     f'{watched()}' + RULE))

    def test_the_watched_phrase_comes_before_the_rule_in_every_other_reason(self):
        few = f'fewer than {constants.VERDICT_MIN_SAMPLES} sessions on a side'
        cases = (   # (name, rows, experiment fields, result, reason)
            ('worse active minutes', dict(before_weighted=2000, after_weighted=1000, before_active=10,
                                          after_active=20), dict(metric='weighted tokens'), 'revert',
             f'active minutes got worse; time comes before tokens; {watched()}'),
            ('worse primary', dict(before_active=10, after_active=20), {}, 'revert',
             f'active minutes got worse; {watched()}'),
            ('active minutes that cannot be judged',
             dict(before_weighted=2000, after_weighted=1000, before_active=10, after_active=[10, 10, 10, None, None]),
             dict(metric='weighted tokens'), 'inconclusive',
             f'active minutes cannot be judged yet: {few}; time comes before tokens; {watched()}'),
            ('primary that cannot be judged', dict(before_active=20, after_active=10, after_n=4), {},
             'inconclusive', f'active minutes cannot be judged yet: {few}; {watched()}'))
        for name, rows, fields, result, reason in cases:
            with self.subTest(name):
                self.baseline_and_after(**rows)
                self.experiment(**fields)
                self.assertEqual(self.judged()[:2], (result, reason + RULE))

    def test_the_backlog_gap_reason_of_a_sighting_primary_carries_the_watched_phrase(self):
        self.baseline_and_after(before_active=20, after_active=10)
        self.backlog_started('2026-09-01')
        self.experiment(metric='rework sightings', guard='late-catch sightings')
        self.assertEqual(self.judged()[:2], (
            'inconclusive', f'{trends.BACKLOG_GAP} the {constants.BASELINE_DAYS} days before the fix '
                            f'(it starts on 2026-09-01); {watched("late-catch sightings")}' + RULE))

    def test_the_reading_line_of_a_watched_guard_names_its_role_and_an_interrupts_line_keeps_guard(self):
        self.baseline_and_after(before_active=20, after_active=10)
        for guard, role in (('rework sightings', 'guard, watched by the quality alarm'),
                            ('late-catch sightings', 'guard, watched by the quality alarm'),
                            ('interrupts', 'guard')):
            with self.subTest(guard):
                self.experiment(guard=guard)
                lines = verdict.reading_lines(self.judged())
                self.assertTrue(lines[0].startswith('- active minutes (primary): '), lines[0])
                self.assertTrue(lines[1].startswith(f'- {guard} ({role}): '), lines[1])


class ReadingLineTest(VerdictCase):
    def line(self, found, index=0, role='primary'):
        return verdict.reading_line(found.readings[index], role)

    def test_a_real_change_shows_chance_alone_rounded_up_and_the_verdict_word(self):
        self.baseline_and_after(before_active=20, after_active=10)
        self.experiment()
        self.assertEqual(self.line(self.judged()), '- active minutes (primary): 20 (n=6) before, 10 (n=5) since, '
                                                   '-50%; 4% of random splits change this much → real change')

    def test_a_change_within_noise_is_inconclusive_and_its_line_says_so(self):
        self.baseline_and_after(before_active=[10, 20, 12, 18, 11, 19], after_active=[11, 19, 10, 20, 12])
        self.experiment()
        found = self.judged()
        self.assertEqual(found[:2], ('inconclusive', 'active minutes is within noise' + RULE))
        self.assertEqual(self.line(found), '- active minutes (primary): 15 (n=6) before, 12 (n=5) since, '
                                                   '-20%; 95% of random splits change this much → within noise')

    def test_too_few_sessions_show_the_values_and_sample_sizes_only(self):
        self.baseline_and_after(before_active=20, after_active=10, after_n=4)
        self.experiment()
        self.assertEqual(self.line(self.judged()), '- active minutes (primary): 20 (n=6) before, 10 (n=4) since')

    def test_from_a_zero_baseline_the_line_shows_from_0_with_chance_alone_and_the_verdict_word(self):
        _, after = self.baseline_and_after()
        self.redo(after)
        self.experiment(metric='rework sightings')
        found = self.judged()
        self.assertEqual(found[:2], ('revert', 'rework sightings got worse' + RULE))
        self.assertEqual(self.line(found), '- rework sightings (primary): 0 (n=6) before, 1 (n=5) since, from 0; '
                                           '1% of random splits change this much → real change')
        self.redo(after[:1])
        found = self.judged()
        self.assertEqual(found.result, 'inconclusive')
        self.assertEqual(self.line(found), '- rework sightings (primary): 0 (n=6) before, 0.2 (n=5) since, from 0; '
                                           '46% of random splits change this much → within noise')

    def test_interrupts_are_read_as_a_mean_and_a_mean_below_1_has_two_decimals(self):
        before, after = self.baseline_and_after(before_n=20, after_n=20)
        after[0]['friction']['interrupts'] = 1
        write_metrics_rows(self.home, before + after)
        self.experiment(metric='interrupts')
        self.assertIn('- interrupts (primary): 0 (n=20) before, 0.05 (n=20) since, from 0; ', self.line(self.judged()))

    def test_zero_before_and_since_shows_no_change(self):
        self.baseline_and_after()
        self.experiment(metric='rework sightings')
        found = self.judged()
        self.assertEqual(self.line(found), '- rework sightings (primary): 0 (n=6) before, 0 (n=5) since; '
                                           '100% of random splits change this much → within noise')
        self.assertEqual(self.line(found, 1, 'guard'), '- interrupts (guard): 0 (n=6) before, 0 (n=5) since; '
                                                       '100% of random splits change this much → within noise')
        self.assertEqual(found.result, 'inconclusive')

    def test_sightings_from_no_session_of_the_window_count_in_the_rate_and_are_left_out_of_the_test(self):
        _, after = self.baseline_and_after()
        self.redo(after + [{'session_id': 'never-measured'}] * 2)
        self.experiment(metric='rework sightings')
        line = self.line(self.judged())
        self.assertIn('0 (n=6) before, 1.4 (n=5) since, from 0; 1% of random splits change this much → real change',
                      line)
        self.assertIn('sightings left out of the test: 2', line)


class HostPartitionAndUnobservedVerdictTest(VerdictCase):
    """AC-10, D-1, D-2: verdict filters metrics.jsonl to one target host, never pools across hosts,
    and treats None capability fields as unobserved (unknown) instead of 0."""

    def test_verdict_filters_to_target_host_and_never_pools_across_hosts(self):
        before_days = [f'2026-09-{10 + n:02d}' for n in range(6)]
        after_days = [f'2026-09-{22 + n:02d}' for n in range(5)]
        claude_before = [metrics_row(f'b{n}', day, wall_min=30.0, active_min=val, skills=['implement'],
                                     **({'host': 'claude'} if n >= 3 else {}))
                         for n, (day, val) in enumerate(zip(before_days, spread(20.0, 6)))]
        claude_after = [metrics_row(f'a{n}', day, host='claude', wall_min=20.0, active_min=val, skills=['implement'])
                        for n, (day, val) in enumerate(zip(after_days, spread(10.0, 5)))]
        ag_before = [metrics_row(f'b{n}', day, host='antigravity', wall_min=20.0, active_min=val, skills=['implement'])
                     for n, (day, val) in enumerate(zip(before_days, spread(10.0, 6)))]
        ag_after = [metrics_row(f'a{n}', day, host='antigravity', wall_min=40.0, active_min=val, skills=['implement'])
                    for n, (day, val) in enumerate(zip(after_days, spread(30.0, 5)))]
        write_metrics_rows(self.home, claude_before + claude_after + ag_before + ag_after)
        self.backlog_started('2026-08-01')
        self.experiment()

        claude_ctx = self.ctx(host='claude')
        [anomaly] = [a for a in claude_ctx.anomalies if a.signature == 'slow-check']
        claude_verdict = verdict.verdict(claude_ctx, anomaly)
        self.assertEqual(claude_verdict.result, 'keep')
        self.assertEqual((claude_verdict.readings[0].before.n, claude_verdict.readings[0].after.n), (6, 5))

        ag_ctx = self.ctx(host='antigravity')
        [anomaly] = [a for a in ag_ctx.anomalies if a.signature == 'slow-check']
        ag_verdict = verdict.verdict(ag_ctx, anomaly)
        self.assertEqual(ag_verdict.result, 'revert')
        self.assertEqual((ag_verdict.readings[0].before.n, ag_verdict.readings[0].after.n), (6, 5))

        code, out, err = self.cli('verify', '--host', 'antigravity', '--signature', 'slow-check')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('result: revert', out)

    def test_unobserved_none_capability_fields_make_verdict_unknown_not_zero(self):
        before_days = [f'2026-09-{10 + n:02d}' for n in range(6)]
        after_days = [f'2026-09-{22 + n:02d}' for n in range(5)]

        def ag_row(sid, day, active, denials_val=None):
            return {
                'host': 'antigravity',
                'session_id': sid,
                'first_ts': f'{day}T10:00:00.000Z',
                'last_ts': f'{day}T10:30:00.000Z',
                'wall_min': 30.0,
                'active_min': active,
                'weighted': None,
                'tokens': None,
                'tokens_by_agent': None,
                'tokens_by_skill': None,
                'skills_invoked': None,
                'slash_commands': None,
                'cost_usd': {'by_part': {'cache_write_5m': None, 'cache_write_1h': None}},
                'friction': {'interrupts': None,
                             'denials': {'total': denials_val} if denials_val is not None else None},
            }

        claude_rows = ([metrics_row(f'cb{n}', day, host='claude', wall_min=30.0, active_min=val, weighted=2000.0,
                                    interrupts=0, denials=5)
                        for n, (day, val) in enumerate(zip(before_days, spread(20.0, 6)))]
                       + [metrics_row(f'ca{n}', day, host='claude', wall_min=20.0, active_min=val, weighted=1000.0,
                                      interrupts=0, denials=0)
                          for n, (day, val) in enumerate(zip(after_days, spread(10.0, 5)))])
        ag_rows = ([ag_row(f'ab{n}', day, val, 4 if n < 3 else None)
                    for n, (day, val) in enumerate(zip(before_days, spread(20.0, 6)))]
                   + [ag_row(f'aa{n}', day, val, 1 if n < 3 else None)
                      for n, (day, val) in enumerate(zip(after_days, spread(10.0, 5)))])
        write_metrics_rows(self.home, claude_rows + ag_rows)
        self.backlog_started('2026-08-01')

        cases = (
            ('unobserved_guard_interrupts', 'active minutes', 'interrupts', 1, 0, 0),
            ('unobserved_primary_weighted', 'weighted tokens', 'rework sightings', 0, 0, 0),
            ('partial_none_denials_below_min_samples', 'denials', 'rework sightings', 0, 3, 3),
        )
        for name, metric, guard, reading_idx, exp_before_n, exp_after_n in cases:
            with self.subTest(name=name):
                self.experiment(metric=metric, guard=guard, kind='')
                ctx = self.ctx(host='antigravity')
                [anomaly] = [a for a in ctx.anomalies if a.signature == 'slow-check']
                found = verdict.verdict(ctx, anomaly)
                reading = found.readings[reading_idx]
                self.assertEqual((reading.before.n, reading.after.n), (exp_before_n, exp_after_n))
                self.assertEqual(verdict.compare(reading), 'unknown')
                self.assertEqual(found.result, 'inconclusive')
                self.assertIn(f'fewer than {constants.VERDICT_MIN_SAMPLES}', found.reason)


FIX_ROUNDS = '- fix rounds per ticket (primary): '
UNDER = 'fewer than 20 tickets or 5 units on a side'
BEFORE, AFTER = '2026-09-10', '2026-09-25'   # a day on each side of FIX


class FixRoundsPerTicketTest(VerdictCase):
    def setUp(self):
        super().setUp()
        self.before, self.after = self.baseline_and_after()   # the sessions of the guard
        self.experiment(metric='fix rounds per ticket')

    def read(self, *lines):
        """(the Verdict, its reading lines) with `lines` as the work-unit lines."""
        self.work_units(*lines)
        found = self.judged()
        return found, verdict.reading_lines(found)

    def test_a_real_change_down_keeps_and_up_reverts_with_the_two_lines_of_the_metric(self):
        cases = ((2, 1, 'keep', 'made a real change for the better and the guard held',
                  '2.0 (n=20) before, 1.0 (n=20) since, -50%', '100% before, 0% since'),
                 (1, 2, 'revert', 'got worse', '1.0 (n=20) before, 2.0 (n=20) since, +100%', '0% before, 100% since'))
        for then, since, result, words, values, shares in cases:
            with self.subTest(result):
                found, lines = self.read(*units(BEFORE, *[[then] * 4] * 5, changed=140),
                                         *units(AFTER, *[[since] * 4] * 5, changed=155))
                self.assertEqual(found[:2], (result, f'fix rounds per ticket {words}{RULE}'))
                self.assertEqual(lines[:2], [
                    f'{FIX_ROUNDS}{values}; 1% of random splits change this much → real change',
                    f'- tickets: 2+ fix rounds {shares}; median changed lines 140 before, 155 since'])
                self.assertEqual(len(lines), 3)
                self.assertTrue(lines[2].startswith('- interrupts (guard): '), lines[2])

    def test_the_mean_is_over_tickets_and_chance_alone_moves_whole_units(self):
        """Moved one by one, the sixteen tickets of the large unit would make this a real change; moved as
        one unit, every split of the ten units differs at least as much as the real one."""
        self.backlog_started('2026-09-15')   # a backlog that does not cover the baseline is no reason here
        found, lines = self.read(*units(BEFORE, [3] * 16, *[[1] * 5] * 4), *units(AFTER, *[[1] * 4] * 5))
        self.assertEqual(lines[0], f'{FIX_ROUNDS}1.9 (n=36) before, 1.0 (n=20) since, -47%; '
                                   '100% of random splits change this much → within noise')
        self.assertEqual(found[:2], ('inconclusive', f'fix rounds per ticket is within noise{RULE}'))

    def test_many_units_are_judged_on_the_seeded_random_splits_of_whole_units(self):
        """All 184,756 splits of these whole units give 17%, seed 9 gives 16%, single tickets give 10%."""
        lines = self.read(*units(BEFORE, *[[n % 4, n * 5 % 4] for n in range(10)]),
                          *units(AFTER, *[[n % 4, 0] for n in range(10)]))[1]
        self.assertEqual(lines[0], f'{FIX_ROUNDS}1.3 (n=20) before, 0.7 (n=20) since, -50%; '
                                   '16% of random splits change this much → within noise')

    def test_twenty_counted_tickets_and_five_units_are_needed_on_each_side(self):
        def full(rounds):
            return [[rounds] * 4] * 5

        def short(rounds):
            return [[rounds] * 4] * 4 + [[rounds] * 3]
        cases = (('19 tickets before', short(2), full(1), '2.0 (n=19) before, 1.0 (n=20) since'),
                 ('19 tickets since', full(2), short(1), '2.0 (n=20) before, 1.0 (n=19) since'),
                 ('4 units before', [[2] * 5] * 4, full(1), '2.0 (n=20) before, 1.0 (n=20) since'),
                 ('4 units since', full(2), [[1] * 5] * 4, '2.0 (n=20) before, 1.0 (n=20) since'),
                 ('a fifth unit without a counted ticket', [[2] * 5] * 4 + [[None]], full(1),
                  '2.0 (n=20) before, 1.0 (n=20) since'))
        for name, then, since, values in cases:
            with self.subTest(name):
                found, lines = self.read(*units(BEFORE, *then), *units(AFTER, *since))
                self.assertEqual(found.result, 'inconclusive')
                self.assertIn(UNDER, found.reason)
                self.assertEqual(lines[0], f'{FIX_ROUNDS}{values}; {UNDER}')

    def test_a_worse_guard_decides_first_under_and_over_the_limits(self):
        self.interrupted(self.before, self.after, self.after[1:4])
        data = {'under': (*units(BEFORE, [2]), *units(AFTER, [1])),
                'over': (*units(BEFORE, *[[2] * 4] * 5), *units(AFTER, *[[1] * 4] * 5))}
        for name, lines in data.items():
            with self.subTest(name):
                self.assertEqual(self.read(*lines)[0][:2],
                                 ('revert', f'the guard interrupts got worse; quality comes first{RULE}'))
        write_experiment_anomaly(self.home, 'peer-check', guard='rework sightings', kind='build',
                                 fixed_by=FIX, status='fixed')
        found = self.read(*data['under'])[0]
        self.assertEqual(found.result, 'inconclusive')
        self.assertIn('(peer-check): the rise cannot be blamed on this one', found.reason)
        self.assertTrue(found.reason.endswith(SHARED_RULE), found.reason)

    def test_the_experiment_kind_filters_the_guard_and_not_the_tickets(self):
        others = self.rows(['2026-09-23'] * 5, skills=(), prefix='u')
        self.interrupted(self.before, self.after + others, others)
        lines = [{**line, 'session': others[0]['session_id']}
                 for line in (*units(BEFORE, *[[2] * 4] * 5), *units(AFTER, *[[1] * 4] * 5))]
        for kind, result in (('build', 'keep'), ('', 'revert')):
            with self.subTest(kind=kind):
                self.experiment(metric='fix rounds per ticket', kind=kind)
                found, shown_lines = self.read(*lines)
                self.assertEqual(found.result, result)
                self.assertIn('(n=20) before, 1.0 (n=20) since', shown_lines[0])

    def test_a_ticket_is_on_a_side_by_its_merge_date_and_the_dates_of_its_units_lines(self):
        def merged(day, **changes):
            return [{**line, **changes} for line in build_lines('u', day, [1], changed=140)]

        def interview(day):
            return {'feature': 'u', 'stage': 'interview', 'session': 's1', 'date': day}
        later = merged(AFTER, ticket='02')
        cases = (('the day before the fix day', merged('2026-09-19'), 1, 0),
                 ('the first day of the baseline', merged('2026-08-23'), 1, 0),
                 ('a day before the baseline', merged('2026-08-22'), 0, 0),
                 ('the fix day', merged('2026-09-20'), 0, 0),
                 ('the day after the fix day', merged('2026-09-21'), 0, 1),
                 ('today', merged('2026-10-04'), 0, 1),
                 ('after today', merged('2026-10-05'), 0, 0),
                 ('a unit that began after the fix day', [interview('2026-09-21'), *merged(AFTER)], 0, 1),
                 ('a unit that began on the fix day', [interview('2026-09-20'), *merged(AFTER)], 0, 0),
                 ('a unit that began before it', [*merged('2026-09-19'), *later], 1, 0),
                 ('a first line with no readable date', [interview('soon'), *merged('2026-09-19'), *later], 1, 0),
                 ('an older line stored last', [*merged(AFTER), interview('2026-09-19')], 0, 0),
                 ('a later line with no readable date', [*merged(AFTER), interview('soon')], 0, 0),
                 ('a bad stored date', [interview('2026-09-21'), *merged(AFTER, date='soon')], 0, 0),
                 ('no stored date', [interview('2026-09-21'),
                                     {k: v for k, v in merged(AFTER)[0].items() if k != 'date'}], 0, 0))
        for name, lines, then, since in cases:
            with self.subTest(name):
                values = ['1.0 (n=1)' if n else '- (n=0)' for n in (then, since)]
                shares = ['0%' if n else '-' for n in (then, since)]
                medians = ['140' if n else '-' for n in (then, since)]
                self.assertEqual(self.read(*lines)[1][:2], [
                    f'{FIX_ROUNDS}{values[0]} before, {values[1]} since; {UNDER}',
                    f'- tickets: 2+ fix rounds {shares[0]} before, {shares[1]} since; '
                    f'median changed lines {medians[0]} before, {medians[1]} since'])

    def test_the_last_build_line_of_a_ticket_gives_its_date_and_counts(self):
        [old] = build_lines('numbered', '2026-08-01', [9], changed=900)
        [last] = build_lines('numbered', '2026-09-19', [1], changed=50)
        unnumbered = {key: value for key, value in last.items() if key != 'ticket'} | {'fix_rounds': 9}
        ad_hoc = [{key: value for key, value in line.items() if key != 'ticket'}
                  for day, rounds in (('2026-09-21', 9), (AFTER, 3)) for line in build_lines('light', day, [rounds])]
        self.assertEqual(self.read(old, last, unnumbered, *ad_hoc)[1][:2], [
            f'{FIX_ROUNDS}1.0 (n=1) before, 3.0 (n=1) since; {UNDER}',
            '- tickets: 2+ fix rounds 0% before, 100% since; median changed lines 50 before, - since'])

    def test_a_missing_or_bad_count_is_left_out_and_counted_over_both_sides(self):
        counted = ((2, 100), (2, 200), (2, 300), (1, -5), (1, 1.5), (1, '9'), (1, True), (0, None), (0, None),
                   (0, None))
        uncounted = (-1, 1.5, '2', True, None)
        then = [{**line, 'ticket': f't{n}', 'fix_rounds': rounds, 'changed_lines': changed}
                for n, (rounds, changed) in enumerate((*counted, *((bad, 9999) for bad in uncounted)))
                for line in build_lines('then', BEFORE, [0])]
        self.assertEqual(self.read(*then, *build_lines('since', AFTER, [0, 1, None]),
                                   *build_lines('fix-day', '2026-09-20', [None]))[1][:2], [
            f'{FIX_ROUNDS}1.0 (n=10) before, 0.5 (n=2) since; {UNDER}',
            '- tickets: 2+ fix rounds 30% before, 0% since; median changed lines 200 before, - since; '
            'left out, no fix-round count: 6'])


if __name__ == '__main__':
    unittest.main()
