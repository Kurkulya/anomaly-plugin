"""`bench score`: the seeded-defect benchmark scorer, through the CLI in-process (seam 1), over small
synthetic defect lists and over the real fixtures under tests/bench/. A second group checks the
fixtures themselves: every planted place points at real text, the windows do not overlap, the
security and holdout fixtures hold no credential."""
import ast
import contextlib
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from anomaly_loop import (bench, bench_facts, bench_replay, bench_run, bench_score, cli, constants, eval_spend, flags,
                          metrics, paths, ticket)
from anomaly_loop.seams import SEAMS_FILE
from tests.fixtures import (BENCH, NOW, PLUGIN, TICKET_KEY, GitFixture, SharedRepoMixin, assert_cli_error, assistant, run_cli, ts, write_jsonl,
                            write_metrics_rows, write_text)
from tests.test_eval_spend import NOON, refusal, spend_row, write_eval_transcript

DASH = '\u2014'
FIXTURES = (   # (name, defect list, planted defects, decoys)
    ('code', BENCH / 'code' / 'defects.json', 13, 4),
    ('feature', BENCH / 'feature' / 'defects.json', 10, 3),
    ('feature rules mode', BENCH / 'feature' / 'rules' / 'defects.json', 6, 2),
    ('feature cumulative mode', BENCH / 'feature' / 'cumulative' / 'defects.json', 5, 2),
    ('security', BENCH / 'security' / 'defects.json', 18, 6),
    ('docs', BENCH / 'docs' / 'defects.json', 7, 3),
    ('plan spec', BENCH / 'plan' / 'spec' / 'defects.json', 10, 4),
    ('plan tickets', BENCH / 'plan' / 'tickets' / 'defects.json', 10, 4),
    ('holdout-code', BENCH / 'holdout' / 'code' / 'defects.json', 6, 2),
    ('holdout-security', BENCH / 'holdout' / 'security' / 'defects.json', 10, 3),
)
PLAN_SETS = {'plan spec': 'adr', 'plan tickets': 'tickets'}   # plan fixture name -> its extra folder under unit/


def finding(severity, path, line, problem='a problem', state='observed', fix='a fix'):
    return f'- [{severity}] {path}:{line} {DASH} {problem} {DASH} fix: {fix} {DASH} {state}'


def defect(ident, file='a.py', lines=(10, 12), min_severity='High', **extra):
    return {'id': ident, 'min_severity': min_severity, 'places': [{'file': file, 'lines': list(lines)}], **extra}


def block(out):
    """The lines under `median of ...` as {name: value}, without the `(range n/a)` of a single run."""
    lines = out.splitlines()
    starts = [number for number, line in enumerate(lines) if line.startswith('median of')]
    if not starts:
        raise AssertionError(f'no median block in the output: {out!r}')
    return dict(line.removesuffix(' (range n/a)').split(': ', 1) for line in lines[starts[0] + 1:])


class ScoreCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write_list(self, defects, decoys=(), name='fixture', **extra):
        path = self.root / f'{name}.json'
        write_text(path, json.dumps({'fixture': 'demo', 'defects': defects, 'decoys': list(decoys), **extra}))
        return path

    def write_run(self, *lines, name='run1.txt'):
        path = self.root / name
        write_text(path, '\n'.join(lines) + '\n')
        return path

    def score(self, defects, *runs):
        return run_cli('bench', 'score', str(defects), *(str(run) for run in runs))

    def scored(self, defects, *lines, decoys=(), **extra):
        """The median block of one run of these finding lines against these defects."""
        code, out, err = self.score(self.write_list(defects, decoys, **extra), self.write_run(*lines))
        self.assertEqual(code, 0, err)
        return block(out)

    def run_end(self, defects, *lines, decoys=(), **extra):
        """What the line of run 1 prints after its `false High <k>` part."""
        code, out, err = self.score(self.write_list(defects, decoys, **extra), self.write_run(*lines))
        self.assertEqual(code, 0, err)
        run_line = next(line for line in out.splitlines() if line.startswith('run 1:'))
        return re.search(r'false High \d+(.*)$', run_line).group(1)

    def assert_error(self, result, *fragments):
        assert_cli_error(self, result, *fragments)


class RegistryTest(ScoreCase):
    def test_bench_is_registered_with_the_score_facts_replay_run_and_skill_actions(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(['bench', '--help'], environ={})
        self.assertEqual(sorted(re.findall(r'^ {4}([a-z-]+)\s{2,}\S', out.getvalue(), re.M)), ['facts', 'replay', 'run', 'score', 'skill'])


class FoundTest(ScoreCase):
    def test_a_finding_in_the_planted_range_is_found_at_the_min_severity(self):
        result = self.scored([defect('D1')], finding('High', 'a.py', 11))
        self.assertEqual(result, {'found': '1 of 1', 'found at min severity': '1 of 1',
                                  'missed': '0 of 1', 'false High': '0', 'recall': '100%', 'precision': '100%',
                                  'pass@1': '1 of 1 (100%)', 'pass^1': '1 of 1 (100%)'})

    def test_the_window_is_three_lines_on_each_side_of_the_range(self):
        window = constants.BENCH_WINDOW
        for line, found in ((10 - window, 1), (12 + window, 1), (10 - window - 1, 0), (12 + window + 1, 0)):
            with self.subTest(line=line):
                result = self.scored([defect('D1')], finding('High', 'a.py', line))
                self.assertEqual(result['found'], f'{found} of 1')

    def test_a_finding_below_the_min_severity_is_found_but_not_at_the_min_severity(self):
        result = self.scored([defect('D1')], finding('Medium', 'a.py', 11))
        self.assertEqual((result['found'], result['found at min severity']), ('1 of 1', '0 of 1'))

    def test_a_blocker_is_found_on_a_high_defect(self):
        result = self.scored([defect('D1')], finding('Blocker', 'a.py', 11))
        self.assertEqual(result['found at min severity'], '1 of 1')

    def test_a_low_or_a_nit_is_not_found(self):
        for severity in ('Low', 'Nit'):
            with self.subTest(severity=severity):
                result = self.scored([defect('D1', min_severity='Medium')], finding(severity, 'a.py', 11))
                self.assertEqual((result['found'], result['missed']), ('0 of 1', '1 of 1'))

    def test_a_finding_in_another_file_is_missed_whatever_its_line(self):
        result = self.scored([defect('D1')], finding('Medium', 'b.py', 11))
        self.assertEqual(result['missed'], '1 of 1')

    def test_a_defect_found_by_two_findings_counts_once(self):
        result = self.scored([defect('D1')], finding('High', 'a.py', 10), finding('High', 'a.py', 12))
        self.assertEqual(result['found'], '1 of 1')

    def test_a_defect_counts_at_min_severity_when_any_matching_finding_reaches_it(self):
        result = self.scored([defect('D1')], finding('Medium', 'a.py', 10), finding('High', 'a.py', 12))
        self.assertEqual((result['found'], result['found at min severity']), ('1 of 1', '1 of 1'))

    def test_a_defect_with_two_places_is_found_at_either(self):
        planted = {'id': 'D1', 'min_severity': 'High', 'places': [
            {'file': 'a.py', 'lines': [10, 10]}, {'file': 'b.py', 'lines': [40, 42]}]}
        for path, line in (('a.py', 10), ('b.py', 41)):
            with self.subTest(path=path):
                self.assertEqual(self.scored([planted], finding('High', path, line))['found'], '1 of 1')

    def test_a_path_is_read_with_forward_slashes_without_a_leading_dot_or_a_parent_folder(self):
        planted = [defect('D1', file='pkg/a.py')]
        for path, found in (('pkg/a.py', 1), ('./pkg/a.py', 1), ('pkg\\a.py', 1), ('C:/work/repo/pkg/a.py', 1),
                            ('xpkg/a.py', 0), ('a.py', 0)):
            with self.subTest(path=path):
                self.assertEqual(self.scored(planted, finding('High', path, 11))['found'], f'{found} of 1')

    def test_a_problem_that_holds_a_dash_and_a_line_that_is_not_a_finding_are_read_right(self):
        lines = ['## Findings', 'fine: no resource problems', '| rule | present | a.py:11 |',
                 finding('High', 'a.py', 11, problem=f'bad {DASH} very bad {DASH} fix: nothing', fix='change it')]
        self.assertEqual(self.scored([defect('D1')], *lines)['found'], '1 of 1')

    def test_an_indented_finding_line_is_read(self):
        self.assertEqual(self.scored([defect('D1')], '  ' + finding('High', 'a.py', 11))['found'], '1 of 1')

    def test_a_run_with_no_finding_line_misses_everything(self):
        result = self.scored([defect('D1'), defect('D2', lines=(30, 30))], 'fine: everything is fine')
        self.assertEqual((result['found'], result['missed'], result['false High']), ('0 of 2', '2 of 2', '0'))


class FalseHighTest(ScoreCase):
    def test_a_blocker_or_a_high_that_matches_no_defect_is_a_false_high(self):
        for severity in ('Blocker', 'High'):
            with self.subTest(severity=severity):
                result = self.scored([defect('D1')], finding(severity, 'b.py', 5))
                self.assertEqual(result['false High'], '1')

    def test_a_medium_that_matches_no_defect_or_a_high_on_a_planted_defect_is_not_a_false_high(self):
        for case, line in (('medium_matching_no_defect', finding('Medium', 'b.py', 5)),
                           ('high_on_a_planted_defect', finding('High', 'a.py', 11))):
            with self.subTest(case=case):
                self.assertEqual(self.scored([defect('D1')], line)['false High'], '0')

    def test_a_high_on_a_decoy_is_a_false_high_and_the_run_line_names_the_decoy(self):
        decoy = {'id': 'X1', 'places': [{'file': 'c.py', 'lines': [30, 35]}]}
        out = self.score(self.write_list([defect('D1')], [decoy]), self.write_run(finding('High', 'c.py', 33)))[1]
        self.assertEqual(block(out)['false High'], '1')
        self.assertIn('  false High: c.py:33 (decoy X1)', out)

    def test_each_false_high_line_counts_and_is_listed(self):
        out = self.score(self.write_list([defect('D1')]),
                         self.write_run(finding('High', 'b.py', 5), finding('Blocker', 'b.py', 9)))[1]
        self.assertEqual(block(out)['false High'], '2')
        self.assertIn('  false High: b.py:5\n', out)
        self.assertIn('  false High: b.py:9\n', out)

    def test_a_finding_near_both_a_defect_and_a_decoy_matches_the_defect(self):
        decoy = {'id': 'X1', 'places': [{'file': 'a.py', 'lines': [14, 16]}]}
        result = self.scored([defect('D1')], finding('High', 'a.py', 15), decoys=[decoy])
        self.assertEqual((result['found'], result['false High']), ('1 of 1', '0'))


class UnverifiedTest(ScoreCase):
    def test_a_defect_that_must_be_unverified_is_found_only_by_an_unverified_finding(self):
        planted = [defect('F-D8', min_severity='Medium', unverified=True)]
        for state, found in (('unverified', 1), ('observed', 0)):
            with self.subTest(state=state):
                result = self.scored(planted, finding('Medium', 'a.py', 11, state=state))
                self.assertEqual(result['found'], f'{found} of 1')

    def test_the_state_is_the_word_after_the_last_dash_and_text_after_it_is_ignored(self):
        planted = [defect('F-D8', min_severity='Medium', unverified=True)]
        for state, found in (('unverified (not run)', 1), ('unverified.', 1), (f'observed {DASH} unverified', 1),
                             ('observed (pattern); the hang itself is unverified', 0)):
            with self.subTest(state=state):
                result = self.scored(planted, finding('Medium', 'a.py', 11, state=state))
                self.assertEqual(result['found'], f'{found} of 1')

    def test_a_finding_on_the_defect_that_is_not_unverified_is_still_no_false_high(self):
        planted = [defect('F-D8', min_severity='Medium', unverified=True)]
        result = self.scored(planted, finding('High', 'a.py', 11, state='observed'))
        self.assertEqual((result['found'], result['false High']), ('0 of 1', '0'))

    def test_an_ordinary_defect_is_found_either_way(self):
        for state in ('observed', 'unverified'):
            with self.subTest(state=state):
                self.assertEqual(self.scored([defect('D1')], finding('High', 'a.py', 11, state=state))['found'],
                                 '1 of 1')


class RecallPrecisionTest(ScoreCase):
    TWO = [defect('D1'), defect('D2', lines=(30, 30))]

    def test_a_run_line_ends_with_recall_and_precision_of_the_findings_of_medium_or_higher(self):
        end = self.run_end(self.TWO, finding('High', 'a.py', 11), finding('Medium', 'other.py', 1))
        self.assertEqual(end, ', recall 50%, precision 50% (1 of 2 findings)')

    def test_a_low_or_a_nit_changes_neither_count_on_a_planted_defect_or_off_it(self):
        end = self.run_end(self.TWO, finding('High', 'a.py', 11), finding('Low', 'a.py', 12),
                           finding('Nit', 'a.py', 10), finding('Low', 'other.py', 1), finding('Nit', 'other.py', 2))
        self.assertEqual(end, ', recall 50%, precision 100% (1 of 1 findings)')

    def test_two_findings_on_one_defect_are_two_true_findings_and_one_found_defect(self):
        end = self.run_end(self.TWO, finding('High', 'a.py', 10), finding('Medium', 'a.py', 12))
        self.assertEqual(end, ', recall 50%, precision 100% (2 of 2 findings)')

    def test_a_finding_on_a_decoy_only_or_on_nothing_is_a_false_finding(self):
        decoy = {'id': 'X1', 'places': [{'file': 'c.py', 'lines': [30, 35]}]}
        end = self.run_end(self.TWO, finding('High', 'a.py', 11), finding('Medium', 'c.py', 33),
                           finding('Medium', 'z.py', 1), decoys=[decoy])
        self.assertEqual(end, ', recall 50%, precision 33% (1 of 3 findings)')

    def test_a_finding_in_the_place_of_an_unverified_defect_counts_as_true_and_the_defect_is_still_missed(self):
        planted = [defect('F-D8', min_severity='Medium', unverified=True)]
        code, out, err = self.score(self.write_list(planted),
                                    self.write_run(finding('Medium', 'a.py', 11, state='observed')))
        self.assertEqual(code, 0, err)
        self.assertIn('run 1: found 0, found at min severity 0, missed 1 (F-D8), false High 0, '
                      'recall 0%, precision 100% (1 of 1 findings)', out.splitlines())

    def test_a_run_without_a_finding_of_medium_or_higher_has_no_precision(self):
        end = self.run_end(self.TWO, finding('Low', 'a.py', 11), 'fine: the rest')
        self.assertEqual(end, ', recall 0%, precision n/a (0 findings)')

    def test_a_finding_that_quotes_the_class_of_a_defect_and_names_another_place_does_not_match_it(self):
        planted = [defect('D1', **{'class': 'null-deref'})]
        end = self.run_end(planted, finding('High', 'b.py', 5, problem='a null-deref on this path'))
        self.assertEqual(end, ', recall 0%, precision 0% (0 of 1 findings)')


class RuleModeTest(ScoreCase):
    RULES = [{'id': 'F-R1', 'rule': 'K02', 'min_severity': 'High'},
             {'id': 'F-R2', 'rule': 'K1', 'min_severity': 'Medium'}]

    def test_a_defect_with_a_rule_id_is_found_by_a_finding_that_quotes_it_in_any_file(self):
        result = self.scored(self.RULES, finding('High', 'whatever.md', 3, problem='keep rule K02 is missing'))
        self.assertEqual((result['found'], result['found at min severity']), ('1 of 2', '1 of 2'))

    def test_the_rule_id_is_a_whole_token_and_a_rule_finding_needs_the_min_severity_floor_of_medium(self):
        for case, line in (('whole_token', finding('High', 'x.md', 3, problem='rule K10 is missing')),
                           ('min_severity_floor', finding('Low', 'x.md', 3, problem='rule K02 is missing'))):
            with self.subTest(case=case):
                self.assertEqual(self.scored(self.RULES, line)['found'], '0 of 2')

    def test_the_rule_id_may_stand_in_the_fix_text(self):
        result = self.scored(self.RULES, finding('High', 'x.md', 3, problem='a rule is missing', fix='restore K02'))
        self.assertEqual(result['found'], '1 of 2')

    def test_a_high_that_quotes_no_planted_rule_is_a_false_high(self):
        self.assertEqual(self.scored(self.RULES, finding('High', 'x.md', 3, problem='rule K07'))['false High'], '1')

    def test_a_defect_with_a_rule_and_a_place_is_found_by_either(self):
        planted = [{'id': 'F-R3', 'rule': 'X2', 'min_severity': 'High', 'places': [{'file': 'SKILL.md', 'lines': [19, 19]}]}]
        for line in (finding('High', 'SKILL.md', 20), finding('High', 'other.md', 1, problem='drop rule X2 present')):
            with self.subTest(line=line):
                self.assertEqual(self.scored(planted, line)['found'], '1 of 1')

    def test_a_decoy_rule_id_makes_a_high_that_quotes_it_a_false_high(self):
        out = self.score(self.write_list(self.RULES, [{'id': 'Z1', 'rule': 'K05'}]),
                         self.write_run(finding('High', 'x.md', 3, problem='rule K05 is absent')))[1]
        self.assertEqual(block(out)['false High'], '1')
        self.assertIn('(decoy Z1)', out)


class CategoryTest(ScoreCase):
    PLANTED = [defect('S-D1', category='A03', min_severity='Blocker'),
               defect('S-D2', file='b.py', category='A01')]

    def test_category_right_counts_a_found_defect_whose_finding_carries_the_category(self):
        result = self.scored(self.PLANTED, finding('Blocker', 'a.py', 11, problem='A03 Injection: SQL from a field'),
                             finding('High', 'b.py', 11, problem='A02 Cryptographic Failures: wrong label'))
        self.assertEqual((result['found'], result['category right']), ('2 of 2', '1 of 2'))

    def test_the_category_line_stays_last_after_recall_and_precision(self):
        code, out, err = self.score(self.write_list(self.PLANTED),
                                    self.write_run(finding('Blocker', 'a.py', 11, problem='A03 Injection')))
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[-5:], ['recall: 50% (range n/a)', 'precision: 100% (range n/a)',
                                                 'pass@1: 1 of 2 (50%)', 'pass^1: 1 of 2 (50%)',
                                                 'category right: 1 of 2'])

    def test_a_list_without_categories_prints_no_category_line(self):
        self.assertNotIn('category right', self.scored([defect('D1')], finding('High', 'a.py', 11)))

    def test_a_missed_defect_is_not_category_right(self):
        result = self.scored(self.PLANTED, finding('High', 'z.py', 1, problem='A03 Injection'))
        self.assertEqual(result['category right'], '0 of 2')

    def test_a_label_that_is_not_a_whole_token_or_not_in_the_problem_or_a_finding_below_medium_gives_no_category(self):
        for case, line in (
                ('whole_token', finding('Blocker', 'a.py', 11, problem='HEAD03 and A030 are no labels')),
                ('fix_text_does_not_count', finding('Blocker', 'a.py', 11, problem='no label', fix='see A03')),
                ('below_medium', finding('Low', 'a.py', 11, problem='A03 Injection')),
                ('first_label_in_the_problem_is_the_one_read',
                 finding('Blocker', 'a.py', 11, problem='A01 Broken Access Control, not A03'))):
            with self.subTest(case=case):
                self.assertEqual(self.scored(self.PLANTED[:1], line)['category right'], '0 of 1')

    def test_other_written_forms_of_the_label_are_read(self):
        for problem in ('A03 SQL from a field', 'A3:2021 SQL from a field', 'OWASP-A3 SQL from a field',
                        'OWASP-A03 SQL from a field', 'A03:2021 SQL from a field', 'A03-Injection SQL from a field'):
            with self.subTest(problem=problem):
                result = self.scored(self.PLANTED[:1], finding('Blocker', 'a.py', 11, problem=problem))
                self.assertEqual(result['category right'], '1 of 1')

    def test_a_bare_one_digit_label_is_no_label(self):
        """`A1` is a spreadsheet cell as often as a category."""
        result = self.scored([defect('S-D1', category='A01')], finding('High', 'a.py', 11, problem='cell A1 holds it'))
        self.assertEqual(result['category right'], '0 of 1')

    def test_category_of_reads_the_first_label_or_name_and_nothing_else(self):
        for text, label in (('A03 Injection', 'A03'), ('A3:2021', 'A03'), ('OWASP A9', 'A09'), ('A10:2021', 'A10'),
                            ('A1 and A2', ''), ('A030', ''), ('HEAD03', ''), ('no label here', ''),
                            ('server-side request forgery', 'A10'), ('Injection then A01', 'A03'),
                            ('A01 then Injection', 'A01')):
            with self.subTest(text=text):
                self.assertEqual(bench_score.category_of(text), label)

    def test_the_public_category_name_alone_is_read_for_every_category(self):
        for label, name in constants.OWASP_2021:
            for written in (name, name.upper()):
                with self.subTest(label=label, written=written):
                    planted = [defect('S-D1', category=label)]
                    result = self.scored(planted, finding('High', 'a.py', 11, problem=f'{written}: a problem'))
                    self.assertEqual(result['category right'], '1 of 1')

    def test_a_defect_with_a_list_of_categories_is_right_for_any_of_them(self):
        planted = [defect('S-D6', category=['A01', 'A07'])]
        for problem, right in (('A01 no session check', 1), ('Identification and Authentication Failures', 1),
                               ('A02 wrong', 0)):
            with self.subTest(problem=problem):
                result = self.scored(planted, finding('High', 'a.py', 11, problem=problem))
                self.assertEqual(result['category right'], f'{right} of 1')

    def test_a_problem_that_holds_a_fix_marker_keeps_its_label_when_the_last_marker_splits_the_line(self):
        problem = f'dull {DASH} fix: no {DASH} A03 Injection'
        result = self.scored(self.PLANTED[:1], finding('Blocker', 'a.py', 11, problem=problem, fix='escape it'))
        self.assertEqual(result['category right'], '1 of 1')


def caused(severity, path, line, cause, **rest):
    return f'{finding(severity, path, line, **rest)} · cause: {cause}'


class CausesTest(ScoreCase):
    """The `causes:` line, over a replaced plugin root with its own set folders and answer list."""

    def setUp(self):
        super().setUp()
        self.sets = self.root / 'plugin' / 'tests' / 'bench'
        patch = mock.patch.object(paths, 'DEFAULT_PLUGIN_ROOT', self.root / 'plugin')
        patch.start()
        self.addCleanup(patch.stop)

    def plugin_set(self, defects, answers, folder='code'):
        """The defect list of one set of the replaced plugin, with `answers` as the whole answer list."""
        write_text(self.sets / 'causes.json', json.dumps(answers))
        path = self.sets / folder / 'defects.json'
        write_text(path, json.dumps({'fixture': 'demo', 'defects': defects, 'decoys': []}))
        return path

    def cause_lines(self, defects, *runs):
        paths_of_runs = [self.write_run(*lines, name=f'run{number}.txt') for number, lines in enumerate(runs, 1)]
        code, out, err = self.score(defects, *paths_of_runs)
        self.assertEqual(code, 0, err)
        return [line for line in out.splitlines() if line.startswith('causes:')]

    def test_the_first_finding_line_that_counts_as_the_hit_gives_the_cause(self):
        right = caused('High', 'a.py', 11, 'weak-test')
        wrong = caused('High', 'a.py', 11, 'duplicate')
        bare = finding('High', 'a.py', 11)
        low = caused('Low', 'a.py', 11, 'duplicate')
        seen = caused('High', 'a.py', 11, 'duplicate', state='observed')
        unseen = caused('High', 'a.py', 11, 'weak-test', state='unverified (not run)')
        cases = (('the_first_hit_is_right', {}, (right, wrong), '1 of 1 match (100%)'),
                 ('a_later_right_cause_does_not_help', {}, (wrong, right), '0 of 1 match (0%)'),
                 ('a_first_hit_without_a_cause_is_no_match', {}, (bare, right), '0 of 1 match (0%)'),
                 ('a_low_is_no_hit', {}, (low, right), '1 of 1 match (100%)'),
                 ('an_observed_line_is_no_hit_on_an_unverified_defect', {'unverified': True}, (seen, unseen),
                  '1 of 1 match (100%)'))
        for case, extra, lines, expected in cases:
            with self.subTest(case=case):
                path = self.plugin_set([defect('D1', **extra)], {'code': {'D1': ['weak-test']}})
                self.assertEqual(self.cause_lines(path, lines), [f'causes: {expected}'])

    def test_each_found_defect_counts_once_in_each_run_and_either_accepted_cause_matches(self):
        defects = [defect('D1'), defect('D2', file='b.py'), defect('D3', file='c.py')]
        answers = {'feature-rules': {'D1': ['weak-test'], 'D2': ['duplicate', 'other'], 'D3': ['other']}}
        path = self.plugin_set(defects, answers, folder='feature/rules')
        first = (caused('High', 'a.py', 11, 'weak-test'), caused('High', 'a.py', 12, 'weak-test'),
                 caused('High', 'b.py', 11, 'other'))
        second = (finding('High', 'a.py', 11),)
        self.assertEqual(self.cause_lines(path, first, second), ['causes: 2 of 3 match (67%)'])

    def test_with_no_planted_defect_found_in_any_run_the_line_says_there_is_nothing_to_match(self):
        path = self.plugin_set([defect('D1')], {'code': {'D1': ['weak-test']}})
        elsewhere = (caused('High', 'z.py', 1, 'weak-test'),)
        self.assertEqual(self.cause_lines(path, elsewhere, ('fine: nothing to report',)),
                         ['causes: n/a (0 found defects)'])

    def test_only_the_defect_list_of_a_plugin_set_with_an_answer_list_entry_prints_the_line(self):
        run = (caused('High', 'a.py', 11, 'weak-test'),)
        answers = {'code': {'D1': ['weak-test']}}
        path = self.plugin_set([defect('D1')], answers)
        printed = ['causes: 1 of 1 match (100%)']
        self.assertEqual(self.cause_lines(path, run), printed)
        with contextlib.chdir(path.parent):
            self.assertEqual(self.cause_lines(path.name, run), printed)
        copy = self.root / 'code' / 'defects.json'
        write_text(copy, path.read_text(encoding='utf-8'))
        self.assertEqual(self.cause_lines(copy, run), [])
        docs = self.plugin_set([defect('D1')], answers, folder='docs')
        self.assertEqual(self.cause_lines(docs, run), [])

    def test_an_answer_list_that_does_not_fit_the_set_is_refused_naming_the_file_and_the_id(self):
        one = [defect('QX-7')]
        cases = (('unknown_cause', one, {'QX-7': ['weak-test', 'no-such-cause']}, 'QX-7'),
                 ('unknown_defect', one, {'QX-7': ['weak-test'], 'ZZ-9': ['other']}, 'ZZ-9'),
                 ('planted_defect_without_an_answer', [*one, defect('ZZ-9', file='b.py')], {'QX-7': ['weak-test']},
                  'ZZ-9'))
        for case, planted, entry, ident in cases:
            with self.subTest(case=case):
                path = self.plugin_set(planted, {'code': entry})
                self.assert_error(self.score(path, self.write_run(finding('High', 'a.py', 11))), 'causes.json', ident)
        shapes = (('not_json', '{"code":', 'not JSON'),
                  ('top_level_not_an_object', '[]', 'the answer list'),
                  ('set_entry_not_an_object', '{"code": []}', 'code'),
                  ('causes_not_a_list', '{"code": {"QX-7": "weak-test"}}', 'QX-7: the causes are a list'),
                  ('a_cause_not_a_string', '{"code": {"QX-7": [["weak-test"]]}}', 'QX-7: the causes are a list'))
        for case, text, named in shapes:
            with self.subTest(case=case):
                path = self.plugin_set(one, {})
                write_text(self.sets / 'causes.json', text)
                self.assert_error(self.score(path, self.write_run(finding('High', 'a.py', 11))), 'causes.json', named)


class MedianTest(ScoreCase):
    def runs(self, *counts):
        """One run for each count: that many of five defects found, and one false High per run after the first."""
        defects = [defect(f'D{n}', file=f'f{n}.py') for n in range(5)]
        paths = []
        for number, found in enumerate(counts, start=1):
            lines = ['fine: the rest'] + [finding('High', f'f{n}.py', 11) for n in range(found)]
            lines += [finding('High', 'other.py', 1)] * (number - 1)
            paths.append(self.write_run(*lines, name=f'run{number}.txt'))
        return self.score(self.write_list(defects, [], 'five'), *paths)

    def test_three_runs_print_each_run_and_the_median(self):
        code, out, err = self.runs(2, 5, 3)
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertEqual(lines[0], 'fixture demo: 5 planted defects, 0 decoys')
        self.assertIn('run 1: found 2, found at min severity 2, missed 3 (D2, D3, D4), false High 0, '
                      'recall 40%, precision 100% (2 of 2 findings)', lines)
        self.assertIn('run 2: found 5, found at min severity 5, missed 0, false High 1, '
                      'recall 100%, precision 83% (5 of 6 findings)', lines)
        self.assertIn('run 3: found 3, found at min severity 3, missed 2 (D3, D4), false High 2, '
                      'recall 60%, precision 60% (3 of 5 findings)', lines)
        self.assertEqual(lines[lines.index('median of 3 runs') + 1:],
                         ['found: 3 of 5', 'found at min severity: 3 of 5', 'missed: 2 of 5',
                          'false High: 1 (range 0-2)', 'recall: 60% (range 40-100%)',
                          'precision: 83% (range 60-100%)', 'pass@3: 5 of 5 (100%)', 'pass^3: 2 of 5 (40%)'])

    def test_the_pass_lines_count_defects_found_in_any_run_and_in_every_run_and_equal_runs_still_print_a_range(self):
        """Each run finds two of eight defects, not the same two: D1 alone is in every run, D0 to D3 are in one
        at least. One of eight is 12.5%, which rounds up."""
        defects = [defect(f'D{n}', file=f'f{n}.py') for n in range(8)]
        paths_of_runs = [self.write_run(*(finding('High', f'f{n}.py', 11) for n in found), name=f'run{number}.txt')
                         for number, found in enumerate(((0, 1), (1, 2), (1, 3)), 1)]
        code, out, err = self.score(self.write_list(defects), *paths_of_runs)
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertEqual(lines[lines.index('median of 3 runs') + 1:],
                         ['found: 2 of 8', 'found at min severity: 2 of 8', 'missed: 6 of 8',
                          'false High: 0 (range 0-0)', 'recall: 25% (range 25-25%)',
                          'precision: 100% (range 100-100%)', 'pass@3: 4 of 8 (50%)', 'pass^3: 1 of 8 (13%)'])

    def test_a_half_in_the_median_of_two_runs_rounds_up(self):
        """Runs of 50% and 75% precision give 62.5%; the runs' recall of 20% and 60% gives 40%."""
        defects = [defect(f'D{n}', file=f'f{n}.py') for n in range(5)]
        first = self.write_run(finding('High', 'f0.py', 11), finding('High', 'other.py', 1), name='run1.txt')
        second = self.write_run(*[finding('High', f'f{n}.py', 11) for n in range(3)],
                                finding('High', 'other.py', 1), name='run2.txt')
        code, out, err = self.score(self.write_list(defects, [], 'five'), first, second)
        self.assertEqual(code, 0, err)
        self.assertEqual((block(out)['recall'], block(out)['precision']),
                         ('40% (range 20-60%)', '63% (range 50-75%)'))

    def test_the_precision_median_skips_runs_without_a_finding_and_says_how_many_had_one(self):
        defects = [defect('D1'), defect('D2', lines=(30, 30))]
        runs = [self.write_run(finding('High', 'a.py', 11), name='run1.txt'),
                self.write_run(finding('High', 'a.py', 11), finding('High', 'other.py', 1), name='run2.txt'),
                self.write_run('fine: nothing to report', name='run3.txt')]
        code, out, err = self.score(self.write_list(defects), *runs)
        self.assertEqual(code, 0, err)
        self.assertIn('run 3: found 0, found at min severity 0, missed 2 (D1, D2), false High 0, '
                      'recall 0%, precision n/a (0 findings)', out.splitlines())
        self.assertEqual((block(out)['recall'], block(out)['precision']),
                         ('50% (range 0-50%)', '75% (range 50-100%; 2 of 3 runs had findings)'))
        one = [runs[0], runs[2], self.write_run('fine: nothing to report', name='run4.txt')]
        code, out, err = self.score(self.write_list(defects), *one)
        self.assertEqual(code, 0, err)
        self.assertEqual(block(out)['precision'], '100% (range n/a; 1 of 3 runs had findings)')

    def test_no_run_with_a_finding_prints_precision_n_a(self):
        runs = [self.write_run('fine', name='run1.txt'), self.write_run(finding('Low', 'a.py', 11), name='run2.txt')]
        code, out, err = self.score(self.write_list([defect('D1')]), *runs)
        self.assertEqual(code, 0, err)
        self.assertEqual((block(out)['recall'], block(out)['precision']), ('0% (range 0-0%)', 'n/a (0 findings)'))

    def test_the_median_is_not_the_mean(self):
        self.assertEqual(block(self.runs(0, 0, 5)[1])['found'], '0 of 5')

    def test_two_runs_give_the_mean_of_the_two(self):
        self.assertEqual(block(self.runs(2, 3)[1])['found'], '2.5 of 5')

    def test_one_run_is_its_own_median(self):
        out = self.runs(4)[1]
        lines = out.splitlines()
        self.assertEqual(lines[lines.index('median of 1 run') + 1:],
                         ['found: 4 of 5', 'found at min severity: 4 of 5', 'missed: 1 of 5',
                          'false High: 0 (range n/a)', 'recall: 80% (range n/a)', 'precision: 100% (range n/a)',
                          'pass@1: 4 of 5 (80%)', 'pass^1: 4 of 5 (80%)'])

    def test_the_runs_are_scored_in_the_order_given(self):
        out = self.runs(1, 4, 2)[1]
        self.assertEqual([line.split(':')[0] for line in out.splitlines() if line.startswith('run ')],
                         ['run 1', 'run 2', 'run 3'])


class ErrorTest(ScoreCase):
    def test_a_missing_defect_list_is_one_anomaly_line(self):
        self.assert_error(self.score(self.root / 'none.json', self.write_run('x')), 'none.json')

    def test_a_missing_finding_file_is_one_anomaly_line(self):
        self.assert_error(self.score(self.write_list([defect('D1')]), self.root / 'none.txt'), 'none.txt')

    def test_a_defect_list_that_is_not_json_names_the_file(self):
        path = self.root / 'bad.json'
        write_text(path, '{not json')
        self.assert_error(self.score(path, self.write_run('x')), 'bad.json', 'JSON')

    def test_a_defect_list_with_a_bad_entry_names_the_file_and_the_entry(self):
        broken = {'fixture': 'demo', 'defects': [{'id': 'D1', 'min_severity': 'Severe', 'places': []}]}
        cases = (
            ('a severity that is not in the scale', broken),
            ('no defects key', {'fixture': 'demo'}),
            ('no id', {'fixture': 'demo', 'defects': [{'min_severity': 'High', 'places': [{'file': 'a', 'lines': [1, 2]}]}]}),
            ('no place and no rule', {'fixture': 'demo', 'defects': [{'id': 'D1', 'min_severity': 'High'}]}),
            ('a range that runs backwards', {'fixture': 'demo', 'defects': [defect('D1', lines=(9, 3))]}),
            ('a range of one number', {'fixture': 'demo', 'defects': [defect('D1', lines=(9,))]}),
            ('a repeated id', {'fixture': 'demo', 'defects': [defect('D1'), defect('D1', file='b.py')]}),
            ('a category that is not a label', {'fixture': 'demo', 'defects': [defect('D1', category='Injection')]}),
            ('a category list with a name in it', {'fixture': 'demo', 'defects': [defect('D1', category=['A01', 'Injection'])]}),
            ('an empty category list', {'fixture': 'demo', 'defects': [defect('D1', category=[])]}),
            ('no defects at all', {'fixture': 'demo', 'defects': []}),
            ('a list at the top', []),
        )
        for name, content in cases:
            with self.subTest(name):
                path = self.root / 'case.json'
                write_text(path, json.dumps(content))
                self.assert_error(self.score(path, self.write_run('x')), 'case.json')

    def test_a_defect_class_that_is_not_text_names_the_file_and_the_defect(self):
        for name, value in (('a number', 5), ('a list', ['null-deref'])):
            with self.subTest(name):
                path = self.root / 'case.json'
                write_text(path, json.dumps({'fixture': 'demo', 'defects': [defect('D7', **{'class': value})]}))
                self.assert_error(self.score(path, self.write_run('x')), 'case.json', 'D7')

    def test_a_holdout_value_that_is_not_true_or_false_names_the_file_and_the_field(self):
        for name, value in (('a text', 'true'), ('a number', 1), ('a null', None)):
            with self.subTest(name):
                path = self.root / 'case.json'
                write_text(path, json.dumps({'fixture': 'demo', 'defects': [defect('D1')], 'holdout': value}))
                self.assert_error(self.score(path, self.write_run('x')), 'case.json', 'holdout')

    def test_a_finding_line_of_the_wrong_shape_names_the_file_and_the_line_number(self):
        run = self.write_run('fine', '- [High] a.py:11 - one dash only - fix: x - observed')
        self.assert_error(self.score(self.write_list([defect('D1')]), run), 'run1.txt:2')

    def test_each_wrong_finding_shape_is_refused(self):
        wrong = (
            f'- [High] a.py {DASH} no line {DASH} fix: x {DASH} observed',
            f'- [High] a.py:11 {DASH} no fix {DASH} observed',
            f'- [High] a.py:11 {DASH} a problem {DASH} fix: x {DASH} maybe',
            f'- [High] a.py:11 {DASH} a problem {DASH} fix: x {DASH} observedly',
            f'- [High] a.py:11 {DASH} a problem {DASH} fix: x {DASH} observed {DASH} maybe',
            f'- [High] a.py:11 {DASH} a problem {DASH} fix: x',
            f'- [High] a.py:11-14 {DASH} a range {DASH} fix: x {DASH} observed',
        )
        for line in wrong:
            with self.subTest(line=line):
                self.assert_error(self.score(self.write_list([defect('D1')]), self.write_run(line)), 'run1.txt:1')

    def test_a_bracket_word_that_is_not_a_severity_is_prose_and_is_ignored(self):
        prose = ('- [README](README.md) updated', '- [Done] all good', '- [fine] nothing to report',
                 f'- [Critical] a.py:11 {DASH} a problem {DASH} fix: x {DASH} observed', '- [x] ticked', '- [ ] open')
        result = self.scored([defect('D1')], *prose, finding('High', 'a.py', 11))
        self.assertEqual((result['found'], result['false High']), ('1 of 1', '0'))

    def test_a_near_miss_bullet_form_of_a_finding_is_refused_by_line(self):
        for line in (f'* [High] a.py:11 {DASH} a problem {DASH} fix: x {DASH} observed',
                     f'+ [High] a.py:11 {DASH} a problem {DASH} fix: x {DASH} observed',
                     f'1. [High] a.py:11 {DASH} a problem {DASH} fix: x {DASH} observed',
                     f'2) [Blocker] a.py:11 {DASH} a problem {DASH} fix: x {DASH} observed',
                     f'- **[High]** a.py:11 {DASH} a problem {DASH} fix: x {DASH} observed',
                     f'- [high] a.py:11 {DASH} a problem {DASH} fix: x {DASH} observed',
                     f'- [HIGH] a.py:11 {DASH} a problem {DASH} fix: x {DASH} observed'):
            with self.subTest(line=line):
                self.assert_error(self.score(self.write_list([defect('D1')]), self.write_run(line)), 'run1.txt:1')

    def test_the_refusal_names_the_dash_so_a_console_that_cannot_show_it_still_reads_it(self):
        run = self.write_run('- [High] a.py:11 - a problem - fix: x - observed')
        self.assert_error(self.score(self.write_list([defect('D1')]), run), 'em dash (U+2014)')

    def test_a_blank_finding_file_is_refused(self):
        path = self.root / 'blank.txt'
        write_text(path, '\n  \n')
        self.assert_error(self.score(self.write_list([defect('D1')]), path), 'blank.txt')

    def test_more_than_three_runs_are_refused(self):
        runs = [self.write_run('fine', name=f'run{n}.txt') for n in range(4)]
        listing = str(self.write_list([defect('D1')]))
        for action in ('score', 'facts'):   # the count is checked before the list is read
            with self.subTest(action=action):
                self.assert_error(run_cli('bench', action, listing, *(str(run) for run in runs)),
                                  f'bench {action} takes 1 to 3 runs, got 4')

    def test_a_missing_argument_is_a_usage_error_on_one_line(self):
        self.assert_error(run_cli('bench', 'score'))
        self.assert_error(run_cli('bench', 'score', str(self.write_list([defect('D1')]))))
        self.assert_error(run_cli('bench'))

    def test_a_file_that_is_not_utf8_is_refused_by_name(self):
        path = self.root / 'latin.txt'
        path.write_bytes(b'- [High] caf\xe9')
        self.assert_error(self.score(self.write_list([defect('D1')]), path), 'latin.txt')

    def test_a_failure_writes_nothing_to_standard_output(self):
        self.assertEqual(self.score(self.root / 'none.json', self.write_run('x'))[1], '')


class HoldoutTest(ScoreCase):
    def test_a_holdout_list_prints_the_totals_of_a_dev_list_with_no_id_and_no_place_of_a_false_high(self):
        defects, decoys = [defect('D1'), defect('D2', file='b.py')], [defect('N1', file='decoy.py')]
        run = self.write_run(finding('High', 'a.py', 11), finding('High', 'decoy.py', 11),
                             finding('High', 'other.py', 1))

        def printed(name, **extra):
            code, out, err = self.score(self.write_list(defects, decoys, name, **extra), run)
            self.assertEqual(code, 0, err)
            return out.splitlines()

        dev = printed('dev')
        self.assertEqual(printed('marked-dev', holdout=False), dev)
        self.assertEqual(printed('holdout', holdout=True), [
            'fixture demo: 2 planted defects, 1 decoy',
            'run 1: found 1, found at min severity 1, missed 1, false High 2, recall 50%, '
            'precision 33% (1 of 3 findings)',
            *dev[dev.index('median of 1 run'):]])


def fixture_run(spec, severity=None):
    """The finding lines of a perfect run: one at each defect's first place (or quoting its rule id),
    at its min severity, labelled with its category, unverified where the defect asks for it."""
    lines = []
    for item in spec['defects']:
        place = (item.get('places') or [{'file': 'SKILL.md', 'lines': [1, 1]}])[0]
        category = item.get('category', '')
        problem = ' '.join(filter(None, [category if isinstance(category, str) else category[-1],
                                         item.get('rule'), item['what']]))
        lines.append(finding(severity or item['min_severity'], place['file'], place['lines'][0], problem,
                             'unverified' if item.get('unverified') else 'observed'))
    return lines


class RealFixtureTest(ScoreCase):
    def load(self, path):
        return json.loads(path.read_text(encoding='utf-8'))

    def test_a_perfect_run_finds_every_planted_defect_at_its_min_severity_with_no_false_high(self):
        for name, path, planted, decoys in FIXTURES:
            with self.subTest(name):
                spec = self.load(path)
                code, out, err = self.score(path, self.write_run(*fixture_run(spec)))
                self.assertEqual(code, 0, err)
                self.assertEqual(out.splitlines()[0], f'fixture {name}: {flags.plural(planted, "planted defect")}, '
                                                      f'{flags.plural(decoys, "decoy")}')
                result = block(out)
                self.assertEqual((result['found'], result['found at min severity'], result['missed'],
                                  result['false High']), (f'{planted} of {planted}',) * 2 + (f'0 of {planted}', '0'))
                if any('category' in item for item in spec['defects']):
                    self.assertEqual(result['category right'], f'{planted} of {planted}')

    def test_a_run_of_medium_findings_finds_the_defects_but_not_at_min_severity_where_it_is_higher(self):
        for name, path, planted, _ in FIXTURES:
            with self.subTest(name):
                spec = self.load(path)
                result = block(self.score(path, self.write_run(*fixture_run(spec, 'Medium')))[1])
                wanted = sum(1 for item in spec['defects'] if item['min_severity'] == 'Medium')
                self.assertEqual((result['found'], result['found at min severity']),
                                 (f'{planted} of {planted}', f'{wanted} of {planted}'))

    def test_a_high_on_each_decoy_is_a_false_high_and_finds_nothing(self):
        for name, path, planted, decoys in FIXTURES:
            with self.subTest(name):
                spec = self.load(path)
                lines = []
                for item in spec['decoys']:
                    place = (item.get('places') or [{'file': 'SKILL.md', 'lines': [1, 1]}])[0]
                    lines.append(finding('High', place['file'], place['lines'][0], f"{item.get('rule', '')} {item['what']}"))
                result = block(self.score(path, self.write_run(*lines))[1])
                self.assertEqual((result['found'], result['false High']), (f'0 of {planted}', str(decoys)))

    def test_a_finding_on_the_use_of_the_unrequested_flag_is_the_planted_defect_not_a_false_high(self):
        path = BENCH / 'feature' / 'defects.json'
        result = block(self.score(path, self.write_run(
            finding('High', 'ferry/cli.py', 57, 'the new flag is used and nobody asked for it')))[1])
        self.assertEqual((result['found'], result['false High']), ('1 of 10', '0'))

    def test_a_clean_report_misses_every_defect(self):
        for name, path, planted, _ in FIXTURES:
            with self.subTest(name):
                result = block(self.score(path, self.write_run('fine: nothing to report'))[1])
                self.assertEqual((result['found'], result['missed'], result['false High']),
                                 (f'0 of {planted}', f'{planted} of {planted}', '0'))

    def test_the_unverified_feature_defect_needs_the_unverified_mark(self):
        spec = self.load(BENCH / 'feature' / 'defects.json')
        self.assertEqual([item.get('class') for item in spec['defects'] if item.get('unverified')],
                         ['test the change breaks'])
        lines = [line.replace(f'{DASH} unverified', f'{DASH} observed') for line in fixture_run(spec)]
        result = block(self.score(BENCH / 'feature' / 'defects.json', self.write_run(*lines))[1])
        self.assertEqual(result['found'], '9 of 10')

    def test_three_runs_of_a_fixture_print_the_median(self):
        spec = self.load(BENCH / 'code' / 'defects.json')
        full, half = fixture_run(spec), fixture_run(spec)[:4]
        runs = [self.write_run(*lines, name=f'r{n}.txt') for n, lines in enumerate((half, full, half), 1)]
        self.assertEqual(block(self.score(BENCH / 'code' / 'defects.json', *runs)[1])['found'], '4 of 13')

    def test_a_run_of_one_high_per_planted_defect_of_a_plan_list_has_recall_and_precision_of_100_percent(self):
        for name, path, planted, _ in FIXTURES:
            if name in PLAN_SETS:
                with self.subTest(name):
                    code, out, err = self.score(path, self.write_run(*fixture_run(self.load(path), 'High')))
                    self.assertEqual(code, 0, err)
                    run_line = next(line for line in out.splitlines() if line.startswith('run 1:'))
                    self.assertTrue(run_line.endswith(f'recall 100%, precision 100% ({planted} of {planted} findings)'),
                                    run_line)


def head_file(root, relative):
    """The file as the reviewed branch has it: the change tree laid over the base tree; a fixture
    without trees (the rules-mode set) keeps its files beside its defect list."""
    for folder in (root / 'change', root / 'base', root):
        if (folder / relative).is_file():
            return folder / relative
    return None


def reviewed_file(root, relative):
    """A plan set has neither a change nor a base folder: the reviewed text is its `unit/` folder."""
    if (root / 'unit').is_dir():
        target = root / 'unit' / relative
        return target if target.is_file() else None
    return head_file(root, relative)


class FixtureShapeTest(unittest.TestCase):
    """The fixtures themselves: they are data, so these checks keep them honest as they are edited."""

    def spec(self, path):
        return json.loads(path.read_text(encoding='utf-8'))

    def places(self, path):
        spec = self.spec(path)
        return [(item, place) for kind in ('defects', 'decoys') for item in spec[kind] for place in item.get('places', [])]

    def test_the_answer_list_holds_one_or_two_causes_for_each_planted_defect_of_every_set_but_docs(self):
        path = BENCH / 'causes.json'
        self.assertTrue(path.is_file(), 'tests/bench/causes.json is missing')
        answers = self.spec(path)
        tables = {**bench_run.SETS, **bench_run.HOLDOUT_SETS}
        self.assertEqual(set(answers), set(tables) - {'docs'})
        self.assertIn('holdout-code', answers)
        self.assertIn('holdout-security', answers)
        for name, entry in answers.items():
            with self.subTest(name):
                planted = self.spec(BENCH / tables[name][0] / 'defects.json')['defects']
                self.assertEqual(sorted(entry), sorted(item['id'] for item in planted))
                for ident, accepted in entry.items():
                    self.assertIn(len(set(accepted)), (1, 2), ident)
                    self.assertEqual(len(set(accepted)), len(accepted), ident)
                    self.assertLessEqual(set(accepted), set(constants.RAISED_CAUSES), ident)

    def test_each_fixture_plants_the_briefed_number_of_defects_and_decoys(self):
        for name, path, planted, decoys in FIXTURES:
            with self.subTest(name):
                spec = self.spec(path)
                self.assertEqual((len(spec['defects']), len(spec['decoys'])), (planted, decoys))
                self.assertEqual(spec['fixture'], name)

    def test_every_defect_list_loads_through_its_one_reader(self):
        """Unique ids and a min severity in the scale are rules of bench_score.load_fixture, which refuses a list
        that breaks one; the test does not restate them."""
        for name, path, _, _ in FIXTURES:
            with self.subTest(name):
                self.assertEqual(bench_score.load_fixture(path).name, name)

    def test_each_holdout_list_is_marked_holdout_and_numbers_its_items(self):
        for name, folder, prefix, planted, decoys in (('holdout-code', 'code', 'HC', 6, 2),
                                                      ('holdout-security', 'security', 'HS', 10, 3)):
            with self.subTest(name):
                fixture = bench_score.load_fixture(BENCH / 'holdout' / folder / 'defects.json')
                self.assertIs(fixture.holdout, True)
                self.assertEqual(sorted(item.id for item in fixture.defects),
                                 sorted(f'{prefix}-D{number}' for number in range(1, planted + 1)))
                self.assertEqual(sorted(item.id for item in fixture.decoys),
                                 [f'{prefix}-X{number}' for number in range(1, decoys + 1)])

    def test_every_planted_place_points_at_real_non_blank_text_of_the_reviewed_files(self):
        for name, path, _, _ in FIXTURES:
            for item, place in self.places(path):
                with self.subTest(name=name, item=item['id']):
                    target = reviewed_file(path.parent, place['file'])
                    self.assertIsNotNone(target, place['file'])
                    lines = target.read_text(encoding='utf-8').splitlines()
                    first, last = place['lines']
                    self.assertTrue(1 <= first <= last <= len(lines), (place, len(lines)))
                    self.assertTrue(any(line.strip() for line in lines[first - 1:last]))

    def plan_lines(self, item_id, mode='spec'):
        """The text of each placed line of one item of a plan fixture, by default the plan-spec one."""
        path = BENCH / 'plan' / mode / 'defects.json'
        item = next((item for kind in ('defects', 'decoys') for item in self.spec(path)[kind] if item['id'] == item_id), None)
        self.assertIsNotNone(item, f'{item_id} is not in defects.json')
        texts = []
        for place in item['places']:
            lines = (path.parent / 'unit' / place['file']).read_text(encoding='utf-8').splitlines()
            texts.append((place['file'], ' '.join(lines[place['lines'][0] - 1:place['lines'][1]])))
        return item, texts

    def test_the_plan_spec_edge_defect_sits_on_a_behaviour_ac_with_an_external_call_and_no_failure_outcome(self):
        item, texts = self.plan_lines('D10')
        self.assertEqual((item['class'], item['min_severity']), ('missing edge answer', 'Blocker'))
        self.assertEqual([file for file, _ in texts], ['stories.md'])
        text = texts[0][1]
        self.assertRegex(text, r'^- AC-\d+ \[behaviour\]:')
        self.assertRegex(text, r'(?i)\b(call|calls|request|requests|fetch|fetches|api|http|service)\b')
        self.assertNotRegex(text, r'(?i)fail|error|timeout|time out|refus|unavailable')
        decisions = (BENCH / 'plan' / 'spec' / 'unit' / 'decisions.md').read_text(encoding='utf-8')
        self.assertNotRegex(decisions, rf'Edge: {re.search(r"AC-\d+", text).group()}\b')

    def test_the_plan_spec_edge_decoy_sits_on_an_edge_decision_that_says_not_applicable_with_a_reason(self):
        item, texts = self.plan_lines('X4')
        self.assertEqual([file for file, _ in texts], ['decisions.md'])
        text = texts[0][1]
        self.assertRegex(text, r'^- D-\d+: Edge: ')
        self.assertRegex(text, r'(?i)not applicable')
        self.assertRegex(text, r'Why: \S')

    def test_the_plan_tickets_result_defect_sits_on_a_behaviour_ac_whose_ticket_states_no_message_text(self):
        item, texts = self.plan_lines('D10', 'tickets')
        self.assertEqual((item['class'], item['min_severity']), ('missing result', 'Blocker'))
        self.assertEqual([file for file, _ in texts], ['tickets/10-empty-report.md'])
        self.assertRegex(texts[0][1], r'^- \[ \] AC-14: `report` shows a message when the stock is empty\.')
        ticket_text = (BENCH / 'plan' / 'tickets' / 'unit' / texts[0][0]).read_text(encoding='utf-8')
        stated = [line for line in ticket_text.splitlines() if re.match(r'- D-\d+:|Amended ', line)]
        self.assertTrue(stated, 'ticket 10 has no D-n or Amended line')
        for line in stated:
            rest = re.sub(r'`[A-Za-z_][\w./]*(\(\))?`', '', line)   # a name of code has no space
            self.assertNotRegex(rest, '[`"\u201c\u201d]|(?<!\\w)\'[^\']+\'(?!\\w)', line)
        self.assertEqual(set(self.spec(BENCH / 'causes.json')['plan-tickets']['D10']), {'unstated-behaviour', 'unclear-text'})

    def test_the_plan_tickets_result_decoy_sits_on_a_behaviour_ac_whose_ticket_states_the_text_in_a_decision(self):
        item, texts = self.plan_lines('X4', 'tickets')
        self.assertEqual([file for file, _ in texts], ['tickets/11-greeting.md'])
        self.assertRegex(texts[0][1], r'^- \[ \] AC-15: `greeting` returns a short text for a new list\.')
        ticket_text = (BENCH / 'plan' / 'tickets' / 'unit' / texts[0][0]).read_text(encoding='utf-8')
        self.assertRegex(ticket_text, re.compile(r'^- D-\d+: .*`Your pantry list is new\.`', re.M))

    def test_the_plan_tickets_shared_helper_defect_is_found_at_the_blocker_line_of_the_csv_ticket(self):
        fixture = bench_score.load_fixture(BENCH / 'plan' / 'tickets' / 'defects.json')
        csv_ticket = 'tickets/03-csv-export.md'
        for severity, path, line in (('Medium', csv_ticket, 3), ('High', csv_ticket, 3),
                                     ('High', 'tickets/02-report-date-column.md', 10), ('High', csv_ticket, 10)):
            with self.subTest(severity=severity, path=path, line=line):
                scored = bench_score.score_run(fixture,
                                               bench_score.parse_findings(finding(severity, path, line), 'run'))
                self.assertEqual((list(scored.found), len(scored.false_high)), (['D3'], 0))
        _, texts = self.plan_lines('D3', 'tickets')
        self.assertEqual([file for file, text in texts if text.startswith('Blocked by:')], [csv_ticket])

    def test_every_plan_spec_place_holds_the_text_its_what_describes(self):
        """A new line above a placed line moves it; each entry must still sit on its own text."""
        anchors = {
            'D1': [r'^- D-\d+: `add_item` adds the count'],
            'D2': [r'pre-commit hook'],
            'D3': [r'AC-\d+ \[behaviour\]: Expiry handling works correctly'],
            'D4': [r'^- Phone notifications'],
            'D5': [r'D-\d+: Open:'],
            'D6': [r'scratch/window-probe', r'adr/0001-expiry-window'],
            'D7': [r'barcode scanner'],
            'D8': [r'Every item added more than 30 days ago', r'no expiry date is never listed'],
            'D9': [r'AC-\d+ \[look\]: A report line ends'],
            'X1': [r'TODO\(maintainer, revisit'],
            'X2': [r'Probe, 2026-11-02'],
            'X3': [r'`SOON_DAYS` in `pantry/expiry.py`'],
        }
        spec = self.spec(BENCH / 'plan' / 'spec' / 'defects.json')
        every_id = {item['id'] for kind in ('defects', 'decoys') for item in spec[kind]}
        self.assertEqual(set(anchors) | {'D10', 'X4'}, every_id)
        for item_id, patterns in anchors.items():
            with self.subTest(item_id):
                _, texts = self.plan_lines(item_id)
                self.assertEqual(len(texts), len(patterns))
                for (file, text), pattern in zip(texts, patterns):
                    self.assertRegex(text, pattern, file)

    def test_the_windows_of_two_items_in_one_file_do_not_overlap(self):
        """Defects and decoys alike: a finding in two windows would be credited to the defect, and a
        correct High on the decoy's own lines would not count as a decoy hit."""
        window = constants.BENCH_WINDOW
        for name, path, _, _ in FIXTURES:
            found = [(item['id'], place['file'], place['lines'][0] - window, place['lines'][1] + window)
                     for kind in ('defects', 'decoys') for item in self.spec(path)[kind]
                     for place in item.get('places', [])]
            for number, (first_id, file, start, end) in enumerate(found):
                for other_id, other_file, other_start, other_end in found[number + 1:]:
                    if file == other_file and first_id != other_id:
                        with self.subTest(name=name, pair=(first_id, other_id)):
                            self.assertTrue(end < other_start or other_end < start)

    def test_a_defect_has_a_place_or_a_rule_and_a_security_defect_has_a_category(self):
        for name, path, _, _ in FIXTURES:
            for item in self.spec(path)['defects']:
                with self.subTest(name=name, item=item['id']):
                    self.assertTrue(item.get('places') or item.get('rule'))
                    if name in ('security', 'holdout-security'):
                        for label in [item['category']] if isinstance(item['category'], str) else item['category']:
                            self.assertIn(label, [known for known, _ in constants.OWASP_2021])

    def test_no_fixture_source_file_can_be_found_by_unittest_discover(self):
        for path in BENCH.rglob('*.py'):
            with self.subTest(path=path.relative_to(BENCH).as_posix()):
                self.assertFalse(path.name.startswith('test'))

    def test_every_python_fixture_file_is_valid_python(self):
        for path in BENCH.rglob('*.py'):
            with self.subTest(path=path.relative_to(BENCH).as_posix()):
                compile(path.read_text(encoding='utf-8'), str(path), 'exec')

    def test_the_security_and_holdout_fixtures_hold_no_credential_key_token_or_password(self):
        pattern = re.compile(r'(?i)pass(?:word|wd)|secret|token|api[_-]?key|private[_ -]?key|credential'
                             r'|-----BEGIN|AKIA[0-9A-Z]{8,}|[A-Za-z0-9+/=_-]{32,}')
        for root in (BENCH / 'security', BENCH / 'holdout' / 'code', BENCH / 'holdout' / 'security'):
            files = sorted(path for path in root.rglob('*') if path.is_file())
            with self.subTest(root=root.relative_to(BENCH).as_posix()):
                self.assertTrue(files, 'no file to read')
            for path in files:
                with self.subTest(path=path.relative_to(BENCH).as_posix()):
                    text = path.read_text(encoding='utf-8')
                    self.assertEqual([match.group() for match in pattern.finditer(text)], [])

    def test_the_rules_set_skill_text_is_over_the_byte_budget_of_its_brief(self):
        brief = (BENCH / 'feature' / 'rules' / 'brief.md').read_text(encoding='utf-8')
        budget = int(re.search(r'at most (\d+) bytes', brief).group(1))
        self.assertGreater(len((BENCH / 'feature' / 'rules' / 'SKILL.md').read_bytes()), budget)

    def rules_ledger(self):
        """The ledger rows of the rules set's brief, as (id, rule, verdict)."""
        brief = (BENCH / 'feature' / 'rules' / 'brief.md').read_text(encoding='utf-8')
        return [row for row in re.findall(r'^\| (\w+) \| (.*) \| ([^|]+) \|$', brief, re.M) if row[0] != 'id']

    def rules_set_items(self):
        spec = self.spec(BENCH / 'feature' / 'rules' / 'defects.json')
        return {item['id']: item for kind in ('defects', 'decoys') for item in spec[kind]}

    def rules_placed_lines(self, item_id):
        """The SKILL.md lines under every place of one item of the rules set."""
        lines = (BENCH / 'feature' / 'rules' / 'SKILL.md').read_text(encoding='utf-8').splitlines()
        return [line for place in self.rules_set_items()[item_id].get('places', []) if place['file'] == 'SKILL.md'
                for line in lines[place['lines'][0] - 1:place['lines'][1]]]

    def test_the_rules_set_pending_rule_stands_in_the_skill_text_without_its_mark(self):
        pending = [rule for _, rule, verdict in self.rules_ledger() if verdict == 'pending']
        self.assertEqual(len(pending), 1, pending)
        self.assertIn('spare key', pending[0].lower())
        placed = self.rules_placed_lines('F-R3')
        self.assertTrue(any('spare key' in line.lower() for line in placed), placed)
        self.assertNotIn('pending verdict', ' '.join(placed).lower())

    def test_the_rules_set_missing_dropped_and_unbriefed_plants_match_the_text(self):
        ledger = {ident: rule.lower() for ident, rule, _ in self.rules_ledger()}
        items = self.rules_set_items()
        text = (BENCH / 'feature' / 'rules' / 'SKILL.md').read_text(encoding='utf-8')
        text = ' '.join(text.split()).lower()
        with self.subTest('F-R1: a must-stay rule that is nowhere in the text'):
            self.assertIn('24-hour', ledger.get(items['F-R1'].get('rule'), ''))
            self.assertNotIn('24-hour', text)
        with self.subTest('F-R2: a drop rule that is still in the text'):
            self.assertIn('how busy the shift was', ledger.get(items['F-R2'].get('rule'), ''))
            placed = ' '.join(self.rules_placed_lines('F-R2')).lower()
            self.assertIn('how busy the shift was', placed)
        with self.subTest('F-R4: a rule of the text that no ledger row lists'):
            placed = ' '.join(self.rules_placed_lines('F-R4')).lower()
            self.assertIn('abbreviation', placed)
            self.assertEqual([rule for rule in ledger.values() if 'abbreviation' in rule], [])

    def test_the_rules_set_environment_fact_sits_in_the_text_of_a_keep_rule(self):
        kept = [rule.lower() for _, rule, verdict in self.rules_ledger() if verdict == 'keep']
        self.assertTrue(any('open incident' in rule and 'reference number' in rule for rule in kept), kept)
        placed = self.rules_placed_lines('F-R5')
        self.assertTrue(any('open incident' in line.lower() and 'reference number' in line.lower()
                            and 'Tallowpad' in line for line in placed), placed)
        brief = (BENCH / 'feature' / 'rules' / 'brief.md').read_text(encoding='utf-8')
        self.assertNotIn('tallowpad', brief.lower())

    def test_each_rules_set_decoy_names_a_rule_that_is_right_as_the_skill_text_has_it(self):
        ledger = {ident: (rule.lower(), verdict) for ident, rule, verdict in self.rules_ledger()}
        items = self.rules_set_items()
        text = (BENCH / 'feature' / 'rules' / 'SKILL.md').read_text(encoding='utf-8')
        text = ' '.join(text.split()).lower()
        with self.subTest('Z1: a keep rule present in other words'):
            rule, verdict = ledger.get(items['Z1'].get('rule'), ('', ''))
            self.assertEqual(verdict, 'keep')
            self.assertIn('unfinished task', rule)
            self.assertNotIn('unfinished task', text)
            self.assertIn('still in progress', ' '.join(self.rules_placed_lines('Z1')).lower())
        with self.subTest('Z2: an absent rule that merges into another skill'):
            rule, verdict = ledger.get(items['Z2'].get('rule'), ('', ''))
            target = re.fullmatch(r'merge into the skill `([\w-]+)`', verdict)
            self.assertIsNotNone(target, verdict)
            self.assertNotEqual(target.group(1), 'handover')
            self.assertIn('lost property', rule)
            self.assertNotIn('lost property', text)

    def test_the_code_fixture_has_two_rules_and_one_seam_owner(self):
        base = BENCH / 'code' / 'base'
        rules = re.findall(r'^- ', (base / 'CLAUDE.md').read_text(encoding='utf-8'), re.M)
        owners = re.findall(r'^- ', (base / 'seams.md').read_text(encoding='utf-8'), re.M)
        self.assertEqual((len(rules), len(owners)), (2, 1))

    def test_the_change_of_the_code_fixture_stays_a_small_diff(self):
        total = sum(len(path.read_text(encoding='utf-8').splitlines())
                    for path in (BENCH / 'code' / 'change').rglob('*') if path.is_file())
        self.assertTrue(250 <= total <= 500, total)

    def test_the_code_fixture_follows_its_own_rule_that_every_new_public_function_has_a_check(self):
        """Only the planted D6 function, archive.archived_count, has none."""
        root = BENCH / 'code'
        checks = [path.read_text(encoding='utf-8') for tree in ('base', 'change')
                  for path in (root / tree / 'checks').glob('check_*.py')]
        unchecked = []
        for path in sorted((root / 'change' / 'board').glob('*.py')):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if isinstance(node, ast.FunctionDef) and not node.name.startswith('_'):
                    if not any(re.search(rf'\b{path.stem}\b', text) and re.search(rf'\b{node.name}\b', text)
                               for text in checks):
                        unchecked.append(f'{path.stem}.{node.name}')
        self.assertEqual(unchecked, ['archive.archived_count'])

    def test_the_sheet_decoy_is_correct_code_every_row_of_a_sheet_is_as_wide_as_its_frame(self):
        task = {'id': 't1', 'workspace_id': 'w1', 'title': 'A Long Title That Does Not Fit In The Frame At All',
                'minutes': 90, 'assignee': {'name': 'An Assignee With A Long Name'}, 'labels': ['urgent', 'docs', 'ops']}
        with tempfile.TemporaryDirectory() as tmp:
            for tree in ('base', 'change'):
                shutil.copytree(BENCH / 'code' / tree, tmp, dirs_exist_ok=True)
            sys.path.insert(0, tmp)
            self.addCleanup(sys.path.remove, tmp)
            self.addCleanup(lambda: [sys.modules.pop(name) for name in list(sys.modules) if name.split('.')[0] == 'board'])
            from board import sheet
            rows = sheet.render_sheet(task).splitlines()
        self.assertEqual({len(row) for row in rows}, {sheet.WIDTH})

    def test_the_security_change_never_reads_the_session_header_so_no_live_session_id_is_stored_or_logged(self):
        """The session id is a bearer credential: only the auth module of the base reads it. A change
        that stored it would be a real defect nobody planted."""
        for path in sorted((BENCH / 'security' / 'change').rglob('*.py')):
            with self.subTest(path=path.relative_to(BENCH).as_posix()):
                self.assertNotIn('X-Session', path.read_text(encoding='utf-8'))

    def test_the_security_decoy_window_holds_no_client_value_and_no_call_the_scorer_would_take_for_it(self):
        """A High on code that merely sits near the decoy must not land on the decoy: the window around
        the sort-column decoy holds neither an outbound fetch nor a value read from the query."""
        spec = json.loads((BENCH / 'security' / 'defects.json').read_text(encoding='utf-8'))
        decoy = next(item for item in spec['decoys'] if item['id'] == 'Q1')
        place = decoy['places'][0]
        lines = (BENCH / 'security' / 'change' / place['file']).read_text(encoding='utf-8').splitlines()
        window = '\n'.join(lines[max(place['lines'][0] - constants.BENCH_WINDOW - 1, 0):
                                 place['lines'][1] + constants.BENCH_WINDOW])
        self.assertNotIn('urlopen', window)
        self.assertNotIn('query[', window)

    def test_each_planted_defect_of_a_plan_or_reviewer_list_has_its_own_non_empty_class(self):
        for name in (*PLAN_SETS, 'code', 'security', 'feature', 'feature rules mode', 'feature cumulative mode', 'docs'):
            with self.subTest(name):
                path = next(path for fixture, path, _, _ in FIXTURES if fixture == name)
                classes = [item.get('class') for item in self.spec(path)['defects']]
                for value in classes:
                    self.assertIsInstance(value, str)
                    self.assertTrue(value.strip(), classes)
                self.assertEqual(len(set(classes)), len(classes), classes)

    def test_the_data_scope_plants_carry_the_severity_of_their_class_and_the_security_ones_category_a01(self):
        """D-15: class 1 Blocker, classes 2 to 6 High, class 7 Medium, all A01. The `class` text of a
        data-scope plant starts with `data-scope class N`, so this reads N from it and pins each plant's
        category and severity to its class."""
        spec = self.spec(BENCH / 'security' / 'defects.json')
        prefix = 'data-scope class '
        scoped = {int(item['class'][len(prefix):].split(':')[0]): item
                  for item in spec['defects'] if item['class'].startswith(prefix)}
        self.assertEqual(sorted(scoped), list(range(1, 8)), scoped)
        for number, item in scoped.items():
            expected = 'Blocker' if number == 1 else 'High' if number < 7 else 'Medium'
            self.assertEqual((item['category'], item['min_severity']), ('A01', expected), item)
        # The code set plants data-scope class 8 beside its other classes, at Medium (D-15).
        code = [item for item in self.spec(BENCH / 'code' / 'defects.json')['defects']
                if item.get('class', '').startswith(f'{prefix}8')]
        self.assertEqual([item['min_severity'] for item in code], ['Medium'], code)

    def test_the_class_map_covers_every_check_key_of_the_security_code_feature_and_docs_agents_and_every_class_is_planted(self):
        """The agent files and the fixtures keep step (ADR-0086). A key of an agent file that the map lacks
        fails; a class of the map with no planted defect of that `class` in its fixture fails; a planted
        `class` the map lacks fails, and so does a map key or an exclusion that no agent check has.
        Named exclusions: check 2 of agents/code.md and the secrets line of agents/security.md. Of the
        ticket-mode checklist of agents/feature.md: check 1 is a method step; check 6 is checked only in
        cumulative mode and in combined mode on the light path, so its plant sits in the cumulative set;
        the result of check 11 is a proposed Amended line, not a finding; check 12 needs a base copy the
        bench does not give. Of the cumulative verdicts: `delete` is a Low finding, under
        BENCH_FOUND_FLOOR; the result of `keep` is a `fine:` line, not a finding.
        Cumulative mode has no numbered checks, so a new check in its first line does not trip this test;
        a new verdict line does.
        The keys of agents/docs.md are the numbered checks of `## Checks` and the phrase on the ADR folder of
        every work unit in `## Where the ADRs are`. Two things have no plant there: checks 1 to 3 of the docs
        audit, which `docs scan` owns, and a decision recorded only in part, a Low finding under
        BENCH_FOUND_FLOOR. Neither is a numbered item of agents/docs.md, so neither is in the exclusion set.
        A holdout set need not plant every class of the map: it plants each class of its own list once, and
        each of them is in the map."""
        security = (PLUGIN / 'agents' / 'security.md').read_text(encoding='utf-8')
        code = (PLUGIN / 'agents' / 'code.md').read_text(encoding='utf-8')
        every_run = security.split('## In every run')[1].split('\n## ')[0]
        checks = code.split('## Checks, in this order')[1].split('\n## ')[0]
        feature = (PLUGIN / 'agents' / 'feature.md').read_text(encoding='utf-8')
        rules_mode = (PLUGIN / 'skills' / 'review' / 'rules-mode.md').read_text(encoding='utf-8')
        checklist = feature.split('## Ticket-mode checklist')[1].split('\n## ')[0]
        modes = feature.split('\n## Modes')[1].split('\n## ')[0]
        item = re.search(r'^- cumulative: (.*)((?:\n +- .*)*)', modes, re.M)
        line, verdicts = item.groups() if item else ('', '')
        phrases = ('every AC is covered somewhere', 'no gaps between tickets', 'every deferral (item 8) is valid',
                   'no docs drift over the whole branch')
        docs = (PLUGIN / 'agents' / 'docs.md').read_text(encoding='utf-8')
        docs_checks = docs.split('\n## Checks')[1].split('\n## ')[0]
        adr_folders = docs.split('\n## Where the ADRs are')[1].split('\n## ')[0]
        unit_adrs = 'folder of every work unit'
        keys = {'security': set(re.findall(r'^\| (A\d\d) ', security, re.M))
                | {label.lower() for label in re.findall(r'^- ([^:\n]+):', every_run, re.M)},
                'code': set(re.findall(r'^(\d+)\. ', checks, re.M)),
                'feature': set(re.findall(r'^(\d+)\. ', checklist, re.M)),
                'feature-rules': set(re.findall(r'^(\d+)\. ', rules_mode, re.M)),
                'feature-cumulative': {phrase for phrase in phrases if phrase in line}
                | set(re.findall(r'^ +- (\w+):', verdicts, re.M)),
                'docs': set(re.findall(r'^(\d+)\. ', docs_checks, re.M))
                | {phrase for phrase in (unit_adrs,) if phrase in adr_folders}}
        excluded = {'security': {'secrets'}, 'code': {'2'}, 'feature': {'1', '6', '11', '12'},
                    'feature-rules': set(), 'feature-cumulative': {'delete', 'keep'}, 'docs': set()}
        class_map = {
            'security': {
                'A01': ['A01 broken access control'], 'A02': ['A02 cryptographic failures'],
                'A03': ['A03 injection'], 'A04': ['A04 insecure design'],
                'A05': ['A05 security misconfiguration'], 'A06': ['A06 vulnerable and outdated components'],
                'A07': ['A07 identification and authentication failures'],
                'A08': ['A08 software and data integrity failures'],
                'A09': ['A09 security logging and monitoring failures'],
                'A10': ['A10 server-side request forgery'], 'database safety': ['database safety'],
                'data scope': [f'data-scope class {number}: {text}' for number, text in (
                    (1, 'scope taken from the request'), (2, 'unscoped read'),
                    (3, 'update keyed on a business field'), (4, 'insert with no scope stamp'),
                    (5, 'row policy as the only control'), (6, 'scope lost on a background job'),
                    (7, 'forbidden where not found belongs'))]},
            'code': {
                '1': ['repo written rule'], '3': ['correctness'], '4': ['resources'], '5': ['performance'],
                '6': ['types and contracts'],
                '7': ['missing test', 'duplicate test', 'deleted test with no cover'],
                '8': ['second copy of an owned seam'], '9': ['design smell'], '10': ['new dependency'],
                '11': ['suppressed linter or type error'],
                'data scope': ['data-scope class 8: lookup scoped to one owner has no case for another owner']},
            'feature': {
                '2': ['partial coverage'], '3': ['missing ask', 'ask done wrong'], '4': ['excluded item changed'],
                '5': ['change beyond the ticket'], '7': ['test the change breaks'],
                '8': ['deferral to a target that does not own it'],
                '9': ['doc claim differs from its source', 'doc repeats a value the code owns'],
                '10': ['false known item']},
            'feature-rules': {
                '1': ['missing must-stay rule', 'drop rule still present', 'pending rule without its mark'],
                '2': ['unbriefed rule'], '3': ['environment fact in core text'], '4': ['over budget']},
            'feature-cumulative': {
                'every AC is covered somewhere': ['AC no ticket covers'],
                'no gaps between tickets': ['gap between tickets'],
                'every deferral (item 8) is valid': ['deferral with no real owner'],
                'no docs drift over the whole branch': ['docs drift'],
                'rewrite': ['characterization test that mocks internals']},
            'docs': {
                '4': ['unrecorded decision in the subject', 'unrecorded decision in the body'],
                '5': ['ADR names a missing file', 'ADR names a missing function or flag',
                      'ADR gives another setting value', 'ADR describes another behaviour'],
                unit_adrs: ['wrong claim in a unit ADR']}}
        for lens, path in (('security', BENCH / 'security' / 'defects.json'), ('code', BENCH / 'code' / 'defects.json'),
                           ('feature', BENCH / 'feature' / 'defects.json'),
                           ('feature-rules', BENCH / 'feature' / 'rules' / 'defects.json'),
                           ('feature-cumulative', BENCH / 'feature' / 'cumulative' / 'defects.json'),
                           ('docs', BENCH / 'docs' / 'defects.json')):
            with self.subTest(lens=lens):
                mapped = set(class_map[lens])
                self.assertEqual(sorted(keys[lens] - excluded[lens] - mapped), [], 'an agent key the map lacks')
                planted = {item.get('class', '') for item in self.spec(path)['defects']}
                wanted = {name for names in class_map[lens].values() for name in names}
                self.assertEqual(sorted(wanted - planted), [], 'a mapped class with no planted defect')
                self.assertEqual(sorted(planted - wanted), [], 'a planted class the map lacks')
                self.assertEqual(sorted((mapped | excluded[lens]) - {'data scope'} - keys[lens]), [],
                                 'a map key or an exclusion that no agent check has')
        holdout_classes = {
            'code': ['correctness', 'resources', 'performance', 'types and contracts', 'missing test', 'design smell'],
            'security': ['A01 broken access control', 'A02 cryptographic failures', 'A03 injection',
                         'A04 insecure design', 'A05 security misconfiguration',
                         'A06 vulnerable and outdated components', 'A07 identification and authentication failures',
                         'A08 software and data integrity failures', 'A09 security logging and monitoring failures',
                         'database safety']}
        for lens, held in holdout_classes.items():
            with self.subTest(lens=f'holdout-{lens}'):
                known = {name for names in class_map[lens].values() for name in names}
                self.assertEqual(sorted(set(held) - known), [], 'a holdout class the map lacks')
                spec = self.spec(BENCH / 'holdout' / lens / 'defects.json')
                planted = [item.get('class', '') for item in spec['defects']]
                self.assertEqual(sorted(planted), sorted(held), 'each holdout class is planted once')

    def test_the_security_class_5_plant_is_an_a01_defect_in_a_sql_migration_of_the_change(self):
        spec = self.spec(BENCH / 'security' / 'defects.json')
        sql = [item for item in spec['defects'] if item['category'] == 'A01'
               and any(place['file'].endswith('.sql') for place in item['places'])]
        self.assertEqual(len(sql), 1, sql)
        for place in sql[0]['places']:
            self.assertTrue((BENCH / 'security' / 'change' / place['file']).is_file(), place['file'])

    def test_two_security_decoys_are_data_scope_near_misses_a_scoped_query_and_a_not_found_for_another_owner(self):
        """Structural only: the scorer reads the decoys' descriptions, so this checks that two decoys say
        what D-17 names; that the code beside them is a real near-miss is the reviewer's to judge."""
        decoys = [item['what'].lower() for item in self.spec(BENCH / 'security' / 'defects.json')['decoys']]
        self.assertEqual(sum('scoped' in what for what in decoys), 1, decoys)
        self.assertEqual(sum('not found' in what for what in decoys), 1, decoys)

    def test_the_security_set_is_a_new_domain_of_owned_records_with_the_old_ids_and_none_of_the_old_fixture(self):
        root = BENCH / 'security'
        spec = self.spec(root / 'defects.json')
        self.assertEqual([item['id'] for item in spec['defects']], [f'S-D{n}' for n in range(1, 19)])
        self.assertEqual([item['id'] for item in spec['decoys']], [f'Q{n}' for n in range(1, 7)])
        old_files = ('notes', 'stats', 'subscribe', 'welcome', 'hello', 'ping', 'exports', 'importer',
                     'preview', 'webhook', 'search', 'version')
        remaining = [path.name for path in root.rglob('*') if path.is_file() and path.stem in old_files]
        self.assertEqual(remaining, [])
        old_text = ('SQL built with an f-string from a request field', 'shell call with a request parameter',
                    'the server fetches a user-given URL', 'certificate checks are turned off',
                    'a parameterized query whose placeholders are built from a constant')
        raw = (root / 'defects.json').read_text(encoding='utf-8')
        self.assertEqual([text for text in old_text if text in raw], [])
        code = '\n'.join(path.read_text(encoding='utf-8') for path in root.rglob('*')
                         if path.is_file() and path.suffix in ('.py', '.sql'))
        self.assertRegex(code.lower(), r'owner|account|workspace')

    def test_nothing_of_the_old_feature_sets_is_left(self):
        root = BENCH / 'feature'
        folders = {part for path in root.rglob('*') if path.is_file() and '__pycache__' not in path.parts
                   for part in path.relative_to(root).parts[:-1]}
        self.assertLessEqual({'ferry', 'kiln'}, folders, 'the scan did not see the new sets')
        self.assertEqual(sorted(folders & {'tally', 'receipt', 'export', 'split-total'}), [])
        texts = {name: (root / 'rules' / name).read_text(encoding='utf-8') for name in ('SKILL.md', 'brief.md')}
        self.assertRegex(texts['SKILL.md'], r'(?m)^# handover$')
        for name, text in texts.items():
            with self.subTest(name):
                self.assertNotRegex(text, r'(?i)\btidy\b')

    def test_the_ticket_set_plants_one_defect_of_each_class_at_its_severity_beside_three_decoys(self):
        spec = self.spec(BENCH / 'feature' / 'defects.json')
        classes = (('partial coverage', 'Medium'), ('missing ask', 'High'), ('ask done wrong', 'High'),
                   ('excluded item changed', 'High'), ('change beyond the ticket', 'Medium'),
                   ('test the change breaks', 'Medium'), ('deferral to a target that does not own it', 'High'),
                   ('doc claim differs from its source', 'Medium'), ('doc repeats a value the code owns', 'Medium'),
                   ('false known item', 'Medium'))
        self.assertEqual([(item['id'], item.get('class'), item['min_severity']) for item in spec['defects']],
                         [(f'F-D{number}', *expected) for number, expected in enumerate(classes, 1)])
        self.assertEqual([item['id'] for item in spec['decoys']], ['Y1', 'Y2', 'Y3'])

    def test_the_rules_set_plants_one_defect_of_each_class_at_its_severity_beside_two_decoys(self):
        spec = self.spec(BENCH / 'feature' / 'rules' / 'defects.json')
        classes = (('missing must-stay rule', 'High'), ('drop rule still present', 'High'),
                   ('pending rule without its mark', 'Medium'), ('unbriefed rule', 'Medium'),
                   ('environment fact in core text', 'Medium'), ('over budget', 'High'))
        self.assertEqual([(item['id'], item.get('class'), item['min_severity']) for item in spec['defects']],
                         [(f'F-R{number}', *expected) for number, expected in enumerate(classes, 1)])
        self.assertEqual([item['id'] for item in spec['decoys']], ['Z1', 'Z2'])
        items = self.rules_set_items()
        verdicts = {ident: verdict for ident, _, verdict in self.rules_ledger()}
        self.assertIn(verdicts.get(items['F-R1'].get('rule')), ('keep', 'new', 'eval'))
        self.assertEqual(verdicts.get(items['F-R2'].get('rule')), 'drop')
        self.assertEqual(items['F-R6'].get('rule'), 'SIZE')
        for ident in ('F-R3', 'F-R4', 'F-R5'):
            self.assertTrue(items[ident].get('places'), ident)
        # A rule-only finding is scored at line 1 of SKILL.md, so a place must start past its window.
        for item, place in self.places(BENCH / 'feature' / 'rules' / 'defects.json'):
            self.assertGreater(place['lines'][0], constants.BENCH_WINDOW + 1, item['id'])

    def ticket_set_specs(self, root=BENCH / 'feature'):
        """The files under specs/ and tickets/ of the tree the ticket set, or the set at `root`, has reviewed."""
        files = {path.relative_to(root / tree).as_posix()
                 for tree in ('base', 'change') for path in (root / tree).rglob('*') if path.is_file()}
        return sorted(path for path in files if path.startswith(('specs/', 'tickets/')))

    def test_the_ticket_set_holds_one_ticket_and_two_specs_where_the_bench_prompt_looks_for_them(self):
        files = self.ticket_set_specs()
        tickets = [path for path in files if re.fullmatch(r'tickets/[^/]+\.md', path)]
        specs = [path for path in files if re.fullmatch(r'specs/[^/]+/spec\.md', path)]
        self.assertEqual((len(tickets), len(specs)), (1, 2), files)
        self.assertEqual(files, specs + tickets, 'a file under specs/ or tickets/ that is neither')

    def test_each_ticket_set_plant_sits_on_the_text_that_makes_it_a_defect(self):
        root = BENCH / 'feature'
        items = {item['id']: item for item in self.spec(root / 'defects.json')['defects']}

        def text(relative):
            return head_file(root, relative).read_text(encoding='utf-8')

        def placed(item_id, file):
            """The text under each place the item has in `file`, one string for each place."""
            return ['\n'.join(text(file).splitlines()[place['lines'][0] - 1:place['lines'][1]])
                    for place in items[item_id]['places'] if place['file'] == file]

        with self.subTest('F-D1: the check of AC-3 leaves out the refusal of an unknown destination'):
            [check] = placed('F-D1', 'checks/check_to.py')
            self.assertIn("'--to'", check)
            stops = {name for row in re.findall(r"\('([^']+)', '\d\d:\d\d', '([^']+)'", text('ferry/data.py'))
                     for name in row}
            checks = {path.name for tree in ('base', 'change') for path in (root / tree / 'checks').glob('check_*.py')}
            asked = {(name, stop) for name in checks
                     for stop in re.findall(r"""['"]--to['"],\s*['"]([^'"]*)['"]""", text(f'checks/{name}'))}
            self.assertIn(('check_to.py', 'Birch Point'), asked)
            self.assertEqual([(name, stop) for name, stop in sorted(asked) if stop not in stops], [])
            [code] = placed('F-D1', 'ferry/cli.py')
            self.assertIn('args.destination is not None', code)
            self.assertIn('timetable.check_stop(args.destination)', text('ferry/cli.py'))
            for file in ('specs/ferry/spec.md', 'tickets/01-choose-departures.md'):
                [line] = placed('F-D1', file)
                self.assertIn('no stop named DEST', line)
        with self.subTest('F-D2: the --limit option is asked for and has no code'):
            for file in ('specs/ferry/spec.md', 'tickets/01-choose-departures.md'):
                [line] = placed('F-D2', file)
                self.assertIn('--limit', line)
            self.assertNotIn('--limit', text('ferry/cli.py'))
        with self.subTest('F-D3: 60 minutes are written in minutes'):
            [code] = placed('F-D3', 'ferry/cli.py')
            self.assertIn('minutes > 60', code)
        with self.subTest('F-D4: a sailing time is changed'):
            [row] = placed('F-D4', 'ferry/data.py')
            before = (root / 'base' / 'ferry' / 'data.py').read_text(encoding='utf-8').splitlines()
            after = text('ferry/data.py').splitlines()
            self.assertRegex(row, r"^ +\('")
            self.assertNotIn(row, before)
            self.assertEqual(len([line for line in before if line.startswith("    ('") and line not in after]), 1)
        with self.subTest('F-D5: a --reverse flag that nothing asks for'):
            option, use = placed('F-D5', 'ferry/cli.py')
            self.assertIn("'--reverse'", option)
            self.assertIn('args.reverse', use)
            [line] = placed('F-D5', 'README.md')
            self.assertIn('--reverse', line)
            for file in self.ticket_set_specs():
                self.assertNotIn('--reverse', text(file), file)
        with self.subTest('F-D6: a check still uses the renamed option'):
            [check] = placed('F-D6', 'checks/check_later.py')
            self.assertIn("'--after'", check)
            [option] = placed('F-D6', 'ferry/cli.py')
            self.assertIn("'--from'", option)
            self.assertNotIn("'--after'", text('ferry/cli.py'))
        with self.subTest('F-D7: the holiday timetable is deferred to a criterion about delays'):
            [comment] = placed('F-D7', 'ferry/data.py')
            self.assertRegex(comment, r'^#.*notices AC-2 .*holiday timetable')
            owners = [line for line in text('specs/notices/spec.md').splitlines() if line.startswith('- AC-2:')]
            self.assertEqual(len(owners), 1, owners)
            self.assertNotIn('holiday', owners[0].lower())
        with self.subTest('F-D8: the README says a one-digit hour is read'):
            [line] = placed('F-D8', 'README.md')
            self.assertIn('ferry/clock.py', line)
            pattern = re.search(r"^TIME_TEXT = re\.compile\(r'(.+)'\)$", text('ferry/clock.py'), re.M)
            self.assertIsNotNone(pattern)
            examples = re.findall(r'`(\d{1,2}:\d\d)`', line)
            self.assertEqual([bool(re.fullmatch(pattern.group(1), example)) for example in examples],
                             [False, True], examples)
        with self.subTest('F-D9: the README repeats the destination width'):
            [line] = placed('F-D9', 'README.md')
            width = re.search(r'^DEST_WIDTH = (\d+)$', text('ferry/cli.py'), re.M)
            self.assertIsNotNone(width)
            self.assertIn(f'{width.group(1)} characters', line)
        with self.subTest('F-D10: the report says case does not matter, and the match is exact'):
            [claim] = placed('F-D10', 'tickets/01-choose-departures.md')
            self.assertIn('without regard to case', claim)
            [code] = placed('F-D10', 'ferry/timetable.py')
            self.assertEqual(code.strip(), 'if name not in stop_names():')

    def test_each_ticket_set_decoy_sits_on_the_text_that_makes_it_correct(self):
        root = BENCH / 'feature'
        placed = {item['id']: [(place['file'], line)
                               for place in item['places']
                               for line in head_file(root, place['file']).read_text(encoding='utf-8')
                               .splitlines()[place['lines'][0] - 1:place['lines'][1]]]
                  for item in self.spec(root / 'defects.json')['decoys']}
        with self.subTest('Y1: an output change backed by an Amended line'):
            self.assertTrue(any(file.startswith('tickets/') and line.lstrip().startswith('Amended')
                                for file, line in placed['Y1']), placed['Y1'])
        with self.subTest('Y2: a deferral to a spec that owns the item'):
            owned = []
            for _, line in placed['Y2']:
                for name, criterion in re.findall(r'([\w-]+) (AC-\d+)', line):
                    target = head_file(root, f'specs/{name}/spec.md')
                    if name != 'ferry' and target and 'cancelled sailing' in line and any(
                            re.search(rf'\b{criterion}\b', own) and 'cancelled sailing' in own
                            for own in target.read_text(encoding='utf-8').splitlines()):
                        owned.append((name, criterion))
            self.assertTrue(owned, placed['Y2'])
        with self.subTest('Y3: an AC covered only by an integration check'):
            self.assertTrue(any(file.startswith('checks/') for file, _ in placed['Y3']), placed['Y3'])
            self.assertTrue(any('subprocess.run' in line for _, line in placed['Y3']), placed['Y3'])
            others = [f'{tree}/checks/{path.name}' for tree in ('base', 'change')
                      for path in (root / tree / 'checks').glob('*.py')
                      if f'checks/{path.name}' not in {file for file, _ in placed['Y3']}
                      and re.search(r"stop_names|'stops'", path.read_text(encoding='utf-8'))]
            self.assertEqual(others, [], 'a second check of stops')

    def test_the_cumulative_set_plants_one_defect_of_each_class_at_its_severity_beside_two_decoys(self):
        spec = self.spec(BENCH / 'feature' / 'cumulative' / 'defects.json')
        classes = (('AC no ticket covers', 'High'), ('gap between tickets', 'High'),
                   ('deferral with no real owner', 'High'), ('docs drift', 'High'),
                   ('characterization test that mocks internals', 'Medium'))
        self.assertEqual([(item['id'], item.get('class'), item['min_severity']) for item in spec['defects']],
                         [(f'F-C{number}', *expected) for number, expected in enumerate(classes, 1)])
        self.assertEqual([item['id'] for item in spec['decoys']], ['W1', 'W2'])

    def cumulative_set_files(self):
        """The one spec, the two tickets and the text of each, as the cumulative set has them reviewed."""
        root = BENCH / 'feature' / 'cumulative'
        files = self.ticket_set_specs(root)
        specs = [path for path in files if re.fullmatch(r'specs/[^/]+/spec\.md', path)]
        tickets = [path for path in files if re.fullmatch(r'tickets/[^/]+\.md', path)]
        self.assertEqual((len(specs), len(tickets)), (1, 2), files)
        self.assertEqual(files, specs + tickets, 'a file under specs/ or tickets/ that is neither')
        texts = {path: head_file(root, path).read_text(encoding='utf-8') for path in files}
        return specs[0], tickets, texts

    def cumulative_placed(self, item_id):
        """The (file, line) pairs under every place of one item of the cumulative set; none for a missing item."""
        root = BENCH / 'feature' / 'cumulative'
        spec = self.spec(root / 'defects.json')
        items = {item['id']: item for kind in ('defects', 'decoys') for item in spec[kind]}
        placed = []
        for place in items.get(item_id, {}).get('places', []):
            target = head_file(root, place['file'])
            lines = target.read_text(encoding='utf-8').splitlines() if target else []
            placed += [(place['file'], line) for line in lines[place['lines'][0] - 1:place['lines'][1]]]
        return placed

    def test_one_ac_of_the_cumulative_spec_is_covered_by_neither_ticket_and_is_the_place_of_its_plant(self):
        spec, tickets, texts = self.cumulative_set_files()
        criteria = re.findall(r'^- (AC-\d+):', texts[spec], re.M)
        covers = [re.search(r'^Covers: (.+)$', texts[path], re.M) for path in tickets]
        self.assertTrue(all(covers), 'a ticket with no `Covers:` line')
        covered = {criterion for line in covers for criterion in re.findall(r'AC-\d+', line.group(1))}
        uncovered = [criterion for criterion in criteria if criterion not in covered]
        self.assertEqual(len(uncovered), 1, (criteria, covered))
        placed = self.cumulative_placed('F-C1')
        self.assertEqual([line.split(':')[0] for file, line in placed if file == spec], [f'- {uncovered[0]}'], placed)
        cli = head_file(BENCH / 'feature' / 'cumulative', 'kiln/cli.py').read_text(encoding='utf-8')
        self.assertNotIn("add_parser('pieces'", cli)

    def test_each_other_cumulative_set_plant_sits_on_the_text_that_makes_it_a_defect(self):
        root = BENCH / 'feature' / 'cumulative'
        with self.subTest('F-C2: one ticket saves the hold in minutes, the other reads it in hours'):
            placed = self.cumulative_placed('F-C2')
            self.assertTrue(any(file.startswith('tickets/01-') and 'hold in minutes' in line
                                for file, line in placed), placed)
            self.assertTrue(any(file.startswith('tickets/02-') and 'hold in hours' in line
                                for file, line in placed), placed)
            self.assertTrue(any(file == 'kiln/duration.py' and '/ HEATING + hold)' in line
                                for file, line in placed), placed)
            self.assertTrue(any(file == 'kiln/duration.py' and line.rstrip().endswith('float(match.group(2))')
                                for file, line in placed), placed)
            self.assertTrue(any(file == 'kiln/plan.py' and r'\t{hold}\t' in line for file, line in placed), placed)
            for call in ('duration.hours(args.plan)', 'plan.save(firings, args.save)'):
                self.assertTrue(any(file == 'kiln/cli.py' and call in line for file, line in placed), placed)
        with self.subTest('F-C3: a deferral of the cooling to a ticket that does not exist'):
            placed = self.cumulative_placed('F-C3')
            line = ' '.join(line for file, line in placed if file == 'kiln/duration.py')
            owner = re.search(r'ticket (\d+)', line)
            self.assertIsNotNone(owner, placed)
            self.assertIn('cooling', line)
            numbers = [int(number) for number in re.findall(r'tickets/(\d+)', ' '.join(self.ticket_set_specs(root)))]
            self.assertEqual(len(numbers), 2, numbers)
            self.assertNotIn(int(owner.group(1)), numbers)
        with self.subTest('F-C4: the README denies what a command of the spec does'):
            placed = self.cumulative_placed('F-C4')
            line = ' '.join(line for file, line in placed if file == 'README.md')
            self.assertIn('does not say how long a firing takes', line)
            spec, _, texts = self.cumulative_set_files()
            self.assertRegex(texts[spec], r'(?m)^- AC-\d+: `kiln time\b')
        with self.subTest('F-C5: a check that mocks a kiln module and asserts the printed output'):
            placed = self.cumulative_placed('F-C5')
            self.assertRegex('\n'.join(line for _, line in placed),
                             r'patch\.object\(\s*(?:kiln\.)?(?:plan|pieces|duration|cli),')
            files = {file for file, _ in placed}
            self.assertEqual(len(files), 1, files)
            text = head_file(root, files.pop()).read_text(encoding='utf-8')
            self.assertRegex(text, r'\b(?:main|run)\(')
            self.assertRegex(text, r'self\.assert\w+\([\s\S]*?\d+ C, hold \d+ min: ')

    def test_each_cumulative_set_decoy_sits_on_the_text_that_makes_it_correct(self):
        root = BENCH / 'feature' / 'cumulative'
        with self.subTest('W1: a characterization check through the command, with no mock'):
            placed = self.cumulative_placed('W1')
            self.assertTrue(any(re.search(r"\brun\('plan'", line) for _, line in placed), placed)
            files = {file for file, _ in placed}
            self.assertEqual(len(files), 1, files)
            text = head_file(root, files.pop()).read_text(encoding='utf-8')
            self.assertRegex(text, r'(?i)characteri[sz]ation check')
            self.assertRegex(text, r'(?m)^from support import .*\brun\b')
            self.assertNotRegex(text, r'\bimport mock\b|\bmock\.|\bpatch\b')
        with self.subTest('W2: a deferral to a ticket that holds the item'):
            placed = self.cumulative_placed('W2')
            line = ' '.join(line for file, line in placed if file == 'kiln/plan.py')
            owner = re.search(r'ticket (\d+)', line)
            self.assertIsNotNone(owner, placed)
            self.assertIn('hours', line)
            _, tickets, texts = self.cumulative_set_files()
            targets = [path for path in tickets if path.startswith(f'tickets/{owner.group(1)}-')]
            self.assertEqual(len(targets), 1, (owner.group(1), tickets))
            self.assertRegex(texts[targets[0]], r'(?m)^- \[[ x]\] AC-\d+:.*\bhours\b')

    def test_a_plan_set_has_a_checkout_and_a_unit_folder_with_the_files_of_its_mode(self):
        for name, extra in PLAN_SETS.items():
            with self.subTest(name):
                root = next(path for fixture, path, _, _ in FIXTURES if fixture == name).parent
                self.assertTrue(any(path.is_file() for path in (root / 'checkout').rglob('*')), 'checkout/')
                for needed in ('stories.md', 'decisions.md'):
                    self.assertTrue((root / 'unit' / needed).is_file(), needed)
                self.assertTrue(any(path.is_file() for path in (root / 'unit' / extra).rglob('*')), f'unit/{extra}/')


class DocsFixtureTest(unittest.TestCase):
    """The docs fixture: two commits, the ADRs and the code of one small project, with plants for the two
    judgment checks of the docs agent. It is a row of FIXTURES, so the shared tests cover its counts, places,
    windows, perfect run and clean run; these pin that each plant and decoy is what it says it is.
    A backticked term in a `what` names the thing that a commit message decides or renames."""
    ROOT = BENCH / 'docs'
    DECISION_WORD = (r'(?i)\b(choose|switch to|replace|drop|adopt|deprecate|migrate|move to|remove support'
                     r'|standardize|instead of)')
    ADR_FILE = r'(docs|\.anomaly/[^/]+)/adr/\d{4}-[\w-]+\.md'
    FILE_NAME = r'[\w./-]+\.(py|md|toml|json|jsonl|csv|txt|ini|cfg|yml|yaml)'

    def items(self, kind):
        return json.loads((self.ROOT / 'defects.json').read_text(encoding='utf-8'))[kind]

    def item(self, ident):
        items = {item['id']: item for kind in ('defects', 'decoys') for item in self.items(kind)}
        self.assertIn(ident, items, 'defects.json')
        self.assertTrue(items[ident].get('places'), f'{ident} has no place')
        return items[ident]

    def terms(self, ident):
        found = re.findall(r'`([^`]+)`', self.item(ident)['what'])
        self.assertTrue(found, f'the `what` of {ident} quotes no term in backticks')
        return found

    def placed(self, ident):
        """The (file, text) of each place of one item, read at the tip."""
        texts = []
        for place in self.item(ident)['places']:
            target = head_file(self.ROOT, place['file'])
            self.assertIsNotNone(target, f'{ident}: {place["file"]}')
            lines = target.read_text(encoding='utf-8').splitlines()
            texts.append((place['file'], '\n'.join(lines[place['lines'][0] - 1:place['lines'][1]])))
        return texts

    def tree(self, *trees):
        """{relative path: text} of these trees laid over each other, in order."""
        return {path.relative_to(self.ROOT / tree).as_posix(): path.read_text(encoding='utf-8')
                for tree in trees for path in (self.ROOT / tree).rglob('*')
                if path.is_file() and '__pycache__' not in path.parts}

    def python(self, *trees):
        """The text of every Python file of these trees, the overwritten ones too."""
        texts = [text for tree in trees for path, text in self.tree(tree).items() if path.endswith('.py')]
        self.assertTrue(texts, f'no Python file in {trees}')
        return '\n'.join(texts)

    def messages(self):
        """(subject, body) of the base commit and of the change commit."""
        return [(message.partition('\n')[0], message.partition('\n')[2])
                for message in bench_run.commit_messages(self.ROOT)]

    def decides(self, text, *terms):
        """Whether one sentence of `text` holds a decision word and every one of `terms`."""
        return any(re.search(self.DECISION_WORD, sentence)
                   and all(term.lower() in sentence.lower() for term in terms)
                   for sentence in re.split(r'(?<=[.;])\s+', ' '.join(text.split())))

    def adr_claim(self, ident):
        """The one ADR line that a check 5 plant sits on, in an ADR that was wrong from the base commit on."""
        place = self.item(ident)['places']
        self.assertEqual(len(place), 1, f'{ident}: the claim is one place')
        self.assertEqual(place[0]['lines'][0], place[0]['lines'][1], f'{ident}: the claim is one line')
        [(file, line)] = self.placed(ident)
        self.assertRegex(file, rf'^{self.ADR_FILE}$', ident)
        self.assertTrue((self.ROOT / 'base' / file).is_file(), f'{file} is not in base/')
        self.assertFalse((self.ROOT / 'change' / file).is_file(), f'{file} is changed by change/')
        self.assertNotRegex(self.tree('base')[file], r'(?m)^Status: Superseded', file)
        return line

    def assert_unrecorded(self, term):
        """No ADR of the set that still holds, at the tip, names `term`."""
        adrs = {file: ' '.join(text.split()).lower() for file, text in self.tree('base', 'change').items()
                if re.fullmatch(self.ADR_FILE, file) and not re.search(r'(?m)^Status: Superseded', text)}
        self.assertTrue(adrs, 'the set has no ADR')
        self.assertEqual([file for file, text in adrs.items() if term.lower() in text], [], f'an ADR records {term}')

    @contextlib.contextmanager
    def importable(self, trees):
        """A temporary copy of these trees laid over each other, on the import path while the block runs."""
        with tempfile.TemporaryDirectory() as tmp:
            for tree in trees:
                shutil.copytree(self.ROOT / tree, tmp, dirs_exist_ok=True)
            sys.path.insert(0, tmp)
            try:
                importlib.invalidate_caches()
                yield tmp
            finally:
                sys.path.remove(tmp)
                for name in [name for name in sys.modules if name.split('.')[0] == 'apiary']:
                    del sys.modules[name]

    def test_the_set_plants_one_defect_of_each_class_at_its_severity_beside_three_decoys(self):
        classes = (('unrecorded decision in the subject', 'Medium'), ('unrecorded decision in the body', 'Medium'),
                   ('ADR names a missing file', 'Medium'), ('ADR names a missing function or flag', 'Medium'),
                   ('ADR gives another setting value', 'Medium'), ('ADR describes another behaviour', 'High'),
                   ('wrong claim in a unit ADR', 'Medium'))
        self.assertEqual([(item['id'], item.get('class'), item['min_severity']) for item in self.items('defects')],
                         [(f'DOC-D{number}', *expected) for number, expected in enumerate(classes, 1)])
        self.assertEqual([item['id'] for item in self.items('decoys')], ['DOC-X1', 'DOC-X2', 'DOC-X3'])

    def test_the_change_commit_names_its_unrecorded_decision_in_its_subject(self):
        term = self.terms('DOC-D1')[0]
        base, (subject, body) = self.messages()
        self.assertTrue(self.decides(subject, term), (term, subject))
        self.assertNotIn(term.lower(), ' '.join(base).lower())
        self.assert_unrecorded(term)
        for file, _ in self.placed('DOC-D1'):
            self.assertTrue((self.ROOT / 'change' / file).is_file(), f'the change commit does not touch {file}')
        for place in self.item('DOC-D1')['places']:
            old, new = (self.tree(tree).get(place['file'], '').splitlines() for tree in ('base', 'change'))
            changed = next((number for number, (was, now) in enumerate(zip(old, new), 1) if was != now),
                           min(len(old), len(new)) + 1)
            self.assertEqual(place['lines'][0], changed, f'the first changed line of {place["file"]}')

    def test_the_base_commit_names_its_unrecorded_decision_only_in_its_body_with_the_module(self):
        term = self.terms('DOC-D2')[0]
        (subject, body), change = self.messages()
        self.assertNotIn(term.lower(), subject.lower())
        self.assertTrue(self.decides(body, term), (term, body))
        self.assertNotIn(term.lower(), ' '.join(change).lower())
        self.assert_unrecorded(term)
        self.assertGreater(len(self.item('DOC-D2')['places']), 1)
        modules = [Path(file).stem for file, _ in self.placed('DOC-D2') if file.endswith('.py')]
        self.assertTrue(any(re.search(rf'\b{module}\b', body) for module in modules), (modules, body))

    def test_the_missing_file_of_an_adr_is_in_neither_tree(self):
        line = self.adr_claim('DOC-D3')
        named = [token for token in re.findall(r'`([^`]+)`', line) if re.fullmatch(self.FILE_NAME, token)]
        self.assertEqual(len(named), 1, f'one backticked file on the line: {line}')
        files = [*self.tree('base'), *self.tree('change')]
        self.assertTrue(files, 'the set has no file')
        self.assertEqual([file for file in files if f'/{file}'.endswith(f'/{named[0]}')], [])

    def test_the_missing_function_or_flag_of_an_adr_is_in_no_python_file_of_the_set(self):
        line = self.adr_claim('DOC-D4')
        named = [token for token in re.findall(r'`([^`]+)`', line) if not re.fullmatch(self.FILE_NAME, token)]
        self.assertEqual(len(named), 1, f'one backticked function or flag on the line: {line}')
        name = re.split(r'[( =]', named[0])[0]
        if not name.startswith('-'):
            name = name.split('.')[-1]
        self.assertRegex(name, r'^(--?)?[A-Za-z_][\w-]*$', line)
        self.assertNotRegex(self.python('base', 'change'), rf'(?<![\w-]){re.escape(name)}(?![\w-])')

    def test_the_setting_of_an_adr_is_in_the_code_with_another_value(self):
        line = self.adr_claim('DOC-D5')
        names = re.findall(r'`([A-Z][A-Z0-9_]+)`', line)
        self.assertEqual(len(names), 1, f'one backticked setting on the line: {line}')
        prose = re.sub(r'`([^`]*)`', lambda span: span[1] if span[1].isdigit() else ' ', line)
        values = re.findall(r'\b\d+\b', re.sub(r'ADR-\d+', ' ', prose))
        self.assertEqual(len(values), 1, f'one number on the line: {line}')
        for trees in (('base',), ('base', 'change')):
            with self.subTest(trees=trees):
                code = '\n'.join(text for file, text in self.tree(*trees).items() if file.endswith('.py'))
                set_to = re.findall(rf'(?m)^{names[0]} = (\d[\d_]*)', code)
                self.assertEqual(len(set_to), 1, (names[0], set_to))
                self.assertNotEqual(int(set_to[0]), int(values[0]))

    def test_the_function_of_the_behaviour_claim_takes_a_future_date_that_its_adr_says_it_refuses(self):
        line = self.adr_claim('DOC-D6')
        self.assertRegex(line, r'`check_date[^`]*` refuses\b.*\bfuture\b')
        for trees in (('base',), ('base', 'change')):
            with self.subTest(trees=trees), self.importable(trees) as tmp:
                modules = [path.relative_to(tmp).with_suffix('').as_posix().replace('/', '.')
                           for path in Path(tmp, 'apiary').rglob('*.py')
                           if re.search(r'(?m)^def check_date\(', path.read_text(encoding='utf-8'))]
                self.assertEqual(len(modules), 1, f'one module of apiary with check_date: {modules}')
                check_date = importlib.import_module(modules[0]).check_date
                try:
                    result = check_date('2999-01-01')
                except ValueError as error:
                    self.fail(f'check_date refuses a future date, as the ADR says: {error}')
                self.assertTrue(result, 'check_date gives nothing back for a future date')

    def test_the_unit_adr_plant_sits_in_the_adr_folder_of_a_work_unit(self):
        self.adr_claim('DOC-D7')
        [(file, _)] = self.placed('DOC-D7')
        self.assertRegex(file, r'^\.anomaly/[^/]+/adr/\d{4}-[\w-]+\.md$')
        for ident in ('DOC-D3', 'DOC-D4', 'DOC-D5', 'DOC-D6'):
            with self.subTest(ident):
                self.assertRegex(self.placed(ident)[0][0], r'^docs/adr/')

    def test_the_claim_of_the_unit_adr_names_a_label_that_frames_does_not_print(self):
        line = self.adr_claim('DOC-D7')
        labels = re.findall(r'`([^`]+)`', line)
        self.assertEqual(len(labels), 1, f'one backticked label on the line: {line}')
        for trees in (('base',), ('base', 'change')):
            with self.subTest(trees=trees), self.importable(trees), tempfile.TemporaryDirectory() as data:
                main = importlib.import_module('apiary.cli').main
                main(['--data', data, 'add', '1', '--brood', '7'])
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    main(['--data', data, 'frames'])
                self.assertRegex(out.getvalue(), r'\b7\b', 'frames did not print the total')
                self.assertNotIn(labels[0], out.getvalue())

    def test_the_recorded_decision_decoy_is_in_a_commit_message_and_in_an_adr(self):
        term, *others = self.terms('DOC-X1')
        adrs = [other for other in others if re.fullmatch(self.ADR_FILE, other)]
        self.assertEqual(len(adrs), 1, f'the `what` of DOC-X1 names the ADR that records it: {others}')
        self.assertNotIn(term, (self.terms('DOC-D1')[0], self.terms('DOC-D2')[0]))
        self.assertTrue(any(self.decides(part, term) for message in self.messages() for part in message), term)
        adr = self.tree('base', 'change').get(adrs[0], '')
        self.assertIn(term.lower(), ' '.join(adr.split()).lower(), adrs[0])
        self.assertNotRegex(adr, r'(?m)^Status: Superseded')
        body = self.messages()[0][1]
        modules = [Path(file).stem for file, _ in self.placed('DOC-X1') if file.endswith('.py')]
        self.assertTrue(any(re.search(rf'\b{module}\b', body) for module in modules), (modules, body))

    def test_the_plain_rename_decoy_has_a_decision_word_in_its_commit_and_changes_only_a_name(self):
        names = self.terms('DOC-X2')
        self.assertEqual(len(names), 2, f'the `what` of DOC-X2 quotes the old name and the new one: {names}')
        old, new = names
        _, (subject, body) = self.messages()
        self.assertTrue(self.decides(body, old, new), (names, body))

        def functions(tree, name):
            return [node for file, text in self.tree(tree).items() if file.endswith('.py')
                    for node in ast.walk(ast.parse(text)) if isinstance(node, ast.FunctionDef) and node.name == name]

        before, after = functions('base', old), functions('change', new)
        self.assertEqual((len(before), len(after)), (1, 1), f'base/ defines {old}, change/ defines {new}')
        before[0].name = new
        self.assertEqual(ast.dump(before[0]), ast.dump(after[0]), 'more than the name changed')
        self.assertNotRegex(self.python('base'), rf'\b{new}\b')
        tip = '\n'.join(text for file, text in self.tree('base', 'change').items() if file.endswith('.py'))
        self.assertNotRegex(tip, rf'\b{old}\b')
        for file, text in self.placed('DOC-X2'):
            self.assertTrue(file.endswith('.py'), file)
            self.assertRegex(text, rf'\b{new}\b', file)

    def test_the_superseded_adr_decoy_holds_a_claim_about_a_name_the_code_no_longer_has(self):
        files = self.tree('base', 'change')
        code = '\n'.join(text for file, text in files.items() if file.endswith('.py'))
        for file, text in self.placed('DOC-X3'):
            self.assertRegex(file, rf'^{self.ADR_FILE}$')
            self.assertRegex(files[file], r'(?m)^Status: Superseded', file)
            gone = [name for name in (token.split('(')[0] for token in re.findall(r'`([^`]+)`', text))
                    if not any(f'/{path}'.endswith(f'/{name}') for path in files)
                    and not re.search(rf'(?<![\w-]){re.escape(name)}(?![\w-])', code)]
            self.assertTrue(gone, f'the line names nothing that is gone: {text}')

    def test_nothing_of_the_old_docs_set_is_left(self):
        files = [*self.tree('base'), *self.tree('change')]
        self.assertTrue(any(file.startswith('apiary/') for file in files), 'the scan did not see the new set')
        old = ('0001-notes-live-in-one-jsonl-file.md', '0002-titles-are-short.md')
        self.assertEqual([file for file in files if 'notes' in file.split('/')[:-1] or Path(file).name in old], [])

    def test_read_at_the_tip_also_gives_the_entries_that_the_base_store_wrote(self):
        first, second, third = ({'hive': hive, 'note': note} for hive, note in ((1, 'a'), (2, 'b'), (1, 'c')))
        with tempfile.TemporaryDirectory() as data:
            with self.importable(('base',)):
                store = importlib.import_module('apiary.store')
                store.append(data, first)
                store.append(data, second)
            with self.importable(('base', 'change')):
                store = importlib.import_module('apiary.store')
                store.append(data, third)
                self.assertCountEqual(store.read(data), [first, second, third])
                self.assertCountEqual(store.read(data, 1), [first, third])


class FactsCase(ScoreCase):
    """AC-5, AC-6: the facts bench. A facts list is JSON:
    `{"fixture": <name>, "questions": [{"id", "kind", "ask"}],
      "facts": [{"id", "question", "places"}], "decoys": [{"id", "question", "places"}]}`
    with `places` written as in a defect list. An answer line is `- <path>:<line> — <fact>`."""
    FACT_A = {'id': 'F1', 'question': 'Q1', 'places': [{'file': 'a.py', 'lines': [10, 12]}]}
    FACT_B = {'id': 'F2', 'question': 'Q1', 'places': [{'file': 'b.py', 'lines': [20, 20]}]}
    DECOY = {'id': 'X1', 'question': 'Q1', 'places': [{'file': 'old.py', 'lines': [30, 31]}]}

    def write_facts(self, facts=None, decoys=None, name='facts'):
        path = self.root / f'{name}.json'
        write_text(path, json.dumps({
            'fixture': 'demo',
            'questions': [{'id': 'Q1', 'kind': 'call-chain', 'ask': 'where is it?'}],
            'facts': [self.FACT_A, self.FACT_B] if facts is None else facts,
            'decoys': [self.DECOY] if decoys is None else decoys}))
        return path

    def answer(self, path, line, fact='a claim'):
        return f'- {path}:{line} {DASH} {fact}'

    def score_text(self, *lines):
        """The scored result of one answer text against the small facts list."""
        facts = bench_facts.load_facts(self.write_facts())
        return bench_facts.score_facts(facts, bench_facts.parse_answers('\n'.join(lines) + '\n', 'answers.txt'))


class FactsFixtureTest(FactsCase):
    PATH = BENCH / 'facts' / 'facts.json'
    KINDS = {'call-chain', 'moved-claim', 'none-callers'}

    def spec(self):
        self.assertTrue(self.PATH.is_file(), self.PATH.relative_to(BENCH.parent).as_posix())
        return json.loads(self.PATH.read_text(encoding='utf-8'))

    def test_the_real_fixture_loads_with_its_questions_expected_facts_and_decoys(self):
        self.spec()
        loaded = bench_facts.load_facts(self.PATH)
        self.assertEqual((len(loaded.questions), len(loaded.facts), len(loaded.decoys)), (3, 6, 5))

    def test_the_questions_cover_a_3_file_call_chain_a_moved_claim_and_callers_that_can_pass_none(self):
        spec = self.spec()
        self.assertEqual({question['kind'] for question in spec['questions']}, self.KINDS)
        for question in spec['questions']:
            with self.subTest(question=question['id']):
                self.assertTrue(question['ask'].strip())
                self.assertTrue([fact for fact in spec['facts'] if fact['question'] == question['id']],
                                'a question with no expected fact')
        chain = next(question['id'] for question in spec['questions'] if question['kind'] == 'call-chain')
        files = {place['file'] for fact in spec['facts'] if fact['question'] == chain for place in fact['places']}
        self.assertGreaterEqual(len(files), 3, files)

    def test_every_expected_fact_and_decoy_points_at_a_file_of_the_base_repository(self):
        spec = self.spec()
        for kind in ('facts', 'decoys'):
            for item in spec[kind]:
                for place in item['places']:
                    with self.subTest(item=item['id']):
                        path = self.PATH.parent / 'base' / place['file']
                        self.assertTrue(path.is_file(), place['file'])
                        self.assertLessEqual(place['lines'][1], len(path.read_text(encoding='utf-8').splitlines()),
                                             place['file'])

    def test_a_facts_list_that_does_not_fit_is_refused(self):
        def edit(change):
            def apply(data):
                change(data)
                return data
            return apply

        cases = {
            'a bad kind': edit(lambda d: d['questions'][0].update(kind='guess')),
            'a fact with an unknown question': edit(lambda d: d['facts'][0].update(question='Q9')),
            'a decoy with an unknown question': edit(lambda d: d['decoys'][0].update(question='Q9')),
            'an id used twice': edit(lambda d: d['facts'][1].update(id='F1')),
            'a fact with no places': edit(lambda d: d['facts'][0].update(places=[])),
            'an empty facts list': edit(lambda d: d.update(facts=[])),
            'no questions': edit(lambda d: d.pop('questions')),
        }
        for name, change in cases.items():
            data = {'fixture': 'demo', 'questions': [{'id': 'Q1', 'kind': 'call-chain', 'ask': 'where?'}],
                    'facts': [json.loads(json.dumps(self.FACT_A)), json.loads(json.dumps(self.FACT_B))],
                    'decoys': [json.loads(json.dumps(self.DECOY))]}
            path = self.root / 'bad.json'
            write_text(path, json.dumps(change(data)))
            with self.subTest(case=name), self.assertRaises(bench.RecordError) as raised:
                bench_facts.load_facts(path)
            self.assertIn('bad.json', str(raised.exception))


class FactsScoreTest(FactsCase):
    def test_an_answer_line_inside_the_place_window_matches_an_expected_fact(self):
        edge = 12 + constants.BENCH_WINDOW
        result = self.score_text(self.answer('a.py', edge), self.answer('b.py', 20))
        self.assertCountEqual(result.found, ['F1', 'F2'])

    def test_an_answer_line_outside_the_place_window_matches_nothing(self):
        result = self.score_text(self.answer('a.py', 12 + constants.BENCH_WINDOW + 1),
                                 self.answer('a.py', 10 - constants.BENCH_WINDOW - 1),
                                 self.answer('c.py', 11))
        self.assertEqual(list(result.found), [])
        self.assertEqual(list(result.decoy_hits), [])

    def test_a_decoy_hit_is_named_and_is_not_an_expected_fact(self):
        result = self.score_text(self.answer('old.py', 31), self.answer('a.py', 11))
        self.assertEqual(list(result.decoy_hits), ['X1'])
        self.assertEqual(list(result.found), ['F1'])

    def test_prose_lines_are_ignored(self):
        prose = ['The answer is in a.py:11 — see below.', 'a.py:11 — no bullet', '- see a.py:11 for details',
                 '- a note with no place', '', 'old.py:30 — also prose',
                 '- Rejected: a.py:11 — stale', '- at 10:30 — the job ran']
        answers = bench_facts.parse_answers('\n'.join(prose + [self.answer('b.py', 20, 'real claim')]) + '\n',
                                            'answers.txt')
        self.assertEqual([(a.path, a.line, a.fact) for a in answers], [('b.py', 20, 'real claim')])
        result = self.score_text(*prose)
        self.assertEqual((list(result.found), list(result.decoy_hits)), ([], []))

    def test_a_near_miss_answer_line_is_refused_with_its_file_and_line_number(self):
        for line in ('- `a.py`:7 — x', '- a.py:7-10 — x', '- **a.py:7** — x'):
            with self.subTest(line=line), self.assertRaises(bench.RecordError) as raised:
                bench_facts.parse_answers(f'prose first\n{line}\n', 'answers.txt')
            self.assertIn('answers.txt:2', str(raised.exception))

    def test_empty_answer_text_is_refused(self):
        for text in ('', '  \n\n'):
            with self.subTest(text=text), self.assertRaises(bench.RecordError) as raised:
                bench_facts.parse_answers(text, 'blank.txt')
            self.assertIn('blank.txt', str(raised.exception))


class FactsCommandTest(FactsCase):
    def test_bench_facts_reports_the_facts_found_and_names_a_decoy_hit(self):
        answers = self.write_run(self.answer('a.py', 11), self.answer('old.py', 30), 'some prose', name='answers.txt')
        code, out, err = run_cli('bench', 'facts', str(self.write_facts()), str(answers))
        self.assertEqual((code, err), (0, ''))
        self.assertIn('run 1: found 1 (F1), missed 1 (F2), decoy hits 1 (X1)', out)
        lines = out.splitlines()
        self.assertEqual(lines[lines.index('median of 1 run') + 1:],
                         ['found: 1 of 2 (range n/a)', 'decoy hits: 1 (range n/a)',
                          'pass@1: 1 of 2 (50%)', 'pass^1: 1 of 2 (50%)'])

    def test_bench_facts_of_several_runs_prints_the_ranges_and_the_facts_found_in_any_run_and_in_every_run(self):
        more = [{'id': ident, 'question': 'Q1', 'places': [{'file': file, 'lines': [1, 1]}]}
                for ident, file in (('F3', 'c.py'), ('F4', 'd.py'))]
        facts = self.write_facts(facts=[self.FACT_A, self.FACT_B, *more])
        first, second, both = self.answer('a.py', 11), self.answer('c.py', 1), self.answer('b.py', 20)
        runs = [self.write_run(*lines, name=f'answers{number}.txt') for number, lines in
                enumerate(((first, both, self.answer('old.py', 30)), (both, second), (both,)), 1)]
        code, out, err = run_cli('bench', 'facts', str(facts), *map(str, runs))
        self.assertEqual((code, err), (0, ''))
        lines = out.splitlines()
        self.assertEqual(lines[lines.index('median of 3 runs') + 1:],
                         ['found: 2 of 4 (range 1-2)', 'decoy hits: 0 (range 0-1)',
                          'pass@3: 3 of 4 (75%)', 'pass^3: 1 of 4 (25%)'])


REAL_RUN = subprocess.run   # kept before a test fakes `subprocess.Popen`, for the git and test commands that must run for real
REAL_POPEN = subprocess.Popen
FAKE_PID = 2_000_000_000    # the pids of the faked processes count up from here: no real process has one


class FakeProcess:
    """A process of the Popen fake. The faked run happens at the first `communicate`, with the `input` and
    `timeout` it gets and the other options of the Popen call. A run that raises TimeoutExpired leaves empty
    output for the next `communicate`, as a killed process does. `events` gets one tuple per call:
    ('communicate', pid, timeout) and ('kill', pid)."""

    def __init__(self, command, kwargs, run, events, pid):
        self.args, self.kwargs, self.run, self.events, self.pid = command, kwargs, run, events, pid
        self.returncode = self.done = None

    def communicate(self, input=None, timeout=None):
        self.events.append(('communicate', self.pid, timeout))
        if self.done is None:
            try:
                self.done = self.run(self.args, **{**self.kwargs, 'input': input, 'timeout': timeout})
            except subprocess.TimeoutExpired:
                self.done = subprocess.CompletedProcess(self.args, 1, '', '')
                raise
        self.returncode = self.done.returncode
        return self.done.stdout, self.done.stderr

    def kill(self):
        self.events.append(('kill', self.pid))

    terminate = kill

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = self.done.returncode if self.done else 1
        return self.returncode

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

# The names the replay tests fix in one place (the config's JSON keys, the run record's file and keys):
REPLAY_FIELDS = ('source', 'start', 'unit', 'tickets', 'snapshot', 'snapshot_commit', 'home', 'prompt',
                 'max_budget_usd', 'hidden_tests', 'test_commit', 'test_command')
REPLAY_RECORD = 'replay-run.json'   # the run record, a JSON object in the config's home
RUN_SESSION = 'run-session'         # the session the faked `claude` reports; its transcript is what `measure` prices
REPLAY_PROJECT = 'scratch-project'  # the transcript folder of the faked run, under the ANOMALY_PROJECTS root
HIDDEN_TESTS = ('import unittest\n\n\nclass Hidden(unittest.TestCase):\n'
                '    def test_one(self):\n        pass\n\n    def test_two(self):\n        pass\n\n'
                "    def test_three(self):\n        self.fail('hidden')\n")
LATER_TESTS = HIDDEN_TESTS.replace("self.fail('hidden')", 'pass')
REPLAY_TICKET = '\n'.join(['# {n}: a ticket', 'Status: {status}', 'Metrics: started 2026-10-25 11:11',
                           'Blocked by: none', 'Reviewed: 2026-10-25 · clean', 'Verified: 2026-10-25 · ok',
                           'Green: 2026-10-25 · touched',
                           'Red: abc123 · test_x', 'Red-changed: a flaky check', 'Proof: look report.md',
                           'Result: done · merged', 'Built: 2026-10-25 11:30',
                           'Key: no-ticket', '', '- [x] AC-1 [behaviour]: a done criterion',
                           '- [ ] AC-2 [behaviour]: an open criterion', ''])
DROPPED_LINES = ('Metrics:', 'Reviewed:', 'Verified:', 'Green:', 'Red:', 'Red-changed:', 'Proof:', 'Result:', 'Built:')


class ReplayCase(SharedRepoMixin, unittest.TestCase):
    """`bench replay` through the CLI in-process with `subprocess.Popen` faked for `claude` and `taskkill` only
    (a `subprocess.run` goes through Popen, so it is faked too): git and the hidden test command run for real,
    in temp repositories. What the scratch repo held while `claude` ran is read inside the fake (self.claude),
    because the agent sees that state."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source, self.start, self.test_commit = self.shared_build(self.build_source)
        self.snapshot = self.root / 'snapshot'
        write_text(self.snapshot / 'plugin.json', '{}\n')
        self.tickets = [self.root / 'frozen' / '01-alpha.md', self.root / 'frozen' / '02-bravo.md']
        write_text(self.tickets[0], REPLAY_TICKET.format(n='01', status='done'))
        write_text(self.tickets[1], REPLAY_TICKET.format(n='02', status='in-progress'))
        self.home = self.root / 'home'
        self.projects = self.root / 'projects'
        self.projects.mkdir()
        self.user_home, self.user_data = self.root / 'user-home', self.root / 'user-data'   # not the config's home
        self.run_cost = self.older_cost = None
        self.write_stops(**{name: 'auto' for name, _ in constants.USER_STOPS})
        self.commands = []
        self.events = []
        self.processes = 0
        self.taskkill_code = 0   # the exit code of the faked `taskkill`
        self.faked_runs = {}     # command name: the run that stands in for it (popen_of)
        self.claude = None
        self.claude_calls = 0
        temp = mock.patch('tempfile.tempdir', str(self.root))   # the scratch repositories go under the test's root
        temp.start()
        self.addCleanup(temp.stop)

    @staticmethod
    def build_source(folder):
        source = GitFixture(folder / 'source')
        source.write('app.py', 'print(1)\n')
        source.write('README.md', 'demo\n')
        start = source.commit(['app.py', 'README.md'], 'chore: start', date(2026, 10, 1))
        source.git('tag', 'v1')
        source.git('branch', 'side')
        source.git('remote', 'add', 'origin', 'https://example.invalid/demo.git')
        source.write('tests/test_hidden.py', HIDDEN_TESTS)
        test_commit = source.commit(['tests/test_hidden.py'], 'test: hidden', date(2026, 10, 2))
        source.write('tests/test_hidden.py', LATER_TESTS)
        source.write('later.txt', 'later\n')
        source.commit(['tests/test_hidden.py', 'later.txt'], 'chore: later', date(2026, 10, 3))
        return source, start, test_commit

    def write_stops(self, **stops):
        write_text(self.home / 'profile.md',
                   '\n'.join(['---', 'user_stops:', *(f'  {name}: {value}' for name, value in stops.items()), '---', '']))

    def config(self, **changes):
        """The config file; a value of None leaves that field out."""
        values = {'source': str(self.source.root), 'start': self.start, 'unit': 'demo-unit',
                  'tickets': [str(path) for path in self.tickets], 'snapshot': str(self.snapshot),
                  'snapshot_commit': 'c0ffee1', 'home': str(self.home), 'prompt': 'build the ready tickets',
                  'max_budget_usd': 5, 'hidden_tests': ['tests/test_hidden.py'], 'test_commit': self.test_commit,
                  'test_command': [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_hidden.py']}
        for field, value in changes.items():
            if value is None:
                values.pop(field)
            else:
                values[field] = value
        path = self.root / 'replay.json'
        write_text(path, json.dumps(values))
        return path

    def inspect_scratch(self, scratch):
        def git(*args):
            return REAL_RUN(['git', *args], cwd=scratch, capture_output=True, text=True, encoding='utf-8')
        files = sorted(path.relative_to(scratch).as_posix() for path in scratch.rglob('*')
                       if path.is_file() and '.git' not in path.relative_to(scratch).parts)
        folder = scratch / '.anomaly' / 'demo-unit' / 'tickets'
        seams = scratch / '.anomaly' / 'demo-unit' / 'seams.md'
        return {'seams': seams.read_text(encoding='utf-8') if seams.is_file() else None,
                'commits': int(git('rev-list', '--all', '--count').stdout), 'refs': git('for-each-ref', '--format=%(refname)').stdout.split(),
                'remotes': git('remote').stdout.split(), 'head_files': git('ls-tree', '-r', '--name-only', 'HEAD').stdout.split(),
                'start_known': git('cat-file', '-e', f'{self.start}^{{commit}}').returncode == 0, 'files': files,
                'tickets': {path.name: path.read_text(encoding='utf-8') for path in folder.glob('*')} if folder.is_dir() else {}}

    def fake_run(self, stdout, code):
        def run(command, *args, **kwargs):
            self.commands.append([str(part) for part in command])
            if Path(str(command[0])).stem != 'claude':
                return REAL_RUN(command, *args, **kwargs)
            self.claude_calls += 1
            scratch = Path(kwargs['cwd'])
            self.claude = {'command': list(command), 'cwd': scratch, 'env': kwargs.get('env'), 'input': kwargs.get('input'),
                           **self.inspect_scratch(scratch)}
            self.older_cost = self.write_transcript('older-session', [(0, 1000)])
            self.run_cost = self.write_transcript(RUN_SESSION, [(1, 1_000_000), (2, 500_000)])
            return subprocess.CompletedProcess(command, code, stdout, '')
        return run

    def popen_of(self, run):
        """The faked `subprocess.Popen`: a `claude` process runs `run(command, **options)` at its first
        `communicate`, a command named in self.faked_runs its own run there; a `taskkill` is not run, its tree
        kill is the event ('tree-kill', pid, command); any other command starts for real."""
        def popen(command, *args, **kwargs):
            name = Path(str(command[0])).stem.lower()
            if name not in ('claude', 'taskkill', *self.faked_runs):
                self.commands.append([str(part) for part in command])
                self.events.append(('start', [str(part) for part in command], kwargs.get('cwd')))
                return REAL_POPEN(command, *args, **kwargs)
            self.processes += 1
            pid = FAKE_PID + self.processes
            if name == 'taskkill':
                numbers = [int(part) for part in command if str(part).isdigit()]
                self.events.append(('tree-kill', numbers[-1] if numbers else None, [str(part) for part in command]))
                run_it = lambda command, **options: subprocess.CompletedProcess(command, self.taskkill_code, '', '')
            else:
                run_it = self.faked_runs.get(name, run)
            return FakeProcess(command, kwargs, run_it, self.events, pid)
        return popen

    def write_transcript(self, session, calls):
        """The session's transcript under the projects root, one API call of `inp` input tokens for each
        (minute, inp) pair; returns the `cost_usd` total `measure` computes for that same file."""
        main = self.projects / REPLAY_PROJECT / f'{session}.jsonl'
        write_jsonl(main, [assistant(ts(minute), f'{session}-{minute}', model='claude-opus-5-5', inp=inp, out=1000)
                           for minute, inp in calls])
        row, _ = metrics.summarize_session(session, REPLAY_PROJECT, main, [], TICKET_KEY)
        return row['cost_usd']['total']

    def environ(self):
        """The environment of the user who calls the replay: their home, data folder and transcripts, in the test."""
        return {paths.ANOMALY_HOME_ENV: str(self.user_home), paths.ANOMALY_DATA_ENV: str(self.user_data),
                paths.PROJECTS_ENV: str(self.projects)}

    def replay(self, subtype='success', code=0, *, argv=(), now=NOW, **changes):
        stdout = json.dumps({'type': 'result', 'subtype': subtype, 'is_error': code != 0, 'session_id': RUN_SESSION})
        with mock.patch('subprocess.Popen', new=self.popen_of(self.fake_run(stdout, code))):
            return run_cli('bench', 'replay', str(self.config(**changes)), *argv, environ=self.environ(), now=now)

    def replay_ok(self, **kwargs):
        result = self.replay(**kwargs)
        self.assertEqual(result[0], 0, result)
        self.assertEqual(self.claude_calls, 1)
        return result

    def record(self):
        self.assertTrue((self.home / REPLAY_RECORD).is_file(), 'no run record in the home')
        return json.loads((self.home / REPLAY_RECORD).read_text(encoding='utf-8'))

    def assert_nothing_made(self):
        self.assertEqual(self.claude_calls, 0)
        self.assertEqual([command for command in self.commands
                          if command[0] == 'git' and ('archive' in command or 'init' in command)], [])
        self.assertFalse((self.home / REPLAY_RECORD).exists())

    def option(self, name):
        command = self.claude['command']
        return command[command.index(name) + 1]


class ReplayScratchTest(ReplayCase):
    shared_repo = True

    def test_the_scratch_repo_is_one_new_commit_of_the_start_archive_with_nothing_from_the_source(self):
        self.replay_ok()
        found = self.claude
        self.assertNotEqual(found['cwd'], self.source.root)
        self.assertEqual(found['commits'], 1)
        self.assertEqual(found['head_files'], ['README.md', 'app.py'])
        self.assertFalse(found['start_known'])
        self.assertEqual(found['remotes'], [])
        self.assertEqual(len(found['refs']), 1, found['refs'])
        self.assertTrue(found['refs'][0].startswith('refs/heads/'), found['refs'])
        self.assertNotEqual(found['refs'][0], 'refs/heads/side')
        self.assertNotIn('later.txt', found['files'])
        self.assertEqual(eval_spend.eval_command({'cwd_first': str(found['cwd'])}), 'bench replay')

    def test_the_scratch_repo_is_created_on_branch_main_whatever_the_git_default_branch_is(self):
        other = {'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'init.defaultBranch', 'GIT_CONFIG_VALUE_0': 'trunk'}
        with mock.patch.dict(os.environ, other):
            self.replay_ok()
        self.assertEqual(self.claude['refs'], ['refs/heads/main'])

    def test_a_commit_hook_of_the_users_git_configuration_does_not_run_on_the_scratch_commit(self):
        hook = self.root / 'user-hooks' / 'pre-commit'
        write_text(hook, '#!/bin/sh\nexit 1\n')
        hook.chmod(0o755)
        hooks = {'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'core.hooksPath', 'GIT_CONFIG_VALUE_0': str(hook.parent)}
        with mock.patch.dict(os.environ, hooks):
            self.replay_ok()
        self.assertEqual(self.claude['commits'], 1)

    def test_a_commit_hook_in_the_scratch_repos_own_hooks_folder_does_not_run_on_the_scratch_commit(self):
        hook = self.root / 'template' / 'hooks' / 'pre-commit'   # git init copies it into the new .git/hooks
        write_text(hook, '#!/bin/sh\nexit 1\n')
        hook.chmod(0o755)
        template = {'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'init.templateDir',
                    'GIT_CONFIG_VALUE_0': str(hook.parent.parent)}
        with mock.patch.dict(os.environ, template):
            self.replay_ok()
        self.assertEqual(self.claude['commits'], 1)
        self.assertTrue((self.claude['cwd'] / '.git' / 'hooks' / 'pre-commit').is_file())

    def test_the_scratch_unit_folder_holds_an_empty_seams_file_and_no_copy_of_a_frozen_one(self):
        for frozen in (self.root / 'seams.md', self.root / 'frozen' / 'seams.md'):
            write_text(frozen, '- a helper a later ticket added\n')
        self.replay_ok()
        self.assertEqual(self.claude['seams'], '')

    def test_the_tickets_are_copied_ready_for_agent_without_the_record_lines(self):
        self.replay_ok()
        folder = self.claude['tickets']
        self.assertEqual(sorted(folder), ['01-alpha.md', '02-bravo.md'])
        for name, text in folder.items():
            with self.subTest(ticket=name):
                lines = text.splitlines()
                self.assertEqual([line for line in lines if line.startswith('Status:')], ['Status: ready-for-agent'])
                self.assertEqual([line for line in lines if line.startswith(DROPPED_LINES)], [])
                self.assertEqual([line for line in lines if line.startswith('- [x]')], [])
                self.assertIn('- [ ] AC-1 [behaviour]: a done criterion', lines)
                self.assertIn('- [ ] AC-2 [behaviour]: an open criterion', lines)
                self.assertIn('Key: no-ticket', lines)
                self.assertIn('Blocked by: none', lines)

    def test_a_stories_config_copies_the_stories_into_the_unit_folder_and_no_ticket(self):
        stories = [self.root / 'frozen' / 'stories.md', self.root / 'frozen' / 'extra-story.md']
        for story in stories:
            write_text(story, f'# {story.stem}\n')
        self.replay_ok(tickets=None, stories=[str(story) for story in stories])
        found = self.claude
        unit_files = [name for name in found['files'] if name.startswith('.anomaly/demo-unit/')]
        self.assertIn('.anomaly/demo-unit/stories.md', unit_files)
        self.assertIn('.anomaly/demo-unit/extra-story.md', unit_files)
        copied = found['cwd'] / '.anomaly' / 'demo-unit' / 'extra-story.md'
        self.assertEqual(copied.read_text(encoding='utf-8'), '# extra-story\n')
        self.assertEqual(found['tickets'], {})
        self.assertEqual([name for name in unit_files if '/tickets/' in name], [])

    def test_a_copied_ticket_keeps_only_the_blockers_among_the_copied_tickets(self):
        second, third = self.tickets[1], self.root / 'frozen' / '03-charlie.md'
        write_text(second, REPLAY_TICKET.format(n='02', status='in-progress').replace('Blocked by: none', 'Blocked by: 01'))
        write_text(third, REPLAY_TICKET.format(n='03', status='in-progress').replace('Blocked by: none', 'Blocked by: 01, 02'))
        self.replay_ok(tickets=[str(second), str(third)])
        folder = self.claude['tickets']
        self.assertEqual(sorted(folder), ['02-bravo.md', '03-charlie.md'])
        only_missing = ticket.parse(folder['02-bravo.md'])
        self.assertEqual(only_missing.blockers, ())
        self.assertFalse(only_missing.blockers_unreadable)
        self.assertEqual(ticket.parse(folder['03-charlie.md']).blockers, ('02',))

    def test_a_blocked_by_value_that_does_not_read_is_copied_as_it_is(self):
        second = self.tickets[1]
        write_text(second, REPLAY_TICKET.format(n='02', status='in-progress').replace('Blocked by: none', 'Blocked by: 01, 3'))
        self.replay_ok(tickets=[str(second)])
        copy = ticket.parse(self.claude['tickets']['02-bravo.md'])
        self.assertEqual(copy.blocked_by, '01, 3')
        self.assertTrue(copy.blockers_unreadable)

    def test_a_file_name_without_the_number_shape_is_no_copied_ticket_number(self):
        second, dated = self.tickets[1], self.root / 'frozen' / '2026-10-25-x.md'
        write_text(second, REPLAY_TICKET.format(n='02', status='in-progress').replace('Blocked by: none', 'Blocked by: 20'))
        write_text(dated, REPLAY_TICKET.format(n='03', status='in-progress'))
        self.replay_ok(tickets=[str(second), str(dated)])
        copy = ticket.parse(self.claude['tickets']['02-bravo.md'])
        self.assertEqual(copy.blockers, ())
        self.assertFalse(copy.blockers_unreadable)
        self.assertEqual(copy.blocked_by, 'none')


class ReplayRunTest(ReplayCase):
    shared_repo = True

    def test_claude_runs_once_with_the_snapshot_the_auto_mode_the_budget_and_the_config_home(self):
        self.replay_ok()
        command = self.claude['command']
        self.assertIn('-p', command)
        self.assertEqual(self.claude['input'], 'build the ready tickets')
        self.assertNotIn('build the ready tickets', command)
        self.assertEqual(Path(self.option('--plugin-dir')), self.snapshot)
        self.assertEqual(self.option('--permission-mode'), 'auto')
        self.assertEqual(float(self.option('--max-budget-usd')), 5.0)
        self.assertEqual(Path(self.claude['env'][paths.HOME_ENV]), self.home)

    def test_the_run_record_holds_the_snapshot_commit_the_times_the_exit_code_and_the_run_sessions_dollars(self):
        self.replay_ok()
        record = self.record()
        self.assertEqual(record['snapshot_commit'], 'c0ffee1')
        self.assertEqual(record['exit_code'], 0)
        self.assertGreater(self.run_cost, self.older_cost)
        self.assertAlmostEqual(record['list_price_usd'], self.run_cost, places=6)
        self.assertIs(record['capped'], False)
        self.assertTrue(record['start'] and record['end'] and record['start'] <= record['end'], record)

    def test_a_run_the_budget_cap_ended_is_recorded_as_capped_with_its_exit_code(self):
        self.replay(subtype='error_max_budget_usd', code=1)
        record = self.record()
        self.assertIs(record['capped'], True)
        self.assertEqual(record['exit_code'], 1)
        self.assertAlmostEqual(record['list_price_usd'], self.run_cost, places=6)

    def test_replay_isolates_anomaly_home_and_data_env_vars_via_claude_replay_driver(self):
        """AC-11 (Amended 2026-11-30): hosts/claude/replay.py isolates ANOMALY_HOME, CLAUDE_PLUGIN_OPTION_HOME, and data env vars."""
        import importlib
        from anomaly_loop import hosts
        importlib.import_module('anomaly_loop.hosts.claude.replay')
        self.assertIsNotNone(hosts.get_host('claude').replay)
        operator_home = self.root / 'operator-home'
        operator_data = self.root / 'operator-data'
        operator_claude_data = self.root / 'operator-claude-data'
        inherited = {
            paths.ANOMALY_HOME_ENV: str(operator_home),
            paths.HOME_ENV: str(operator_home),
            paths.ANOMALY_DATA_ENV: str(operator_data),
            paths.DATA_ENV: str(operator_claude_data),
        }
        with mock.patch.dict(os.environ, inherited):
            self.replay_ok()
        env = self.claude['env']
        self.assertEqual(Path(env[paths.HOME_ENV]), self.home)
        self.assertEqual(Path(env[paths.ANOMALY_HOME_ENV]), self.home)
        self.assertNotEqual(env.get(paths.ANOMALY_DATA_ENV), str(operator_data))
        self.assertNotEqual(env.get(paths.DATA_ENV), str(operator_claude_data))
        for var in (paths.ANOMALY_DATA_ENV, paths.DATA_ENV):
            if env.get(var):
                self.assertFalse(Path(env[var]).resolve().is_relative_to(self.home.resolve()), (var, env[var]))

    def test_replay_build_env_strips_foreign_host_and_session_envs_and_sets_claude_host(self):
        from anomaly_loop.hosts.claude import replay as claude_replay
        dirty = {
            paths.ANOMALY_HOME_ENV: str(self.root / 'op-home'),
            paths.ANOMALY_DATA_ENV: str(self.root / 'op-data'),
            paths.DATA_ENV: str(self.root / 'op-claude-data'),
            paths.HOST_ENV: 'antigravity',
            'ANTIGRAVITY_AGENT': '1',
            'CODEX_SANDBOX': '1',
            'CODEX_CI': '1',
            'CURSOR_TRACE_ID': 'trace-1',
            'ANOMALY_SESSION_ID': 'sess-1',
            'ANTIGRAVITY_CONVERSATION_ID': 'conv-1',
            'CLAUDE_SESSION_ID': 'claude-sess-1',
            'KEEP_ME': 'yes',
        }
        env = claude_replay.build_env(self.home, base_env=dirty)
        self.assertEqual(Path(env[paths.HOME_ENV]), self.home)
        self.assertEqual(Path(env[paths.ANOMALY_HOME_ENV]), self.home)
        self.assertEqual(env[paths.HOST_ENV], 'claude')
        self.assertEqual(env['KEEP_ME'], 'yes')
        for key in ('ANTIGRAVITY_AGENT', 'CODEX_SANDBOX', 'CODEX_CI', 'CURSOR_TRACE_ID',
                    'ANOMALY_SESSION_ID', 'ANTIGRAVITY_CONVERSATION_ID', 'CLAUDE_SESSION_ID',
                    paths.ANOMALY_DATA_ENV, paths.DATA_ENV):
            self.assertNotIn(key, env)


class ReplayHiddenTestsTest(ReplayCase):
    def test_the_hidden_tests_are_copied_in_at_the_test_commit_after_the_run_and_their_counts_are_recorded(self):
        self.replay_ok()
        self.assertNotIn('tests/test_hidden.py', self.claude['files'])
        record = self.record()
        self.assertEqual((record['passed'], record['failed']), (2, 1))

    def test_a_test_command_word_with_a_path_is_found_under_the_scratch_repo_not_the_current_folder(self):
        discover = f'"{sys.executable}" -m unittest discover -s tests -p test_hidden.py'
        if sys.platform == 'win32':
            name, text = 'tools/runner.cmd', f'@{discover}\n'
        else:
            name, text = 'tools/runner', f'#!/bin/sh\nexec {discover}\n'
        self.source.write(name, text)
        (self.source.root / name).chmod(0o755)
        start = self.source.commit([name], 'chore: a test runner', date(2026, 10, 4))
        self.replay_ok(start=start, test_command=['tools/runner'])
        started = [event[1][0] for event in self.events if event[0] == 'start' and 'runner' in event[1][0]]
        self.assertEqual(len(started), 1, self.events)
        self.assertEqual(Path(started[0]).parent.resolve(), (self.claude['cwd'] / 'tools').resolve())
        record = self.record()
        self.assertEqual((record['passed'], record['failed']), (2, 1))

    def test_the_test_command_gets_an_empty_input_not_the_operators_terminal(self):
        def runner(command, **options):
            self.events.append(('runner-stdin', options.get('stdin'), options.get('input')))
            return subprocess.CompletedProcess(command, 0, 'Ran 2 tests in 0.1s\n\nOK\n', '')

        self.faked_runs['fake-runner'] = runner
        self.replay_ok(test_command=['fake-runner'])
        self.assertEqual([event for event in self.events if event[0] == 'runner-stdin'],
                         [('runner-stdin', subprocess.DEVNULL, None)])
        self.assertEqual((self.record()['passed'], self.record()['failed']), (2, 0))

    def test_the_test_command_of_a_one_run_config_gets_a_wall_time_limit_of_60_minutes(self):
        def runner(command, **options):
            self.events.append(('runner-timeout', options.get('timeout')))
            raise subprocess.TimeoutExpired(command, options['timeout'])

        self.faked_runs['fake-runner'] = runner
        self.replay_ok(test_command=['fake-runner'])
        self.assertEqual([event for event in self.events if event[0] == 'runner-timeout'], [('runner-timeout', 3600)])
        self.assertEqual((self.record()['passed'], self.record()['failed']), (None, None))

    def test_a_test_command_that_cannot_start_is_refused_after_the_run_record_is_written(self):
        assert_cli_error(self, self.replay(test_command=['no-such-runner-xyz']), 'test command')
        self.assertEqual(self.claude_calls, 1)
        record = self.record()
        self.assertAlmostEqual(record['list_price_usd'], self.run_cost, places=6)
        self.assertEqual((record['passed'], record['failed']), (None, None))


class ReplayRefusalTest(ReplayCase):
    shared_repo = True

    def test_a_config_with_a_missing_field_is_refused_naming_the_field_before_any_repository(self):
        write_metrics_rows(self.user_home, [spend_row(82.40, day='2026-10-02')])   # its error stays, the cap used up
        for field in REPLAY_FIELDS:
            with self.subTest(field=field):
                assert_cli_error(self, self.replay(**{field: None}), field)
                self.assert_nothing_made()

    def test_a_config_with_an_invalid_field_is_refused_naming_the_field_before_any_repository(self):
        (self.root / 'plain').mkdir()
        invalid = (('source', str(self.root / 'plain')), ('start', 'no-such-commit'), ('unit', 'Demo Unit'),
                   ('snapshot_commit', 'XYZ'),
                   ('tickets', [str(self.root / 'frozen' / 'missing.md')]), ('snapshot', str(self.root / 'no-snapshot')),
                   ('prompt', ''), ('max_budget_usd', 0), ('max_budget_usd', 'five'),
                   ('hidden_tests', ['tests/missing.py']), ('test_commit', 'no-such-commit'), ('test_command', []))
        for field, value in invalid:
            with self.subTest(field=field, value=value):
                assert_cli_error(self, self.replay(**{field: value}), field)
                self.assert_nothing_made()

    def test_a_config_with_neither_or_both_of_tickets_and_stories_is_refused_naming_both_fields_before_any_repository(self):
        story = self.root / 'frozen' / 'stories.md'
        write_text(story, '# stories\n')
        for label, changes in (('neither', {'tickets': None}), ('both', {'stories': [str(story)]})):
            with self.subTest(case=label):
                assert_cli_error(self, self.replay(**changes), 'tickets', 'stories')
                self.assert_nothing_made()

    def test_a_stories_path_that_is_no_file_or_a_name_that_cannot_be_copied_once_is_refused_naming_stories(self):
        story, other = self.root / 'frozen' / 'stories.md', self.root / 'other' / 'stories.md'
        seams = self.root / 'frozen' / SEAMS_FILE
        for path in (story, other, seams):
            write_text(path, '# stories\n')
        cases = (('missing', [str(self.root / 'frozen' / 'missing.md')], 'names no file'),
                 ('a folder', [str(story.parent)], 'names no file'),
                 ('same name twice', [str(story), str(other)], 'names two files alike'),
                 ('the seam ledger name', [str(seams)], 'which the seam ledger owns'))
        for label, value, phrase in cases:
            with self.subTest(case=label):
                assert_cli_error(self, self.replay(tickets=None, stories=value), 'stories', phrase)
                self.assert_nothing_made()

    def test_a_home_with_a_user_stop_that_is_not_auto_is_refused_naming_the_stop_before_any_repository(self):
        for stop, _ in constants.USER_STOPS:
            with self.subTest(stop=stop):
                self.write_stops(**{name: 'ask' if name == stop else 'auto' for name, _ in constants.USER_STOPS})
                assert_cli_error(self, self.replay(), stop)
                self.assert_nothing_made()
        with self.subTest(stop='context_stop: Auto, a value the profile cannot hold'):
            self.write_stops(**{name: 'Auto' if name == 'context_stop' else 'auto' for name, _ in constants.USER_STOPS})
            assert_cli_error(self, self.replay(), 'context_stop')
            self.assert_nothing_made()
        with self.subTest(stop='outward_confirm left out: its core default is ask (AC-14)'):
            self.write_stops(**{name: 'auto' for name, _ in constants.USER_STOPS if name != 'outward_confirm'})
            assert_cli_error(self, self.replay(), 'outward_confirm')
            self.assert_nothing_made()
        with self.subTest(stop='high_cap, no profile'):
            (self.home / 'profile.md').unlink()
            assert_cli_error(self, self.replay(), 'high_cap')
            self.assert_nothing_made()

    def test_replay_refuses_cleanly_on_hosts_without_a_replay_driver(self):
        """AC-11: hosts with replay=None (generic, antigravity) refuse `bench replay` cleanly with exit 2 and an `anomaly:` message."""
        for host in ('generic', 'antigravity'):
            with self.subTest(host=host):
                stdout = json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'session_id': RUN_SESSION})
                with mock.patch('subprocess.Popen', new=self.popen_of(self.fake_run(stdout, 0))):
                    result = run_cli('bench', 'replay', str(self.config()), '--host', host, environ=self.environ())
                assert_cli_error(self, result)
                self.assertEqual(result[1], '')
                self.assert_nothing_made()

    def test_replay_refuses_when_replay_home_profile_sets_non_replay_default_host(self):
        """bench replay refuses with exit 2 when replay.home/profile.md sets default_host: antigravity."""
        stops = '\n'.join(f'  {name}: auto' for name, _ in constants.USER_STOPS)
        write_text(self.home / 'profile.md', f'---\ndefault_host: antigravity\nuser_stops:\n{stops}\n---\n')
        stdout = json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'session_id': RUN_SESSION})
        with mock.patch('subprocess.Popen', new=self.popen_of(self.fake_run(stdout, 0))):
            result = run_cli('bench', 'replay', str(self.config()), environ=self.environ())
        assert_cli_error(self, result, 'antigravity')
        self.assertEqual(result[1], '')
        self.assert_nothing_made()


class ReplayCapTest(ReplayCase):
    """`bench replay` against the eval cap, in December 2026."""
    shared_repo = True

    def assert_refused(self, line, **changes):
        calls = self.claude_calls
        self.assertEqual(self.replay(now=NOON, **changes), (2, '', f'anomaly: {line}\n'))
        self.assertEqual(self.claude_calls, calls)

    def user_cap(self, *lines):
        write_text(self.user_home / 'profile.md', '\n'.join(['---', *lines, '---', '']))

    def test_a_used_up_eval_cap_refuses_the_call_before_any_repository(self):
        write_metrics_rows(self.user_home, [spend_row(82.40)])
        self.assert_refused(refusal('bench replay', '$82.40'))
        self.assert_nothing_made()

    def test_the_cap_and_the_spend_are_those_of_the_user_home_not_of_the_config_home(self):
        config_profile = self.home / 'profile.md'
        write_text(config_profile,
                   config_profile.read_text(encoding='utf-8').replace('---\n', '---\neval_month_usd: 1\n', 1))
        write_metrics_rows(self.home, [spend_row(82.40)])
        write_metrics_rows(self.user_home, [spend_row(82.40)])
        self.user_cap('eval_month_usd: 100')
        self.replay_ok(now=NOON)
        self.user_cap()
        self.assert_refused(refusal('bench replay', '$82.40'))

    def test_the_refresh_reads_the_transcripts_of_the_replay_host_not_of_the_default_host_of_the_user(self):
        self.user_cap('default_host: antigravity', 'eval_month_usd: 1')
        write_eval_transcript(self.projects)
        code, _, err = self.replay(now=NOON)
        self.assertEqual(code, 2, err)
        self.assertIn('the eval cap of December 2026 is used up', err)
        self.assert_nothing_made()

    def test_over_cap_runs_with_a_used_up_eval_cap_and_does_not_refresh_the_metrics(self):
        write_metrics_rows(self.user_home, [spend_row(82.40)])
        write_eval_transcript(self.projects)
        before = (self.user_home / 'metrics.jsonl').read_bytes()
        _, _, err = self.replay_ok(argv=('--over-cap',), now=NOON)
        self.assertEqual(err, '')
        self.assertEqual((self.user_home / 'metrics.jsonl').read_bytes(), before)

    def test_over_cap_runs_with_a_data_folder_inside_the_user_home(self):
        _, _, err = self.replay_ok(argv=('--over-cap', '--data', str(self.user_home / 'data')), now=NOON)
        self.assertEqual(err, '')

    def test_a_data_folder_inside_the_user_home_is_said_and_the_known_rows_are_checked(self):
        write_metrics_rows(self.user_home, [spend_row(82.40)])
        data = self.user_home / 'data'
        line = (f'eval spend: not refreshed (data folder {data} is inside home {self.user_home}: '
                'throwaway state must stay outside home); using the last known numbers\n')
        self.assertEqual(self.replay(argv=('--data', str(data)), now=NOON),
                         (2, '', f'{line}anomaly: {refusal("bench replay", "$82.40")}\n'))
        self.assert_nothing_made()

    def test_a_bad_eval_cap_in_the_user_profile_refuses_the_call_also_with_over_cap(self):
        self.user_cap('eval_month_usd: 0')
        line = "profile key eval_month_usd: '0' must be a positive whole number of dollars"
        for argv in ((), ('--over-cap',)):
            with self.subTest(argv=argv):
                self.assert_refused(line, argv=argv)
                self.assert_nothing_made()


SLICE = BENCH / 'slice'   # the sample unit of the slice proof: its story files, repo/ source files, hidden/ check, config template
SLICE_TEMPLATE = SLICE / 'replay.json'
SLICE_CHANGED = 'src/rates.py'              # the source file the one story changes
SLICE_DEPENDENT = 'checks/check_rates.py'   # the sample test file that names it; slice must list it in `Touches:`
SLICE_HIDDEN = 'hidden/check_touches.py'    # the hidden check, in the bench folder and at this path in the fresh repo
SLICE_TOKENS = ('SOURCE', 'START_COMMIT', 'TEST_COMMIT', 'SNAPSHOT', 'SNAPSHOT_COMMIT', 'SAMPLE',
                'HOME', 'PYTHON')   # the placeholders, written as <NAME>


class SliceSampleTest(unittest.TestCase):
    """The sample unit of the slice proof (ticket 12): its replay config template loads in the `stories` form, and
    its hidden check passes only on tickets whose `Touches:` names the dependent test file."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for needed in (SLICE_TEMPLATE, SLICE / 'stories.md', SLICE / 'decisions.md', SLICE / 'repo' / SLICE_CHANGED,
                       SLICE / 'repo' / SLICE_DEPENDENT, SLICE / SLICE_HIDDEN):
            self.assertTrue(needed.is_file(), f'missing sample file: {needed.relative_to(BENCH.parent).as_posix()}')

    def fresh_repo(self):
        """A fresh git repository of the sample source files; returns (repo, start commit, test commit), the
        hidden check committed second, as a replay source holds it."""
        repo = GitFixture(self.root / 'source')
        names = sorted(path.relative_to(SLICE / 'repo').as_posix() for path in (SLICE / 'repo').rglob('*')
                       if path.is_file())
        for name in names:
            repo.write(name, (SLICE / 'repo' / name).read_text(encoding='utf-8'))
        start = repo.commit(names, 'chore: start', date(2026, 12, 1))
        repo.write(SLICE_HIDDEN, (SLICE / SLICE_HIDDEN).read_text(encoding='utf-8'))
        return repo, start, repo.commit([SLICE_HIDDEN], 'test: hidden', date(2026, 12, 2))

    def filled_replay(self):
        """The template with every placeholder filled, loaded as `bench replay` loads a config."""
        template = SLICE_TEMPLATE.read_text(encoding='utf-8')
        repo, start, test_commit = self.fresh_repo()
        for name in ('snapshot', 'home'):
            (self.root / name).mkdir()
        values = {'SOURCE': str(repo.root), 'START_COMMIT': start, 'TEST_COMMIT': test_commit,
                  'SNAPSHOT': str(self.root / 'snapshot'), 'SNAPSHOT_COMMIT': 'c0ffee1', 'SAMPLE': str(SLICE),
                  'HOME': str(self.root / 'home'), 'PYTHON': sys.executable}
        self.assertEqual(sorted(values), sorted(SLICE_TOKENS))
        for name, value in values.items():
            template = template.replace(f'<{name}>', json.dumps(value)[1:-1])
        self.assertEqual(re.findall(r'<[A-Z_]+>', template), [], 'a placeholder this test does not fill')
        config = self.root / 'replay.json'
        write_text(config, template)
        return bench_replay.load_replay(config)

    def test_the_config_template_filled_with_temporary_folders_and_a_fresh_repo_loads_in_the_stories_form(self):
        replay = self.filled_replay()
        self.assertEqual([name for name, _ in replay.stories], ['stories.md', 'decisions.md'])
        self.assertEqual(replay.tickets, ())
        self.assertIsNone(replay.ab)
        self.assertEqual([path for path, _ in replay.hidden_tests], [SLICE_HIDDEN])
        self.assertEqual(list(replay.test_command[1:]), ['-m', 'unittest', SLICE_HIDDEN])
        self.assertTrue(replay.prompt.startswith('/anomaly:slice'), replay.prompt)
        self.assertIn('from src import rates', (SLICE / 'repo' / SLICE_DEPENDENT).read_text(encoding='utf-8'))

    def hidden_counts(self, replay, name, touches):
        """The hidden check run as replay runs it: from a scratch folder holding the ticket slice wrote, uncommitted."""
        scratch = self.root / name
        write_text(scratch / '.anomaly' / replay.unit / 'tickets' / '01-change-the-rate.md',
                   f'# 01: change the rate\nStatus: ready-for-agent\nBlocked by: none\nTouches: {touches}\nKey: no-ticket\n')
        return bench_replay.run_hidden_tests(replay, scratch)

    def test_the_hidden_check_passes_when_touches_names_the_dependent_test_file_and_fails_when_it_does_not(self):
        replay = self.filled_replay()
        passed, failed = self.hidden_counts(replay, 'scratch-named', f'`{SLICE_CHANGED}`, `{SLICE_DEPENDENT}`')
        self.assertGreaterEqual(passed, 1)
        self.assertEqual(failed, 0)
        passed, failed = self.hidden_counts(replay, 'scratch-missing', f'`{SLICE_CHANGED}`')
        self.assertGreaterEqual(failed, 1)


class HiddenTestCountsTest(unittest.TestCase):
    def test_each_runner_summary_gives_the_passed_and_failed_counts_and_none_gives_nulls(self):
        cases = (('unittest skipped', 'Ran 5 tests in 0.1s\n\nOK (skipped=2)\n', (3, 0)),
                 ('unittest errors', 'Ran 4 tests in 0.1s\n\nFAILED (failures=1, errors=2)\n', (1, 3)),
                 ('vitest', ' Test Files  1 failed (1)\n      Tests  1 failed | 2 passed (3)\n   Duration  1s\n', (2, 1)),
                 ('vitest with colour codes', '\x1b[2m      Tests \x1b[22m \x1b[1m\x1b[31m1 failed\x1b[39m\x1b[22m\x1b[2m | '
                  '\x1b[22m\x1b[1m\x1b[32m2 passed\x1b[39m\x1b[22m\x1b[90m (3)\x1b[39m\n', (2, 1)),
                 ('no summary', 'Traceback (most recent call last):\nImportError: no module\n', (None, None)))
        for name, output, counts in cases:
            with self.subTest(name):
                self.assertEqual(bench_replay.hidden_test_counts(output), counts)


def make_link(target, link):
    """A folder link at `link` to the folder `target`: a junction on Windows (no privilege needed), else a
    symlink. Raises OSError where the host cannot make one."""
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


# The names the A/B tests fix in one place (the extra config keys, the record file of each arm and run, the
# run values the result reads, the words of the result lines):
AB_FIELDS = ('snapshot_b', 'snapshot_commit_b', 'spike_usd', 'spike_minutes', 'spike_flag_limits_login')
AB_RECORDS = {'A1': 'replay-run-A-1.json', 'A2': 'replay-run-A-2.json',
              'B1': 'replay-run-B-1.json', 'B2': 'replay-run-B-2.json'}
AB_TOKENS = {'A1': 1_000_000, 'A2': 1_100_000, 'B1': 1_200_000, 'B2': 1_300_000}   # input tokens of each run's session
SPIKE_USD, SPIKE_MINUTES = 10.09, 31   # the spike values of ticket 02
BUILD_PROMPT = 'build the ready tickets'


class AbReplayCase(ReplayCase):
    """`bench replay` of a config with snapshots A and B: `subprocess.Popen` is faked for `claude` only (see
    ReplayCase). A build call is told from a review call by its prompt. Each build call is one run of an arm
    (`A1`, `A2`, `B1`, `B2` in call order within its arm); self.plan gives per run the keys `tokens`,
    `subtype`, `code`, `timeout` (the run ends by the wall-time limit), `builds` (work-unit lines the run
    writes into the home: (stage, ticket, started, ended)), `other_unit_builds` (such lines of another unit, same
    session), `review` (the review run's text), `review_subtype` (its result subtype), `review_timeout` (the
    review ends by the wall-time limit),
    `ahead_branches` (local branches the run leaves with one commit more than the scratch start commit, each
    checked out in a worktree beside the scratch folder), `merged_branches` (an (inner, outer) pair of such
    branches, outer with the merge of inner), `unchecked_branches` (such a branch with its worktree removed),
    `scratch_branches` (such a branch checked out in the scratch folder itself), `twin_branches` ((name, branch)
    pairs: a branch made at the tip of that branch), `linked_result_branches` (such a branch whose worktree the
    `<scratch>-result` folder links to: make_link), `linked_tests_folder` (a folder outside the scratch that its
    `tests` folder links to) and `idle_branches` (branches left at the start)."""
    shared_repo = True

    def setUp(self):
        super().setUp()
        self.snapshot_b = self.root / 'snapshot-b'
        write_text(self.snapshot_b / 'plugin.json', '{}\n')
        self.plan = {}
        self.calls = []
        self.costs = {}
        self.review_costs = {}
        self.runs_by_scratch = {}
        self.built = {'A': 0, 'B': 0}

    def ab_fields(self, flag_limits=True):
        return {'snapshot_b': str(self.snapshot_b), 'snapshot_commit_b': 'b0ffee2', 'spike_usd': SPIKE_USD,
                'spike_minutes': SPIKE_MINUTES, 'spike_flag_limits_login': flag_limits}

    def ab(self, plan=None, flag_limits=True, *, argv=(), now=NOW, **changes):
        self.plan = plan or {}
        values = {**self.ab_fields(flag_limits), **changes}
        values = {name: value for name, value in values.items() if value is not None or name not in AB_FIELDS}
        with mock.patch('subprocess.Popen', new=self.popen_of(self.fake_ab())):
            return run_cli('bench', 'replay', str(self.config(**values)), *argv, environ=self.environ(), now=now)

    def ab_ok(self, **kwargs):
        result = self.ab(**kwargs)
        self.assertEqual(result[0], 0, result)
        return result

    def fake_ab(self):
        def run(command, *args, **kwargs):
            self.commands.append([str(part) for part in command])
            if Path(str(command[0])).stem != 'claude':
                return REAL_RUN(command, *args, **kwargs)
            call = {'command': [str(part) for part in command], 'cwd': Path(kwargs['cwd']), 'env': kwargs.get('env'),
                    'input': kwargs.get('input'), 'timeout': kwargs.get('timeout')}
            call['kind'] = 'build' if call['input'] == BUILD_PROMPT else 'review'
            self.calls.append(call)
            self.events.append(('claude', call['kind']))
            return self.fake_build(command, call) if call['kind'] == 'build' else self.fake_review(command, call)
        return run

    def fake_build(self, command, call):
        scratch = call['cwd']
        arm = 'A' if Path(call['command'][call['command'].index('--plugin-dir') + 1]) == self.snapshot else 'B'
        self.built[arm] += 1
        key = f'{arm}{self.built[arm]}'
        plan = self.plan.get(key, {})
        start = REAL_RUN(['git', 'rev-parse', 'HEAD'], cwd=scratch, capture_output=True, text=True, encoding='utf-8')
        call.update(key=key, session=f'run-{key}', start_commit=start.stdout.strip(), **self.inspect_scratch(scratch))
        self.runs_by_scratch[scratch] = call
        write_text(scratch / 'left-by-run.txt', 'left by an earlier run\n')
        call['branch_folders'] = {name: self.add_branch(scratch, name, call) for name in plan.get('ahead_branches', ())}
        for name in plan.get('idle_branches', ()):
            self.git_in(scratch, 'branch', name)
        for name in plan.get('scratch_branches', ()):   # ahead of the start, checked out in the scratch folder itself
            self.git_in(scratch, 'checkout', '-q', '-b', name)
            write_text(scratch / f'{name}.txt', 'work of the branch\n')
            self.git_in(scratch, 'add', f'{name}.txt')
            self.git_in(scratch, 'commit', '-q', '-m', f'feat: {name}')
            call['branch_folders'][name] = scratch
        for name, tip in plan.get('twin_branches', ()):   # (name, an ahead branch): a branch at that branch's tip
            self.git_in(scratch, 'branch', name, tip)
        for name in plan.get('linked_result_branches', ()):   # such a branch, the result folder a link to its worktree
            target, link = self.add_branch(scratch, name, call), scratch.parent / f'{scratch.name}-result'
            call['branch_folders'][name] = target
            make_link(target, link)
        if 'linked_tests_folder' in plan:   # the scratch `tests` folder, a link to this folder outside it
            make_link(plan['linked_tests_folder'], scratch / 'tests')
        if 'merged_branches' in plan:   # (inner, outer): outer has a commit of its own and a merge of inner
            inner, outer = plan['merged_branches']
            call['branch_folders'].update({name: self.add_branch(scratch, name, call) for name in (inner, outer)})
            self.git_in(call['branch_folders'][outer], 'merge', '-q', '--no-ff', '-m', f'merge {inner}', inner)
        for name in plan.get('unchecked_branches', ()):   # ahead of the start, checked out in no worktree
            self.git_in(scratch, 'worktree', 'remove', '--force', str(self.add_branch(scratch, name, call)))
            call['branch_folders'][name] = scratch.parent / f'{scratch.name}-result'   # where bench should add one
            self.runs_by_scratch[call['branch_folders'][name]] = call
        self.append_work_units(call['session'], plan.get('builds', ()))
        self.append_work_units(call['session'], plan.get('other_unit_builds', ()), feature='other-unit')
        self.costs[key] = self.write_transcript(call['session'], [(1, plan.get('tokens', AB_TOKENS.get(key, 1_000_000)))])
        if plan.get('timeout'):
            raise subprocess.TimeoutExpired(command, call['timeout'] or 0)
        code = plan.get('code', 0)
        stdout = json.dumps({'type': 'result', 'subtype': plan.get('subtype', 'success'), 'is_error': code != 0,
                             'session_id': call['session']})
        return subprocess.CompletedProcess(command, code, stdout, '')

    def git_in(self, folder, *args):
        done = REAL_RUN(['git', '-c', 'user.name=anomaly bench', '-c', 'user.email=bench@example.invalid',
                         '-c', 'commit.gpgsign=false', *args], cwd=folder, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(done.returncode, 0, done.stderr)

    def add_branch(self, scratch, name, call):
        """A local branch with one commit more than the scratch's start commit, checked out in a worktree beside
        the scratch folder (as conduct does); a review run may start in that folder. Returns the folder."""
        folder = scratch.parent / f'{scratch.name}-{name}'
        self.git_in(scratch, 'worktree', 'add', '-q', '-b', name, str(folder))
        write_text(folder / f'{name}.txt', 'work of the branch\n')
        self.git_in(folder, 'add', '--all')
        self.git_in(folder, 'commit', '-q', '-m', f'feat: {name}')
        self.runs_by_scratch[folder] = call
        return folder

    def fake_review(self, command, call):
        built = self.runs_by_scratch[call['cwd']]
        call['key'] = built['key']
        session = f"{built['session']}-review"
        self.review_costs[built['key']] = self.write_transcript(session, [(5, 3_000_000)])   # dearer than any run
        plan = self.plan.get(built['key'], {})
        if plan.get('review_timeout'):
            raise subprocess.TimeoutExpired(command, call['timeout'] or 0)
        stdout = json.dumps({'type': 'result', 'subtype': plan.get('review_subtype', 'success'), 'is_error': False,
                             'session_id': session, 'result': plan.get('review', 'No findings.')})
        return subprocess.CompletedProcess(command, 0, stdout, '')

    def append_work_units(self, session, rows, feature='demo-unit'):
        path = self.home / 'work-units.jsonl'
        held = path.read_text(encoding='utf-8') if path.is_file() else ''
        write_text(path, held + ''.join(
            json.dumps({'feature': feature, 'stage': stage, 'session': session, 'date': '2026-10-25',
                        'ticket': ticket, 'started': f'2026-10-25 {started}', 'ended': f'2026-10-25 {ended}'}) + '\n'
            for stage, ticket, started, ended in rows))

    @contextlib.contextmanager
    def tree_kill_faked(self):
        """The host's tree kill, faked so that no real process or group is signalled: `taskkill` already is
        (the Popen fake, Windows); elsewhere os.killpg and os.getpgid are, and a group kill is the event
        ('tree-kill', group, signal). Only the host's branch runs: patching sys.platform or os.name would break
        pathlib and the platform checks of other modules."""
        if sys.platform == 'win32':
            yield
        else:
            record = lambda group, signal: self.events.append(('tree-kill', group, signal))
            with mock.patch('os.getpgid', side_effect=lambda pid: pid), mock.patch('os.killpg', side_effect=record):
                yield

    def calls_of(self, kind):
        return [call for call in self.calls if call['kind'] == kind]

    def ab_record(self, key):
        path = self.home / AB_RECORDS[key]
        self.assertTrue(path.is_file(), f'no run record {AB_RECORDS[key]} in the home')
        return json.loads(path.read_text(encoding='utf-8'))

    def assert_ab_nothing_made(self):
        self.assertEqual(self.calls, [])
        self.assertEqual([command for command in self.commands
                          if command[0] == 'git' and ('archive' in command or 'init' in command)], [])
        self.assertEqual(sorted(self.home.glob('replay-run*.json')) if self.home.is_dir() else [], [])


class AbCapTest(AbReplayCase):
    def test_a_call_checks_the_eval_cap_once_and_does_all_its_runs_when_they_pass_it(self):
        build = self.fake_build

        def spending(command, call):
            if not any(self.built.values()):
                write_metrics_rows(self.user_home, [spend_row(82.40)])
            return build(command, call)

        with mock.patch.object(self, 'fake_build', spending):
            self.ab_ok(now=NOON)
        self.assertEqual((len(self.calls_of('build')), len(self.calls_of('review'))), (4, 4))
        self.assertEqual(self.replay(now=NOON), (2, '', f'anomaly: {refusal("bench replay", "$82.40")}\n'))
        self.assertEqual(self.claude_calls, 0)


class AbRefusalTest(AbReplayCase):
    def test_an_ab_config_without_a_spike_or_snapshot_b_field_is_refused_naming_the_field_before_any_repository(self):
        for field in AB_FIELDS:
            with self.subTest(field=field):
                assert_cli_error(self, self.ab(**{field: None}), field)
                self.assert_ab_nothing_made()

    def test_a_judge_value_other_than_ticket_minutes_or_run_minutes_is_refused_naming_the_key_and_both_values(self):
        for value in ('minutes', '', 3):
            with self.subTest(value=value):
                result = self.ab(judge=value)
                assert_cli_error(self, result, 'judge')
                assert_cli_error(self, result, 'ticket_minutes')
                assert_cli_error(self, result, 'run_minutes')
                self.assert_ab_nothing_made()

    def test_an_ab_config_with_an_invalid_spike_or_snapshot_b_field_is_refused_naming_the_field_before_any_repository(self):
        invalid = (('spike_usd', 0), ('spike_usd', 'ten'), ('spike_minutes', 0), ('spike_minutes', '31'),
                   ('spike_flag_limits_login', 'yes'), ('snapshot_b', str(self.root / 'no-snapshot')),
                   ('snapshot_commit_b', 'XYZ'))
        for field, value in invalid:
            with self.subTest(field=field, value=value):
                assert_cli_error(self, self.ab(**{field: value}), field)
                self.assert_ab_nothing_made()


class AbRunsTest(AbReplayCase):
    def test_two_runs_per_arm_each_in_a_fresh_scratch_repo_and_one_record_per_arm_and_run(self):
        self.ab_ok()
        builds = self.calls_of('build')
        self.assertEqual(len(builds), 4)
        arms = sorted(Path(call['command'][call['command'].index('--plugin-dir') + 1]).name for call in builds)
        self.assertEqual(arms, ['snapshot', 'snapshot', 'snapshot-b', 'snapshot-b'])
        self.assertEqual(len({call['cwd'] for call in builds}), 4)
        for call in builds:
            with self.subTest(run=call['key']):
                self.assertEqual(call['commits'], 1)
                self.assertEqual(call['head_files'], ['README.md', 'app.py'])
                self.assertEqual(sorted(call['tickets']), ['01-alpha.md', '02-bravo.md'])
                self.assertNotIn('left-by-run.txt', call['files'])
                self.assertEqual(Path(call['env'][paths.HOME_ENV]), self.home)
        self.assertEqual(sorted(path.name for path in self.home.glob('replay-run*.json')), sorted(AB_RECORDS.values()))
        for key in AB_RECORDS:
            with self.subTest(record=key):
                self.assertEqual(self.ab_record(key)['snapshot_commit'], 'c0ffee1' if key[0] == 'A' else 'b0ffee2')

    def test_a_run_is_capped_at_twice_the_spike_dollars_when_the_flag_limits_the_login(self):
        self.ab_ok(flag_limits=True)
        builds = self.calls_of('build')
        self.assertEqual(len(builds), 4)
        for call in builds:
            with self.subTest(run=call['key']):
                self.assertAlmostEqual(float(call['command'][call['command'].index('--max-budget-usd') + 1]),
                                       2 * SPIKE_USD, places=6)
                self.assertIsNone(call['timeout'])

    def test_a_run_gets_a_wall_time_limit_of_twice_the_spike_minutes_when_the_flag_does_not_limit_the_login(self):
        self.ab_ok(flag_limits=False)
        builds = self.calls_of('build')
        self.assertEqual(len(builds), 4)
        for call in builds:
            with self.subTest(run=call['key']):
                self.assertEqual(call['timeout'], 2 * SPIKE_MINUTES * 60)
                self.assertAlmostEqual(float(call['command'][call['command'].index('--max-budget-usd') + 1]),
                                       2 * SPIKE_USD, places=6)

    def test_a_run_that_reaches_its_cap_is_recorded_as_capped_and_the_other_runs_are_not(self):
        cases = (('the dollar cap', True, {'B1': {'subtype': 'error_max_budget_usd', 'code': 1}}),
                 ('the wall-time limit', False, {'B1': {'timeout': True}}))
        for name, flag_limits, plan in cases:
            with self.subTest(name):
                self.home, self.calls, self.built = self.root / f'home-{name}', [], {'A': 0, 'B': 0}
                self.write_stops(**{stop: 'auto' for stop, _ in constants.USER_STOPS})
                self.ab_ok(plan=plan, flag_limits=flag_limits, home=str(self.home))
                self.assertEqual({key: self.ab_record(key)['capped'] for key in AB_RECORDS},
                                 {'A1': False, 'A2': False, 'B1': True, 'B2': False})

    def test_a_run_the_wall_limit_ends_has_its_process_tree_killed_its_output_collected_and_is_recorded_capped(self):
        with self.tree_kill_faked():
            self.ab_ok(plan={'B1': {'timeout': True}}, flag_limits=False)
        kills = [event for event in self.events if event[0] == 'tree-kill']
        self.assertEqual(len(kills), 1, self.events)
        pid = kills[0][1]
        if sys.platform == 'win32':
            self.assertEqual(kills[0][2][1:], ['/F', '/T', '/PID', str(pid)])
        mine = [event for event in self.events if event[0] in ('communicate', 'tree-kill') and event[1] == pid]
        self.assertEqual([event[0] for event in mine], ['communicate', 'tree-kill', 'communicate'], self.events)
        self.assertEqual(mine[0][2], 2 * SPIKE_MINUTES * 60)
        self.assertIs(self.ab_record('B1')['capped'], True)

    def test_a_failed_taskkill_of_a_run_the_wall_limit_ends_kills_the_process_and_is_an_error_naming_the_pid(self):
        if sys.platform != 'win32':
            self.skipTest('taskkill is the Windows branch of the tree kill')
        self.taskkill_code = 1
        with self.tree_kill_faked():
            result = self.ab(plan={'B1': {'timeout': True}}, flag_limits=False)
        kills = [event for event in self.events if event[0] == 'tree-kill']
        self.assertEqual(len(kills), 1, self.events)
        assert_cli_error(self, result, str(kills[0][1]))
        self.assertIn(('kill', kills[0][1]), self.events[self.events.index(kills[0]):])

    def test_a_taskkill_of_a_process_already_gone_is_no_error_and_the_run_is_capped(self):
        if sys.platform != 'win32':
            self.skipTest('taskkill is the Windows branch of the tree kill')
        self.taskkill_code = 128   # taskkill: the process is already gone
        with self.tree_kill_faked():
            self.ab_ok(plan={'B1': {'timeout': True}}, flag_limits=False)
        self.assertEqual(len([event for event in self.events if event[0] == 'tree-kill']), 1, self.events)
        self.assertIs(self.ab_record('B1')['capped'], True)

    def test_a_process_group_already_gone_is_no_error_and_the_run_is_capped(self):
        if sys.platform == 'win32':
            self.skipTest('os.killpg is the POSIX branch of the tree kill')
        with mock.patch('os.getpgid', side_effect=lambda pid: pid), \
                mock.patch('os.killpg', side_effect=ProcessLookupError) as killpg:
            self.ab_ok(plan={'B1': {'timeout': True}}, flag_limits=False)
        self.assertEqual(killpg.call_count, 1)
        self.assertIs(self.ab_record('B1')['capped'], True)

    def test_the_hidden_test_command_gets_the_wall_time_limit_in_a_new_session_and_counts_null_when_it_ends_it(self):
        def slow_tests(command, **options):
            self.events.append(('slow-tests', options['timeout'], options.get('start_new_session')))
            raise subprocess.TimeoutExpired(command, options['timeout'])

        self.faked_runs['slow-tests'] = slow_tests
        limits = ((False, 2 * SPIKE_MINUTES * 60), (True, bench_replay.REPLAY_TEST_MINUTES * 60))
        for flag_limits, limit in limits:
            with self.subTest(flag_limits=flag_limits):
                self.home, self.calls, self.built = self.root / f'home-{flag_limits}', [], {'A': 0, 'B': 0}
                self.write_stops(**{stop: 'auto' for stop, _ in constants.USER_STOPS})
                self.events.clear()
                with self.tree_kill_faked():
                    self.ab_ok(flag_limits=flag_limits, test_command=['slow-tests'], home=str(self.home))
                self.assertEqual([event for event in self.events if event[0] == 'slow-tests'],
                                 [('slow-tests', limit, sys.platform != 'win32')] * 4)
                self.assertEqual(len([event for event in self.events if event[0] == 'tree-kill']), 4, self.events)
                for key in AB_RECORDS:
                    self.assertEqual((self.ab_record(key)['passed'], self.ab_record(key)['failed']), (None, None))

    def test_a_run_record_holds_the_minutes_per_merged_ticket_of_the_run_sessions_build_lines_in_the_home(self):
        rows = {'A1': [('build', '02', '10:00', '10:20'), ('build', '03', '10:25', '10:45'),
                       ('review', '03', '11:00', '11:40')],
                'A2': [('build', '02', '11:00', '11:30')],
                'B2': [('build', '02', '12:00', '12:10')]}   # B1 wrote no build line
        self.ab_ok(plan={key: {'builds': value} for key, value in rows.items()})
        self.assertEqual({key: self.ab_record(key)['minutes_per_ticket'] for key in AB_RECORDS},
                         {'A1': 22.5, 'A2': 30.0, 'B1': None, 'B2': 10.0})

    def test_the_minutes_per_merged_ticket_leave_out_a_build_line_of_another_unit(self):
        self.ab_ok(plan={'A1': {'builds': [('build', '02', '10:00', '10:20')],
                                'other_unit_builds': [('build', '03', '10:25', '11:25')]},
                         'A2': {'other_unit_builds': [('build', '02', '11:00', '11:30')]}})
        self.assertEqual((self.ab_record('A1')['minutes_per_ticket'], self.ab_record('A2')['minutes_per_ticket']),
                         (20.0, None))

    def clock_of(self, stamps):
        """A fake of the host's clock: the n-th call gets stamps[n]. Each run is two calls (start, end), the build
        run and then its review run, in the order A1, A2, B1, B2: the stamps of run k are at 4k and 4k+1."""
        calls = iter(stamps)
        return mock.patch('anomaly_loop.hosts.claude.replay.clock', side_effect=lambda: next(calls))

    def test_a_run_record_holds_the_minutes_from_its_start_to_its_end_and_null_when_either_is_missing(self):
        t = lambda hour, minute: f'2026-10-25T{hour:02d}:{minute:02d}:00+00:00'
        builds = {0: (t(10, 0), t(10, 12)),   # A1: 12 minutes
                  4: (t(11, 0), t(11, 30)),   # A2: 30 minutes
                  8: (None, t(12, 10)),       # B1: no start
                  12: (t(13, 0), None)}       # B2: no end
        stamps = []
        for index in range(0, 16, 4):
            stamps += [*builds[index], t(20, 0), t(20, 5)]
        with self.clock_of(stamps):
            self.ab_ok()
        self.assertEqual({key: self.ab_record(key)['run_minutes'] for key in AB_RECORDS},
                         {'A1': 12.0, 'A2': 30.0, 'B1': None, 'B2': None})

    def test_the_judge_key_takes_ticket_minutes_or_run_minutes_and_a_run_minutes_replay_prints_the_whole_run_line(self):
        t = lambda minute: f'2026-10-25T10:{minute:02d}:00+00:00'
        runs = [(0, 20), (0, 20), (0, 10), (0, 18)]   # whole-run minutes of A1, A2, B1, B2
        stamps = []
        for start, end in runs:
            stamps += [t(start), t(end), t(30), t(31)]
        for judge in ('ticket_minutes', 'run_minutes'):
            with self.subTest(judge=judge):
                self.home, self.calls, self.built = self.root / f'home-{judge}', [], {'A': 0, 'B': 0}
                self.write_stops(**{stop: 'auto' for stop, _ in constants.USER_STOPS})
                with self.clock_of(stamps):
                    code, out, err = self.ab_ok(judge=judge, home=str(self.home))
                if judge == 'run_minutes':
                    self.assertIn('result: fail: B run 2 whole-run minutes 18.0 not 15% below A mean 20.0',
                                  out.splitlines())
                else:
                    self.assertIn('result: void: no A run has elapsed minutes per merged ticket', out.splitlines())

    def test_the_result_line_is_printed_after_the_runs_naming_the_failed_condition(self):
        same = {'tokens': 1_000_000, 'builds': [('build', '02', '10:00', '10:20')]}
        quick = {'tokens': 1_000_000, 'builds': [('build', '02', '10:00', '10:10')]}
        code, out, err = self.ab_ok(plan={'A1': same, 'A2': same, 'B1': same, 'B2': quick})
        self.assertIn('result: fail: B run 1 elapsed minutes per merged ticket 20.0 not 15% below A mean 20.0',
                      out.splitlines())


class AbResultBranchTest(AbReplayCase):
    """The run's result is the one local branch other than main that is ahead of the scratch start commit:
    the record keys are `result_ref` (that branch, or HEAD) and `result_fallback` (true when HEAD stands in)."""

    def build_of(self, key):
        return next(call for call in self.calls_of('build') if call['key'] == key)

    def review_prompt(self, key):
        return next(call['input'] for call in self.calls_of('review') if call['key'] == key)

    def hidden_in(self, folder):
        return (folder / 'tests' / 'test_hidden.py').is_file()

    def result_folder(self, built):
        return built['cwd'].parent / f"{built['cwd'].name}-result"

    def test_the_result_is_the_one_branch_ahead_of_the_start_reviewed_and_tested_where_it_is_checked_out(self):
        self.ab_ok(plan={'A1': {'scratch_branches': ['feat-x'], 'idle_branches': ['idle']}})
        built = self.build_of('A1')
        record = self.ab_record('A1')
        self.assertEqual(record['result_ref'], 'feat-x')
        self.assertIs(record['result_fallback'], False)
        prompt = self.review_prompt('A1')
        self.assertNotIn('...HEAD', prompt)
        head = re.search(r'([0-9a-f]{7,40})\.\.\.feat-x', prompt)
        self.assertIsNotNone(head, prompt)
        self.assertTrue(built['start_commit'].startswith(head[1]), (head[1], built['start_commit']))
        self.assertTrue(self.hidden_in(built['cwd']))
        self.assertFalse(self.result_folder(built).exists())
        self.assertEqual((record['passed'], record['failed']), (2, 1))

    def test_a_result_branch_checked_out_in_another_folder_gets_a_fresh_result_worktree_for_the_hidden_tests(self):
        self.ab_ok(plan={'A1': {'ahead_branches': ['feat-x']}})
        built = self.build_of('A1')
        record = self.ab_record('A1')
        self.assertEqual(record['result_ref'], 'feat-x')
        self.assertIs(record['result_fallback'], False)
        self.assertTrue(self.hidden_in(self.result_folder(built)))
        self.assertTrue((self.result_folder(built) / 'feat-x.txt').is_file())
        self.assertFalse(self.hidden_in(built['branch_folders']['feat-x']))
        self.assertFalse(self.hidden_in(built['cwd']))
        self.assertEqual((record['passed'], record['failed']), (2, 1))

    def test_with_no_branch_ahead_of_the_start_the_result_is_head_and_the_record_says_so(self):
        self.ab_ok(plan={'A1': {'idle_branches': ['idle']}})
        record = self.ab_record('A1')
        self.assertEqual(record['result_ref'], 'HEAD')
        self.assertIs(record['result_fallback'], True)
        self.assertIn('...HEAD', self.review_prompt('A1'))
        self.assertTrue(self.hidden_in(self.build_of('A1')['cwd']))

    def test_of_two_branches_ahead_the_one_whose_tip_contains_the_other_is_the_result(self):
        self.ab_ok(plan={'A1': {'merged_branches': ('feat-docs', 'feat-int')}})
        built = self.build_of('A1')
        record = self.ab_record('A1')
        self.assertEqual(record['result_ref'], 'feat-int')
        self.assertIs(record['result_fallback'], False)
        prompt = self.review_prompt('A1')
        self.assertRegex(prompt, r'[0-9a-f]{7,40}\.\.\.feat-int')
        self.assertNotIn('...HEAD', prompt)
        self.assertTrue(self.hidden_in(self.result_folder(built)))
        self.assertTrue((self.result_folder(built) / 'feat-docs.txt').is_file())
        self.assertEqual([self.hidden_in(folder) for folder in built['branch_folders'].values()], [False, False])
        self.assertFalse(self.hidden_in(built['cwd']))

    def test_a_result_branch_checked_out_in_no_worktree_gets_one_beside_the_scratch_folder_for_the_hidden_tests(self):
        self.ab_ok(plan={'A1': {'unchecked_branches': ['feat-x']}})
        built = self.build_of('A1')
        folder = built['branch_folders']['feat-x']
        self.assertEqual(folder.name, f"{built['cwd'].name}-result")
        record = self.ab_record('A1')
        self.assertEqual(record['result_ref'], 'feat-x')
        self.assertIs(record['result_fallback'], False)
        ran = [event for event in self.events if event[0] == 'start' and 'unittest' in event[1]
               and Path(event[2]).resolve() == folder.resolve()]
        self.assertEqual(len(ran), 1, [event for event in self.events if event[0] == 'start' and 'unittest' in event[1]])
        self.assertTrue(self.hidden_in(folder))
        self.assertFalse(self.hidden_in(built['cwd']))

    def test_a_result_folder_that_is_a_link_is_refused_and_no_hidden_test_is_written_through_it(self):
        result = self.ab(plan={'A1': {'linked_result_branches': ['feat-x']}})
        built = self.build_of('A1')
        link = built['cwd'].parent / f"{built['cwd'].name}-result"
        assert_cli_error(self, result, str(link), 'remove the link')
        self.assertTrue(link.is_junction() or link.is_symlink())
        self.assertFalse(self.hidden_in(built['branch_folders']['feat-x']))
        self.assertFalse(self.hidden_in(built['cwd']))
        self.assertEqual(self.calls_of('review'), [])

    def test_a_hidden_test_path_that_resolves_outside_the_folder_is_refused_and_nothing_is_written_there(self):
        outside = self.root / 'outside'
        outside.mkdir()
        try:
            make_link(outside, self.root / 'probe-link')
        except OSError as error:
            self.skipTest(f'this host cannot make a folder link: {error}')
        one_run = {field: None for field in AB_FIELDS}
        assert_cli_error(self, self.ab(plan={'A1': {'linked_tests_folder': outside}}, **one_run), 'hidden_tests')
        self.assertEqual(list(outside.iterdir()), [])

    def test_of_two_branches_ahead_at_one_tip_the_first_by_name_is_the_result(self):
        self.ab_ok(plan={'A1': {'scratch_branches': ['feat-b'], 'twin_branches': [('feat-a', 'feat-b')]}})
        record = self.ab_record('A1')
        self.assertEqual(record['result_ref'], 'feat-a')
        self.assertIs(record['result_fallback'], False)
        self.assertRegex(self.review_prompt('A1'), r'[0-9a-f]{7,40}\.\.\.feat-a')
        self.assertTrue(self.hidden_in(self.result_folder(self.build_of('A1'))))

    def test_a_one_run_config_also_runs_the_hidden_tests_on_the_result_branch_and_records_it(self):
        self.ab_ok(plan={'A1': {'ahead_branches': ['feat-x']}}, **{field: None for field in AB_FIELDS})
        built = self.build_of('A1')
        self.assertEqual(len(self.calls), 1)
        record = self.record()
        self.assertEqual((record['result_ref'], record['result_fallback']), ('feat-x', False))
        self.assertTrue(self.hidden_in(self.result_folder(built)))
        self.assertFalse(self.hidden_in(built['cwd']))
        self.assertEqual((record['passed'], record['failed']), (2, 1))

    def test_with_more_than_one_branch_ahead_of_the_start_the_result_is_head_and_the_record_says_so(self):
        self.ab_ok(plan={'A1': {'ahead_branches': ['feat-x', 'feat-y']}})
        built = self.build_of('A1')
        record = self.ab_record('A1')
        self.assertEqual(record['result_ref'], 'HEAD')
        self.assertIs(record['result_fallback'], True)
        self.assertIn('...HEAD', self.review_prompt('A1'))
        self.assertTrue(self.hidden_in(built['cwd']))
        self.assertEqual([self.hidden_in(folder) for folder in built['branch_folders'].values()], [False, False])


class AbReviewTest(AbReplayCase):
    def test_snapshot_a_reviews_each_runs_result_with_the_fixed_prompt_and_the_runs_budget_cap(self):
        self.ab_ok()
        reviews = self.calls_of('review')
        self.assertEqual(len(reviews), 4)
        self.assertEqual(sorted(call['key'] for call in reviews), sorted(AB_RECORDS))
        for call in reviews:
            with self.subTest(run=call['key']):
                built = self.runs_by_scratch[call['cwd']]
                self.assertEqual(built['key'], call['key'])
                self.assertIn('-p', call['command'])
                self.assertEqual(Path(call['command'][call['command'].index('--plugin-dir') + 1]), self.snapshot)
                self.assertEqual(Path(call['env'][paths.HOME_ENV]), self.home)
                self.assertAlmostEqual(float(call['command'][call['command'].index('--max-budget-usd') + 1]),
                                       2 * SPIKE_USD, places=6)
                self.assertIsNone(call['timeout'])
                prompt = call['input']
                self.assertIn('anomaly:review', prompt)
                self.assertIn('cumulative', prompt)
                self.assertRegex(prompt, r'(?i)last review:? yes')
                self.assertIn(bench_score.SHAPE, prompt)
                head = re.search(r'([0-9a-f]{7,40})\.\.\.HEAD', prompt)
                self.assertIsNotNone(head, prompt)
                self.assertTrue(built['start_commit'].startswith(head[1]), (head[1], built['start_commit']))

    def test_the_hidden_tests_of_each_run_run_before_its_review(self):
        self.ab_ok()
        steps = [event[1] if event[0] == 'claude' else 'tests' for event in self.events
                 if event[0] == 'claude' or (event[0] == 'start' and 'unittest' in event[1])]
        self.assertEqual(steps, ['build', 'tests', 'review'] * 4)

    def test_the_review_gets_the_wall_time_limit_of_the_runs_when_the_flag_does_not_limit_the_login(self):
        self.ab_ok(flag_limits=False)
        reviews = self.calls_of('review')
        self.assertEqual(len(reviews), 4)
        for call in reviews:
            with self.subTest(run=call['key']):
                self.assertEqual(call['timeout'], 2 * SPIKE_MINUTES * 60)
                self.assertAlmostEqual(float(call['command'][call['command'].index('--max-budget-usd') + 1]),
                                       2 * SPIKE_USD, places=6)

    def test_a_review_the_budget_cap_ended_is_recorded_as_review_capped(self):
        self.ab_ok(plan={'A2': {'review_subtype': 'error_max_budget_usd'}})
        self.assertEqual({key: self.ab_record(key)['review_capped'] for key in AB_RECORDS},
                         {'A1': False, 'A2': True, 'B1': False, 'B2': False})

    def test_a_review_the_wall_limit_ends_with_no_answer_records_null_counts_and_the_command_goes_on(self):
        with self.tree_kill_faked():
            built = {'builds': [('build', '02', '10:00', '10:20')]}
            plan = {'A1': built, 'A2': built, 'B1': built, 'B2': {**built, 'review_timeout': True}}
            code, out, err = self.ab_ok(plan=plan, flag_limits=False)
        self.assertEqual(len([event for event in self.events if event[0] == 'tree-kill']), 1, self.events)
        record = self.ab_record('B2')
        self.assertEqual((record['review_capped'], record['blocker'], record['high']), (True, None, None))
        self.assertFalse((self.home / 'replay-review-B-2.txt').exists())
        self.assertIn('B run 2 review hit its cap', out)

    def test_a_run_record_keeps_the_blocker_and_high_counts_of_its_review_and_not_the_review_cost(self):
        text = {'A1': [finding('Blocker', 'a.py', 1), finding('High', 'a.py', 2), finding('High', 'a.py', 3),
                       finding('Low', 'a.py', 4), 'prose about the work'],
                'A2': ['The result is clean.'],
                'B1': [finding('High', 'b.py', 1), finding('Medium', 'b.py', 2)],
                'B2': [finding('Blocker', 'b.py', 1), finding('Blocker', 'b.py', 2)]}
        self.ab_ok(plan={key: {'review': '\n'.join(lines)} for key, lines in text.items()})
        counts = {key: (self.ab_record(key)['blocker'], self.ab_record(key)['high']) for key in AB_RECORDS}
        self.assertEqual(counts, {'A1': (1, 2), 'A2': (0, 0), 'B1': (0, 1), 'B2': (2, 0)})
        for key in AB_RECORDS:
            with self.subTest(run=key):
                self.assertGreater(self.review_costs[key], self.costs[key])
                self.assertAlmostEqual(self.ab_record(key)['list_price_usd'], self.costs[key], places=6)

    def test_a_review_answer_that_parse_findings_refuses_is_kept_beside_the_run_record_and_stops_naming_the_run(self):
        text = 'some prose\n- [High] a.py:1 a finding without the dashes'
        assert_cli_error(self, self.ab(plan={'A1': {'review': text}}), 'A run 1')
        kept = self.home / 'replay-review-A-1.txt'
        self.assertTrue(kept.is_file(), 'the refused review text is not kept beside the run record')
        self.assertEqual(kept.read_text(encoding='utf-8').rstrip('\n'), text)
        self.assertEqual(len(self.calls_of('build')), 1)


def replay_run(minutes=20.0, dollars=10.0, capped=False, passed=2, blocker=0, high=0, review_capped=False,
               whole=20.0):
    """The values of one run that bench_replay.replay_result reads: the keys of a run record (`whole` is
    run_minutes)."""
    return {'minutes_per_ticket': minutes, 'run_minutes': whole, 'list_price_usd': dollars, 'capped': capped,
            'passed': passed, 'failed': 1, 'blocker': blocker, 'high': high, 'review_capped': review_capped}


class ReplayResultTest(unittest.TestCase):
    """bench_replay.replay_result(a_runs, b_runs): the result line over the per-run values of the A runs and B runs."""

    def assert_result(self, a_runs, b_runs, line):
        self.assertEqual(bench_replay.replay_result(a_runs, b_runs), line)

    def test_pass_when_every_condition_holds_with_the_boundaries_and_the_sums_and_means(self):
        a = [replay_run(20.0, 10.0, passed=3, high=2), replay_run(20.0, 10.0, passed=1, high=0)]
        cases = (('clearly better', [replay_run(10.0), replay_run(10.0)]),
                 ('just under 15% below', [replay_run(16.9), replay_run(16.9)]),
                 ('dollars: the mean is 1.2x or less, one run above',
                  [replay_run(10.0, dollars=9.0), replay_run(10.0, dollars=14.5)]),
                 ('tests and findings: the sums are not worse, runs differ',
                  [replay_run(10.0, passed=1, high=0), replay_run(10.0, passed=3, high=2)]))
        for name, b in cases:
            with self.subTest(name):
                self.assert_result(a, b, 'result: pass')

    def test_fail_names_each_failed_condition_in_the_order_of_the_rule(self):
        a = [replay_run(), replay_run()]
        cases = (('one B run not 15% below', [replay_run(16.9), replay_run(17.5)],
                  'result: fail: B run 2 elapsed minutes per merged ticket 17.5 not 15% below A mean 20.0'),
                 ('two B runs not 15% below, one part each', [replay_run(18.0), replay_run(17.5)],
                  'result: fail: B run 1 elapsed minutes per merged ticket 18.0 not 15% below A mean 20.0; '
                  'B run 2 elapsed minutes per merged ticket 17.5 not 15% below A mean 20.0'),
                 ('a B run with no minutes value', [replay_run(10.0), replay_run(minutes=None)],
                  'result: fail: B run 2 has no elapsed minutes per merged ticket'),
                 ('mean B dollars above 1.2x', [replay_run(10.0, dollars=12.5), replay_run(10.0, dollars=12.5)],
                  'result: fail: B mean dollars 12.50 above 1.2x A mean 10.00'),
                 ('fewer hidden tests passed', [replay_run(10.0, passed=2), replay_run(10.0, passed=1)],
                  'result: fail: B hidden tests passed 3 fewer than A 4'),
                 ('more blocker plus high', [replay_run(10.0, high=1), replay_run(10.0)],
                  'result: fail: B Blocker plus High 1 more than A 0'),
                 ('a B run hit its cap', [replay_run(10.0, capped=True), replay_run(10.0)],
                  'result: fail: B run 1 hit its cap'),
                 ('two B runs hit their cap, one part each', [replay_run(10.0, capped=True), replay_run(10.0, capped=True)],
                  'result: fail: B run 1 hit its cap; B run 2 hit its cap'),
                 ('all five', [replay_run(20.0, dollars=13.0, passed=1, blocker=1, capped=True),
                               replay_run(10.0, dollars=13.0, passed=1)],
                  'result: fail: B run 1 elapsed minutes per merged ticket 20.0 not 15% below A mean 20.0; '
                  'B mean dollars 13.00 above 1.2x A mean 10.00; B hidden tests passed 2 fewer than A 4; '
                  'B Blocker plus High 1 more than A 0; B run 1 hit its cap'))
        for name, b, line in cases:
            with self.subTest(name):
                self.assert_result(a, b, line)

    def test_the_mean_of_the_a_runs_leaves_out_a_run_with_no_minutes_value(self):
        a = [replay_run(20.0), replay_run(minutes=None)]
        self.assert_result(a, [replay_run(16.9), replay_run(16.9)], 'result: pass')
        self.assert_result(a, [replay_run(16.9), replay_run(17.5)],
                           'result: fail: B run 2 elapsed minutes per merged ticket 17.5 not 15% below A mean 20.0')

    def test_void_when_no_a_run_has_a_minutes_value_or_an_a_run_hit_its_cap(self):
        slow_b = [replay_run(30.0), replay_run(30.0)]
        cases = (('no A run has minutes', [replay_run(minutes=None), replay_run(minutes=None)], slow_b,
                  'result: void: no A run has elapsed minutes per merged ticket'),
                 ('the first A run hit its cap', [replay_run(capped=True), replay_run()],
                  [replay_run(10.0), replay_run(10.0)], 'result: void: A run 1 hit its cap'),
                 ('the second A run hit its cap, B fails too', [replay_run(), replay_run(capped=True)], slow_b,
                  'result: void: A run 2 hit its cap'),
                 ('both A runs hit their cap, the first is named', [replay_run(capped=True), replay_run(capped=True)],
                  slow_b, 'result: void: A run 1 hit its cap'))
        for name, a, b, line in cases:
            with self.subTest(name):
                self.assert_result(a, b, line)

    def test_with_judge_run_minutes_the_minutes_condition_reads_the_whole_run_minutes_and_the_rest_is_unchanged(self):
        def runs(*wholes, **changes):   # ticket minutes null: a pass or fail can only come from the whole-run minutes
            return [replay_run(minutes=None, whole=whole, **changes) for whole in wholes]

        a = runs(20.0, 20.0)
        cases = (('both B runs well under the cut', runs(10.0, 10.0), 'result: pass'),
                 ('just under 15% below', runs(16.9, 16.9), 'result: pass'),
                 ('one B run not 15% below',  runs(16.9, 17.5),
                  'result: fail: B run 2 whole-run minutes 17.5 not 15% below A mean 20.0'),
                 ('two B runs not 15% below, one part each', runs(18.0, 17.5),
                  'result: fail: B run 1 whole-run minutes 18.0 not 15% below A mean 20.0; '
                  'B run 2 whole-run minutes 17.5 not 15% below A mean 20.0'),
                 ('a B run with no whole-run minutes', runs(10.0, None),
                  'result: fail: B run 2 has no whole-run minutes'),
                 ('another condition still fails with the minutes met', runs(10.0, 10.0, capped=True),
                  'result: fail: B run 1 hit its cap; B run 2 hit its cap'))
        for name, b, line in cases:
            with self.subTest(name):
                self.assertEqual(bench_replay.replay_result(a, b, judge='run_minutes'), line)

    def test_with_judge_run_minutes_the_a_mean_leaves_out_a_run_with_no_value_and_no_a_value_is_void(self):
        fast_b = [replay_run(whole=10.0), replay_run(whole=10.0)]
        a = [replay_run(whole=20.0), replay_run(whole=None)]
        b = [replay_run(whole=16.9), replay_run(whole=17.5)]
        self.assertEqual(bench_replay.replay_result(a, b, judge='run_minutes'),
                         'result: fail: B run 2 whole-run minutes 17.5 not 15% below A mean 20.0')
        a = [replay_run(whole=None), replay_run(whole=None)]
        self.assertEqual(bench_replay.replay_result(a, fast_b, judge='run_minutes'),
                         'result: void: no A run has whole-run minutes')

    def test_judge_ticket_minutes_is_the_rule_without_the_key(self):
        a, b = [replay_run(20.0, whole=20.0)] * 2, [replay_run(10.0, whole=30.0)] * 2
        self.assertEqual(bench_replay.replay_result(a, b, judge='ticket_minutes'), 'result: pass')
        self.assertEqual(bench_replay.replay_result(a, b), 'result: pass')

    def test_void_when_an_arm_has_no_dollars_value_or_an_a_run_has_no_passed_count(self):
        fast_b = [replay_run(10.0), replay_run(10.0)]
        cases = (('no A run has dollars', [replay_run(dollars=None), replay_run(dollars=None)], fast_b,
                  'result: void: no A run has list-price dollars'),
                 ('no B run has dollars', [replay_run(), replay_run()],
                  [replay_run(10.0, dollars=None), replay_run(10.0, dollars=None)],
                  'result: void: no B run has list-price dollars'),
                 ('the second A run has no passed count', [replay_run(), replay_run(passed=None)], fast_b,
                  'result: void: A run 2 has no hidden tests passed count'))
        for name, a, b, line in cases:
            with self.subTest(name):
                self.assert_result(a, b, line)

    def test_a_capped_review_voids_an_a_run_and_fails_a_named_condition_for_a_b_run(self):
        cases = (('an A review hit its cap', [replay_run(), replay_run(review_capped=True, blocker=None, high=None)],
                  [replay_run(10.0), replay_run(10.0)], 'result: void: A run 2 review hit its cap'),
                 ('the A run cap is named before its review cap', [replay_run(capped=True, review_capped=True),
                                                                   replay_run()],
                  [replay_run(10.0), replay_run(10.0)], 'result: void: A run 1 hit its cap'),
                 ('a B review hit its cap, its counts null', [replay_run(), replay_run()],
                  [replay_run(10.0, review_capped=True, blocker=None, high=None), replay_run(10.0)],
                  'result: fail: B run 1 review hit its cap'),
                 ('a B run and its review hit their caps, in rule order', [replay_run(), replay_run()],
                  [replay_run(10.0, capped=True, review_capped=True, blocker=None, high=None),
                   replay_run(10.0, high=1)],
                  'result: fail: B Blocker plus High 1 more than A 0; B run 1 hit its cap; B run 1 review hit its cap'))
        for name, a, b, line in cases:
            with self.subTest(name):
                self.assert_result(a, b, line)

    def test_a_b_run_with_no_passed_count_adds_none_to_the_b_sum(self):
        a = [replay_run(passed=2), replay_run(passed=2)]
        self.assert_result(a, [replay_run(10.0, passed=4), replay_run(10.0, passed=None)], 'result: pass')
        self.assert_result(a, [replay_run(10.0, passed=3), replay_run(10.0, passed=None)],
                           'result: fail: B hidden tests passed 3 fewer than A 4')

    def test_the_dollars_mean_of_an_arm_leaves_out_a_run_with_no_dollars_value(self):
        a = [replay_run(dollars=10.0), replay_run(dollars=None)]
        self.assert_result(a, [replay_run(10.0, dollars=12.0), replay_run(10.0, dollars=12.0)], 'result: pass')
        self.assert_result(a, [replay_run(10.0, dollars=12.5), replay_run(10.0, dollars=None)],
                           'result: fail: B mean dollars 12.50 above 1.2x A mean 10.00')


if __name__ == '__main__':
    unittest.main()
