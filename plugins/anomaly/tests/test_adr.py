"""The ADRs of the repository keep one number each, a settled status and no cite that leads nowhere.

Each check is a function over file texts, run on a small made-up case and once on the repository.
"""
import re
import tempfile
import unittest
from itertools import takewhile
from pathlib import Path

from anomaly_loop import docscan, gitrepo
from tests.fixtures import BENCH, PLUGIN, GitFixture

REPO_ROOT = PLUGIN.parent.parent
ADR_FOLDER = 'docs/adr'
NOT_SCANNED = BENCH.relative_to(REPO_ROOT).as_posix() + '/'   # its ADRs are invented
CITE = re.compile(rf'(?<!\w)ADR-({docscan.ADR_NUMBER})(?!\d)')
SETTLED = ('Accepted', 'Superseded')
FIRST_WORD = re.compile(r'\w*')


def adr_number(path):
    return path.rsplit('/', 1)[-1].split('-', 1)[0]


def missing_cites(texts, adr_paths):
    """One message for each cite, in `texts` (path to lines), of a number that no path of `adr_paths` has."""
    numbers = {adr_number(path) for path in adr_paths}
    return [f'{path}:{line_number}: ADR-{number} has no file in {ADR_FOLDER}/'
            for path, lines in texts.items() if not path.startswith(NOT_SCANNED)
            for line_number, line in enumerate(lines, 1)
            for number in CITE.findall(line) if number not in numbers]


def shared_numbers(adr_paths):
    """One message for each number that more than one path has."""
    by_number = {}
    for path in sorted(adr_paths):
        by_number.setdefault(adr_number(path), []).append(path)
    return [f'{number} is the number of {" and ".join(paths)}' for number, paths in by_number.items() if len(paths) > 1]


def unsettled_statuses(texts):
    """One message for each ADR of `texts` (path to lines) with no status line or an unsettled status."""
    findings = []
    for path, lines in texts.items():
        front = takewhile(lambda line: not line.startswith('## '), lines)
        status = next((line.removeprefix('Status:').strip() for line in front if line.startswith('Status:')), None)
        if status is None:
            findings.append(f'{path}: no Status: line')
            continue
        word = FIRST_WORD.match(status)[0]
        if word not in SETTLED:
            findings.append(f'{path}: the status starts with "{word}", not {" or ".join(SETTLED)}')
    return findings


def read_texts(root, paths):
    """Path to lines, for the paths that hold UTF-8 text."""
    read = {path: docscan.read_lines(root, path) for path in paths}
    return {path: lines for path, lines in read.items() if lines is not None}


def tracked_texts(root):
    if gitrepo.find_repo(root) is None:
        raise unittest.SkipTest(f'{root} is not a git checkout, so it has no tracked files')
    return read_texts(root, gitrepo.tracked_files(root))


def adr_files(root):
    return sorted(path for path in docscan.adr_paths(root, ADR_FOLDER) if path.startswith(ADR_FOLDER + '/'))


class CiteTest(unittest.TestCase):
    MISSING = 'ADR-' + '9999'   # joined, so that this file cites no missing ADR itself
    ADRS = ['docs/adr/0001-a.md']

    def test_a_cite_of_a_missing_adr_is_reported_with_its_file_line_and_number(self):
        texts = {'src/a.py': ['# see ADR-0001', f'# see ADR-0001 and {self.MISSING}']}
        self.assertEqual(missing_cites(texts, self.ADRS),
                         [f'src/a.py:2: {self.MISSING} has no file in docs/adr/'])

    def test_a_cite_in_a_bench_fixture_is_not_reported(self):
        texts = {'plugins/anomaly/tests/bench/code/a.md': [self.MISSING]}
        self.assertEqual(missing_cites(texts, self.ADRS), [])

    def test_only_tracked_utf8_text_files_are_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            git = GitFixture(tmp)
            git.write('tracked.md', 'text\n')
            (git.root / 'latin.md').write_bytes(b'caf\xe9\n')
            git.git('add', '--', 'tracked.md', 'latin.md')
            git.write('untracked.md', 'text\n')
            self.assertEqual(tracked_texts(git.root), {'tracked.md': ['text']})

    def test_a_folder_that_is_not_a_git_checkout_is_skipped_with_a_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(unittest.SkipTest, 'not a git checkout'):
                tracked_texts(Path(tmp))

    def test_every_adr_cited_in_the_repository_has_a_file(self):
        self.assertEqual(missing_cites(tracked_texts(REPO_ROOT), adr_files(REPO_ROOT)), [])


class NumberTest(unittest.TestCase):
    def test_two_files_with_one_number_are_reported_with_both_names(self):
        paths = ['docs/adr/0001-a.md', 'docs/adr/0002-b.md', 'docs/adr/0001-c.md']
        self.assertEqual(shared_numbers(paths), ['0001 is the number of docs/adr/0001-a.md and docs/adr/0001-c.md'])

    def test_no_two_adrs_of_the_repository_share_a_number(self):
        self.assertEqual(shared_numbers(adr_files(REPO_ROOT)), [])


class StatusTest(unittest.TestCase):
    def test_an_accepted_or_superseded_status_passes(self):
        texts = {'a.md': ['# A', 'Status: Accepted · Date: 2026-10-04'],
                 'b.md': ['Status: Accepted; partly superseded by ADR-0001'],
                 'c.md': ['Status: Superseded by ADR-0001'],
                 'd.md': ['Status: Accepted, amended by ADR-0001']}
        self.assertEqual(unsettled_statuses(texts), [])

    def test_a_status_that_starts_with_another_word_is_reported_with_its_file(self):
        texts = {'a.md': ['Status: Proposed · Date: 2026-10-04'],
                 'b.md': ['Status: AcceptedInPart']}
        self.assertEqual(unsettled_statuses(texts),
                         ['a.md: the status starts with "Proposed", not Accepted or Superseded',
                          'b.md: the status starts with "AcceptedInPart", not Accepted or Superseded'])

    def test_an_adr_with_no_status_line_is_reported_with_its_file(self):
        texts = {'a.md': ['# A', 'Accepted'],
                 'b.md': ['# B', '## Context', 'Status: Accepted']}
        self.assertEqual(unsettled_statuses(texts), ['a.md: no Status: line', 'b.md: no Status: line'])

    def test_every_adr_of_the_repository_is_accepted_or_superseded(self):
        self.assertEqual(unsettled_statuses(read_texts(REPO_ROOT, adr_files(REPO_ROOT))), [])


if __name__ == '__main__':
    unittest.main()
