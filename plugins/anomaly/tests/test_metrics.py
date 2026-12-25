import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from anomaly_loop import constants, metrics
from tests.fixtures import SID, TICKET_KEY, assistant, result, run_cli, ts, user, write_jsonl

# Secret-looking keywords are assembled at runtime so no fixture looks like a real credential.
PW = 'pass' + 'word'
TK = 'TO' + 'KEN'
BR = 'Bear' + 'er'
FAKE_KEY = 'gh' + 'p_' + 'A1b2C3d4E5f6G7h8I9j0K1l2'


def without(entry, field):
    """A copy of an assistant entry with `field` ('model' or 'usage') missing from its message."""
    entry = json.loads(json.dumps(entry))
    del entry['message'][field]
    return entry


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.projects = self.root / 'projects'
        self.proj = self.projects / 'C--Work-demo'
        self.out = self.root / 'home' / 'metrics.jsonl'
        self.state = self.root / 'state' / 'scan.json'
        self.cache = self.root / 'data' / 'cache' / 'prompts.jsonl'

    def tearDown(self):
        self.tmp.cleanup()

    def main_path(self, sid=SID):
        return self.proj / f'{sid}.jsonl'

    def session(self, entries, sid=SID, raw_lines=()):
        write_jsonl(self.main_path(sid), entries, raw_lines)

    def subagent(self, name, entries, meta=None, sid=SID):
        base = self.proj / sid / 'subagents'
        write_jsonl(base / f'{name}.jsonl', entries)
        if meta is not None:
            (base / f'{name}.meta.json').write_text(json.dumps(meta), encoding='utf-8')

    def summarize(self, sid=SID, **kwargs):
        subs = sorted((self.proj / sid / 'subagents').glob('agent-*.jsonl'))
        return metrics.summarize_session(sid, self.proj.name, self.main_path(sid), subs, TICKET_KEY, **kwargs)

    def scan(self, **kwargs):
        defaults = dict(projects=self.projects, out_path=self.out, state_path=self.state,
                        cache_path=self.cache, now=datetime(2026, 10, 4, tzinfo=timezone.utc),
                        ticket_key=TICKET_KEY)
        defaults.update(kwargs)
        return metrics.scan(**defaults)

    def read_rows(self):
        return [json.loads(l) for l in self.out.read_text(encoding='utf-8').splitlines()]

    def read_cache(self):
        if not self.cache.exists():
            return []
        return [json.loads(l) for l in self.cache.read_text(encoding='utf-8').splitlines()]


class TokensTest(Base):
    def test_dedupes_by_message_id_and_takes_max_output(self):
        self.session([
            assistant(ts(0), 'm1', out=5),
            assistant(ts(0, 1), 'm1', out=20),
            assistant(ts(0, 2), 'm1', out=12),
            assistant(ts(1), 'm2', out=7, inp=10, cache_read=0, cache_write=0),
            assistant(ts(2), 'm3', model='<synthetic>', out=999),
        ])
        row, _ = self.summarize()
        bucket = row['tokens']['main']['claude-opus-4']
        self.assertEqual(bucket, {'input': 110, 'cache_write': 50, 'cache_read': 1000, 'output': 27})
        self.assertNotIn('<synthetic>', row['tokens']['main'])
        self.assertEqual(row['skipped_entries'], 0)   # a <synthetic> entry is not counted as skipped
        expected = 110 * 1 + 50 * 1.25 + 1000 * 0.1 + 27 * 5
        self.assertAlmostEqual(row['weighted'], expected)

    def test_same_message_id_in_different_files_is_not_merged(self):
        self.session([assistant(ts(0), 'm1', out=5)])
        self.subagent('agent-a1', [assistant(ts(1), 'm1', out=8)], {'agentType': 'x', 'model': 'sonnet'})
        row, _ = self.summarize()
        self.assertEqual(row['tokens']['main']['claude-opus-4']['output'], 5)
        self.assertEqual(row['tokens']['subagent']['claude-opus-4']['output'], 8)

    def test_unparseable_lines_are_skipped(self):
        self.session([assistant(ts(0), 'm1', out=5)], raw_lines=['{not json', '', '[1,2]'])
        row, _ = self.summarize()
        self.assertEqual(row['tokens']['main']['claude-opus-4']['output'], 5)

    def test_tokens_by_skill_and_agent(self):
        self.session([
            assistant(ts(0), 'm1', out=10, attributionSkill='interview', attributionAgent='Explore'),
            assistant(ts(1), 'm2', out=10, attributionSkill='interview'),
            assistant(ts(2), 'm3', out=10),
        ])
        row, _ = self.summarize()
        skill = row['tokens_by_skill']['interview']
        self.assertEqual(skill['output'], 20)
        self.assertEqual(skill['input'], 200)
        self.assertAlmostEqual(skill['weighted'], 200 + 100 * 1.25 + 2000 * 0.1 + 20 * 5)
        self.assertEqual(list(row['tokens_by_agent']), ['Explore'])

    def test_an_assistant_entry_without_model_or_usage_is_counted_as_skipped_in_any_file(self):
        self.session([
            assistant(ts(0), 'm1', out=5),
            without(assistant(ts(1), 'm2', out=999), 'model'),
            without(assistant(ts(2), 'm3', out=999), 'usage'),
            assistant(ts(3), 'm4', model='<synthetic>', out=999),
        ])
        self.subagent('agent-a1', [without(assistant(ts(4), 's1', out=999), 'usage')],
                      {'agentType': 'Explore', 'model': 'sonnet'})
        row, _ = self.summarize()
        self.assertEqual((row['skipped_entries'], row['skipped_spawns']), (3, 0))
        self.assertEqual(row['tokens']['main']['claude-opus-4']['output'], 5)

    def test_an_assistant_entry_with_a_model_that_is_not_a_string_is_counted_as_skipped(self):
        """Cumulative review 2026-10-10: `model.lower()` crashed measure on a numeric `message.model`."""
        self.session([assistant(ts(0), 'm1', out=5),
                      assistant(ts(1), 'm2', model=123, out=999, attributionAgent='Explore')])   # an agent: reaches model_factor
        row, _ = self.summarize()
        self.assertEqual(row['skipped_entries'], 1)
        self.assertEqual(row['tokens']['main']['claude-opus-4']['output'], 5)

    def test_a_message_id_that_is_not_a_string_falls_back_to_the_entry_uuid(self):
        for name, bad in (('a list', ['x']), ('an object', {'x': 'y'})):
            with self.subTest(name):
                entries = [assistant(ts(n), f'm{n}', out=out) for n, out in enumerate((5, 9, 7, 3))]
                for entry, uuid in zip(entries, ('u1', 'u1', 'u2', bad)):
                    entry['message']['id'] = bad
                    entry['uuid'] = uuid
                self.session(entries)
                row, _ = self.summarize()
                self.assertEqual(row['tokens']['main']['claude-opus-4']['output'], 19)   # 9 for u1, 7, 3
                self.assertEqual(row['skipped_entries'], 0)


class ModelWeightedTest(Base):
    """`model_weighted_by_agent`: per agent (the key of `tokens_by_agent`), the weighted tokens of each
    API call times the factor of the call's model; `unknown_model_by_agent`: per agent, the calls on a
    model with no factor. A call with the default fixture tokens weighs CALL."""
    CALL = 100 * 1 + 50 * 1.25 + 1000 * 0.1 + 10 * 5

    def call(self, agent, model, msg_id, minute=0, **tokens):
        return assistant(ts(minute), msg_id, model=model, attributionAgent=agent, **tokens)

    def test_a_call_counts_with_the_factor_of_its_models_family(self):
        self.session([self.call('a-haiku', 'claude-haiku-4-5', 'h1'),
                      self.call('a-sonnet', 'claude-sonnet-5', 's1', 1),
                      self.call('a-opus', 'claude-opus-4', 'o1', 2),
                      self.call('a-fable', 'claude-fable-5', 'f1', 3),
                      self.call('a-bedrock', 'us.anthropic.claude-sonnet-4-5-v1:0', 'b1', 4)])
        row, _ = self.summarize()
        found = row['model_weighted_by_agent']
        self.assertEqual(sorted(found), sorted(row['tokens_by_agent']))
        for agent, factor in (('a-haiku', 0.05), ('a-sonnet', 1), ('a-opus', 2), ('a-fable', 5), ('a-bedrock', 1)):
            self.assertAlmostEqual(found[agent], self.CALL * factor, msg=agent)
        self.assertEqual(row['unknown_model_by_agent'], {})

    def test_a_haiku_call_with_a_prompt_over_100k_tokens_counts_at_the_higher_factor(self):
        at_line = dict(inp=50000, cache_write=25000, cache_read=25000, out=0)   # prompt of exactly 100000
        weighted = 50000 + 25000 * 1.25 + 25000 * 0.1
        self.session([self.call('a-at', 'claude-haiku-4-5', 'h1', **at_line),
                      self.call('a-over', 'claude-haiku-4-5', 'h2', 1, **{**at_line, 'cache_read': 25001}),
                      self.call('a-sonnet', 'claude-sonnet-5', 's1', 2, **{**at_line, 'cache_read': 25001})])
        row, _ = self.summarize()
        found = row['model_weighted_by_agent']
        self.assertAlmostEqual(found['a-at'], weighted * 0.05, delta=0.1)
        self.assertAlmostEqual(found['a-over'], (weighted + 0.1) * 0.25, delta=0.1)
        self.assertAlmostEqual(found['a-sonnet'], weighted + 0.1, delta=0.1)   # only haiku has a tier

    def test_an_agents_value_is_the_sum_over_its_calls_each_with_its_own_factor(self):
        self.session([self.call('anomaly:facts', 'claude-sonnet-5', 's1', out=10),
                      self.call('anomaly:facts', 'claude-opus-4', 'o1', 1, out=20),
                      self.call('anomaly:facts', 'claude-haiku-4-5', 'h1', 2, out=30),
                      self.call('Explore', 'claude-opus-4', 'o2', 3, out=10)])
        self.subagent('agent-a1', [self.call('anomaly:facts', 'claude-opus-4', 'o3', 4, out=0)],
                      {'agentType': 'anomaly:facts', 'model': 'opus'})
        row, _ = self.summarize()

        def weigh(out):
            return 100 + 50 * 1.25 + 1000 * 0.1 + out * 5
        found = row['model_weighted_by_agent']
        self.assertAlmostEqual(found['anomaly:facts'],
                               weigh(10) * 1 + weigh(20) * 2 + weigh(30) * 0.05 + weigh(0) * 2)
        self.assertAlmostEqual(found['Explore'], weigh(10) * 2)

    def test_a_call_on_a_model_with_no_factor_is_counted_for_its_agent_once_per_call(self):
        self.session([self.call('anomaly:facts', 'claude-mystery-1', 'x1', out=5),
                      self.call('anomaly:facts', 'claude-mystery-1', 'x1', 1, out=20),   # same API call, another entry
                      self.call('anomaly:facts', 'claude-mystery-1', 'x2', 2),
                      self.call('anomaly:facts', 'claude-sonnet-5', 's1', 3),
                      self.call('Explore', 'claude-sonnet-5', 's2', 4),
                      self.call('anomaly:facts', '<synthetic>', 'y1', 5)])
        row, _ = self.summarize()
        self.assertEqual(row['unknown_model_by_agent'], {'anomaly:facts': 2})


class CostTest(Base):
    """`cost_usd` of a session row: list-price dollars of each API call (D-3 table, USD per MTok), as a
    `total` plus the same sum split `by_agent`, `by_model` (the model id as written) and `by_part`
    (`input`, `cache_write_5m`, `cache_write_1h`, `cache_read`, `output`); `unsplit_write_calls` counts the
    calls with no `cache_creation` split; `unpriced_calls_by_model` the calls on a model with no price row.
    Token counts here are whole millions or the 100K line, so the expected dollars are the table rates."""
    M = 1_000_000

    def call(self, msg_id, model, agent=None, minute=0, inp=0, w5m=0, w1h=0, read=0, out=0, split=True):
        entry = assistant(ts(minute), msg_id, model=model, inp=inp, out=out, cache_read=read,
                          cache_write=w5m + w1h, **({'attributionAgent': agent} if agent else {}))
        if split:
            entry['message']['usage']['cache_creation'] = {'ephemeral_5m_input_tokens': w5m,
                                                           'ephemeral_1h_input_tokens': w1h}
        return entry

    def cost(self, entries):
        self.session(entries)
        row, _ = self.summarize()
        return row.get('cost_usd', {})

    def test_each_session_row_splits_its_dollars_by_agent_model_and_price_part(self):
        M = self.M
        self.session([self.call('o1', 'claude-opus-5-5', 'a-opus', inp=M, w5m=M, w1h=M, read=M, out=M),
                      self.call('s1', 'claude-sonnet-5-5', 'a-sonnet', 1, inp=M, w5m=M, out=M)])
        row, _ = self.summarize()
        cost = row.get('cost_usd', {})
        self.assertAlmostEqual(cost.get('total', 0), 4 + 5 + 8 + 0.20 + 20 + 2 + 2.50 + 10, places=6)
        self.assertEqual(sorted(cost.get('by_agent', {})), ['a-opus', 'a-sonnet'])
        self.assertAlmostEqual(cost['by_agent']['a-opus'], 37.2, places=6)
        self.assertAlmostEqual(cost['by_agent']['a-sonnet'], 14.5, places=6)
        self.assertAlmostEqual(cost['by_model']['claude-opus-5-5'], 37.2, places=6)
        self.assertAlmostEqual(cost['by_model']['claude-sonnet-5-5'], 14.5, places=6)
        parts = cost['by_part']
        self.assertEqual(sorted(parts), ['cache_read', 'cache_write_1h', 'cache_write_5m', 'input', 'output'])
        for part, dollars in (('input', 6), ('cache_write_5m', 7.5), ('cache_write_1h', 8),
                              ('cache_read', 0.2), ('output', 30)):
            self.assertAlmostEqual(parts[part], dollars, places=6, msg=part)
        # AC-9: the same dollars per agent and price part; each agent's parts sum to its by_agent value
        by_agent_part = cost.get('by_agent_part', {})
        self.assertEqual(sorted(by_agent_part), ['a-opus', 'a-sonnet'])
        for agent, expected in (('a-opus', dict(input=4, cache_write_5m=5, cache_write_1h=8, cache_read=0.2,
                                                output=20)),
                                ('a-sonnet', dict(input=2, cache_write_5m=2.5, cache_write_1h=0, cache_read=0,
                                                  output=10))):
            self.assertEqual(sorted(by_agent_part[agent]), sorted(parts), msg=agent)
            for part, dollars in expected.items():
                self.assertAlmostEqual(by_agent_part[agent][part], dollars, places=6, msg=f'{agent} {part}')
            self.assertAlmostEqual(sum(by_agent_part[agent].values()), cost['by_agent'][agent], places=6)
        # AC-6: the old readings of the same transcript keep their meaning
        self.assertAlmostEqual(row['weighted'], (M + 2 * M * 1.25 + M * 0.1 + M * 5) + (M + M * 1.25 + M * 5))
        self.assertEqual(row['tokens_by_agent']['a-opus']['cache_write'], 2 * M)
        self.assertAlmostEqual(row['model_weighted_by_agent']['a-opus'], (M + 2 * M * 1.25 + M * 0.1 + M * 5) * 2)
        self.assertAlmostEqual(row['model_weighted_by_agent']['a-sonnet'], M + M * 1.25 + M * 5)

    def test_an_agents_by_agent_part_values_sum_exactly_to_its_by_agent_value_when_each_part_is_under_a_microdollar(self):
        """AC-9: "equals exactly": parts of 4e-7, 3.75e-7 and 4e-7 dollars sum to 1.175e-6, so by_agent is 1e-6."""
        cost = self.cost([self.call('h1', 'claude-haiku-5-5', 'a-tiny', inp=4, w5m=3, read=40)])
        self.assertEqual(cost['by_agent']['a-tiny'], 0.000001)
        self.assertEqual(round(sum(cost['by_agent_part']['a-tiny'].values()), 6), cost['by_agent']['a-tiny'])

    def test_the_main_sessions_dollars_are_in_by_agent_under_main_so_by_agent_sums_to_total(self):
        """AC-1 amended: a call with no agent is the main session's; tokens_by_agent keeps no `main` key (D-2)."""
        M = self.M
        self.session([self.call('o1', 'claude-opus-5-5', out=M),
                      self.call('s1', 'claude-sonnet-5-5', 'a-sonnet', 1, out=M)])
        row, _ = self.summarize()
        cost = row.get('cost_usd', {})
        self.assertAlmostEqual(cost['by_agent'].get('main', 0), 20, places=6)
        self.assertAlmostEqual(sum(cost['by_agent'].values()), cost['total'], places=6)
        self.assertNotIn('main', row['tokens_by_agent'])

    def test_a_haiku_call_with_a_prompt_over_100k_tokens_is_priced_at_the_higher_tier(self):
        at_line = dict(inp=50000, w5m=25000, read=25000)   # prompt of exactly 100000: lower tier
        cost = self.cost([self.call('h1', 'claude-haiku-5-5', 'a-at', **at_line),
                          self.call('h2', 'claude-haiku-5-5', 'a-over', 1, **{**at_line, 'read': 25001})])
        self.assertAlmostEqual(cost['by_agent']['a-at'], (50000 * 0.10 + 25000 * 0.125 + 25000 * 0.01) / self.M,
                               places=6)
        self.assertAlmostEqual(cost['by_agent']['a-over'],
                               (50000 * 0.50 + 25000 * 0.625 + 25001 * 0.05) / self.M, places=6)

    def test_a_call_with_no_cache_creation_split_prices_its_writes_at_the_5_minute_rate_and_is_counted(self):
        M = self.M
        cost = self.cost([self.call('o1', 'claude-opus-5-5', 'a-old', w5m=M, split=False),
                          self.call('o2', 'claude-opus-5-5', 'a-new', 1, w1h=M),
                          self.call('o3', 'claude-opus-5-5', 'a-none', 2, out=M, split=False)])   # no writes
        self.assertAlmostEqual(cost['by_agent']['a-old'], 5, places=6)
        self.assertAlmostEqual(cost['by_agent']['a-new'], 8, places=6)
        self.assertAlmostEqual(cost['by_part']['cache_write_5m'], 5, places=6)
        self.assertAlmostEqual(cost['by_part']['cache_write_1h'], 8, places=6)
        self.assertEqual(cost.get('unsplit_write_calls'), 1)

    def test_a_call_finds_its_price_row_by_family_and_version_and_an_unmatched_model_adds_no_dollars(self):
        M = self.M
        cost = self.cost([self.call('o1', 'claude-opus-5-5', 'a-priced', out=M),
                          self.call('x1', 'claude-opus-4-8', 'a-old', 1, out=M),
                          self.call('x2', 'claude-opus-4-8', 'a-old', 2, out=M),
                          self.call('x3', 'claude-sonnet-5', 'a-old', 3, out=M),
                          self.call('d1', 'claude-opus-5-5-20261001', 'a-dated', 4, out=M),   # a dated id matches
                          self.call('x4', 'claude-opus-5-50', 'a-old', 5, out=M)])   # version 5.50 is not 5.5
        self.assertAlmostEqual(cost['total'], 40, places=6)   # Opus 5.5 by its plain and its dated id
        self.assertAlmostEqual(cost['by_agent']['a-dated'], 20, places=6)
        self.assertEqual(cost['by_agent']['a-old'], 0)
        self.assertNotIn('claude-opus-4-8', cost['by_model'])
        self.assertEqual(cost.get('unpriced_calls_by_model'),
                         {'claude-opus-4-8': 2, 'claude-sonnet-5': 1, 'claude-opus-5-50': 1})

    def test_a_call_on_each_current_model_gets_its_list_price_dollars(self):
        M = self.M
        every_part = dict(inp=M, w5m=M, w1h=M, read=M, out=M)
        cost = self.cost([self.call('o1', 'claude-opus-5-6', **every_part),
                          self.call('s1', 'claude-sonnet-5-6', minute=1, **every_part),
                          self.call('f1', 'claude-fable-5-2', minute=2, **every_part)])
        self.assertEqual(cost.get('unpriced_calls_by_model'), {})
        self.assertEqual(cost['by_model'], {'claude-opus-5-6': 37.2, 'claude-sonnet-5-6': 18.6,
                                            'claude-fable-5-2': 74.2})

    def test_a_call_with_an_empty_cache_creation_split_prices_its_writes_at_the_5_minute_rate_and_is_counted(self):
        entry = self.call('o1', 'claude-opus-5-5', 'a-empty', w5m=self.M, split=False)
        entry['message']['usage']['cache_creation'] = {}
        cost = self.cost([entry])
        self.assertAlmostEqual(cost['by_agent']['a-empty'], 5, places=6)
        self.assertAlmostEqual(cost['by_part']['cache_write_5m'], 5, places=6)
        self.assertEqual(cost.get('unsplit_write_calls'), 1)


class MeasureLineTest(Base):
    """The summary line of `measure` about what it could not read: it starts with `not measured:` and
    holds the count of assistant entries without model or usage, then the count of spawns without
    .meta.json, as the only numbers in it."""

    def measure(self):
        _, out, _ = run_cli('measure', '--home', str(self.root / 'home'), '--data', str(self.root / 'data'),
                            '--projects', str(self.projects))
        return [line for line in out.splitlines() if line.startswith('not measured:')]

    def the_line(self):
        lines = self.measure()
        self.assertEqual(len(lines), 1, 'expected one `not measured:` line')
        return lines[0]

    def test_one_line_holds_both_counts(self):
        self.session([assistant(ts(0), 'm1'), without(assistant(ts(1), 'm2'), 'usage'),
                      without(assistant(ts(2), 'm3'), 'usage'), without(assistant(ts(3), 'm4'), 'model')])
        self.subagent('agent-a1', [assistant(ts(4), 's1')])
        self.subagent('agent-a2', [assistant(ts(5), 's2')])
        self.subagent('agent-a3', [assistant(ts(6), 's3')], {'agentType': 'Explore', 'model': 'sonnet'})
        self.assertEqual(re.findall(r'\d+', self.the_line()), ['3', '2'])

    def test_the_line_shows_a_zero_for_the_count_that_is_not_above_0(self):
        self.session([assistant(ts(0), 'm1')])
        self.subagent('agent-a1', [assistant(ts(1), 's1')])
        self.assertEqual(re.findall(r'\d+', self.the_line()), ['0', '1'])

    def test_no_line_when_both_counts_are_0(self):
        self.session([assistant(ts(0), 'm1'), assistant(ts(1), 'm2', model='<synthetic>')])
        self.subagent('agent-a1', [assistant(ts(2), 's1')], {'agentType': 'Explore', 'model': 'sonnet'})
        self.assertEqual(self.measure(), [])


class MeasureUnreadableLineTest(Base):
    """The line of `measure` about the sessions it could not read: right after the `metrics:` line, with
    at most five sessions named."""

    def test_the_line_names_up_to_five_unreadable_sessions_and_counts_the_rest(self):
        ids = [f'bad-{n}' for n in range(1, 8)]
        named = [f'{sid} (TypeError)' for sid in ids]
        cases = [
            (1, f'not readable: 1 session, any older row stays: {named[0]}'),
            (2, f'not readable: 2 sessions, any older row stays: {named[0]}, {named[1]}'),
            (7, f"not readable: 7 sessions, any older row stays: {', '.join(named[:5])}, and 2 more"),
        ]
        for count, line in cases:
            with self.subTest(count=count):
                for sid in ids[:count]:
                    self.session([assistant(ts(0), 'm1', branch=['x'])], sid=sid)
                code, out, err = run_cli('measure', '--home', str(self.root / 'home'),
                                         '--data', str(self.root / 'data'), '--projects', str(self.projects))
                self.assertEqual((code, err), (0, ''))
                lines = out.splitlines()
                self.assertEqual(lines[:2], ['metrics: processed 0, skipped 0, rows 0', line])
                self.assertEqual(sum(found.startswith('not readable:') for found in lines), 1)
                self.assertNotIn('bytes-like', out)


class MeasureQuietTest(Base):
    """`measure --quiet`: no output on success, errors still on stderr with exit 2, and a plain run keeps
    printing what it printed before."""

    def measure(self, *extra, home='home', data='data', projects=None, environ=None):
        """Run `measure`; `home` is a folder name under the temp root, or a literal `${…}` placeholder."""
        home = home if home.startswith('$') else str(self.root / home)
        return run_cli('measure', '--home', home, '--data', str(self.root / data),
                       '--projects', str(projects or self.projects), *extra, environ=environ)

    def test_a_quiet_run_prints_nothing_and_writes_the_rows_of_a_plain_run(self):
        self.session([assistant(ts(0), 'm1'), assistant(ts(1), 'm2')])
        self.subagent('agent-a1', [assistant(ts(2), 's1')], {'agentType': 'Explore', 'model': 'sonnet'})
        self.session([assistant(ts(3), 'b1', branch=['x'])], sid='22222222-aaaa-bbbb-cccc-000000000002')
        code, out, err = self.measure('--quiet', home='quiet-home', data='quiet-data')
        self.assertEqual((code, out, err), (0, '', ''))
        self.measure(home='plain-home', data='plain-data')
        quiet_rows = (self.root / 'quiet-home' / 'metrics.jsonl').read_bytes()
        self.assertTrue(quiet_rows)
        self.assertEqual(quiet_rows, (self.root / 'plain-home' / 'metrics.jsonl').read_bytes())

    def test_an_unfilled_home_placeholder_notice_is_hidden_by_quiet_and_kept_by_a_plain_run(self):
        self.session([assistant(ts(0), 'm1')])
        environ = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.root / 'home')}
        notice = f"home: placeholder unfilled, using {self.root / 'home'}"
        _, plain_out, _ = self.measure(home='${user_config.home}', environ=environ)
        self.assertIn(notice, plain_out.splitlines())
        code, quiet_out, quiet_err = self.measure('--quiet', home='${user_config.home}', environ=environ)
        self.assertEqual((code, quiet_out, quiet_err), (0, '', ''))

    def test_a_quiet_run_with_a_missing_transcript_folder_still_reports_it_on_stderr(self):
        missing = self.root / 'no-such-projects'
        code, out, err = self.measure('--quiet', projects=missing)
        self.assertEqual((code, out, err), (2, '', f'anomaly: transcript folder not found: {missing}\n'))

    def test_a_plain_run_prints_its_summary_lines_in_the_same_order_as_before(self):
        self.session([assistant(ts(0), 'm1')])
        _, out, _ = self.measure()
        prefixes = ('metrics:', 'range:', 'weighted tokens:', 'file:')
        seen = [next(p for p in prefixes if line.startswith(p))
                for line in out.splitlines() if line.startswith(prefixes)]
        self.assertEqual(seen, list(prefixes))
        self.assertNotIn('not readable:', out)


class MeasureLockTest(Base):
    """`measure` while another run holds a fresh `<home>/metrics.lock`: it waits, gives up with exit 0 and
    changes none of the three files it writes. The wait is patched small."""

    def held_run(self, *extra):
        """Fill the three files with one session, add a second session a normal run would take in, make
        a fresh lock, run `measure`; returns (exit code, stdout, stderr, the three files before, after)."""
        from unittest import mock
        home, data = self.root / 'home', self.root / 'data'
        self.session([assistant(ts(0), 'm1')])
        argv = ('measure', '--home', str(home), '--data', str(data), '--projects', str(self.projects))
        self.assertEqual(run_cli(*argv)[0], 0)
        self.session([assistant(ts(5), 'm2')], sid='22222222-aaaa-bbbb-cccc-000000000002')
        (home / 'metrics.lock').write_text('another run', encoding='utf-8')
        written = (home / 'metrics.jsonl', data / 'measure-state.json', data / 'cache' / 'prompts.jsonl')
        before = [p.read_bytes() for p in written]
        with mock.patch.object(constants, 'METRICS_LOCK_WAIT_SECONDS', 0.2):
            code, out, err = run_cli(*argv, *extra)
        return code, out, err, before, [p.read_bytes() for p in written]

    def test_a_plain_run_that_finds_the_lock_held_skips_with_a_line_and_changes_no_file(self):
        code, out, err, before, after = self.held_run()
        skip = f"measure: skipped, another run holds {self.root / 'home' / 'metrics.lock'}"
        self.assertEqual((code, out.splitlines(), err), (0, [skip], ''))
        self.assertEqual(after, before)

    def test_a_quiet_run_that_finds_the_lock_held_prints_nothing_and_exits_0(self):
        code, out, err, before, after = self.held_run('--quiet')
        self.assertEqual((code, out, err), (0, '', ''))
        self.assertEqual(after, before)


class MeasureDeniedHomeTest(Base):
    """`measure` with a read-only home (calm-writes ticket 02, D-4, D-10): it skips with one line and exits 0."""
    SKIP = 'measure: skipped, home is read-only; the session-start hook measures'

    def setUp(self):
        super().setUp()
        self.home = self.root / 'home'
        self.home.mkdir()
        self.session([assistant(ts(0), 'm1')])
        os.chmod(self.home, 0o555)
        if os.access(self.home, os.W_OK):
            os.chmod(self.home, 0o755)
            self.tmp.cleanup()
            self.skipTest('this system lets a read-only folder be written')

    def tearDown(self):
        os.chmod(self.home, 0o755)
        super().tearDown()

    def measure(self, *extra):
        return run_cli('measure', '--home', str(self.home), '--data', str(self.root / 'data'),
                       '--projects', str(self.projects), *extra)

    def test_a_denied_home_prints_the_skip_line_exits_0_and_writes_nothing(self):
        """AC-6"""
        code, out, err = self.measure()
        self.assertEqual((code, out.splitlines(), err), (0, [self.SKIP], ''))
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertFalse((self.root / 'data').exists())

    def test_errno_1_13_and_30_from_the_lock_print_the_skip_line_and_exit_0(self):
        """AC-6 (D-4): the home is denied at the lock."""
        for number in (1, 13, 30):
            with self.subTest(errno=number), \
                    mock.patch('anomaly_loop.metrics.file_lock', side_effect=OSError(number, 'denied')):
                code, out, err = self.measure()
                self.assertEqual((code, out.splitlines(), err), (0, [self.SKIP], ''))

    def test_a_denied_read_inside_the_scan_keeps_the_anomaly_line_and_exit_2(self):
        """AC-7: the calm route covers the home only; a denied scan is not a read-only home."""
        os.chmod(self.home, 0o755)
        with mock.patch('anomaly_loop.metrics.scan', side_effect=PermissionError(13, 'denied')):
            code, out, err = self.measure()
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertNotIn('skipped', out)

    def test_quiet_prints_no_skip_line_for_a_denied_home(self):
        """AC-6 (amended 2026-12-07): --quiet prints nothing under a denied home."""
        code, out, err = self.measure('--quiet')
        self.assertEqual((code, out, err), (0, '', ''))

    def test_another_errno_keeps_the_anomaly_line_and_exit_2(self):
        """AC-7: errno 2 from the lock."""
        with mock.patch('anomaly_loop.metrics.file_lock', side_effect=OSError(2, 'missing')):
            code, out, err = run_cli('measure', '--home', str(self.root / 'other-home'),
                                     '--data', str(self.root / 'data'), '--projects', str(self.projects))
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertNotIn('skipped', out)

    def test_every_oserror_on_win32_keeps_the_anomaly_line_and_exit_2(self):
        """AC-7 (D-10): Windows has no sandbox."""
        with mock.patch('sys.platform', 'win32'):
            code, out, err = self.measure()
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertNotIn('skipped', out)

    def test_invalid_arguments_under_a_denied_home_keep_the_refusal_and_print_no_skip_line(self):
        """AC-8: a missing transcript folder."""
        missing = self.root / 'no-such-projects'
        code, out, err = run_cli('measure', '--home', str(self.home), '--data', str(self.root / 'data'),
                                 '--projects', str(missing))
        self.assertEqual((code, out, err), (2, '', f'anomaly: transcript folder not found: {missing}\n'))


class SummarizeRowsTest(unittest.TestCase):
    def test_a_row_without_the_skipped_fields_adds_0_to_the_sums(self):
        older = {}   # a row written before the fields existed lacks them
        found = metrics.summarize_rows([older, {'skipped_entries': 2, 'skipped_spawns': 1}])
        self.assertEqual((found['skipped_entries'], found['skipped_spawns']), (2, 1))


class SubagentTest(Base):
    def test_subagents_roll_into_parent_with_meta_counts(self):
        self.session([assistant(ts(0), 'm1', out=10)])
        self.subagent('agent-a1', [assistant(ts(1), 's1', model='claude-sonnet-5', out=30),
                                   assistant(ts(2, 30), 's1b', model='claude-sonnet-5', out=0)],
                      {'agentType': 'Explore', 'model': 'sonnet', 'stoppedByUser': False, 'spawnDepth': 1})
        self.subagent('agent-a2', [assistant(ts(3), 's2', model='claude-sonnet-5', out=40),
                                   assistant(ts(3, 10), 's2b', model='claude-sonnet-5', out=0)],
                      {'agentType': 'Explore', 'model': 'sonnet', 'stoppedByUser': True, 'spawnDepth': 1})
        self.subagent('agent-a3', [assistant('2026-10-01T10:05:00.000Z', 's3', out=1),
                                   assistant('2026-10-01T10:05:30.600Z', 's3b', out=0)],
                      {'agentType': 'general-purpose', 'model': 'opus', 'stoppedByUser': False})
        row, _ = self.summarize()
        self.assertEqual(row['tokens']['subagent']['claude-sonnet-5']['output'], 70)
        self.assertEqual(row['tokens']['main']['claude-opus-4']['output'], 10)
        self.assertEqual({k: v for k, v in row['subagents'].items() if not k.startswith('active_')}, {
            'count': 3,
            'by_type': {'Explore': 2, 'general-purpose': 1},
            'by_model': {'sonnet': 2, 'opus': 1},
            'stopped_by_user': 1,
            # a1 ran 90 s and a2 10 s; a3 ran 30.6 s, rounded to a whole second
            'seconds_by_type': {'Explore': 100, 'general-purpose': 31},
            'seconds_by_model': {'sonnet': 100, 'opus': 31},
        })
        self.assertEqual(row['skipped_spawns'], 0)   # every spawn here has a .meta.json

    def test_active_seconds_by_type_and_model_leave_out_every_gap_over_the_active_gap(self):
        gap_minutes = constants.ACTIVE_GAP_SECONDS // 60 + 10
        self.session([assistant(ts(0), 'm1')])
        # a1: 60 s, a gap over the limit, then 30 s: 90 s active, 90 + gap seconds in span
        self.subagent('agent-a1', [assistant(ts(1), 's1'), assistant(ts(2), 's2'),
                                   assistant(ts(2 + gap_minutes), 's3'),
                                   assistant(ts(2 + gap_minutes, 30), 's4')],
                      {'agentType': 'Explore', 'model': 'sonnet'})
        self.subagent('agent-a2', [assistant(ts(3), 'x1'), assistant(ts(3, 20), 'x2')],
                      {'agentType': 'Explore', 'model': 'opus'})
        self.subagent('agent-a3', [assistant(ts(4), 'y1'), assistant(ts(4, 15), 'y2')],
                      {'agentType': 'Plan', 'model': 'sonnet'})
        row, _ = self.summarize()
        subagents = row['subagents']
        self.assertEqual(subagents.get('active_seconds_by_type'), {'Explore': 110, 'Plan': 15})
        self.assertEqual(subagents.get('active_seconds_by_model'), {'sonnet': 105, 'opus': 20})
        self.assertEqual(subagents['seconds_by_type']['Explore'], 90 + gap_minutes * 60 + 20)   # the span keys stay

    def test_subagent_files_are_not_listed_as_sessions(self):
        self.session([assistant(ts(0), 'm1')])
        self.subagent('agent-a1', [assistant(ts(1), 's1')], {'agentType': 'x', 'model': 'haiku'})
        listed = list(metrics.list_sessions(self.projects))
        self.assertEqual(len(listed), 1)
        project, main, subs = listed[0]
        self.assertEqual((project, main.name, len(subs)), ('C--Work-demo', f'{SID}.jsonl', 1))

    def test_subagent_without_meta_counts_as_unknown(self):
        self.session([assistant(ts(0), 'm1')])
        self.subagent('agent-a1', [assistant(ts(1), 's1')])
        row, _ = self.summarize()
        self.assertEqual(row['subagents']['by_type'], {'unknown': 1})
        self.assertEqual(row['skipped_spawns'], 1)

    def test_a_spawn_without_meta_adds_its_seconds_to_unknown(self):
        self.session([assistant(ts(0), 'm1')])
        self.subagent('agent-a1', [assistant(ts(1), 's1'), assistant(ts(1, 20), 's2')])
        row, _ = self.summarize()
        self.assertEqual(row['subagents'].get('seconds_by_type'), {'unknown': 20})
        self.assertEqual(row['subagents'].get('seconds_by_model'), {'unknown': 20})

    def test_a_spawn_with_fewer_than_two_parseable_timestamps_adds_zero_seconds_but_is_counted(self):
        self.session([assistant(ts(0), 'm1')])
        self.subagent('agent-a1', [assistant(ts(1), 's1')], {'agentType': 'Plan', 'model': 'haiku'})
        self.subagent('agent-a2', [assistant('not-a-time', 's2'), assistant(ts(2), 's3')],
                      {'agentType': 'Plan', 'model': 'haiku'})
        self.subagent('agent-a3', [{**assistant(ts(3), 's4'), 'timestamp': None}, assistant(ts(3), 's5'),
                                   assistant(ts(3, 45), 's6')],
                      {'agentType': 'Explore', 'model': 'sonnet'})
        row, _ = self.summarize()
        subagents = row['subagents']
        self.assertEqual((subagents['count'], subagents['by_type'], subagents['by_model']),
                         (3, {'Plan': 2, 'Explore': 1}, {'haiku': 2, 'sonnet': 1}))
        self.assertEqual(subagents.get('seconds_by_type'), {'Plan': 0, 'Explore': 45})
        self.assertEqual(subagents.get('seconds_by_model'), {'haiku': 0, 'sonnet': 45})

    def test_a_spawn_file_that_cannot_be_read_adds_zero_seconds_but_is_counted(self):
        self.session([assistant(ts(0), 'm1')])
        self.subagent('agent-a1', [assistant(ts(1), 's1'), assistant(ts(1, 20), 's2')],
                      {'agentType': 'Explore', 'model': 'sonnet'})
        base = self.proj / SID / 'subagents'
        (base / 'agent-a2.jsonl').mkdir()  # opening a folder raises OSError on every platform
        (base / 'agent-a2.meta.json').write_text(json.dumps({'agentType': 'Plan', 'model': 'haiku'}),
                                                 encoding='utf-8')
        row, _ = self.summarize()
        subagents = row['subagents']
        self.assertEqual((subagents['count'], subagents['by_type']), (2, {'Explore': 1, 'Plan': 1}))
        self.assertEqual(subagents.get('seconds_by_type'), {'Explore': 20, 'Plan': 0})
        self.assertEqual(subagents.get('seconds_by_model'), {'sonnet': 20, 'haiku': 0})

    def test_a_message_to_a_spawn_over_300_seconds_after_its_previous_entry_is_a_late_resume_of_its_agent(self):
        """AC-10: `subagents.late_resumes_by_agent` counts, per agent, the incoming messages (user entries that
        are not tool results) that come more than 300 s after the spawn's previous entry; the task prompt
        has no previous entry. The agent is the spawn's `attributionAgent`."""
        def spawn(name, agent, entries):
            self.subagent(name, [{**e, 'attributionAgent': agent} for e in entries],
                          {'agentType': agent, 'model': 'sonnet'})
        self.session([assistant(ts(0), 'm1')])
        spawn('agent-a1', 'a-late', [user(ts(1), 'task'), assistant(ts(1, 10), 's1'),
                                     result(ts(1, 20), 't1', 'ok'),
                                     user(ts(7, 21), 'resume after 361 s'),      # late
                                     assistant(ts(7, 30), 's2'),
                                     user(ts(12, 30), 'resume after exactly 300 s'),   # not late
                                     assistant(ts(12, 40), 's3'),
                                     user(ts(20, 0), 'resume after 440 s')])      # late
        spawn('agent-a2', 'a-late', [user(ts(2), 'task'), assistant(ts(2, 10), 'x1'),
                                     user(ts(10, 0), 'resume after 470 s')])      # late: counts for the agent
        spawn('agent-a3', 'a-quick', [user(ts(3), 'task'), assistant(ts(3, 10), 'y1'),
                                      user(ts(5, 0), 'resume after 110 s'),
                                      assistant(ts(5, 10), 'y2'),
                                      result(ts(15, 0), 't2', 'a tool result is not a message')])
        row, _ = self.summarize()
        late = row['subagents'].get('late_resumes_by_agent', {})
        self.assertEqual(late.get('a-late'), 3)
        self.assertEqual(late.get('a-quick', 0), 0)

    def test_a_spawn_whose_entries_lack_timestamps_adds_no_late_resume_and_is_counted_as_unknown(self):
        """AC-11: such a spawn is counted in `subagents.unknown_spawns_by_agent`, per agent."""
        self.session([assistant(ts(0), 'm1')])
        entries = [user('', 'task'), assistant('', 's1'), user('', 'resume'), assistant('', 's2')]
        for entry in entries:
            del entry['timestamp']
        self.subagent('agent-a1', [{**e, 'attributionAgent': 'a-blind'} for e in entries],
                      {'agentType': 'a-blind', 'model': 'sonnet'})
        self.subagent('agent-a2', [{**e, 'attributionAgent': 'a-seen'} for e in
                                   (user(ts(1), 'task'), assistant(ts(1, 10), 's3'))],
                      {'agentType': 'a-seen', 'model': 'sonnet'})
        row, _ = self.summarize()
        subagents = row['subagents']
        self.assertEqual(subagents.get('unknown_spawns_by_agent', {}).get('a-blind'), 1)
        self.assertNotIn('a-seen', subagents.get('unknown_spawns_by_agent', {}))
        self.assertEqual(subagents.get('late_resumes_by_agent', {}).get('a-blind', 0), 0)

    def test_a_meta_user_entry_after_a_long_gap_is_not_a_late_resume(self):
        self.session([assistant(ts(0), 'm1')])
        self.subagent('agent-a1', [{**e, 'attributionAgent': 'a-meta'} for e in
                                   (user(ts(1), 'task'), assistant(ts(1, 10), 's1'),
                                    {**user(ts(10, 0), 'meta note'), 'isMeta': True})],
                      {'agentType': 'a-meta', 'model': 'sonnet'})
        row, _ = self.summarize()
        self.assertEqual(row['subagents'].get('late_resumes_by_agent', {}).get('a-meta', 0), 0)

    def test_subagent_tool_use_counts_but_not_human_prompts(self):
        self.session([user(ts(0), 'hello'), assistant(ts(0, 5), 'm1', tools=[('t1', 'Read', {})])])
        self.subagent('agent-a1', [user(ts(1), 'task prompt'),
                                   assistant(ts(2), 's1', tools=[('t2', 'Read', {}), ('t3', 'Grep', {})])],
                      {'agentType': 'Explore', 'model': 'sonnet'})
        row, _ = self.summarize()
        self.assertEqual(row['tools'], {'Read': 2, 'Grep': 1})
        self.assertEqual(row['human_prompts'], 1)


class TimeTest(Base):
    def test_active_minutes_ignore_gaps_over_five_minutes(self):
        self.session([
            user(ts(0), 'a'), assistant(ts(1), 'm1'), assistant(ts(2), 'm2'),
            assistant(ts(30), 'm3'), assistant(ts(31), 'm4'), assistant(ts(36), 'm5'),
        ])
        row, _ = self.summarize()
        self.assertEqual(row['first_ts'], ts(0))
        self.assertEqual(row['last_ts'], ts(36))
        self.assertEqual(row['wall_min'], 36.0)
        # 2 (first block) + 1 + 5 (second block); the 28 min gap is ignored
        self.assertEqual(row['active_min'], 8.0)

    def test_subagent_timestamps_extend_the_timeline(self):
        self.session([assistant(ts(0), 'm1'), assistant(ts(20), 'm2')])
        self.subagent('agent-a1', [assistant(ts(4), 's1'), assistant(ts(8), 's2'), assistant(ts(12), 's3'),
                                   assistant(ts(16), 's4')], {'agentType': 'x', 'model': 'haiku'})
        row, _ = self.summarize()
        self.assertEqual(row['wall_min'], 20.0)
        self.assertEqual(row['active_min'], 20.0)


class ContextTest(Base):
    def test_branches_cwd_and_ticket_keys(self):
        self.session([
            assistant(ts(0), 'm1', branch='feat/ABC-12/mfa', cwd='/a'),
            assistant(ts(1), 'm2', branch='main', cwd='/a'),
            assistant(ts(2), 'm3', branch='feat/ABC-12/mfa', cwd='/b'),
            assistant(ts(3), 'm4', branch='fix/XYZ-3/y-and-ABC-9', cwd='/b'),
            assistant(ts(4), 'm5', branch='', cwd='/b'),
        ])
        row, _ = self.summarize()
        self.assertEqual(row['branches'], ['feat/ABC-12/mfa', 'main', 'fix/XYZ-3/y-and-ABC-9'])
        self.assertEqual(row['ticket_keys'], ['ABC-12', 'XYZ-3', 'ABC-9'])
        self.assertEqual((row['cwd_first'], row['cwd_count']), ('/a', 2))
        self.assertEqual(row['project_dir'], 'C--Work-demo')
        self.assertEqual(row['session_id'], SID)

    def test_ticket_key_pattern_from_profile_replaces_the_default(self):
        self.session([assistant(ts(0), 'm1', branch='feat/PRJ42/x-ABC-12'),
                      assistant(ts(1), 'm2', branch='fix/PRJ7')])
        row, _ = metrics.summarize_session(SID, self.proj.name, self.main_path(), [],
                                           ticket_key=re.compile(r'PRJ\d+'))
        self.assertEqual(row['ticket_keys'], ['PRJ42', 'PRJ7'])

    def test_ticket_key_pattern_with_a_group_still_returns_whole_matches(self):
        self.session([assistant(ts(0), 'm1', branch='feat/PRJ42/x')])
        row, _ = metrics.summarize_session(SID, self.proj.name, self.main_path(), [],
                                           ticket_key=re.compile(r'(PRJ)(\d+)'))
        self.assertEqual(row['ticket_keys'], ['PRJ42'])

    def test_empty_matches_are_not_ticket_keys(self):
        self.session([assistant(ts(0), 'm1', branch='feat/PRJ42/x'), assistant(ts(1), 'm2', branch='main')])
        row, _ = metrics.summarize_session(SID, self.proj.name, self.main_path(), [],
                                           ticket_key=re.compile(r'PRJ\d+|[A-Z]*'))
        self.assertEqual(row['ticket_keys'], ['PRJ42'])

    def test_scan_applies_the_ticket_key_pattern(self):
        self.session([assistant(ts(0), 'm1', branch='feat/PRJ42/x')])
        self.scan(ticket_key=re.compile(r'PRJ\d+'))
        self.assertEqual(self.read_rows()[0]['ticket_keys'], ['PRJ42'])

    def test_branches_capped_at_twenty(self):
        self.session([assistant(ts(i), f'm{i}', branch=f'b{i}') for i in range(30)])
        row, _ = self.summarize()
        self.assertEqual(len(row['branches']), 20)
        self.assertEqual(row['branches'][0], 'b0')

    def test_last_title_and_agent_name_win(self):
        self.session([
            {'type': 'custom-title', 'customTitle': 'first', 'sessionId': SID},
            assistant(ts(0), 'm1'),
            {'type': 'custom-title', 'customTitle': 'second', 'sessionId': SID},
            {'type': 'agent-name', 'agentName': 'alpha', 'sessionId': SID},
            {'type': 'agent-name', 'agentName': 'beta', 'sessionId': SID},
        ])
        row, _ = self.summarize()
        self.assertEqual((row['title'], row['agent_name']), ('second', 'beta'))


class ToolsTest(Base):
    def test_tool_skill_and_question_counts(self):
        self.session([
            assistant(ts(0), 'm1', tools=[('t1', 'Bash', {'command': 'git status'}),
                                          ('t2', 'Skill', {'skill': 'interview'})]),
            assistant(ts(1), 'm2', tools=[('t3', 'Skill', {'skill': 'interview'}),
                                          ('t4', 'Skill', {'skill': 'build'}),
                                          ('t5', 'AskUserQuestion', {'questions': []})]),
            assistant(ts(2), 'm3', tools=[('t6', 'Bash', {'command': 'git status'})]),
        ])
        row, _ = self.summarize()
        self.assertEqual(row['tools'], {'Bash': 2, 'Skill': 3, 'AskUserQuestion': 1})
        self.assertEqual(row['skills_invoked'], {'interview': 2, 'build': 1})
        self.assertEqual(row['ask_user_questions'], 1)

    def test_a_tool_call_without_a_string_id_counts_as_its_own_call(self):
        for name, ids in (('a list', {'id': ['x']}), ('an object', {'id': {'x': 'y'}}),
                          ('a number', {'id': 7}), ('no id', {})):
            with self.subTest(name):
                good = assistant(ts(0), 'm1', tools=[('t1', 'Read', {})])
                bad = assistant(ts(1), 'm2', tools=[('', 'Bash', {}), ('', 'Edit', {})])
                for block in bad['message']['content']:
                    del block['id']
                    block.update(ids)
                self.session([good, good, bad])
                row, _ = self.summarize()
                self.assertEqual(row['tools'], {'Read': 1, 'Bash': 1, 'Edit': 1})
                self.assertEqual(row['tool_trigrams'], {'Read>Bash>Edit': 1})

    def test_a_tool_name_that_is_not_a_string_counts_as_unknown(self):
        for name, bad in (('a list', ['x']), ('an object', {'x': 'y'})):
            with self.subTest(name):
                self.session([assistant(ts(0), 'm1', tools=[('t1', bad, {})])])
                row, _ = self.summarize()
                self.assertEqual(row['tools'], {'unknown': 1})

    def test_bash_shapes_ranked_and_capped(self):
        cmds = ['git status'] * 3 + ['git log -n 5'] * 2 + [f'tool{i} run' for i in range(20)]
        entries = [assistant(ts(i), f'm{i}', tools=[(f't{i}', 'Bash', {'command': c})])
                   for i, c in enumerate(cmds)]
        self.session(entries)
        row, _ = self.summarize()
        shapes = row['bash_shapes']
        self.assertEqual(len(shapes), 15)
        self.assertEqual(list(shapes.items())[:2], [('git status', 3), ('git log -n', 2)])


class ShapeTest(unittest.TestCase):
    def shape(self, cmd):
        return metrics.normalize_shape(cmd)

    def test_keeps_first_three_words(self):
        self.assertEqual(self.shape('git commit -m message extra words'), 'git commit -m')

    def test_replaces_quoted_strings_and_paths(self):
        self.assertEqual(self.shape('grep "needle in haystack" src/deep/file.ts'), 'grep <str> src/<path>')
        self.assertEqual(self.shape('cat /c/data/me/x.txt'), 'cat /c/<path>')
        self.assertEqual(self.shape('ls C:\\Work\\repo\\src'), 'ls C:/<path>')

    def test_drops_numbers_hashes_and_uuids(self):
        self.assertEqual(self.shape('git show 3f2a9c1d7b'), 'git show <id>')
        self.assertEqual(self.shape('git log -n 50'), 'git log -n')
        self.assertEqual(self.shape('kill 12345 678'), 'kill <id> <id>')
        self.assertEqual(self.shape('curl 123e4567-e89b-12d3-a456-426614174000'), 'curl <id>')
        self.assertEqual(self.shape('python3 script.py'), 'python3 script.py')

    def test_flag_values_and_env_assignments_are_not_kept(self):
        self.assertEqual(self.shape('curl --header=abc123 x'), 'curl --header=<str> x')
        self.assertEqual(self.shape(f'{TK}=abcdef123456 npm test'), f'{TK}=<str> npm test')

    def test_long_secret_like_words_are_not_kept(self):
        shape = self.shape(f'curl -u {FAKE_KEY} url')
        self.assertNotIn(FAKE_KEY, shape)
        self.assertNotIn('A1b2C3d4', shape)
        self.assertIn('<id>', shape)

    def test_skips_cd_prefix_and_cuts_at_control_operators(self):
        self.assertEqual(self.shape('cd /c/Work/app && npm run test | tail -5'), 'npm run test')
        self.assertEqual(self.shape('git status; git diff'), 'git status')
        self.assertEqual(self.shape('cd /c/Work/app'), 'cd /c/<path>')

    def test_a_command_substitution_as_a_variable_value_is_dropped(self):
        self.assertEqual(self.shape('B=$(git rev-parse --abbrev-ref HEAD)'), 'B=<str>')
        self.assertEqual(self.shape('B=$(git branch | grep x) && echo $B'), 'B=<str>')
        self.assertEqual(self.shape('N=$(wc -l < $(ls f)) ; echo $N'), 'N=<str>')
        self.assertEqual(self.shape('B=$(git log --format=%H \\'), 'B=<str>')
        self.assertEqual(self.shape('V=$(cat v) npm test'), 'V=<str> npm test')
        self.assertEqual(self.shape('TK=x npm test'), 'TK=<str> npm test')

    def test_multiline_uses_first_line_only(self):
        self.assertEqual(self.shape('git commit -F - <<EOF\nbody line\nEOF'), 'git commit -F')

    def test_unterminated_quote_is_dropped(self):
        self.assertEqual(self.shape('echo "never closed text'), 'echo <str>')

    def test_empty_and_non_string(self):
        self.assertEqual(self.shape(''), '')
        self.assertEqual(self.shape(None), '')


class FrictionTest(Base):
    def test_friction_counts(self):
        self.session([
            assistant(ts(0), 'm1', tools=[('t1', 'Bash', {'command': 'rm x'}), ('t2', 'Edit', {})]),
            result(ts(1), 't1', 'denied', is_error=True, toolDenialKind='permission-rule'),
            result(ts(1, 1), 't2', 'no', is_error=True, toolDenialKind='user-rejected'),
            user(ts(2), [{'type': 'text', 'text': '[Request interrupted by user for tool use]'}]),
            user(ts(3), [{'type': 'text', 'text': '[Request interrupted by user]'}]),
            user(ts(3, 5), '[Request interrupted by user]'),
            assistant(ts(4), 'm2', tools=[('t3', 'Bash', {'command': 'git push'}),
                                          ('t4', 'Bash', {'command': 'x'}),
                                          ('t5', 'Bash', {'command': 'y'}),
                                          ('t6', 'Read', {})]),
            result(ts(5), 't3', 'PreToolUse:Bash hook error: nope', is_error=True),
            result(ts(5, 1), 't4', 'Blocked: use another tool', is_error=True),
            result(ts(5, 2), 't5', 'Denied by Enterprise policy setting', is_error=True),
            result(ts(5, 3), 't6', 'PreToolUse: appears in a normal result', is_error=False),
            {'type': 'system', 'subtype': 'compact_boundary', 'timestamp': ts(6)},
            {'type': 'system', 'subtype': 'compact_boundary', 'timestamp': ts(7)},
            {'type': 'system', 'subtype': 'other', 'timestamp': ts(8)},
            result(ts(9), 'unknown-id', 'x', is_error=True, toolDenialKind='permission-rule'),
        ])
        row, _ = self.summarize()
        f = row['friction']
        self.assertEqual(f['interrupts'], 3)
        self.assertEqual(f['hook_blocks'], 1)
        self.assertEqual(f['policy_blocks'], 2)
        self.assertEqual(f['compactions'], 2)
        self.assertEqual(f['denials']['total'], 3)
        self.assertEqual(f['denials']['by_kind'], {'permission-rule': 2, 'user-rejected': 1})
        self.assertEqual(f['denials']['by_tool'], {'Bash': 1, 'Edit': 1, 'unknown': 1})
        self.assertEqual(f['denials']['by_kind_tool']['permission-rule:Bash'], 1)

    def test_a_denied_result_without_a_string_id_is_a_denial_of_an_unknown_tool(self):
        for name, bad in (('a list', ['x']), ('an object', {'x': 'y'})):
            with self.subTest(name):
                self.session([assistant(ts(0), 'm1', tools=[('t1', 'Bash', {'command': 'x'})]),
                              result(ts(1), bad, 'no', is_error=True, toolDenialKind='user-rejected')])
                row, _ = self.summarize()
                self.assertEqual(row['friction']['denials']['by_kind_tool'], {'user-rejected:unknown': 1})

    def test_a_denial_kind_that_is_not_a_string_counts_as_unknown(self):
        for name, bad in (('a list', ['x']), ('an object', {'x': 'y'})):
            with self.subTest(name):
                self.session([assistant(ts(0), 'm1', tools=[('t1', 'Bash', {'command': 'x'})]),
                              result(ts(1), 't1', 'no', is_error=True, toolDenialKind=bad)])
                row, _ = self.summarize()
                self.assertEqual(row['friction']['denials'],
                                 {'total': 1, 'by_kind': {'unknown': 1}, 'by_tool': {'Bash': 1},
                                  'by_kind_tool': {'unknown:Bash': 1}})

    def test_clean_session_has_zero_friction(self):
        self.session([user(ts(0), 'hi'), assistant(ts(1), 'm1')])
        row, _ = self.summarize()
        self.assertEqual(row['friction'], {
            'interrupts': 0,
            'denials': {'total': 0, 'by_kind': {}, 'by_tool': {}, 'by_kind_tool': {}},
            'hook_blocks': 0, 'policy_blocks': 0, 'compactions': 0})


class PromptTest(Base):
    def test_human_prompts_and_slash_commands(self):
        self.session([
            user(ts(0), 'first prompt'),
            user(ts(1), 'human tagged', origin={'kind': 'human'}),
            user(ts(2), 'meta', isMeta=True),
            user(ts(3), 'summary of earlier', isCompactSummary=True),
            user(ts(4), 'bg done', origin={'kind': 'task-notification'}),
            user(ts(5), '<local-command-stdout>ok</local-command-stdout>'),
            result(ts(6), 't1', 'out'),
            user(ts(7), '[Request interrupted by user]'),
            user(ts(8), '<command-message>sample-skill</command-message>\n<command-name>/sample-skill</command-name>'),
            user(ts(9), '<command-name>/sample-skill</command-name><command-args>x</command-args>'),
            user(ts(10), '<command-name>clear</command-name>'),
            user(ts(11), '<system-reminder>\nThe date has changed.\n</system-reminder>'),
        ])
        row, prompts = self.summarize(prompt_excerpts='on')
        self.assertEqual(row['human_prompts'], 5)
        self.assertEqual(row['slash_commands'], {'/sample-skill': 2, '/clear': 1})
        self.assertEqual([p['text'] for p in prompts], ['first prompt', 'human tagged'])
        self.assertEqual(prompts[0], {'session_id': SID, 'ts': ts(0), 'text': 'first prompt'})

    def test_a_harness_reminder_is_not_a_prompt(self):
        self.session([user(ts(0), '  <system-reminder>Context left: 10%.</system-reminder>')])
        row, prompts = self.summarize()
        self.assertEqual((row['human_prompts'], prompts), (0, []))

    def test_a_slash_command_counts_as_a_prompt_but_is_not_cached(self):
        self.session([user(ts(0), '<command-message>tidy</command-message>\n<command-name>/tidy</command-name>'
                                  '\n<command-args>the whole repo</command-args>')])
        row, prompts = self.summarize()
        self.assertEqual((row['human_prompts'], row['slash_commands'], prompts), (1, {'/tidy': 1}, []))

    def test_prompt_text_is_truncated_to_200_chars(self):
        self.session([user(ts(0), 'word ' * 100)])
        _, prompts = self.summarize(prompt_excerpts='on')
        self.assertEqual(len(prompts[0]['text']), 200)


def dialog(when, tool_use_id, questions=1):
    asked = [{'question': f'q{n}'} for n in range(questions)]
    return assistant(when, 'm-' + tool_use_id, tools=[(tool_use_id, 'AskUserQuestion', {'questions': asked})])


def answered(when, tool_use_id, **extra):
    return result(when, tool_use_id, 'answered', toolUseResult={'questions': [], 'answers': {'q0': 'a'}}, **extra)


def decided(source, **fields):
    return {'permissionDecision': {'decision': 'accept', 'source': source, **fields}}


class UserCostTest(Base):
    def row_of(self, entries):
        self.session(entries)
        row, _ = self.summarize()
        return row

    def test_reply_minutes_add_the_waits_from_the_last_stop_to_each_typed_reply(self):
        self.subagent('agent-1', [dialog(ts(1), 's1'), answered(ts(3), 's1')])
        row = self.row_of([
            assistant(ts(0), 'm1', tools=[('t1', 'Read', {})]),
            result(ts(0, 20), 't1', 'out'),
            user(ts(2), 'first reply'),                        # 100 s from the tool result
            assistant(ts(3), 'm2'),
            user(ts(3, 40), '<command-name>/tidy</command-name>'),   # 40 s
            assistant(ts(4), 'm3'),
            user(ts(8), '[Request interrupted by user]'),
            user(ts(9), 'after the interrupt'),                # 60 s from the interrupt
        ])
        self.assertEqual(row['reply_min'], 3.3)                # 200 s, rounded once

    def test_a_wait_over_five_minutes_adds_five_whatever_the_active_gap_is(self):
        self.session([assistant(ts(0), 'm1'), user(ts(2), 'soon'),
                      assistant(ts(10), 'm2'), user(ts(40), 'late')])
        for gap in (constants.ACTIVE_GAP_SECONDS, 60, 3600):
            with self.subTest(active_gap=gap), \
                    mock.patch('anomaly_loop.constants.ACTIVE_GAP_SECONDS', gap), \
                    mock.patch('anomaly_loop.hosts.claude.transcript.ACTIVE_GAP_SECONDS', gap):
                row, _ = self.summarize()
                self.assertEqual(row['reply_min'], 7.0)

    def test_an_answered_dialog_adds_its_wait_and_a_dialog_result_is_a_stop(self):
        closed = {'questions': []}
        cases = [
            ('answered, then a typed reply', [answered(ts(3), 'd1'), user(ts(4), 'more')], 3.0),
            ('answered after the limit', [answered(ts(30), 'd1')], 5.0),
            ('closed', [result(ts(3), 'd1', 'closed', is_error=True, toolUseResult=closed)], 0.0),
            ('empty answers', [result(ts(3), 'd1', 'x', toolUseResult={**closed, 'answers': {}})], 0.0),
            ('closed, then a typed reply',
             [result(ts(3), 'd1', 'closed', is_error=True, toolUseResult=closed), user(ts(4), 'more')], 1.0),
        ]
        for name, after, minutes in cases:
            with self.subTest(name):
                row = self.row_of([assistant(ts(0), 'm1'), dialog(ts(1), 'd1'), *after])
                self.assertEqual(row['reply_min'], minutes)
        with self.subTest('another result between the call and the answer'):
            both = assistant(ts(1), 'm1', tools=[('d1', 'AskUserQuestion', {'questions': []}), ('t1', 'Read', {})])
            row = self.row_of([both, result(ts(2), 't1', 'out'), answered(ts(3), 'd1')])
            self.assertEqual(row['reply_min'], 2.0)

    def test_these_add_no_wait(self):
        stop = assistant(ts(0), 'm1')
        queued = {'type': 'attachment', 'timestamp': ts(2),
                  'attachment': {'type': 'queued_command', 'prompt': 'while you work'}}
        notice = user(ts(2), 'bg done', origin={'kind': 'task-notification'})
        relayed = user(ts(2), 'from another session', hostSaysNotTyped=True)
        prompted = [assistant(ts(0), 'm1', tools=[('t1', 'Bash', {'command': 'x'})]),
                    result(ts(4), 't1', 'out', **decided('user_temporary'))]
        cases = [
            ('no stop before the message', [user(ts(0), 'start'), assistant(ts(1), 'm1'), user(ts(2), 'go')], 1.0),
            ('a second message after one stop', [stop, user(ts(1), 'one'), user(ts(4), 'two')], 1.0),
            ('a queued command', [stop, queued], 0.0),
            ('a queued command leaves the stop', [stop, queued, user(ts(3), 'go')], 3.0),
            ('a task notification', [stop, notice], 0.0),
            ('a task notification leaves the stop', [stop, notice, user(ts(3), 'go')], 3.0),
            ('a message that was not typed', [stop, relayed], 0.0),
            ('a message that was not typed leaves the stop', [stop, relayed, user(ts(3), 'go')], 3.0),
            ('a permission prompt', prompted, 0.0),
            ('an unreadable stop time', [stop, assistant('not a time', 'm2'), user(ts(3), 'go')], 0.0),
            ('an unreadable reply time', [stop, user('not a time', 'go')], 0.0),
            ('a reply earlier than its stop', [assistant(ts(5), 'm1'), user(ts(3), 'go')], 0.0),
        ]
        for name, entries, minutes in cases:
            with self.subTest(name):
                self.assertEqual(self.row_of(entries)['reply_min'], minutes)

    def test_an_approval_is_a_result_the_user_decided_with_a_click(self):
        call = assistant(ts(0), 'm1', tools=[('t1', 'Bash', {'command': 'x'})])
        cases = [(source, call, decided(source), 1)
                 for source in ('user_temporary', 'user_permanent', 'user_reject')]
        cases += [(source, call, decided(source), 0) for source in ('user_abort', 'config', 'hook')]
        cases += [(f'{source} by a saved rule', call, decided(source, reasonType='rule', ruleSource='session'), 0)
                  for source in ('user_temporary', 'user_permanent')]
        cases += [(f'a dialog without answers, {source}', dialog(ts(0), 't1'),
                   {**decided(source), 'toolUseResult': shape}, 0)
                  for source, shape in (('user_temporary', {'questions': []}),
                                        ('user_reject', 'closed without an answer'))]
        for name, asked, extra, count in cases:
            with self.subTest(name):
                row = self.row_of([asked, result(ts(1), 't1', 'out', **extra)])
                self.assertEqual(row['approvals'], count)

    def test_approvals_cover_the_main_transcript_and_subagents_and_each_tool_call_once(self):
        allowed = result(ts(1), 't1', 'out', **decided('user_temporary'))
        self.subagent('agent-1', [
            assistant(ts(3), 's1', tools=[('t3', 'Bash', {'command': 'y'})]),
            result(ts(4), 't3', 'out', **decided('user_permanent')),
            allowed,
        ])
        row = self.row_of([
            assistant(ts(0), 'm1', tools=[('t1', 'Bash', {'command': 'x'})]),
            allowed,
            allowed,
            dialog(ts(2), 'd1', questions=4),
            answered(ts(3), 'd1', **decided('user_temporary')),
        ])
        self.assertEqual(row['approvals'], 3)

    def test_approvals_are_null_only_when_no_tool_result_has_a_decision(self):
        call = assistant(ts(0), 'm1', tools=[('t1', 'Read', {}), ('t2', 'Read', {})])
        bare, other = result(ts(1), 't1', 'out'), result(ts(2), 't2', 'out')
        cases = [
            ('no tool result', [user(ts(0), 'hi')], [], 0),
            ('results without the field', [call, bare, other], [], None),
            ('a field that is not an object', [call, result(ts(1), 't1', 'out', permissionDecision='x')], [], None),
            ('only a subagent result, without the field', [user(ts(0), 'hi')], [bare], None),
            ('one result with the field', [call, bare, result(ts(2), 't2', 'out', **decided('config'))], [], 0),
            ('the field only in a subagent', [call, bare],
             [result(ts(2), 't9', 'out', **decided('user_temporary'))], 1),
        ]
        for name, entries, sub_entries, count in cases:
            with self.subTest(name):
                self.subagent('agent-1', sub_entries)
                self.assertEqual(self.row_of(entries)['approvals'], count)

    def test_a_result_without_a_string_id_is_a_stop_but_no_approval(self):
        call = assistant(ts(0), 'm1', tools=[('t1', 'Bash', {'command': 'x'})])
        good = result(ts(1), 't1', 'out', **decided('user_temporary'))
        for name, ids in (('a list', {'tool_use_id': ['x']}), ('an object', {'tool_use_id': {'x': 'y'}}),
                          ('no id', {})):
            with self.subTest(name):
                block = {'type': 'tool_result', 'content': 'out', **ids}
                bad = user(ts(2), [block], **decided('user_temporary'))
                row = self.row_of([call, good, bad, user(ts(3), 'go')])
                self.assertEqual((row['approvals'], row['reply_min']), (1, 1.0))
                self.assertEqual(self.row_of([bad])['approvals'], 0)
                self.assertIsNone(self.row_of([user(ts(2), [block])])['approvals'])


class RepeatedDialogResultTest(Base):
    def test_a_dialog_written_twice_gives_one_wait(self):
        asked, reply = dialog(ts(1), 'd1'), answered(ts(3), 'd1')
        self.session([asked, reply, asked, reply])
        row, _ = self.summarize()
        self.assertEqual(row['reply_min'], 2.0)


class PromptExcerptsOptInTest(unittest.TestCase):
    """AC-19, D-8, D-43: `read_user` keeps a prompt excerpt only when `prompt_excerpts` is `on`. Assumed seam: the
    keyword `prompt_excerpts` of `read_user` carries the profile value (`None` when the key is unset)."""

    def read(self, **kwargs):
        prompts = []
        metrics.read_user(metrics.Accumulator(), user(ts(0), 'fix the login bug'), True, {}, prompts, SID, **kwargs)
        return prompts

    def test_no_excerpt_when_the_key_is_unset_or_off(self):
        for case, kwargs in (('unset', {}), ('none', {'prompt_excerpts': None}), ('off', {'prompt_excerpts': 'off'})):
            with self.subTest(case=case):
                self.assertEqual(self.read(**kwargs), [])

    def test_excerpt_kept_as_today_when_on(self):
        self.assertEqual(self.read(prompt_excerpts='on'),
                         [{'session_id': SID, 'ts': ts(0), 'text': 'fix the login bug'}])


class RedactTest(unittest.TestCase):
    def test_short_key_equals_value_credentials_caught_by_privacy_are_removed(self):
        """AC-20, D-8: shapes `privacy.privacy_problems` refuses (through `metrics.CREDENTIAL`) that the keyword rule of `redact` misses."""
        for source, value in (('pw=s3cr3t7', 's3cr3t7'), ('api_key=zx81', 'zx81'), ('passwd: hunter2', 'hunter2')):
            with self.subTest(source=source):
                text = metrics.redact(f'deploy with {source} then run tests')
                self.assertNotIn(value, text)
                self.assertIn('deploy with', text)
                self.assertIn('then run tests', text)
        self.assertNotIn('12345678', metrics.redact('Bearer\n12345678'))

    def test_long_token_runs_and_emails_removed_and_the_text_around_them_kept(self):
        for case, source, removed, kept in (
                ('long_token_run', 'key abcDEF0123456789abcdef0123456789 end', '0123456789abcdef', 'end'),
                ('email', 'mail someone.name@example.org please', '@', 'please')):
            with self.subTest(case=case):
                text = metrics.redact(source)
                self.assertNotIn(removed, text)
                self.assertIn(kept, text)

    def test_hex_and_base64_runs(self):
        for secret in ('deadbeef' * 5, 'QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo=', 'a1B2c3D4e5F6g7H8i9J0k1'):
            self.assertNotIn(secret, metrics.redact(f'x {secret} y'))

    def test_short_words_and_plain_paths_kept(self):
        self.assertEqual(metrics.redact('fix the login bug in src/app'), 'fix the login bug in src/app')
        self.assertIn('shared-team-policy-repo/plugins', metrics.redact('see shared-team-policy-repo/plugins now'))

    def test_url_query_removed_but_path_kept(self):
        text = metrics.redact('open https://example.com/a/b?code=abc&state=xyz now')
        self.assertIn('https://example.com/a/b', text)
        self.assertNotIn('code=', text)
        self.assertIn('now', text)

    def test_text_after_secret_keywords_dropped_on_same_line_only(self):
        text = metrics.redact(
            f'use the {PW} hunter2 here\nnext line stays\n{BR} abc.def\nmy API_{TK}=xyz1\nok')
        self.assertNotIn('hunter2', text)
        self.assertNotIn('abc.def', text)
        self.assertNotIn('xyz1', text)
        self.assertIn('next line stays', text)
        self.assertTrue(text.rstrip().endswith('ok'))

    def test_keyword_inside_other_words_is_not_a_trigger(self):
        self.assertEqual(metrics.redact('reduce tokens per session'), 'reduce tokens per session')

    def test_secret_in_prompt_cache_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / 'projects' / 'p'
            write_jsonl(proj / f'{SID}.jsonl', [user(ts(0), f'login with {PW} hunter2 ok')])
            metrics.scan(projects=root / 'projects', out_path=root / 'm.jsonl', state_path=root / 's.json',
                         cache_path=root / 'c.jsonl', now=datetime(2026, 10, 4, tzinfo=timezone.utc),
                         ticket_key=TICKET_KEY, prompt_excerpts='on')
            lines = (root / 'c.jsonl').read_text(encoding='utf-8')
            self.assertNotIn('hunter2', lines)
            self.assertIn('login with', lines)


class ScanTest(Base):
    def test_incremental_scan_skips_unchanged_and_upserts_changed(self):
        self.session([user(ts(0), 'one'), assistant(ts(1), 'm1', out=5)])
        other = '22222222-aaaa-bbbb-cccc-000000000002'
        self.session([user(ts(0, hour=9), 'other'), assistant(ts(1, hour=9), 'o1', out=1)], sid=other)

        first = self.scan()
        self.assertEqual((first['processed'], first['skipped'], first['rows']), (2, 0, 2))
        self.assertEqual(first['unreadable'], [])
        rows = self.read_rows()
        self.assertEqual([r['session_id'] for r in rows], [other, SID])  # sorted by first_ts

        second = self.scan()
        self.assertEqual((second['processed'], second['skipped'], second['rows']), (0, 2, 2))

        with open(self.main_path(), 'a', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps(assistant(ts(2), 'm2', out=95)) + '\n')
        third = self.scan()
        self.assertEqual((third['processed'], third['skipped'], third['rows']), (1, 1, 2))
        rows = {r['session_id']: r for r in self.read_rows()}
        self.assertEqual(rows[SID]['tokens']['main']['claude-opus-4']['output'], 100)
        self.assertEqual(rows[other]['tokens']['main']['claude-opus-4']['output'], 1)

    def test_an_unreadable_session_does_not_stop_the_scan_of_the_others(self):
        bad = '22222222-aaaa-bbbb-cccc-000000000002'
        cases = [
            ('a list as branch', [assistant(ts(1), 'b1', branch=['x'])], 'TypeError'),
            ('a lone surrogate in the row', [assistant(ts(1), 'b1', branch='a\ud800')], 'UnicodeEncodeError'),
            ('a lone surrogate in a prompt', [user(ts(1), 'a\ud800'), assistant(ts(2), 'b1')], 'UnicodeEncodeError'),
        ]
        for case, entries, error_name in cases:
            with self.subTest(case):
                self.tearDown()
                self.setUp()
                self.session([assistant(ts(0), 'm1')])
                self.session(entries, sid=bad)
                found = self.scan(prompt_excerpts='on')
                self.assertEqual(found['unreadable'], [(bad, error_name)])
                self.assertEqual((found['processed'], found['skipped'], found['rows']), (1, 0, 1))
                self.assertEqual([r['session_id'] for r in self.read_rows()], [SID])

    def test_a_session_that_turns_unreadable_keeps_its_row_and_prompts_and_is_read_again(self):
        entries = [user(ts(0), 'kept prompt'), assistant(ts(1), 'm1')]
        self.session(entries)
        self.scan(prompt_excerpts='on')
        rows, cache = self.read_rows(), self.read_cache()
        self.session([*entries, assistant(ts(2), 'm2', branch=['x'])])
        for run in ('the files changed', 'the files did not change'):
            with self.subTest(run):
                found = self.scan(prompt_excerpts='on')
                self.assertEqual(found['unreadable'], [(SID, 'TypeError')])
                self.assertEqual((found['processed'], found['skipped']), (0, 0))
                self.assertEqual(self.read_rows(), rows)
                self.assertEqual(self.read_cache(), cache)

    def test_an_oserror_from_reading_a_session_still_reaches_the_caller(self):
        self.session([assistant(ts(0), 'm1')])
        with mock.patch('anomaly_loop.hosts.claude.transcript.summarize_session',
                        side_effect=PermissionError(13, 'denied')):
            with self.assertRaises(PermissionError):
                self.scan()

    def test_changed_subagent_file_triggers_reprocess(self):
        self.session([assistant(ts(0), 'm1')])
        self.subagent('agent-a1', [assistant(ts(1), 's1', out=3)], {'agentType': 'x', 'model': 'haiku'})
        self.scan()
        self.subagent('agent-a1', [assistant(ts(1), 's1', out=3), assistant(ts(2), 's2', out=4)],
                      {'agentType': 'x', 'model': 'haiku'})
        again = self.scan()
        self.assertEqual(again['processed'], 1)
        self.assertEqual(self.read_rows()[0]['tokens']['subagent']['claude-opus-4']['output'], 7)

    def test_full_scan_reprocesses_everything(self):
        self.session([assistant(ts(0), 'm1')])
        self.scan()
        again = self.scan(full=True)
        self.assertEqual((again['processed'], again['skipped']), (1, 0))

    def test_full_scan_backfills_spawn_seconds_into_rows_written_before(self):
        self.session([assistant(ts(0), 'm1')])
        self.subagent('agent-a1', [assistant(ts(1), 's1'), assistant(ts(2), 's2')],
                      {'agentType': 'Explore', 'model': 'sonnet'})
        self.scan()
        old_rows = self.read_rows()
        for row in old_rows:
            row['subagents'].pop('seconds_by_type', None)
            row['subagents'].pop('seconds_by_model', None)
        self.out.write_text(''.join(json.dumps(row) + '\n' for row in old_rows), encoding='utf-8')

        self.assertEqual(self.scan()['skipped'], 1)
        self.assertNotIn('seconds_by_type', self.read_rows()[0]['subagents'])

        self.scan(full=True)
        subagents = self.read_rows()[0]['subagents']
        self.assertEqual(subagents.get('seconds_by_type'), {'Explore': 60})
        self.assertEqual(subagents.get('seconds_by_model'), {'sonnet': 60})
        self.assertEqual((subagents['count'], subagents['by_type'], subagents['by_model']),
                         (1, {'Explore': 1}, {'sonnet': 1}))

    def test_state_without_matching_row_forces_reprocess(self):
        self.session([assistant(ts(0), 'm1')])
        self.scan()
        self.out.unlink()
        again = self.scan()
        self.assertEqual(again['processed'], 1)
        self.assertEqual(len(self.read_rows()), 1)

    def test_output_is_utf8_lf_one_json_per_line(self):
        self.session([{'type': 'custom-title', 'customTitle': 'caf\u00e9 \u2192 ok', 'sessionId': SID},
                      assistant(ts(0), 'm1')])
        self.scan()
        raw = self.out.read_bytes()
        self.assertNotIn(b'\r', raw)
        self.assertTrue(raw.endswith(b'\n'))
        self.assertEqual(json.loads(raw.decode('utf-8'))['title'], 'caf\u00e9 \u2192 ok')

    def test_session_without_timestamps_produces_no_row_but_is_remembered(self):
        self.session([{'type': 'custom-title', 'customTitle': 't', 'sessionId': SID}])
        first = self.scan()
        self.assertEqual(first['rows'], 0)
        self.assertEqual(self.scan()['skipped'], 1)

    def test_prompt_cache_prunes_old_and_replaces_per_session(self):
        self.session([user('2026-08-01T10:00:00.000Z', 'ancient'), user(ts(0, day=3), 'recent one'),
                      assistant(ts(1, day=3), 'm1')])
        stale = {'session_id': 'gone', 'ts': '2026-07-01T00:00:00.000Z', 'text': 'stale'}
        keep = {'session_id': 'keep', 'ts': '2026-10-02T00:00:00.000Z', 'text': 'kept'}
        self.cache.parent.mkdir(parents=True)
        self.cache.write_text('\n'.join(json.dumps(x) for x in (stale, keep)) + '\n', encoding='utf-8')
        self.scan(prompt_excerpts='on')
        texts = sorted(r['text'] for r in self.read_cache())
        self.assertEqual(texts, ['kept', 'recent one'])
        with open(self.main_path(), 'a', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps(user(ts(5, day=3), 'newer')) + '\n')
        self.scan(prompt_excerpts='on')
        texts = sorted(r['text'] for r in self.read_cache())
        self.assertEqual(texts, ['kept', 'newer', 'recent one'])

    def test_scan_with_excerpts_off_empties_a_prompt_cache_filled_before(self):
        """D-43 (Amended 2026-12-02): excerpts kept before the change or before a switch to off go at the next run."""
        self.session([user(ts(0, day=3), 'recent one'), assistant(ts(1, day=3), 'm1')])
        keep = {'session_id': 'keep', 'ts': '2026-10-02T00:00:00.000Z', 'text': 'kept'}
        self.cache.parent.mkdir(parents=True)
        self.cache.write_text(json.dumps(keep) + '\n', encoding='utf-8')
        self.scan()
        self.assertEqual(self.read_cache(), [])

    def test_cli_rejects_missing_command(self):
        code, _, err = run_cli()
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith('anomaly: '))


class SkillsUsedTest(unittest.TestCase):
    def test_skills_invoked_and_slash_commands_give_one_set_of_bare_names(self):
        row = {'skills_invoked': {'alpha': 2, 'beta': 1}, 'slash_commands': {'/gamma': 3, '/alpha': 1}}
        self.assertEqual(metrics.skills_used(row), {'alpha', 'beta', 'gamma'})

    def test_a_name_with_and_without_the_slash_is_the_same_skill(self):
        row = {'skills_invoked': {'/delta': 1}, 'slash_commands': {'/delta': 1}}
        self.assertEqual(metrics.skills_used(row), {'delta'})

    def test_a_plugin_qualified_name_counts_as_itself_and_as_its_bare_name(self):
        row = {'skills_invoked': {'pack:epsilon': 1}, 'slash_commands': {'/pack:zeta': 1}}
        used = metrics.skills_used(row)
        self.assertEqual(used, {'pack:epsilon', 'epsilon', 'pack:zeta', 'zeta'})
        self.assertNotIn('other:epsilon', used)

    def test_a_bare_name_does_not_count_as_a_qualified_one(self):
        self.assertNotIn('pack:eta', metrics.skills_used({'slash_commands': {'/eta': 1}}))

    def test_rows_without_the_fields_or_with_odd_values_give_an_empty_set(self):
        for row in ({}, {'skills_invoked': None, 'slash_commands': None}, {'skills_invoked': {'': 1, ' ': 1, 7: 1}},
                    {'slash_commands': {'/': 1}}):
            self.assertEqual(metrics.skills_used(row), frozenset())

    def test_list_values_from_older_rows_are_read_like_the_counted_form(self):
        self.assertEqual(metrics.skills_used({'skills_invoked': ['theta'], 'slash_commands': ['/iota']}),
                         {'theta', 'iota'})


class MetricsHostPartitionTest(Base):
    """AC-10, D-1, D-2: (host, session_id) upsert, legacy host='claude' fallback, 6 required core fields,
    and clean no-op for hosts without a TranscriptImporter."""

    def core_row(self, session_id=SID, host='antigravity', **extra):
        row = {
            'session_id': session_id,
            'first_ts': ts(0),
            'last_ts': ts(10),
            'wall_min': 10.0,
            'active_min': 8.0,
        }
        if host is not None:
            row['host'] = host
        row.update(extra)
        return row

    def test_upsert_keys_by_host_and_session_id_and_preserves_legacy_claude_rows(self):
        legacy_keep = '22222222-aaaa-bbbb-cccc-000000000002'
        legacy_reimport = '33333333-aaaa-bbbb-cccc-000000000003'
        write_jsonl(self.out, [
            self.core_row(SID, host='antigravity', weighted=None, skills_invoked={'demo:ag': 1}),
            self.core_row(legacy_keep, host=None, weighted=500.0),
            self.core_row(legacy_reimport, host=None, weighted=1.0),
        ])
        self.session([user(ts(0), 'claude run'), assistant(ts(1), 'm1', out=5)], sid=SID)
        self.session([user(ts(2), 'legacy reimport'), assistant(ts(3), 'm2', out=9)], sid=legacy_reimport)

        self.scan()
        rows = self.read_rows()
        by_key = {(r.get('host'), r['session_id']): r for r in rows}
        self.assertEqual(len(rows), 4, rows)
        self.assertIn(('antigravity', SID), by_key)
        self.assertIn(('claude', SID), by_key)
        self.assertIn(('claude', legacy_keep), by_key)
        self.assertIn(('claude', legacy_reimport), by_key)
        self.assertIsNone(by_key[('antigravity', SID)]['weighted'])
        self.assertEqual(by_key[('antigravity', SID)]['skills_invoked'], {'demo:ag': 1})
        self.assertEqual(by_key[('claude', SID)]['tokens']['main']['claude-opus-4']['output'], 5)
        self.assertEqual(by_key[('claude', legacy_reimport)]['tokens']['main']['claude-opus-4']['output'], 9)

        with open(self.main_path(SID), 'a', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps(assistant(ts(4), 'm3', out=20)) + '\n')
        self.scan()
        after = {(r.get('host'), r['session_id']): r for r in self.read_rows()}
        self.assertEqual(after[('claude', SID)]['tokens']['main']['claude-opus-4']['output'], 25)
        self.assertEqual(after[('antigravity', SID)], by_key[('antigravity', SID)])

    def test_scan_ignores_rows_missing_any_of_the_six_required_core_fields(self):
        valid_ag = self.core_row('ag-ok', host='antigravity')
        invalid = [
            {**self.core_row('bad-host', host='antigravity'), 'host': ''},
            {k: v for k, v in self.core_row('bad-sid').items() if k != 'session_id'},
            {k: v for k, v in self.core_row('bad-first').items() if k != 'first_ts'},
            {k: v for k, v in self.core_row('bad-last').items() if k != 'last_ts'},
            {k: v for k, v in self.core_row('bad-wall').items() if k != 'wall_min'},
            {k: v for k, v in self.core_row('bad-active').items() if k != 'active_min'},
        ]
        write_jsonl(self.out, [valid_ag, *invalid])
        self.session([assistant(ts(0), 'm1', out=5)], sid=SID)

        self.scan()
        keys = {(r.get('host'), r.get('session_id')) for r in self.read_rows()}
        self.assertEqual(keys, {('antigravity', 'ag-ok'), ('claude', SID)})

    def test_measure_on_host_without_transcript_importer_noops_cleanly(self):
        self.session([assistant(ts(0), 'm1', out=5)], sid=SID)
        for host in ('antigravity', 'generic'):
            with self.subTest(host=host):
                home = self.root / f'home-{host}'
                data = self.root / f'data-{host}'
                code, _, err = run_cli('measure', '--host', host, '--home', str(home), '--data', str(data),
                                       '--projects', str(self.projects))
                self.assertEqual((code, err), (0, ''))
                out_file = home / 'metrics.jsonl'
                rows = [json.loads(l) for l in out_file.read_text(encoding='utf-8').splitlines()] if out_file.exists() else []
                self.assertEqual(rows, [])

                missing = self.root / 'no-such-projects'
                q_code, q_out, q_err = run_cli('measure', '--host', host, '--quiet', '--home', str(home),
                                               '--data', str(data), '--projects', str(missing))
                self.assertEqual((q_code, q_out, q_err), (0, '', ''))

    def test_scan_on_host_without_transcript_importer_noops_and_preserves_existing_rows(self):
        existing = self.core_row('keep-me', host='claude', weighted=42.0)
        write_jsonl(self.out, [existing])
        before = self.out.read_bytes()
        self.session([assistant(ts(0), 'm1', out=5)], sid=SID)

        result = self.scan(host='antigravity')
        self.assertEqual(result, {'processed': 0, 'skipped': 0, 'rows': 1, 'unreadable': []})
        self.assertEqual(self.out.read_bytes(), before)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.cache.exists())

    def test_measure_summary_counts_only_active_host_rows(self):
        ag_row = self.core_row('ag-1', host='antigravity', first_ts='2025-01-01T00:00:00.000Z',
                               last_ts='2025-01-01T01:00:00.000Z', weighted=999_999.0, skipped_entries=7,
                               subagents={'seconds_by_type': {'Explore': 500}})
        write_jsonl(self.out, [ag_row])
        self.session([assistant(ts(0), 'm1', out=5)], sid=SID)

        code, out, err = run_cli('measure', '--host', 'claude', '--home', str(self.root / 'home'),
                                 '--data', str(self.root / 'data'), '--projects', str(self.projects))
        self.assertEqual((code, err), (0, ''))
        lines = out.splitlines()
        self.assertIn('metrics: processed 1, skipped 0, rows 1', lines)
        self.assertIn('range: 2026-10-01 to 2026-10-01', lines)
        self.assertIn('weighted tokens: 288', lines)
        self.assertNotIn('Explore', out)
        self.assertNotIn('not measured:', out)


if __name__ == '__main__':
    unittest.main()
