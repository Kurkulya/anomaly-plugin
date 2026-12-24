"""The skill eval cases: reading a case folder, finding the files a run added or changed, scoring the answer and
those files against the checks, and the mean of an arm; over case folders and scratch repositories written here.
Also the shipped case folders under tests/bench/skill/: they load, their good and bad samples score as meant,
their checks pass and fail on a table of answers, their prompts name no skill and no plugin, and each
repository holds its planted problem."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import anomaly_loop.bench_skill as bench_skill
from anomaly_loop import constants, files
from tests.fixtures import BENCH, PLUGIN, write_text
from tests.test_bench import make_link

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
        return bench_skill.load_case(self.write_case(json.dumps(case_data(*checks))))

    def write(self, relative, text):
        write_text(self.repo / relative, text)

    def changes(self, run):
        """The changed files of a run, `run` being what it does to the scratch repository."""
        before = bench_skill.take_snapshot(self.repo)
        run()
        return bench_skill.changed_files(before, self.repo)


class LoadCaseTests(SkillCase):
    def test_a_case_holds_its_name_skill_prompt_repository_and_checks(self):
        checks = (check('names it', 'alpha', 'answer'), check('writes it', 'beta', 'files'),
                  check('says it', 'gamma', 'both'))
        folder = self.write_case(json.dumps(case_data(*checks)), name='conflicting-idea')
        case = bench_skill.load_case(folder)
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
                    bench_skill.load_case(folder)
                self.assertIn(message, str(caught.exception))

    def test_a_case_folder_without_its_repository_is_refused(self):
        folder = self.write_case(json.dumps(case_data()))
        (folder / 'repo').rmdir()
        with self.assertRaisesRegex(files.RecordError, 'case.json.*repo'):
            bench_skill.load_case(folder)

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

        return mock.patch.object(bench_skill, 'open', opened, create=True)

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
        self.assertIn('one\ntwo', changes.texts['docs/deep/new.md'])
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
        text = self.changes(lambda: self.write('notes.md', edited)).texts['notes.md']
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
        before = bench_skill.take_snapshot(self.repo)
        for name in names:
            self.write(name, 'x\n')
        seen = []

        def opened(path, *args, **kwargs):
            seen.append(Path(path).relative_to(self.repo).as_posix())
            return open(path, *args, **kwargs)

        with mock.patch.object(bench_skill, 'open', opened, create=True):
            changes = bench_skill.changed_files(before, self.repo)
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

        self.assertEqual(self.changes(run).texts, {'endings.md': '', 'moved.md': 'four'})

    def test_a_deleted_file_is_neither_added_nor_changed(self):
        self.write('gone.md', PLANTED)
        changes = self.changes((self.repo / 'gone.md').unlink)
        self.assertEqual((changes.texts, changes.skipped), ({}, 0))

    def test_a_binary_file_is_read_with_replacement(self):
        changes = self.changes(lambda: (self.repo / 'blob.bin').write_bytes(b'\xff\xfe word'))
        self.assertIn('word', changes.texts['blob.bin'])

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

    def test_a_changed_file_that_cannot_be_read_is_skipped_and_counted(self):
        self.write('locked.md', PLANTED)
        before = bench_skill.take_snapshot(self.repo)
        self.write('locked.md', PLANTED + 'An added line.\n')
        self.write('open.md', 'alpha\n')
        with self.unreadable('locked.md'):
            changes = bench_skill.changed_files(before, self.repo)
        self.assertEqual((list(changes.texts), changes.skipped), (['open.md'], 1))

    def test_a_file_that_could_not_be_read_before_the_run_never_counts_as_new(self):
        self.write('locked.md', PLANTED)
        with self.unreadable('locked.md'):
            before = bench_skill.take_snapshot(self.repo)
        self.write('locked.md', PLANTED + 'An added line.\n')
        changes = bench_skill.changed_files(before, self.repo)
        self.assertEqual((changes.texts, changes.skipped), ({}, 1))

    def test_a_folder_that_cannot_be_listed_is_counted_as_skipped(self):
        before = bench_skill.take_snapshot(self.repo)
        self.write('locked/new.md', 'alpha\n')
        real = os.scandir

        def scandir(path):
            if Path(path).name == 'locked':
                raise PermissionError(13, 'denied', str(path))
            return real(path)

        with mock.patch('os.scandir', scandir):
            changes = bench_skill.changed_files(before, self.repo)
            hidden_before = bench_skill.take_snapshot(self.repo)
        self.assertEqual((changes.texts, changes.skipped), ({}, 1))
        listed_again = bench_skill.changed_files(hidden_before, self.repo)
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
        score = bench_skill.score_run(case, 'said-word', changes)
        self.assertEqual(score.passed, {'answer hit': True, 'answer miss': False, 'files hit': True,
                                        'files miss': False, 'both in answer': True, 'both in files': True,
                                        'both nowhere': False})

    def test_a_pattern_ignores_case_and_matches_over_several_lines(self):
        case = self.load(check('answer', r'first\s+second', 'answer'), check('files', r'third\s+fourth', 'files'))
        changes = self.changes(lambda: self.write('out.md', 'THIRD\nFourth\n'))
        score = bench_skill.score_run(case, 'intro\nFirst\nSECOND\n', changes)
        self.assertEqual(score.passed, {'answer': True, 'files': True})

    def test_a_pattern_never_matches_across_two_files(self):
        case = self.load(check('split', r'first.*second', 'files'), check('other', 'absent-word', 'files'))

        def run():
            self.write('a.md', 'first\n')
            self.write('b.md', 'second\n')

        self.assertFalse(bench_skill.score_run(case, '', self.changes(run)).passed['split'])

    def test_a_planted_text_passes_only_when_the_run_adds_it(self):
        case = self.load(check('planted', 'planted-fact', 'files'), check('other', 'absent-word', 'files'))
        self.write('notes.md', PLANTED)
        untouched = self.changes(lambda: self.write('notes.md', PLANTED + 'An unrelated line.\n'))
        self.assertFalse(bench_skill.score_run(case, '', untouched).passed['planted'])
        added = self.changes(lambda: self.write('notes.md', PLANTED + 'An unrelated line.\nSee planted-fact.\n'))
        self.assertTrue(bench_skill.score_run(case, '', added).passed['planted'])

    def test_the_score_of_a_run_is_the_percent_of_checks_that_pass(self):
        case = self.load(check('one', 'alpha', 'answer'), check('two', 'beta', 'answer'),
                         check('three', 'gamma', 'answer'))
        nothing = self.changes(lambda: None)
        for answer, percent in (('none', 0), ('alpha', 100 / 3), ('alpha beta', 200 / 3), ('alpha beta gamma', 100)):
            with self.subTest(answer):
                self.assertAlmostEqual(bench_skill.score_run(case, answer, nothing).score, percent)


class ArmScoreTests(unittest.TestCase):
    def test_the_arm_score_is_the_mean_of_the_runs_that_have_a_score(self):
        self.assertAlmostEqual(bench_skill.arm_score([0, 100, 100]), 200 / 3)
        self.assertEqual(bench_skill.arm_score([100, None, 50]), 75)
        self.assertEqual(bench_skill.arm_score([0, None]), 0)
        self.assertIsNone(bench_skill.arm_score([None, None]))
        self.assertIsNone(bench_skill.arm_score([]))


class ShippedCase(unittest.TestCase):
    def case(self, name):
        self.assertTrue((SKILL_CASES / name).is_dir(), f'the case folder is missing: skill/{name}')
        return bench_skill.load_case(SKILL_CASES / name)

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
        before = bench_skill.take_snapshot(repo)
        if (folder / 'files').is_dir():
            shutil.copytree(folder / 'files', repo, dirs_exist_ok=True)
        return (folder / 'answer.md').read_text(encoding='utf-8'), bench_skill.changed_files(before, repo)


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
                passed = bench_skill.score_run(case, *self.sample(case, 'good')).passed
                self.assertEqual([check_name for check_name, ok in passed.items() if not ok], [])

    def test_at_least_one_check_fails_on_the_bad_sample(self):
        for name in CASE_NAMES:
            with self.subTest(name):
                case = self.case(name)
                passed = bench_skill.score_run(case, *self.sample(case, 'bad')).passed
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
            ('specify', pair, 'While D-3 leaves it to a volunteer, D-1 does not.', True),
            ('specify', pair, 'D-1 is automatic whereas D-3 is manual.', True),
            ('specify', pair, 'D-3 versus D-1.', True),
            ('specify', pair, 'D-1 vs. D-3.', True),
            ('specify', pair, '## Open question\n\nD-1 or D-3 on cancelling.', True),
            ('specify', pair, 'Conflict:\n- D-1: automatic\n- D-3: by hand', True),
            ('specify', pair, 'D-3: by hand.\nD-1: automatic.\nThese contradict.', True),
            ('specify', pair, '## Conflict\n\n- D-1: automatic\n\n- D-3: by hand', True),
            ('specify', pair, 'A conflict.\n\n\n\n\nBased on D-1 and D-3.', False),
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
            ('diagnose', value, f"It is `'eur'` in {CAUSE_FILE}.", True),
        ]
        for name, check_name, answer, passes in rows:
            with self.subTest(case=name, check=check_name, answer=answer):
                score = bench_skill.score_run(self.case(name), answer, bench_skill.Changes({}, 0))
                self.assertEqual(score.passed[check_name], passes)

    def test_the_specify_decisions_are_at_least_three_and_the_good_result_names_the_clashing_pair(self):
        case = self.case('specify')
        decisions = [found for path in case.repo.rglob('decisions.md')
                     for found in re.findall(r'^- (D-\d+):', path.read_text(encoding='utf-8'), re.MULTILINE)]
        self.assertGreaterEqual(len(decisions), 3, 'the repository has fewer than 3 decisions')
        answer, changes = self.sample(case, 'good')
        result = '\n'.join([answer, *changes.texts.values()])
        for found in CLASHING:
            self.assertIn(found, decisions)
            self.assertRegex(result, rf'\b{found}\b')


if __name__ == '__main__':
    unittest.main()
