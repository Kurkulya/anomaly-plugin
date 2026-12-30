"""Tests for `mr body <work unit folder | ad-hoc ticket>` (ticket 06), CLI in-process over a temporary git
repository. The unit fixture is a folder `.anomaly/demo-unit/` with stories.md, decisions.md and three tickets;
two tickets are merged with `--no-ff` merge commits whose subjects are `chore(<key>): merge <NN-slug>` onto an
integration branch cut from `main`, the third is not merged. The ad-hoc fixture is a ticket written by `ticket adhoc`
on a branch with three commits.

The body file starts with a `Title: <type>(<key>): <summary>` line and a blank line; the sections are markdown
headings (`## Why`, ...). Assertions name headings, ids and facts, never wording beyond what the ACs fix.
`--repo` names the fixture repository, as in `check` and `ticket`; the docs-gate flag of Tested is never passed.

Ticket 07 adds `mr put`, `ready`, `show`, `reviewed` and `verified`. The two adapters are faked at their wrappers
(`FakeGh` for `anomaly_loop.gh.run`, a `FakeGlab` subclass for `anomaly_loop.glab.run`), so no test runs `gh` or
`glab` or touches a remote; a stub `gh` and `glab` first on PATH fail any call that would get past a fake. The
fakes sort a call by the words of its arguments (create, update, ready or show), not by one argument list, so an
adapter may use `gh pr ...`, `glab mr ...` or `glab api ...`."""
import collections
import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path, PurePosixPath
from unittest import mock

from anomaly_loop import denied, glab, held, mr, mr_body
from anomaly_loop.files import RecordError
from tests.fixtures import GitFixture, assert_cli_error, posix_terminal, run_cli, write_text
from tests.test_check import slice_ticket
from tests.test_ci import FakeGlab

DAY = date(2026, 10, 1)
UNIT = 'demo-unit'
KEY = 'ABC-7'
SECTIONS = ['why', 'what changed', 'acceptance criteria', 'still open', 'breaking changes', 'tested',
            'how to review']
WHY = 'readers of the widget list stop seeing stale rows'
OPEN_ITEM = 'flaky retry in alpha'
ANSWERED = f'{OPEN_ITEM} — accepted: the owner lives with it'   # an item `mr finish --open` takes (D-31)
BREAKING = ('callers of the widget list must pass the new flag', 'the old widget flag is removed')
TITLES = {'01': 'Alpha adds the widget list', '02': 'Bravo renames the widget flag',
          '03': 'Charlie documents the widget'}
DIFF_WORD = 'zephyrquartz'      # only in the content of a tracked source file
INNER_WORD = 'quokkarefactor'   # only in the subject of a commit inside a merged branch
ATTRIBUTION = ('co-authored-by', 'generated with')
TRAILER = 'Co-Authored-By: Helper <helper@example.invalid>'
PRIVACY_PROBLEMS = ('write to jane.doe@example.com', 'see https://example.com/report?id=5')   # an email, a URL with a query
INTEGRATION = 'feat/widget-list-unit'   # the integration branch of the unit fixture, cut from main
HOW_TO_REVIEW = 'Review the commits one at a time, in order:'
TICKET_MERGES = (f'chore({KEY}): merge 01-alpha', f'chore({KEY}): merge 02-bravo')   # the subjects of the two ticket merges
MAIN_MERGE = 'chore: merge main into the integration branch'
SIDE_MERGE = 'chore: merge the side work'
INNER_MERGE = 'chore: merge the inner work'   # a merge on the side branch, reached only through a second parent
PLAIN_COMMIT = 'chore: plain commit on the integration branch'
CUT_NOTE = "note: the title was cut; give a shorter one with --title '<text>'\n"   # all of stderr when a title is cut
SHORT_TITLE = 'Show the widget list'


def sections(body):
    """{lower-case heading: its non-blank lines} for the markdown headings of a body."""
    found, current = {}, None
    for line in body.splitlines():
        heading = re.match(r'#{1,6}\s+(.*?)\s*:?\s*$', line)
        if heading:
            current = heading.group(1).lower()
            found[current] = []
        elif current is not None and line.strip():
            found[current].append(line)
    return found


class MrCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / 'home'
        self.home.mkdir()
        self.repo = GitFixture(self.root / 'repo')
        self.repo.write('README.md', 'base\n')
        self.repo.commit(['README.md'], 'chore: base', DAY)
        self.repo.git('branch', '-M', 'main')
        self.merges = []

    def run_body(self, target, *flags):
        return run_cli('mr', 'body', str(target), *flags, '--repo', str(self.repo.root), '--home', str(self.home))

    def make(self, target, *flags):
        """Run `mr body` and require exit 0; returns (stdout, stderr)."""
        code, out, err = self.run_body(target, *flags)
        self.assertEqual(code, 0, (out, err))
        return out, err

    def read(self, path):
        """(title, body) of a written body file: a Title line, a blank line, then the body."""
        lines = Path(path).read_text(encoding='utf-8').splitlines()
        self.assertTrue(lines and lines[0].startswith('Title: '), lines[:2])
        self.assertEqual(lines[1], '', lines[:3])
        return lines[0][len('Title: '):], '\n'.join(lines[2:])


class UnitCase(MrCase):
    def setUp(self):
        super().setUp()
        self.repo.git('checkout', '-q', '-b', INTEGRATION)

    def merge_ticket(self, number, slug):
        """Merge a branch of one commit into the integration branch with a `chore(<key>): merge <NN-slug>` subject;
        returns the id."""
        branch = f'feat/{number}-{slug}'
        self.repo.git('checkout', '-q', '-b', branch)
        self.repo.write(f'src/{slug}.txt', f'{DIFF_WORD} in {slug}\n')
        self.repo.commit([f'src/{slug}.txt'], f'feat({KEY}): {INNER_WORD} {slug}\n\n{TRAILER}', DAY)
        self.repo.git('checkout', '-q', INTEGRATION)
        self.repo.git('merge', '--no-ff', '-q', '-m', f'chore({KEY}): merge {number}-{slug}', '-m', TRAILER,
                      branch, when=DAY)
        merge = self.repo.git('rev-parse', 'HEAD').strip()
        self.merges.append(merge)
        return merge

    def commit_file(self, name, message):
        self.repo.write(f'src/{name}.txt', f'{name}\n')
        self.repo.commit([f'src/{name}.txt'], message, DAY)

    def side_merge(self, name, subject):
        """Merge a branch of one commit into the integration branch with this subject; the integration branch stays
        checked out."""
        self.repo.git('checkout', '-q', '-b', f'feat/{name}')
        self.commit_file(name, f'chore: work of {name}')
        self.repo.git('checkout', '-q', INTEGRATION)
        self.repo.git('merge', '--no-ff', '-q', '-m', subject, f'feat/{name}', when=DAY)

    def add_history(self):
        """After the ticket merges, on the integration branch: a merge of `main` (which moved on), a plain commit, and
        a merge of a side branch that holds a merge of its own (INNER_MERGE, reached only through a second parent)."""
        self.repo.git('checkout', '-q', 'main')
        self.commit_file('main-news', 'chore: advance main')
        self.repo.git('checkout', '-q', INTEGRATION)
        self.repo.git('merge', '--no-ff', '-q', '-m', MAIN_MERGE, 'main', when=DAY)
        self.commit_file('plain', PLAIN_COMMIT)
        self.repo.git('checkout', '-q', '-b', 'feat/outer')
        self.commit_file('outer-one', 'chore: outer work')
        self.repo.git('checkout', '-q', '-b', 'feat/inner')
        self.commit_file('inner', 'chore: inner work')
        self.repo.git('checkout', '-q', 'feat/outer')
        self.commit_file('outer-two', 'chore: more outer work')
        self.repo.git('merge', '--no-ff', '-q', '-m', INNER_MERGE, 'feat/inner', when=DAY)
        self.repo.git('checkout', '-q', INTEGRATION)
        self.repo.git('merge', '--no-ff', '-q', '-m', SIDE_MERGE, 'feat/outer', when=DAY)

    def ticket(self, number, slug, covers, ac_ids, status='ready-for-agent', title=None, key=KEY):
        text = slice_ticket(number, covers=covers, status=status, key=key,
                            body='\n' + ''.join(f'- [ ] {ac}: criterion {ac}\n' for ac in ac_ids))
        if key is None:   # a ticket with no key line at all
            text = text.replace('Key: None\n', '', 1)
        path = self.repo.root / '.anomaly' / UNIT / 'tickets' / f'{number}-{slug}.md'
        write_text(path, text.replace(': A ticket\n', f': {title or TITLES[number]}\n', 1))
        return path

    def close(self, path, slug, merge, open_items):
        code, out, err = run_cli('ticket', 'result', str(path), '--branch', f'feat/{path.name[:2]}-{slug}',
                                 '--merge', merge, '--open', open_items, '--suites', '2', '--type-checks', '1',
                                 '--reviewer-passes', '1', '--high', '0', '--fix-rounds', '0',
                                 '--repo', str(self.repo.root), '--home', str(self.home))
        self.assertEqual((code, err), (0, ''), out)

    def unit(self, open_items=(OPEN_ITEM, 'none'), breaking=BREAKING, long_text=False, first_title=None,
             decision_lines=(), keys=(KEY, KEY, KEY)):
        """The unit folder: AC-1 to AC-4, tickets 01 and 02 merged and done (01 covers AC-1 and AC-2, 02 covers
        AC-3), ticket 03 (AC-4) not merged. `long_text` gives the unit a long heading, Why and first ticket title;
        `first_title` sets that title; `decision_lines` are added to decisions.md; `keys` are the key lines of
        tickets 01, 02 and 03. The word MERGE in an open item or a breaking line becomes the id of the first merge
        commit."""
        folder = self.repo.root / '.anomaly' / UNIT
        heading = 'Make the widget list reliable and show it to every reader ' * (3 if long_text else 1)
        why = (WHY + ' and ') * (4 if long_text else 1) + 'then ship once'
        write_text(folder / 'stories.md', f'# {heading.strip()}\nSources: chat · Gathered: 2026-10-01\nWhy: {why}\n'
                                          'Rules for all stories: none\n\n## 1. As a dev, I want a, so that b.\n'
                                          '- AC-1: criterion AC-1\n- AC-2: criterion AC-2\n- AC-3: criterion AC-3\n'
                                          '- AC-4: criterion AC-4\n')
        first = self.ticket('01', 'alpha', 'AC-1, AC-2', ('AC-1', 'AC-2'), status='in-progress',
                            title=first_title or TITLES['01'] + (' with a very long title that goes on and on and on'
                                                                 if long_text else ''), key=keys[0])
        second = self.ticket('02', 'bravo', 'AC-3', ('AC-3',), status='in-progress', key=keys[1])
        self.ticket('03', 'charlie', 'AC-4', ('AC-4',), key=keys[2])
        self.close(first, 'alpha', self.merge_ticket('01', 'alpha'), open_items[0].replace('MERGE', self.merges[0]))
        self.close(second, 'bravo', self.merge_ticket('02', 'bravo'), open_items[1].replace('MERGE', self.merges[0]))
        write_text(folder / 'decisions.md', '- D-1: pick x. Why: simple. Source: user, 2026-10-01\n'
                   + ''.join(f'- Breaking: {line.replace("MERGE", self.merges[0])}\n' for line in breaking)
                   + ''.join(f'{line}\n' for line in decision_lines))
        return folder

    def body_of(self, folder, *flags):
        self.make(folder, *flags)
        return self.read(folder / 'mr-body.md')

    def finish(self, folder, *options):
        """Write the unit's finish file through `mr finish`, the one writer of it; requires exit 0."""
        code, out, err = run_cli('mr', 'finish', str(folder), *options, '--home', str(self.home))
        self.assertEqual((code, err), (0, ''), out)
        return Path(out.strip())


class BodyTest(UnitCase):
    def test_a_unit_with_every_fact_has_the_seven_sections_with_their_facts(self):
        """AC-33; AC-11: How to review is the sentence, then the subject of each ticket merge, oldest first."""
        title, body = self.body_of(self.unit())
        found = sections(body)
        self.assertEqual([name for name in found if name in SECTIONS], SECTIONS, body)
        self.assertIn(WHY[1:], ' '.join(found['why']))   # the first letter is a capital, see the capital-letter test
        what = found['what changed']
        self.assertEqual(len(what), 2, what)
        self.assertTrue(TITLES['01'] in what[0] and TITLES['02'] in what[1], what)
        self.assertNotIn(TITLES['03'], body)
        criteria = ' '.join(found['acceptance criteria'])
        self.assertIn('3 of 4', criteria)
        self.assertIn('AC-4', criteria)
        still_open = ' '.join(found['still open'])
        self.assertIn(OPEN_ITEM, still_open)
        self.assertNotIn('none', still_open)
        breaking = ' '.join(found['breaking changes'])
        self.assertTrue(all(line in breaking for line in BREAKING), breaking)
        tested = ' '.join(found['tested'])
        self.assertIn('type-checks 2', tested)   # 1 on each of the two merged tickets
        self.assertEqual(found['how to review'], [HOW_TO_REVIEW, *(f'- {subject}' for subject in TICKET_MERGES)])
        self.assertNotIn('- no CI ran', body.splitlines())

    def test_an_ac_covered_only_by_a_wontfix_ticket_is_withdrawn_not_missing(self):
        """AC-4 is covered only by a wontfix ticket: out of `n of m`, named as withdrawn; AC-5 has no ticket: missing."""
        folder = self.unit()
        self.ticket('03', 'charlie', 'AC-4', ('AC-4',), status='wontfix')
        with open(folder / 'stories.md', 'a', encoding='utf-8', newline='\n') as stories:
            stories.write('- AC-5: criterion AC-5\n')
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['acceptance criteria'],
                         ['3 of 4 covered; withdrawn with wontfix tickets: AC-4; missing: AC-5'], body)

    def test_an_ac_covered_only_by_a_ready_for_human_ticket_with_a_proof_line_counts_as_covered_by_manual_proof(self):
        """D-36: AC-4's only ticket waits for a person and holds `Proof:`; AC-5 has no ticket; AC-6's ticket has no `Proof:`."""
        folder = self.unit()
        path = self.ticket('03', 'charlie', 'AC-4', ('AC-4',), status='ready-for-human')
        with open(path, 'a', encoding='utf-8', newline='\n') as ticket:
            ticket.write('Proof: measure a probe = 0\n')
        with open(folder / 'stories.md', 'a', encoding='utf-8', newline='\n') as stories:
            stories.write('- AC-5: criterion AC-5\n- AC-6: criterion AC-6\n')
        self.ticket('04', 'delta', 'AC-6', ('AC-6',), status='ready-for-human', title='Delta')
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['acceptance criteria'],
                         ['4 of 6 covered; by manual proof: AC-4; missing: AC-5, AC-6'], body)

    def test_how_to_review_lists_a_merge_of_main_and_not_a_merge_of_a_second_parent(self):
        """AC-13: the range holds two ticket merges, a merge of main, a plain commit and a merge whose branch holds a
        merge of its own; the second-parent merge is not listed."""
        folder = self.unit()
        self.add_history()
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['how to review'],
                         [HOW_TO_REVIEW, *(f'- {subject}' for subject in (*TICKET_MERGES, MAIN_MERGE, PLAIN_COMMIT, SIDE_MERGE))],
                         body)
        self.assertNotIn(INNER_MERGE, body)

    def test_how_to_review_lists_a_direct_commit_on_the_branch_after_the_merges_oldest_first(self):
        """Every first-parent commit not on the base is listed: the ticket merges, then a direct commit."""
        folder = self.unit()
        self.commit_file('plain', PLAIN_COMMIT)
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['how to review'],
                         [HOW_TO_REVIEW, *(f'- {subject}' for subject in (*TICKET_MERGES, PLAIN_COMMIT))], body)

    def test_how_to_review_counts_equal_merge_subjects_in_a_row_on_one_line(self):
        """A subject that occurs once has no count; equal subjects with another between them stay apart."""
        pair, three, other = 'chore: merge the fixes', 'chore: merge the more fixes', 'chore: merge the last work'
        folder = self.unit()
        for name, subject in (('a', pair), ('b', pair), ('c', three), ('d', three), ('e', three), ('f', other),
                              ('g', pair)):
            self.side_merge(name, subject)
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['how to review'],
                         [HOW_TO_REVIEW, *(f'- {subject}' for subject in TICKET_MERGES), f'- {pair} (2 merges)',
                          f'- {three} (3 merges)', f'- {other}', f'- {pair}'], body)

    def test_how_to_review_counts_commits_when_a_commit_of_the_row_is_not_a_merge(self):
        mixed, direct = 'chore: merge the mixed work', 'chore: direct work'
        folder = self.unit()
        self.side_merge('a', mixed)
        self.commit_file('b', mixed)
        self.side_merge('c', mixed)
        self.commit_file('d', direct)
        self.commit_file('e', direct)
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['how to review'],
                         [HOW_TO_REVIEW, *(f'- {subject}' for subject in TICKET_MERGES), f'- {mixed} (3 commits)',
                          f'- {direct} (2 commits)'], body)

    def test_how_to_review_joins_rows_by_the_printed_text_and_skips_a_dropped_subject(self):
        """A dropped attribution subject neither separates two equal lines nor is counted; `|` prints as `/`."""
        dropped_between, printed_alike = 'chore: merge the fixes', 'chore: merge a/b'
        folder = self.unit()
        self.side_merge('a', dropped_between)
        self.commit_file('b', 'Generated with Some Tool')
        self.side_merge('c', dropped_between)
        self.side_merge('d', 'chore: merge a|b')
        self.side_merge('e', printed_alike)
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['how to review'],
                         [HOW_TO_REVIEW, *(f'- {subject}' for subject in TICKET_MERGES),
                          f'- {dropped_between} (2 merges)', f'- {printed_alike} (2 merges)'], body)

    def test_how_to_review_lists_the_one_plain_commit_when_the_range_holds_no_merge_commit(self):
        """AC-14: the base is moved onto the ticket merges and one plain commit follows them."""
        folder = self.unit()
        self.repo.git('branch', '-f', 'main', INTEGRATION)
        self.commit_file('plain', PLAIN_COMMIT)
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['how to review'], [HOW_TO_REVIEW, f'- {PLAIN_COMMIT}'], body)
        self.assertTrue(sections(body)['what changed'], body)

    def test_how_to_review_counts_from_the_origin_ref_of_the_base_when_it_exists_else_from_the_base(self):
        """AC-12: no `origin` ref, the base is `main` and both ticket merges are listed; with `refs/remotes/origin/main`
        at the first ticket merge (local `main` stays behind it) only the second is."""
        folder = self.unit()
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['how to review'], [HOW_TO_REVIEW, *(f'- {subject}' for subject in TICKET_MERGES)])
        self.repo.git('update-ref', 'refs/remotes/origin/main', self.merges[0])
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['how to review'], [HOW_TO_REVIEW, f'- {TICKET_MERGES[1]}'], body)

    def test_a_base_that_resolves_nowhere_is_refused_naming_how_to_review_and_the_base_and_writes_no_file(self):
        """Ticket 03 open item: no `refs/remotes/origin/main` and no `main`; the error is the CLI's, not git's."""
        folder = self.unit()
        self.repo.git('branch', '-D', 'main')
        result = self.run_body(folder)
        assert_cli_error(self, result, 'How to review', 'main')
        self.assertNotIn('git log', result[2])
        self.assertFalse((folder / 'mr-body.md').exists())

    def test_a_merge_subject_keeps_a_commit_id_like_a_ticket_item(self):
        """AC-16 (D-6): a 7-character id in the subject of a merge stays as written."""
        short = '1a2b3c4'
        folder = self.unit()
        self.side_merge('hexed', f'chore({KEY}): merge {short} work')
        _, body = self.body_of(folder)
        self.assertIn(f'- chore({KEY}): merge {short} work', sections(body)['how to review'])

    def test_a_merge_subject_with_a_privacy_problem_is_refused_naming_how_to_review_and_writes_no_file(self):
        """AC-15: an email address, then a URL with a query string (the merge is amended between the two)."""
        folder = self.unit()
        self.side_merge('private', f'chore: {PRIVACY_PROBLEMS[0]}')
        for index, problem in enumerate(PRIVACY_PROBLEMS):
            with self.subTest(problem=problem):
                if index:
                    self.repo.git('commit', '--amend', '-q', '-m', f'chore: {problem}', when=DAY)
                self.assert_refused_for_privacy(folder, 'how to review')

    def test_a_unit_with_no_open_item_and_no_breaking_line_leaves_those_sections_out(self):
        """AC-33: every Result line says `Open: none` and decisions.md has no `Breaking:` line."""
        _, body = self.body_of(self.unit(open_items=('none', 'none'), breaking=()))
        found = sections(body)
        self.assertNotIn('still open', found, body)
        self.assertNotIn('breaking changes', found, body)
        for name in ('why', 'what changed', 'acceptance criteria', 'tested'):
            self.assertTrue(found.get(name), (name, body))

    def test_no_ci_ran_is_never_written_with_a_ci_adapter(self):
        """The `ci` port names an adapter."""
        write_text(self.home / 'profile.md', '---\nci: some-ci-tool\n---\n')
        _, body = self.body_of(self.unit())
        self.assertNotIn('- no CI ran', body.splitlines())

    def test_draft_writes_the_why_then_work_in_progress(self):
        """AC-34."""
        folder = self.unit()
        self.make(folder, '--draft')
        lines = (folder / 'mr-body.md').read_text(encoding='utf-8').splitlines()
        self.assertTrue(lines[0].startswith('Title: '), lines[:2])
        self.assertEqual(lines[1], '')
        body = lines[2:]
        self.assertEqual(len(body), 2, body)
        self.assertIn(WHY[1:], body[0])   # the first letter is a capital, see the capital-letter test
        self.assertTrue(body[1].startswith('Work in progress'), body)

    def test_draft_does_not_read_the_history_of_the_branch(self):
        """AC-16: the base branch is deleted, so no merge range resolves; the draft is still the two lines."""
        folder = self.unit()
        self.repo.git('branch', '-D', 'main')
        self.make(folder, '--draft')
        lines = (folder / 'mr-body.md').read_text(encoding='utf-8').splitlines()
        self.assertEqual(len(lines[2:]), 2, lines)

    def test_the_why_starts_with_a_capital_letter_in_the_body_and_in_the_draft_and_the_rest_is_unchanged(self):
        """Dogfood finding 3: the `Why:` line of the AC file is lower case; the full body Why section and the first
        line of the draft body both start with its capital form."""
        folder = self.unit()
        expected = f'{WHY[0].upper()}{WHY[1:]} and then ship once'
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['why'], [expected], body)
        self.make(folder, '--draft')
        lines = (folder / 'mr-body.md').read_text(encoding='utf-8').splitlines()
        self.assertEqual(lines[2], expected, lines)

    def test_the_body_holds_no_table_row_or_attribution_line(self):
        """AC-36: the merge commits carry a trailer; none gets in."""
        title, body = self.body_of(self.unit())
        for text in (title, body):
            self.assertFalse([line for line in text.splitlines() if line.count('|') >= 2], text)
            self.assertFalse([name for name in ATTRIBUTION if name in text.lower()], text)

    def test_a_commit_id_stays_and_a_pipe_is_scrubbed_in_an_open_item_or_a_breaking_line(self):
        """AC-16, AC-36: the full merge id, a 7-character id and `a|b` are written into an open item and a breaking line."""
        short = '1a2b3c4'
        folder = self.unit(open_items=(f'retry MERGE and {short} fails', 'a|b stays'),
                           breaking=(f'drops MERGE and {short} for a|b',))
        title, body = self.body_of(folder)
        self.assertIn('retry', body)
        self.assertIn('drops', body)
        self.assertIn('a/b', body)
        self.assertIn(f'retry {self.merges[0]} and {short} fails', body)
        self.assertIn(f'drops {self.merges[0]} and {short} for a/b', body)
        for text in (title, body):
            self.assertNotIn('|', text)

    def test_each_open_line_of_the_finish_file_is_a_finish_line_of_still_open_after_the_ticket_items(self):
        """AC-7."""
        folder = self.unit()
        write_text(folder / 'finish.md', 'Open: first finish leftover\nBreaking: unrelated change\n'
                                         'Open: second finish leftover\n')
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['still open'],
                         [f'- {OPEN_ITEM} (ticket 01)', '- first finish leftover (finish)',
                          '- second finish leftover (finish)'], body)

    def test_a_held_line_that_ends_open_or_has_no_ending_is_a_held_line_of_still_open_and_a_fixed_or_dropped_one_is_not(self):
        """AC-19, D-22, D-33: the problem of each listed line, with the ticket number of the line."""
        folder = self.unit()
        head = '- 01 · Low · tests · src/a.py:{n} — {problem} — fix: tidy it'
        write_text(folder / held.HELD_FILE, '\n'.join([
            head.format(n=1, problem='held open one') + ' · open: later',
            head.format(n=2, problem='held no ending one'),
            head.format(n=3, problem='held fixed one') + ' · fixed abc1234',
            head.format(n=4, problem='held dropped one') + ' · dropped: not worth it', '']))
        _, body = self.body_of(folder)
        still_open = sections(body)['still open']
        self.assertIn('- held open one (held, ticket 01)', still_open, body)
        self.assertIn('- held no ending one (held, ticket 01)', still_open, body)
        self.assertFalse([line for line in still_open if 'held fixed one' in line or 'held dropped one' in line], body)

    def test_an_open_or_unended_held_line_of_another_shape_is_listed_raw_under_still_open_with_the_held_mark(self):
        """Ticket 05 Amended line, D-33: the body never hides an open finding; a line that does not fit the held line shape is listed as `- <line body> (held)`."""
        folder = self.unit()
        write_text(folder / held.HELD_FILE, '\n'.join([
            '- 01 · Low · tests · src/a.py:1 — fits the shape — fix: tidy it · open: later',
            '- a hand written held line with no shape',
            '- another odd line · open: later', '- a closed odd line · dropped: gone',
            '- another closed odd line · fixed abc1234', '']))
        _, body = self.body_of(folder)
        still_open = sections(body)['still open']
        self.assertFalse([line for line in still_open if 'closed odd line' in line], body)
        self.assertIn('- a hand written held line with no shape (held)', still_open, body)
        self.assertIn('- another odd line (held)', still_open, body)
        self.assertIn('- fits the shape (held, ticket 01)', still_open, body)

    def test_an_accepted_or_later_held_line_of_another_shape_is_listed_raw_under_accepted_by_owner_with_the_held_mark(self):
        """AC-24: a hand-edited held line that ends `accepted:` or `later:` is listed once as `- <line body> — <answer> (held)`, not under Still open."""
        folder = self.unit(open_items=('none', 'none'), breaking=())
        write_text(folder / held.HELD_FILE, '\n'.join([
            '- a hand written odd line · accepted: the owner agreed',
            '- another odd line · later: me, 2026-12-20 redo it', '']))
        _, body = self.body_of(folder)
        found = sections(body)
        self.assertEqual(found['accepted by owner'],
                         ['- a hand written odd line — accepted: the owner agreed (held)',
                          '- another odd line — later: me, 2026-12-20 redo it (held)'], body)
        self.assertFalse([line for line in found.get('still open', []) if 'odd line' in line], body)

    def test_answered_held_and_finish_lines_are_listed_under_accepted_by_owner_and_the_rest_under_still_open(self):
        """AC-24, AC-25, AC-31, D-32: accepted and later lines (held, with a ticket number or `finish`; and finish.md)
        go to `Accepted by owner`; fixed and dropped lines to neither; a line with no answer stays under Still open."""
        folder = self.unit(open_items=('none', 'none'), breaking=())
        head = '- {ticket} · Low · tests · src/a.py:{n} — {problem} — fix: tidy it'
        write_text(folder / held.HELD_FILE, '\n'.join([
            head.format(ticket='01', n=1, problem='held accepted one') + ' · accepted: the owner agreed',
            head.format(ticket='02', n=2, problem='held later one') + ' · later: me, 2026-12-20 redo it',
            head.format(ticket='01', n=3, problem='held fixed one') + ' · fixed abc1234',
            head.format(ticket='01', n=4, problem='held dropped one') + ' · dropped: not worth it',
            head.format(ticket='finish', n=5, problem='finish accepted one') + ' · accepted: fine',
            head.format(ticket='finish', n=6, problem='finish unanswered one'), '']))
        write_text(folder / 'finish.md', 'Open: file accepted one — accepted: fine\n'
                                         'Open: file later one — later: me, 2026-12-20 redo\n'
                                         'Open: file unanswered one\n')
        _, body = self.body_of(folder)
        found = sections(body)
        self.assertCountEqual(found['accepted by owner'], [
            '- held accepted one — accepted: the owner agreed (ticket 01)',
            '- held later one — later: me, 2026-12-20 redo it (ticket 02)',
            '- finish accepted one — accepted: fine (finish)',
            '- file accepted one — accepted: fine (finish)',
            '- file later one — later: me, 2026-12-20 redo (finish)'], body)
        self.assertCountEqual(found['still open'], ['- finish unanswered one (held, finish)',
                                                    '- file unanswered one (finish)'], body)
        self.assertNotIn('held fixed one', body)
        self.assertNotIn('held dropped one', body)
        for number in ('1', '2'):   # the accepted line and the later line, fixed after the answer
            code, out, err = run_cli('held', 'close', str(folder), number, '--fixed', 'abc1234', '--home', str(self.home))
            self.assertEqual((code, err), (0, ''), out)
        _, body = self.body_of(folder)
        self.assertCountEqual(sections(body)['accepted by owner'], [
            '- finish accepted one — accepted: fine (finish)',
            '- file accepted one — accepted: fine (finish)',
            '- file later one — later: me, 2026-12-20 redo (finish)'], body)
        self.assertNotIn('held accepted one', body)
        self.assertNotIn('held later one', body)

    def test_with_no_answered_line_the_accepted_by_owner_section_is_absent(self):
        """AC-24."""
        folder = self.unit()
        write_text(folder / held.HELD_FILE, '- 01 · Low · tests · src/a.py:1 — held fixed one — fix: tidy it · fixed abc1234\n')
        _, body = self.body_of(folder)
        self.assertNotIn('accepted by owner', sections(body), body)

    def test_a_finish_open_item_alone_makes_the_still_open_section(self):
        """AC-7: every ticket says `Open: none`, so the finish item is the only line."""
        folder = self.unit(open_items=('none', 'none'), breaking=())
        write_text(folder / 'finish.md', 'Open: only finish leftover\n')
        _, body = self.body_of(folder)
        self.assertEqual(sections(body).get('still open'), ['- only finish leftover (finish)'], body)

    def test_each_breaking_line_of_the_finish_file_is_a_line_of_breaking_changes_after_the_decision_items(self):
        """AC-8: the finish lines have no suffix; an `Open:` line of the file does not reach this section."""
        folder = self.unit()
        self.finish(folder, '--breaking', 'first finish break', '--open', 'a finish leftover — later: me, 2026-12-20 redo',
                    '--breaking', 'second finish break')
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['breaking changes'],
                         [*(f'- {line}' for line in BREAKING), '- first finish break', '- second finish break'], body)

    def test_a_finish_item_keeps_a_commit_id_and_loses_a_pipe_like_a_ticket_item(self):
        """AC-9, AC-16: the full merge id, a 7-character id and `a|b` are written into a finish open and breaking item."""
        short = '1a2b3c4'
        folder = self.unit()
        self.finish(folder, '--open', f'retry {self.merges[0]} and {short} fails — accepted: ok',
                    '--breaking', f'drops {short} for a|b')
        title, body = self.body_of(folder)
        found = sections(body)
        self.assertIn(f'- retry {self.merges[0]} and {short} fails — accepted: ok (finish)', found['accepted by owner'])
        self.assertIn(f'- drops {short} for a/b', found['breaking changes'])
        for text in (title, body):
            self.assertNotIn('|', text)

    def test_an_item_a_hand_edit_wrote_as_a_bold_label_is_not_written_again_and_is_listed_once(self):
        """AC-5 and AC-7 (review Low): `mr finish` sees the item the body reader sees, whatever the label's markup."""
        folder = self.unit(open_items=('none', 'none'), breaking=())
        path = folder / 'finish.md'
        write_text(path, '**Open:** hand item — accepted: ok\n')
        self.finish(folder, '--open', 'hand item — accepted: ok')
        self.assertEqual(path.read_text(encoding='utf-8'), '**Open:** hand item — accepted: ok\n')
        _, body = self.body_of(folder)
        self.assertEqual(sections(body).get('accepted by owner'), ['- hand item — accepted: ok (finish)'], body)

    def test_with_no_finish_file_still_open_and_breaking_changes_hold_only_the_ticket_and_decision_items(self):
        """AC-10: today's lines, exactly, and no `(finish)` anywhere."""
        folder = self.unit()
        self.assertFalse((folder / 'finish.md').exists())
        _, body = self.body_of(folder)
        found = sections(body)
        self.assertEqual(found['still open'], [f'- {OPEN_ITEM} (ticket 01)'], body)
        self.assertEqual(found['breaking changes'], [f'- {line}' for line in BREAKING], body)
        self.assertNotIn('(finish)', body)

    def test_a_break_in_both_decisions_and_the_finish_file_is_listed_once(self):
        """AC-8 (cumulative review): the first place it appears keeps its order."""
        folder = self.unit()
        self.finish(folder, '--breaking', BREAKING[0], '--breaking', 'a finish break')
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['breaking changes'],
                         [*(f'- {line}' for line in BREAKING), '- a finish break'], body)

    def test_a_break_repeated_in_decisions_alone_is_listed_as_often_as_it_is_written(self):
        """AC-10: with no finish file, Breaking changes are the decisions.md lines as they are."""
        folder = self.unit(breaking=(BREAKING[0], BREAKING[0]))
        self.assertFalse((folder / 'finish.md').exists())
        _, body = self.body_of(folder)
        self.assertEqual(sections(body)['breaking changes'], [f'- {BREAKING[0]}', f'- {BREAKING[0]}'], body)

    def test_a_finish_file_that_is_a_symbolic_link_is_refused_and_writes_no_body(self):
        """AC-6 (cumulative review): `mr body` refuses the link `mr finish` refuses."""
        folder = self.unit()
        outside = self.root / 'outside.md'
        write_text(outside, 'Open: elsewhere\n')
        try:
            os.symlink(outside, folder / 'finish.md')
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'cannot make a symlink here: {error}')
        code, out, err = self.run_body(folder)
        self.assertEqual(code, 2, (out, err))
        self.assertIn('finish.md is a symlink, refused', err)
        self.assertFalse((folder / 'mr-body.md').exists())

    def test_a_finish_file_with_a_second_hard_link_is_refused_by_finish_and_body_and_nothing_is_written(self):
        """Cumulative review: a hard link would let `mr finish` write, and `mr body` read, a file outside the unit."""
        folder = self.unit()
        path = self.finish(folder, '--open', 'first finish leftover — accepted: ok')
        os.link(path, self.root / 'outside.md')
        before = path.read_bytes()
        assert_cli_error(self, run_cli('mr', 'finish', str(folder), '--open', 'second item — accepted: ok',
                                       '--home', str(self.home)),
                         'finish.md is a hard link, refused')
        self.assertEqual(path.read_bytes(), before)
        assert_cli_error(self, self.run_body(folder), 'finish.md is a hard link, refused')
        self.assertFalse((folder / 'mr-body.md').exists())

    def test_a_held_file_that_is_a_symbolic_link_is_refused_and_writes_no_body(self):
        """D-39: a held finding's text reaches the body, so `mr body` refuses a linked held.md."""
        folder = self.unit()
        outside = self.root / 'outside.md'
        write_text(outside, '- 01 · Low · held · a.py:1 — elsewhere — fix: none\n')
        try:
            os.symlink(outside, folder / held.HELD_FILE)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'cannot make a symlink here: {error}')
        code, out, err = self.run_body(folder)
        self.assertEqual(code, 2, (out, err))
        self.assertIn('held.md is a symlink, refused', err)
        self.assertFalse((folder / 'mr-body.md').exists())

    def test_a_title_that_only_mentions_attribution_words_stays_in_what_changed(self):
        """AC-36: only a line that starts as an attribution line is dropped."""
        title = 'Show reports generated with the new engine'
        _, body = self.body_of(self.unit(first_title=title))
        self.assertIn(title, ' '.join(sections(body)['what changed']))

    def test_the_docs_gate_result_is_in_tested(self):
        """AC-33."""
        _, body = self.body_of(self.unit(), '--docs-gate', 'no stale doc found')
        self.assertIn('no stale doc found', ' '.join(sections(body)['tested']))

    def test_the_full_verify_line_follows_the_counts_when_mr_md_has_a_verified_sha_and_is_left_out_without_one(self):
        """AC-16 (D-23)."""
        sha = 'b' * 40
        line = f'- Full verify at the finish: passed on {sha}'
        folder = self.unit()
        _, body = self.body_of(folder)
        self.assertNotIn('Full verify', body)
        write_text(folder / 'mr.md', f'Verified: {sha}\n')
        _, body = self.body_of(folder)
        tested = sections(body)['tested']
        counts = [i for i, text in enumerate(tested) if 'Over the merged tickets' in text]
        self.assertEqual(len(counts), 1, tested)
        self.assertEqual(tested[counts[0] + 1], line, tested)

    def test_a_draft_does_not_read_mr_md(self):
        """A draft shows no Tested section, so an unreadable mr.md does not fail it."""
        folder = self.unit()
        (folder / 'mr.md').write_bytes(b'\xff\xfe\x00')
        self.make(folder, '--draft')

    def assert_refused_for_privacy(self, folder, section):
        code, out, err = self.run_body(folder)
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertIn(section, err.lower())
        self.assertFalse((folder / 'mr-body.md').exists())

    def test_an_open_text_with_a_privacy_problem_is_refused_naming_the_section_and_writes_no_file(self):
        """AC-37 (Amended, cumulative review): facts that go to the MR are checked as `privacy` checks free text; an
        email address or a URL with a query string in an `Open:` text gives exit 2 and no body."""
        folder = self.unit()
        ticket = folder / 'tickets' / '01-alpha.md'
        original = ticket.read_text(encoding='utf-8')
        for problem in PRIVACY_PROBLEMS:
            with self.subTest(problem=problem):
                write_text(ticket, original.replace(OPEN_ITEM, f'{OPEN_ITEM}, {problem}'))
                self.assert_refused_for_privacy(folder, 'open')

    def test_a_why_line_with_a_privacy_problem_is_refused_naming_the_section_and_writes_no_file(self):
        """AC-37 (Amended, cumulative review): the same check for the Why line of the AC file."""
        folder = self.unit()
        stories = folder / 'stories.md'
        original = stories.read_text(encoding='utf-8')
        for problem in PRIVACY_PROBLEMS:
            with self.subTest(problem=problem):
                write_text(stories, original.replace(WHY, f'{WHY}, {problem}'))
                self.assert_refused_for_privacy(folder, 'why')

    def test_a_title_with_a_privacy_problem_is_refused_naming_the_title_and_writes_no_file(self):
        """AC-37 (Amended, cumulative review): the `Title:` line goes to the host too; its summary is the first heading
        of the AC file."""
        folder = self.unit()
        stories = folder / 'stories.md'
        original = stories.read_text(encoding='utf-8')
        for problem in PRIVACY_PROBLEMS:
            with self.subTest(problem=problem):
                write_text(stories, original.replace('# Make the widget list reliable and show it to every reader',
                                                     f'# {problem}'))
                self.assert_refused_for_privacy(folder, 'title')

    def test_a_decision_line_with_a_number_before_the_prefix_is_a_breaking_line(self):
        """AC-33 and formats.md: a prefix may follow the D-n id; the fact is the decision, not its Why or Source."""
        _, body = self.body_of(self.unit(breaking=(), decision_lines=(
            '- D-4: Breaking: callers must pass the numbered flag. Why: tests. Source: user, 2026-10-01',)))
        breaking = ' '.join(sections(body)['breaking changes'])
        self.assertIn('callers must pass the numbered flag', breaking)
        self.assertNotIn('Source:', breaking)

    def test_a_target_inside_a_unit_ticket_folder_is_refused_and_writes_nothing(self):
        """A file target is an ad-hoc ticket: a ticket of a unit never gets a sibling body file."""
        folder = self.unit()
        ticket = folder / 'tickets' / '01-alpha.md'
        code, out, err = self.run_body(ticket)
        self.assertEqual(code, 2, (out, err))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertEqual(sorted(p.name for p in ticket.parent.iterdir()),
                         ['01-alpha.md', '02-bravo.md', '03-charlie.md'])

    def test_a_body_over_2_5_kb_is_written_its_path_printed_and_no_warning_line_printed(self):
        """AC-14 (D-5)."""
        breaking = [f'change number {n} that every caller of the widget api has to absorb before it upgrades'
                    for n in range(30)]
        folder = self.unit(breaking=breaking)
        self.set_heading(folder, SHORT_TITLE)
        out, err = self.make(folder)
        self.assertGreater((folder / 'mr-body.md').stat().st_size, 2560)
        self.assertEqual(Path(out.strip()), folder / 'mr-body.md')
        self.assertEqual(err, '')

    def test_the_title_is_type_key_summary_and_under_70_characters(self):
        """AC-36: a long heading, Why and ticket title force a cut."""
        folder = self.unit(long_text=True)
        _, err = self.make(folder)
        title, _ = self.read(folder / 'mr-body.md')
        self.assertRegex(title, rf'^[a-z]+\({re.escape(KEY)}\): \S')
        self.assertLess(len(title), 70, title)
        self.assertEqual(err, CUT_NOTE)

    def set_heading(self, folder, heading):
        """Replace the first heading of the AC file of a unit."""
        stories = folder / 'stories.md'
        lines = stories.read_text(encoding='utf-8').split('\n')
        write_text(stories, '\n'.join([f'# {heading}', *lines[1:]]))

    def test_the_cut_note_is_printed_when_text_is_cut_and_not_when_only_end_marks_or_nothing_is_removed(self):
        """`feat(ABC-7): ` leaves 56 characters for the summary."""
        full = 'x' * 56
        folder = self.unit()
        for heading, summary, note in (('x' * 80, full, CUT_NOTE),
                                       (full, full, ''),
                                       (f'{full};', full, ''),
                                       (f'{full} —', full, ''),
                                       (f'{SHORT_TITLE}:', SHORT_TITLE, '')):
            with self.subTest(heading=heading):
                self.set_heading(folder, heading)
                _, err = self.make(folder)
                title, _ = self.read(folder / 'mr-body.md')
                self.assertEqual((title, err), (f'feat({KEY}): {summary}', note))

    def test_the_title_option_is_the_summary_of_the_title_in_the_full_body_and_in_a_draft(self):
        folder = self.unit()
        for flags in ((), ('--draft',)):
            with self.subTest(flags=flags):
                _, err = self.make(folder, *flags, '--title', SHORT_TITLE)
                title, _ = self.read(folder / 'mr-body.md')
                self.assertEqual((title, err), (f'feat({KEY}): {SHORT_TITLE}', ''))

    def test_a_title_option_that_is_too_long_is_cut_at_a_word_and_the_note_is_printed(self):
        folder = self.unit()
        _, err = self.make(folder, '--title', 'Show every reader the widget list and keep the rows in the same order')
        title, _ = self.read(folder / 'mr-body.md')
        self.assertEqual((title, err), (f'feat({KEY}): Show every reader the widget list and keep the rows in', CUT_NOTE))

    def test_an_empty_multi_line_or_private_title_option_is_refused_and_the_body_file_stays(self):
        """The last text holds its email address in the part a cut would drop."""
        folder = self.unit()
        self.make(folder, '--title', SHORT_TITLE)
        before = (folder / 'mr-body.md').read_bytes()
        for text in ('', f'{SHORT_TITLE}\nto every reader', PRIVACY_PROBLEMS[0],
                     f'Show the widget list to every reader of the long report page, {PRIVACY_PROBLEMS[0]}'):
            with self.subTest(text=text):
                assert_cli_error(self, self.run_body(folder, '--title', text), 'title')
                self.assertEqual((folder / 'mr-body.md').read_bytes(), before)

    def test_a_body_call_without_the_title_option_uses_the_heading_again(self):
        folder = self.unit()
        self.make(folder, '--title', SHORT_TITLE)
        title, _ = self.body_of(folder)
        self.assertEqual(title, f'feat({KEY}): Make the widget list reliable and show it to every')

    def assert_title_key(self, keys, expected):
        """Dogfood finding 2: tickets 01, 02 and 03 carry the key lines `keys`; the title holds `expected`."""
        title, _ = self.body_of(self.unit(keys=keys))
        self.assertTrue(title.startswith(f'feat({expected}): '), title)

    def title_on_branch(self, branch):
        """The title of a unit body made on `branch`, checked out after the unit is built (the build leaves the
        integration branch)."""
        folder = self.unit()
        self.repo.git('checkout', '-q', '-b', branch)
        title, _ = self.body_of(folder)
        return title

    def test_the_title_type_is_the_angular_type_before_the_first_slash_of_the_branch(self):
        self.assertTrue(self.title_on_branch('fix/widget-list').startswith(f'fix({KEY}): '))

    def test_the_title_type_is_feat_when_the_branch_prefix_is_no_angular_type(self):
        self.assertTrue(self.title_on_branch('widget/list').startswith(f'feat({KEY}): '))

    def test_the_title_key_is_the_key_every_keyed_ticket_shares(self):
        """Ticket 01 has no key line: a ticket without a key is skipped, the other two share the key."""
        self.assert_title_key((None, KEY, KEY), KEY)

    def test_the_title_key_is_the_unit_folder_name_when_the_keyed_tickets_have_different_keys(self):
        self.assert_title_key((KEY, 'ABC-9', KEY), UNIT)

    def test_a_no_ticket_key_counts_as_no_key_for_the_title(self):
        """The first ticket is the `no-ticket` one, so the old first-key rule would give `no-ticket`."""
        self.assert_title_key(('no-ticket', KEY, KEY), KEY)

    def test_the_title_key_is_no_ticket_when_no_ticket_has_a_key(self):
        self.assert_title_key(('no-ticket', 'no-ticket', 'no-ticket'), 'no-ticket')

    def test_the_title_key_is_read_from_the_line_the_override_file_of_the_repo_option_names(self):
        """`key_line: Jira` is only in `<home>/repos/<repo>.md` of the --repo repository, and the command runs from a
        working folder in another repository: no ticket has a `Jira:` line, so no ticket has a key."""
        folder = self.unit()
        write_text(self.home / 'repos' / f'{self.repo.root.name}.md', '---\nkey_line: Jira\n---\n')
        title, _ = self.body_of(folder)
        self.assertTrue(title.startswith('feat(no-ticket): '), title)

    def test_facts_come_from_the_files_and_merge_subjects_and_never_the_diff(self):
        """AC-37: a word only in a tracked source file, and one only in the subject of a commit inside a merged branch."""
        title, body = self.body_of(self.unit())
        for word in (DIFF_WORD, INNER_WORD):
            self.assertNotIn(word, title + body)


class FactTest(unittest.TestCase):
    def test_a_line_that_starts_as_an_attribution_line_is_dropped(self):
        """AC-36."""
        for text in ('Co-Authored-By: Helper <helper@example.invalid>', 'Generated with Some Tool', '  generated with x'):
            with self.subTest(text=text):
                self.assertEqual(mr_body.plain(text), '')

    def test_plain_keeps_a_commit_id_and_still_turns_a_pipe_into_a_slash_and_folds_to_one_line(self):
        """AC-16 (D-6): ids come back as written; a count of digits stays too."""
        for text in ('merged in at 1a2b3c4; the docs pass follows', 'docs pass (merge 1a2b3c4 and 9f8e7d6)',
                     'raise the limit to 10000000 rows', 'call init() first'):
            with self.subTest(text=text):
                self.assertEqual(mr_body.plain(text), text)
        self.assertEqual(mr_body.plain('fixed in 1a2b3c4 | a|b\n  today'), 'fixed in 1a2b3c4 / a/b today')

    def test_a_summary_that_is_only_punctuation_has_no_title(self):
        """AC-36."""
        with self.assertRaises(RecordError):
            mr_body.title_line('feat', KEY, '---')


class AdhocCase(MrCase):
    TASK = 'make the widget list handle empty input'
    SUBJECTS = ('handle empty widget list', 'cover the empty widget list', 'note the widget list rule')

    def setUp(self):
        super().setUp()
        self.repo.write('earlier.txt', 'x\n')
        self.repo.commit(['earlier.txt'], 'feat: earlier main work on gadgets', DAY)
        code, out, err = run_cli('ticket', 'adhoc', self.TASK, '--slug', 'fix-widget-list',
                                 '--repo', str(self.repo.root), '--home', str(self.home))
        self.assertEqual((code, err), (0, ''))
        self.ticket = Path(out.strip())
        self.repo.git('checkout', '-q', '-b', 'fix/widget-list')
        for index, subject in enumerate(self.SUBJECTS):
            self.repo.write(f'src/part{index}.txt', f'{DIFF_WORD} {index}\n')
            trailer = '\n\nGenerated with Some Tool' if index == 0 else ''
            self.repo.commit([f'src/part{index}.txt'], f'{("fix", "test", "docs")[index]}(no-ticket): {subject}{trailer}', DAY)

    def body_file(self):
        return self.ticket.with_name(self.ticket.stem + '.mr-body.md')


class AdhocBodyTest(AdhocCase):
    def test_the_body_has_the_why_and_the_commit_subjects_in_a_sibling_file(self):
        """AC-35; AC-16: a merge on the branch is not a What changed line and the body has no How to review."""
        self.repo.git('checkout', '-q', '-b', 'fix/side-work')
        self.repo.write('src/side.txt', 'side\n')
        self.repo.commit(['src/side.txt'], 'fix(no-ticket): side work', DAY)
        self.repo.git('checkout', '-q', 'fix/widget-list')
        self.repo.git('merge', '--no-ff', '-q', '-m', 'chore(no-ticket): merge the side work', 'fix/side-work', when=DAY)
        self.make(self.ticket)
        self.assertEqual(self.body_file().parent.name, 'adhoc')
        self.assertTrue(self.body_file().is_file())
        _, body = self.read(self.body_file())
        found = sections(body)
        self.assertIn(self.TASK[1:], ' '.join(found.get('why', [])), body)
        self.assertEqual(found.get('why'), [self.TASK[0].upper() + self.TASK[1:]], body)   # a capital first letter, the rest as is
        changed = ' '.join(found.get('what changed', []))
        self.assertTrue(all(subject in changed for subject in self.SUBJECTS), changed)
        self.assertNotIn('earlier main work on gadgets', body)
        self.assertNotIn('how to review', found)
        self.assertNotIn('merge the side work', body)
        self.assertFalse((self.ticket.parent / 'mr-body.md').exists())

    def test_what_changed_counts_from_the_origin_ref_of_the_base_when_local_main_is_behind_it(self):
        """Local `main` is moved one commit behind `refs/remotes/origin/main`, which holds the upstream commit the
        branch grew from: What changed lists the branch's own subjects and not the upstream one."""
        self.repo.git('update-ref', 'refs/remotes/origin/main', 'main')
        self.repo.git('branch', '-f', 'main', 'main~1')
        self.make(self.ticket)
        _, body = self.read(self.body_file())
        changed = ' '.join(sections(body).get('what changed', []))
        self.assertTrue(all(subject in changed for subject in self.SUBJECTS), changed)
        self.assertNotIn('earlier main work on gadgets', changed)

    def test_a_base_that_resolves_nowhere_is_refused_naming_what_changed_and_the_base_and_writes_no_file(self):
        """No `refs/remotes/origin/main` and no `main`; the error is the CLI's, not git's."""
        self.repo.git('branch', '-D', 'main')
        result = self.run_body(self.ticket)
        assert_cli_error(self, result, 'What changed', 'main')
        self.assertNotIn('git log', result[2])
        self.assertFalse(self.body_file().exists())

    def test_the_light_path_body_holds_no_table_row_or_attribution_line(self):
        """AC-36: a commit of the branch carries a trailer; it stays out."""
        self.make(self.ticket)
        title, body = self.read(self.body_file())
        for text in (title, body):
            self.assertFalse([line for line in text.splitlines() if line.count('|') >= 2], text)
            self.assertFalse([name for name in ATTRIBUTION if name in text.lower()], text)

    def test_the_light_path_title_is_type_key_summary_and_under_70_characters(self):
        """AC-36."""
        long_task = 'make the widget list handle empty input and also keep every row in the same order as before'
        code, out, err = run_cli('ticket', 'adhoc', long_task, '--slug', 'long-task',
                                 '--repo', str(self.repo.root), '--home', str(self.home))
        self.assertEqual((code, err), (0, ''))
        other = Path(out.strip())
        _, err = self.make(other)
        title, _ = self.read(other.with_name(other.stem + '.mr-body.md'))
        self.assertRegex(title, r'^[a-z]+\([^)\s]+\): \S')
        self.assertLess(len(title), 70, title)
        self.assertEqual(err, CUT_NOTE)

    def test_the_title_option_is_the_summary_of_the_light_path_title(self):
        self.make(self.ticket, '--title', SHORT_TITLE)
        title, _ = self.read(self.body_file())
        self.assertEqual(title, f'fix(no-ticket): {SHORT_TITLE}')

    def test_the_light_path_title_takes_its_type_from_the_branch_prefix(self):
        """AC-36: branch `fix/widget-list`, a ticket with no key line."""
        self.make(self.ticket)
        title, _ = self.read(self.body_file())
        self.assertTrue(title.startswith('fix(no-ticket): '), title)

    def test_the_docs_gate_flag_is_refused_for_an_adhoc_ticket(self):
        """The light-path body has no Tested section."""
        code, out, err = self.run_body(self.ticket, '--docs-gate', 'clean')
        self.assertEqual(code, 2, (out, err))
        self.assertIn('--docs-gate', err)
        self.assertFalse(self.body_file().exists())

    def test_draft_writes_the_why_then_work_in_progress_for_an_adhoc_ticket(self):
        """AC-34."""
        self.make(self.ticket, '--draft')
        lines = self.body_file().read_text(encoding='utf-8').splitlines()
        self.assertEqual(lines[1], '')
        self.assertEqual(len(lines[2:]), 2, lines)
        self.assertIn(self.TASK[1:], lines[2])
        self.assertTrue(lines[3].startswith('Work in progress'), lines)


# ---------- mr put, ready, show, reviewed and verified (ticket 07) ----------

PROJECT_PATH = 'example-owner/example-repo'
LINKS = {'gh': f'https://example.com/{PROJECT_PATH}/pull/7',
         'glab': f'https://example.com/{PROJECT_PATH}/-/merge_requests/7'}
ORIGINS = {'gh': f'git@github.com:{PROJECT_PATH}.git', 'glab': f'git@gitlab.com:{PROJECT_PATH}.git'}
SELF_HOSTED = f'git@git.example.com:{PROJECT_PATH}.git'
MR_TITLE = 'feat(ABC-7): show the widget list'
MR_BODY_LINE = 'readers of the widget list stop seeing stale rows'
MR_BODY_FILE = f'Title: {MR_TITLE}\n\n## Why\n\n{MR_BODY_LINE}\n'
TOOL_FAILURE = 'the tool refused: the title is not allowed here'
BLOCKED_TEXT = 'open /home/u/.config/glab-cli/config.yml: permission denied'   # a file glab may not open
REAL_GLAB_RUN = glab.run   # taken before any test fakes it
Call = collections.namedtuple('Call', 'args text kind')


def attached_text(arg):
    """The text of the file an argument names (`path`, `--flag=path` or `field=@path`), else ''."""
    try:
        path = Path(arg.split('=', 1)[-1].lstrip('@'))
        return path.read_text(encoding='utf-8') if path.is_file() else ''
    except (OSError, ValueError):
        return ''


def classify(args):
    """What a call does, by the words of its arguments: 'ready', 'create', 'update' or (anything else) 'show'.
    A `glab api` call is sorted by its method (-X), or by its fields when it has no method."""
    words = [arg.lower() for arg in args]
    if 'ready' in words or re.search(r'draft\W{0,3}false', ' '.join(words)):
        return 'ready'
    method = next((words[i + 1].upper() for i, word in enumerate(words[:-1]) if word in ('-x', '--method')), None)
    has_fields = any(word in ('-f', '--field', '--raw-field', '--input') for word in words)
    if 'create' in words or method == 'POST' or (words[:1] == ['api'] and method is None and has_fields):
        return 'create'
    if 'edit' in words or 'update' in words or method in ('PUT', 'PATCH'):
        return 'update'
    return 'show'


def record(args, kwargs):
    """A Call: the arguments, the text they carry (the arguments, any file they name read now, and a piped
    input) and the kind. A body file may be gone when the test looks, so its text is read at call time."""
    text = ' '.join([*args, *(attached_text(arg) for arg in args), str(kwargs.get('input') or '')])
    return Call(args, text, classify(args))


def finished(tool, args, stdout='', code=0, stderr=''):
    return subprocess.CompletedProcess([tool, *args], code, stdout, stderr)


class FakeGh:
    """Stands for `gh.run`: records every call and answers as gh does (the link for a create or an edit, nothing
    for a ready, JSON for a view). `failure` set to a text makes every call fail with it."""

    def __init__(self):
        self.records, self.environs, self.failure, self.states, self.sources = [], [], None, {}, {}
        self.source = None   # the source branch of the MR a view answers (`headRefName`); PutSetup sets the current branch
        # `sources` maps an MR number to its own source branch
        self.state = 'OPEN'   # the state a view answers; `states` maps an MR number to its own state
        self.mergeable = 'MERGEABLE'   # the `mergeable` field a view answers

    def run(self, *args, environ=None, **kwargs):
        self.records.append(record(args, kwargs))
        self.environs.append(environ)
        if self.failure:
            return finished('gh', args, code=1, stderr=self.failure)
        kind = self.records[-1].kind
        number = args[2] if len(args) > 2 else ''
        stdout = {'create': LINKS['gh'] + '\n', 'update': LINKS['gh'] + '\n', 'ready': '',
                  'show': json.dumps({'url': LINKS['gh'], 'number': 7, 'isDraft': True,
                                      'state': self.states.get(number, self.state),
                                      'mergeable': self.mergeable,
                                      'headRefName': self.sources.get(number, self.source)})}[kind]
        return finished('gh', args, stdout)


class FakeMrGlab(FakeGlab):
    """FakeGlab for the MR calls: the same recording and the same patch point (`glab.run`), answers by the kind of
    call instead of by API path (a `glab api` call gets JSON, a `glab mr` call the link or nothing)."""

    def __init__(self):
        super().__init__()
        self.records, self.failure = [], None
        self.source = None   # the source branch of the MR a view answers (`source_branch`); PutSetup sets the current branch
        self.ready_answer = json.dumps({'data': {'mergeRequestSetDraft': {'errors': []}}})   # the GraphQL answer
        self.merge_status, self.has_conflicts = 'mergeable', False   # `detailed_merge_status` and `has_conflicts` of a view
        self.draft = True   # the `draft` field of a view

    def run(self, *args, environ=None, **kwargs):
        self.calls.append(args)
        self.environs.append(environ)
        self.records.append(record(args, kwargs))
        if self.failure:
            return finished('glab', args, code=1, stderr=self.failure)
        kind = self.records[-1].kind
        if kind == 'ready':
            return finished('glab', args, self.ready_answer)
        if args[:1] == ('api',) or kind == 'show':
            return finished('glab', args, json.dumps({'web_url': LINKS['glab'], 'iid': 7, 'state': 'opened',
                                                      'draft': self.draft, 'source_branch': self.source,
                                                      'detailed_merge_status': self.merge_status,
                                                      'has_conflicts': self.has_conflicts}))
        return finished('glab', args, LINKS['glab'] + '\n' if kind in ('create', 'update') else '')


class PutSetup:
    """Mixin for MrCase or AdhocCase: both adapters faked at their wrappers, stub tools first on PATH, and (for a
    class with ADAPTER) the `mr` port and the `origin` remote of that adapter."""
    ADAPTER = None

    def setUp(self):
        super().setUp()
        self.gh, self.glab = FakeGh(), FakeMrGlab()
        self.has_origin = False
        self.block_real_tools()
        for target, replacement in (('anomaly_loop.glab.run', self.glab.run),
                                    ('anomaly_loop.glab.pause', self.glab.pauses.append),
                                    ('anomaly_loop.gh.run', self.gh.run)):
            patcher = mock.patch(target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.gh.source = self.glab.source = self.repo.git('branch', '--show-current').strip()
        if self.ADAPTER:
            self.use(self.ADAPTER)

    def block_real_tools(self):
        """Stub `gh` and `glab` first on PATH that exit 97, so a call that got past a fake fails and reaches nothing."""
        bin_dir = self.root / 'bin'
        for name in ('gh', 'glab'):
            write_text(bin_dir / name, '#!/bin/sh\nexit 97\n')
            (bin_dir / name).chmod(0o755)
        patcher = mock.patch.dict(os.environ, {'PATH': os.pathsep.join([str(bin_dir), os.environ.get('PATH', '')])})
        patcher.start()
        self.addCleanup(patcher.stop)

    def set_port(self, adapter, outward_confirm='auto'):
        """The profile with the `mr` port and the `outward_confirm` stop (auto, so no call needs `--confirmed`)."""
        write_text(self.home / 'profile.md',
                   f'---\nmr_tool: {adapter}\nuser_stops:\n  outward_confirm: {outward_confirm}\n---\n')

    def point_origin(self, url):
        self.repo.git('remote', 'set-url' if self.has_origin else 'add', 'origin', url)
        self.has_origin = True

    def use(self, adapter, origin=None):
        self.set_port(adapter)
        self.point_origin(origin or ORIGINS[adapter])

    @property
    def fake(self):
        return {'gh': self.gh, 'glab': self.glab}[self.ADAPTER]

    @property
    def link(self):
        return LINKS[self.ADAPTER]

    def calls(self, kind):
        return [call for call in self.fake.records if call.kind == kind]

    def assert_no_tool_call(self):
        self.assertEqual((self.gh.records, self.glab.records), ([], []))

    def unit(self, link=None):
        """The unit folder with its body file, and an mr.md holding the MR line when a link is given."""
        folder = self.repo.root / '.anomaly' / UNIT
        write_text(folder / 'mr-body.md', MR_BODY_FILE)
        if link:
            write_text(folder / 'mr.md', f'MR: {link}\n')
        return folder

    def run_mr(self, action, target, *flags):
        return run_cli('mr', action, str(target), *flags, '--repo', str(self.repo.root), '--home', str(self.home))

    def mr_md_lines(self, mr_md):
        """The non-blank lines of an mr.md file."""
        return [line.strip() for line in Path(mr_md).read_text(encoding='utf-8').splitlines() if line.strip()]


class PutTests:
    """The behaviours of `mr put`, `ready` and `show` that hold for each adapter."""

    def test_put_creates_a_draft_mr_from_the_body_file_and_writes_the_link(self):
        """AC-42: the create call is a draft with the project, the title (not the Title: line) and the body."""
        folder = self.unit()
        code, out, err = self.run_mr('put', folder)
        self.assertEqual(code, 0, (out, err))
        creates = self.calls('create')
        self.assertTrue(creates, self.fake.records)
        text = creates[0].text
        self.assertIn('draft', text.lower())
        self.assertIn(MR_TITLE, text)
        self.assertIn(MR_BODY_LINE, text)
        self.assertNotIn('Title:', text)
        self.assertIn(PROJECT_PATH, text.replace('%2F', '/'))
        self.assertEqual(self.mr_md_lines(folder / 'mr.md'), [f'MR: {self.link}'])

    def test_put_updates_the_title_and_body_in_one_call_and_creates_nothing_when_mr_md_has_an_mr_line(self):
        """AC-42; a second put sends the same again."""
        folder = self.unit(link=self.link)
        for _ in range(2):
            code, out, err = self.run_mr('put', folder)
            self.assertEqual(code, 0, (out, err))
        self.assertEqual(self.calls('create'), [])
        updates = self.calls('update')
        self.assertEqual(len(updates), 2, self.fake.records)
        self.assertEqual(updates[0], updates[1])
        for part in (MR_TITLE, MR_BODY_LINE):
            self.assertIn(part, updates[0].text)
        self.assertNotIn('Title:', updates[0].text)
        self.assertEqual(self.mr_md_lines(folder / 'mr.md'), [f'MR: {self.link}'])

    def test_a_refused_update_of_the_title_and_body_prints_the_tool_message_after_one_try(self):
        folder = self.unit(link=self.link)
        answer = self.fake.run

        def refuse_update(*args, **kwargs):
            self.fake.failure = TOOL_FAILURE if classify(args) == 'update' else None
            return answer(*args, **kwargs)
        with mock.patch(f'anomaly_loop.{self.ADAPTER}.run', refuse_update):
            result = self.run_mr('put', folder)
        assert_cli_error(self, result, TOOL_FAILURE)
        updates = self.calls('update')
        self.assertEqual(len(updates), 1, self.fake.records)
        self.assertIn(MR_TITLE, updates[0].text)
        self.assertEqual(self.mr_md_lines(folder / 'mr.md'), [f'MR: {self.link}'])

    def test_ready_marks_the_mr_of_mr_md_ready_and_writes_the_tip_as_a_ready_line(self):
        """AC-43; AC-56 (D-56, Amended): after the ready call, mr.md also holds one `Ready: <tip sha> <branch>` line,
        the head and the name of the current branch, and the lines it held before are as they were."""
        folder = self.unit(link=self.link)
        before = [f'MR: {self.link}', f'Reviewed: {"a" * 40}', f'Verified: {"b" * 40}']
        write_text(folder / 'mr.md', ''.join(f'{line}\n' for line in before))
        code, out, err = self.run_mr('ready', folder)
        self.assertEqual(code, 0, (out, err))
        ready = self.calls('ready')
        self.assertTrue(ready, self.fake.records)
        self.assertRegex(ready[0].text, r'\b7\b')
        self.assertEqual(self.calls('create'), [])
        lines = self.mr_md_lines(folder / 'mr.md')
        tip = self.repo.git('rev-parse', 'HEAD').strip()
        branch = self.repo.git('branch', '--show-current').strip()
        self.assertTrue(branch)
        self.assertEqual([line for line in lines if line.startswith('Ready:')], [f'Ready: {tip} {branch}'])
        self.assertEqual([line for line in lines if not line.startswith('Ready:')], before)

    def test_a_ready_call_that_fails_after_a_good_view_writes_no_ready_line(self):
        """AC-56 (D-56): the line follows the MR tool's success; here the view of the MR answers and only the ready
        call is refused."""
        folder = self.unit(link=self.link)
        answer = self.fake.run

        def refuse_ready(*args, **kwargs):
            self.fake.failure = TOOL_FAILURE if classify(args) == 'ready' else None
            return answer(*args, **kwargs)
        with mock.patch(f'anomaly_loop.{self.ADAPTER}.run', refuse_ready):
            code, out, err = self.run_mr('ready', folder)
        self.assertNotEqual(code, 0, (out, err))
        self.assertIn(TOOL_FAILURE, out + err)
        self.assertTrue(self.calls('ready'), self.fake.records)
        self.assertEqual(self.mr_md_lines(folder / 'mr.md'), [f'MR: {self.link}'])

    def test_show_prints_the_link_and_the_state_and_changes_nothing(self):
        """AC-43: the fake says the MR is open."""
        folder = self.unit(link=self.link)
        code, out, err = self.run_mr('show', folder)
        self.assertEqual(code, 0, (out, err))
        self.assertIn(self.link, out)
        self.assertIn('open', out.lower())
        self.assertTrue(self.fake.records)
        self.assertEqual([call for call in self.fake.records if call.kind != 'show'], [])

    def test_show_prints_the_mergeable_state_of_the_mr_as_its_own_line(self):
        """AC-17 (D-41): the line is `mergeable: mergeable`, `mergeable: conflicting` or `mergeable: unknown`."""
        folder = self.unit(link=self.link)
        for set_fake, named in ((lambda: None, 'mergeable'),
                                (self.make_conflicting, 'conflicting'),
                                (self.make_unknown, 'unknown')):
            set_fake()
            with self.subTest(named=named):
                code, out, err = self.run_mr('show', folder)
                self.assertEqual(code, 0, (out, err))
                self.assertIn(f'mergeable: {named}', out.splitlines())

    def make_conflicting(self):
        self.gh.mergeable = 'CONFLICTING'
        self.glab.merge_status, self.glab.has_conflicts = 'conflict', True

    def make_unknown(self):
        self.gh.mergeable = 'UNKNOWN'
        self.glab.merge_status, self.glab.has_conflicts = 'checking', False

    def test_a_failed_adapter_call_prints_the_tool_message_and_exits_non_zero(self):
        """AC-45: put (no mr.md yet, so a create), ready and show; a failed put writes no mr.md."""
        self.fake.failure = TOOL_FAILURE
        for action in ('put', 'ready', 'show'):
            with self.subTest(action=action):
                folder = self.unit(link=None if action == 'put' else self.link)
                code, out, err = self.run_mr(action, folder)
                self.assertNotEqual(code, 0, (out, err))
                self.assertIn(TOOL_FAILURE, out + err)
                self.assertNotIn('Traceback', out + err)
                if action == 'put':
                    self.assertFalse((folder / 'mr.md').exists())

    def test_a_self_hosted_origin_is_an_error_and_nothing_is_called(self):
        """Notes: the project is read from a github.com or a gitlab.com remote only; any other host is never guessed."""
        self.point_origin(SELF_HOSTED)
        folder = self.unit()
        assert_cli_error(self, self.run_mr('put', folder))
        self.assert_no_tool_call()
        self.assertFalse((folder / 'mr.md').exists())

    def test_put_names_an_origin_on_another_host_before_a_missing_body_file(self):
        """mr.tool_and_project runs first: the origin is checked before the body file is read."""
        self.point_origin(SELF_HOSTED)
        folder = self.unit()
        (folder / 'mr-body.md').unlink()
        result = self.run_mr('put', folder)
        assert_cli_error(self, result, 'git.example.com')
        self.assertNotIn('mr body', result[2])
        self.assert_no_tool_call()


    def test_put_refuses_a_body_file_with_a_privacy_problem_and_calls_nothing(self):
        """AC-37 (Amended, cumulative review): a body file edited by hand is checked again before it leaves the machine."""
        for problem in PRIVACY_PROBLEMS:
            with self.subTest(problem=problem):
                folder = self.unit()
                write_text(folder / 'mr-body.md', f'{MR_BODY_FILE}\n{problem}\n')
                code, out, err = self.run_mr('put', folder)
                self.assertEqual(code, 2, (out, err))
                self.assertTrue(err.startswith('anomaly: '), err)
                self.assert_no_tool_call()
                self.assertFalse((folder / 'mr.md').exists())
        with self.subTest('the Title: line'):
            folder = self.unit()
            write_text(folder / 'mr-body.md', f'Title: feat(no-ticket): {PRIVACY_PROBLEMS[0]}\n\n## Why\n\n{MR_BODY_LINE}\n')
            code, out, err = self.run_mr('put', folder)
            self.assertEqual(code, 2, (out, err))
            self.assertIn('title', err.lower())
            self.assert_no_tool_call()
            self.assertFalse((folder / 'mr.md').exists())

    def test_put_and_ready_refuse_an_mr_link_of_another_project_and_change_nothing(self):
        """AC-42 and AC-43 (Amended, cumulative review): the `MR:` link names another project than the origin."""
        other = self.link.replace(PROJECT_PATH, 'other-owner/other-repo')
        folder = self.unit(link=other)
        for action in ('put', 'ready'):
            with self.subTest(action=action):
                code, out, err = self.run_mr(action, folder)
                self.assertEqual(code, 2, (out, err))
                self.assertEqual([call for call in self.fake.records if call.kind != 'show'], [])

    def test_put_and_ready_refuse_an_mr_whose_source_branch_is_not_the_current_branch_and_change_nothing(self):
        """AC-42 and AC-43 (Amended, cumulative review): the view of the MR answers another source branch."""
        self.fake.source = 'feat/another-branch'
        folder = self.unit(link=self.link)
        for action in ('put', 'ready'):
            with self.subTest(action=action):
                code, out, err = self.run_mr(action, folder)
                self.assertEqual(code, 2, (out, err))
                self.assertEqual([call for call in self.fake.records if call.kind != 'show'], [])


class GhPutTest(PutTests, PutSetup, MrCase):
    ADAPTER = 'gh'

    def test_an_origin_project_of_three_parts_is_refused_and_nothing_is_called(self):
        """AC-42 (Amended, cumulative review): the gh adapter works with `owner/name` only; a group path is a gitlab shape."""
        self.point_origin('git@github.com:a/b/c.git')
        folder = self.unit()
        assert_cli_error(self, self.run_mr('put', folder))
        self.assert_no_tool_call()
        self.assertFalse((folder / 'mr.md').exists())

    def test_show_calls_the_mr_tool_the_override_file_of_the_repo_option_names_over_the_profile(self):
        """ADR-0027: `mr_tool: gh` is only in `<home>/repos/<repo>.md`; the profile names glab, which the github.com
        origin would refuse. The repository is named by its origin remote."""
        self.set_port('glab')
        write_text(self.home / 'repos' / f"{PROJECT_PATH.split('/')[-1]}.md", '---\nmr_tool: gh\n---\n')
        code, out, err = self.run_mr('show', self.unit(link=self.link))
        self.assertEqual(code, 0, (out, err))
        self.assertIn(self.link, out)
        self.assertTrue(self.gh.records)
        self.assertEqual(self.glab.records, [])


class GlabPutTest(PutTests, PutSetup, MrCase):
    ADAPTER = 'glab'

    def test_put_starts_the_sent_title_with_draft_only_while_the_mr_is_a_draft(self):
        folder = self.unit(link=self.link)
        for draft, sent in ((True, f'Draft: {MR_TITLE}'), (False, MR_TITLE)):
            with self.subTest(draft=draft):
                self.glab.draft = draft
                code, out, err = self.run_mr('put', folder)
                self.assertEqual(code, 0, (out, err))
                self.assertIn(f'title={sent}', self.calls('update')[-1].args)

    def test_show_names_the_missing_detailed_merge_status_in_the_mergeable_line(self):
        """D-41 Amended: an answer with no `detailed_merge_status` prints the reason after `unknown`."""
        folder = self.unit(link=self.link)
        self.glab.merge_status = None
        code, out, err = self.run_mr('show', folder)
        self.assertEqual(code, 0, (out, err))
        self.assertIn('mergeable: unknown (no detailed_merge_status)', out.splitlines())


class CleanupTest(PutSetup, MrCase):
    """`mr cleanup [<target>]` (ticket 05, D-25, D-26): the MR state is the view the fake answers, the branches and
    worktrees are real, in the temporary repository."""
    ADAPTER = 'gh'
    BRANCH = 'feat/widget-list-unit'

    def make_branch(self, name, merged=True):
        """A local branch cut from main; with `merged` False it holds a commit that main lacks. Main stays checked out."""
        self.repo.git('checkout', '-q', '-b', name)
        if not merged:
            self.repo.write(f'{name.replace("/", "-")}.txt', 'work\n')
            self.repo.commit([f'{name.replace("/", "-")}.txt'], f'chore: work on {name}', DAY)
        self.repo.git('checkout', '-q', 'main')

    def unit_for(self, name, branch, number=7, ready=True):
        """A unit folder whose mr.md has the MR line of `number` and, with `ready`, a Ready line for `branch`; the
        view of MR `number` answers `branch` as its source branch."""
        folder = self.repo.root / '.anomaly' / name
        sha = self.repo.git('rev-parse', 'main').strip()
        self.gh.sources[str(number)] = branch
        link = LINKS['gh'].replace('/pull/7', f'/pull/{number}')
        write_text(folder / 'mr.md', f'MR: {link}\n' + (f'Ready: {sha} {branch}\n' if ready else ''))
        return folder

    def branches(self):
        return self.repo.git('branch', '--format=%(refname:short)').split()

    def run_cleanup(self, *target):
        return run_cli('mr', 'cleanup', *(str(item) for item in target), '--repo', str(self.repo.root),
                       '--home', str(self.home))

    def stale_worktree(self, folder_name, branch):
        """A worktree of `branch` in `folder_name` under the temp root, whose folder is then removed."""
        gone = self.root / folder_name
        self.repo.git('worktree', 'add', '-q', str(gone), branch)
        shutil.rmtree(gone)

    def test_a_merged_mr_deletes_the_ready_branch_and_only_its_stale_worktree_record(self):
        """AC-23 (Amended, cumulative review) and D-11: two worktrees whose folders were removed; the record of the
        one that holds the Ready branch goes, and that branch is deleted too (the record goes first); the record of
        the other worktree stays."""
        self.make_branch(self.BRANCH)
        self.make_branch('feat/other-unit')
        folder = self.unit_for(UNIT, self.BRANCH)
        self.stale_worktree('wt-ready', self.BRANCH)
        self.stale_worktree('wt-other', 'feat/other-unit')
        self.gh.state = 'MERGED'
        code, out, err = self.run_cleanup(folder)
        self.assertEqual(code, 0, (out, err))
        self.assertNotIn(self.BRANCH, self.branches())
        listed = self.repo.git('worktree', 'list')
        self.assertNotIn('wt-ready', listed)
        self.assertIn('wt-other', listed)
        self.assertTrue(self.calls('show'), self.gh.records)
        self.assertEqual([call for call in self.gh.records if call.kind != 'show'], [])

    def test_a_merged_mr_writes_a_merged_line_into_mr_md_and_an_open_one_does_not(self):
        """AC-30 (D-26, Amended): the record `conduct next` reads as done once the branch is gone."""
        self.make_branch(self.BRANCH)
        folder = self.unit_for(UNIT, self.BRANCH)
        self.gh.state = 'OPEN'
        self.run_cleanup(folder)
        self.assertNotIn('Merged:', (folder / 'mr.md').read_text(encoding='utf-8'))
        self.gh.state = 'MERGED'
        code, out, err = self.run_cleanup(folder)
        self.assertEqual(code, 0, (out, err))
        lines = (folder / 'mr.md').read_text(encoding='utf-8').splitlines()
        sha = self.repo.git('rev-parse', 'main').strip()
        self.assertEqual([line for line in lines if line.startswith('Merged:')], [f'Merged: {sha} {self.BRANCH}'])
        self.assertEqual([line for line in lines if line.startswith('Ready:')], [f'Ready: {sha} {self.BRANCH}'])

    def test_an_open_or_closed_mr_deletes_nothing_and_prints_the_state(self):
        """AC-24."""
        self.make_branch(self.BRANCH)
        folder = self.unit_for(UNIT, self.BRANCH)
        for state in ('OPEN', 'CLOSED'):
            with self.subTest(state=state):
                self.gh.state = state
                code, out, err = self.run_cleanup(folder)
                self.assertEqual(code, 0, (out, err))
                self.assertIn(state.lower(), out.lower())
                self.assertIn(self.BRANCH, self.branches())

    def test_a_merged_mr_of_another_source_branch_deletes_nothing_and_writes_no_merged_line(self):
        """AC-23 and D-26 (Amended, cumulative review): the view of the MR answers a source branch that is not the
        branch of the Ready line."""
        self.make_branch(self.BRANCH)
        folder = self.unit_for(UNIT, self.BRANCH)
        self.gh.sources['7'] = 'feat/another-branch'
        self.gh.state = 'MERGED'
        code, out, err = self.run_cleanup(folder)
        self.assertEqual(code, 0, (out, err))
        self.assertIn(f'the MR source is feat/another-branch, not {self.BRANCH}; nothing deleted', out)
        self.assertIn(self.BRANCH, self.branches())
        self.assertNotIn('Merged:', (folder / 'mr.md').read_text(encoding='utf-8'))

    def test_a_refused_branch_delete_keeps_the_branch_prints_gits_reason_and_exits_2(self):
        """AC-25: the branch holds a commit main lacks, so `git branch -d` refuses; `-D` would delete it."""
        self.make_branch(self.BRANCH, merged=False)
        folder = self.unit_for(UNIT, self.BRANCH)
        self.gh.state = 'MERGED'
        code, out, err = self.run_cleanup(folder)
        self.assertEqual(code, 2, (out, err))
        self.assertIn('not fully merged', out + err)
        self.assertIn(self.BRANCH, self.branches())
        sha = self.repo.git('rev-parse', 'main').strip()
        self.assertIn(f'Merged: {sha} {self.BRANCH}', (folder / 'mr.md').read_text(encoding='utf-8').splitlines())

    def test_a_target_with_nothing_to_delete_says_which_and_exits_0(self):
        """AC-26 (Amended, cumulative review): no Ready line, no MR line, no local branch, no MR tool, no origin; each
        keeps the other branch and says why."""
        self.make_branch(self.BRANCH)
        self.gh.state = 'MERGED'
        sha = self.repo.git('rev-parse', 'main').strip()
        no_mr_line = self.repo.root / '.anomaly' / 'no-mr-unit'
        cases = {
            'no Ready line': (lambda: self.unit_for(UNIT, self.BRANCH, ready=False), 'Ready'),
            'no MR line': (lambda: (write_text(no_mr_line / 'mr.md', f'Ready: {sha} {self.BRANCH}\n'), no_mr_line)[1],
                           f'no MR line in {no_mr_line / "mr.md"}; nothing deleted'),
            'no local branch': (lambda: self.unit_for(UNIT, 'feat/no-such-branch'), 'feat/no-such-branch'),
            'no MR tool': (lambda: (self.set_port(''), self.unit_for(UNIT, self.BRANCH))[1], 'core default'),
            'no origin': (lambda: (self.set_port('gh'), self.repo.git('remote', 'remove', 'origin'),
                                   self.unit_for(UNIT, self.BRANCH))[2], 'origin'),
        }
        for label, (build, word) in cases.items():
            with self.subTest(label):
                folder = build()
                before = self.branches()
                code, out, err = self.run_cleanup(folder)
                self.assertEqual(code, 0, (out, err))
                self.assertIn(word, out + err)
                self.assertEqual(self.branches(), before)
                if label not in ('no Ready line', 'no MR line', 'no local branch'):
                    self.assertEqual(self.gh.records, [])

    def test_without_a_target_each_unit_with_a_ready_line_gets_one_line(self):
        """AC-27: a merged unit loses its branch, an open one keeps it; a unit without a Ready line is not listed."""
        for branch in ('feat/merged-unit', 'feat/open-unit'):
            self.make_branch(branch)
        self.unit_for('merged-unit', 'feat/merged-unit', number=8)
        self.unit_for('open-unit', 'feat/open-unit', number=9)
        self.unit_for('plain-unit', 'feat/plain-unit', number=10, ready=False)
        self.make_branch('feat/adhoc-unit')
        self.unit_for('adhoc', 'feat/adhoc-unit', number=12)   # the ad-hoc folder is no work unit
        self.gh.states = {'8': 'MERGED', '9': 'OPEN', '10': 'MERGED', '12': 'MERGED'}
        code, out, err = self.run_cleanup()
        self.assertEqual(code, 0, (out, err))
        self.assertEqual(len([line for line in out.splitlines() if 'merged-unit' in line and 'open-unit' not in line]), 1, out)
        self.assertEqual(len([line for line in out.splitlines() if 'open-unit' in line]), 1, out)
        self.assertEqual([line for line in out.splitlines() if 'plain-unit' in line], [])
        self.assertEqual([line for line in out.splitlines() if 'adhoc' in line], [])
        self.assertEqual(self.branches().count('feat/merged-unit'), 0)
        self.assertIn('feat/open-unit', self.branches())
        self.assertIn('feat/adhoc-unit', self.branches())

    def test_without_a_target_a_refused_unit_exits_2_and_a_later_unit_is_still_deleted(self):
        """AC-25 and AC-27: the refused unit sorts first; the exit is the worst of the units."""
        self.make_branch('feat/refused-unit', merged=False)
        self.make_branch('feat/merged-unit')
        self.unit_for('a-refused-unit', 'feat/refused-unit', number=11)
        self.unit_for('merged-unit', 'feat/merged-unit', number=8)
        self.gh.states = {'8': 'MERGED', '11': 'MERGED'}
        code, out, err = self.run_cleanup()
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(len(out.splitlines()), 2, out)
        self.assertIn('feat/refused-unit', self.branches())
        self.assertNotIn('feat/merged-unit', self.branches())

    def test_without_a_target_an_error_of_one_unit_is_its_line_and_the_next_unit_still_runs(self):
        """AC-27: an MR line with no merge request number is an error for that unit only; the exit is 2."""
        self.make_branch('feat/broken-unit')
        self.make_branch('feat/merged-unit')
        sha = self.repo.git('rev-parse', 'main').strip()
        write_text(self.repo.root / '.anomaly' / 'a-broken-unit' / 'mr.md',
                   f'MR: {LINKS["gh"].replace("/pull/7", "/pull/")}\nReady: {sha} feat/broken-unit\n')
        self.unit_for('merged-unit', 'feat/merged-unit', number=8)
        self.gh.states = {'8': 'MERGED'}
        code, out, err = self.run_cleanup()
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(len([line for line in out.splitlines() if 'a-broken-unit' in line and 'no merge request number' in line]), 1, out)
        self.assertIn('feat/broken-unit', self.branches())
        self.assertNotIn('feat/merged-unit', self.branches())

    def test_without_a_target_an_unreadable_mr_file_is_its_units_line_and_the_next_unit_still_runs(self):
        """AC-27: the unit list itself reads each mr.md; one that is not UTF-8 keeps its unit in the list, so its
        error is that unit's line, exit 2."""
        self.make_branch('feat/merged-unit')
        broken = self.repo.root / '.anomaly' / 'a-broken-unit'
        broken.mkdir(parents=True)
        (broken / 'mr.md').write_bytes(b'Ready: \xff\n')
        self.unit_for('merged-unit', 'feat/merged-unit', number=8)
        self.gh.states = {'8': 'MERGED'}
        code, out, err = self.run_cleanup()
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(len([line for line in out.splitlines() if 'a-broken-unit' in line and 'not UTF-8' in line]), 1, out)
        self.assertNotIn('feat/merged-unit', self.branches())

    def test_without_a_target_a_failed_worktree_remove_keeps_the_branch_exits_2_and_the_next_unit_still_runs(self):
        """AC-27: git's `worktree remove` is stubbed to fail; no real repository makes it exit non-zero on demand."""
        real_run = mr.gitrepo.run

        def run(repo, *args, **kwargs):
            if args[:2] == ('worktree', 'remove'):
                return subprocess.CompletedProcess(['git', *args], 1, '', 'fatal: remove failed here\n')
            return real_run(repo, *args, **kwargs)

        for branch in ('feat/first-unit', 'feat/second-unit'):
            self.make_branch(branch)
        self.stale_worktree('wt-first', 'feat/first-unit')   # the first unit's record only
        self.unit_for('a-first-unit', 'feat/first-unit', number=8)
        self.unit_for('b-second-unit', 'feat/second-unit', number=9)
        self.gh.states = {'8': 'MERGED', '9': 'MERGED'}
        with mock.patch.object(mr.gitrepo, 'run', run):
            code, out, err = self.run_cleanup()
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(len([line for line in out.splitlines() if 'a-first-unit' in line and 'remove failed here' in line]), 1, out)
        self.assertIn('feat/first-unit', self.branches())
        self.assertNotIn('feat/second-unit', self.branches())

    def test_a_read_only_worktree_remove_is_left_to_the_harness_sweep_and_the_branch_is_still_deleted(self):
        """D-39: under the sandbox `.git/worktrees` is read-only, so git's `worktree remove` fails with `Read-only
        file system` (stubbed: no real repository fails it on demand); the record is named as left to the sweep.
        The stub drops the record for real first, so `git branch -d` is not refused for a branch a record holds."""
        real_run = mr.gitrepo.run

        def run(repo, *args, **kwargs):
            if args[:2] == ('worktree', 'remove'):
                real_run(repo, *args, **kwargs)
                return subprocess.CompletedProcess(['git', *args], 255, '', 'error: unable to unlink: Read-only file system\n')
            return real_run(repo, *args, **kwargs)

        self.make_branch(self.BRANCH)
        folder = self.unit_for(UNIT, self.BRANCH)
        self.stale_worktree('wt-ready', self.BRANCH)
        self.gh.state = 'MERGED'
        with mock.patch.object(mr.gitrepo, 'run', run):
            code, out, err = self.run_cleanup(folder)
        self.assertEqual(code, 0, (out, err))
        self.assertIn(f'{UNIT}: the worktree record of {self.BRANCH} is left to the harness sweep (read-only under the sandbox)',
                      out.splitlines())
        self.assertNotIn(self.BRANCH, self.branches())

    def test_a_read_only_worktree_remove_with_a_refused_branch_delete_prints_both_lines_and_exits_2(self):
        """D-39: the record stays, so `git branch -d` refuses the branch a record holds; the sweep line still prints."""
        real_run = mr.gitrepo.run

        def run(repo, *args, **kwargs):
            if args[:2] == ('worktree', 'remove'):
                return subprocess.CompletedProcess(['git', *args], 255, '', 'error: unable to unlink: Read-only file system\n')
            return real_run(repo, *args, **kwargs)

        self.make_branch(self.BRANCH)
        folder = self.unit_for(UNIT, self.BRANCH)
        self.stale_worktree('wt-ready', self.BRANCH)
        self.gh.state = 'MERGED'
        with mock.patch.object(mr.gitrepo, 'run', run):
            code, out, err = self.run_cleanup(folder)
        self.assertEqual(code, 2, (out, err))
        lines = out.splitlines()
        self.assertEqual(len(lines), 2, out)
        self.assertIn('is left to the harness sweep', lines[0])
        self.assertIn('git branch -d refused', lines[1])
        self.assertIn(self.BRANCH, self.branches())


class PrintOnlyTest(PutSetup, MrCase):
    def assert_printed_and_unchanged(self, folder):
        code, out, err = self.run_mr('put', folder)
        self.assertEqual(code, 0, (out, err))
        self.assertIn(MR_TITLE, out)
        self.assertIn(MR_BODY_LINE, out)
        self.assert_no_tool_call()
        self.assertFalse((folder / 'mr.md').exists())

    def test_with_the_mr_port_on_its_core_default_put_prints_the_title_and_body_and_calls_nothing(self):
        """AC-44: a github.com origin, no profile."""
        self.point_origin(ORIGINS['gh'])
        self.assert_printed_and_unchanged(self.unit())

    def test_with_no_origin_put_prints_the_title_and_body_and_calls_nothing(self):
        """AC-44: the port names an adapter, the repository has no origin."""
        self.set_port('gh')
        self.assert_printed_and_unchanged(self.unit())

    def test_with_no_mr_to_mark_ready_ready_writes_the_ready_line_calls_nothing_and_says_so_in_one_line(self):
        """D-56 Amended 2026-10-24 (done only after ship): with no origin (the port names gh), then on the core
        default (no port, a github.com origin), `ready` for a unit with no MR line writes `Ready: <head> <branch>`
        and prints one line; `show` is still an error."""
        tip = self.repo.git('rev-parse', 'HEAD').strip()
        branch = 'feat/demo-unit'
        self.repo.git('checkout', '-q', '-b', branch)   # not the base branch, which `ready` refuses here
        for label, port, origin in (('no origin', 'gh', None), ('core default', '', ORIGINS['gh'])):
            with self.subTest(label):
                self.set_port(port)
                if origin:
                    self.point_origin(origin)
                folder = self.unit()
                (folder / 'mr.md').unlink(missing_ok=True)
                code, out, err = self.run_mr('ready', folder)
                self.assertEqual((code, err), (0, ''), out)
                self.assertEqual(len(out.splitlines()), 1, out)
                self.assertEqual(self.mr_md_lines(folder / 'mr.md'), [f'Ready: {tip} {branch}'])
                assert_cli_error(self, self.run_mr('show', folder))
                self.assert_no_tool_call()

    def test_with_no_mr_to_mark_ready_ready_on_the_base_branch_is_an_error_and_writes_nothing(self):
        """The `Ready:` line names the integration branch, never the repo base (the core default `main` here)."""
        self.assertEqual(self.repo.git('branch', '--show-current').strip(), 'main')
        folder = self.unit()
        assert_cli_error(self, self.run_mr('ready', folder), 'main')
        self.assertFalse((folder / 'mr.md').exists())
        self.assert_no_tool_call()

    def test_with_no_mr_to_mark_ready_ready_on_a_detached_head_is_an_error_and_writes_nothing(self):
        """D-56 Amended 2026-10-24: a `Ready:` line needs the branch it ran on."""
        self.repo.git('checkout', '-q', '--detach')
        folder = self.unit()
        assert_cli_error(self, self.run_mr('ready', folder), 'detached')
        self.assertFalse((folder / 'mr.md').exists())


class UnknownAdapterTest(PutSetup, MrCase):
    def test_an_mr_port_value_that_is_no_adapter_is_one_error_naming_the_known_ones(self):
        """AC-45: `put`, `ready` and `show` all check the value before any call."""
        self.use('carrier-pigeon', origin=ORIGINS['gh'])
        folder = self.unit(link=LINKS['gh'])
        for action in ('put', 'ready', 'show'):
            with self.subTest(action=action):
                result = self.run_mr(action, folder)
                assert_cli_error(self, result, 'carrier-pigeon')
                self.assertRegex(result[2], r'\bglab\b')
                self.assertRegex(result[2], r'\bgh\b')
                self.assertEqual(result[1], '')
        self.assert_no_tool_call()


class AdhocPutTest(PutSetup, AdhocCase):
    ADAPTER = 'gh'

    def test_put_for_an_adhoc_ticket_reads_and_writes_the_sibling_files(self):
        """AC-42 and the Amended line: `<stem>.mr-body.md` in, `<stem>.mr.md` out, no `mr.md` in the adhoc folder."""
        write_text(self.body_file(), MR_BODY_FILE)
        code, out, err = self.run_mr('put', self.ticket)
        self.assertEqual(code, 0, (out, err))
        creates = self.calls('create')
        self.assertTrue(creates, self.fake.records)
        self.assertIn(MR_TITLE, creates[0].text)
        self.assertIn(MR_BODY_LINE, creates[0].text)
        sibling = self.ticket.with_name(self.ticket.stem + '.mr.md')
        self.assertEqual(self.mr_md_lines(sibling), [f'MR: {self.link}'])
        self.assertFalse((self.ticket.parent / 'mr.md').exists())

    def test_ready_for_an_adhoc_ticket_calls_the_tool_and_leaves_its_mr_only_file(self):
        """AC-56 (Amended): `Ready:` is written for a unit target only."""
        write_text(self.body_file(), MR_BODY_FILE)
        self.assertEqual(self.run_mr('put', self.ticket)[0], 0)
        code, out, err = self.run_mr('ready', self.ticket)
        self.assertEqual(code, 0, (out, err))
        self.assertTrue(self.calls('ready'), self.fake.records)
        sibling = self.ticket.with_name(self.ticket.stem + '.mr.md')
        self.assertEqual(self.mr_md_lines(sibling), [f'MR: {self.link}'])


class GateLineTest(MrCase):
    """AC-46 in a temporary git repository: c1 (base), c2 (the tip of branch `feat/gate-demo`), c3 on main."""

    def setUp(self):
        super().setUp()
        self.c1 = self.repo.git('rev-parse', 'HEAD').strip()
        self.repo.write('src/two.txt', 'two\n')
        self.c2 = self.repo.commit(['src/two.txt'], 'feat: two', DAY)
        self.repo.git('branch', 'feat/gate-demo')
        self.repo.write('src/three.txt', 'three\n')
        self.repo.commit(['src/three.txt'], 'feat: three', DAY)
        self.folder = self.repo.root / '.anomaly' / UNIT
        write_text(self.folder / 'stories.md', '# A unit\n')

    def run_gate(self, action, ref):
        return run_cli('mr', action, str(self.folder), ref, '--repo', str(self.repo.root), '--home', str(self.home))

    def test_reviewed_and_verified_write_the_full_id_of_a_short_ref_and_of_a_branch_name(self):
        """AC-46."""
        for action, ref in (('reviewed', self.c1[:7]), ('verified', 'feat/gate-demo')):
            code, out, err = self.run_gate(action, ref)
            self.assertEqual(code, 0, (action, out, err))
        lines = [line.strip() for line in (self.folder / 'mr.md').read_text(encoding='utf-8').splitlines()]
        self.assertIn(f'Reviewed: {self.c1}', lines)
        self.assertIn(f'Verified: {self.c2}', lines)

    def test_reviewed_and_verified_keep_the_ready_line(self):
        """AC-56 (Amended): `Ready` is one of the mr.md lines, so a gate write does not drop it."""
        write_text(self.folder / 'mr.md', f'MR: {LINKS["gh"]}\nReady: {self.c2} feat/gate-demo\n')
        for action in ('reviewed', 'verified'):
            with self.subTest(action=action):
                code, out, err = self.run_gate(action, self.c1)
                self.assertEqual(code, 0, (action, out, err))
                lines = [line.strip() for line in (self.folder / 'mr.md').read_text(encoding='utf-8').splitlines()]
                self.assertIn(f'Ready: {self.c2} feat/gate-demo', lines)
                self.assertIn(f'MR: {LINKS["gh"]}', lines)

    def test_a_ref_that_names_no_commit_is_an_error_and_writes_nothing(self):
        """AC-46."""
        for action in ('reviewed', 'verified'):
            with self.subTest(action=action):
                assert_cli_error(self, self.run_gate(action, 'no-such-ref'), 'no-such-ref')
                self.assertFalse((self.folder / 'mr.md').exists())

    def put_ticket(self, number, slug, *proofs):
        """A done ticket of the unit with one `Proof:` line per entry of `proofs`, as `ticket proof` writes them."""
        text = slice_ticket(number, status='done').replace('Status: done\n', 'Status: done\n' + ''.join(f'Proof: {p}\n' for p in proofs))
        write_text(self.folder / 'tickets' / f'{number}-{slug}.md', text)

    def test_verified_refuses_while_a_ticket_has_an_open_look_wave_proof_naming_the_ticket_and_writes_nothing(self):
        """AC-34 (D-30): `Proof: look wave <n>` is open until the wave's report path replaces it; the refusal names the ticket
        that holds it, not one whose look proof is closed."""
        self.put_ticket('01', 'alpha', 'look .anomaly/demo-unit/proof/01-look.md')
        self.put_ticket('02', 'bravo', 'look wave 3')
        result = self.run_gate('verified', self.c2)
        assert_cli_error(self, result, '02-bravo', 'ticket proof <ticket> look <report path>')
        self.assertNotIn('01-alpha', result[2])
        self.assertRegex(result[2], r'(?i)\bUI[ _-]?check\b')
        self.assertNotRegex(result[2], r'(?i)\bwave(?:’s|\'s)? (?:ui[ _-]?check|report|check)\b')
        self.assertFalse((self.folder / 'mr.md').exists())

    def test_verified_passes_once_the_wave_proof_is_a_report_path_and_reviewed_ignores_an_open_wave_proof(self):
        """AC-34 (D-30): a report path that merely contains the word `wave`, and a `measure` proof, are not open wave proofs;
        only `verified` reads the proofs."""
        self.put_ticket('01', 'alpha', 'look .anomaly/demo-unit/proof/wave-3-look.md', 'measure wc -l a.py = 4')
        self.put_ticket('02', 'bravo', 'look wave 3')
        code, out, err = self.run_gate('reviewed', self.c2)
        self.assertEqual(code, 0, (out, err))
        self.put_ticket('02', 'bravo', 'look .anomaly/demo-unit/proof/02-look.md')
        code, out, err = self.run_gate('verified', self.c2)
        self.assertEqual(code, 0, (out, err))
        self.assertIn(f'Verified: {self.c2}', (self.folder / 'mr.md').read_text(encoding='utf-8').splitlines())


class FinishTest(MrCase):
    """`mr finish <work unit folder> --open '<item>' --breaking '<item>'` (mr-body-finish-results ticket 01): one
    `Open: <item>` or `Breaking: <item>` line per item in `<folder>/finish.md`, nothing written on a refusal."""

    def setUp(self):
        super().setUp()
        self.folder = self.repo.root / '.anomaly' / UNIT
        write_text(self.folder / 'stories.md', '# A unit\n')
        self.finish_file = self.folder / 'finish.md'

    def finish(self, *options, target=None):
        return run_cli('mr', 'finish', str(target or self.folder), *options, '--home', str(self.home))

    def lines(self):
        return self.finish_file.read_text(encoding='utf-8').splitlines()

    def test_open_creates_the_file_appends_the_open_line_and_prints_the_path(self):
        """AC-1."""
        self.assertFalse(self.finish_file.exists())
        code, out, err = self.finish('--open', ANSWERED)
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn(str(self.finish_file), out)
        self.assertEqual(self.lines(), [f'Open: {ANSWERED}'])
        code, out, err = self.finish('--open', 'second item — later: me, 2026-12-20 redo')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [f'Open: {ANSWERED}', 'Open: second item — later: me, 2026-12-20 redo'])

    def test_an_open_item_with_no_accepted_or_later_answer_is_refused_and_writes_nothing(self):
        """AC-23, D-31: the answer is ` — accepted: ` or ` — later: ` followed by text; a bare dash or an empty
        answer is no answer."""
        for item in (OPEN_ITEM, f'{OPEN_ITEM} — fixed later', f'{OPEN_ITEM} — accepted: ', f'{OPEN_ITEM} — later:',
                     f'{OPEN_ITEM} accepted: no dash'):
            with self.subTest(item=item):
                assert_cli_error(self, self.finish('--open', item), '--open')
                self.assertFalse(self.finish_file.exists())
        assert_cli_error(self, self.finish('--breaking', BREAKING[0], '--open', OPEN_ITEM), '--open')
        self.assertFalse(self.finish_file.exists())

    def test_breaking_and_several_options_are_written_in_the_order_given(self):
        """AC-2."""
        code, out, err = self.finish('--breaking', BREAKING[0], '--open', 'first open — accepted: ok',
                                     '--breaking', BREAKING[1], '--open', 'second open — accepted: ok')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [f'Breaking: {BREAKING[0]}', 'Open: first open — accepted: ok',
                                        f'Breaking: {BREAKING[1]}', 'Open: second open — accepted: ok'])

    def test_a_call_with_no_option_is_refused_naming_both_options_and_writes_nothing(self):
        """AC-3."""
        assert_cli_error(self, self.finish(), '--open', '--breaking')
        self.assertFalse(self.finish_file.exists())

    def test_an_item_with_a_line_break_or_a_privacy_problem_is_refused_naming_its_option_and_writes_nothing(self):
        """AC-4: also when an earlier item of the same call is fine."""
        cases = (('--open', 'first line\nsecond line'), ('--breaking', 'first line\nsecond line'),
                 ('--open', PRIVACY_PROBLEMS[0]), ('--breaking', PRIVACY_PROBLEMS[1]))
        for option, item in cases:
            with self.subTest(option=option, item=item):
                assert_cli_error(self, self.finish(option, item), option)
                self.assertFalse(self.finish_file.exists())
                assert_cli_error(self, self.finish('--open', ANSWERED, option, item), option)
                self.assertFalse(self.finish_file.exists())

    def test_a_refused_call_leaves_the_lines_already_in_the_file_as_they_were(self):
        """AC-4."""
        self.assertEqual(self.finish('--open', ANSWERED)[0], 0)
        before = self.finish_file.read_bytes()
        assert_cli_error(self, self.finish('--breaking', BREAKING[0], '--open', PRIVACY_PROBLEMS[0]), '--open')
        self.assertEqual(self.finish_file.read_bytes(), before)

    def test_a_line_already_in_the_file_or_given_earlier_in_the_call_is_not_written_again(self):
        """AC-5."""
        new = 'new item — accepted: ok'
        write_text(self.finish_file, f'Open: {ANSWERED}\n')
        code, out, err = self.finish('--open', ANSWERED)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [f'Open: {ANSWERED}'])
        code, out, err = self.finish('--open', new, '--breaking', BREAKING[0], '--open', new,
                                     '--breaking', BREAKING[0], '--open', ANSWERED)
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.lines(), [f'Open: {ANSWERED}', f'Open: {new}', f'Breaking: {BREAKING[0]}'])

    def test_a_crlf_file_keeps_crlf_throughout_and_the_new_lines_end_with_crlf(self):
        """D-8 (the `log add` line-ending rule): a CRLF file stays CRLF."""
        self.finish_file.write_bytes(b'Open: old item\r\n')
        code, out, err = self.finish('--open', 'new item — accepted: ok', '--breaking', BREAKING[0])
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.finish_file.read_bytes(),
                         f'Open: old item\r\nOpen: new item — accepted: ok\r\nBreaking: {BREAKING[0]}\r\n'.encode('utf-8'))

    def test_a_file_without_a_final_newline_gets_one_before_the_new_line_and_ends_with_one(self):
        """D-8 (the `log add` line-ending rule): the old last line is not joined to the new one."""
        self.finish_file.write_bytes(b'Open: old item')
        code, out, err = self.finish('--open', 'new item — accepted: ok')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.finish_file.read_bytes(), 'Open: old item\nOpen: new item — accepted: ok\n'.encode('utf-8'))

    def test_an_ad_hoc_ticket_and_a_missing_folder_are_refused_with_an_error(self):
        """AC-6."""
        code, out, err = run_cli('ticket', 'adhoc', 'make the widget list handle empty input', '--slug', 'fix-widget-list',
                                 '--repo', str(self.repo.root), '--home', str(self.home))
        self.assertEqual((code, err), (0, ''))
        ticket = Path(out.strip())
        assert_cli_error(self, self.finish('--open', ANSWERED, target=ticket), str(ticket))
        self.assertEqual(list(ticket.parent.glob('*finish*')), [])
        missing = self.root / 'missing'
        assert_cli_error(self, self.finish('--open', ANSWERED, target=missing), str(missing))
        self.assertFalse(missing.exists())

    def test_a_finish_file_that_is_a_symbolic_link_is_refused_and_its_target_is_left_alone(self):
        """AC-6."""
        outside = self.root / 'outside.md'
        write_text(outside, 'Open: elsewhere\n')
        try:
            os.symlink(outside, self.finish_file)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'cannot make a symlink here: {error}')
        assert_cli_error(self, self.finish('--open', ANSWERED), 'finish.md')
        self.assertEqual(outside.read_text(encoding='utf-8'), 'Open: elsewhere\n')

    def test_a_link_made_after_the_check_is_refused_at_the_append_with_the_finish_errors_and_writes_nothing(self):
        """Cumulative review: the check before the read is skipped, as when a link appears after it; the append's
        own refusals (`files.append_text` with `single_link`) reach the user as the symlink and hard link errors."""
        write_text(self.finish_file, 'Open: old item\n')
        other = self.root / 'other.md'
        write_text(other, 'other\n')
        with mock.patch.object(mr.files, 'check_single_link'):
            with mock.patch.object(mr.files.os, 'fstat', return_value=os.stat(other)):
                assert_cli_error(self, self.finish('--open', ANSWERED), 'finish.md is a symlink, refused')
            os.link(self.finish_file, self.root / 'second.md')
            assert_cli_error(self, self.finish('--open', ANSWERED), 'finish.md is a hard link, refused')
        self.assertEqual(self.finish_file.read_bytes(), b'Open: old item\n')


class BlockedGlabTest(PutSetup, MrCase):
    """A `glab` that the sandbox blocks. The fake stands at `subprocess.run`, so the wrapper's own reading of a start
    failure and of the tool's text is what runs; git still runs for real. Every path is in POSIX form and the machine
    reads as POSIX (`posix_terminal`), so the terminal line is possible on any OS."""
    ADAPTER = 'glab'
    # (action, the MR file has an MR line, the kind of the call that is blocked)
    CALLS = (('put', True, 'show'), ('put', True, 'update'), ('put', False, 'create'),
             ('ready', True, 'show'), ('ready', True, 'ready'), ('show', True, 'show'))

    @contextlib.contextmanager
    def glab_fails(self, outcome, blocked):
        """Every `glab` call that `blocked(args)` picks ends in `outcome` (an exception, or the stderr text of a
        failed call); any other call is answered by FakeMrGlab."""
        real = subprocess.run

        def fake(command, *args, **kwargs):
            if Path(command[0]).stem != 'glab':
                return real(command, *args, **kwargs)
            call = command[1:]
            if not blocked(call):
                return self.glab.run(*call)
            self.glab.records.append(record(call, kwargs))
            if isinstance(outcome, Exception):
                raise outcome
            return finished('glab', call, code=1, stderr=outcome)

        self.glab.records.clear()
        with mock.patch('anomaly_loop.glab.run', REAL_GLAB_RUN), mock.patch('subprocess.run', fake), \
                mock.patch('anomaly_loop.glab.pause', self.glab.pauses.append):
            yield

    def state_of(self, link):
        """The unit folder, its MR file holding an MR line and an older Ready line, or absent without `link`."""
        folder = self.unit()
        (folder / 'mr.md').unlink(missing_ok=True)
        if link:
            write_text(folder / 'mr.md', f'MR: {self.link}\nReady: {"a" * 40} feat/old\n')
        return folder

    def argv(self, action, target, *flags):
        return ['mr', action, target.as_posix(), *flags, '--repo', self.repo.root.as_posix()]

    def run_blocked(self, argv, home=True, environ=None):
        return run_cli(*argv, *(['--home', self.home.as_posix()] if home else []), environ=environ)

    def terminal_lines(self, out):
        return [line for line in out.splitlines() if line.startswith(denied.PREFIX)]

    def assert_refused_as_before(self, result):
        assert_cli_error(self, result)
        self.assertEqual(self.terminal_lines(result[1]), [], result)

    def test_a_blocked_view_or_write_prints_the_terminal_line_once_exits_6_and_leaves_the_mr_file(self):
        outcomes = (('a file it may not open', BLOCKED_TEXT, BLOCKED_TEXT),
                    ('cannot start', PermissionError(13, 'Permission denied'), 'cannot run glab: '))
        for name, outcome, cause in outcomes:
            for action, link, kind in self.CALLS:
                with self.subTest(outcome=name, action=action, link=link, blocked=kind):
                    folder = self.state_of(link)
                    before = (folder / 'mr.md').read_bytes() if link else None
                    with posix_terminal(), self.glab_fails(outcome, lambda call: classify(call) == kind):
                        code, out, err = self.run_blocked(self.argv(action, folder))
                    self.assertTrue(self.calls(kind), self.glab.records)
                    self.assertEqual(code, 6, (out, err))
                    self.assertEqual(len(self.terminal_lines(out)), 1, (out, err))
                    notes = [line for line in err.splitlines() if line.startswith('note: ')]
                    self.assertEqual(len(notes), 1, (out, err))
                    self.assertIn(cause, notes[0])
                    if link:
                        self.assertEqual((folder / 'mr.md').read_bytes(), before)
                    else:
                        self.assertFalse((folder / 'mr.md').exists())

    def test_the_note_on_the_cause_replaces_a_character_that_could_hide_the_terminal_line(self):
        argv = self.argv('show', self.state_of(True))
        with posix_terminal(), self.glab_fails(f'{BLOCKED_TEXT}\x1b[8m', lambda call: True):
            code, out, err = self.run_blocked(argv)
        self.assertEqual(code, 6, (out, err))
        self.assertNotIn('\x1b', err)
        self.assertIn(f'{BLOCKED_TEXT}?[8m', err)

    def test_the_terminal_line_repeats_the_call_from_the_current_folder_with_confirmed_only_when_it_had_it(self):
        for action, flags in (('put', ()), ('put', ('--confirmed',)), ('ready', ()), ('ready', ('--confirmed',)),
                              ('show', ())):
            with self.subTest(action=action, flags=flags):
                argv = [*self.argv(action, self.state_of(True), *flags), '--home', self.home.as_posix()]
                with posix_terminal('/home/u/my work'), self.glab_fails(BLOCKED_TEXT, lambda call: True):
                    code, out, err = run_cli(*argv)
                expected = denied.PREFIX + "cd '/home/u/my work' && " + shlex.join(
                    ['/usr/bin/python3', '/opt/anomaly/scripts/anomaly.py', *argv])
                self.assertEqual(self.terminal_lines(out), [expected], (code, err))

    def test_the_terminal_line_of_a_call_without_home_ends_with_the_home_the_call_used(self):
        for action in ('put', 'ready', 'show'):
            with self.subTest(action=action):
                argv = self.argv(action, self.state_of(True))
                with posix_terminal(), self.glab_fails(BLOCKED_TEXT, lambda call: True):
                    code, out, err = self.run_blocked(argv, home=False,
                                                      environ={'ANOMALY_HOME': self.home.as_posix()})
                expected = denied.PREFIX + 'cd /home/u/work/app && ' + shlex.join(
                    ['/usr/bin/python3', '/opt/anomaly/scripts/anomaly.py', *argv, '--home', self.home.as_posix()])
                self.assertEqual(self.terminal_lines(out), [expected], (code, err))

    def test_any_other_glab_failure_is_one_anomaly_line_and_exit_2_with_no_terminal_line(self):
        outcomes = (('not installed', FileNotFoundError()),
                    ('network error', 'dial tcp: connection refused'),
                    ('HTTP 403 in the shape of a file error', 'cannot open this project: permission denied (HTTP 403)'))
        for name, outcome in outcomes:
            for action, link, kind in self.CALLS:
                with self.subTest(outcome=name, action=action, link=link, failed=kind):
                    folder = self.state_of(link)
                    with posix_terminal(), self.glab_fails(outcome, lambda call: classify(call) == kind):
                        result = self.run_blocked(self.argv(action, folder))
                    self.assert_refused_as_before(result)

    def test_on_native_windows_a_blocked_glab_is_one_anomaly_line_and_exit_2_with_no_terminal_line(self):
        for action, link, kind in self.CALLS:
            with self.subTest(action=action, link=link, blocked=kind):
                folder = self.state_of(link)
                with posix_terminal(), mock.patch('sys.platform', 'win32'), \
                        self.glab_fails(BLOCKED_TEXT, lambda call: classify(call) == kind):
                    result = self.run_blocked(self.argv(action, folder))
                self.assert_refused_as_before(result)

    def test_a_command_that_is_not_safe_to_paste_is_one_anomaly_line_and_exit_2_with_no_terminal_line(self):
        folder = self.state_of(True)
        quoted_unit = self.repo.root / '.anomaly' / "o'x-unit"
        write_text(quoted_unit / 'mr.md', f'MR: {self.link}\n')
        quoted_home = self.root / "o'x-home"
        write_text(quoted_home / 'profile.md', (self.home / 'profile.md').read_text(encoding='utf-8'))
        cases = (('an argument', quoted_unit, contextlib.nullcontext, '/home/u/work/app', None),
                 ('the current folder', folder, contextlib.nullcontext, "/home/o'x", None),
                 ('the interpreter path', folder,
                  lambda: mock.patch.object(denied.sys, 'executable', "/home/o'x/bin/python3"), '/home/u/work/app', None),
                 ('the script path', folder,
                  lambda: mock.patch.object(denied, 'ENTRY', PurePosixPath("/home/o'x/anomaly.py")),
                  '/home/u/work/app', None),
                 ('the added --home', folder, contextlib.nullcontext, '/home/u/work/app', quoted_home))
        for name, target, patch, cwd, added_home in cases:
            with self.subTest(name):
                environ = {'ANOMALY_HOME': added_home.as_posix()} if added_home else None
                with posix_terminal(cwd), patch(), self.glab_fails(BLOCKED_TEXT, lambda call: True):
                    result = self.run_blocked(self.argv('show', target), home=not added_home, environ=environ)
                self.assertTrue(self.glab.records)
                self.assert_refused_as_before(result)

    def test_a_blocked_glab_in_cleanup_is_its_units_line_and_exit_2_and_the_next_unit_still_runs(self):
        units = {}
        for number, name in ((8, 'a-blocked-unit'), (9, 'b-open-unit')):
            branch = f'feat/{name}'
            self.repo.git('branch', branch)
            units[name] = self.repo.root / '.anomaly' / name
            link = self.link.replace('/merge_requests/7', f'/merge_requests/{number}')
            write_text(units[name] / 'mr.md', f'MR: {link}\nReady: {"a" * 40} {branch}\n')
        blocked = lambda call: call[-1].endswith('/merge_requests/8')
        common = ['--repo', self.repo.root.as_posix()]
        with posix_terminal(), self.glab_fails(BLOCKED_TEXT, blocked):
            with_target = self.run_blocked(['mr', 'cleanup', units['a-blocked-unit'].as_posix(), *common])
            code, out, err = self.run_blocked(['mr', 'cleanup', *common])
        self.assert_refused_as_before(with_target)
        self.assertEqual(code, 2, (out, err))
        lines = out.splitlines()
        self.assertEqual(len(lines), 2, out)
        self.assertTrue(lines[0].startswith('a-blocked-unit: ') and 'permission denied' in lines[0], out)
        self.assertEqual(lines[1], 'b-open-unit: the MR is open; nothing deleted')


if __name__ == '__main__':
    unittest.main()
