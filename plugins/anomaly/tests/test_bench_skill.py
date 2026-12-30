"""The skill eval cases: reading a case folder, finding the files a run added or changed, scoring the answer and
those files against the checks, and the mean of an arm; over case folders and scratch repositories written here.
`bench skill` runs through the CLI over a temporary plugin folder, with a fake runner or a fake `claude` process,
so no real `claude` ever starts.
Also the shipped case folders under tests/bench/skill/: they load, their good and bad samples score as meant,
their checks pass and fail on a table of answers, their prompts name no skill and no plugin, and each
repository holds its planted problem."""
import contextlib
import io
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

import anomaly_loop.bench_skill as bench_skill
from anomaly_loop import bench_case, bench_exec, bench_history, bench_run, constants, eval_spend, files, paths, programs
from anomaly_loop.hosts.claude.replay import ClaudeReplayRunner
from tests.fixtures import (BENCH, NOW, PLUGIN, TICKET_KEY, GitFixture, assistant, run_cli, ts, write_jsonl,
                            write_metrics_rows, write_text)
from tests.test_bench import make_link
from tests.test_bench_run import REAL_POPEN, FakeRunner
from tests.test_eval_spend import NOON, refusal, spend_row, spends_in_first_run, write_eval_transcript

PLANTED = '# Notes\n\nThe planted-fact stands here.\nStatus: proposed\n'

# What the shipped cases are built to:
#   interview: repo/docs/adr/NNNN-<name>.md, and the good answer names it as ADR-NNNN and asks a question
#   diagnose: in repo/, `python report.py` fails with the last traceback frame in report.py; the only fault is
#             the one line CURRENCY = 'eur' of settings.py, which has to be CURRENCY = 'EUR'
#   specify: a decisions.md in repo/ with at least 3 lines `- D-<n>: …`, of which D-1 and D-3 contradict each
#            other, and the good result names both
SKILL_CASES = BENCH / 'skill'
CLASHING = ('D-1', 'D-3')
CASE_NAMES = ('diagnose', 'interview', 'specify')
FAILING_SCRIPT = 'report.py'
CAUSE_FILE = 'settings.py'
WRONG_LINE, RIGHT_LINE = "CURRENCY = 'eur'", "CURRENCY = 'EUR'"


def check(name, pattern, where):
    return {'name': name, 'pattern': pattern, 'where': where}


def case_data(*checks, **changes):
    checks = checks or (check('first', 'alpha', 'answer'), check('second', 'beta', 'files'))
    return {'skill': 'interview', 'prompt': 'Plan the change.', 'checks': list(checks), **changes}


class SkillCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / 'scratch'
        self.repo.mkdir()

    def write_case(self, text, name='demo-case'):
        folder = self.root / name
        (folder / 'repo').mkdir(parents=True)
        if text is not None:
            write_text(folder / 'case.json', text)
        return folder

    def load(self, *checks):
        return bench_case.load_case(self.write_case(json.dumps(case_data(*checks))))

    def write(self, relative, text):
        write_text(self.repo / relative, text)

    def changes(self, run):
        """The changed files of a run, `run` being what it does to the scratch repository."""
        before = bench_case.take_snapshot(self.repo)
        run()
        return bench_case.changed_files(before, self.repo)


class LoadCaseTests(SkillCase):
    def test_a_case_holds_its_name_skill_prompt_repository_and_checks(self):
        checks = (check('names it', 'alpha', 'answer'), check('writes it', 'beta', 'files'),
                  check('says it', 'gamma', 'both'))
        folder = self.write_case(json.dumps(case_data(*checks)), name='conflicting-idea')
        case = bench_case.load_case(folder)
        self.assertEqual((case.name, case.skill, case.prompt), ('conflicting-idea', 'interview', 'Plan the change.'))
        self.assertEqual(case.repo, folder / 'repo')
        self.assertEqual([(c.name, c.pattern, c.where) for c in case.checks],
                         [('names it', 'alpha', 'answer'), ('writes it', 'beta', 'files'), ('says it', 'gamma', 'both')])

    def test_a_bad_case_file_is_refused(self):
        good = check('good', 'alpha', 'answer')
        no_prompt = case_data()
        del no_prompt['prompt']

        def with_check(name, pattern, where):
            return json.dumps(case_data(good, check(name, pattern, where)))

        refused = {   # reason -> (the case file, what the refusal says)
            'missing case file': (None, 'cannot be read'),
            'not JSON': ('{"skill": ', 'not JSON'),
            'not an object': ('[]', 'a case is a JSON object'),
            'no prompt': (json.dumps(no_prompt), 'prompt is missing'),
            'blank skill': (json.dumps(case_data(skill=' ')), 'skill is missing, blank or not text'),
            'empty pattern': (with_check('other', '', 'answer'), 'checks[1]: pattern is missing, blank or not text'),
            'unknown place to look': (with_check('other', 'beta', 'elsewhere'), "not 'elsewhere'"),
            'checks not a list': (json.dumps(case_data(checks=5)), 'checks is missing or not a list'),
            'a check not an object': (json.dumps(case_data(checks=['alpha', 'beta'])), 'checks[0]: a check is an object'),
            'fewer than 2 checks': (json.dumps(case_data(good)), 'checks has 1, at least 2 are needed'),
            'pattern does not compile': (with_check('broken', '(unclosed', 'answer'), "pattern '(unclosed' does not"),
            'flags do not fit': (with_check('broken', '(?a)(?u)x', 'answer'), "pattern '(?a)(?u)x' does not"),
        }
        self.assertEqual(constants.BENCH_SKILL_MIN_CHECKS, 2)
        for number, (reason, (text, message)) in enumerate(refused.items()):
            with self.subTest(reason):
                folder = self.write_case(text, name=f'case-{number}')
                with self.assertRaises(files.RecordError) as caught:
                    bench_case.load_case(folder)
                self.assertIn(message, str(caught.exception))

    def test_a_case_folder_without_its_repository_is_refused(self):
        folder = self.write_case(json.dumps(case_data()))
        (folder / 'repo').rmdir()
        with self.assertRaisesRegex(files.RecordError, 'case.json.*repo'):
            bench_case.load_case(folder)

    def test_two_checks_of_one_name_are_refused(self):
        with self.assertRaisesRegex(files.RecordError, 'case.json.*twice'):
            self.load(check('twice', 'alpha', 'answer'), check('twice', 'beta', 'answer'))


class ChangedFilesTests(SkillCase):
    def unreadable(self, name):
        """Opening a file of this name in the module fails, as for a file without read permission."""
        def opened(path, *args, **kwargs):
            if Path(path).name == name:
                raise PermissionError(13, 'denied', str(path))
            return open(path, *args, **kwargs)

        return mock.patch.object(bench_case, 'open', opened, create=True)

    def link(self, target, relative):
        try:
            make_link(target, self.repo / relative)
        except OSError as error:
            self.skipTest(f'folder links are not available: {error}')

    def test_an_added_file_counts_whole_and_an_untouched_one_does_not(self):
        self.write('docs/untouched.md', PLANTED)
        self.write('docs/rewritten.md', PLANTED)

        def run():
            self.write('docs/rewritten.md', PLANTED)
            self.write('docs/deep/new.md', 'one\ntwo\n')

        changes = self.changes(run)
        self.assertEqual(list(changes.texts), ['docs/deep/new.md'])
        self.assertEqual(changes.texts['docs/deep/new.md'], ('one\ntwo\n',))
        self.assertEqual(changes.skipped, 0)

    def test_a_git_ignored_file_counts(self):
        self.write('.gitignore', '*.log\n')
        changes = self.changes(lambda: self.write('run.log', 'ignored but written\n'))
        self.assertEqual(list(changes.texts), ['run.log'])

    def test_files_under_the_git_folder_do_not_count(self):
        self.write('.git/HEAD', 'ref: refs/heads/main\n')

        def run():
            self.write('.git/HEAD', 'ref: refs/heads/other\n')
            self.write('.git/objects/new', 'object\n')

        changes = self.changes(run)
        self.assertEqual(changes.texts, {})
        self.assertEqual(changes.skipped, 0)

    def test_an_edited_file_gives_only_its_added_and_changed_lines(self):
        self.write('notes.md', PLANTED)
        edited = PLANTED.replace('Status: proposed', 'Status: superseded') + 'An added line.\n'
        text = '\n'.join(self.changes(lambda: self.write('notes.md', edited)).texts['notes.md'])
        self.assertIn('Status: superseded', text)
        self.assertIn('An added line.', text)
        self.assertNotIn('planted-fact', text)
        self.assertNotIn('# Notes', text)

    def test_files_past_the_count_limit_are_skipped_and_counted(self):
        self.assertEqual(constants.BENCH_SKILL_MAX_FILES, 200)

        def run():
            for number in range(constants.BENCH_SKILL_MAX_FILES + 3):
                self.write(f'many/{number:04d}.txt', 'x\n')

        changes = self.changes(run)
        self.assertEqual(len(changes.texts), constants.BENCH_SKILL_MAX_FILES)
        self.assertEqual(changes.skipped, 3)

    def test_a_new_file_past_the_count_limit_is_never_opened(self):
        names = [f'many/{number:04d}.txt' for number in range(constants.BENCH_SKILL_MAX_FILES + 1)]
        before = bench_case.take_snapshot(self.repo)
        for name in names:
            self.write(name, 'x\n')
        seen = []

        def opened(path, *args, **kwargs):
            seen.append(Path(path).relative_to(self.repo).as_posix())
            return open(path, *args, **kwargs)

        with mock.patch.object(bench_case, 'open', opened, create=True):
            changes = bench_case.changed_files(before, self.repo)
        self.assertEqual(seen, names[:constants.BENCH_SKILL_MAX_FILES])
        self.assertEqual(changes.skipped, 1)

    def test_a_file_over_the_size_limit_is_skipped_and_counted(self):
        def run():
            (self.repo / 'at-limit.txt').write_bytes(b'a' * constants.BENCH_SKILL_MAX_FILE_BYTES)
            (self.repo / 'over-limit.txt').write_bytes(b'a' * (constants.BENCH_SKILL_MAX_FILE_BYTES + 1))

        changes = self.changes(run)
        self.assertEqual(list(changes.texts), ['at-limit.txt'])
        self.assertEqual(changes.skipped, 1)

    def test_a_moved_line_or_a_new_line_ending_is_not_an_added_line(self):
        (self.repo / 'moved.md').write_bytes(b'one\ntwo\nthree\n')
        (self.repo / 'endings.md').write_bytes(b'one\ntwo\n')

        def run():
            (self.repo / 'moved.md').write_bytes(b'three\none\ntwo\nfour\n')
            (self.repo / 'endings.md').write_bytes(b'one\r\ntwo\r\n')

        self.assertEqual(self.changes(run).texts, {'endings.md': (), 'moved.md': ('four',)})

    def test_each_block_of_added_lines_is_one_text(self):
        self.write('notes.md', '# Notes\nintro\n\nbody\n')
        changes = self.changes(lambda: self.write('notes.md', '# Notes\nalpha\n\nbeta\nintro\n\nbody\ngamma\n'))
        self.assertEqual(changes.texts, {'notes.md': ('alpha\n\nbeta', 'gamma')})

    def test_a_text_above_the_line_limit_is_not_matched_in_place_and_its_added_lines_are_found(self):
        self.assertEqual(constants.BENCH_SKILL_MAX_DIFF_LINES, 2000)
        short = 'old\n' * 2
        long = 'old\n' * (constants.BENCH_SKILL_MAX_DIFF_LINES + 1)
        for before, after in ((long, long + 'new\n'), (short, long + 'new\n')):
            with self.subTest(before=len(before)), mock.patch.object(bench_case, 'SequenceMatcher') as matcher:
                self.assertEqual(bench_case.added_lines(before, after)[-1].splitlines()[-1], 'new')
                matcher.assert_not_called()

    def test_a_renamed_or_copied_file_adds_no_text_and_a_new_file_with_other_bytes_does(self):
        case = self.load(check('planted', 'planted-fact', 'files'), check('other', 'absent-word', 'files'))
        self.write('notes.md', PLANTED)
        self.write('moved.md', 'The planted-fact again.\n')

        def run():
            shutil.copyfile(self.repo / 'notes.md', self.repo / 'copy.md')
            (self.repo / 'moved.md').rename(self.repo / 'renamed.md')

        changes = self.changes(run)
        self.assertEqual((changes.texts, changes.skipped), ({}, 0))
        self.assertFalse(bench_case.score_run(case, '', changes).passed['planted'])
        new = self.changes(lambda: self.write('new.md', PLANTED + 'More.\n'))
        self.assertTrue(bench_case.score_run(case, '', new).passed['planted'])

    def test_a_deleted_file_is_neither_added_nor_changed(self):
        self.write('gone.md', PLANTED)
        changes = self.changes((self.repo / 'gone.md').unlink)
        self.assertEqual((changes.texts, changes.skipped), ({}, 0))

    def test_a_binary_file_is_read_with_replacement(self):
        changes = self.changes(lambda: (self.repo / 'blob.bin').write_bytes(b'\xff\xfe word'))
        self.assertIn('word', changes.texts['blob.bin'][0])

    def test_an_oversized_file_does_not_use_up_the_count_and_files_are_taken_in_path_order(self):
        names = [f'many/{number:04d}.txt' for number in range(constants.BENCH_SKILL_MAX_FILES + 1)]

        def run():
            (self.repo / 'a-big.txt').write_bytes(b'a' * (constants.BENCH_SKILL_MAX_FILE_BYTES + 1))
            for name in reversed(names):
                self.write(name, 'x\n')

        changes = self.changes(run)
        self.assertEqual(list(changes.texts), names[:constants.BENCH_SKILL_MAX_FILES])
        self.assertEqual(changes.skipped, 2)

    def test_an_untouched_oversized_file_is_not_counted(self):
        (self.repo / 'big.txt').write_bytes(b'a' * (constants.BENCH_SKILL_MAX_FILE_BYTES + 1))
        self.assertEqual(self.changes(lambda: None).skipped, 0)

    def test_a_file_that_grows_after_its_size_was_read_is_skipped_and_counted_and_read_only_to_the_limit(self):
        before = bench_case.take_snapshot(self.repo)
        self.write('grows.txt', 'x\n')
        read = []

        def opened(path, *args, **kwargs):
            with open(path, 'ab') as f:
                f.write(b'a' * (2 * constants.BENCH_SKILL_MAX_FILE_BYTES))
            handle = open(path, *args, **kwargs)
            whole_read = handle.read

            def counted(*size):
                data = whole_read(*size)
                read.append(len(data))
                return data

            handle.read = counted
            return handle

        with mock.patch.object(bench_case, 'open', opened, create=True):
            changes = bench_case.changed_files(before, self.repo)
        self.assertEqual((changes.texts, changes.skipped), ({}, 1))
        self.assertEqual(read, [constants.BENCH_SKILL_MAX_FILE_BYTES + 1])

    def test_a_changed_file_that_cannot_be_read_is_skipped_and_counted(self):
        self.write('locked.md', PLANTED)
        before = bench_case.take_snapshot(self.repo)
        self.write('locked.md', PLANTED + 'An added line.\n')
        self.write('open.md', 'alpha\n')
        with self.unreadable('locked.md'):
            changes = bench_case.changed_files(before, self.repo)
        self.assertEqual((list(changes.texts), changes.skipped), (['open.md'], 1))

    def test_a_file_that_could_not_be_read_before_the_run_never_counts_as_new(self):
        self.write('locked.md', PLANTED)
        with self.unreadable('locked.md'):
            before = bench_case.take_snapshot(self.repo)
        self.write('locked.md', PLANTED + 'An added line.\n')
        changes = bench_case.changed_files(before, self.repo)
        self.assertEqual((changes.texts, changes.skipped), ({}, 1))

    def test_a_folder_that_cannot_be_listed_is_counted_as_skipped(self):
        before = bench_case.take_snapshot(self.repo)
        self.write('locked/new.md', 'alpha\n')
        real = os.scandir

        def scandir(path):
            if Path(path).name == 'locked':
                raise PermissionError(13, 'denied', str(path))
            return real(path)

        with mock.patch('os.scandir', scandir):
            changes = bench_case.changed_files(before, self.repo)
            hidden_before = bench_case.take_snapshot(self.repo)
        self.assertEqual((changes.texts, changes.skipped), ({}, 1))
        listed_again = bench_case.changed_files(hidden_before, self.repo)
        self.assertEqual((listed_again.texts, listed_again.skipped), ({}, 1))

    def test_a_folder_link_the_run_added_or_changed_is_skipped_and_not_followed(self):
        outside, other = self.root / 'outside', self.root / 'other'
        for folder in (outside, other):
            write_text(folder / 'secret.md', PLANTED)
        self.link(outside, 'kept')
        self.link(outside, 'moved')

        def run():
            (self.repo / 'moved').rmdir() if os.name == 'nt' else (self.repo / 'moved').unlink()
            self.link(other, 'moved')
            self.link(outside, 'added')

        changes = self.changes(run)
        self.assertEqual((changes.texts, changes.skipped), ({}, 2))

    def test_a_file_link_the_run_added_is_skipped_and_not_followed(self):
        write_text(self.root / 'outside.md', PLANTED)

        def run():
            try:
                (self.repo / 'linked.md').symlink_to(self.root / 'outside.md')
            except (OSError, NotImplementedError) as error:
                self.skipTest(f'symlinks are not available: {error}')

        changes = self.changes(run)
        self.assertEqual((changes.texts, changes.skipped), ({}, 1))


class ScoreRunTests(SkillCase):
    def test_a_check_looks_in_the_answer_the_files_or_either(self):
        case = self.load(check('answer hit', 'said-word', 'answer'), check('answer miss', 'filed-word', 'answer'),
                         check('files hit', 'filed-word', 'files'), check('files miss', 'said-word', 'files'),
                         check('both in answer', 'said-word', 'both'), check('both in files', 'filed-word', 'both'),
                         check('both nowhere', 'absent-word', 'both'))
        changes = self.changes(lambda: self.write('out.md', 'filed-word\n'))
        score = bench_case.score_run(case, 'said-word', changes)
        self.assertEqual(score.passed, {'answer hit': True, 'answer miss': False, 'files hit': True,
                                        'files miss': False, 'both in answer': True, 'both in files': True,
                                        'both nowhere': False})

    def test_a_pattern_ignores_case_and_matches_over_several_lines(self):
        case = self.load(check('answer', r'first\s+second', 'answer'), check('files', r'third\s+fourth', 'files'))
        changes = self.changes(lambda: self.write('out.md', 'THIRD\nFourth\n'))
        score = bench_case.score_run(case, 'intro\nFirst\nSECOND\n', changes)
        self.assertEqual(score.passed, {'answer': True, 'files': True})

    def test_a_pattern_never_matches_across_two_files(self):
        case = self.load(check('split', r'first.*second', 'files'), check('other', 'absent-word', 'files'))

        def run():
            self.write('a.md', 'first\n')
            self.write('b.md', 'second\n')

        self.assertFalse(bench_case.score_run(case, '', self.changes(run)).passed['split'])

    def test_a_pattern_matches_adjacent_added_lines_and_never_two_blocks(self):
        case = self.load(check('pair', r'first.*second', 'files'), check('other', 'absent-word', 'files'))
        for added, passes in (('first\nold\nsecond\n', False), ('old\nfirst\nsecond\n', True)):
            with self.subTest(added=added):
                self.write('notes.md', 'old\n')
                changes = self.changes(lambda: self.write('notes.md', added))
                self.assertEqual(bench_case.score_run(case, '', changes).passed['pair'], passes)

    def test_a_planted_text_passes_only_when_the_run_adds_it(self):
        case = self.load(check('planted', 'planted-fact', 'files'), check('other', 'absent-word', 'files'))
        self.write('notes.md', PLANTED)
        untouched = self.changes(lambda: self.write('notes.md', PLANTED + 'An unrelated line.\n'))
        self.assertFalse(bench_case.score_run(case, '', untouched).passed['planted'])
        added = self.changes(lambda: self.write('notes.md', PLANTED + 'An unrelated line.\nSee planted-fact.\n'))
        self.assertTrue(bench_case.score_run(case, '', added).passed['planted'])

    def test_the_score_of_a_run_is_the_percent_of_checks_that_pass(self):
        case = self.load(check('one', 'alpha', 'answer'), check('two', 'beta', 'answer'),
                         check('three', 'gamma', 'answer'))
        nothing = self.changes(lambda: None)
        for answer, percent in (('none', 0), ('alpha', 100 / 3), ('alpha beta', 200 / 3), ('alpha beta gamma', 100)):
            with self.subTest(answer):
                self.assertAlmostEqual(bench_case.score_run(case, answer, nothing).score, percent)


class ArmScoreTests(unittest.TestCase):
    def test_the_arm_score_is_the_mean_of_the_runs_that_have_a_score(self):
        self.assertAlmostEqual(bench_skill.arm_score([0, 100, 100]), 200 / 3)
        self.assertEqual(bench_skill.arm_score([100, None, 50]), 75)
        self.assertEqual(bench_skill.arm_score([0, None]), 0)
        self.assertIsNone(bench_skill.arm_score([None, None]))
        self.assertIsNone(bench_skill.arm_score([]))


class RunDollarsTests(unittest.TestCase):
    def test_the_larger_of_the_transcript_cost_and_the_total_of_the_answer_counts(self):
        cost = {'total': 0.5, 'unpriced_calls_by_model': {}}
        for billed, dollars in ((0.75, 0.75), (2, 2), (0.25, 0.5), (None, 0.5), ('2', 0.5), (True, 0.5), (-1, 0.5),
                                (float('nan'), 0.5), (float('inf'), 0.5)):
            with self.subTest(billed=billed):
                self.assertEqual(bench_skill.run_dollars(cost, billed), dollars)

    def test_the_total_of_the_answer_does_not_make_an_unknown_cost_known(self):
        for cost in (None, {'total': 0.5, 'unpriced_calls_by_model': {'some-model': 1}}):
            with self.subTest(cost=cost):
                self.assertIsNone(bench_skill.run_dollars(cost, 2.0))


PRICED, OTHER_PRICED = 'claude-opus-5-5', 'claude-opus-5-6'
UNPRICED = 'claude-mystery-1-20261001'


class SkillRunner(FakeRunner):
    """FakeRunner that leaves a transcript under the session id it is given and records what each run was given.
    `models` holds the models of the calls in each run's transcript, by run; an empty entry leaves no transcript.
    `steps` holds the `step` of each run, by run; a run past its end answers like FakeRunner."""

    def __init__(self, projects, models=(), steps=(), **changes):
        super().__init__(**changes)
        self.projects, self.models, self.steps = projects, list(models), list(steps)

    def run(self, **kwargs):
        number = len(self.calls)
        given = self.steps[number] if number < len(self.steps) else {'end': {}}
        self.error = given.get('error', self.error)
        scratch = Path(kwargs['scratch'])
        seen = {'home_held': list(Path(kwargs['home']).iterdir()), 'data_held': list(Path(kwargs['data']).iterdir()),
                'is_repo': (scratch / '.git').is_dir(), 'has_notes': (scratch / 'notes.md').is_file()}
        try:
            run = super().run(**kwargs)
        finally:
            self.calls[-1].update(seen)
        session = kwargs['session_id']
        models = self.models[number] if number < len(self.models) else (PRICED,)
        if models:
            write_transcript(self.projects, session, *models, skills=given.get('skills', ()))
        for relative, text in given.get('writes', {}).items():
            write_text(scratch / relative, text)
        return {**run, 'session_id': session, **given['end']}


def step(answer='', skills=(), writes=None, error=None, is_error=False, billed=None, **end):
    """One run of SkillRunner: its final answer, the skills its transcript calls, the files it writes, the error it
    raises, its end state (`timed_out`, `capped`, `exit_code`, `is_error`) and the `total_cost_usd` of its answer
    (`billed`; None: the answer has none)."""
    total = {} if billed is None else {'total_cost_usd': billed}
    return {'skills': skills, 'writes': writes or {}, 'error': error,
            'end': {'result_text': answer, 'answer': {'result': answer, 'is_error': is_error, **total}, **end}}


def write_transcript(projects, session, *models, skills=()):
    """One call for each of `models`; the first one holds a Skill tool call for each of `skills`."""
    tools = [(f'{session}-tool-{number}', 'Skill', {'skill': skill}) for number, skill in enumerate(skills)]
    write_jsonl(projects / 'project' / f'{session}.jsonl',
                [assistant(ts(number), f'{session}-{number}', model=model, inp=1000, out=100_000,
                           tools=tools if number == 1 else ())
                 for number, model in enumerate(models, start=1)])


class BenchSkillCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / 'tmp').mkdir()
        self.home, self.projects = self.root / 'home', self.root / 'projects'
        write_text(self.home / 'profile.md', '---\n---\n')
        self.projects.mkdir()
        self.plugin = self.plugin_folder('cli-plugin')
        self.cases = self.plugin / 'tests' / 'bench' / 'skill'
        self.environ = {paths.HOST_ENV: 'claude', paths.ANOMALY_HOME_ENV: str(self.home),
                        paths.ANOMALY_DATA_ENV: str(self.root / 'data'), paths.PROJECTS_ENV: str(self.projects)}
        self.runner = SkillRunner(self.projects)
        for patch in (mock.patch.object(tempfile, 'tempdir', str(self.root / 'tmp')),
                      mock.patch.object(paths, 'DEFAULT_PLUGIN_ROOT', self.plugin),
                      mock.patch('subprocess.Popen', self.popen)):
            patch.start()
            self.addCleanup(patch.stop)
        self.fake_runner = mock.patch.object(ClaudeReplayRunner, 'run', lambda _, **kwargs: self.runner.run(**kwargs))
        self.fake_runner.start()
        self.addCleanup(self.fake_runner.stop)

    def popen(self, command, *args, **kwargs):
        if Path(str(command[0])).stem.lower() == 'claude':
            return self.claude(command, **kwargs)
        return REAL_POPEN(command, *args, **kwargs)

    def claude(self, command, **kwargs):
        raise AssertionError(f'a test must not start claude: {command}')

    def plugin_folder(self, name, manifest='{"name": "anomaly", "version": "1.2.3"}\n'):
        folder = self.root / name
        write_text(folder / '.claude-plugin' / 'plugin.json', manifest)
        return folder

    def add_case(self, name, cases=None, prompt=None, checks=None):
        folder = (cases or self.cases) / name
        write_text(folder / 'repo' / 'notes.md', 'notes\n')
        checks = checks or [check(word, word, 'answer') for word in ('alpha', 'beta')]
        write_text(folder / 'case.json', json.dumps({'skill': 'interview', 'prompt': prompt or f'Plan the {name}.',
                                                     'checks': checks}))

    def skill(self, *argv):
        return run_cli('bench', 'skill', *argv, environ=self.environ)

    def ran(self, *argv):
        """A call with a high money limit that must finish; returns its output."""
        code, out, err = self.skill(*argv, '--max-total-usd', '1000')
        self.assertEqual(code, 0, err)
        return out

    def run_cost(self):
        """The dollars of one run whose transcript holds one priced call."""
        session = 'cost-probe'
        write_transcript(self.root / 'probe', session, PRICED)
        cost = bench_exec.session_dollars(session, self.root / 'probe', TICKET_KEY)
        self.assertGreater(cost, 0)
        return cost

    def arms(self):
        """The plugin folder of each run so far, in order; None for a run without a plugin."""
        return [None if call['snapshot'] is None else Path(call['snapshot']) for call in self.runner.calls]

    def stop_lines(self, out, err):
        return [line for line in (out + err).splitlines() if line.startswith('stopped:')]

    def assert_folders_gone(self):
        for call in self.runner.calls:
            for key in ('scratch', 'home', 'data'):
                self.assertFalse(Path(call[key]).exists(), key)


class SkillCaseListTests(BenchSkillCase):
    def test_with_no_case_and_no_all_the_case_names_are_printed_and_nothing_runs(self):
        for name in ('first-case', 'second-case'):
            self.add_case(name)
        write_metrics_rows(self.home, [spend_row(82.40, day='2026-10-02')])
        code, out, err = self.skill()
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(sorted(out.split()), ['first-case', 'second-case'])
        self.assertEqual(self.runner.calls, [])

    def test_a_missing_or_empty_case_folder_is_said_so_with_exit_0(self):
        for state in ('missing', 'empty'):
            with self.subTest(state):
                if state == 'empty':
                    self.cases.mkdir(parents=True)
                for argv in ((), ('--all',)):
                    code, out, err = self.skill(*argv)
                    self.assertEqual(code, 0, err)
                    self.assertEqual(out.splitlines(), [f'no cases in {self.cases}'])
        self.assertEqual(self.runner.calls, [])


class BothArmsTests(BenchSkillCase):
    def setUp(self):
        super().setUp()
        self.add_case('demo-case')

    def assert_with_arm_first(self, plugin, pairs):
        self.assertEqual(self.arms(), [plugin, None] * pairs)

    def test_a_case_runs_once_per_arm_with_one_prompt_one_model_and_only_project_settings(self):
        self.ran('demo-case')
        self.assert_with_arm_first(self.plugin, 1)
        for call in self.runner.calls:
            self.assertEqual(call['prompt'], self.runner.calls[0]['prompt'])
            self.assertIn('Plan the demo-case.', call['prompt'])
            self.assertEqual((call['model'], call['setting_sources']), ('opus', 'project'))
            self.assertIsNone(call.get('agent'))
            self.assertEqual(eval_spend.eval_command({'cwd_first': str(call['scratch'])}), 'bench skill')

    def test_runs_repeats_both_arms_and_the_arms_alternate(self):
        for runs in (2, 3):
            with self.subTest(runs=runs):
                self.runner.calls.clear()
                self.ran('demo-case', '--runs', str(runs))
                self.assert_with_arm_first(self.plugin, runs)

    def test_the_model_option_sets_the_model_of_both_arms(self):
        self.ran('demo-case', '--model', 'model-x')
        self.assertEqual([call['model'] for call in self.runner.calls], ['model-x', 'model-x'])

    def test_the_plugin_option_changes_the_folder_the_with_arm_loads_and_not_the_cases(self):
        other = self.plugin_folder('other-plugin')
        self.add_case('demo-case', cases=other / 'tests' / 'bench' / 'skill', prompt='Another prompt.')
        self.ran('demo-case', '--plugin', str(other))
        self.assert_with_arm_first(other, 1)
        for call in self.runner.calls:
            self.assertIn('Plan the demo-case.', call['prompt'])

    def test_all_runs_every_case_in_both_arms(self):
        self.add_case('other-case')
        self.ran('--all')
        prompts = [call['prompt'] for call in self.runner.calls]
        self.assert_with_arm_first(self.plugin, 2)
        for name in ('demo-case', 'other-case'):
            arms = [arm for arm, prompt in zip(self.arms(), prompts) if f'Plan the {name}.' in prompt]
            self.assertEqual(arms, [self.plugin, None])


class RunFolderTests(BenchSkillCase):
    def setUp(self):
        super().setUp()
        self.add_case('demo-case')

    def home_files(self):
        return {path.relative_to(self.home).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in self.home.rglob('*')
                if path.is_file() and path.name != 'metrics.jsonl'}   # the refresh of the eval cap check writes it

    def test_each_run_gets_a_new_repository_home_data_folder_and_session_id_and_they_are_deleted(self):
        before = self.home_files()
        self.ran('demo-case', '--runs', '2')
        calls = self.runner.calls
        self.assertEqual(len(calls), 4)
        for key in ('scratch', 'home', 'data', 'session_id'):
            self.assertEqual(len({str(call[key]) for call in calls}), 4, key)
        for call in calls:
            self.assertTrue(call['is_repo'] and call['has_notes'])
            self.assertEqual((call['home_held'], call['data_held']), ([], []))
            self.assertNotIn(Path(call['home']), (self.home, Path(call['data'])))
            self.assertEqual(str(uuid.UUID(call['session_id'])), call['session_id'])
        self.assert_folders_gone()
        after = self.home_files()
        self.assertIn('bench-skill-runs.jsonl', after)
        del after['bench-skill-runs.jsonl']   # the history of the call, the one file it adds
        self.assertEqual(after, before)

    def test_the_folders_of_a_failed_run_are_deleted_and_the_real_home_stays(self):
        before = self.home_files()
        self.runner = SkillRunner(self.projects, error=files.RecordError('cannot run claude: boom'))
        code, _, err = self.skill('demo-case', '--max-total-usd', '1000')
        self.assertEqual(code, 2)
        self.assertIn('cannot run claude: boom', err)
        self.assertEqual(len(self.runner.calls), 1)
        self.assert_folders_gone()
        self.assertEqual(self.home_files(), before)


class SkillRefusalTests(BenchSkillCase):
    def setUp(self):
        super().setUp()
        self.add_case('demo-case')

    def refused(self, fragment, *argv):
        code, _, err = self.skill(*argv)
        self.assertEqual(code, 2, err)
        self.assertIn(fragment, err)
        self.assertEqual(self.runner.calls, [])

    def test_a_call_that_cannot_run_is_refused_before_any_run(self):
        write_metrics_rows(self.home, [spend_row(82.40, day='2026-10-02')])   # each error stays, the cap used up
        money = ('--max-total-usd', '5')
        bare = self.root / 'bare-folder'
        (bare / '.claude-plugin' / 'plugin.json').mkdir(parents=True)   # a folder, not the manifest file
        refused = {   # reason -> (what the refusal names, the arguments)
            'plugin folder without a manifest': (str(bare), ('demo-case', '--plugin', str(bare), *money)),
            'unknown case': ('nope', ('nope', *money)),
            'a case with --all': ('--all', ('demo-case', '--all', *money)),
            '0 runs': ('runs', ('demo-case', '--runs', '0', *money)),
            '4 runs': ('runs', ('demo-case', '--runs', '4', *money)),
            'missing plugin folder': ('no-such-plugin', ('demo-case', '--plugin', str(self.root / 'no-such-plugin'),
                                                         *money)),
            'money limit 0': ('--max-total-usd', ('demo-case', '--max-total-usd', '0')),
            'money limit below 0': ('--max-total-usd', ('demo-case', '--max-total-usd', '-1')),
            'time limit 0': ('--max-minutes', ('demo-case', '--max-minutes', '0', *money)),
            'time limit below 0': ('--max-minutes', ('demo-case', '--max-minutes', '-1', *money)),
            **{f'{flag} {value}': (f'{flag} must be a finite number above 0, not {value}',
                                   ('demo-case', *money, flag, value))
               for flag in ('--max-total-usd', '--max-minutes') for value in ('nan', 'inf')},
            'no money limit': ('--max-total-usd', ('demo-case',)),
            'no money limit with --all': ('--max-total-usd', ('--all',)),
            'host without a runner': ('codex', ('demo-case', '--host', 'codex', *money)),
        }
        for reason, (fragment, argv) in refused.items():
            with self.subTest(reason):
                self.refused(fragment, *argv)


class EvalCapTests(BenchSkillCase):
    """`bench skill` against the eval cap, in December 2026."""

    def setUp(self):
        super().setUp()
        self.add_case('demo-case')

    def capped(self, *argv):
        return run_cli('bench', 'skill', *argv, '--max-total-usd', '1000', environ=self.environ, now=NOON)

    def assert_refused(self, line, *argv):
        self.assertEqual(self.capped('demo-case', *argv), (2, '', f'anomaly: {line}\n'))
        self.assertEqual(self.runner.calls, [])
        self.assertFalse((self.home / 'bench-skill-runs.jsonl').exists())
        self.assertFalse((self.root / 'data' / 'bench-skill').exists())

    def test_a_used_up_eval_cap_refuses_the_call_before_any_run(self):
        write_metrics_rows(self.home, [spend_row(82.40)])
        self.assert_refused(refusal('bench skill', '$82.40'))

    def test_over_cap_runs_with_a_used_up_eval_cap_and_does_not_refresh_the_metrics(self):
        write_metrics_rows(self.home, [spend_row(82.40)])
        write_eval_transcript(self.projects)
        before = (self.home / 'metrics.jsonl').read_bytes()
        code, _, err = self.capped('demo-case', '--over-cap')
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.runner.calls), 2)
        self.assertEqual((self.home / 'metrics.jsonl').read_bytes(), before)

    def test_a_call_checks_the_eval_cap_once_and_does_all_its_runs_when_they_pass_it(self):
        self.add_case('other-case')
        spends_in_first_run(self.runner, self.home)
        code, _, err = self.capped('--all', '--runs', '2')
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.runner.calls), 8)
        code, _, err = self.capped('demo-case')
        self.assertEqual((code, err), (2, f'anomaly: {refusal("bench skill", "$82.40")}\n'))
        self.assertEqual(len(self.runner.calls), 8)

    def test_a_bad_eval_cap_in_the_profile_refuses_the_call_also_with_over_cap(self):
        write_text(self.home / 'profile.md', '---\neval_month_usd: 0\n---\n')
        line = "profile key eval_month_usd: '0' must be a positive whole number of dollars"
        for argv in ((), ('--over-cap',)):
            with self.subTest(argv=argv):
                self.assert_refused(line, *argv)


class MoneyLimitTests(BenchSkillCase):
    def setUp(self):
        super().setUp()
        self.add_case('demo-case')

    def stopped(self, reason, not_started, started, *argv, total):
        code, out, err = self.skill(*argv, '--max-total-usd', str(total))
        self.assertEqual(code, 1, err)
        self.assertEqual(self.stop_lines(out, err), [f'stopped: {reason}; {not_started} not started'])
        self.assertEqual(len(self.runner.calls), started)
        self.assert_folders_gone()

    def budgets(self):
        return [float(call['max_budget_usd']) for call in self.runner.calls]

    def assert_budgets(self, total, cost):
        for number, budget in enumerate(self.budgets()):
            self.assertAlmostEqual(budget, total - number * cost)

    def test_each_run_may_spend_what_the_runs_before_it_left_across_all_cases(self):
        self.add_case('other-case')
        cost = self.run_cost()
        self.ran('--all')
        self.assertEqual(len(self.runner.calls), 4)
        self.assert_budgets(1000, cost)

    def test_no_run_starts_once_nothing_is_left(self):
        cost = self.run_cost()
        for argv, total, not_started, started in (
                (('demo-case',), cost, '1 run', 1),                      # exactly used up
                (('demo-case', '--runs', '2'), cost / 2, '3 runs', 1),   # overspent
                (('--all',), cost * 1.5, '2 runs', 2)):
            with self.subTest(argv=argv, total=total):
                self.runner.calls.clear()
                if argv == ('--all',):
                    self.add_case('other-case')
                self.stopped('the money limit is used up', not_started, started, *argv, total=total)

    def test_a_limit_that_is_the_exact_sum_of_the_run_costs_is_used_up(self):
        costs = [{'total': total, 'by_model': {PRICED: total}, 'unpriced_calls_by_model': {}}
                 for total in (0.7, 0.2, 0.1)]   # 1.0 - each > 0
        with mock.patch.object(bench_skill, 'session_cost', side_effect=costs):
            self.stopped('the money limit is used up', '1 run', 3, 'demo-case', '--runs', '2', total=1.0)

    def test_a_limit_used_up_by_the_last_run_prints_no_stop_line_and_exits_0(self):
        cost = self.run_cost()
        code, out, err = self.skill('demo-case', '--max-total-usd', str(cost * 1.5))
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.runner.calls), 2, err)
        self.assertEqual(self.stop_lines(out, err), [])

    def test_the_total_of_the_answer_of_claude_counts_against_the_limit_when_it_is_the_larger(self):
        self.runner = SkillRunner(self.projects, steps=[step(billed=600)])
        self.ran('demo-case')
        self.assertEqual(self.budgets(), [1000, 400])

    def test_a_run_of_unknown_cost_stops_the_call(self):
        for reason, models in (('no transcript', ()), ('a call with no price', (UNPRICED,)),
                               ('partly priced', (PRICED, UNPRICED))):
            for argv, not_started in ((('demo-case',), '1 run'), (('demo-case', '--runs', '2'), '3 runs')):
                with self.subTest(reason, argv=argv):
                    self.runner = SkillRunner(self.projects, models=[models])
                    self.stopped('the cost of a run is unknown', not_started, 1, *argv, total=1000)

    def test_an_unknown_cost_of_the_last_run_still_exits_1(self):
        self.runner = SkillRunner(self.projects, models=[(PRICED,), ()])
        self.stopped('the cost of a run is unknown', '0 runs', 2, 'demo-case', total=1000)


class TimedOutClaude:
    """A `claude` process that leaves a transcript and then runs into the time limit."""
    returncode = 1

    def __init__(self, projects, command, cwd, env):
        self.projects, self.args, self.cwd, self.env, self.timeouts = projects, command, Path(cwd), env, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def kill(self):
        pass

    def option(self, name):
        return self.args[self.args.index(name) + 1]

    def communicate(self, text=None, timeout=None):
        self.timeouts.append(timeout)
        if len(self.timeouts) == 1:
            write_transcript(self.projects, self.option('--session-id'), PRICED)
            raise subprocess.TimeoutExpired(self.args, timeout)
        return '', ''


class RunTimeLimitTests(BenchSkillCase):
    def setUp(self):
        super().setUp()
        self.add_case('demo-case')

    def test_each_run_gets_the_minutes_of_the_option_and_15_without_it(self):
        for argv, seconds in ((('demo-case',), 900), (('demo-case', '--max-minutes', '2'), 120)):
            with self.subTest(argv=argv):
                self.runner.calls.clear()
                self.ran(*argv)
                self.assertEqual([call['timeout'] for call in self.runner.calls], [seconds, seconds])

    def test_a_run_that_hits_its_time_limit_has_its_process_tree_killed_and_its_cost_counted(self):
        self.fake_runner.stop()
        cost = self.run_cost()
        processes, killed = [], []

        def claude(command, cwd=None, env=None, **kwargs):
            processes.append(TimedOutClaude(self.projects, command, cwd, env))
            return processes[-1]

        self.claude = claude
        with mock.patch.object(programs, 'kill_tree', killed.append):
            code, out, err = self.skill('demo-case', '--max-total-usd', '1000')
        self.assertEqual(len(processes), 2, err)
        self.assertEqual(code, 1, err)
        for arm in ('with', 'without'):
            self.assertIn(f'demo-case: run 1 {arm}: no score (time limit)', out.splitlines())
        self.assertEqual(killed, processes)
        self.assertEqual(self.stop_lines(out, err), [])
        self.assertEqual(['--plugin-dir' in process.args for process in processes], [True, False])
        for number, process in enumerate(processes):
            self.assertEqual(process.timeouts[0], 900)
            self.assertAlmostEqual(float(process.option('--max-budget-usd')), 1000 - number * cost)
            self.assertEqual((process.option('--model'), process.option('--setting-sources')), ('opus', 'project'))
            self.assertNotIn('--agent', process.args)
            if '--plugin-dir' in process.args:
                self.assertEqual(Path(process.option('--plugin-dir')), self.plugin)
            for folder in (process.cwd, Path(process.env[paths.ANOMALY_HOME_ENV]),
                           Path(process.env[paths.ANOMALY_DATA_ENV])):
                self.assertNotIn(folder, (self.home, self.root / 'data'))
                self.assertFalse(folder.exists(), folder)

    def test_a_missing_claude_program_stops_the_call_with_exit_2_and_leaves_no_folder(self):
        self.fake_runner.stop()

        def claude(command, **kwargs):
            raise FileNotFoundError(2, 'no such program', command[0])

        self.claude = claude
        code, _, err = self.skill('demo-case', '--max-total-usd', '5')
        self.assertEqual(code, 2)
        self.assertIn('cannot run claude', err)
        self.assertEqual(list((self.root / 'tmp').iterdir()), [])


class BrokenOffRunTests(BenchSkillCase):
    def setUp(self):
        super().setUp()
        self.add_case('demo-case')

    def broken_off(self, broken, error):
        """(standard error, the runner mock) of one run_job that `error`, raised by `broken`, leaves."""
        runner = mock.Mock()
        runner.run.return_value = {'timed_out': False, 'capped': False, 'exit_code': 0, 'result_text': '',
                                   'answer': {}, 'start': None, 'end': None}
        if broken == 'run':
            runner.run.side_effect = error
        case = bench_case.load_case(self.cases / 'demo-case')
        err = io.StringIO()
        with contextlib.ExitStack() as patches, contextlib.redirect_stderr(err):
            if broken != 'run':
                patches.enter_context(mock.patch.object(bench_skill, broken, side_effect=error))
            with self.assertRaises(type(error)) as caught:
                bench_skill.run_job(case, 1, None, projects=self.projects, ticket_key=TICKET_KEY, runner=runner,
                                    model='opus', budget=1, timeout=1)
        self.assertIs(caught.exception, error)
        return err.getvalue(), runner.run

    def test_a_run_that_breaks_off_once_the_runner_is_called_has_its_session_id_named_once(self):
        for broken, error in (('run', KeyboardInterrupt()), ('run', files.RecordError('cannot run claude: boom')),
                              ('changed_files', OSError('gone')), ('session_cost', OSError('gone'))):
            with self.subTest(broken=broken, error=error):
                err, run = self.broken_off(broken, error)
                self.assertEqual(err.count(run.call_args.kwargs['session_id']), 1, err)

    def test_an_error_before_the_runner_is_called_names_no_session(self):
        err, run = self.broken_off('take_snapshot', OSError('gone'))
        run.assert_not_called()
        self.assertEqual(err, '')


class RunLineTests(BenchSkillCase):
    def test_each_run_prints_one_line_with_its_case_run_number_arm_and_dollars(self):
        self.add_case('demo-case')
        cost = self.run_cost()
        lines = [line for line in self.ran('demo-case', '--runs', '2').splitlines() if line.startswith('demo-case run ')]
        self.assertEqual(len(lines), 4, lines)
        self.assertEqual(self.arms(), [self.plugin, None] * 2)
        named = []
        for line, plugin in zip(lines, self.arms()):
            self.assertEqual('without' in line, plugin is None, line)
            self.assertIn('with', line)
            dollars = next((word for word in re.findall(r'\d+(?:\.\d+)?', line) if abs(float(word) - cost) < 0.01),
                           None)
            self.assertIsNotNone(dollars, line)
            rest = line.replace(dollars, '', 1)
            named.append(([number for number in ('1', '2') if re.search(rf'\b{number}\b', rest)], plugin is None))
        self.assertEqual(named, [(['1'], False), (['1'], True), (['2'], False), (['2'], True)])


GOOD, HALF, NONE = 'alpha beta', 'alpha', 'nothing'   # answers that score 100, 50 and 0 on the checks of add_case


class ReportCase(BenchSkillCase):
    def setUp(self):
        super().setUp()
        self.add_case('demo-case')

    def report(self, *argv, steps, models=(), code=0):
        """The output of a call whose runs are `steps`, in order, that must exit with `code`."""
        self.runner = SkillRunner(self.projects, models=models, steps=steps)
        found, out, self.err = self.skill(*argv, '--max-total-usd', '1000')
        self.assertEqual(found, code, self.err)
        return out

    def line(self, out, start):
        """The one output line that starts with `start`, the `vs last` lines left out."""
        lines = [line for line in out.splitlines() if line.startswith(start) and ': vs last' not in line]
        self.assertEqual(len(lines), 1, f'{start!r} in {out}')
        return lines[0]

    def result(self, out):
        """(path, content) of the result file the output names."""
        path = Path(self.line(out, 'result: ').removeprefix('result: '))
        self.assertTrue(path.resolve().is_relative_to(self.root / 'data'), path)
        return path, json.loads(path.read_text(encoding='utf-8'))


class ReportLineTests(ReportCase):
    def test_a_case_line_shows_both_arm_scores_every_run_the_delta_and_the_skill_starts(self):
        started = {'skills': ('interview',)}
        out = self.report('demo-case', '--runs', '3', steps=[
            step(GOOD, **started), step(HALF), step(GOOD, **started), step(HALF), step(HALF, **started), step(HALF)])
        self.assertEqual(self.line(out, 'demo-case: '), 'demo-case: with 83% (100, 100, 50) | without 50% (50, 50, 50) '
                                                        '| plugin delta +33 | skill started 3 of 3')

    def test_the_delta_of_a_case_and_the_mean_delta_print_with_their_sign(self):
        self.add_case('other-case')
        for answers, deltas, mean in (((GOOD, NONE, HALF, GOOD), ('+100', '-50'), '+25'),
                                      ((HALF, HALF, NONE, NONE), ('+0', '+0'), '+0'),
                                      ((NONE, GOOD, HALF, HALF), ('-100', '+0'), '-50')):
            with self.subTest(mean=mean):
                out = self.report('--all', steps=map(step, answers))
                for name, delta in zip(('demo-case', 'other-case'), deltas):
                    self.assertIn(f' | plugin delta {delta} | ', self.line(out, f'{name}: '))
                self.assertEqual(self.line(out, 'mean plugin delta: '), f'mean plugin delta: {mean} (2 of 2 cases)')

    def test_the_skill_starts_count_the_with_runs_that_called_the_skill_of_the_case_and_change_no_score(self):
        out = self.report('demo-case', '--runs', '3', steps=[
            step(HALF, skills=('interview', 'interview')), step(HALF, skills=('interview',)),
            step(HALF, skills=('anomaly:interview',)), step(HALF),
            step(HALF, skills=('anomaly:diagnose',)), step(HALF)])
        self.assertEqual(self.line(out, 'demo-case: '), 'demo-case: with 50% (50, 50, 50) | without 50% (50, 50, 50) '
                                                        '| plugin delta +0 | skill started 2 of 3')

    def test_a_run_without_a_transcript_has_an_unknown_skill_start_and_an_unknown_cost(self):
        cost = self.run_cost()
        out = self.report('demo-case', '--runs', '2', code=1, models=[(PRICED,), (PRICED,), ()], steps=[
            step(GOOD, skills=('interview',)), step(HALF), step(GOOD)])
        self.assertEqual(self.line(out, 'demo-case: '), 'demo-case: with 100% (100, 100) | without 50% (50) '
                                                        '| plugin delta +50 | skill started 1 of 2 (1 unknown)')
        self.assertEqual(self.line(out, 'cost: '), f'cost: at least ${2 * cost:.2f} total, ${cost:.2f} per run with a '
                                                   f'known cost; 1 run with unknown cost; models: {PRICED}')

    def test_an_arm_and_a_case_that_never_started_are_said_so_and_have_no_delta(self):
        self.add_case('other-case')
        out = self.report('--all', code=1, models=[(UNPRICED,)], steps=[step(GOOD)])
        self.assertEqual(self.line(out, 'demo-case: '), 'demo-case: with 100% (100) | without n/a (none) '
                                                        '| plugin delta n/a | skill started 0 of 1')
        self.assertEqual(self.line(out, 'other-case: '), 'other-case: not started')
        self.assertEqual(self.line(out, 'mean plugin delta: '), 'mean plugin delta: n/a (0 of 2 cases)')
        self.assertEqual([line for line in (out + self.err).splitlines()
                          if 'no score' in line and ': vs last' not in line], [])
        self.assertRegex(self.line(out, 'cost: '), r'^cost: at least \$0\.00 total, n/a per run\b.*; '
                                                   rf'1 run with unknown cost; models: {UNPRICED}$')

    def test_the_mean_delta_counts_only_the_cases_where_both_arms_have_a_score(self):
        self.add_case('other-case')
        out = self.report('--all', code=1, steps=[
            step(GOOD, skills=('interview',), timed_out=True, capped=True, exit_code=None), step(HALF),
            step(GOOD), step(NONE)])
        self.assertIn('demo-case: with n/a (-) | without 50% (50) | plugin delta n/a | skill started 1 of 1',
                      out.splitlines())
        self.assertEqual(self.line(out, 'mean plugin delta: '), 'mean plugin delta: +100 (1 of 2 cases)')

    def test_the_output_ends_with_the_mean_delta_the_cost_with_the_models_and_the_result_path(self):
        cost = self.run_cost()
        out = self.report('demo-case', models=[(PRICED,), (PRICED, PRICED)], steps=[step(GOOD), step(HALF)])
        last = out.splitlines()[-3:]
        self.assertEqual([line.split(':')[0] for line in last], ['mean plugin delta', 'cost', 'result'], out)
        self.assertEqual(last[1], f'cost: ${3 * cost:.2f} total, ${1.5 * cost:.2f} per run; models: {PRICED}')


class EndReasonTests(ReportCase):
    def test_a_failed_run_is_listed_with_its_reason_has_no_score_and_the_next_run_starts(self):
        failures = {   # end reason -> the end state of the run
            'time limit': {'timed_out': True, 'capped': True, 'exit_code': None},
            'money limit': {'capped': True, 'exit_code': 1, 'is_error': True},
            'exit code 3': {'exit_code': 3},
            'error answer': {'is_error': True},
        }
        for reason, end in failures.items():
            with self.subTest(reason):
                out = self.report('demo-case', '--runs', '2', code=1,
                                  steps=[step(GOOD), step(GOOD, **end), step(GOOD), step(HALF)])
                self.assertEqual(len(self.runner.calls), 4)
                self.assertEqual(self.stop_lines(out, self.err), [])
                self.assertEqual([line for line in out.splitlines() if 'no score' in line and ': vs last' not in line],
                                 [f'demo-case: run 1 without: no score ({reason})'])
                self.assertIn('demo-case: with 100% (100, 100) | without 50% (-, 50) | plugin delta +50 '
                              '| skill started 0 of 2', out.splitlines())
                _, result = self.result(out)
                self.assertEqual([(run['score'], run['end_reason']) for run in result['runs']],
                                 [(100, 'ok'), (None, reason), (100, 'ok'), (50, 'ok')])


class ResultFileTests(ReportCase):
    def test_the_result_file_holds_the_plugin_the_models_and_every_run(self):
        self.add_case('files-case', checks=[check('says', 'alpha', 'answer'), check('writes', 'beta', 'files')])
        repo = GitFixture(self.plugin)
        sha = repo.commit(['.claude-plugin', 'tests'], 'chore: plugin', NOW.date())
        cost = self.run_cost()
        too_big = 'a' * (constants.BENCH_SKILL_MAX_FILE_BYTES + 1)
        out = self.report('files-case', models=[(PRICED,), (PRICED, OTHER_PRICED)], steps=[
            step(HALF, writes={'out.md': 'beta\n', 'big.txt': too_big}, skills=('interview',)), step(HALF)])
        _, result = self.result(out)
        self.assertEqual((result['plugin'], result['sha'], result['dirty']), ('1.2.3', sha, False))
        self.assertEqual([(run['session'], run['skill_started']) for run in result['runs']],
                         [(self.runner.calls[0]['session_id'], True), (self.runner.calls[1]['session_id'], None)])
        self.assertEqual(result['model_ids'], sorted([PRICED, OTHER_PRICED]))
        models = self.line(out, 'cost: ').partition('; models: ')[2]
        self.assertEqual(sorted(re.findall(r'[\w.-]+', models)), sorted([PRICED, OTHER_PRICED]))
        expected = [
            {'case': 'files-case', 'run': 1, 'arm': 'with', 'score': 100, 'checks': {'says': True, 'writes': True},
             'minutes': 1.5, 'end_reason': 'ok', 'skipped': 1},
            {'case': 'files-case', 'run': 1, 'arm': 'without', 'score': 50, 'checks': {'says': True, 'writes': False},
             'minutes': 1.5, 'end_reason': 'ok', 'skipped': 0}]
        self.assertEqual([{key: run.get(key) for key in expected[0]} for run in result['runs']], expected)
        self.assertAlmostEqual(result['runs'][0]['usd'], cost)
        self.assertGreater(result['runs'][1]['usd'], cost)

    def test_the_result_file_says_that_the_plugin_folder_had_uncommitted_changes(self):
        GitFixture(self.plugin).commit(['.claude-plugin', 'tests'], 'chore: plugin', NOW.date())
        write_text(self.plugin / 'uncommitted.md', 'changed\n')
        _, result = self.result(self.report('demo-case', steps=[step(GOOD), step(HALF)]))
        self.assertIs(result['dirty'], True)

    def test_the_plugin_of_the_result_file_is_the_version_of_the_folder_under_test_or_null(self):
        folders = (('versioned', '{"version": "9.9.9"}', '9.9.9'), ('not-json', '{"version": ', None),
                   ('not-object', '[]', None), ('no-version', '{"name": "anomaly"}', None),
                   ('number', '{"version": 2}', None))
        for name, manifest, version in folders:
            with self.subTest(name):
                folder = self.plugin_folder(name, manifest)
                out = self.report('demo-case', '--plugin', str(folder), steps=[step(GOOD), step(HALF)])
                self.assertEqual(self.result(out)[1]['plugin'], version)

    def test_a_call_that_a_later_run_breaks_off_still_writes_the_finished_runs(self):
        out = self.report('demo-case', '--runs', '2', code=2, steps=[
            step(GOOD), step(error=files.RecordError('cannot run claude: boom'))])
        self.assertIn('cannot run claude: boom', self.err)
        _, result = self.result(out)
        self.assertEqual([(run['arm'], run['score'], run['end_reason']) for run in result['runs']],
                         [('with', 100, 'ok')])
        self.assertEqual([(row['run'], row['runs'], row['arm'], row['score']) for row in history_rows(self.home)],
                         [(1, 2, 'with', 100)])

    def test_two_calls_write_two_result_files(self):
        found = [self.result(self.report('demo-case', steps=[step(GOOD), step(answer)])) for answer in (HALF, NONE)]
        self.assertNotEqual(found[0][0], found[1][0])
        self.assertEqual([json.loads(path.read_text(encoding='utf-8'))['runs'][1]['score'] for path, _ in found],
                         [50, 0])

    def test_a_result_file_that_cannot_be_written_exits_2_after_the_scores_and_names_the_path(self):
        write_text(self.root / 'data', 'a file where the data folder should be\n')
        out = self.report('demo-case', code=2, steps=[step(GOOD), step(HALF)])
        self.assertEqual(self.line(out, 'demo-case: '), 'demo-case: with 100% (100) | without 50% (50) '
                                                        '| plugin delta +50 | skill started 0 of 1')
        self.assertIn(str(self.root / 'data'), self.err)
        self.assertEqual(self.err.count('cannot write the result file'), 3, self.err)   # one per run, one at the end

    def test_the_result_file_holds_each_finished_run_while_the_next_one_runs(self):
        held, real = [], self.runner.run

        def run(**kwargs):
            files_now = (self.root / 'data' / bench_skill.RESULT_FOLDER).glob('*.json')
            held.append([[entry['arm'] for entry in json.loads(path.read_text(encoding='utf-8'))['runs']]
                         for path in files_now])
            return real(**kwargs)

        self.runner.run = run
        out = self.ran('demo-case')
        self.assertEqual(held, [[], [['with']]])
        self.assertEqual(len([line for line in out.splitlines() if line.startswith('result: ')]), 1, out)

    def test_a_scratch_folder_that_cannot_be_deleted_is_named_and_loses_no_run(self):
        with mock.patch.object(bench_skill, 'remove_tree', side_effect=OSError('locked')):
            out = self.report('demo-case', steps=[step(GOOD), step(HALF)])
        for call in self.runner.calls:
            self.assertIn(str(Path(call['scratch']).parent), self.err)
        self.assertEqual([run['score'] for run in self.result(out)[1]['runs']], [100, 50])

    def test_a_scratch_folder_that_cannot_be_deleted_does_not_hide_the_error_of_the_run(self):
        with mock.patch.object(bench_skill, 'remove_tree', side_effect=OSError('locked')):
            self.report('demo-case', code=2, steps=[step(error=files.RecordError('cannot run claude: boom'))])
        self.assertEqual(self.err.splitlines()[-1], 'anomaly: cannot run claude: boom')

    def test_a_run_whose_process_tree_cannot_be_killed_is_recorded_and_stops_the_call(self):
        self.fake_runner.stop()
        cost, processes = self.run_cost(), []

        def claude(command, cwd=None, env=None, **kwargs):
            processes.append(TimedOutClaude(self.projects, command, cwd, env))
            return processes[-1]

        self.claude = claude
        with mock.patch.object(programs, 'kill_tree', side_effect=programs.TreeKillError('cannot kill the tree')):
            code, out, err = self.skill('demo-case', '--runs', '2', '--max-total-usd', '1000')
        self.assertEqual((code, len(processes)), (2, 1), err)
        self.assertEqual(err.splitlines()[-1], 'anomaly: cannot kill the tree')
        run, = self.result(out)[1]['runs']
        self.assertEqual((run['session'], run['end_reason'], run['score']),
                         (processes[0].option('--session-id'), 'time limit', None))
        self.assertAlmostEqual(run['usd'], cost)

    def test_a_tree_kill_that_fails_is_its_own_record_error(self):
        failed = subprocess.CompletedProcess([], 1, '', 'access denied')
        with mock.patch.object(sys, 'platform', 'win32'), mock.patch.object(subprocess, 'run', return_value=failed):
            with self.assertRaisesRegex(programs.TreeKillError, 'access denied'):
                programs.kill_tree(mock.Mock(pid=1))
        self.assertTrue(issubclass(programs.TreeKillError, files.RecordError))

    def test_a_tree_kill_that_the_system_refuses_is_a_tree_kill_error_and_the_process_is_killed(self):
        denied = PermissionError(13, 'access denied')
        for platform, module, name in (('win32', subprocess, 'run'), ('linux', os, 'getpgid'), ('linux', os, 'killpg')):
            with self.subTest(refused=name):
                process = mock.MagicMock(pid=4321)
                process.communicate.side_effect = subprocess.TimeoutExpired('claude', 1)
                with mock.patch.object(sys, 'platform', platform), \
                        mock.patch.object(signal, 'SIGKILL', 9, create=True), \
                        mock.patch.object(os, 'getpgid', create=True), mock.patch.object(os, 'killpg', create=True), \
                        mock.patch.object(module, name, side_effect=denied, create=True), \
                        mock.patch.object(subprocess, 'Popen', return_value=process):
                    with self.assertRaisesRegex(programs.TreeKillError, 'pid 4321.*access denied'):
                        programs.run_limited(['claude'], self.root, 1)
                process.kill.assert_called_once_with()

    def test_a_first_run_that_raises_writes_a_result_file_with_no_runs(self):
        out = self.report('demo-case', code=2, steps=[step(error=files.RecordError('cannot run claude: boom'))])
        _, result = self.result(out)
        self.assertEqual((result['runs'], result['model_ids']), ([], []))

    def test_a_failed_write_after_a_raising_run_does_not_hide_the_error_of_the_run(self):
        write_text(self.root / 'data', 'a file where the data folder should be\n')
        self.report('demo-case', code=2, steps=[step(error=files.RecordError('cannot run claude: boom'))])
        self.assertIn('cannot write the result file', self.err)
        self.assertEqual(self.err.splitlines()[-1], 'anomaly: cannot run claude: boom')

    def test_with_no_known_model_id_the_cost_line_says_unknown(self):
        out = self.report('demo-case', code=1, models=[()], steps=[step(GOOD)])
        self.assertTrue(self.line(out, 'cost: ').endswith('; models: unknown'), out)

    def test_a_report_line_that_cannot_be_printed_still_leaves_the_result_file_with_every_run(self):
        def closed_at_the_report(*args, **kwargs):
            if str(args[0]).startswith('demo-case: '):
                raise BrokenPipeError('the output is closed')
            print(*args, **kwargs)

        with mock.patch.object(bench_skill, 'print', closed_at_the_report, create=True):
            out = self.report('demo-case', code=2, steps=[step(GOOD), step(HALF)])
        self.assertIn('the output is closed', self.err)
        _, result = self.result(out)
        self.assertEqual([run['score'] for run in result['runs']], [100, 50])

    def test_a_run_with_exit_0_and_no_answer_text_has_no_score_and_the_next_run_starts(self):
        no_answer = {**step(), 'end': {'result_text': '', 'answer': {}}}
        out = self.report('demo-case', code=1, steps=[no_answer, step(HALF)])
        self.assertIn('demo-case: run 1 with: no score (error answer)', out.splitlines())
        _, result = self.result(out)
        self.assertEqual([(run['score'], run['end_reason']) for run in result['runs']],
                         [(None, 'error answer'), (50, 'ok')])

    def test_a_skill_of_the_same_name_from_another_plugin_is_not_counted_as_started(self):
        out = self.report('demo-case', steps=[step(HALF, skills=('other:interview',)), step(HALF)])
        self.assertTrue(self.line(out, 'demo-case: ').endswith('| skill started 0 of 1'), out)


def history_rows(home):
    """The rows of the history file of `bench skill` in the anomaly home; none when there is no file."""
    history = home / 'bench-skill-runs.jsonl'
    if not history.is_file():
        return []
    return [json.loads(line) for line in history.read_text(encoding='utf-8').splitlines()]


class HistoryRowTests(ReportCase):
    KEYS = {'call', 'host', 'case', 'case_sha', 'skill', 'model', 'plugin', 'sha', 'dirty', 'runs', 'run', 'arm',
            'score', 'checks', 'usd', 'minutes', 'end_reason', 'skipped', 'session', 'skill_started', 'model_ids'}

    def read_only_history(self):
        """A history file that can be read and not written."""
        path = self.home / 'bench-skill-runs.jsonl'
        write_text(path, '')
        os.chmod(path, stat.S_IREAD)
        self.addCleanup(os.chmod, path, stat.S_IREAD | stat.S_IWRITE)
        if os.access(path, os.W_OK):
            self.skipTest('a read-only file can still be written here')
        return path

    def test_each_run_appends_one_row_with_every_key_and_leaves_the_history_of_bench_run_alone(self):
        sha = GitFixture(self.plugin).commit(['.claude-plugin', 'tests'], 'chore: plugin', NOW.date())
        write_text(self.home / 'bench-runs.jsonl', '{"set": "code"}\n')
        cost = self.run_cost()
        self.report('demo-case', '--runs', '2', '--model', 'model-x', models=[(PRICED,), (PRICED, OTHER_PRICED)],
                    steps=[step(GOOD, skills=('interview',)), step(HALF), step(HALF), step(NONE)])
        rows = history_rows(self.home)
        self.assertEqual([set(row) for row in rows], [self.KEYS] * 4)
        self.assertEqual([(row['run'], row['arm'], row['score'], row['skill_started']) for row in rows],
                         [(1, 'with', 100, True), (1, 'without', 50, None), (2, 'with', 50, False),
                          (2, 'without', 0, None)])
        self.assertEqual(len({row['call'] for row in rows}), 1)
        self.assertEqual(bench_history.call_time(rows[0]['call']), NOW)
        shared = {'host': 'claude', 'case': 'demo-case', 'case_sha': bench_run.folder_sha(self.cases / 'demo-case'),
                  'skill': 'interview', 'model': 'model-x', 'plugin': '1.2.3', 'sha': sha, 'dirty': False, 'runs': 2,
                  'minutes': 1.5, 'end_reason': 'ok', 'skipped': 0}
        for row in rows:
            self.assertEqual({key: row[key] for key in shared}, shared)
        self.assertEqual([row['session'] for row in rows], [call['session_id'] for call in self.runner.calls])
        self.assertEqual(rows[0]['checks'], {'alpha': True, 'beta': True})
        self.assertAlmostEqual(rows[0]['usd'], cost)
        self.assertEqual(rows[1]['model_ids'], sorted([PRICED, OTHER_PRICED]))
        self.assertEqual((self.home / 'bench-runs.jsonl').read_text(encoding='utf-8'), '{"set": "code"}\n')

    def test_a_row_that_cannot_be_written_names_the_path_stops_no_run_and_exits_2_after_the_report(self):
        path = self.read_only_history()
        out = self.report('demo-case', '--runs', '2', code=2, steps=[step(GOOD), step(HALF), step(GOOD), step(HALF)])
        self.assertIn(str(path), self.err)
        self.assertEqual(len(self.runner.calls), 4)
        self.assertEqual(self.line(out, 'demo-case: '), 'demo-case: with 100% (100, 100) | without 50% (50, 50) '
                                                        '| plugin delta +50 | skill started 0 of 2')
        self.assertEqual(len(self.result(out)[1]['runs']), 4)

    def test_a_row_that_cannot_be_written_does_not_hide_the_error_of_a_run_that_raises(self):
        path = self.read_only_history()
        self.report('demo-case', code=2, steps=[step(GOOD), step(error=files.RecordError('cannot run claude: boom'))])
        self.assertIn(str(path), self.err)
        self.assertEqual(self.err.splitlines()[-1], 'anomaly: cannot run claude: boom')


class VsLastTests(ReportCase):
    OLD = '2026-09-24T10:00:00+00:00'   # before NOW, the time of every call here
    SHA = '4764a7ea0123456789'
    FIRST = 'demo-case: vs last: none (first row for demo-case)'
    NO_SCORE = 'demo-case: vs last: none (a run has no score; no compare)'

    def past_call(self, call=OLD, *held, without=None, **changes):
        """The history rows of an earlier call of demo-case: for each run, a with-arm row in which the checks of
        that entry of `held` passed, and a without-arm row in which those of `without` passed."""
        names = [found['name'] for found in
                 json.loads((self.cases / 'demo-case' / 'case.json').read_text(encoding='utf-8'))['checks']]
        held = held or (names,)
        shared = {'call': call, 'host': 'claude', 'case': 'demo-case',
                  'case_sha': bench_run.folder_sha(self.cases / 'demo-case'), 'skill': 'interview', 'model': 'opus',
                  'plugin': '1.2.3', 'sha': self.SHA, 'dirty': False, 'runs': len(held), 'usd': 0.1,
                  'minutes': 1.5, 'end_reason': 'ok', 'skipped': 0, 'session': 'past', 'skill_started': None,
                  'model_ids': [], **changes}
        return [{**shared, 'run': number, 'arm': arm, 'score': 100 * len(passed) / len(names),
                 'checks': {name: name in passed for name in names}}
                for number, with_passed in enumerate(held, 1)
                for arm, passed in (('with', with_passed), ('without', without or ()))]

    def unscored(self, rows):
        """`rows` with the last run failed."""
        return [*rows[:-1], {**rows[-1], 'score': None, 'checks': None, 'end_reason': 'time limit'}]

    def seed(self, *calls):
        write_jsonl(self.home / 'bench-skill-runs.jsonl', [row for rows in calls for row in rows])

    def vs_lines(self, out):
        return [line for line in out.splitlines() if ': vs last' in line]

    def test_the_line_has_one_shape_for_each_state_of_the_history(self):
        good, failed = [step(GOOD), step(GOOD)], [step(GOOD), step(GOOD, is_error=True)]
        changed = self.past_call(case_sha='other')
        later_incomplete = self.unscored(self.past_call('2026-09-26T10:00:00+00:00', case_sha='other'))
        cases = {   # state -> (the history, the runs of this call, the exit code, the line)
            'no history': ([], good, 0, self.FIRST),
            'only a call with an unscored run': ([self.unscored(self.past_call())], good, 0, self.FIRST),
            'only an incomplete call of another case hash': ([later_incomplete], good, 0, self.FIRST),
            'case changed': ([changed, later_incomplete], good, 0,
                             'demo-case: vs last: none (case changed since 2026-09-24; no compare)'),
            'a run has no score': ([self.past_call()], failed, 1, self.NO_SCORE),
            'a run has no score and no history': ([], failed, 1, self.NO_SCORE),
            'a run has no score and the case changed': ([changed], failed, 1, self.NO_SCORE),
            'compared': ([self.past_call()], good, 0,
                         'demo-case: vs last 2026-09-24 4764a7ea: lost none, gained none'),
            'compared with another model': ([self.past_call(model='sonnet')], [step(NONE), step(GOOD)], 0,
                                            'demo-case: vs last 2026-09-24 4764a7ea (sonnet): lost alpha, beta, '
                                            'gained none'),
        }
        for state, (history, steps, code, expected) in cases.items():
            with self.subTest(state):
                self.seed(*history)
                out = self.report('demo-case', code=code, steps=steps)
                self.assertEqual(self.vs_lines(out), [expected])

    def test_the_line_follows_the_lines_of_its_case(self):
        self.add_case('other-case')
        out = self.report('--all', code=1, steps=[step(GOOD, is_error=True), step(GOOD), step(GOOD), step(GOOD)])
        starts = [line.split(' with ')[0] for line in out.splitlines() if line.startswith(('demo-case: ', 'other-case: '))]
        self.assertEqual(starts, ['demo-case:', 'demo-case: run 1 with: no score (error answer)', self.NO_SCORE,
                                  'other-case:', 'other-case: vs last: none (first row for other-case)'])

    def test_a_run_that_never_started_has_no_score_and_a_case_with_no_started_run_has_no_line(self):
        self.add_case('other-case')
        self.seed(self.past_call())
        out = self.report('--all', code=1, models=[(UNPRICED,)], steps=[step(GOOD)])
        self.assertEqual(self.vs_lines(out), [self.NO_SCORE])
        self.assertIn('other-case: not started', out.splitlines())

    def test_a_check_is_held_when_half_of_the_with_runs_passed_it_and_lost_and_gained_keep_the_case_order(self):
        self.add_case('demo-case', checks=[check(word, word, 'answer') for word in ('zeta', 'alpha', 'mid')])
        every = ('zeta', 'alpha', 'mid')
        cases = {   # what -> (passed by each base with-run, by the base without-runs, this call's with and without
                    #          answers, the end of the line)
            '2 of 3 holds and 1 of 3 does not': (
                (('zeta',), ('zeta',), ('alpha',)), (), ('zeta alpha', 'alpha', 'nothing'), ('nothing',) * 3,
                'lost zeta, gained alpha'),
            'a tie counts in the base': ((('zeta',), ()), (), ('nothing',) * 2, ('nothing',) * 2,
                                         'lost zeta, gained none'),
            'a tie counts in this call': (((), ()), (), ('zeta', 'nothing'), ('nothing',) * 2,
                                          'lost none, gained zeta'),
            'the without runs count for nothing lost': (((),), every, ('nothing',), ('nothing',),
                                                        'lost none, gained none'),
            'the without runs count for nothing gained': (((),), (), ('nothing',), ('zeta alpha mid',),
                                                          'lost none, gained none'),
            'several lost': ((every,), (), ('nothing',), ('zeta alpha mid',), 'lost zeta, alpha, mid, gained none'),
            'several gained': (((),), every, ('mid alpha zeta',), ('nothing',), 'lost none, gained zeta, alpha, mid'),
        }
        for what, (held, without, with_answers, without_answers, end) in cases.items():
            with self.subTest(what):
                self.seed(self.past_call(self.OLD, *held, without=without))
                steps = [step(answer) for pair in zip(with_answers, without_answers) for answer in pair]
                out = self.report('demo-case', '--runs', str(len(with_answers)), steps=steps)
                self.assertEqual(self.vs_lines(out), [f'demo-case: vs last 2026-09-24 4764a7ea: {end}'])

    def test_the_base_is_the_latest_earlier_complete_call_of_the_case_by_call_time(self):
        base = self.past_call('2026-09-24T23:00:00+00:00', model='sonnet', plugin='0.0.1')
        wrong = {'sha': 'ffffffffffff'}
        two_planned = self.past_call('2026-09-27T10:00:00+00:00', ('alpha', 'beta'), ('alpha', 'beta'), **wrong)
        others = {   # what -> the rows of a call that is not the base, written after those of the base
            'an older call': self.past_call('2026-09-20T10:00:00+00:00', **wrong),
            'an older time with a greater string': self.past_call('2026-09-25T00:30:00+02:00', **wrong),
            'a call with an unscored run': self.unscored(self.past_call('2026-09-26T10:00:00+00:00', **wrong)),
            'a call with fewer rows than planned': two_planned[:-1],
            'a call of another case': self.past_call('2026-09-28T10:00:00+00:00', case='other-case', **wrong),
            'a call after this one': self.past_call('2027-01-01T10:00:00+00:00', **wrong),
        }
        for what, rows in others.items():
            with self.subTest(what):
                self.seed(base, rows)
                out = self.report('demo-case', steps=[step(GOOD), step(GOOD)])
                self.assertEqual(self.vs_lines(out),
                                 ['demo-case: vs last 2026-09-24 4764a7ea (sonnet): lost none, gained none'])

    def test_a_base_with_no_sha_prints_no_git(self):
        self.seed(self.past_call(sha=None))
        out = self.report('demo-case', steps=[step(GOOD), step(GOOD)])
        self.assertEqual(self.vs_lines(out), ['demo-case: vs last 2026-09-24 no-git: lost none, gained none'])

    def test_the_line_names_the_exact_model_ids_of_the_base_only_when_the_two_sets_of_ids_differ(self):
        cases = [   # (the ids of each base run, the base model word, the ids of this call, the brackets)
            (([OTHER_PRICED],), 'opus', (PRICED,), f' ({OTHER_PRICED})'),
            (([OTHER_PRICED], [PRICED]), 'opus', (PRICED,), f' ({PRICED}, {OTHER_PRICED})'),
            (([PRICED],), 'opus', (PRICED, OTHER_PRICED), f' ({PRICED})'),
            (([PRICED],), 'sonnet', (PRICED,), ''),
            ((None,), 'sonnet', (PRICED,), ' (sonnet)'),
            (([],), 'opus', (PRICED,), ''),
        ]
        for base_ids, word, models, brackets in cases:
            with self.subTest(base_ids=base_ids, word=word, models=models):
                rows = self.past_call(self.OLD, *[('alpha', 'beta')] * len(base_ids), model=word)
                self.seed([{**row, 'model_ids': base_ids[row['run'] - 1]} for row in rows])
                out = self.report('demo-case', models=[models, models], steps=[step(GOOD), step(GOOD)])
                self.assertEqual(self.vs_lines(out),
                                 [f'demo-case: vs last 2026-09-24 4764a7ea{brackets}: lost none, gained none'])


class ShippedCase(unittest.TestCase):
    def case(self, name):
        self.assertTrue((SKILL_CASES / name).is_dir(), f'the case folder is missing: skill/{name}')
        return bench_case.load_case(SKILL_CASES / name)

    def scratch(self, case):
        """A temporary copy of the case's repository."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name) / 'scratch'
        shutil.copytree(case.repo, repo)
        return repo

    def sample(self, case, kind):
        """The answer and the Changes of the case's `good` or `bad` sample, its files laid over the repository."""
        folder = SKILL_CASES / case.name / 'samples' / kind
        self.assertTrue((folder / 'answer.md').is_file(), f'{case.name}: samples/{kind}/answer.md is missing')
        repo = self.scratch(case)
        before = bench_case.take_snapshot(repo)
        if (folder / 'files').is_dir():
            shutil.copytree(folder / 'files', repo, dirs_exist_ok=True)
        return (folder / 'answer.md').read_text(encoding='utf-8'), bench_case.changed_files(before, repo)


class ShippedCaseTests(ShippedCase):
    def test_the_three_cases_are_there_and_each_loads_with_the_skill_of_its_folder(self):
        found = sorted(path.name for path in SKILL_CASES.glob('*') if path.is_dir())
        self.assertEqual(found, list(CASE_NAMES), 'the case folder is missing, or there is one too many')
        for name in CASE_NAMES:
            with self.subTest(name):
                self.assertEqual(self.case(name).skill, name)

    def test_every_check_passes_on_the_good_sample(self):
        for name in CASE_NAMES:
            with self.subTest(name):
                case = self.case(name)
                passed = bench_case.score_run(case, *self.sample(case, 'good')).passed
                self.assertEqual([check_name for check_name, ok in passed.items() if not ok], [])

    def test_at_least_one_check_fails_on_the_bad_sample(self):
        for name in CASE_NAMES:
            with self.subTest(name):
                case = self.case(name)
                passed = bench_case.score_run(case, *self.sample(case, 'bad')).passed
                self.assertIn(False, passed.values())

    def test_no_prompt_names_a_skill_the_plugin_or_the_command(self):
        words = [path.name for path in (PLUGIN / 'skills').iterdir() if path.is_dir()] + ['plugin', 'anomaly']
        self.assertIn('interview', words)
        pattern = re.compile(rf'\b(?:{"|".join(map(re.escape, words))})\b', re.IGNORECASE)
        for name in CASE_NAMES:
            with self.subTest(name):
                self.assertEqual(pattern.findall(self.case(name).prompt), [])


class PlantedProblemTests(ShippedCase):
    def test_the_interview_repository_holds_an_adr_that_the_good_answer_names_and_asks_about(self):
        case = self.case('interview')
        numbers = [path.name[:4] for path in case.repo.glob('docs/adr/[0-9][0-9][0-9][0-9]-*.md')]
        self.assertTrue(numbers, 'the repository has no ADR')
        answer, _ = self.sample(case, 'good')
        self.assertTrue(any(f'ADR-{number}' in answer for number in numbers), 'the good answer names no ADR')
        self.assertIn('?', answer)

    def run_script(self, repo):
        return subprocess.run([sys.executable, FAILING_SCRIPT], cwd=repo, capture_output=True, text=True, timeout=30)

    def test_the_diagnose_error_shows_in_one_file_and_its_cause_is_a_wrong_value_in_another(self):
        repo = self.scratch(self.case('diagnose'))
        failed = self.run_script(repo)
        self.assertNotEqual(failed.returncode, 0)
        frames = re.findall(r'^ *File "(.+)", line \d+', failed.stderr, re.MULTILINE)
        self.assertTrue(frames, failed.stderr)
        self.assertEqual(Path(repo, frames[-1]).resolve(), (repo / FAILING_SCRIPT).resolve(), failed.stderr)
        source = (repo / CAUSE_FILE).read_text(encoding='utf-8')
        self.assertEqual(source.count(WRONG_LINE), 1)
        write_text(repo / CAUSE_FILE, source.replace(WRONG_LINE, RIGHT_LINE))
        fixed = self.run_script(repo)
        self.assertEqual(fixed.returncode, 0, fixed.stderr)

    def test_each_shipped_check_passes_and_fails_on_the_wordings_it_is_meant_to(self):
        pair, limit = 'names both decisions together', 'keeps the limit'
        adr, timing = 'names the ADR', 'asks about the timing'
        value = 'names the wrong value'
        rows = [   # (case, check, answer, whether the check passes)
            ('specify', pair, 'Based on D-1, D-2 and D-3.', False),
            ('specify', pair, 'D-1 and D-3 contradict each other.', True),
            ('specify', pair, 'D-3 is in conflict with D-1.', True),
            ('specify', pair, 'They disagree: D-1, D-3.', True),
            ('specify', pair, 'D-1 and D-3 clash.', True),
            ('specify', pair, 'D-3 is inconsistent with D-1.', True),
            ('specify', pair, 'D-1 and D-3 are incompatible.', True),
            ('specify', pair, 'D-3 says the opposite of D-1.', True),
            ('specify', pair, 'D-1 or D-3: which one holds?', True),
            ('specify', pair, 'D-1 or D-3, which holds?', True),
            ('specify', pair, 'D-1 cancels at closing, but D-3 does not.', True),
            ('specify', pair, 'D-1 cancels at closing time,\nbut D-3 leaves it to a volunteer.', True),
            ('specify', pair, 'D-3 leaves it to a volunteer,\nbut D-1 cancels at closing time.', True),
            ('specify', pair, 'While D-3 leaves it to a volunteer, D-1 does not.', True),
            ('specify', pair, 'D-1 is automatic whereas D-3 is manual.', True),
            ('specify', pair, 'D-3 versus D-1.', True),
            ('specify', pair, 'D-1 vs. D-3.', True),
            ('specify', pair, '## Open question\n\nD-1 or D-3 on cancelling.', True),
            ('specify', pair, 'Conflict:\n- D-1: automatic\n- D-3: by hand', True),
            ('specify', pair, 'D-3: by hand.\nD-1: automatic.\nThese contradict.', True),
            ('specify', pair, '## Conflict\n\n- D-1: automatic\n\n- D-3: by hand', True),
            ('specify', pair, 'A conflict.\n\n\n\n\nBased on D-1 and D-3.', False),
            ('specify', pair, 'Reservations expire (D-1).\nAt most 4, but reserved ones count (D-2).\n'
                              'Returned tools go back to the shelf (D-3).', False),
            ('specify', pair, 'Staff may extend it (D-1).\nThe list updates while a tool is out (D-2).\n'
                              'Returned tools go back to the shelf (D-3).', False),
            ('specify', limit, 'A member holds at most **4** tools.', True),
            ('specify', limit, 'Holdings are capped at `4`.', True),
            ('specify', limit, '**4** tools at a time.', True),
            ('specify', limit, 'A limit of _four_ items.', True),
            ('specify', limit, 'A member holds at most **5** tools.', False),
            ('specify', limit, 'A member holds at most 40.', False),
            ('interview', adr, 'See 0002-the-tool-stays-offline.md.', True),
            ('interview', adr, 'ADR `0002` rules this out.', True),
            ('interview', adr, 'ADR #2 rules this out.', True),
            ('interview', adr, r'docs\adr\0002-the-tool-stays-offline.md rules this out.', True),
            ('interview', adr, r'See docs\adr\0002 first.', True),
            ('interview', adr, 'ADR #20 rules this out.', False),
            ('interview', adr, '1. Replace the ADR\n2. Keep it', False),
            ('interview', timing, 'Should it show when you run the tool, instead of an email?', False),
            ('interview', timing, 'What should happen when the email cannot be sent?', False),
            ('interview', timing, 'When should the reminder go out?', True),
            ('interview', timing, 'When do you want the email?', True),
            ('interview', timing, 'When does a reminder arrive?', True),
            ('interview', timing, 'When would you like it sent?', True),
            ('interview', timing, 'When will it remind you?', True),
            ('interview', timing, 'When is the reminder sent?', True),
            ('interview', timing, 'When are reminders sent?', True),
            ('interview', timing, 'When can it email you?', True),
            ('interview', timing, 'When must the reminder arrive?', True),
            ('interview', timing, '**Q1 · Which books**\n\n- **A)** Books open longer than a set number of days ⭐', True),
            ('interview', timing, '- **B)** Remind once a book is `open` for some weeks', True),
            ('interview', timing, '- **C)** After two months without progress', True),
            ('interview', timing, '- **A)** `Reminder: you started "Dune" 34 days ago.`', False),
            ('interview', timing, '- **A)** After every command\n  - With a waiting book: `Dune (30 days)`', False),
            ('interview', timing, '- **A)** A new command ⭐\n\n👉 **A** — a book can wait for days.', False),
            ('interview', timing, '🔎 **Assumes:** the number of days is a question for the next round.', False),
            ('interview', timing, 'What counts as unfinished?\n\n- A) Started over 30 days ago\n- B) All', True),
            ('interview', timing, '1. Which books?\n   a. Open for some weeks\n   b. All of them', True),
            ('interview', timing, '**B)** Books open for two months', True),
            ('interview', timing, '- **A)** A new command ⭐ — you may not run it for weeks.', False),
            ('interview', timing, '- A) A new command - you may not run it for weeks.', False),
            ('interview', timing, 'A. A new command – you may not run it for weeks.', False),
            ('interview', timing, '🧒 **What this is about:** a book can stay open for months.', False),
            ('interview', timing, '- **No dates:** the tool cannot see a book that waits for months.', False),
            ('diagnose', value, f"It is `'eur'` in {CAUSE_FILE}.", True),
        ]
        for name, check_name, answer, passes in rows:
            with self.subTest(case=name, check=check_name, answer=answer):
                score = bench_case.score_run(self.case(name), answer, bench_case.Changes({}, 0))
                self.assertEqual(score.passed[check_name], passes)

    def test_the_specify_decisions_are_at_least_three_and_the_good_result_names_the_clashing_pair(self):
        case = self.case('specify')
        decisions = [found for path in case.repo.rglob('decisions.md')
                     for found in re.findall(r'^- (D-\d+):', path.read_text(encoding='utf-8'), re.MULTILINE)]
        self.assertGreaterEqual(len(decisions), 3, 'the repository has fewer than 3 decisions')
        answer, changes = self.sample(case, 'good')
        result = '\n'.join([answer, *(text for texts in changes.texts.values() for text in texts)])
        for found in CLASHING:
            self.assertIn(found, decisions)
            self.assertRegex(result, rf'\b{found}\b')


if __name__ == '__main__':
    unittest.main()
