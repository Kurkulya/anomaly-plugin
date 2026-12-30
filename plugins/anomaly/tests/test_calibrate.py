import contextlib
import dataclasses
import errno
import io
import json
import re
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from anomaly_loop import (addenda, calibrate_common, calibrate_plan, calibrate_verdict, cli, constants, due, files,
                          gitrepo, hosts, index, records)
from anomaly_loop.hosts.base import PackagingSpec
from tests.fixtures import (NOW, PLUGIN, GitFixture, assert_cli_error, context, metrics_row, run_cli, write_anomaly_with,
                            posix_terminal, write_build_skills_profile, write_experiment_anomaly, write_metrics_rows, write_text,
                            bulk_problems, context_of, problem_record)

TODAY = NOW.date()
FIX = '2026-09-20 · abc1234'
FIX_DAY = date(2026, 9, 20)
DEFAULT_CHECK = (TODAY + timedelta(days=constants.EXPERIMENT_CHECK_DAYS)).isoformat()
SPREAD = 0.02   # spread(): neighbouring sessions differ by this share of the centre


def spread(centre, n):
    """n session values around `centre`, SPREAD apart, so their median and mean are `centre`: real
    sessions differ, and with every value the same a median cannot tell two windows apart (most
    splits of ties give the same medians). A list is returned as it is."""
    if isinstance(centre, (list, tuple)):
        return list(centre)
    return [centre * (1 + SPREAD * (i - (n - 1) / 2)) for i in range(n)]


def build_lines(unit, day, counts, changed=None):
    """The `build` lines of the work unit `unit` as work-units.jsonl holds them, merged on `day`: one ticket per
    entry of `counts` (its fix rounds, None for a line without them), each with `changed` changed lines."""
    lines = []
    for number, rounds in enumerate(counts, 1):
        line = {'feature': unit, 'stage': 'build', 'session': 's1', 'date': day, 'ended': f'{day} 10:40',
                'ticket': f'{number:02d}', 'fix_rounds': rounds, 'changed_lines': changed}
        lines.append({key: value for key, value in line.items() if value is not None})
    return lines


def units(day, *counts, changed=None):
    """build_lines of one work unit for each entry of `counts`, all merged on `day`."""
    return [line for n, held in enumerate(counts) for line in build_lines(f'{day}-{n}', day, held, changed)]


def no_managed_settings(test):
    """run_cli runs in-process, so no managed settings file of the host may add a deny rule to the test."""
    patch = mock.patch.dict('anomaly_loop.hosts.claude.settings_scan.MANAGED_DIRS', {}, clear=True)
    patch.start()
    test.addCleanup(patch.stop)


def seed_addenda_file(home, plugin, name, signature):
    """The addenda file of the skill `name`, built with the addenda owner: a tagged line of another experiment,
    the tagged line of `signature`, then a hand-written line without a tag. Returns the file's path and the
    text it holds once the line of `signature` is gone."""
    path = addenda.addendum_path(home, name)
    stamp = addenda.stamp(Path(plugin) / 'skills' / name)
    other = addenda.append_line(path, 'Ask which repo before logging.', 'earlier-one', stamp)
    addenda.append_line(path, 'Name the file first.', signature, stamp)
    by_hand = 'Keep  it short.'
    files.write_lines(path, addenda.read_lines(path) + [by_hand])
    return path, f'{other}\n{by_hand}\n'


class CalibrateCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.home = self.root / 'home'
        self.data = self.root / 'data'
        self.plugin = self.root / 'plugin'
        self.user_config = self.root / 'user-config'
        write_build_skills_profile(self.home)

    def ctx(self, **overrides):
        return context(self.home, **overrides)

    def work_units(self, *lines):
        """Write `lines` as the home's work-units.jsonl, in place of what it held."""
        write_text(self.home / constants.WORK_UNITS_FILE, ''.join(files.dump(line) + '\n' for line in lines))

    def anomaly(self, signature):
        return records.read_anomaly(records.anomaly_path(self.home, signature))

    def batch_of(self, signature):
        """The id in the `batch:` field of the anomaly's experiment block as the file holds it, or None."""
        text = records.anomaly_path(self.home, signature).read_text(encoding='utf-8')
        found = re.search(r'^  batch: (\S+)\s*$', text, re.M)
        return found.group(1) if found else None

    def batch_members(self, batch='batch-one', signatures=('slow-check', 'other-check'), **fields):
        """Experiment anomalies (write_experiment_anomaly) that share one experiment block, each with the
        field `batch: <batch>` in it: the stored form of a batch experiment."""
        for signature in signatures:
            path = write_experiment_anomaly(self.home, signature, **fields)
            text = path.read_text(encoding='utf-8')
            write_text(path, text.replace('\n  guard: ', f'\n  batch: {batch}\n  guard: ', 1))

    def cli(self, *argv, environ=None):
        return run_cli('calibrate', *argv[:1], '--home', self.home.as_posix(), '--data', self.data.as_posix(),
                       '--user-config', self.user_config.as_posix(), '--plugin-root', self.plugin.as_posix(), *argv[1:],
                       environ=environ)

    def call(self, *argv):
        """Run the handler of `calibrate <argv>` directly, with no exit-code wrapper: a refusal is the RecordError it
        raises. Returns what the handler printed."""
        args = cli.build_parser().parse_args(['calibrate', *argv[:1], '--home', str(self.home), '--data', str(self.data),
                                              '--user-config', str(self.user_config), '--plugin-root', str(self.plugin),
                                              *argv[1:]])
        args.now, args.today = NOW, TODAY
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(args.handler(args, {}), 0)
        return out.getvalue()

    def plugin_commit(self, relative, before, after):
        """A commit in the plugin checkout (made on first use) that changes the plugin file `relative` from `before` to
        `after`; returns its id."""
        if not hasattr(self, 'repo'):
            self.repo = self.checkout()
        path = f'plugins/anomaly/{relative}'
        self.repo.write(path, before)
        self.repo.commit([path], 'chore: base', FIX_DAY)
        self.repo.write(path, after)
        return self.repo.commit([path], 'feat: change', FIX_DAY)

    def checkout(self):
        """Move the plugin into a git checkout at plugins/anomaly; returns the checkout."""
        checkout = GitFixture(self.root / 'checkout')
        self.plugin = checkout.root / 'plugins' / 'anomaly'
        write_text(self.plugin / '.claude-plugin' / 'plugin.json', '{"name": "anomaly"}')
        write_text(self.plugin / 'skills' / 'calibrate' / 'SKILL.md', '# calibrate\n')
        return checkout

    def lay_out_plugin(self):
        """The plugin folder as an installed copy: no git checkout, so a fix goes to an addenda file in home.
        Three skills and two agents, `measure` (which takes no addenda), and code and docs outside any of them."""
        write_text(self.plugin / '.claude-plugin' / 'plugin.json', '{"name": "anomaly"}')
        for name, steps in (('observe', 'references/steps.md'), ('research', 'references/notes.md'),
                            ('review', 'references/modes.md'), ('measure', 'references/numbers.md')):
            write_text(self.plugin / 'skills' / name / 'SKILL.md', f'# {name}\n')
            write_text(self.plugin / 'skills' / name / steps, f'{name} steps\n')
        for name in ('facts', 'digest'):
            write_text(self.plugin / 'agents' / f'{name}.md', f'You are the {name} agent.\n')
        write_text(self.plugin / 'anomaly_loop' / 'calibrate.py', '# code\n')
        write_text(self.plugin / 'docs' / 'notes.md', '# notes\n')
        write_text(self.root / 'x' / 'SKILL.md', '# x\n')   # the skill folder that `skills/../../x` reaches from the plugin
        return self.plugin

    def rows(self, days, active=10.0, weighted=1000.0, skills=('implement',), prefix='s'):
        """A row per day in `days`; `active` and `weighted` are one value for every row, or a list of
        one value per row."""
        def each(value):
            return value if isinstance(value, (list, tuple)) else [value] * len(days)
        return [metrics_row(f'{prefix}{day}-{n}', day, active_min=minutes, weighted=tokens, skills=list(skills))
                for n, (day, minutes, tokens) in enumerate(zip(days, each(active), each(weighted)))]

    def baseline_and_after(self, before_active=20.0, after_active=10.0, before_weighted=1000.0,
                           after_weighted=1000.0, before_n=6, after_n=5):
        """before_n sessions in the baseline and after_n since the fix (several a day when there are
        many). A number is spread (spread()) so its window's median and mean are that number; a list
        gives one value per session as it is."""
        before = self.rows([f'2026-09-{10 + n % 10:02d}' for n in range(before_n)],
                           active=spread(before_active, before_n), weighted=spread(before_weighted, before_n),
                           prefix='b')
        after = self.rows([f'2026-09-{22 + n % 8:02d}' for n in range(after_n)],
                          active=spread(after_active, after_n), weighted=spread(after_weighted, after_n), prefix='a')
        write_metrics_rows(self.home, before + after)
        self.backlog_started('2026-08-01')
        return before, after

    def backlog_started(self, day):
        """A win seen on `day`: the backlog's first sighting, so sighting windows after it are known."""
        write_anomaly_with(self.home, 'backlog-start', kind='win', proposed_fix='', category='automated-checks',
                           sightings=[f'{day} · demo · seed · the backlog began'])

    def alarm_rise(self):
        """A rework sightings line of the build sessions that fires on the fixture day (alarm.read_alarms): 1 sighting
        in 10 sessions before the last 7 days, 4 in 6 sessions in them."""
        seen, rows = [records.sighting_line('2026-08-30', 'demo', 'older', 'it happened')], []
        for side, count, sightings, start in (('b', 10, 1, date(2026, 9, 1)), ('a', 6, 4, date(2026, 9, 28))):
            for number in range(count):
                day = start + timedelta(days=number)
                rows.append(metrics_row(f'{side}{number}', day, skills=['implement']))
                if number < sightings:
                    seen.append(records.sighting_line(day.isoformat(), 'demo', f'{side}{number}', 'it happened again'))
        write_metrics_rows(self.home, rows)
        write_anomaly_with(self.home, 'rework-seen', category='rework', sightings=seen)

    def landed(self, signature, fix_day='2026-10-01', **fields):
        """An experiment of the build kind guarded by rework sightings whose fix landed on `fix_day`, due since 1 October
        (alarm.candidates: a fix day in the last 14 days)."""
        values = dict(metric='active minutes', guard='rework sightings', kind='build', fixed_by=f'{fix_day} · abc1234',
                      check_by='2026-10-01', status='fixed')
        values.update(fields)
        return write_experiment_anomaly(self.home, signature, **values)


# ---------- verify and decide ----------

class VerifyCommandTest(CalibrateCase):
    def experiment(self, **fields):
        values = dict(metric='active minutes', guard='interrupts', kind='build', fixed_by=FIX,
                      check_by='2026-10-01', status='fixed')
        values.update(fields)
        write_experiment_anomaly(self.home, 'slow-check', **values)

    def test_keep_is_written_and_the_numbers_are_shown(self):
        self.baseline_and_after(before_active=20, after_active=10)
        self.experiment()
        code, out, err = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('- active minutes (primary): 20 (n=6) before, 10 (n=5) since, -50%; 4% of random splits '
                      'change this much → real change', out)
        self.assertIn('- sightings since the fix: 0', out)
        self.assertIn('result: keep (active minutes made a real change for the better and the guard held; '
                      'permutation test, ADR-0009)', out)
        anomaly = self.anomaly('slow-check')
        self.assertEqual((anomaly.experiment.result, anomaly.status), ('keep', 'fixed'))
        self.assertIn('slow-check', (self.home / 'INDEX.md').read_text(encoding='utf-8'))

    def test_a_batch_is_judged_once_from_any_member_and_the_same_result_is_written_into_every_member(self):
        self.baseline_and_after(before_active=20, after_active=10)
        self.batch_members(metric='active minutes', guard='rework sightings', kind='build', fixed_by=FIX,
                           check_by='2026-10-01', status='fixed')
        code, out, err = self.cli('verify', '--signature', 'other-check')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(len(re.findall(r'^verify: ', out, re.M)), 1)
        self.assertEqual(len(re.findall(r'^result: keep', out, re.M)), 1)
        first, second = self.anomaly('slow-check'), self.anomaly('other-check')
        self.assertEqual((first.experiment.result, first.status), ('keep', 'fixed'))
        self.assertTrue(first.experiment.reason)
        self.assertEqual(first.experiment, second.experiment)
        self.assertEqual(first.status, second.status)

    def test_a_member_closed_after_the_fix_is_judged_alone_and_the_batch_without_it(self):
        self.baseline_and_after(before_active=20, after_active=10)
        shared = dict(metric='active minutes', guard='rework sightings', kind='build', fixed_by=FIX,
                      check_by='2026-10-01')
        self.batch_members(signatures=('batch-a', 'batch-c'), status='fixed', **shared)
        self.batch_members(signatures=('batch-b',), status='reopened',
                           sightings=['2026-09-25 · demo · a0 · back after the fix'], **shared)
        self.call('close', '--signature', 'batch-b')
        out = self.call('verify', '--signature', 'batch-a')
        self.assertIn('verify: batch-a, batch-c (', out)
        self.assertEqual([self.anomaly(s).experiment.result for s in ('batch-a', 'batch-b', 'batch-c')],
                         ['keep', '', 'keep'])
        out = self.call('verify', '--signature', 'batch-b')
        self.assertIn('verify: batch-b (', out)
        self.assertEqual([self.anomaly(s).experiment.result for s in ('batch-a', 'batch-c')], ['keep', 'keep'])
        self.assertTrue(self.anomaly('batch-b').experiment.result)

    def test_an_inconclusive_batch_moves_the_check_date_of_every_member(self):
        self.baseline_and_after(before_active=20, after_active=19)
        self.batch_members(metric='active minutes', guard='rework sightings', kind='build', fixed_by=FIX,
                           check_by='2026-10-01', status='fixed')
        code, out, err = self.cli('verify', '--signature', 'other-check')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('result: inconclusive', out)
        for signature in ('slow-check', 'other-check'):
            experiment = self.anomaly(signature).experiment
            self.assertEqual((experiment.result, experiment.check_by), ('inconclusive', DEFAULT_CHECK), signature)

    def test_decide_on_one_member_of_a_batch_writes_the_result_into_every_member(self):
        self.batch_members(metric='minutes per build', guard='rework sightings', kind='build', fixed_by=FIX,
                           check_by='2026-10-01', status='fixed')
        code, _, err = self.cli('decide', '--signature', 'other-check', '--result', 'revert')
        self.assertEqual((code, err), (0, ''))
        for signature in ('slow-check', 'other-check'):
            anomaly = self.anomaly(signature)
            self.assertEqual((anomaly.experiment.result, anomaly.experiment.reason, anomaly.status),
                             ('revert', 'decided by the user', 'reopened'), signature)

    def test_a_switch_over_compares_the_new_skills_sessions_with_the_old_skills_not_before_with_after(self):
        write_build_skills_profile(self.home, 'implement, demo:build')
        old_before = self.rows([f'2026-09-{10 + n}' for n in range(6)], active=spread(20, 6), prefix='b')
        old_beside = self.rows([f'2026-09-{22 + n}' for n in range(5)], active=spread(20, 5), prefix='o')
        new = self.rows([f'2026-09-{22 + n % 8}' for n in range(20)], active=spread(10, 20), skills=('demo:build',),
                        prefix='n')
        dogfood = self.rows(['2026-09-15'], active=10, skills=('demo:build',), prefix='d')
        fall_back = self.rows(['2026-09-23'], active=90, skills=('demo:build', 'implement'), prefix='f')
        write_metrics_rows(self.home, old_before + old_beside + new + dogfood + fall_back)
        self.backlog_started('2026-08-01')
        write_anomaly_with(self.home, 'redo', category='rework', occurrences=3,
                           sightings=[f'2026-09-23 · demo · {new[0]["session_id"]} · redone',
                                      '2026-09-24 · demo · never-measured · no side can be known',
                                      '2026-09-20 · demo · on-the-fix-day · in neither side'])
        self.experiment(skill='demo:build', guard='rework sightings')
        code, out, err = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('verify: slow-check (20 demo:build sessions since the fix)', out)
        self.assertIn('- active minutes (primary): 20 (n=11) before, 10 (n=20) since, -50%;', out)
        self.assertIn('- rework sightings (guard, watched by the quality alarm): 0 (n=11) before, 0.05 (n=20) since',
                      out)
        self.assertIn('- fall-backs: 1', out)
        self.assertIn('result: keep', out)

    def test_unproven_is_written_like_keep_and_the_experiment_is_not_due_again(self):
        self.baseline_and_after()
        self.experiment(metric='sightings since the fix')
        code, out, err = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('- sightings since the fix (primary): 0 (n=6) before, 0 (n=5) since; sightings since the fix: 0',
                      out)
        self.assertEqual(out.count('sightings since the fix: 0'), 1)
        self.assertIn('result: unproven (no recurrence in build sessions since the fix; rare-event rule, ADR-0009)',
                      out)
        self.assertIn('written: result unproven', out)
        self.assertNotIn('reopened', out)
        anomaly = self.anomaly('slow-check')
        self.assertEqual((anomaly.experiment.result, anomaly.status, anomaly.experiment.check_by),
                         ('unproven', 'fixed', '2026-10-01'))
        self.assertIsNone(due.experiment_due(self.ctx(), anomaly))

    def test_decide_still_accepts_only_keep_or_revert(self):
        self.experiment()
        code, _, err = self.cli('decide', '--signature', 'slow-check', '--result', 'unproven')
        self.assertEqual(code, 2)
        self.assertIn('keep', err)
        self.assertEqual(self.anomaly('slow-check').experiment.result, '')

    def test_a_reopen_by_a_sighting_on_the_fix_day_is_named(self):
        self.baseline_and_after(before_active=20, after_active=10)
        self.experiment(status='reopened', sightings=['2026-09-20 · demo · x0 · the check was slow again'])
        code, out, err = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('- sightings on the fix day (2026-09-20): 1; in neither window, so the verdict does not '
                      'count them; one of them reopened the anomaly', out)
        self.assertIn('result: keep', out)

    def test_a_later_sighting_from_another_kind_is_what_reopened_the_anomaly_not_the_fix_day_one(self):
        self.baseline_and_after(before_active=20, after_active=10)
        write_metrics_rows(self.home, list(self.ctx().metrics_rows) + [metrics_row('u1', '2026-09-25')])
        self.experiment(status='reopened', sightings=['2026-09-20 · demo · x0 · on the fix day',
                                                       '2026-09-25 · demo · u1 · back, from another kind'])
        _, out, _ = self.cli('verify', '--signature', 'slow-check')
        self.assertIn('- sightings on the fix day (2026-09-20): 1; in neither window, so the verdict does not '
                      'count them', out)
        self.assertNotIn('reopened the anomaly', out)

    def test_no_fix_day_line_without_a_sighting_on_that_day(self):
        self.baseline_and_after(before_active=20, after_active=10)
        self.experiment(status='reopened', sightings=['2026-09-25 · demo · x0 · back after the fix'])
        _, out, _ = self.cli('verify', '--signature', 'slow-check')
        self.assertNotIn('fix day', out)

    def test_revert_reopens_the_anomaly(self):
        self.baseline_and_after(before_active=10, after_active=20)
        self.experiment()
        code, out, _ = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual(code, 0)
        self.assertIn('result: revert', out)
        anomaly = self.anomaly('slow-check')
        self.assertEqual((anomaly.experiment.result, anomaly.status), ('revert', 'reopened'))
        self.assertEqual(anomaly.experiment.reason, 'active minutes got worse; permutation test, ADR-0009')

    def test_inconclusive_moves_the_check_date_once_then_the_user_decides(self):
        self.baseline_and_after(before_active=20, after_active=19)
        self.experiment()
        code, out, _ = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual(code, 0)
        self.assertIn('result: inconclusive', out)
        anomaly = self.anomaly('slow-check')
        self.assertEqual((anomaly.experiment.result, anomaly.experiment.check_by), ('inconclusive', DEFAULT_CHECK))
        self.experiment(result='inconclusive', check_by='2026-10-03')
        code, out, _ = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual(code, 0)
        self.assertIn('still inconclusive', out)
        self.assertEqual(self.anomaly('slow-check').experiment.check_by, '2026-10-03')
        code, out, _ = self.cli('decide', '--signature', 'slow-check', '--result', 'revert')
        self.assertEqual(code, 0)
        anomaly = self.anomaly('slow-check')
        self.assertEqual((anomaly.experiment.result, anomaly.status), ('revert', 'reopened'))

    def test_a_second_check_that_now_has_an_answer_writes_it(self):
        self.baseline_and_after(before_active=20, after_active=10)
        self.experiment(result='inconclusive', check_by='2026-10-03')
        self.cli('verify', '--signature', 'slow-check')
        self.assertEqual(self.anomaly('slow-check').experiment.result, 'keep')

    def test_an_experiment_that_is_not_due_is_refused(self):
        self.experiment(check_by='2026-10-30')
        code, out, err = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual(code, 2)
        self.assertIn('not due', err)

    def test_decide_is_refused_while_the_numbers_can_still_answer(self):
        self.experiment()
        code, _, err = self.cli('decide', '--signature', 'slow-check', '--result', 'keep')
        self.assertEqual(code, 2)
        self.assertIn('verify', err)

    def test_decide_is_allowed_for_a_due_experiment_whose_metric_cannot_be_measured(self):
        self.experiment(metric='minutes per build')
        code, _, err = self.cli('decide', '--signature', 'slow-check', '--result', 'keep')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.anomaly('slow-check').experiment.result, 'keep')

    def test_decide_on_an_alarm_reverts_every_batch_member_whatever_its_result_and_removes_the_addenda_line(self):
        self.plugin = self.lay_out_plugin()
        self.alarm_rise()
        path, rest = seed_addenda_file(self.home, self.plugin, 'observe', 'slow-check')
        addenda.append_line(path, 'Say which batch.', 'other-check', addenda.stamp(self.plugin / 'skills' / 'observe'))
        self.batch_members(target='anomaly:observe', metric='active minutes', guard='rework sightings', kind='build',
                           fixed_by='2026-10-01 · addenda/observe.md', check_by='2026-10-01', status='fixed',
                           result='keep', reason='the numbers improved')
        code, out, err = self.cli('decide', '--signature', 'other-check', '--alarm', 'rework', '--result', 'revert')
        self.assertEqual((code, err), (0, ''))
        self.assertRegex(out, r'(?m)^decided: (slow-check, other-check|other-check, slow-check) result revert on the '
                              r'rework sightings alarm \(build\); reopened$')
        for signature in ('slow-check', 'other-check'):
            anomaly = self.anomaly(signature)
            self.assertEqual((anomaly.experiment.result, anomaly.status, anomaly.experiment.reason),
                             ('revert', 'reopened', 'reverted by the user on the rework sightings alarm (build); '
                                                    'it was keep; ADR-0054'), signature)
        self.assertEqual(path.read_bytes(), rest.encode('utf-8'))

    def test_decide_on_an_alarm_keeps_the_old_result_in_the_reason_and_takes_either_name_of_the_guard(self):
        self.alarm_rise()
        for old, said in (('keep', 'keep'), ('unproven', 'unproven'), ('', 'pending')):
            for alarm in ('rework', 'rework sightings'):
                with self.subTest(old=old, alarm=alarm):
                    self.landed('slow-check', result=old, reason='an earlier reason' if old else '')
                    code, out, err = self.cli('decide', '--signature', 'slow-check', '--alarm', alarm,
                                              '--result', 'revert')
                    self.assertEqual((code, err), (0, ''))
                    self.assertIn('decided: slow-check result revert on the rework sightings alarm (build); reopened',
                                  out)
                    experiment = self.anomaly('slow-check').experiment
                    self.assertEqual((experiment.result, experiment.reason),
                                     ('revert', f'reverted by the user on the rework sightings alarm (build); '
                                                f'it was {said}; ADR-0054'))

    def test_decide_on_an_alarm_takes_a_kindless_experiment_and_one_the_line_folds_into_the_count(self):
        self.alarm_rise()
        for signature, day in (('fix-a', '09-25'), ('fix-b', '09-26'), ('fix-c', '09-27'), ('fix-d', '09-28'),
                               ('fix-e', '09-29')):
            self.landed(signature, f'2026-{day}')
        self.landed('any-kind', kind='')
        for signature in ('fix-e', 'any-kind'):   # fix-e is past the 3 names the line prints
            with self.subTest(signature):
                code, out, err = self.cli('decide', '--signature', signature, '--alarm', 'rework', '--result', 'revert')
                self.assertEqual((code, err), (0, ''))
                self.assertIn(f'decided: {signature} result revert on the rework sightings alarm (build); reopened', out)
                self.assertEqual(self.anomaly(signature).experiment.result, 'revert')

    def test_decide_on_an_alarm_is_refused_with_one_line_unless_a_firing_line_names_the_experiment(self):
        self.alarm_rise()
        self.landed('slow-check', result='keep', reason='the numbers improved')
        self.landed('config-fix', kind='config')
        self.landed('old-fix', '2026-09-10')   # fixed before the last 14 days: no line names it
        self.landed('any-kind', kind='')
        files = lambda: {p: p.read_bytes() for p in sorted(self.home.rglob('*')) if p.is_file()}
        before = files()
        for name, argv in (
                ('keep result', ('slow-check', 'rework', 'keep')),
                ('unknown category', ('slow-check', 'speed', 'revert')),
                ('alarm that is quiet', ('slow-check', 'late-catch', 'revert')),
                ('alarm that does not fire for the kind', ('config-fix', 'rework', 'revert')),
                ('kind-less experiment, no tested kind fires', ('any-kind', 'late-catch', 'revert')),
                ('experiment the line does not name', ('old-fix', 'rework', 'revert'))):
            with self.subTest(name):
                signature, alarm, result = argv
                code, out, err = self.cli('decide', '--signature', signature, '--alarm', alarm, '--result', result)
                self.assertEqual((code, out), (2, ''))
                self.assertEqual(len(err.strip().splitlines()), 1, err)
                self.assertEqual(files(), before)
        code, _, err = self.cli('decide', '--signature', 'slow-check', '--alarm', 'rework', '--result', 'revert')
        self.assertEqual((code, err), (0, ''))   # what the refusals have in common is not the command itself

    def test_decide_without_an_alarm_is_refused_for_a_result_that_is_not_due(self):
        for result, status in (('keep', 'fixed'), ('unproven', 'fixed'), ('revert', 'reopened')):
            with self.subTest(result):
                self.experiment(metric='minutes per build', result=result, status=status, reason='an earlier reason')
                code, _, err = self.cli('decide', '--signature', 'slow-check', '--result', 'keep')
                self.assertEqual(code, 2)
                self.assertIn('not due', err)
                self.assertEqual(self.anomaly('slow-check').experiment.result, result)

    def shared_guard_rise(self):
        """Three interrupts since the fix, and a peer experiment fixed on the same day (ADR-0053)."""
        before, after = self.baseline_and_after()
        for row in after[1:4]:
            row['friction']['interrupts'] = 1
        write_metrics_rows(self.home, before + after)
        write_experiment_anomaly(self.home, 'peer-check', metric='sightings since the fix', guard='rework sightings',
                                 kind='build', fixed_by=FIX, check_by='2026-10-11', status='fixed')

    def test_a_shared_guard_rise_goes_to_the_user_at_once(self):
        self.shared_guard_rise()
        self.experiment(metric='sightings since the fix')
        code, out, err = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('written: result inconclusive; the user decides '
                      '(`calibrate decide --signature slow-check --result keep|revert`)', out)
        anomaly = self.anomaly('slow-check')
        self.assertEqual((anomaly.experiment.result, anomaly.experiment.check_by, anomaly.status),
                         ('inconclusive', TODAY.isoformat(), 'fixed'))
        code, _, err = self.cli('decide', '--signature', 'slow-check', '--result', 'keep')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.anomaly('slow-check').experiment.result, 'keep')

    def test_a_shared_guard_rise_verified_again_says_it_is_still_shared_not_that_the_date_moved(self):
        self.shared_guard_rise()
        self.experiment(metric='sightings since the fix')
        self.cli('verify', '--signature', 'slow-check')
        code, out, err = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('still inconclusive: the guard rise is still shared; the user decides '
                      '(`calibrate decide --signature slow-check --result keep|revert`)', out)
        self.assertNotIn('moved check date', out)

    def test_verify_again_judges_a_verify_revert_under_the_shared_guard_rule_and_restores_fixed(self):
        self.shared_guard_rise()
        self.experiment(metric='sightings since the fix', result='revert', status='reopened',
                        reason='the guard interrupts got worse; quality comes first; rare-event rule, ADR-0009')
        code, out, err = self.cli('verify', '--signature', 'slow-check', '--again')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('result: inconclusive (the guard interrupts got worse, but 1 other experiment', out)
        anomaly = self.anomaly('slow-check')
        self.assertEqual((anomaly.experiment.result, anomaly.status), ('inconclusive', 'fixed'))

    def test_verify_again_judges_a_revert_or_a_shared_inconclusive_of_a_watched_guard_again_and_restores_fixed(self):
        _, after = self.baseline_and_after()
        write_anomaly_with(self.home, 'redo', category='rework', occurrences=3,
                           sightings=[f'2026-09-23 · demo · {row["session_id"]} · redone' for row in after[1:4]])
        write_experiment_anomaly(self.home, 'peer-check', metric='sightings since the fix', guard='rework sightings',
                                 kind='build', fixed_by=FIX, check_by='2026-10-11', status='fixed')
        for name, fields in (
                ('revert', dict(result='revert', status='reopened',
                                reason='the guard rework sightings got worse; quality comes first; '
                                       'rare-event rule, ADR-0009')),
                ('shared inconclusive', dict(result='inconclusive', status='fixed',
                                             reason='the guard rework sightings got worse, but 1 other experiment '
                                                    'landed in the same window (peer-check): the rise cannot be '
                                                    'blamed on this one; the user decides; '
                                                    'shared-guard rule, ADR-0053'))):
            with self.subTest(name):
                self.experiment(metric='sightings since the fix', guard='rework sightings', **fields)
                code, out, err = self.cli('verify', '--signature', 'slow-check', '--again')
                self.assertEqual((code, err), (0, ''))
                self.assertIn('result: unproven (no recurrence in build sessions since the fix; the guard rework '
                              'sightings is watched by the quality alarm, ADR-0054; rare-event rule, ADR-0009)', out)
                anomaly = self.anomaly('slow-check')
                self.assertEqual((anomaly.experiment.result, anomaly.status), ('unproven', 'fixed'))

    def test_verify_again_keeps_reopened_when_the_anomaly_was_seen_after_the_fix(self):
        self.baseline_and_after(before_active=20, after_active=10)
        self.experiment(result='revert', status='reopened', reason='active minutes got worse; permutation test, ADR-0009',
                        sightings=['2026-09-25 · demo · a2026-09-22-0 · back'])
        code, _, err = self.cli('verify', '--signature', 'slow-check', '--again')
        self.assertEqual((code, err), (0, ''))
        anomaly = self.anomaly('slow-check')
        self.assertEqual((anomaly.experiment.result, anomaly.status), ('keep', 'reopened'))

    def test_verify_again_is_refused_for_a_result_verify_did_not_write_or_a_fix_in_an_addenda_file(self):
        rule = '; rare-event rule, ADR-0009'
        for name, fields, words in (
                ('decided by the user', dict(result='keep', reason='decided by the user'), 'verify did not write'),
                ('reverted on the alarm', dict(result='revert', status='reopened',
                                               reason='reverted by the user on the rework sightings alarm (build); '
                                                      'it was keep; ADR-0054'), 'verify did not write'),
                ('no result', dict(result=''), 'verify did not write'),
                ('addenda fix', dict(result='revert', reason='the guard interrupts got worse' + rule,
                                     fixed_by='2026-09-20 · addenda/observe.md'), 'addenda/observe.md')):
            with self.subTest(name):
                self.experiment(metric='sightings since the fix', **fields)
                code, _, err = self.cli('verify', '--signature', 'slow-check', '--again')
                self.assertEqual(code, 2)
                self.assertIn(words, err)


# ---------- declare and fix ----------

class DeclareCommandTest(CalibrateCase):
    def setUp(self):
        super().setUp()
        write_anomaly_with(self.home, 'slow-check', category='automated-checks', impact=2, occurrences=2,
                           target='scripts/check.sh', scope='repo:demo')

    def declare(self, *extra, signature='slow-check'):
        base = ['declare', '--signature', signature]
        if '--expect' not in extra:
            base += ['--expect', 'the check takes half the time']
        if '--metric' not in extra:
            base += ['--metric', 'active minutes']
        if '--guard' not in extra:
            base += ['--guard', 'rework sightings']
        return self.cli(*base, *extra)

    def test_the_experiment_is_written_before_the_change_dated_today_and_without_a_check_date(self):
        code, out, err = self.declare('--kind', 'build')
        self.assertEqual((code, err), (0, ''))
        anomaly = self.anomaly('slow-check')
        self.assertEqual(anomaly.experiment, records.Experiment(
            expect='the check takes half the time', metric='active minutes', guard='rework sightings',
            kind='build', declared_on=TODAY.isoformat(), check_by='', result=''))
        self.assertEqual((anomaly.fixed_by, anomaly.status), ('', 'open'))
        self.assertIn('declared: slow-check', out)
        self.assertIn('calibrate fix', out)

    def test_a_watched_guard_is_named_after_the_declared_line_and_the_interrupts_guard_is_not(self):
        for guard in ('rework sightings', 'late-catch sightings'):
            with self.subTest(guard):
                _, out, _ = self.declare('--guard', guard)
                lines = out.splitlines()
                said = (f'guard: {guard} is watched by the quality alarm of the digest, not judged per experiment '
                        '(ADR-0054)')
                self.assertIn(said, lines)
                self.assertGreater(lines.index(said), next(n for n, line in enumerate(lines)
                                                           if line.startswith('declared:')))
                write_anomaly_with(self.home, 'slow-check', category='automated-checks', impact=2, occurrences=2,
                                   target='scripts/check.sh', scope='repo:demo')   # a fresh anomaly for the next guard
        _, out, _ = self.declare('--guard', 'interrupts')
        self.assertNotIn('watched by the quality alarm', out)

    def test_the_plan_and_loop_kinds_are_accepted_and_written_to_the_experiment(self):
        for kind in ('plan', 'loop'):
            with self.subTest(kind=kind):
                code, _, err = self.declare('--kind', kind)
                self.assertEqual((code, err), (0, ''))
                self.assertEqual(self.anomaly('slow-check').experiment.kind, kind)
                write_anomaly_with(self.home, 'slow-check', category='automated-checks', impact=2, occurrences=2,
                                   target='scripts/check.sh', scope='repo:demo')   # a fresh anomaly for the next kind

    def test_several_signatures_write_the_same_experiment_with_one_batch_id_into_each_anomaly(self):
        write_anomaly_with(self.home, 'noisy-check', category='automated-checks', impact=2, occurrences=2,
                           target='scripts/check.sh', scope='repo:demo')
        code, out, err = self.declare('--signature', 'noisy-check', '--kind', 'build')
        self.assertEqual((code, err), (0, ''))
        first, second = self.anomaly('slow-check'), self.anomaly('noisy-check')
        self.assertIsNotNone(first.experiment)
        self.assertEqual(first.experiment.expect, 'the check takes half the time')
        self.assertEqual(first.experiment, second.experiment)
        self.assertTrue(self.batch_of('slow-check'))
        self.assertEqual(self.batch_of('slow-check'), self.batch_of('noisy-check'))
        self.assertEqual([(a.fixed_by, a.status) for a in (first, second)], [('', 'open')] * 2)

    def files(self, *signatures):
        return [records.anomaly_path(self.home, signature).read_bytes() for signature in signatures]

    def test_a_later_member_that_cannot_take_an_experiment_refuses_the_batch_and_writes_nothing(self):
        write_anomaly_with(self.home, 'done-one', status='wontfix')
        before = self.files('slow-check', 'done-one')
        assert_cli_error(self, self.declare('--signature', 'done-one'), 'done-one', 'wontfix')
        self.assertEqual(self.files('slow-check', 'done-one'), before)

    def test_declaring_one_member_of_a_declared_batch_alone_is_refused_and_names_the_others(self):
        self.batch_members(signatures=('batch-a', 'batch-b'), metric='active minutes', guard='rework sightings',
                           fixed_by='', check_by='', declared_on='2026-10-01')
        before = self.files('batch-a', 'batch-b')
        assert_cli_error(self, self.declare(signature='batch-a'), 'batch-b')
        self.assertEqual(self.files('batch-a', 'batch-b'), before)

    def test_a_later_member_with_a_draft_that_differs_from_the_first_refuses_the_batch_and_writes_nothing(self):
        write_experiment_anomaly(self.home, 'draft-one', metric='active minutes', guard='rework sightings',
                                 fixed_by='', check_by='')
        write_experiment_anomaly(self.home, 'draft-two', metric='interrupts', guard='rework sightings',
                                 fixed_by='', check_by='')
        before = self.files('draft-one', 'draft-two')
        assert_cli_error(self, self.cli('declare', '--signature', 'draft-one', '--signature', 'draft-two'),
                         'draft-two')
        self.assertEqual(self.files('draft-one', 'draft-two'), before)

    def test_a_later_members_draft_is_no_conflict_when_the_options_give_every_value_it_differs_in(self):
        write_experiment_anomaly(self.home, 'draft-two', metric='interrupts', guard='rework sightings',
                                 fixed_by='', check_by='')
        code, _, err = self.declare('--signature', 'draft-two')   # slow-check, first, has no draft
        self.assertEqual((code, err), (0, ''))
        first, second = self.anomaly('slow-check'), self.anomaly('draft-two')
        self.assertEqual(first.experiment, second.experiment)
        self.assertEqual(second.experiment.metric, 'active minutes')

    def test_a_switch_over_records_the_new_skill(self):
        write_build_skills_profile(self.home, 'implement, demo:build')
        code, out, err = self.declare('--kind', 'build', '--skill', 'demo:build')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.anomaly('slow-check').experiment.skill, 'demo:build')
        self.assertIn('  skill: demo:build\n',
                      records.anomaly_path(self.home, 'slow-check').read_text(encoding='utf-8'))
        self.assertIn('skill demo:build', out)

    def test_weighted_tokens_without_security_is_per_session_so_declare_gives_no_backlog_warning(self):
        code, out, err = self.declare('--metric', 'weighted tokens without security', '--guard', 'interrupts')
        self.assertEqual((code, err), (0, ''))
        self.assertNotIn('backlog', out)

    def test_model_weighted_tokens_per_dispatch_of_an_agent_is_declared_and_per_session(self):
        metric = 'model-weighted tokens per dispatch anomaly:facts'
        code, out, err = self.declare('--metric', metric, '--guard', 'interrupts')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.anomaly('slow-check').experiment.metric, metric)
        self.assertNotIn('backlog', out)

    def test_fix_rounds_per_ticket_is_declared_and_is_no_sighting_metric(self):
        metric = 'fix rounds per ticket'
        code, out, err = self.declare('--metric', metric, '--guard', 'interrupts')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.anomaly('slow-check').experiment.metric, metric)
        self.assertNotIn('backlog', out)

    def test_fix_rounds_per_ticket_is_refused_for_a_switch_over_and_nothing_is_written(self):
        write_build_skills_profile(self.home, 'implement, demo:build')
        before = self.files('slow-check')
        assert_cli_error(self, self.declare('--metric', 'fix rounds per ticket', '--kind', 'build',
                                            '--skill', 'demo:build'), 'fix rounds per ticket', 'demo:build')
        self.assertEqual(self.files('slow-check'), before)
        write_experiment_anomaly(self.home, 'slow-check', metric='fix rounds per ticket', guard='interrupts',
                                 kind='build', skill='demo:build', fixed_by='', check_by='')
        before = self.files('slow-check')
        draft = ('--metric', 'fix rounds per ticket', '--guard', 'interrupts')
        assert_cli_error(self, self.declare(*draft), 'fix rounds per ticket', 'demo:build')
        self.assertEqual(self.files('slow-check'), before)
        code, _, err = self.declare(*draft, '--skill', '')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.anomaly('slow-check').experiment.skill, '')

    def test_a_given_check_date_and_effort_are_kept(self):
        self.declare('--check-by', '2026-11-01', '--effort', 'S')
        anomaly = self.anomaly('slow-check')
        self.assertEqual((anomaly.experiment.check_by, anomaly.effort), ('2026-11-01', 'S'))

    def test_a_second_metric_or_a_missing_guard_is_refused(self):
        code, _, err = self.declare('--metric', 'active minutes', '--metric', 'weighted tokens')
        self.assertEqual(code, 2)
        self.assertIn('exactly one primary metric', err)
        code, _, err = self.cli('declare', '--signature', 'slow-check', '--expect', 'x', '--metric', 'interrupts')
        self.assertEqual(code, 2)
        self.assertIn('guard', err)
        code, _, err = self.declare('--guard', 'rework sightings', '--guard', 'late-catch sightings')
        self.assertIn('exactly one guard', err)
        self.assertIsNone(self.anomaly('slow-check').experiment)

    def test_unknown_metrics_a_guard_equal_to_the_metric_and_bad_values_are_refused(self):
        for extra, words in ((('--metric', 'speed'), 'unknown metric'),
                             (('--metric', 'interrupts', '--guard', 'interrupts'), 'differ'),
                             (('--guard', 'weighted tokens'), 'quality'),
                             (('--kind', 'weekly'), 'kind'),
                             (('--check-by', 'soon'), 'check_by'),
                             (('--check-by', '2026-10-03'), 'check_by'),
                             (('--effort', 'XL'), 'effort'),
                             (('--expect', 'mail me at someone@example.com'), 'email'),
                             (('--skill', 'implement'), '--kind build'),
                             (('--kind', 'build', '--skill', 'demo:build'), 'build_skills')):
            code, _, err = self.declare(*extra)
            self.assertEqual(code, 2, extra)
            self.assertIn(words, err, extra)
        self.assertIsNone(self.anomaly('slow-check').experiment)

    def test_a_workflow_fix_needs_score_four_or_impact_three(self):
        write_anomaly_with(self.home, 'redo-small', category='rework', impact=1, occurrences=3)
        write_anomaly_with(self.home, 'redo-often', category='rework', impact=1, occurrences=4)
        write_anomaly_with(self.home, 'redo-severe', category='handoff-loss', impact=3, occurrences=1)
        code, _, err = self.declare(signature='redo-small')
        self.assertEqual(code, 2)
        self.assertIn('score 4', err)
        self.assertEqual(self.declare(signature='redo-often')[0], 0)
        self.assertEqual(self.declare(signature='redo-severe')[0], 0)

    def test_wins_closed_anomalies_and_experiments_in_flight_are_refused(self):
        write_anomaly_with(self.home, 'good-step', kind='win', proposed_fix='')
        write_anomaly_with(self.home, 'done-one', status='wontfix')
        write_experiment_anomaly(self.home, 'in-flight', status='reopened', fixed_by=FIX, check_by='2026-10-30')
        for signature, words in (('good-step', 'problem'), ('done-one', 'wontfix'), ('in-flight', 'in flight'),
                                 ('missing', 'no anomaly')):
            code, _, err = self.declare(signature=signature)
            self.assertEqual(code, 2, signature)
            self.assertIn(words, err, signature)

    def test_an_adopt_draft_is_completed_and_keeps_what_it_drafted(self):
        write_experiment_anomaly(self.home, 'drafted', metric='fewer slow checks', guard='rework sightings',
                                 fixed_by='', check_by='')
        code, _, err = self.cli('declare', '--signature', 'drafted', '--metric', 'active minutes', '--kind', 'build')
        self.assertEqual((code, err), (0, ''))
        experiment = self.anomaly('drafted').experiment
        self.assertEqual((experiment.expect, experiment.metric, experiment.guard, experiment.declared_on),
                         ('faster', 'active minutes', 'rework sightings', TODAY.isoformat()))

    def test_a_finished_experiment_is_archived_when_a_new_one_is_declared(self):
        for result in ('keep', 'revert', 'unproven'):
            with self.subTest(result=result):
                write_experiment_anomaly(self.home, 'retry', status='reopened', fixed_by=FIX, check_by='2026-10-01',
                                         result=result, guard='rework sightings')
                code, _, _ = self.declare(signature='retry')
                self.assertEqual(code, 0)
                anomaly = self.anomaly('retry')
                self.assertEqual(anomaly.fixed_by, '')
                self.assertEqual(anomaly.experiment.result, '')
                self.assertEqual(records.earlier_experiments(anomaly)[0][0], result)

    def test_an_inconclusive_experiment_in_flight_is_refused_and_kept(self):
        write_experiment_anomaly(self.home, 'retry', status='reopened', fixed_by=FIX, check_by='2026-10-03',
                                 result='inconclusive', guard='rework sightings')
        before = self.anomaly('retry')
        code, _, err = self.declare(signature='retry')
        self.assertEqual(code, 2)
        self.assertIn('in flight', err)
        after = self.anomaly('retry')
        self.assertEqual((after.experiment, after.fixed_by), (before.experiment, FIX))
        self.assertEqual(records.earlier_experiments(after), [])

    def test_an_earlier_reverted_attempt_on_the_same_target_is_mentioned(self):
        write_experiment_anomaly(self.home, 'old-try', target='scripts/check.sh', status='reopened', fixed_by=FIX,
                                 check_by='2026-10-01', result='revert', metric='weighted tokens')
        code, out, _ = self.declare()
        self.assertEqual(code, 0)
        self.assertIn('tried before: old-try', out)

    def test_a_change_to_this_plugins_own_skill_needs_the_users_yes(self):
        write_text(self.plugin / '.claude-plugin' / 'plugin.json', '{"name": "anomaly"}')
        write_anomaly_with(self.home, 'loop-step', category='automated-checks', target='anomaly:observe',
                           impact=2, occurrences=2)
        code, _, err = self.declare(signature='loop-step')
        self.assertEqual(code, 2)
        self.assertIn('--approved', err)
        code, out, _ = self.declare('--approved', signature='loop-step')
        self.assertEqual(code, 0)

    def test_the_plugin_name_is_matched_in_any_case_and_a_path_inside_the_plugin_counts(self):
        write_text(self.plugin / '.claude-plugin' / 'plugin.json', '{"name": "anomaly"}')
        write_text(self.plugin / 'skills' / 'observe' / 'SKILL.md', '# observe\n')
        write_text(self.plugin / 'skills' / 'review' / 'SKILL.md', '# review\n')
        targets = ('Anomaly:Observe', str(self.plugin / 'skills' / 'observe' / 'SKILL.md'), 'skills/observe/SKILL.md',
                   'anomaly:review step 10: delta')
        for number, target in enumerate(targets):
            signature = f'loop-step-{number}'
            write_anomaly_with(self.home, signature, category='automated-checks', target=target, impact=2,
                               occurrences=2)
            code, _, err = self.declare(signature=signature)
            self.assertEqual(code, 2, target)
            self.assertIn('--approved', err, target)

    def needs_approval(self, target, signature='loop-step'):
        write_anomaly_with(self.home, signature, category='automated-checks', target=target, impact=2,
                           occurrences=2)
        code, _, err = self.declare(signature=signature)
        return code == 2 and '--approved' in err

    def test_a_path_from_the_checkout_root_or_the_plugin_folder_itself_needs_the_users_yes(self):
        self.checkout()
        self.assertTrue(self.needs_approval('plugins/anomaly/skills/calibrate/SKILL.md'))
        self.assertTrue(self.needs_approval(str(self.plugin), signature='loop-folder'))

    def test_an_installed_copy_finds_the_checkout_through_the_profile(self):
        self.checkout()
        checkout_plugin = self.plugin
        self.plugin = self.root / 'installed'
        write_text(self.plugin / '.claude-plugin' / 'plugin.json', '{"name": "anomaly"}')
        write_text(self.home / 'profile.md', f'---\nplugin_repo: {checkout_plugin}\n---\n')
        self.assertTrue(self.needs_approval('plugins/anomaly/skills/calibrate/SKILL.md'))
        self.assertTrue(self.needs_approval(str(checkout_plugin / 'skills'), signature='loop-folder'))

    def test_a_sighting_metric_warns_until_the_backlog_covers_the_baseline(self):
        self.backlog_started('2026-09-22')
        _, out, _ = self.declare('--metric', 'rework sightings', '--guard', 'interrupts')
        self.assertIn('the backlog starts on 2026-09-22', out)
        self.assertIn('2026-10-20', out)
        _, out, _ = self.declare('--metric', 'active minutes', '--guard', 'rework sightings')
        self.assertNotIn('backlog', out)   # the watched guard is the only sighting name: the alarm judges it
        _, out, _ = self.declare('--metric', 'late-catch sightings', '--guard', 'rework sightings')
        line = next(line for line in out.splitlines() if line.startswith('backlog:'))
        self.assertIn('late-catch sightings counts sightings', line)
        self.assertNotIn('rework sightings', line)

    def test_no_backlog_warning_for_a_rare_event_primary_because_it_needs_no_baseline(self):
        self.backlog_started('2026-09-22')
        for guard in ('interrupts', 'rework sightings'):
            _, out, _ = self.declare('--metric', 'sightings since the fix', '--guard', guard)
            self.assertNotIn('backlog', out)

    def test_no_backlog_warning_for_numbers_only_or_a_covered_baseline(self):
        self.backlog_started('2026-09-22')
        _, out, _ = self.declare('--metric', 'active minutes', '--guard', 'interrupts')
        self.assertNotIn('backlog', out)
        self.backlog_started('2026-09-01')
        _, out, _ = self.declare('--metric', 'sightings since the fix', '--guard', 'rework sightings')
        self.assertNotIn('backlog', out)

    def test_a_path_outside_the_plugin_needs_no_approval(self):
        write_text(self.user_config / 'skills' / 'observe' / 'SKILL.md', '# a user skill\n')
        write_text(self.plugin / 'skills' / 'observe' / 'SKILL.md', '# observe\n')
        write_anomaly_with(self.home, 'user-step', category='automated-checks', target='skills/observe/SKILL.md',
                           impact=2, occurrences=2)
        self.assertEqual(self.declare(signature='user-step')[0], 0)

    def test_the_reply_says_how_many_sessions_of_the_kind_ran_and_warns_when_few(self):
        write_metrics_rows(self.home, self.rows([f'2026-09-{20 + n % 5}' for n in range(19)]))
        _, out, _ = self.declare('--kind', 'build')
        self.assertIn('19 build sessions in the last 28 days', out)
        self.assertIn('leave --kind out', out)
        write_metrics_rows(self.home, self.rows([f'2026-09-{20 + n % 5}' for n in range(20)]))
        _, out, _ = self.declare('--kind', 'build')
        self.assertIn('20 build sessions in the last 28 days', out)
        self.assertNotIn('leave --kind out', out)

    def overdue(self, count, prefix='overdue'):
        """`count` experiments with a fix recorded, no result and a check date on or before today. Returns the signatures."""
        signatures = [f'{prefix}-{n}' for n in range(count)]
        for n, signature in enumerate(signatures):
            write_experiment_anomaly(self.home, signature, guard='rework sightings', fixed_by=FIX, status='fixed',
                                     declared_on='2026-09-10', check_by=(TODAY - timedelta(days=n)).isoformat())
        return signatures

    def declare_directly(self, signature):
        return self.call('declare', '--signature', signature, '--expect', 'faster', '--metric', 'active minutes',
                         '--guard', 'rework sightings')

    def test_declare_is_refused_past_ten_overdue_experiments_and_names_the_count_but_ten_are_allowed(self):
        write_anomaly_with(self.home, 'noisy-check', category='automated-checks', impact=2, occurrences=2,
                           target='scripts/check.sh', scope='repo:demo')
        self.overdue(10)
        self.assertIn('declared: slow-check', self.declare_directly('slow-check'))
        self.overdue(1, prefix='late')
        with self.assertRaises(records.RecordError) as refused:
            self.declare_directly('noisy-check')
        self.assertIn('11', str(refused.exception))
        self.assertIsNone(self.anomaly('noisy-check').experiment)

    def test_the_overdue_count_goes_by_the_check_date_not_by_the_twenty_session_trigger(self):
        self.overdue(10)
        session_only = 'by-sessions'
        write_experiment_anomaly(self.home, session_only, guard='rework sightings', fixed_by=FIX, status='fixed',
                                 declared_on='2026-09-10', check_by='2026-10-20', kind='build')
        write_metrics_rows(self.home, self.rows([f'2026-09-{22 + n % 8:02d}' for n in range(20)]))
        due_by_sessions = self.anomaly(session_only)
        self.assertFalse(records.is_due(due_by_sessions, TODAY))
        self.assertIsNotNone(due.experiment_due(self.ctx(), due_by_sessions))
        self.assertIn('declared: slow-check', self.declare_directly('slow-check'))

    def test_a_batch_counts_once_by_its_batch_id(self):
        write_anomaly_with(self.home, 'noisy-check', category='automated-checks', impact=2, occurrences=2,
                           target='scripts/check.sh', scope='repo:demo')
        self.overdue(9)
        self.batch_members(signatures=('batch-a', 'batch-b', 'batch-c'), guard='rework sightings', fixed_by=FIX,
                           status='fixed', declared_on='2026-09-10', check_by=TODAY.isoformat())
        self.assertIn('declared: slow-check', self.declare_directly('slow-check'))
        self.overdue(1, prefix='late')
        with self.assertRaises(records.RecordError) as refused:
            self.declare_directly('noisy-check')
        self.assertIn('11', str(refused.exception))

    def test_a_switch_over_past_its_check_date_is_not_counted_as_overdue(self):
        self.overdue(10)
        write_experiment_anomaly(self.home, 'switch-over', guard='rework sightings', fixed_by=FIX, status='fixed',
                                 declared_on='2026-09-10', check_by='2026-09-30', kind='build', skill='implement')
        self.assertTrue(records.is_due(self.anomaly('switch-over'), TODAY))
        self.assertIn('declared: slow-check', self.declare_directly('slow-check'))

    def test_an_inconclusive_experiment_past_its_moved_check_date_counts_as_overdue(self):
        self.overdue(10)
        write_experiment_anomaly(self.home, 'moved', guard='rework sightings', fixed_by=FIX, status='fixed',
                                 declared_on='2026-09-10', check_by=TODAY.isoformat(), result='inconclusive')
        with self.assertRaises(records.RecordError) as refused:
            self.declare_directly('slow-check')
        self.assertIn('11', str(refused.exception))


class FixCommandTest(CalibrateCase):
    def test_the_fix_is_recorded_date_first_and_the_anomaly_is_fixed(self):
        write_experiment_anomaly(self.home, 'slow-check', metric='active minutes', guard='rework sightings',
                                 fixed_by='', check_by='2026-10-25', declared_on='2026-10-01')
        code, out, err = self.cli('fix', '--signature', 'slow-check', '--ref', 'abc1234')
        self.assertEqual((code, err), (0, ''))
        anomaly = self.anomaly('slow-check')
        self.assertEqual((anomaly.fixed_by, anomaly.status, anomaly.experiment.check_by),
                         ('2026-10-04 · abc1234', 'fixed', '2026-10-25'))
        self.assertEqual(records.fix_date(anomaly), TODAY)
        self.assertIn('fixed: slow-check', out)

    def test_a_fix_with_any_members_signature_marks_every_member_of_the_batch_with_the_same_ref_and_date(self):
        self.batch_members(metric='active minutes', guard='rework sightings', fixed_by='', check_by='',
                           declared_on='2026-10-01')
        code, out, err = self.cli('fix', '--signature', 'other-check', '--ref', 'abc1234', '--date', '2026-10-02')
        self.assertEqual((code, err), (0, ''))
        for signature in ('slow-check', 'other-check'):
            anomaly = self.anomaly(signature)
            self.assertEqual((anomaly.fixed_by, anomaly.status, anomaly.experiment.check_by),
                             ('2026-10-02 · abc1234', 'fixed', '2026-10-23'), signature)

    def stale_member_batch(self):
        """batch-a and batch-b declared as one batch experiment, then batch-b closed as stale."""
        for signature in ('batch-a', 'batch-b'):
            write_anomaly_with(self.home, signature, category='automated-checks', impact=2, occurrences=2,
                               target='scripts/check.sh', scope='repo:demo')
        self.call('declare', '--signature', 'batch-a', '--signature', 'batch-b', '--expect', 'faster',
                  '--metric', 'active minutes', '--guard', 'rework sightings')
        self.call('close', '--signature', 'batch-b', '--stale')

    def test_a_member_closed_after_the_declare_is_left_out_of_the_fix_and_of_a_new_declare(self):
        self.stale_member_batch()
        self.call('fix', '--signature', 'batch-a', '--ref', 'abc1234')
        self.assertEqual([(self.anomaly(s).status, self.anomaly(s).fixed_by) for s in ('batch-a', 'batch-b')],
                         [('fixed', f'{TODAY.isoformat()} · abc1234'), ('stale', '')])
        self.stale_member_batch()   # fresh records: the fix above put batch-a in flight
        out = self.call('declare', '--signature', 'batch-a', '--expect', 'faster', '--metric', 'active minutes',
                        '--guard', 'rework sightings')
        self.assertIn('declared: batch-a', out)

    def test_the_reply_names_both_halves_of_the_due_rule(self):
        write_experiment_anomaly(self.home, 'slow-check', metric='interrupts', guard='rework sightings',
                                 fixed_by='', check_by='2026-10-25', kind='build', declared_on='2026-10-01')
        _, out, _ = self.cli('fix', '--signature', 'slow-check', '--ref', 'abc1234')
        self.assertIn(f'check by 2026-10-25 or after {constants.EXPERIMENT_CHECK_SESSIONS} build sessions', out)
        for signature, kind, metric in (('by-tickets', 'build', 'fix rounds per ticket'),
                                        ('by-tickets-no-kind', '', 'fix rounds per ticket'),
                                        ('by-tickets-mixed-case', 'build', 'Fix  Rounds per ticket')):
            with self.subTest(kind=kind, metric=metric):
                write_experiment_anomaly(self.home, signature, metric=metric, guard='interrupts',
                                         fixed_by='', check_by='2026-10-25', kind=kind, declared_on='2026-10-01')
                _, out, _ = self.cli('fix', '--signature', signature, '--ref', 'abc1234')
                self.assertIn('check by 2026-10-25 or after 40 counted tickets of 5 or more units', out)

    def test_a_blank_check_date_counts_from_the_fix_day(self):
        write_experiment_anomaly(self.home, 'slow-check', metric='interrupts', guard='rework sightings',
                                 fixed_by='', check_by='', declared_on='2026-10-01')
        self.cli('fix', '--signature', 'slow-check', '--ref', 'skills/check/SKILL.md', '--date', '2026-10-02')
        anomaly = self.anomaly('slow-check')
        self.assertEqual(anomaly.fixed_by, '2026-10-02 · skills/check/SKILL.md')
        self.assertEqual(anomaly.experiment.check_by, '2026-10-23')

    def test_no_experiment_an_unmeasurable_metric_or_a_recorded_fix_is_refused(self):
        write_anomaly_with(self.home, 'bare')
        write_experiment_anomaly(self.home, 'drafted', metric='fewer slow checks', fixed_by='')
        write_experiment_anomaly(self.home, 'old-name', metric='fewer slow checks', fixed_by='',
                                 declared_on='2026-10-01')
        write_experiment_anomaly(self.home, 'landed', metric='interrupts', guard='rework sightings', fixed_by=FIX)
        for signature, words in (('bare', 'declare'), ('drafted', 'declare'), ('old-name', 'unknown metric'),
                                 ('landed', 'already')):
            code, _, err = self.cli('fix', '--signature', signature, '--ref', 'abc1234')
            self.assertEqual(code, 2, signature)
            self.assertIn(words, err, signature)

    def test_a_reference_must_be_clean_and_the_date_not_in_the_future(self):
        write_experiment_anomaly(self.home, 'slow-check', metric='interrupts', guard='rework sightings', fixed_by='',
                                 declared_on='2026-10-02')
        for extra, words in ((('--ref', 'see https://example.com/x?token=1'), 'query'),
                             (('--ref', 'abc1234', '--date', '2026-10-05'), 'future'),
                             (('--ref', 'abc1234', '--date', '2026-10-01'), 'before')):
            code, _, err = self.cli('fix', '--signature', 'slow-check', *extra)
            self.assertEqual(code, 2, extra)
            self.assertIn(words, err)
        self.assertEqual(self.anomaly('slow-check').fixed_by, '')

    GROWS = ('# calibrate\n', '# calibrate\nnew rule\nanother rule\n')   # a SKILL.md before and after: two lines more

    def declared(self, *signatures):
        for signature in signatures:
            write_experiment_anomaly(self.home, signature, metric='active minutes', guard='rework sightings',
                                     fixed_by='', check_by='2026-10-25', declared_on='2026-10-01')

    def test_a_commit_that_adds_more_skill_lines_than_it_removes_is_refused_without_a_budget(self):
        self.declared('slow-check')
        commit = self.plugin_commit('skills/calibrate/SKILL.md', *self.GROWS)
        with self.assertRaises(records.RecordError) as refused:
            self.call('fix', '--signature', 'slow-check', '--ref', commit)
        self.assertIn('budget', str(refused.exception).lower())
        self.assertEqual((self.anomaly('slow-check').fixed_by, self.anomaly('slow-check').status), ('', 'open'))

    def test_a_commit_that_removes_as_many_lines_as_it_adds_or_changes_no_skill_needs_no_budget(self):
        self.declared('swap-rule', 'edit-docs', 'stray-file')
        swap = self.plugin_commit('skills/calibrate/SKILL.md', '# calibrate\nold rule\n', '# calibrate\nnew rule\n')
        notes = self.plugin_commit('docs/notes.md', '# notes\n', '# notes\nmore\nlines\n')
        stray = self.plugin_commit('docs/SKILL.md', '# notes\n', '# notes\nmore\nlines\n')   # a SKILL.md outside skills/<name>/
        self.call('fix', '--signature', 'swap-rule', '--ref', swap)
        self.call('fix', '--signature', 'edit-docs', '--ref', notes)
        self.call('fix', '--signature', 'stray-file', '--ref', stray)
        self.assertEqual([self.anomaly(s).fixed_by for s in ('swap-rule', 'edit-docs', 'stray-file')],
                         [f'{TODAY.isoformat()} · {swap}', f'{TODAY.isoformat()} · {notes}',
                          f'{TODAY.isoformat()} · {stray}'])

    def test_the_budget_text_is_recorded_in_every_member_of_a_batch(self):
        self.batch_members(metric='active minutes', guard='rework sightings', fixed_by='', check_by='',
                           declared_on='2026-10-01')
        commit = self.plugin_commit('skills/calibrate/SKILL.md', *self.GROWS)
        budget = 'merges the old retry rule into the new one'
        for signature in ('slow-check', 'other-check'):
            self.assertNotIn(budget, records.anomaly_path(self.home, signature).read_text(encoding='utf-8'))
        self.call('fix', '--signature', 'other-check', '--ref', commit, '--budget', budget)
        for signature in ('slow-check', 'other-check'):
            self.assertEqual(self.anomaly(signature).status, 'fixed', signature)
            self.assertIn(budget, records.anomaly_path(self.home, signature).read_text(encoding='utf-8'), signature)

    def test_a_file_ref_skips_the_count_and_the_fix_line_says_so(self):
        self.declared('slow-check')
        self.plugin_commit('skills/calibrate/SKILL.md', *self.GROWS)
        self.repo.write('plugins/anomaly/skills/calibrate/SKILL.md', '# calibrate\na\nb\nc\nd\n')   # more lines, uncommitted
        out = self.call('fix', '--signature', 'slow-check', '--ref', 'skills/calibrate/SKILL.md')
        self.assertIn('skipped', out.lower())
        self.assertEqual(self.anomaly('slow-check').fixed_by, f'{TODAY.isoformat()} · skills/calibrate/SKILL.md')

    def test_a_home_with_no_plugin_checkout_skips_the_count_and_the_fix_line_says_so(self):
        self.declared('slow-check')
        out = self.call('fix', '--signature', 'slow-check', '--ref', 'abc1234')
        self.assertIn('skipped', out.lower())
        self.assertEqual(self.anomaly('slow-check').status, 'fixed')

    def test_the_command_takes_the_budget_option_for_a_growing_skill_commit(self):
        self.declared('slow-check')
        commit = self.plugin_commit('skills/calibrate/SKILL.md', *self.GROWS)
        code, _, err = self.cli('fix', '--signature', 'slow-check', '--ref', commit,
                                '--budget', 'merges the old retry rule into the new one')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.anomaly('slow-check').status, 'fixed')

    def test_a_commit_that_grows_a_host_extra_skill_requires_a_budget(self):
        self.declared('extra-grow')
        commit = self.plugin_commit('hosts/demo/skills/extra/SKILL.md', *self.GROWS)
        spec = PackagingSpec(skills_dir='.demo/skills', agents_dir='.demo/agents',
                             extra_skills_dirs=('hosts/demo/skills',))
        demo = dataclasses.replace(hosts.HOSTS['antigravity'], packaging=spec)
        with mock.patch.dict(hosts.HOSTS, {'demo': demo}):
            with self.assertRaises(records.RecordError) as refused:
                self.call('fix', '--signature', 'extra-grow', '--ref', commit)
            self.assertIn('budget', str(refused.exception).lower())
            code, _, err = self.cli('fix', '--signature', 'extra-grow', '--ref', commit,
                                    '--budget', 'merges the old retry rule into the new one')
        self.assertEqual((code, err), (0, ''))


class FixAddendumTest(CalibrateCase):
    """`calibrate fix --addendum`: with no plugin checkout the change is a line in an addenda file in home.
    The cap is the addenda owner's (test_addenda.py); a fix without a declared experiment is refused
    by FixCommandTest above, whatever the option."""

    def setUp(self):
        super().setUp()
        self.plugin = self.lay_out_plugin()
        self.settings = self.root / 'settings'   # CLAUDE_CONFIG_DIR: the live deny rules are these and the managed ones
        no_managed_settings(self)

    def experiment_on(self, signature, target):
        """An experiment declared on 1 October, with the change not yet made."""
        write_experiment_anomaly(self.home, signature, target=target, metric='active minutes',
                                 guard='rework sightings', fixed_by='', check_by='2026-10-25',
                                 declared_on='2026-10-01')

    def fix_addendum(self, signature, line, *extra):
        return self.cli('fix', '--signature', signature, '--addendum', line, *extra,
                        environ={'CLAUDE_CONFIG_DIR': str(self.settings)})

    def tagged(self, line, signature, unit):
        """The line as the owner of the stamp tags it: `unit` is the skill folder or the agent file."""
        from anomaly_loop import addenda
        return f'{line} [exp: {signature} · {addenda.stamp(unit)}]'

    def test_the_tagged_line_is_appended_to_the_file_of_the_skill_or_agent_and_that_file_is_the_ref(self):
        line = 'Ask which repo before logging.'
        cases = (('skill-by-name', 'anomaly:observe', 'observe.md', self.plugin / 'skills' / 'observe'),
                 ('agent-by-name', 'anomaly:facts', 'agents/facts.md', self.plugin / 'agents' / 'facts.md'),
                 ('inside-a-skill', 'skills/research/references/notes.md', 'research.md',
                  self.plugin / 'skills' / 'research'),
                 ('agent-file', 'agents/digest.md', 'agents/digest.md', self.plugin / 'agents' / 'digest.md'))
        for signature, target, file_name, unit in cases:
            self.experiment_on(signature, target)
            code, out, err = self.fix_addendum(signature, line)
            self.assertEqual((code, err), (0, ''), target)
            path = self.home / 'addenda' / Path(file_name)
            self.assertEqual(path.read_text(encoding='utf-8'), self.tagged(line, signature, unit) + '\n', target)
            anomaly = self.anomaly(signature)
            self.assertEqual((anomaly.fixed_by, anomaly.status), (f'{TODAY.isoformat()} · addenda/{file_name}', 'fixed'), target)
            self.assertIn(f'fixed: {signature}', out)

    def test_without_git_the_output_says_home_is_not_in_a_git_repository_for_the_addenda_file_too(self):
        self.experiment_on('slow-check', 'anomaly:observe')
        _, out, _ = self.fix_addendum('slow-check', 'Ask which repo before logging.')
        self.assertGreaterEqual(out.count('home is not in a git repository'), 2, out)

    def test_measure_takes_no_addenda_so_a_fix_on_it_is_refused(self):
        self.experiment_on('slow-measure', 'anomaly:measure')
        assert_cli_error(self, self.fix_addendum('slow-measure', 'Round the numbers.'), 'measure takes no addenda')
        self.assertFalse((self.home / 'addenda').exists())
        self.assertEqual(self.anomaly('slow-measure').fixed_by, '')

    def test_with_a_plugin_checkout_an_addendum_is_refused_and_nothing_is_written(self):
        self.checkout()
        self.experiment_on('slow-check', 'anomaly:calibrate')
        assert_cli_error(self, self.fix_addendum('slow-check', 'Ask which repo before logging.'),
                         'a plugin checkout is set: change the skill there')
        self.assertFalse((self.home / 'addenda').exists())
        self.assertEqual(self.anomaly('slow-check').fixed_by, '')

    def test_a_target_that_is_no_skill_or_agent_or_a_line_that_is_empty_or_too_long_is_refused_and_writes_nothing(self):
        line = 'Ask which repo before logging.'
        cases = (('not-the-plugin', 'repo:demo', line, ()),
                 ('plugin-code', 'anomaly_loop/calibrate.py', line, ()),
                 ('empty-line', 'anomaly:observe', ' ', ()),
                 ('long-line', 'anomaly:observe', ('Ask first. ' * 30)[:constants.SIGHTING_MAX_CHARS + 1],
                  (str(constants.SIGHTING_MAX_CHARS),)),
                 ('escape', 'anomaly:../../x escape', line, ()),
                 ('line-separator', 'anomaly:observe', 'Ask first.\N{LINE SEPARATOR}Then log.', ('printable',)),
                 ('vertical-tab', 'anomaly:observe', 'Ask first.\x0bThen log.', ('printable',)))
        for signature, target, text, fragments in cases:
            with self.subTest(signature):
                self.experiment_on(signature, target)
                assert_cli_error(self, self.fix_addendum(signature, text), *fragments)
                self.assertFalse((self.home / 'addenda').exists())
                self.assertEqual(list(self.root.glob('*.md')), [])   # nothing beside home either
                self.assertEqual(self.anomaly(signature).fixed_by, '')

    def test_ref_and_addendum_together_are_refused(self):
        self.experiment_on('slow-check', 'anomaly:observe')
        assert_cli_error(self, self.fix_addendum('slow-check', 'Ask which repo before logging.', '--ref', 'abc1234'),
                         '--ref', '--addendum')
        self.assertFalse((self.home / 'addenda').exists())
        self.assertEqual(self.anomaly('slow-check').fixed_by, '')

    def seeded_file(self):
        """The addenda file of `observe` with one line in it; returns (path, its bytes)."""
        path = self.home / 'addenda' / 'observe.md'
        write_text(path, 'Ask first. [exp: older-one · 0a1b2c3d]\n')
        return path, path.read_bytes()

    def test_a_line_that_fails_the_privacy_check_is_refused_and_the_file_stays(self):
        self.experiment_on('slow-check', 'anomaly:observe')
        path, before = self.seeded_file()
        code, _, err = self.fix_addendum('slow-check', 'Mail me at someone@example.com first.')
        self.assertEqual(code, 2)
        self.assertIn('email', err)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.anomaly('slow-check').fixed_by, '')

    def test_a_line_that_is_a_whole_denied_command_is_refused_and_the_file_stays(self):
        write_text(self.settings / 'settings.json', json.dumps({'permissions': {'deny': ['Bash(rm -rf *)']}}))
        self.experiment_on('slow-check', 'anomaly:observe')
        path, before = self.seeded_file()
        code, _, err = self.fix_addendum('slow-check', 'rm -rf build')
        self.assertEqual(code, 2)
        self.assertRegex(err, r'(?i)den(y|ied|ies)')
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.anomaly('slow-check').fixed_by, '')
        code, _, err = self.fix_addendum('slow-check', 'Never run rm -rf build before the check.')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(len(path.read_text(encoding='utf-8').splitlines()), 2)

    def test_non_claude_host_skips_claude_settings_deny_check_on_fix_addendum(self):
        write_text(self.settings / 'settings.json', json.dumps({'permissions': {'deny': ['Bash(rm -rf *)']}}))
        self.experiment_on('slow-check', 'anomaly:observe')
        code, _, err = self.fix_addendum('slow-check', 'rm -rf build', '--host', 'antigravity')
        self.assertEqual((code, err), (0, ''), err)

        write_experiment_anomaly(self.home, 'other-check', target='anomaly:observe', metric='active minutes',
                                 guard='rework sightings', fixed_by='', check_by='2026-10-25', declared_on='2026-10-01')
        write_text(self.home / 'profile.md', '---\ndefault_host: antigravity\n---\n')
        code, _, err = self.fix_addendum('other-check', 'rm -rf build')
        self.assertEqual((code, err), (0, ''), err)


class AddendumRemovalTest(CalibrateCase):
    """A line leaves its addenda file at a revert result (AC-9) and at `calibrate drop` (AC-32, D-52). The file
    holds the line of the experiment under test, a line of another experiment and a line written by hand."""

    def setUp(self):
        super().setUp()
        self.plugin = self.lay_out_plugin()

    def experiment(self, signature, name, **fields):
        """An experiment on the skill `name` whose fix is its addenda file, due since 1 October."""
        values = dict(target=f'anomaly:{name}', metric='active minutes', guard='rework sightings', kind='build',
                      fixed_by=f'2026-09-20 · addenda/{name}.md', check_by='2026-10-01', status='fixed')
        values.update(fields)
        write_experiment_anomaly(self.home, signature, **values)

    def drop(self, signature, reason='folded into the core text'):
        return self.cli('drop', signature, '--reason', reason)

    def test_a_revert_from_verify_removes_the_line_tagged_with_that_signature_and_no_other(self):
        self.baseline_and_after(before_active=10, after_active=20)
        path, rest = seed_addenda_file(self.home, self.plugin, 'observe', 'slow-check')
        self.experiment('slow-check', 'observe')
        code, out, err = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('result: revert', out)
        self.assertEqual(path.read_bytes(), rest.encode('utf-8'))

    def test_a_batch_revert_reopens_every_member_and_removes_the_line_of_each(self):
        self.baseline_and_after(before_active=10, after_active=20)
        path, rest = seed_addenda_file(self.home, self.plugin, 'observe', 'slow-check')
        addenda.append_line(path, 'Say which batch.', 'other-check', addenda.stamp(self.plugin / 'skills' / 'observe'))
        self.batch_members(target='anomaly:observe', metric='active minutes', guard='rework sightings', kind='build',
                           fixed_by='2026-09-20 · addenda/observe.md', check_by='2026-10-01', status='fixed')
        code, out, err = self.cli('verify', '--signature', 'other-check')   # other-check comes first, slow-check after
        self.assertEqual((code, err), (0, ''))
        self.assertIn('result: revert', out)
        for signature in ('slow-check', 'other-check'):   # the member verified through another one loses its line too
            self.assertIsNone(addenda.tagged_line(path, signature), signature)
        self.assertEqual(path.read_bytes(), rest.encode('utf-8'))
        for signature in ('slow-check', 'other-check'):
            anomaly = self.anomaly(signature)
            self.assertEqual((anomaly.experiment.result, anomaly.status), ('revert', 'reopened'), signature)

    def test_a_revert_from_decide_removes_the_line_tagged_with_that_signature_and_no_other(self):
        path, rest = seed_addenda_file(self.home, self.plugin, 'observe', 'slow-check')
        self.experiment('slow-check', 'observe', metric='minutes per build')
        code, _, err = self.cli('decide', '--signature', 'slow-check', '--result', 'revert')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(path.read_bytes(), rest.encode('utf-8'))

    def test_drop_removes_the_line_keeps_the_result_and_logs_the_reason_under_the_addenda_log(self):
        path, rest = seed_addenda_file(self.home, self.plugin, 'observe', 'slow-check')
        self.experiment('slow-check', 'observe', result='keep')
        code, _, err = self.drop('slow-check', 'folded into the core text')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(path.read_bytes(), rest.encode('utf-8'))
        anomaly = self.anomaly('slow-check')
        self.assertEqual(anomaly.experiment.result, 'keep')
        self.assertIn(f'dropped {TODAY.isoformat()} · folded into the core text',
                      dict(anomaly.sections).get('Addenda log', ''))

    def test_drop_is_refused_for_a_signature_with_no_line_in_the_file(self):
        path = addenda.addendum_path(self.home, 'observe')
        addenda.append_line(path, 'Ask which repo before logging.', 'earlier-one',
                            addenda.stamp(self.plugin / 'skills' / 'observe'))
        self.experiment('slow-check', 'observe', result='keep')
        file_before, record_before = path.read_bytes(), records.anomaly_path(self.home, 'slow-check').read_bytes()
        assert_cli_error(self, self.drop('slow-check'), 'slow-check')
        self.assertEqual(path.read_bytes(), file_before)
        self.assertEqual(records.anomaly_path(self.home, 'slow-check').read_bytes(), record_before)

    def test_drop_is_refused_while_the_experiment_has_no_result_and_names_verify_and_the_check_date(self):
        cases = (('blank-result', 'observe', ''), ('inconclusive-result', 'research', 'inconclusive'))
        for signature, name, result in cases:
            with self.subTest(signature):   # an inconclusive result is no verdict, like a blank one
                path, _ = seed_addenda_file(self.home, self.plugin, name, signature)
                self.experiment(signature, name, check_by='2026-10-25', result=result)
                file_before = path.read_bytes()
                record_before = records.anomaly_path(self.home, signature).read_bytes()
                assert_cli_error(self, self.drop(signature), 'calibrate verify', '2026-10-25')
                self.assertEqual(path.read_bytes(), file_before)
                self.assertEqual(records.anomaly_path(self.home, signature).read_bytes(), record_before)

    def test_declare_is_refused_while_the_last_experiments_line_is_in_its_file_and_works_after_drop(self):
        path, _ = seed_addenda_file(self.home, self.plugin, 'observe', 'slow-check')
        self.experiment('slow-check', 'observe', result='keep', status='reopened')
        declare = ('declare', '--signature', 'slow-check', '--expect', 'fewer slow checks', '--metric',
                   'active minutes', '--guard', 'rework sightings', '--approved')
        file_before, record_before = path.read_bytes(), records.anomaly_path(self.home, 'slow-check').read_bytes()
        assert_cli_error(self, self.cli(*declare), 'addenda/observe.md', "calibrate drop slow-check --reason '<text>'")
        self.assertEqual(path.read_bytes(), file_before)
        self.assertEqual(records.anomaly_path(self.home, 'slow-check').read_bytes(), record_before)
        self.assertEqual(self.drop('slow-check')[0], 0)
        code, _, err = self.cli(*declare)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.anomaly('slow-check').experiment.declared_on, TODAY.isoformat())
        with self.subTest('inconclusive'):   # no verdict, so drop would refuse too: the error points to verify
            path, _ = seed_addenda_file(self.home, self.plugin, 'research', 'unjudged')
            self.experiment('unjudged', 'research', result='inconclusive', status='reopened')
            file_before, record_before = path.read_bytes(), records.anomaly_path(self.home, 'unjudged').read_bytes()
            result = self.cli('declare', '--signature', 'unjudged', *declare[3:])
            assert_cli_error(self, result, 'calibrate verify')
            self.assertNotIn('calibrate drop', result[2])
            self.assertEqual(path.read_bytes(), file_before)
            self.assertEqual(records.anomaly_path(self.home, 'unjudged').read_bytes(), record_before)

    def test_without_git_a_revert_and_a_drop_say_home_is_not_in_a_git_repository_for_the_addenda_file_too(self):
        seed_addenda_file(self.home, self.plugin, 'observe', 'reverted-one')
        self.experiment('reverted-one', 'observe', metric='minutes per build')
        seed_addenda_file(self.home, self.plugin, 'research', 'dropped-one')
        self.experiment('dropped-one', 'research', result='keep')
        for out in (self.cli('decide', '--signature', 'reverted-one', '--result', 'revert')[1],
                    self.drop('dropped-one')[1]):
            self.assertGreaterEqual(out.count('home is not in a git repository'), 2, out)


class MeasurableTest(CalibrateCase):
    def test_an_anomaly_with_no_experiment_cannot_be_measured(self):
        self.assertFalse(calibrate_verdict.measurable(write_anomaly_with(self.home, 'bare')))


# ---------- batches and housekeeping ----------

class BatchTest(CalibrateCase):
    def test_problems_are_grouped_by_scope_and_ranked_by_summed_score(self):
        write_anomaly_with(self.home, 'a-one', scope='repo:a', impact=2, occurrences=2)
        write_anomaly_with(self.home, 'a-two', scope='repo:a', impact=1, occurrences=1)
        write_anomaly_with(self.home, 'b-one', scope='repo:b', impact=3, occurrences=2)
        write_anomaly_with(self.home, 'b-win', scope='repo:b', kind='win', impact=3, occurrences=5, proposed_fix='')
        write_anomaly_with(self.home, 'b-done', scope='repo:b', impact=3, occurrences=5, status='fixed')
        batches = calibrate_plan.batches(self.ctx())
        self.assertEqual([(b.scope, b.total) for b in batches], [('repo:b', 6), ('repo:a', 5)])
        self.assertEqual([a.signature for a in batches[1].problems], ['a-one', 'a-two'])

    def test_other_scopes_are_split_by_target_and_problems_without_one_share_a_batch(self):
        write_anomaly_with(self.home, 'g-one', scope='global', target='scripts/a.sh', impact=3, occurrences=1)
        write_anomaly_with(self.home, 'g-two', scope='project:x', target='scripts/a.sh', impact=1, occurrences=1)
        write_anomaly_with(self.home, 'g-three', scope='global', target='scripts/b.sh', impact=2, occurrences=1)
        write_anomaly_with(self.home, 'g-loose', scope='global', impact=1, occurrences=1)
        write_anomaly_with(self.home, 'p-one', scope='plugin:demo', target='scripts/a.sh', impact=1, occurrences=1)
        batches = calibrate_plan.batches(self.ctx())
        self.assertEqual([(b.scope, b.total, [a.signature for a in b.problems]) for b in batches], [
            ('target: scripts/a.sh', 4, ['g-one', 'g-two']), ('target: scripts/b.sh', 2, ['g-three']),
            ('plugin:demo', 1, ['p-one']), ('untargeted', 1, ['g-loose'])])

    def test_a_current_revert_is_named_with_its_reason(self):
        write_experiment_anomaly(self.home, 'tried', target='scripts/check.sh', status='reopened', fixed_by=FIX,
                                 check_by='2026-10-01', result='revert', metric='weighted tokens')
        anomaly = self.anomaly('tried')
        anomaly.experiment.reason = 'weighted tokens got worse'
        records.write_anomaly(self.home, anomaly)
        write_anomaly_with(self.home, 'slow-check', target='scripts/check.sh')
        ctx = self.ctx()
        [problem] = [a for a in ctx.anomalies if a.signature == 'slow-check']
        self.assertEqual(calibrate_common.tried_before(ctx.anomalies, problem),
                         ['tried reverted (weighted tokens, fixed 2026-09-20; weighted tokens got worse)'])

    def test_inside_a_batch_the_order_is_score_then_lower_effort(self):
        write_anomaly_with(self.home, 'big-large', scope='s', impact=2, occurrences=2, effort='L')
        write_anomaly_with(self.home, 'big-small', scope='s', impact=2, occurrences=2, effort='S')
        write_anomaly_with(self.home, 'big-unset', scope='s', impact=2, occurrences=2)
        write_anomaly_with(self.home, 'top', scope='s', impact=3, occurrences=2, effort='L')
        [batch] = calibrate_plan.batches(self.ctx())
        self.assertEqual([a.signature for a in batch.problems], ['top', 'big-small', 'big-large', 'big-unset'])

    def test_a_workflow_problem_below_the_gate_waits_and_does_not_add_to_the_sum(self):
        write_anomaly_with(self.home, 'redo', scope='s', category='rework', impact=1, occurrences=3)
        write_anomaly_with(self.home, 'tool', scope='s', category='tool-economy', impact=1, occurrences=1)
        [batch] = calibrate_plan.batches(self.ctx())
        self.assertEqual(batch.total, 1)
        self.assertIsNotNone(calibrate_common.workflow_gate(batch.problems[0]))
        self.assertIsNone(calibrate_common.workflow_gate(batch.problems[1]))

    def test_the_plan_marks_waits_drafts_earlier_reverts_and_protected_targets(self):
        write_anomaly_with(self.home, 'redo', scope='s', category='rework', impact=1, occurrences=2)
        write_anomaly_with(self.home, 'slow-check', scope='s', target='scripts/check.sh', impact=2, occurrences=3)
        write_experiment_anomaly(self.home, 'tried', scope='t', target='scripts/check.sh', status='fixed',
                                 fixed_by=FIX, check_by='2026-10-01', result='revert', metric='weighted tokens')
        write_anomaly_with(self.home, 'saved-me', kind='win', target='scripts/check.sh', occurrences=2,
                           proposed_fix='')
        write_experiment_anomaly(self.home, 'adopted', scope='t', fixed_by='', metric='interrupts')
        lines = calibrate_plan.plan_lines(self.ctx())
        text = '\n'.join(lines)
        self.assertIn('## Batches (summed score', text)
        line = next(l for l in lines if 'slow-check' in l and l.lstrip().startswith('- '))
        self.assertIn('tried before: tried', line)
        self.assertIn('protected', line)
        self.assertIn('waits', next(l for l in lines if ' redo ' in l))
        self.assertIn('experiment drafted', next(l for l in lines if 'adopted' in l))

    def test_the_plan_lists_housekeeping_from_the_flag_and_due_owners(self):
        write_anomaly_with(self.home, 'lonely', last_seen='2026-07-01')
        write_anomaly_with(self.home, 'recurring', last_seen='2026-07-01', occurrences=3)
        write_anomaly_with(self.home, 'slow-check-twice', scope='s', target='scripts/x.sh')
        write_anomaly_with(self.home, 'slow-check-again', scope='s', target='scripts/x.sh')
        write_experiment_anomaly(self.home, 'due-one', status='fixed', fixed_by=FIX, check_by='2026-10-01')
        text = '\n'.join(calibrate_plan.plan_lines(self.ctx()))
        self.assertIn('## Housekeeping', text)
        self.assertIn('### Stale anomalies\n'
                      '- lonely: seen once, last on 2026-07-01 (95 days ago); offer stale\n'
                      '- recurring: seen 3 times, last on 2026-07-01 (95 days ago); offer stale\n', text)
        self.assertIn('## Near-duplicates', text)
        self.assertIn('## Experiments due', text)
        self.assertIn('fix rounds per ticket',
                      next(line for line in text.splitlines() if line.startswith('metrics:')))
        self.assertIn(f'guards: {", ".join(constants.QUALITY_GUARDS)}', text)

    def test_the_plan_counts_sessions_per_kind_over_the_last_28_days(self):
        write_metrics_rows(self.home, self.rows(['2026-09-01', '2026-09-20', '2026-09-25'])
                           + self.rows(['2026-09-26'], skills=(), prefix='u'))
        text = '\n'.join(calibrate_plan.plan_lines(self.ctx()))
        self.assertIn('sessions in the last 28 days: build 2, unknown 1', text)

    def test_the_plan_command_says_once_which_profile_keys_are_missing(self):
        write_anomaly_with(self.home, 'a-one')
        code, out, err = self.cli('plan')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(sum(line.startswith('profile:') for line in out.splitlines()), 1)

    def plan_line(self, signature):
        """The plan's problem line of this signature."""
        code, out, err = self.cli('plan')
        self.assertEqual((code, err), (0, ''))
        return next(line for line in out.splitlines() if line.startswith('  - ') and f' {signature} ' in line)

    def test_without_a_checkout_the_plan_names_the_addenda_file_as_the_fix_home(self):
        self.lay_out_plugin()
        cases = (('skill-by-name', 'anomaly:observe', 'addenda/observe.md'),
                 ('agent-by-name', 'anomaly:facts', 'addenda/agents/facts.md'),
                 ('inside-a-skill', 'skills/research/references/notes.md', 'addenda/research.md'),
                 ('agent-file', 'agents/digest.md', 'addenda/agents/digest.md'),
                 ('prose-two-skills', 'anomaly:observe step 3 and review apply', 'addenda/observe.md'),
                 ('prose-agent', 'anomaly:facts reads too much', 'addenda/agents/facts.md'),
                 ('prose-slash', 'anomaly:review asks and/or skips', 'addenda/review.md'),
                 ('prose-two-names', 'anomaly:observe and anomaly:review', 'addenda/observe.md'),
                 ('prose-colon', 'anomaly:review step 10: delta', 'addenda/review.md'))
        for signature, target, _ in cases:
            write_anomaly_with(self.home, signature, target=target, scope='repo:demo')
        for signature, target, file_name in cases:
            with self.subTest(target):
                self.assertRegex(self.plan_line(signature), rf'fix home: \S*{re.escape(file_name)}(\s|$)')

    def test_measure_takes_no_addenda_so_the_plan_names_no_fix_home_for_it(self):
        self.lay_out_plugin()
        write_anomaly_with(self.home, 'slow-measure', target='anomaly:measure', scope='repo:demo')
        self.assertIn('fix home: none, measure takes no addenda', self.plan_line('slow-measure'))

    def test_without_a_checkout_plugin_code_docs_and_unknown_parts_have_no_addenda_fix_home(self):
        self.lay_out_plugin()
        for signature, target in (('in-code', 'anomaly_loop/calibrate.py'), ('in-docs', 'docs/notes.md'),
                                  ('no-such-skill', 'anomaly:nosuchskill frontier'), ('escape', 'anomaly:../../x escape')):
            write_anomaly_with(self.home, signature, target=target, scope='repo:demo')
            line = self.plan_line(signature)
            self.assertIn(calibrate_common.NO_PART, line, target)
            self.assertNotRegex(line, r'addenda[/\\]', target)

    def kept_addendum(self, signature, name='observe', result='keep', line=True, **fields):
        """An experiment with this result whose fix is the addenda file of the skill `name`, holding the tagged
        line of `signature` unless `line` is False."""
        if line:
            addenda.append_line(addenda.addendum_path(self.home, name), f'Rule of {signature}.', signature,
                                addenda.stamp(self.plugin / 'skills' / name))
        write_experiment_anomaly(self.home, signature, target=f'anomaly:{name}', metric='active minutes',
                                 guard='rework sightings', fixed_by=f'2026-09-20 · addenda/{name}.md',
                                 check_by='2026-10-25', result=result, status='fixed', **fields)

    def test_with_a_checkout_the_plan_is_what_it_was_before_addenda(self):
        self.checkout()
        write_text(self.plugin / 'skills' / 'observe' / 'SKILL.md', '# observe\n')
        write_text(self.plugin / 'agents' / 'facts.md', 'You answer questions.\n')
        write_text(self.plugin / 'anomaly_loop' / 'calibrate.py', '# code\n')
        write_anomaly_with(self.home, 'skill-by-name', target='anomaly:observe', scope='repo:demo', impact=2)
        write_anomaly_with(self.home, 'agent-by-name', target='anomaly:facts', scope='repo:demo', impact=1)
        write_anomaly_with(self.home, 'in-code', target='anomaly_loop/calibrate.py', scope='repo:demo', impact=1)
        code, out, err = self.cli('plan')
        self.assertEqual((code, err), (0, ''))
        lines = out.splitlines()
        start = next(n for n, line in enumerate(lines) if line.startswith('## Batches'))
        self.assertEqual(lines[start:start + 6], [
            '## Batches (summed score of the problems that can be fixed now)',
            '1. repo:demo · score 4 · 3 problems',
            '  - 2 skill-by-name · tool-economy · effort ? · anomaly:observe',
            '  - 1 agent-by-name · tool-economy · effort ? · anomaly:facts',
            '  - 1 in-code · tool-economy · effort ? · anomaly_loop/calibrate.py',
            ''])
        for word in ('fix home', 'addenda'):
            self.assertNotIn(word, out)

    def test_an_empty_backlog_has_no_batches(self):
        code, out, _ = self.cli('plan')
        self.assertEqual(code, 0)
        self.assertIn('- no open problems', out)

    def test_without_a_checkout_the_plan_prints_no_upstream_step_and_calibrate_docs_omit_upstream(self):
        """AC-1 (D-9, Amended 2026-11-30): the `calibrate` upstream step is removed from `calibrate plan` and the skill docs."""
        self.lay_out_plugin()
        self.kept_addendum('kept-one')
        write_anomaly_with(self.home, 'in-code', target='anomaly_loop/calibrate.py', scope='repo:demo')
        write_anomaly_with(self.home, 'slow-measure', target='anomaly:measure', scope='repo:demo')
        code, out, err = self.cli('plan')
        self.assertEqual((code, err), (0, ''))
        with self.subTest('plan'):
            self.assertNotIn('upstream', out.lower())
        for name in ('SKILL.md', 'PLUGIN-FIX.md'):
            with self.subTest(doc=name):
                text = (PLUGIN / 'skills' / 'calibrate' / name).read_text(encoding='utf-8')
                self.assertNotIn('upstream', text.lower())

    def backlog_section(self, lines):
        """The lines of the plan's `## Backlog` section, blank lines left out."""
        self.assertIn('## Backlog', lines)
        start = lines.index('## Backlog') + 1
        end = next(n for n in range(start, len(lines)) if lines[n].startswith('## '))
        return [line for line in lines[start:end] if line]

    def check_backlog_lines(self, cases):
        """Each case: (open problems, of them offered as stale, of them quiet enough to offer, the backlog line after
        `limit 150: `, the number of listed problems)."""
        for total, stale, quiet, tail, listed in cases:
            with self.subTest(total=total, stale=stale, quiet=quiet):
                old = [problem_record(f'old-{n}', last_seen='2026-09-01') for n in range(stale)]
                if len(old) > 1:   # one of them is stale by the rule for repeated problems
                    old[0] = problem_record('old-0', occurrences=2, last_seen='2026-07-01')
                waiting = [problem_record(f'quiet-{n:02d}', last_seen='2026-09-19') for n in range(quiet)]
                found = old + waiting + bulk_problems(total - stale - quiet)
                section = self.backlog_section(calibrate_plan.plan_lines(context_of(self.home, found)))
                self.assertEqual(section[1], f'backlog: {total} open problems, limit 150: {tail}')
                self.assertEqual(len(section[2:]), listed, section)
                for line in section[2:]:
                    self.assertTrue(line.startswith('- quiet-'), line)

    def test_at_or_under_the_limit_the_backlog_line_counts_active_problems_only(self):
        quiet = dict(last_seen='2026-09-19')
        others = [problem_record(f'closed-{status}', status=status, **quiet)
                  for status in ('fixed', 'wontfix', 'stale')]
        others += [problem_record(f'win-{n}', kind='win', proposed_fix='', **quiet) for n in range(30)]
        cases = (('1 open problem', [problem_record('alone')]),
                 ('124 open problems', bulk_problems(122) + [problem_record('quiet', **quiet),
                                                             problem_record('back', status='reopened')] + others),
                 ('150 open problems', bulk_problems(149) + [problem_record('quiet', **quiet)]))
        for count, found in cases:
            with self.subTest(count):
                section = self.backlog_section(calibrate_plan.plan_lines(context_of(self.home, found)))
                self.assertEqual(section[1:], [f'backlog: {count}, limit 150'])

    def test_above_the_limit_the_line_says_how_many_can_be_offered(self):
        self.check_backlog_lines((
            (163, 0, 20, '13 over; offer to close the 13 below as stale', 13),
            (163, 0, 13, '13 over; offer to close the 13 below as stale', 13),
            (163, 0, 8, '13 over; only 8 can be offered; offer to close the 8 below as stale', 8),
            (163, 0, 1, '13 over; only 1 can be offered; offer to close the 1 below as stale', 1),
            (163, 0, 0, '13 over; none can be offered yet', 0),
            (151, 0, 2, '1 over; offer to close the 1 below as stale', 1)))

    def test_above_the_limit_the_line_counts_the_problems_the_stale_section_offers(self):
        above = '13 over; 5 are offered as stale above; '
        self.check_backlog_lines((
            (163, 5, 20, above + 'offer to close the 8 below as stale', 8),
            (163, 5, 8, above + 'offer to close the 8 below as stale', 8),
            (163, 5, 2, above + 'only 2 more can be offered; offer to close the 2 below as stale', 2),
            (163, 5, 1, above + 'only 1 more can be offered; offer to close the 1 below as stale', 1),
            (163, 5, 0, above + 'no other can be offered yet', 0),
            (163, 15, 3, '13 over; the 15 offered as stale above are enough', 0),
            (163, 13, 3, '13 over; the 13 offered as stale above are enough', 0)))

    def test_one_problem_in_the_stale_section_reads_in_the_singular(self):
        above = '13 over; 1 is offered as stale above; '
        self.check_backlog_lines((
            (163, 1, 20, above + 'offer to close the 12 below as stale', 12),
            (163, 1, 2, above + 'only 2 more can be offered; offer to close the 2 below as stale', 2),
            (163, 1, 0, above + 'no other can be offered yet', 0),
            (151, 1, 3, '1 over; the 1 offered as stale above is enough', 0)))

    def test_the_over_limit_list_is_ordered_by_score_then_longest_quiet_then_signature(self):
        found = [problem_record('c-high', impact=3, last_seen='2026-09-19'),
                 problem_record('a-twice', occurrences=2, last_seen='2026-08-16'),
                 problem_record('b-low', last_seen='2026-09-18'), problem_record('a-low', last_seen='2026-09-18'),
                 problem_record('z-oldest', last_seen='2026-09-14'),
                 problem_record('y-compact', last_seen='20260915')] + bulk_problems(149)
        lines = calibrate_plan.plan_lines(context_of(self.home, found))
        self.assertEqual(self.backlog_section(lines)[2:],
                         ['- z-oldest: score 1, last on 2026-09-14 (20 days ago); offer stale',
                          '- y-compact: score 1, last on 20260915 (19 days ago); offer stale',
                          '- a-low: score 1, last on 2026-09-18 (16 days ago); offer stale',
                          '- b-low: score 1, last on 2026-09-18 (16 days ago); offer stale',
                          '- a-twice: score 2, last on 2026-08-16 (49 days ago); offer stale'])

    def test_the_over_limit_list_never_offers_a_problem_the_rules_keep_out(self):
        def quiet(signature, **fields):
            return problem_record(signature, **{'last_seen': '2026-09-19', **fields})

        def tried(signature, result):
            return quiet(signature, experiment=records.Experiment(expect='faster', metric='active minutes',
                                                                  guard='rework', result=result))

        counted = [quiet('just-15'), tried('judged', 'keep'), quiet('day-14', last_seen='2026-09-20'),
                   tried('drafted', ''), tried('unsure', 'inconclusive'), quiet('no-date', last_seen='soon'),
                   quiet('seen-zero', occurrences=0), quiet('seen-text', occurrences='twice')]
        not_counted = [quiet('a-win', kind='win', proposed_fix='')]
        not_counted += [quiet(f'closed-{status}', status=status) for status in ('fixed', 'wontfix', 'stale')]
        ctx = context_of(self.home, counted + not_counted + bulk_problems(155))
        section = self.backlog_section(calibrate_plan.plan_lines(ctx))
        self.assertEqual(section[1], 'backlog: 163 open problems, limit 150: 13 over; only 2 can be offered; '
                                     'offer to close the 2 below as stale')
        self.assertEqual([line.split(':')[0] for line in section[2:]], ['- judged', '- just-15'])

    def test_the_effort_line_counts_problems_first_seen_in_the_last_30_days(self):
        def new(number=0, **fields):
            return problem_record(f'new-{number}', **{'first_seen': TODAY.isoformat(), 'effort': 'M', **fields})

        statuses = ('open', 'reopened', 'fixed', 'wontfix', 'stale')
        every = [new(n, status=statuses[n % 5], effort='SML'[n % 3]) for n in range(12)]
        none = 'no problems'
        cases = (('no new problem', [], none), ('every status', every, '12 of 12 problems'),
                 ('one without', [new(0), new(1, effort='S'), new(2, effort='')], '2 of 3 problems'),
                 ('one problem', [new()], '1 of 1 problem'),
                 ('a closed one', [new(status='fixed')], '1 of 1 problem'),
                 ('a win', [new(kind='win', proposed_fix='')], none),
                 ('day 30', [new(first_seen='2026-09-05')], '1 of 1 problem'),
                 ('day 31', [new(first_seen='2026-09-04')], none))
        for name, found, count in cases:
            with self.subTest(name):
                ctx = context_of(self.home, found + bulk_problems(3))
                section = self.backlog_section(calibrate_plan.plan_lines(ctx))
                self.assertEqual(section[0], f'effort: {count} first seen in the last 30 days')

    def test_the_effort_line_takes_no_unreadable_old_or_future_date_and_no_unknown_effort(self):
        found = [problem_record('no-date', first_seen='soon', effort='S'),
                 problem_record('old-compact', first_seen='20260101', effort='S'),
                 problem_record('tomorrow', first_seen=(TODAY + timedelta(days=1)).isoformat(), effort='S'),
                 problem_record('odd-effort', first_seen=TODAY.isoformat(), effort='XL')]
        section = self.backlog_section(calibrate_plan.plan_lines(context_of(self.home, found)))
        self.assertEqual(section[0], 'effort: 0 of 1 problem first seen in the last 30 days')

    def test_the_plan_command_prints_the_backlog_between_housekeeping_and_batches(self):
        for anomaly in bulk_problems(150):
            records.write_anomaly(self.home, anomaly)
        write_anomaly_with(self.home, 'gone-quiet', first_seen='2026-09-19', last_seen='2026-09-19', effort='S')
        code, out, err = self.cli('plan')
        self.assertEqual((code, err), (0, ''))
        lines = out.splitlines()
        self.assertEqual(self.backlog_section(lines),
                         ['effort: 1 of 1 problem first seen in the last 30 days',
                          'backlog: 151 open problems, limit 150: 1 over; offer to close the 1 below as stale',
                          '- gone-quiet: score 1, last on 2026-09-19 (15 days ago); offer stale'])
        batches_at = next(n for n, line in enumerate(lines) if line.startswith('## Batches'))
        self.assertLess(lines.index('## Housekeeping'), lines.index('## Backlog'))
        self.assertLess(lines.index('## Backlog'), batches_at)


class HousekeepingCommandTest(CalibrateCase):
    def test_effort_is_set_for_several_anomalies_at_once(self):
        write_anomaly_with(self.home, 'a-one')
        write_anomaly_with(self.home, 'a-two')
        code, out, err = self.cli('effort', '--set', 'a-one=S', '--set', 'a-two=L')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual((self.anomaly('a-one').effort, self.anomaly('a-two').effort), ('S', 'L'))

    def test_a_bad_effort_or_signature_writes_nothing(self):
        write_anomaly_with(self.home, 'a-one')
        for value in ('a-one=XL', 'a-one', 'missing=S'):
            code, _, err = self.cli('effort', '--set', 'a-one=S', '--set', value)
            self.assertEqual(code, 2, value)
        self.assertEqual(self.anomaly('a-one').effort, '')

    def test_a_hand_edited_check_by_that_is_not_a_date_is_refused(self):
        path = write_experiment_anomaly(self.home, 'slow-check', check_by='2026-10-25')
        write_text(path, path.read_text(encoding='utf-8').replace('check_by: 2026-10-25', 'check_by: soon'))
        code, _, err = self.cli('effort', '--set', 'slow-check=S')
        self.assertEqual(code, 2)
        self.assertIn('check_by', err)
        self.assertEqual(self.anomaly('slow-check').effort, '')

    def test_close_marks_wontfix_and_with_stale_marks_stale(self):
        write_anomaly_with(self.home, 'lonely')
        code, out, _ = self.cli('close', '--signature', 'lonely')
        self.assertEqual(code, 0)
        self.assertEqual(self.anomaly('lonely').status, 'wontfix')
        self.assertEqual(self.cli('close', '--signature', 'lonely')[0], 2)
        write_anomaly_with(self.home, 'old-one')
        code, out, err = self.cli('close', '--signature', 'old-one', '--stale')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.anomaly('old-one').status, 'stale')

    def test_a_denied_home_write_prints_the_terminal_line_and_any_other_write_error_is_refused(self):
        """AC-26, AC-27 (D-17): errno 1, 13 and 30 are a denial; errno 28 is an ordinary error."""
        write_anomaly_with(self.home, 'lonely')
        path = records.anomaly_path(self.home, 'lonely')
        before = path.read_bytes()
        for number in (errno.EPERM, errno.EACCES, errno.EROFS, errno.ENOSPC):
            with self.subTest(errno=number), posix_terminal(), \
                    mock.patch('pathlib.Path.write_bytes', side_effect=OSError(number, 'no')):
                code, out, err = self.cli('close', '--signature', 'lonely')
            self.assertEqual(path.read_bytes(), before)
            if number == errno.ENOSPC:
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith('anomaly: '), err)
                self.assertNotIn('run in your own terminal:', out)
            else:
                self.assertEqual((code, err), (0, ''))
                line = next(l for l in out.splitlines() if l.startswith('run in your own terminal: '))
                for token in ('calibrate', 'close', 'lonely'):
                    self.assertIn(token, line)

    def test_a_close_with_a_second_target_denied_writes_nothing_and_prints_the_terminal_line(self):
        """The anomaly file and the index are two writes: the index folder (home) is denied, so neither is written."""
        write_anomaly_with(self.home, 'lonely')
        path = records.anomaly_path(self.home, 'lonely')
        before = path.read_bytes()
        index_path = self.home / constants.INDEX_FILE
        index_before = index_path.read_bytes() if index_path.exists() else None
        only_anomalies = lambda folder, kind='folder', strict=False: Path(folder) == self.home / 'anomalies'
        with posix_terminal(), mock.patch.object(files, 'writable', side_effect=only_anomalies):
            code, out, err = self.cli('close', '--signature', 'lonely')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(index_path.read_bytes() if index_path.exists() else None, index_before)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith('run in your own terminal: ')]), 1, out)
        self.assertNotIn('closed:', out)

    def test_merge_moves_the_sightings_and_closes_the_other_record(self):
        write_anomaly_with(self.home, 'keep-me', occurrences=2, impact=1,
                           sightings=['2026-10-01 · demo · s2 · two', '2026-09-20 · demo · s1 · one'])
        write_anomaly_with(self.home, 'fold-me', occurrences=1, impact=3, last_seen='2026-10-02',
                           sightings=['2026-10-02 · demo · s3 · three'])
        code, out, err = self.cli('merge', '--into', 'keep-me', '--from', 'fold-me')
        self.assertEqual((code, err), (0, ''))
        kept, folded = self.anomaly('keep-me'), self.anomaly('fold-me')
        self.assertEqual((kept.occurrences, kept.impact, kept.last_seen), (3, 3, '2026-10-02'))
        self.assertEqual(kept.sightings[0], '2026-10-02 · demo · s3 · three')
        self.assertEqual(folded.status, 'wontfix')
        self.assertIn('keep-me', dict(folded.sections)['Merged'])

    def test_merging_into_a_closed_record_is_refused(self):
        write_anomaly_with(self.home, 'closed-one', status='wontfix')
        write_anomaly_with(self.home, 'open-one', sightings=['2026-10-02 · demo · s3 · three'])
        code, _, err = self.cli('merge', '--into', 'closed-one', '--from', 'open-one')
        self.assertEqual(code, 2)
        self.assertIn('open or reopened', err)
        self.assertEqual(self.anomaly('open-one').status, 'open')


class CommitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve()
        self.repo = GitFixture(root / 'repo')
        self.home = self.repo.root / 'anomaly-home'
        self.data = root / 'data'
        self.plugin = root / 'plugin'   # an installed copy: outside the repository, so no checkout
        self.settings = root / 'settings'
        no_managed_settings(self)
        self.repo.write('README.md', 'x\n')
        write_anomaly_with(self.home, 'slow-check', category='automated-checks', impact=2, occurrences=2)
        self.repo.commit(['README.md', 'anomaly-home/anomalies/slow-check.md'], 'chore: start', TODAY)

    def test_only_the_written_home_paths_are_committed(self):
        self.repo.write('README.md', 'edited elsewhere\n')
        code, out, _ = run_cli('calibrate', 'declare', '--home', str(self.home), '--data', str(self.data),
                               '--signature', 'slow-check', '--expect', 'faster', '--metric', 'active minutes',
                               '--guard', 'rework sightings')
        self.assertEqual(code, 0)
        self.assertIn('commit: ', out)
        files = sorted(self.repo.git('show', '--name-only', '--format=', 'HEAD').split())
        self.assertEqual(files, ['anomaly-home/INDEX.md', 'anomaly-home/anomalies/slow-check.md'])
        self.assertIn('calibrate', self.repo.git('log', '-1', '--format=%s'))
        self.assertEqual(self.repo.status(), [' M README.md'])

    def test_an_addendum_is_committed_alone_in_a_commit_that_holds_only_its_file(self):
        write_text(self.plugin / '.claude-plugin' / 'plugin.json', '{"name": "anomaly"}')
        write_text(self.plugin / 'skills' / 'observe' / 'SKILL.md', '# observe\n')
        write_experiment_anomaly(self.home, 'tune-observe', target='anomaly:observe', metric='active minutes',
                                 guard='rework sightings', fixed_by='', check_by='2026-10-25',
                                 declared_on='2026-10-01')
        self.repo.write('README.md', 'edited elsewhere\n')
        code, out, err = run_cli('calibrate', 'fix', '--home', str(self.home), '--data', str(self.data),
                                 '--plugin-root', str(self.plugin), '--signature', 'tune-observe',
                                 '--addendum', 'Ask which repo before logging.',
                                 environ={'CLAUDE_CONFIG_DIR': str(self.settings)})
        self.assertEqual((code, err), (0, ''))
        self.assertNotIn('not in a git repository', out)
        addendum = 'anomaly-home/addenda/observe.md'
        [commit] = self.repo.git('log', '--format=%H', '--', addendum).split()
        self.assertEqual(self.repo.git('show', '--name-only', '--format=', commit).split(), [addendum])
        self.assertEqual(self.repo.status(), [' M README.md'])

    def test_a_revert_and_a_drop_keep_the_anomaly_commit_and_add_one_commit_holding_only_the_addenda_file(self):
        write_text(self.plugin / '.claude-plugin' / 'plugin.json', '{"name": "anomaly"}')
        cases = (('reverted-one', 'observe', dict(metric='minutes per build'),
                  ('decide', '--signature', 'reverted-one', '--result', 'revert')),
                 ('dropped-one', 'research', dict(result='keep'),
                  ('drop', 'dropped-one', '--reason', 'folded into the core text')))
        seeded = []
        for signature, name, fields, _ in cases:
            write_text(self.plugin / 'skills' / name / 'SKILL.md', f'# {name}\n')
            seed_addenda_file(self.home, self.plugin, name, signature)
            write_experiment_anomaly(self.home, signature, target=f'anomaly:{name}', guard='rework sightings',
                                     kind='build', fixed_by=f'2026-09-20 · addenda/{name}.md', check_by='2026-10-01',
                                     status='fixed', **fields)
            seeded += [f'anomaly-home/addenda/{name}.md', f'anomaly-home/anomalies/{signature}.md']
        index.write_index(self.home, TODAY)
        self.repo.commit(seeded + ['anomaly-home/INDEX.md'], 'chore: seed', TODAY)
        self.repo.write('README.md', 'edited elsewhere\n')
        # a revert reopens the anomaly, which the index shows; a drop changes nothing the index shows
        index_changes = {'reverted-one': ['anomaly-home/INDEX.md'], 'dropped-one': []}
        for signature, name, _, argv in cases:
            with self.subTest(signature):
                code, out, err = run_cli('calibrate', argv[0], '--home', str(self.home), '--data', str(self.data),
                                         '--plugin-root', str(self.plugin), *argv[1:])
                self.assertEqual((code, err), (0, ''))
                self.assertNotIn('not in a git repository', out)
                addendum, anomaly = f'anomaly-home/addenda/{name}.md', f'anomaly-home/anomalies/{signature}.md'
                addendum_commit = self.repo.git('log', '-1', '--format=%H', '--', addendum).strip()
                anomaly_commit = self.repo.git('log', '-1', '--format=%H', '--', anomaly).strip()
                self.assertEqual(self.repo.git('show', '--name-only', '--format=', addendum_commit).split(),
                                 [addendum])
                self.assertEqual(sorted(self.repo.git('show', '--name-only', '--format=', anomaly_commit).split()),
                                 sorted(index_changes[signature] + [anomaly]))
                self.assertNotEqual(addendum_commit, anomaly_commit)
                self.assertEqual(self.repo.status(), [' M README.md'])


class UsageCommandTest(CalibrateCase):
    """Judge ticket 03 (AC-16 to AC-18): `calibrate usage` prints the last 7 days of list-price dollars by model and
    keeps one `{date, usd_7d, usage_pct}` line per `--pct` in usage.jsonl in home."""

    def usage_file(self):
        return self.home / constants.USAGE_FILE

    def stored(self):
        return [json.loads(line) for line in self.usage_file().read_text(encoding='utf-8').splitlines()]

    def priced_row(self, session, day, by_model, unpriced=None):
        return metrics_row(session, day, cost_usd={'total': sum(by_model.values()), 'by_model': by_model,
                                                   'unpriced_calls_by_model': unpriced or {}})

    def write_week(self, unpriced=None):
        """4.5 dollars in the last 7 days (opus-test 3.5, sonnet-test 1.0) and 100 dollars 14 days back."""
        write_metrics_rows(self.home, [
            self.priced_row('in-1', '2026-10-03', {'opus-test': 2.0, 'sonnet-test': 1.0}, unpriced),
            self.priced_row('in-2', '2026-10-01', {'opus-test': 1.5}),
            self.priced_row('old', '2026-09-20', {'opus-test': 100.0})])

    def test_the_dollars_of_the_rows_of_the_last_7_days_are_printed_by_model(self):
        self.write_week()
        code, out, err = self.cli('usage')
        self.assertEqual((code, err), (0, ''))
        [opus] = [line for line in out.splitlines() if 'opus-test' in line]
        [sonnet] = [line for line in out.splitlines() if 'sonnet-test' in line]
        self.assertRegex(opus, r'\b3\.5')
        self.assertRegex(sonnet, r'\b1(\.0+)?\b')
        self.assertNotIn('100', out)

    def test_a_model_with_no_price_row_gets_one_line_with_its_call_count_only_when_there_is_such_a_call(self):
        self.write_week()
        plain = self.cli('usage')[1].splitlines()
        self.write_week(unpriced={'mystery-model': 7})
        code, out, err = self.cli('usage')
        self.assertEqual((code, err), (0, ''))
        [extra] = [line for line in out.splitlines() if 'mystery-model' in line]
        self.assertIn('7', extra)
        self.assertEqual([line for line in out.splitlines() if line != extra], plain)

    def test_pct_stores_the_week_in_usage_jsonl_and_a_value_outside_1_to_100_is_refused_naming_the_range(self):
        self.write_week()
        repo = GitFixture(self.home)   # home in a git repository: the usage line is committed alone
        code, out, err = self.cli('usage', '--pct', '40')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.stored(), [{'date': TODAY.isoformat(), 'usd_7d': 4.5, 'usage_pct': 40}])
        self.assertIn(f"commit: {repo.git('rev-parse', 'HEAD').strip()[:7]}", out)
        self.assertEqual(repo.git('show', '--name-only', '--format=', 'HEAD').split(), [constants.USAGE_FILE])
        for bad in ('0', '101'):
            with self.subTest(pct=bad):
                assert_cli_error(self, self.cli('usage', '--pct', bad), '1 to 100')
        self.assertEqual(len(self.stored()), 1)
        # AC-17 amended: a second --pct on the same date replaces that date's line
        code, out, err = self.cli('usage', '--pct', '45')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.stored(), [{'date': TODAY.isoformat(), 'usd_7d': 4.5, 'usage_pct': 45}])
        self.assertTrue(repo.git('log', '-1', '--format=%s').strip().endswith(' (replaced)'), out)

    def seed_usage(self, pairs):
        lines = [{'date': f'2026-09-{10 + n:02d}', 'usd_7d': usd, 'usage_pct': pct} for n, (usd, pct) in enumerate(pairs)]
        write_text(self.usage_file(), ''.join(json.dumps(line) + '\n' for line in lines))

    def test_pct_on_a_date_with_two_lines_leaves_one_line_of_that_date_and_keeps_the_lines_after_it(self):
        today, other = TODAY.isoformat(), '2026-09-01'
        write_text(self.usage_file(), ''.join(json.dumps(line) + '\n' for line in (
            {'date': today, 'usd_7d': 1.0, 'usage_pct': 10}, {'date': today, 'usd_7d': 2.0, 'usage_pct': 20},
            {'date': other, 'usd_7d': 3.0, 'usage_pct': 30})))
        self.write_week()
        code, out, err = self.cli('usage', '--pct', '40')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.stored(), [{'date': today, 'usd_7d': 4.5, 'usage_pct': 40},
                                         {'date': other, 'usd_7d': 3.0, 'usage_pct': 30}])

    def test_from_4_lines_on_the_median_dollars_per_plan_percent_is_printed(self):
        self.write_week()
        self.seed_usage([(10.0, 10), (20.0, 10), (30.0, 10)])
        self.assertNotIn('median', self.cli('usage')[1].lower())
        self.seed_usage([(10.0, 10), (20.0, 10), (30.0, 10), (40.0, 10)])
        code, out, err = self.cli('usage')
        self.assertEqual((code, err), (0, ''))
        [line] = [line for line in out.splitlines() if 'median' in line.lower()]
        self.assertRegex(line, r'\b2\.5')


class DeclareCommitTest(CalibrateCase):
    """Judge ticket 03 (AC-20): `calibrate declare` writes the `commit:` field of the experiment block."""

    def setUp(self):
        super().setUp()
        write_anomaly_with(self.home, 'slow-check', category='automated-checks', impact=2, occurrences=2,
                           target='scripts/check.sh', scope='repo:demo')

    def declared_commit(self):
        text = records.anomaly_path(self.home, 'slow-check').read_text(encoding='utf-8')
        found = re.search(r'^  commit: (\S+)\s*$', text, re.M)
        return found.group(1) if found else None

    def declare(self):
        return self.cli('declare', '--signature', 'slow-check', '--expect', 'faster', '--metric', 'active minutes',
                        '--guard', 'rework sightings')

    def test_the_plugin_checkouts_head_is_written_and_no_checkout_writes_no_commit_field(self):
        head = self.plugin_commit('skills/calibrate/SKILL.md', 'a\n', 'b\n')
        code, _, err = self.declare()
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(self.declared_commit(), head)
        write_anomaly_with(self.home, 'slow-check', category='automated-checks', impact=2, occurrences=2,
                           target='scripts/check.sh', scope='repo:demo')   # a fresh anomaly for the second run
        self.plugin = self.root / 'installed'
        write_text(self.plugin / '.claude-plugin' / 'plugin.json', '{"name": "anomaly"}')
        code, _, err = self.declare()
        self.assertEqual((code, err), (0, ''))
        self.assertIsNone(self.declared_commit())


class VerifyCommitCountTest(CalibrateCase):
    """Judge ticket 03 (AC-21): `calibrate verify` prints how many commits touched the plugin's `skills/` and
    `anomaly_loop/` since the experiment's `commit:`; the result and exit code stay as they were."""
    COUNT = r'\b\d+ commits?\b'

    def experiment(self, commit=None):
        write_experiment_anomaly(self.home, 'slow-check', metric='active minutes', guard='rework sightings',
                                 kind='build', fixed_by=FIX, check_by='2026-10-01', status='fixed')
        if commit:
            path = records.anomaly_path(self.home, 'slow-check')
            text = path.read_text(encoding='utf-8')
            write_text(path, text.replace('\n  guard: ', f'\n  commit: {commit}\n  guard: ', 1))

    def test_the_commits_to_skills_and_anomaly_loop_since_the_sha_are_counted_and_no_commit_prints_no_line(self):
        self.baseline_and_after(before_active=20, after_active=10)
        declared = self.plugin_commit('skills/calibrate/SKILL.md', 'a\n', 'b\n')
        def change(relative, text):
            path = f'plugins/anomaly/{relative}'
            self.repo.write(path, text)
            self.repo.commit([path], f'feat: {relative}', FIX_DAY)
        self.repo.git('branch', 'side')
        change('anomaly_loop/calibrate.py', '# code\n')
        change('hosts/claude/notes.md', '# notes\n')
        change('docs/reference.md', '# docs\n')
        self.repo.git('checkout', '-q', 'side')
        change('skills/calibrate/SKILL.md', 'c\n')
        self.repo.git('checkout', '-q', '-')
        # the merge differs from both parents in the counted folders, so only --no-merges keeps it out of the count
        self.repo.git('merge', '-q', '--no-ff', '-m', 'merge side', 'side', when=FIX_DAY)
        self.experiment(commit=declared)
        code, out, err = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual((code, err), (0, ''))
        [count] = [line for line in out.splitlines() if re.search(self.COUNT, line)]
        self.assertRegex(count, r'\b3 commits\b')
        self.assertIn('result: keep', out)
        for commit in (None, '0' * 40):   # no commit field, and a sha that names no commit in the checkout
            with self.subTest(commit=commit):
                self.experiment(commit=commit)
                code, out, err = self.cli('verify', '--signature', 'slow-check')
                self.assertEqual((code, err), (0, ''))
                self.assertIn('result: keep', out)
                self.assertNotRegex(out, self.COUNT)

    def test_a_declared_commit_that_is_not_an_ancestor_of_head_is_not_counted_and_says_so(self):
        """AC-21 amended: the declared commit was reset away, so it still resolves but HEAD no longer holds it."""
        self.baseline_and_after(before_active=20, after_active=10)
        declared = self.plugin_commit('skills/calibrate/SKILL.md', 'a\n', 'b\n')
        self.repo.git('reset', '-q', '--hard', 'HEAD~1')
        self.experiment(commit=declared)
        code, out, err = self.cli('verify', '--signature', 'slow-check')
        self.assertEqual((code, err), (0, ''))
        self.assertIn(f'- plugin changes since the declare ({gitrepo.short(declared)}): not counted, the commit is not an '
                      'ancestor of HEAD (a warning only)', out.splitlines())
        self.assertIn('result: keep', out)


if __name__ == '__main__':
    unittest.main()
