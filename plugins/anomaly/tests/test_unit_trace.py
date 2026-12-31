"""`anomaly trace <unit>` (ADR-0123): the stages of one work unit as one OTLP JSON trace file."""
import contextlib
import json
import os
import re
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from anomaly_loop import files
from anomaly_loop.constants import TICKET_TIME_FORMAT
from anomaly_loop.hosts.claude import transcript_runs
from tests.fixtures import SID, assert_cli_error, assistant, result, run_cli, user, write_jsonl
from tests.test_metrics import Base

UNIT = 'p1-99-example'
OTHER_UNIT = 'p1-98-other'
SID2 = '22222222-aaaa-bbbb-cccc-000000000002'
OPUS = 'claude-opus-5-6'       # per million: input 4, 5-minute cache write 5, cache read 0.2, output 20
SONNET = 'claude-sonnet-5-6'   # per million: input 2, output 10
MISSING_ONE = 'missing: transcripts of 1 of 1 session; their stages have no subagents'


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


def utc(clock, second=0):
    """The transcript time (ISO `…Z`) of the second `second` of the local minute `clock` of the rows' day."""
    moment = datetime.fromtimestamp(int(nanos(clock)) // 10**9 + second, timezone.utc)
    return moment.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'


def task(clock, text='work', second=0, **extra):
    return user(utc(clock, second), text, **extra)


def reply(clock, msg_id, second=0, model=OPUS, inp=10000, out=1000, cache_read=0, cache_write=0, **kwargs):
    """One model call; with the default model and tokens it costs $0.06."""
    return assistant(utc(clock, second), msg_id, model=model, inp=inp, out=out, cache_read=cache_read,
                     cache_write=cache_write, **kwargs)


def ticket_path(number, unit=UNIT):
    return f'/w/.anomaly/{unit}/tickets/{number}-work.md'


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

    def trace(self, unit=UNIT, *options):
        return run_cli('trace', unit, '--home', str(self.home), '--data', str(self.data), *options,
                       environ={'ANOMALY_PROJECTS': str(self.projects)})

    def agent(self, name, agent_type, entries, sid=SID, **meta):
        self.subagent(f'agent-{name}', entries, {'agentType': agent_type, **meta}, sid=sid)

    def one_run(self, name, agent_type, clock, text='work', second=0, sid=SID, **meta):
        """An agent with one run of one $0.06 call, from `clock` to 30 seconds later."""
        entries = [task(clock, text, second), reply(clock, f'm-{name}', second + 30)]
        self.agent(name, agent_type, entries, sid=sid, **meta)

    def assert_totals(self, step, tokens, dollars):
        """`tokens` are (input with cache, output, cache read)."""
        found = attributes(step)
        self.assertEqual(tuple(found.get(f'anomaly.{kind}_tokens') for kind in ('input', 'output', 'cache_read')),
                         tuple({'intValue': str(count)} for count in tokens), step['name'])
        self.assertAlmostEqual(found['anomaly.cost_usd']['doubleValue'], dollars, msg=step['name'])

    def trace_file(self, unit=UNIT):
        return self.data / 'traces' / f'{unit}.json'

    def written(self, unit=UNIT, *options):
        code, out, err = self.trace(unit, *options)
        self.assertEqual(code, 0, (out, err))
        return json.loads(self.trace_file(unit).read_bytes())

    def assert_printed(self, counts, missing=MISSING_ONE, unit=UNIT, options=(), estimated=None):
        code, out, err = self.trace(unit, *options)
        self.assertEqual(code, 0, (out, err))
        lines = out.splitlines()
        after = [line for line in (estimated, missing) if line]
        self.assertEqual(len(lines), 2 + len(after), out)
        self.assertEqual(lines[0], f'trace {unit}: {counts}')
        self.assertEqual(lines[2:], after)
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
        row = stage_row('build', '10:31', '10:40', '01')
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

    def test_a_failed_replace_keeps_the_old_file_and_leaves_no_temporary_file(self):
        self.work_units(*self.two_tickets())
        self.written()
        first = self.trace_file().read_bytes()
        self.work_units(*self.two_tickets(), stage_row('review', '11:16', '11:20', '02'))
        held = mock.patch('os.replace', side_effect=PermissionError('the file is held'))
        with held:
            assert_cli_error(self, self.trace(), 'the file is held')
        self.assertEqual(self.trace_file().read_bytes(), first)
        self.assertEqual(os.listdir(self.data / 'traces'), [f'{UNIT}.json'])

        with self.subTest(case='the temporary file cannot be removed either'):
            with held, mock.patch.object(Path, 'unlink', side_effect=OSError('cannot remove')):
                assert_cli_error(self, self.trace(), 'the file is held')

    def test_the_command_prints_the_agents_and_the_dollars(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'), stage_row('verify', '10:40', None, '01'))
        self.session([task('09:00')])
        self.agent('a1', 'general-purpose', [task('10:01'), reply('10:02', 'm1'),
                                             task('10:05'), reply('10:06', 'm2')])
        self.one_run('a2', 'general-purpose', '10:10')
        self.assert_printed('1 ticket, 1 stage, 2 subagents · $0.18', missing=None)

    def test_an_adhoc_unit_counts_one_subagent_in_the_singular(self):
        self.work_units(stage_row('build', '10:00', '10:30'))
        self.session([task('09:00')])
        self.one_run('a1', 'general-purpose', '10:10')
        self.assert_printed('0 tickets, 1 stage, 1 subagent · $0.06', missing=None)
        self.assertIn((UNIT, 'build', 'general-purpose #1'), by_path(json.loads(self.trace_file().read_bytes())))

    def test_an_agent_run_has_its_model_tokens_and_dollars(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'))
        self.session([task('09:00')])
        self.agent('a1', 'general-purpose', [
            task('10:01'), reply('10:02', 'm1', inp=1000, out=200, cache_read=3000, cache_write=400),
            reply('10:03', 'm2', model=SONNET, inp=1000, out=200)])
        run = by_path(self.written())[(UNIT, 'ticket 01', 'build', 'general-purpose #1')]
        found = attributes(run)
        self.assertAlmostEqual(found.pop('anomaly.cost_usd')['doubleValue'], 0.0146)
        self.assertEqual(found, {
            'gen_ai.operation.name': {'stringValue': 'invoke_agent'},
            'gen_ai.agent.name': {'stringValue': 'general-purpose'},
            'gen_ai.agent.id': {'stringValue': 'a1'},
            'gen_ai.request.model': {'stringValue': OPUS},
            'gen_ai.usage.input_tokens': {'intValue': '5400'},
            'gen_ai.usage.output_tokens': {'intValue': '400'},
            'gen_ai.usage.cache_read.input_tokens': {'intValue': '3000'}})

    def test_each_message_to_an_agent_starts_a_run_numbered_by_start_time(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'))
        self.session([task('09:00')])
        self.agent('a1', 'general-purpose', [task('10:05'), reply('10:06', 'm1')])
        self.agent('a2', 'general-purpose', [
            task('10:01'), reply('10:02', 'm2', tools=[('t1', 'Read', {})]), result(utc('10:03'), 't1', 'text'),
            reply('10:04', 'm3'), task('10:10', 'and more', isMeta=True), reply('10:12', 'm4')])
        self.one_run('a3', 'other-type', '10:03')
        steps = by_path(self.written())
        below = (UNIT, 'ticket 01', 'build')
        runs = {path[-1]: (attributes(span)['gen_ai.agent.id']['stringValue'], span['startTimeUnixNano'],
                           span['endTimeUnixNano'])
                for path, span in steps.items() if path[:3] == below and len(path) == 4}
        self.assertEqual(runs, {
            'general-purpose #1': ('a2', nanos('10:01'), nanos('10:04')),
            'general-purpose #2': ('a1', nanos('10:05'), nanos('10:06')),
            'general-purpose #3': ('a2', nanos('10:10'), nanos('10:12')),
            'other-type #1': ('a3', nanos('10:03'), nanos('10:03', 30))})

    def test_old_entries_reminders_results_and_summaries_start_no_run(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'))
        self.session([task('09:00')])
        self.agent('a1', 'general-purpose', [
            {'type': 'attachment', 'timestamp': utc('10:00')}, reply('10:01', 'm0'),
            task('10:05'), task('10:05', 'reminder', 1), task('10:05', 'reminder', 2, isMeta=True),
            reply('10:06', 'm1', tools=[('t1', 'Read', {})]), result(utc('10:07'), 't1', 'text'),
            task('10:07', 'skill text', 30, isMeta=True, sourceToolUseID='t1'),
            task('10:08', 'summary', isCompactSummary=True), reply('10:09', 'm2')])
        steps = by_path(self.written())
        runs = [span for path, span in steps.items() if len(path) == 4]
        self.assertEqual([(span['name'], span['startTimeUnixNano'], span['endTimeUnixNano']) for span in runs],
                         [('general-purpose #1', nanos('10:05'), nanos('10:09'))])
        self.assert_totals(steps[(UNIT,)], (20000, 2000, 0), 0.12)

    def test_an_interrupt_marker_starts_no_run(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'))
        self.session([task('09:00')])
        self.agent('a1', 'general-purpose', [
            task('10:05'), reply('10:06', 'm1'), task('10:08', '[Request interrupted by user]'),
            task('10:10', 'go on'), reply('10:11', 'm2')])
        steps = by_path(self.written())
        runs = [span for path, span in steps.items() if len(path) == 4]
        self.assertEqual([span['startTimeUnixNano'] for span in runs], [nanos('10:05'), nanos('10:10')])

    def test_the_ticket_of_a_run_comes_from_the_first_messages(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'), stage_row('build', '10:00', '10:40', '02'))
        self.session([task('09:00')])
        several = f'Read {ticket_path("02")} and {ticket_path("01")}'
        self.one_run('a1', 'ticket-line', '10:01', f'Ticket: {ticket_path("02")}\nAlso read {ticket_path("01")}')
        self.one_run('a2', 'one-path', '10:02', f'Read {ticket_path("02")}, then {ticket_path("02")} again')
        self.one_run('a3', 'parent', '10:03', f'Ticket: {ticket_path("02")}')
        self.one_run('a4', 'child', '10:04', several, parentAgentId='a3')
        self.one_run('a5', 'grandchild', '10:05', parentAgentId='a4')
        self.one_run('a6', 'own-path', '10:06', f'Read {ticket_path("01")}', parentAgentId='a3')
        self.one_run('a7', 'several-paths', '10:07', several)
        self.one_run('a8', 'relative-line', '10:08',
                     f'Ticket: .anomaly/{UNIT}/tickets/02-work.md\nAlso read {ticket_path("01")}')
        self.one_run('a9', 'spaced-line', '10:09',
                     f'Ticket: /w/my work/.anomaly/{UNIT}/tickets/02-work.md\nAlso read {ticket_path("01")}')
        found = sorted(path for path in by_path(self.written()) if len(path) == 4)
        self.assertEqual(found, sorted([
            *((UNIT, 'ticket 02', 'build', f'{name} #1')
              for name in ('ticket-line', 'one-path', 'parent', 'child', 'grandchild', 'relative-line',
                           'spaced-line')),
            (UNIT, 'ticket 01', 'build', 'own-path #1'),
            (UNIT, 'ticket 01', 'build', 'several-paths #1')]))

    def test_a_run_of_another_unit_is_left_out(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'))
        self.session([task('09:00')])
        self.one_run('a1', 'general-purpose', '10:01')
        self.one_run('a2', 'other-unit', '10:02', f'Ticket: {ticket_path("01", OTHER_UNIT)}')
        self.one_run('a3', 'below-it', '10:03', parentAgentId='a2')
        self.assert_printed('1 ticket, 1 stage, 1 subagent · $0.06', missing=None)
        names = [span['name'] for span in spans_of(json.loads(self.trace_file().read_bytes()))]
        self.assertEqual(names, [UNIT, 'ticket 01', 'build', 'general-purpose #1'])

    def test_a_run_that_no_stage_of_its_ticket_holds_is_below_the_ticket(self):
        self.work_units(stage_row('specify', '09:00', '12:00'), stage_row('build', '10:00', '10:30', '01'))
        self.session([task('09:00')])
        self.one_run('a1', 'late', '11:00', f'Ticket: {ticket_path("01")}')
        self.one_run('a2', 'no-stage-row', '10:05', f'Ticket: {ticket_path("07")}')
        steps = by_path(self.written())
        self.assertIn((UNIT, 'ticket 01', 'late #1'), steps)
        self.assertIn((UNIT, 'ticket 07', 'no-stage-row #1'), steps)
        self.assertEqual(attributes(steps[(UNIT, 'ticket 07')])['anomaly.ticket'], {'stringValue': '07'})
        ticket = steps[(UNIT, 'ticket 01')]
        self.assertEqual((ticket['startTimeUnixNano'], ticket['endTimeUnixNano']),
                         (nanos('10:00'), nanos('11:00', 30)))
        self.assert_totals(ticket, (10000, 1000, 0), 0.06)

    def test_a_run_with_no_path_goes_to_the_shortest_stage_of_its_kind(self):
        self.work_units(
            stage_row('build', '10:00', '10:40', '01'), stage_row('check', '10:00', '10:10', '01'),
            stage_row('review', '10:00', '10:30', '01'), stage_row('review', '10:00', '10:05', '02'))
        self.session([task('09:00')])
        self.one_run('a1', 'anomaly:code', '10:05', second=59.5)
        self.one_run('a2', 'anomaly:code', '10:08')
        self.one_run('a3', 'general-purpose', '10:02')
        self.one_run('a4', 'anomaly:code', '10:03', f'Ticket: {ticket_path("01")}')
        steps = by_path(self.written())
        found = {attributes(span)['gen_ai.agent.id']['stringValue']: path[1:3]
                 for path, span in steps.items() if len(path) == 4}
        self.assertEqual(found, {'a1': ('ticket 02', 'review'), 'a2': ('ticket 01', 'review'),
                                 'a3': ('ticket 01', 'check'), 'a4': ('ticket 01', 'review')})

    def test_of_two_stages_of_equal_length_the_later_start_then_the_first_line_wins(self):
        self.work_units(
            stage_row('build', '10:00', '10:20', '01'), stage_row('check', '10:05', '10:25', '02'),
            stage_row('build', '11:05', '11:25', '03'), stage_row('check', '11:00', '11:20', '04'),
            stage_row('build', '12:00', '12:20', '05'), stage_row('check', '12:00', '12:20', '06'))
        self.session([task('09:00')])
        self.one_run('a1', 'first', '10:10')
        self.one_run('a2', 'second', '11:10')
        self.one_run('a3', 'third', '12:10')
        found = sorted(path for path in by_path(self.written()) if len(path) == 4)
        self.assertEqual(found, [(UNIT, 'ticket 02', 'check', 'first #1'), (UNIT, 'ticket 03', 'build', 'second #1'),
                                 (UNIT, 'ticket 05', 'build', 'third #1')])

    def test_a_run_outside_every_stage_needs_a_session_of_this_unit_only(self):
        self.work_units(stage_row('build', '10:00', '10:30'),
                        {**stage_row('review', '10:31', '10:40'), 'session': SID2},
                        {**stage_row('build', '13:00', '13:10', unit=OTHER_UNIT), 'session': SID2})
        self.session([task('09:00')])
        self.session([task('09:00')], sid=SID2)
        self.one_run('a1', 'own-session', '11:00')
        self.one_run('a2', 'anomaly:fix', '11:00', sid=SID2)
        self.assert_printed('0 tickets, 2 stages, 1 subagent · $0.06', missing=None)
        steps = by_path(json.loads(self.trace_file().read_bytes()))
        self.assertEqual(sorted(steps), [(UNIT,), (UNIT, 'build'), (UNIT, 'own-session #1'), (UNIT, 'review')])
        self.assertEqual(steps[(UNIT,)]['endTimeUnixNano'], nanos('11:00', 30))

    def test_a_reviewer_run_in_a_stage_that_is_no_review_is_below_the_unit_in_a_shared_session(self):
        self.work_units(stage_row('build', '10:00', '10:30'), stage_row('build', '13:00', '13:10', unit=OTHER_UNIT))
        self.session([task('09:00')])
        self.one_run('a1', 'anomaly:code', '10:05')
        self.one_run('a2', 'anomaly:code', '11:00')
        self.assert_printed('0 tickets, 1 stage, 1 subagent · $0.06', missing=None)
        steps = by_path(json.loads(self.trace_file().read_bytes()))
        self.assertEqual(sorted(steps), [(UNIT,), (UNIT, 'anomaly:code #1'), (UNIT, 'build')])
        self.assertEqual(attributes(steps[(UNIT, 'anomaly:code #1')])['gen_ai.agent.id'], {'stringValue': 'a1'})
        self.assert_totals(steps[(UNIT,)], (10000, 1000, 0), 0.06)

    def test_stages_tickets_and_the_unit_add_up_runs_and_main_window_calls(self):
        self.work_units(
            stage_row('build', '10:00', '10:30', '01'), stage_row('review', '10:31', '10:40', '01'),
            stage_row('verify', '12:00', '12:10', '01'), stage_row('review', '10:12', '10:14', unit=OTHER_UNIT))
        self.session([
            task('10:05'), reply('10:05', 'in-build', 10), reply('10:05', 'in-build', 20),
            task('10:13'), reply('10:13', 'in-the-other-unit', 10),
            task('10:30', second=50), reply('10:31', 'started-in-build', 10),
            task('10:35'), reply('10:36', 'in-review'),
            task('11:00'), reply('11:00', 'outside', 10)])
        self.agent('a1', 'general-purpose', [
            task('10:02', f'Ticket: {ticket_path("01")}'),
            reply('10:03', 'm1', inp=1000, out=200, cache_read=3000, cache_write=400)])
        steps = by_path(self.written())
        self.assert_totals(steps[(UNIT, 'ticket 01', 'build')], (24400, 2200, 3000), 0.1306)
        self.assert_totals(steps[(UNIT, 'ticket 01', 'review')], (10000, 1000, 0), 0.06)
        self.assert_totals(steps[(UNIT, 'ticket 01')], (34400, 3200, 3000), 0.1906)
        self.assert_totals(steps[(UNIT,)], (34400, 3200, 3000), 0.1906)
        self.assertEqual(attributes(steps[(UNIT, 'ticket 01', 'verify')]), {'anomaly.stage': {'stringValue': 'verify'}})

    def test_a_call_counts_once_when_two_equal_rows_hold_it(self):
        row = stage_row('build', '10:00', '10:30', '01')
        self.work_units(row, row)
        self.session([task('10:05'), reply('10:06', 'm1')])
        spans = spans_of(self.written())
        stages = [attributes(span) for span in spans if span['name'] == 'build']
        self.assertEqual(sum('anomaly.cost_usd' in found for found in stages), 1, stages)
        self.assert_totals(spans[0], (10000, 1000, 0), 0.06)

    def test_a_missing_transcript_keeps_the_stages_and_says_at_least(self):
        self.work_units(
            stage_row('build', '10:00', '10:30', '01'), stage_row('review', '10:31', '10:40', '01'),
            {**stage_row('build', '11:00', '11:15', '02'), 'session': SID2},
            {**stage_row('build', '12:00', '12:15', unit=OTHER_UNIT), 'session': 'not-of-this-unit'})
        self.session([task('10:05'), reply('10:06', 'm1')])
        self.assert_printed('2 tickets, 3 stages, 0 subagents · at least $0.06',
                            missing='missing: transcripts of 1 of 2 sessions; their stages have no subagents')
        self.assertIn((UNIT, 'ticket 02', 'build'), by_path(json.loads(self.trace_file().read_bytes())))

    def test_a_transcript_that_cannot_be_read_leaves_the_other_sessions(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'),
                        {**stage_row('build', '11:00', '11:15', '02'), 'session': SID2})
        self.session([task('10:05'), reply('10:06', 'm1')])
        self.session([task('11:05'), reply('11:06', 'm2')], sid=SID2)
        real = transcript_runs.session_runs

        def fail_for_the_first(main, subs):
            if main.stem == SID:
                raise OSError('unreadable')
            return real(main, subs)

        with mock.patch.object(transcript_runs, 'session_runs', fail_for_the_first):
            self.assert_printed('2 tickets, 2 stages, 0 subagents · at least $0.06',
                                missing='missing: transcripts of 1 of 2 sessions; their stages have no subagents')

    def test_a_host_with_no_transcript_reader_shows_the_stages_only(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'))
        self.session([task('10:05'), reply('10:06', 'm1')])
        self.one_run('a1', 'general-purpose', '10:10')
        self.assert_printed('1 ticket, 1 stage, 0 subagents', options=('--host', 'codex'))
        self.assertEqual(len(spans_of(json.loads(self.trace_file().read_bytes()))), 3)

    def test_a_call_with_no_price_makes_the_amount_at_least(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'))
        self.session([task('10:05'), reply('10:06', 'm1')])
        self.agent('a1', 'general-purpose', [task('10:10'), reply('10:11', 'm2', model='claude-unknown-1')])
        self.assert_printed('1 ticket, 1 stage, 1 subagent · at least $0.06', missing=None)
        steps = by_path(json.loads(self.trace_file().read_bytes()))
        run = attributes(steps[(UNIT, 'ticket 01', 'build', 'general-purpose #1')])
        self.assertNotIn('anomaly.cost_usd', run)
        self.assertEqual(run['gen_ai.usage.input_tokens'], {'intValue': '10000'})
        self.assert_totals(steps[(UNIT, 'ticket 01', 'build')], (20000, 2000, 0), 0.06)

    def test_the_file_holds_no_prompt_path_description_or_title(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'))
        self.session([task('10:05', 'MARK-prompt'), reply('10:06', 'm1'),
                      {'type': 'custom-title', 'customTitle': 'MARK-title'}])
        self.agent('a1', 'general-purpose', [
            task('10:10', f'Ticket: {ticket_path("01")}\nMARK-task'),
            reply('10:11', 'm2', tools=[('t1', 'Bash', {'command': 'MARK-command'})], cwd='/MARK-cwd'),
            result(utc('10:12'), 't1', 'MARK-result', is_error=True)],
            description='MARK-description')
        run = (UNIT, 'ticket 01', 'build', 'general-purpose #1')
        for options, step in (((), run), (('--calls',), (*run, 'Bash'))):
            with self.subTest(options=options):
                self.assertIn(step, by_path(self.written(UNIT, *options)))
                text = self.trace_file().read_text(encoding='utf-8')
                for secret in ('MARK', '.anomaly/', '-work.md'):
                    self.assertNotIn(secret, text)

    def test_a_broken_transcript_line_is_skipped(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'))
        self.session([], raw_lines=['{"type": ', '[1]', json.dumps(task('10:05')),
                                    json.dumps(reply('10:06', 'm1'))])
        self.agent('a1', 'general-purpose', [])
        write_jsonl(self.proj / SID / 'subagents' / 'agent-a1.jsonl', [],
                    ['{"type": ', '"text"', json.dumps(task('10:10')), '{', json.dumps(reply('10:11', 'm2'))])
        steps = by_path(self.written())
        self.assertIn((UNIT, 'ticket 01', 'build', 'general-purpose #1'), steps)
        self.assert_totals(steps[(UNIT,)], (20000, 2000, 0), 0.12)

    def test_broken_field_types_do_not_stop_the_command(self):
        row = stage_row('build', '10:00', '10:30', '01')
        good = (UNIT, 'ticket 01', 'build', 'general-purpose #1')
        entries = [task('10:10'), reply('10:11', 'm1')]
        broken_entries = [{**task('10:12'), 'timestamp': 'later'}, {**reply('10:13', 'm2'), 'timestamp': 5}]
        for entry in (task('10:14'), reply('10:15', 'm3')):
            del entry['timestamp']
            broken_entries.append(entry)
        cases = {
            'meta is no object': lambda: self.subagent('agent-b1', entries, ['anomaly:code']),
            'agent type is no text': lambda: self.agent('b1', 5, entries),
            'parent id is no text': lambda: self.agent('b1', 'other-type', entries, parentAgentId=['a1']),
            'parent is the agent itself': lambda: self.agent('b1', 'other-type', entries, parentAgentId='b1'),
            'agent times': lambda: self.agent('b1', 'other-type', broken_entries),
            'main times': lambda: self.session(broken_entries),
            'session is no text': lambda: self.work_units(row, {**row, 'session': ['x']}, {**row, 'session': 5}),
        }
        for name, damage in cases.items():
            with self.subTest(case=name):
                self.work_units(row)
                self.session([task('09:00')])
                self.agent('b1', 'other-type', entries)
                self.one_run('a1', 'general-purpose', '10:01')
                damage()
                self.assertIn(good, by_path(self.written()))

        self.work_units(row)
        broken = reply('10:06', 'm1', tools=[(['x'], 'Read', {}), ('t2', 5, {}), ('t1', 'Bash', {})])
        self.session([task('10:05'), broken, result(utc('10:07'), ['t1'], 'text')])
        steps = by_path(self.written(UNIT, '--calls'))
        build = (UNIT, 'ticket 01', 'build')
        for name in ('Read', 'unknown', 'Bash'):
            self.assertIn((*build, name), steps)
        self.assertEqual(steps[(*build, 'Read')]['endTimeUnixNano'], nanos('10:06'))

    def test_fix_runs_after_a_review_make_a_fix_round_below_the_ticket(self):
        self.work_units(stage_row('review', '11:00', '11:10', '01'), stage_row('build', '10:00', '10:50', '01'),
                        stage_row('review', '10:20', '10:30', '01'))
        self.session([task('09:00')])
        line = f'Ticket: {ticket_path("01")}'
        self.one_run('a1', 'anomaly:fix', '11:20', line)
        self.agent('a2', 'anomaly:implement', [task('10:05', line), reply('10:06', 'm1'),
                                               task('10:40'), reply('10:41', 'm2')])
        self.agent('a3', 'anomaly:fix', [task('10:25', line), reply('10:45', 'm3')])
        steps = by_path(self.written())
        below = (UNIT, 'ticket 01')
        first, second = (*below, 'fix round 1'), (*below, 'fix round 2')
        self.assertEqual(sorted(path for path in steps if len(path) == 4), [
            (*below, 'build', 'anomaly:implement #1'), (*first, 'anomaly:fix #1'),
            (*first, 'anomaly:implement #2'), (*second, 'anomaly:fix #2')])
        self.assertEqual([(steps[path]['startTimeUnixNano'], steps[path]['endTimeUnixNano'])
                          for path in (first, second)],
                         [(nanos('10:25'), nanos('10:45')), (nanos('11:20'), nanos('11:20', 30))])
        self.assert_totals(steps[first], (20000, 2000, 0), 0.12)
        self.assert_totals(steps[second], (10000, 1000, 0), 0.06)
        self.assert_totals(steps[(*below, 'build')], (10000, 1000, 0), 0.06)
        self.assert_totals(steps[below], (40000, 4000, 0), 0.24)
        self.assert_totals(steps[(UNIT,)], (40000, 4000, 0), 0.24)
        for path in (first, second):
            for key in ('anomaly.estimated', 'anomaly.ticket', 'anomaly.stage'):
                self.assertNotIn(key, attributes(steps[path]))
        self.assert_printed('1 ticket, 3 stages, 3 subagents · $0.24', missing=None)

        # what a fix run started is in its round, at any depth; what an earlier run started stays with its stage
        self.one_run('h1', 'of-build', '10:05', second=40, parentAgentId='a2')
        self.one_run('h2', 'of-fix', '10:40', second=40, parentAgentId='a2')
        self.one_run('h3', 'of-helper', '10:40', second=50, parentAgentId='h2')
        self.one_run('h4', 'of-itself', '10:45', parentAgentId='h4')
        steps = by_path(self.written())
        self.assertEqual(sorted(path[2:] for path in steps if path[-1].startswith('of-')),
                         [('build', 'of-build #1'), ('build', 'of-itself #1'), ('fix round 1', 'of-fix #1'),
                          ('fix round 1', 'of-helper #1')])
        self.assert_totals(steps[first], (40000, 4000, 0), 0.24)
        self.assert_totals(steps[(*below, 'build')], (30000, 3000, 0), 0.18)

        # a helper outside every stage is in the round also when another unit shares the session
        self.work_units(stage_row('review', '11:00', '11:10', '01'), stage_row('build', '10:00', '10:50', '01'),
                        stage_row('review', '10:20', '10:30', '01'),
                        stage_row('build', '14:00', '14:10', unit=OTHER_UNIT))
        self.one_run('f1', 'anomaly:fix', '10:46')
        self.one_run('h5', 'shared', '10:55', parentAgentId='f1')
        steps = by_path(self.written())
        self.assertIn((*first, 'shared #1'), steps)
        self.assert_totals(steps[first], (60000, 6000, 0), 0.36)
        self.assert_totals(steps[(UNIT,)], (100000, 10000, 0), 0.6)

        # a helper is numbered under the ticket of its round, also when its message names another ticket
        self.one_run('h6', 'pair', '10:47', parentAgentId='f1')
        self.one_run('h7', 'pair', '10:48', f'Ticket: {ticket_path("02")}', parentAgentId='f1')
        found = sorted(path[2:] for path in by_path(self.written()) if path[-1].startswith('pair'))
        self.assertEqual(found, [('fix round 1', 'pair #1'), ('fix round 1', 'pair #2')])

    def test_only_a_fix_agent_or_an_implementer_makes_a_fix_run(self):
        self.work_units(stage_row('build', '10:00', '11:00', '01'), stage_row('review', '10:10', '10:15', '01'))
        files.write_lines(self.home / 'profile.md',
                          ['---', 'implementers:', '  web: acme:web-builder', '  mobile: app-builder', '---'])
        # the override file of the repository that holds the current folder counts too
        files.write_lines(self.home / 'repos' / 'demo.md',
                          ['---', 'implementers:', '  api: acme:api-builder', '---'])
        repo = self.root / 'demo'
        repo.mkdir()
        self.session([task('09:00')])
        for name, agent_type, clock in (('a1', 'acme:web-builder', '10:20'), ('a2', 'app-builder', '10:25'),
                                        ('a3', 'anomaly:implement', '10:30'), ('a4', 'general-purpose', '10:35'),
                                        ('a5', 'anomaly:code', '10:40'), ('a6', 'acme:api-builder', '10:45')):
            self.one_run(name, agent_type, clock, f'Ticket: {ticket_path("01")}')
        with contextlib.chdir(repo):
            document = self.written()
        found = sorted(path[2:] for path in by_path(document) if '#' in path[-1])
        self.assertEqual(found, [
            ('anomaly:code #1',), ('build', 'general-purpose #1'), ('fix round 1', 'acme:api-builder #1'),
            ('fix round 1', 'acme:web-builder #1'), ('fix round 1', 'anomaly:implement #1'),
            ('fix round 1', 'app-builder #1')])

    def test_reviews_with_no_ticket_make_fix_rounds_in_an_adhoc_unit_only(self):
        self.work_units(stage_row('build', '10:00', '10:30'), stage_row('review', '10:31', '10:40'),
                        stage_row('review', '10:42', '10:44'))
        self.session([task('09:00')])
        self.one_run('a1', 'anomaly:implement', '10:05')
        self.one_run('a2', 'anomaly:fix', '10:45')
        self.assertEqual(sorted(by_path(self.written())), [
            (UNIT,), (UNIT, 'build'), (UNIT, 'build', 'anomaly:implement #1'), (UNIT, 'fix round 1'),
            (UNIT, 'fix round 2'), (UNIT, 'fix round 2', 'anomaly:fix #1'), (UNIT, 'review')])

        self.work_units(stage_row('review', '09:00', '09:10'), stage_row('review', '09:20', '09:30'),
                        stage_row('build', '10:00', '10:30', '01'), stage_row('review', '10:31', '10:40'),
                        stage_row('build', '11:00', '11:10'))
        self.one_run('a1', 'anomaly:implement', '10:05', f'Ticket: {ticket_path("01")}')
        self.one_run('a2', 'anomaly:fix', '11:05')
        steps = by_path(self.written())
        self.assertEqual(sorted(path[1:] for path in steps if '#' in path[-1]),
                         [('build', 'anomaly:fix #1'), ('ticket 01', 'build', 'anomaly:implement #1')])
        self.assertEqual([path for path in steps if path[-1].startswith('fix round')], [])

        # a review of the spec or the tickets shows a planned unit, also before its first ticket line
        rows = [{**stage_row('review', '10:31', '10:40'), 'mode': 'delta'},
                {**stage_row('review', '10:42', '10:44'), 'mode': 'cumulative'}]
        both = ['fix round 1', 'fix round 2']
        for modes, rounds in ((('spec', 'delta'), []), (('tickets', 'delta'), []), ((['spec'], 5), both),
                              (('delta', 'cumulative'), both)):
            with self.subTest(modes=modes):
                self.work_units(*({**row, 'mode': mode} for row, mode in zip(rows, modes)))
                found = [path[-1] for path in by_path(self.written()) if path[-1].startswith('fix round')]
                self.assertEqual(sorted(found), rounds)

    def test_two_reviews_with_no_fix_run_between_make_an_estimated_fix_round(self):
        twice = stage_row('review', '12:00', '12:05', '02')
        self.work_units(twice, stage_row('review', '11:00', '11:05', '01'),
                        stage_row('review', '10:00', '10:10', '01'), stage_row('review', '11:05', '11:10', '01'),
                        stage_row('build', '09:30', '09:50', '01'), twice,
                        {**stage_row('build', '13:00', '13:15', '02'), 'session': SID2})
        self.session([task('09:00')])
        self.one_run('a1', 'anomaly:fix', '11:20', f'Ticket: {ticket_path("01")}')
        self.assert_printed('2 tickets, 7 stages, 1 subagent · at least $0.06', estimated='estimated: 3 fix rounds',
                            missing='missing: transcripts of 1 of 2 sessions; their stages have no subagents')
        steps = by_path(json.loads(self.trace_file().read_bytes()))
        rounds = {path[1:]: span for path, span in steps.items() if path[-1].startswith('fix round')}
        self.assertEqual({path: (span['startTimeUnixNano'], span['endTimeUnixNano'])
                          for path, span in rounds.items()}, {
            ('ticket 01', 'fix round 1'): (nanos('10:10', 59), nanos('11:00')),
            ('ticket 01', 'fix round 2'): (nanos('11:05'), nanos('11:05')),
            ('ticket 01', 'fix round 3'): (nanos('11:20'), nanos('11:20', 30)),
            ('ticket 02', 'fix round 1'): (nanos('12:00'), nanos('12:00'))})
        exact = rounds.pop(('ticket 01', 'fix round 3'))
        self.assertNotIn('anomaly.estimated', attributes(exact))
        for span in rounds.values():
            self.assertEqual(attributes(span), {'anomaly.estimated': {'boolValue': True}})

    def test_calls_adds_each_model_and_tool_call_below_its_run_or_stage(self):
        self.work_units(stage_row('build', '10:00', '10:30', '01'), stage_row('review', '10:31', '10:40', '01'),
                        stage_row('review', '10:12', '10:14', unit=OTHER_UNIT))
        first = reply('10:06', 'm1', inp=1000, out=200, cache_read=3000, cache_write=400,
                      tools=[('t1', 'Bash', {})])
        no_usage = reply('10:08', 'm2', tools=[('t3', 'Read', {})])
        del no_usage['message']['usage']
        self.session([
            task('10:05'), first, first, reply('10:06', 'm1', 20, inp=1000, out=200, cache_read=3000,
                                               cache_write=400),
            result(utc('10:07'), 't1', 'text'), no_usage,
            task('10:13'), reply('10:13', 'in-the-other-unit', 10, tools=[('t8', 'Grep', {})]),
            task('11:30'), reply('11:30', 'outside', 10, tools=[('t9', 'Glob', {})])])
        self.agent('a1', 'anomaly:fix', [
            task('10:45', f'Ticket: {ticket_path("01")}'),
            reply('10:46', 'f1', model=SONNET, tools=[('t2', 'Edit', {})]), result(utc('10:47'), 't2', 'text')])
        plain = by_path(self.written())
        plain_line = self.trace()[1].splitlines()[0]
        document = self.written(UNIT, '--calls')
        steps = by_path(document)
        self.assertEqual(self.trace(UNIT, '--calls')[1].splitlines()[0], plain_line)

        build = (UNIT, 'ticket 01', 'build')
        run = (UNIT, 'ticket 01', 'fix round 1', 'anomaly:fix #1')
        times = {path: (span['startTimeUnixNano'], span['endTimeUnixNano'])
                 for path, span in steps.items() if path not in plain}
        self.assertEqual(times, {
            (*build, OPUS): (nanos('10:05'), nanos('10:06', 20)),
            (*build, 'Bash'): (nanos('10:06'), nanos('10:07')),
            (*build, 'Read'): (nanos('10:08'), nanos('10:08')),
            (*run, SONNET): (nanos('10:45'), nanos('10:46')),
            (*run, 'Edit'): (nanos('10:46'), nanos('10:47'))})
        self.assertEqual(len(spans_of(document)), len(plain) + len(times))
        self.assertEqual({path: attributes(steps[path]) for path in plain},
                         {path: attributes(span) for path, span in plain.items()})
        self.assertNotEqual(spans_of(document)[0]['traceId'], plain[(UNIT,)]['traceId'])

        call = attributes(steps[(*build, OPUS)])
        self.assertAlmostEqual(call.pop('anomaly.cost_usd')['doubleValue'], 0.0106)
        self.assertEqual(call, {
            'gen_ai.operation.name': {'stringValue': 'chat'},
            'gen_ai.request.model': {'stringValue': OPUS},
            'gen_ai.usage.input_tokens': {'intValue': '4400'},
            'gen_ai.usage.output_tokens': {'intValue': '200'},
            'gen_ai.usage.cache_read.input_tokens': {'intValue': '3000'}})
        self.assertEqual(attributes(steps[(*build, 'Bash')]), {
            'gen_ai.operation.name': {'stringValue': 'execute_tool'}, 'gen_ai.tool.name': {'stringValue': 'Bash'}})


if __name__ == '__main__':
    unittest.main()
