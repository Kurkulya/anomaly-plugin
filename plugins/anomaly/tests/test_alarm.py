import re
import tempfile
import unittest
from datetime import date
from pathlib import Path

from anomaly_loop import records
from tests.fixtures import (context, metrics_row, write_anomaly_with, write_build_skills_profile,
                            write_experiment_anomaly, write_metrics_rows)

TODAY = date(2026, 10, 4)
HEADING = '## Quality alarms: last 7 days vs the 28 before (sightings per session, a rise only)'
DAY = r'\d{4}-\d{2}-\d{2}'
REVERT = r'\(calibrate: pick which to revert\)'


class AlarmCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / 'home'
        write_build_skills_profile(self.home)
        self.rows = []

    def section(self):
        from anomaly_loop import alarm
        write_metrics_rows(self.home, self.rows)
        return alarm.quality_alarm_section(context(self.home, today=TODAY))

    def build_rise(self, before=10, after=6, before_seen=1, after_seen=4, category='rework'):
        """`before` build sessions in the 28 days before the last 7, `after` in the last 7; the first
        `before_seen` and `after_seen` of them each have one sighting of `category`."""
        lines = [records.sighting_line('2026-08-30', 'demo', 'older', 'it happened')]   # the backlog covers the window
        for side, count, seen, start, per_day in (('b', before, before_seen, date(2026, 9, 1), 3 if before > 28 else 1),
                                                  ('a', after, after_seen, date(2026, 9, 28), 1)):
            for number in range(count):
                day = date.fromordinal(start.toordinal() + number // per_day).isoformat()
                self.rows.append(metrics_row(f'{side}{number}', day, skills=['implement']))
                if number < seen:
                    lines.append(records.sighting_line(day, 'demo', f'{side}{number}', 'it happened again'))
        write_anomaly_with(self.home, f'{category}-seen', category=category, sightings=lines)

    def candidate(self, signature, fix_day, kind='build', guard='rework sightings', **fields):
        return write_experiment_anomaly(self.home, signature, kind=kind, guard=guard,
                                        fixed_by=f'{fix_day} · abc1234', **fields)


class AlarmSectionTest(AlarmCase):
    def test_without_a_candidate_there_is_no_section(self):
        self.build_rise()
        self.assertEqual(self.section(), [])

    def test_with_a_candidate_the_section_opens_with_its_heading(self):
        self.build_rise()
        self.candidate('fix-one', '2026-10-01')
        self.assertEqual(self.section()[0], HEADING)

    def test_a_real_rise_with_enough_sightings_is_a_full_alarm_line(self):
        self.build_rise()
        self.candidate('fix-one', '2026-10-01')
        self.candidate('fix-two', '2026-10-02')
        lines = self.section()
        self.assertRegex(lines[1], '^' + (
            r'- rework sightings, build: 0\.1 \(n=10\) → 0\.67 \(n=6\) since 2026-09-28, \+567%; '
            r'\d+% of random splits rise this much → alarm; 4 sightings; '
            rf'2 experiments landed since {DAY}: fix-one, fix-two {REVERT}') + '$')
        self.assertFalse([line for line in lines if line.startswith('- late-catch sightings, build:')])
        self.assertFalse([line for line in lines if 'all named' in line])

    def test_the_names_are_the_candidates_of_the_kind_or_of_none_guarded_first_then_earliest_fix(self):
        self.build_rise()
        for signature, fix_day, fields in (
                ('gamma-fix', '2026-09-25', {}), ('delta-fix', '2026-09-26', {}), ('zeta-fix', '2026-09-27', {}),
                ('batch-one', '2026-10-01', {'batch': 'b1'}), ('batch-two', '2026-10-01', {'batch': 'b1'}),
                ('beta-fix', '2026-10-02', {'kind': ''}),
                ('alpha-fix', '2026-09-22', {'guard': 'late-catch sightings'}),
                ('old-fix', '2026-09-19', {}), ('config-fix', '2026-10-01', {'kind': 'config'}),
                ('undone-fix', '2026-09-24', {'result': 'revert'})):
            self.candidate(signature, fix_day, **fields)
        lines = self.section()
        at = next(n for n, line in enumerate(lines) if line.startswith('- rework sightings, build:'))
        self.assertRegex(lines[at], rf'; 6 experiments landed since {DAY}: gamma-fix, delta-fix, zeta-fix, \+3 {REVERT}$')
        self.assertEqual(lines[at + 1], '  all named: gamma-fix, delta-fix, zeta-fix, batch-one, beta-fix, alpha-fix')
        for left_out in ('old-fix', 'config-fix', 'undone-fix'):
            self.assertNotIn(left_out, lines[at] + lines[at + 1])

    def test_a_real_rise_by_fewer_than_2_sightings_is_a_thin_line(self):
        self.build_rise(before=60, after=5, before_seen=0, after_seen=1)
        for signature in ('fix-one', 'fix-two', 'fix-three', 'fix-four'):
            self.candidate(signature, '2026-10-01')
        self.assertFalse([line for line in self.section() if 'all named' in line])
        line = next(line for line in self.section() if line.startswith('- rework sightings, build:'))
        self.assertRegex(line, r'^- rework sightings, build: 0 \(n=60\) → 0\.2 \(n=5\) since 2026-09-28, from 0; '
                               r'\d+% of random splits rise this much → thin')
        self.assertTrue(line.endswith('→ thin: rose by fewer than 2 sightings'), line)
        self.assertNotIn('alarm', line)

    def test_the_other_lines_fold_by_reason_in_the_order_quiet_cannot_judge_not_tested(self):
        self.build_rise()
        config = str(self.root / 'user-config' / 'x')
        self.rows += [metrics_row(f'c{n}', '2026-09-10' if n < 3 else '2026-09-29', cwd=config) for n in range(5)]
        self.rows.append(metrics_row('p1', '2026-09-10', skills=['interview']))
        self.candidate('fix-one', '2026-10-01')
        self.candidate('config-fix', '2026-10-01', kind='config')
        lines = self.section()
        self.assertEqual(lines[2:4], [
            '- quiet: late-catch sightings (build)',
            '- cannot judge, fewer than 5 sessions on a side: rework sightings (config), late-catch sightings (config)'])
        self.assertRegex(lines[4], rf'^- not tested, no experiment of the kind landed since {DAY}: plan$')
        self.assertEqual(len(lines), 5)


if __name__ == '__main__':
    unittest.main()
