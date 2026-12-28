"""`anomaly trace <unit>` (ADR-0123): the stages of one work unit as one OTLP JSON trace file."""
import json
import os
import re
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from anomaly_loop import files
from anomaly_loop.constants import TICKET_TIME_FORMAT
from tests.fixtures import SID, assert_cli_error, run_cli
from tests.test_metrics import Base

UNIT = 'p1-99-example'


def stage_row(stage, started, ended, ticket=None, unit=UNIT):
    """A work-units.jsonl row on one day; `started` and `ended` are local clock texts (HH:MM) or None for a row
    without that key."""
    row = {'feature': unit, 'stage': stage, 'session': SID, 'date': '2026-10-04'}
    for key, value in (('started', started), ('ended', ended), ('ticket', ticket)):
        if value is not None:
            row[key] = value if key == 'ticket' else f'2026-10-04 {value}'
    return row


def nanos(clock, second=0):
    """The UTC nanoseconds, as decimal text, of the local minute `clock` of the rows' day."""
    moment = datetime.strptime(f'2026-10-04 {clock}', TICKET_TIME_FORMAT).replace(second=second)
    return str(int(moment.timestamp()) * 10**9)


def attributes(span):
    return {item['key']: item['value'] for item in span.get('attributes', [])}


def spans_of(document):
    return document['resourceSpans'][0]['scopeSpans'][0]['spans']


def by_path(document):
    """Each step under the names from the root down to it, such as (unit, 'ticket 01', 'build')."""
    spans = spans_of(document)
    ids = {span['spanId']: span for span in spans}

    def path(span):
        parent = span.get('parentSpanId')
        return (path(ids[parent]) if parent else ()) + (span['name'],)

    return {path(span): span for span in spans}


class TraceTest(Base):
    def setUp(self):
        super().setUp()
        self.home = self.root / 'home'
        self.data = self.root / 'data'
        self.rows_path = self.home / 'work-units.jsonl'

    def work_units(self, *rows):
        files.write_lines(self.rows_path, [files.dump(row) for row in rows])

    def two_tickets(self):
        return [stage_row('specify', '09:00', '09:20'),
                stage_row('build', '10:00', '10:30', '01'),
                stage_row('review', '10:31', '10:40', '01'),
                stage_row('build', '11:00', '11:15', '02')]

    def trace(self, unit=UNIT):
        return run_cli('trace', unit, '--home', str(self.home), '--data', str(self.data))

    def trace_file(self, unit=UNIT):
        return self.data / 'traces' / f'{unit}.json'

    def written(self, unit=UNIT):
        code, out, err = self.trace(unit)
        self.assertEqual(code, 0, (out, err))
        return json.loads(self.trace_file(unit).read_bytes())

    def assert_printed(self, counts, unit=UNIT):
        code, out, err = self.trace(unit)
        self.assertEqual(code, 0, (out, err))
        lines = out.splitlines()
        self.assertEqual(len(lines), 2, out)
        self.assertEqual(lines[0], f'trace {unit}: {counts}')
        self.assertTrue(lines[1].startswith('file: '), out)
        self.assertEqual(Path(lines[1].removeprefix('file: ')).resolve(), self.trace_file(unit).resolve())

    def assert_no_file(self):
        self.assertEqual([path for path in self.root.rglob('*.json*') if path != self.rows_path], [])

    def test_the_file_is_one_trace_of_unit_tickets_and_stages(self):
        self.work_units(*self.two_tickets(), stage_row('build', '08:00', '08:05', '01', unit='p1-98-other'))
        document = self.written()
        steps = by_path(document)
        self.assertEqual(sorted(steps), sorted([
            (UNIT,), (UNIT, 'specify'), (UNIT, 'ticket 01'), (UNIT, 'ticket 01', 'build'),
            (UNIT, 'ticket 01', 'review'), (UNIT, 'ticket 02'), (UNIT, 'ticket 02', 'build')]))
        self.assertEqual(len(spans_of(document)), 7)
        self.assertEqual(attributes(steps[(UNIT,)])['anomaly.unit'], {'stringValue': UNIT})
        self.assertEqual(attributes(steps[(UNIT, 'ticket 01')])['anomaly.ticket'], {'stringValue': '01'})
        self.assertEqual(attributes(steps[(UNIT, 'ticket 01', 'build')])['anomaly.stage'], {'stringValue': 'build'})

        self.assertEqual(list(document), ['resourceSpans'])
        [resource] = document['resourceSpans']
        self.assertEqual(resource['resource'],
                         {'attributes': [{'key': 'service.name', 'value': {'stringValue': 'anomaly'}}]})
        [scope] = resource['scopeSpans']
        self.assertEqual(scope['scope'], {'name': 'anomaly'})
        [trace_id] = {span['traceId'] for span in scope['spans']}
        self.assertRegex(trace_id, re.compile(r'\A[0-9a-f]{32}\Z'))
        self.assertEqual(len({span['spanId'] for span in scope['spans']}), 7)
        for span in scope['spans']:
            self.assertRegex(span['spanId'], re.compile(r'\A[0-9a-f]{16}\Z'))
            self.assertEqual(span['kind'], 1)
            self.assertNotIn('status', span)
        self.assertNotIn('parentSpanId', steps[(UNIT,)])
        self.assertEqual(self.trace_file().read_bytes(),
                         (json.dumps(document, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))

    def test_step_times_come_from_the_recorded_minutes(self):
        self.work_units(
            stage_row('specify', None, '09:20'),
            stage_row('review', '10:31', '10:31', '01'),
            stage_row('build', '10:00', '10:45', '01'),
            stage_row('check', '10:20', '10:25', '01'),
            {**stage_row('retro', None, '09:40'), 'started': 'later'},
            stage_row('verify', '12:00', None, '01'),
            {**stage_row('ship', '12:00', None, '01'), 'ended': 'later'},
            stage_row('observe', '13:00', '12:59', '01'))
        steps = by_path(self.written())
        times = {path: (span['startTimeUnixNano'], span['endTimeUnixNano']) for path, span in steps.items()}
        self.assertEqual(times, {
            (UNIT,): (nanos('09:20'), nanos('10:45', 59)),
            (UNIT, 'specify'): (nanos('09:20'), nanos('09:20', 59)),
            (UNIT, 'retro'): (nanos('09:40'), nanos('09:40', 59)),
            (UNIT, 'ticket 01'): (nanos('10:00'), nanos('10:45', 59)),
            (UNIT, 'ticket 01', 'build'): (nanos('10:00'), nanos('10:45', 59)),
            (UNIT, 'ticket 01', 'check'): (nanos('10:20'), nanos('10:25', 59)),
            (UNIT, 'ticket 01', 'review'): (nanos('10:31'), nanos('10:31', 59))})
        self.assertEqual(attributes(steps[(UNIT, 'retro')])['anomaly.no_start'], {'boolValue': True})
        self.assertEqual(attributes(steps[(UNIT, 'specify')])['anomaly.no_start'], {'boolValue': True})
        self.assertNotEqual(attributes(steps[(UNIT, 'ticket 01', 'build')]).get('anomaly.no_start'),
                            {'boolValue': True})

    def test_two_equal_rows_are_two_steps_with_their_own_ids(self):
        row = stage_row('review', '10:31', '10:40', '01')
        self.work_units(row, row)
        spans = spans_of(self.written())
        self.assertEqual(len(spans), 4)
        self.assertEqual(len({span['spanId'] for span in spans}), 4)

    @unittest.skipUnless(hasattr(time, 'tzset'), 'no tzset on this platform')
    def test_step_times_are_utc_in_a_zone_that_is_not_utc(self):
        self.addCleanup(time.tzset)
        zone = mock.patch.dict(os.environ, {'TZ': 'JST-9'})
        zone.start()
        self.addCleanup(zone.stop)
        time.tzset()
        self.work_units(stage_row('build', '10:00', '10:30'))
        span = spans_of(self.written())[0]
        self.assertEqual((span['startTimeUnixNano'], span['endTimeUnixNano']),
                         ('1791075600000000000', '1791077459000000000'))

    def test_the_command_prints_the_counts_and_the_file(self):
        self.work_units(*self.two_tickets())
        self.assert_printed('2 tickets, 4 stages, 0 subagents')

    def test_one_ticket_and_one_stage_are_counted_in_the_singular(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'))
        self.assert_printed('1 ticket, 1 stage, 0 subagents')

    def test_an_adhoc_unit_has_its_stages_below_the_unit(self):
        self.work_units(stage_row('build', '10:00', '10:30'), stage_row('review', '10:31', '10:40'))
        self.assert_printed('0 tickets, 2 stages, 0 subagents')
        self.assertEqual(sorted(by_path(json.loads(self.trace_file().read_bytes()))),
                         [(UNIT,), (UNIT, 'build'), (UNIT, 'review')])

    def test_a_broken_line_is_skipped(self):
        no_stage = stage_row('build', '11:00', '11:10', '01')
        del no_stage['stage']
        files.write_lines(self.rows_path, [files.dump(stage_row('build', '10:00', '10:30', '01')), '{"feature": ',
                                           files.dump(no_stage),
                                           files.dump(stage_row(5, '11:00', '11:10', '01')),
                                           files.dump(stage_row('build', '11:00', '11:10', ['02'])),
                                           files.dump(stage_row('build', '11:00', '11:10', 3)),
                                           files.dump(stage_row('review', '10:31', '10:40', '01'))])
        self.assert_printed('1 ticket, 2 stages, 0 subagents')

    def test_a_unit_with_no_stage_to_show_is_an_error(self):
        self.work_units(stage_row('build', '10:00', None, '01', unit='p1-98-open'),
                        stage_row('build', '10:00', '09:00', '02', unit='p1-98-open'))
        for unit in (UNIT, 'p1-98-open'):
            with self.subTest(unit=unit):
                assert_cli_error(self, self.trace(unit), f'anomaly: trace: no recorded stages for {unit}')
                self.assert_no_file()

    def test_a_unit_name_that_cannot_be_a_file_name_is_refused(self):
        for unit, fragment in (('a:b', 'must not hold ":"'), ('a b', 'must be one word'),
                               ('../escaped', 'must be one word')):
            with self.subTest(unit=unit):
                self.work_units(stage_row('build', '10:00', '10:30', '01', unit=unit))
                assert_cli_error(self, self.trace(unit), fragment)
                self.assert_no_file()

    def test_rows_that_are_not_utf8_are_an_error(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'))
        self.rows_path.write_bytes(self.rows_path.read_bytes() + b'\xff\n')
        assert_cli_error(self, self.trace(), 'not UTF-8')
        self.assert_no_file()

    def test_two_runs_on_the_same_data_write_the_same_bytes(self):
        self.work_units(*self.two_tickets())
        self.written()
        first = self.trace_file().read_bytes()
        self.written()
        self.assertEqual(self.trace_file().read_bytes(), first)

    def test_a_run_with_one_more_stage_replaces_the_file_under_a_new_trace_id(self):
        real = os.replace
        renamed = []

        def observe(source, target, *args, **kwargs):
            if Path(target).name == f'{UNIT}.json':
                renamed.append((Path(source), Path(target)))
            return real(source, target, *args, **kwargs)

        with mock.patch('os.replace', observe):
            self.work_units(*self.two_tickets())
            first = self.written()
            self.work_units(*self.two_tickets(), stage_row('review', '11:16', '11:20', '02'))
            second = self.written()
        self.assertNotEqual(spans_of(second)[0]['traceId'], spans_of(first)[0]['traceId'])
        self.assertEqual(len(spans_of(second)), len(spans_of(first)) + 1)
        self.assertEqual(len(renamed), 2, renamed)
        self.assertNotEqual(renamed[0][0].name, renamed[1][0].name)
        for source, target in renamed:
            self.assertEqual(source.parent.resolve(), target.parent.resolve())
        self.assertEqual(os.listdir(self.data / 'traces'), [f'{UNIT}.json'])


if __name__ == '__main__':
    unittest.main()
