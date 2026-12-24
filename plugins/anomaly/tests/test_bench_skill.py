"""The skill eval cases: reading a case folder, finding the files a run added or changed, scoring the answer and
those files against the checks, and the mean of an arm; over case folders and scratch repositories written here."""
import json
import tempfile
import unittest
from pathlib import Path

import anomaly_loop.bench_skill as bench_skill
from anomaly_loop import constants, files
from tests.fixtures import write_text

PLANTED = '# Notes\n\nThe planted-fact stands here.\nStatus: proposed\n'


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
        refused = {
            'missing case file': None,
            'not JSON': '{"skill": ',
            'not an object': '[]',
            'no prompt': json.dumps(no_prompt),
            'unknown place to look': json.dumps(case_data(good, check('other', 'beta', 'elsewhere'))),
            'fewer than 2 checks': json.dumps(case_data(good)),
            'pattern does not compile': json.dumps(case_data(good, check('broken', '(unclosed', 'answer'))),
        }
        self.assertEqual(constants.BENCH_SKILL_MIN_CHECKS, 2)
        for number, (reason, text) in enumerate(refused.items()):
            with self.subTest(reason):
                folder = self.write_case(text, name=f'case-{number}')
                with self.assertRaises(files.RecordError):
                    bench_skill.load_case(folder)


class ChangedFilesTests(SkillCase):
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

    def test_a_file_over_the_size_limit_is_skipped_and_counted(self):
        def run():
            (self.repo / 'at-limit.txt').write_bytes(b'a' * constants.BENCH_SKILL_MAX_FILE_BYTES)
            (self.repo / 'over-limit.txt').write_bytes(b'a' * (constants.BENCH_SKILL_MAX_FILE_BYTES + 1))

        changes = self.changes(run)
        self.assertEqual(list(changes.texts), ['at-limit.txt'])
        self.assertEqual(changes.skipped, 1)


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


if __name__ == '__main__':
    unittest.main()
