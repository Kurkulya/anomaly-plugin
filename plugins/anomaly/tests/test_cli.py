import contextlib
import io
import json
import os
import re
import sys
import tempfile
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from anomaly_loop import addenda, cli, conduct, constants, frontmatter, gitrepo, lens, mr_body, paths, raised_report, records, repolayer, upgrade, worklog
from tests.fixtures import NOW, PLUGIN, SID, assert_cli_error, assistant, run_cli, ts, user, write_jsonl
from tests.test_pipeline_files import ALLOWED_TOOLS_SKILLS, refused

FULL_PROFILE = """---
tracker: local markdown files
glossary_file: CONTEXT.md
ticket_key: PRJ\\d+
branch_pattern: <type>/<key>/<slug>
commit_style: <type>(<key>): <summary>
implementers:
  stack-a: agent-one
mr_tool: some-skill
verify_ui: some-checker
issue_source: a tracker
---
"""


class RegistryTest(unittest.TestCase):
    def test_every_command_module_resolves_and_registers_its_subcommand(self):
        self.assertEqual(len(cli.COMMANDS), len(set(cli.COMMANDS)))
        parser = cli.build_parser()
        for name in ('measure', 'digest'):
            self.assertTrue(callable(parser.parse_args([name]).handler))


class SkillFileTest(unittest.TestCase):
    RULES_DOC = PLUGIN / 'skills' / 'review' / 'rules-mode.md'
    DOCS_AGENT = PLUGIN / 'agents' / 'docs.md'
    REVIEW_SKILL = PLUGIN / 'skills' / 'review' / 'SKILL.md'
    REVIEW_BRIEF = PLUGIN / 'skills' / 'review' / 'BRIEFS.md'
    BUILD_SKILL = PLUGIN / 'skills' / 'build' / 'SKILL.md'
    BUILD_UI_DOC = BUILD_SKILL.parent / 'UI-CHECK.md'
    BUILD_DOC_NAMES = ('BRIEFS.md', 'TEST-WRITER.md', 'WORKTREE.md', BUILD_UI_DOC.name, 'ROUTES.md', 'LIGHT-PATH.md', 'MERGE-CLOSE.md')   # the build skill's extra docs, each loaded only when used (AC-42)
    # ADR-0050: one byte budget per actor, the summed size of the files it loads plus 10% headroom; a file loaded by two actors counts in both.
    # Growth past a budget stops the build and asks the user; an approved raise is one edit of the number with a note here.
    # Reset at ticket 06 (ADR-0050, D-2): each budget is its actor's file total plus 10%, floored.
    # Raised for skills/build/BRIEFS.md rules (D-54 of the plugin-hardening unit, ADR-0050): fix 6086 -> 6886, implementer 11707 -> 12307.
    # Raised for the D-30 deferred line of the sandbox-fence-design unit (ADR-0050): runner 44371 -> 44571. Raised for the conduct sandbox-route sentence (unit-folder-readonly-in-worktree, ADR-0062): main 166400 -> 167100 (166700 at the fix, 300 B more at its review round 1, 100 B more at its review round 2 for the Merge step 3 conflict clause). Raised for the finish fix round (D-24 Amended, ADR-0062): main 167100 -> 167440, the isolated dispatch of FINISH.md steps 17 and 18, RUNNER.md item 1 and the PARALLEL.md step 2 stop; second round: 167440 -> 167395 (sum 167379), RUNNER.md item 1 says there is no inline fallback; third round: 167395 -> 167470 (sum 167454), the same clause on RUNNER.md item 2. Raised for the interview round layout (adhoc interview-question-layout, ADR-0063): main 167470 -> 168300. Raised for skills/build/BRIEFS.md rules (D-7, D-8, D-9 of the audit-2026-12 unit; D-10, D-11, D-12, ADR-0050): runner 45000 -> 46000, implementer 12307 -> 12707, fix 6886 -> 7186. Raised for the review skill's severity and round rules (finding-records ticket 05, ADR-0050): main 168300 -> 168900, runner 46000 -> 46600; and for the same skill's `--lower` clause in the cumulative-review fix (finding-records): main 168900 -> 168950, runner 46600 -> 46650. Raised for the lens adapter dispatch rules (lens-adapters ticket 03, D-17 Amended, ADR-0050): runner 46650 -> 47950. Raised for the lens adapter brief's security checks and read-only rule (lens-adapters fix round, D-5 Amended, ADR-0050): runner 47950 -> 48250. Raised for build's touched tests under `full verify: at finish` (lighter-build ticket 06, D-29 Amended, ADR-0050): runner 48250 -> 48800. Raised for conduct's `full verify: at finish` input (lighter-build ticket 10, D-29 Amended, ADR-0050): runner 48800 -> 48900. Raised for the second `build verify` CLI line, the one with `--green` (lighter-build fix round, ADR-0088, ADR-0050): runner 48900 -> 48950 (sum 48947). Raised for the held rule under `lows: at finish` (review-economy ticket 04, D-42 Amended, ADR-0091): runner 48950 -> 49950, main 168950 -> 170450. Raised for the finish clause of the delta-round `Open:` sentence (review-economy ticket 05 fix round, D-42 Amended, ADR-0091): runner 49950 -> 50000 (sum 49998). Raised for the size band of slice and the plan reviewer (review-economy ticket 06, D-42 Amended, ADR-0092): main 170450 -> 170800 (sum 170753). Raised for the held close CLI lines and the step-18 actor clause (review-economy fix round 1, A1, D-42 Amended, ADR-0091): main 170800 -> 171000 (sum 170983); second round, the held-line wording of formats.md (held line 1): 171000 -> 171050 (sum 171017). Raised for the `held add` and `held close` CLI lines (open-items-by-kind ticket 01, D-21 Amended, ADR-0094): runner 50000 -> 50035, main 171050 -> 171105 (both equal to the sum). Raised for build's held rule by kind (open-items-by-kind ticket 03, D-21 Amended, ADR-0094): runner 50035 -> 50395 (the sum was 50394), main 171105 -> 171465 (equal to the sum; ui-check stays at 4829, its sum is 4762). Raised for the finish batch question and the `open_items` stop (open-items-by-kind ticket 04, D-21 Amended, ADR-0094): runner 50395 -> 50546, main 171465 -> 173644 (both equal to the sum); fix round 1 (Blocker or High after `finish_cap`, the second question at the end of step 19): main 173644 -> 173849 (equal to the sum); fix round 2 (a fix answer in the second question, step 19): main 173849 -> 174071 (equal to the sum). Raised for conduct's held look differences, the detach log line and the kickoff line (open-items-by-kind ticket 05, D-21 Amended, ADR-0094): main 174071 -> 174517 (equal to the sum); fix round 1 (the finish look difference line, WAVES.md step 6): main 174517 -> 174700 (equal to the sum); fix round 2 (the `held close` of that line): main 174700 -> 174865 (equal to the sum). Raised for the docs of kinds, endings and both MR body sections (open-items-by-kind ticket 06, D-21 Amended, ADR-0094): main 174865 -> 175279 (equal to the sum). Raised for the open-items-by-kind finish fixes, D-21 Amended, ADR-0094: main 175279 -> 175504, runner 50546 -> 50563 (both equal to the sum). Raised for check 10, the `Edge:` prefix and the reader rules (spec-edge-table ticket 01, D-16 Amended, ADR-0096): main 175504 -> 176653, runner 50563 -> 50676, implementer 12707 -> 12765 (each equal to the sum); fix round 1 (the TEST-WRITER.md edge bullet, the `specify` ending in boundaries.md): main 176653 -> 176722, runner 50676 -> 50712, implementer 12765 -> 12801 (each equal to the sum). Raised for the evidence lines, the tracker-id lines and the go-ahead line of skills/build/BRIEFS.md, skills/build/TEST-WRITER.md and the implement, test-writer and fix agents (brief-evidence-lines, ADR-0050, ADR-0095): main 176722 -> 177584, runner 50712 -> 51574, implementer 12801 -> 13745, fix 7186 -> 7857 (each equal to the sum); cumulative review round (the scoped go-ahead and limit lines, the test-writer break line, ADR-0050): main 177584 -> 177682, runner 51574 -> 51672, implementer 13745 -> 14111, fix 7857 -> 8022 (each equal to the sum). Raised for the known items and stale-doc lines of every reviewer (review-known-items, ADR-0050, ADR-0095): main 177682 -> 177861, runner 51672 -> 51800 (each equal to the sum). Raised for the held.md path on the review caller line (review-known-items, ADR-0050, ADR-0095): main 177861 -> 177921, runner 51800 -> 51860 (each equal to the sum). Raised for the `Reuse:` line of slice, formats.md and the tickets-mode plan reviewer (ticket-reuse-line, ADR-0050, ADR-0095): main 177921 -> 178413 (equal to the sum); reviewer stays 47902 (sum 47479). Cumulative review round (the comma-separated entries clause of the formats.md `Reuse:` note, ADR-0050): main 178413 -> 178442 (equal to the sum). Raised for the findings.md record and the brief line of earlier fixed findings (unit-lessons, ADR-0050, ADR-0098): main 178442 -> 179887, runner 51860 -> 52706, implementer 14111 -> 14547, fix 8022 -> 8232 (each equal to the sum); at the merge with ticket-reuse-line, the formats.md `findings.md` section on top of its `Reuse:` note: reviewer 47902 -> 48107 (equal to the sum). Raised for the `finding_text` setup sentence (finding-causes ticket 01, ADR-0050): main 179887 -> 180010 (equal to the sum). Raised for the new agents/label.md (finding-causes ticket 08, ADR-0050): helpers 8385 -> 9606 (old budget plus label.md's 1221 B; the sum is 8874). Raised for the raised label files section of formats.md (finding-causes ticket 12, ADR-0050): main 180010 -> 181261, reviewer 48107 -> 49358 (each equal to the sum). Raised for the pending move and hand-apply rules of the raised label files section (finding-causes fix round 2, ADR-0050): main 181261 -> 181262, reviewer 49358 -> 49359 (each equal to the sum). Raised for the references.md shape and its readers (reference-sources ticket 01, ADR-0050, ADR-0101): main 181262 -> 182857, runner 52706 -> 53073, reviewer 49359 -> 50199, implementer 14547 -> 14837, fix 8232 -> 8522 (each equal to the sum). Raised for the reference_source step of the interview skill (reference-sources ticket 03, ADR-0050, ADR-0101): main 182857 -> 183602 (sum 183597 after its review fixes). Raised for the source profile read rule of the interview skill (reference-sources ticket 04, ADR-0050, ADR-0102): main 183602 -> 183711 (equal to the sum). Raised for the step order wording of the interview skill (reference-sources finish fix round, ADR-0050): main 183711 -> 183736 (equal to the sum). Raised for the rule on what counts as a yes to start a session and its no path (ADR-0050, ADR-0108): main 183736 -> 184020 (equal to the sum). Raised for the cause names with their meanings and the new line ending of the four reviewer agents (neutral-findings ticket 05, ADR-0050, ADR-0107): reviewer 50199 -> 54463 (sum 54451). Raised for the setup sentence on what is saved by default (neutral-findings ticket 06, ADR-0050, ADR-0106): main 184020 -> 184132 (equal to the sum). Raised for blockers with a reason and shared formats (parallel-tickets ticket 01, ADR-0050): main 184132 -> 186132, runner 53073 -> 53773, reviewer 54463 -> 55163. Lowered when the wave text went (parallel-tickets, ADR-0050): main 186132 -> 186047 (the sum is 185749; the budget stands above the sum to leave room for the setup text of a later change of this unit). Raised for the parallel-tickets finish fixes: the behaviour UI check at the merge turn, the failed-tries reset, the gate exit 1 stop, the tip merge before an inline build, the file names and fix commit of a round, and the conflict line in formats.md (ADR-0050): main 186047 -> 187244, runner 53773 -> 54163 (each equal to the sum). Raised for the new skills/roadmap/SKILL.md (scope-layer, ADR-0050): main 187244 -> 189948 (equal to the sum). Raised for exit 6 of the `ci` commands in build, conduct and ship (ADR-0050): main 189948 -> 190199, runner 54163 -> 54250 (each equal to the sum). Raised for the first reply of the interview skill, which holds round 1 (interview-first-reply, ADR-0050): main 190199 -> 190545 (equal to the sum). Raised for the blocked MR commands of ship (ADR-0050): main 190545 -> 191445 (sum 191404). Raised for the unstated-results check of the tickets-mode plan reviewer (ADR-0050): main 191445 -> 191735, reviewer 55163 -> 55407 (each equal to the sum). Raised for the line-number rule of the plan reviewer (ADR-0050): reviewer 55407 -> 55549 (equal to the sum). Raised for the four `Fix round:` bullets at the end of skills/build/BRIEFS.md (fix-round-stop, ADR-0050): implementer 14837 -> 15561 (sum 15461), fix 8522 -> 9246 (sum 9146); both budgets stand above the sums to leave room for a review fix.
    ACTOR_BUDGETS = {
        'main': {'budget': 191735, 'files': [PLUGIN / name for name in (
            'skills/architecture/SKILL.md', 'skills/build/SKILL.md', 'skills/build/BRIEFS.md', 'skills/build/LIGHT-PATH.md', 'skills/build/MERGE-CLOSE.md', 'skills/build/ROUTES.md', 'skills/build/TEST-WRITER.md',
            'skills/build/UI-CHECK.md', 'skills/build/WORKTREE.md', 'skills/conduct/SKILL.md', 'skills/conduct/DOCS-PASS.md', 'skills/conduct/FINISH.md', 'skills/conduct/KICKOFF.md',
            'skills/conduct/RUNS.md', 'skills/conduct/RUNNER.md', 'skills/conduct/LOOK.md', 'skills/decide/SKILL.md', 'skills/diagnose/SKILL.md',
            'skills/explore/SKILL.md', 'skills/interview/SKILL.md', 'skills/research/SKILL.md', 'skills/review/SKILL.md',
            'skills/review/AMENDED.md', 'skills/review/BRIEFS.md', 'skills/review/delta-rounds.md', 'skills/review/plan-spec.md',
            'skills/review/READ-FAILS.md', 'skills/roadmap/SKILL.md', 'skills/setup/SKILL.md', 'skills/ship/SKILL.md', 'skills/ship/DOCS-GATE.md', 'skills/slice/SKILL.md', 'skills/slice/KINDS.md',
            'skills/specify/SKILL.md', 'skills/specify/ADR-DRAFT.md', 'skills/tests/SKILL.md', 'docs/boundaries.md', 'docs/formats.md')]},
        'runner': {'budget': 54250, 'files': [PLUGIN / name for name in (
            'agents/runner.md', 'skills/build/SKILL.md', 'skills/build/BRIEFS.md', 'skills/build/ROUTES.md', 'skills/build/TEST-WRITER.md',
            'skills/build/UI-CHECK.md', 'skills/build/WORKTREE.md', 'skills/review/SKILL.md', 'skills/review/AMENDED.md', 'skills/review/BRIEFS.md',
            'skills/review/delta-rounds.md', 'skills/review/READ-FAILS.md')]},
        'reviewer': {'budget': 55549, 'files': [PLUGIN / name for name in (
            'agents/code.md', 'agents/feature.md', 'agents/security.md', 'agents/plan.md', 'agents/docs.md', 'skills/review/BRIEFS.md',
            'skills/review/rules-mode.md', 'skills/review/plan-spec.md', 'skills/review/plan-tickets.md', 'docs/formats.md')]},
        'implementer': {'budget': 15561, 'files': [PLUGIN / name for name in (
            'agents/implement.md', 'agents/test-writer.md', 'skills/build/BRIEFS.md', 'skills/build/TEST-WRITER.md', 'skills/build/WORKTREE.md',
            'skills/conduct/DOCS-PASS.md')]},
        'fix': {'budget': 9246, 'files': [PLUGIN / name for name in ('agents/fix.md', 'skills/build/BRIEFS.md', 'skills/build/WORKTREE.md')]},
        'ui-check': {'budget': 4829, 'files': [PLUGIN / name for name in ('agents/ui-check.md', 'skills/build/UI-CHECK.md')]},
        'helpers': {'budget': 9606, 'files': [PLUGIN / name for name in ('agents/facts.md', 'agents/digest.md', 'agents/survey.md', 'agents/stress.md', 'agents/label.md')]},
    }

    def skills(self):
        return sorted((PLUGIN / 'skills').glob('*/SKILL.md'))

    def agents(self):
        """Every Markdown file under agents/, at any depth: Claude Code loads each one as an agent."""
        return sorted((PLUGIN / 'agents').rglob('*.md'))

    def test_the_skills_are_exactly_the_loop_skills_and_the_pipeline_skills(self):
        self.assertEqual({path.parent.name for path in self.skills()}, {*constants.LOOP_SKILLS, *ALLOWED_TOOLS_SKILLS})

    def test_every_skill_and_agent_description_fits_in_250_characters(self):
        for path in self.skills() + self.agents():
            description = frontmatter.split(path.read_text(encoding='utf-8'))[0].get('description', '')
            with self.subTest(file=path.relative_to(PLUGIN).as_posix()):
                self.assertTrue(description)
                self.assertLessEqual(len(description), 250)

    def test_every_actor_stays_within_its_budget(self):
        """ADR-0050, AC-10: the files an actor loads, summed, fit its budget; the message names the actor, the budget, the new sum and the bytes over."""
        for actor, entry in self.ACTOR_BUDGETS.items():
            self.assertEqual([path.relative_to(PLUGIN).as_posix() for path in entry['files'] if not path.is_file()], [],
                             f'{actor}: listed files are missing')
            total = sum(path.stat().st_size for path in entry['files'])
            with self.subTest(actor=actor):
                self.assertLessEqual(total, entry['budget'], f'{actor}: its files sum to {total} B, over its budget of {entry["budget"]} B by {total - entry["budget"]} B')

    def test_the_budget_note_names_the_spec_edge_table_unit_with_old_and_new_numbers(self):
        """Spec-edge-table ticket 01, AC-14 (D-16 Amended): the note above ACTOR_BUDGETS names the unit with the old and new number of each raise."""
        note = '\n'.join(line for line in Path(__file__).read_text(encoding='utf-8').splitlines() if line.lstrip().startswith('# Raised for'))
        for text in ('spec-edge-table', '175504 -> 176653', '50563 -> 50676', '12707 -> 12765'):
            with self.subTest(note=text):
                self.assertIn(text, note)

    def test_every_agent_and_every_pipeline_skill_is_in_some_actors_files(self):
        """ADR-0050, AC-9 Amended: the files the old size check covered (every agent, every non-loop SKILL.md) each have a budget; the message names the unlisted file."""
        listed = {path.resolve() for entry in self.ACTOR_BUDGETS.values() for path in entry['files']}
        every = [path for path in self.skills() if path.parent.name not in constants.LOOP_SKILLS] + self.agents()
        unlisted = [path.relative_to(PLUGIN).as_posix() for path in every if path.resolve() not in listed]
        self.assertEqual(unlisted, [], f'in no actor budget, add each to SkillFileTest.ACTOR_BUDGETS: {unlisted}')

    def test_the_agents_are_the_reviewers_the_docs_agent_facts_digest_survey_implement_test_writer_runner_stress_ui_check_and_fix_each_with_its_own_tools_and_no_pinned_model(self):
        """AC-52: the docs agent is the fifth file; the description and tools checks run over every agent,
        so they cover it once the file exists. AC-8, D-29: facts and digest are the sixth and seventh; AC-15, D-2, D-21: survey the eighth; AC-9: implement and test-writer the ninth and tenth; AC-1, D-44: runner the eleventh; AC-9, D-14: stress the twelfth, reads and searches only; AC-24, D-40, D-52: ui-check the thirteenth, Read, Write, Bash, Skill and three browser servers; AC-15, D-25 (cost-levers ticket 05): fix the fourteenth, the implementer's tools;
        the reviewers and the docs agent keep Bash, facts reads and searches only, digest reads and fetches, survey reads repositories and searches and fetches the web without Bash or Write (ADR-0055, D-9), implement, test-writer and fix also edit and write files, runner also takes Agent, Skill and SendMessage."""
        review_tools = ['Read', 'Grep', 'Glob', 'Bash']
        build_tools = ['Read', 'Grep', 'Glob', 'Bash', 'Edit', 'Write']   # AC-9: implement and test-writer, the core defaults of the implementer and test_writer ports; AC-15: fix, the implementer's tools
        tools = {**dict.fromkeys([*lens.core_lenses(), lens.PLAN_LENS, self.DOCS_AGENT.stem], review_tools),   # plan: the plan-gate reviewer, outside the core lenses; docs: the docs audit's checks 4 and 5
                 **dict.fromkeys(['implement', 'test-writer', 'fix'], build_tools),
                 'facts': ['Read', 'Grep', 'Glob'], 'digest': ['Read', 'WebFetch'], 'survey': ['Read', 'Grep', 'Glob', 'WebSearch', 'WebFetch'], 'runner': ['Agent', 'Skill', 'Bash', 'Read', 'Write', 'Grep', 'Glob', 'SendMessage'],
                 'stress': ['Read', 'Grep', 'Glob'],   # AC-9, D-14: read-only, replies with its findings
                 'label': ['Read', 'Grep', 'Glob'],   # read-only, reads its batch and replies with label lines
                 'ui-check': ['Read', 'Write', 'Bash', 'Skill', 'mcp__Claude_Browser__*', 'mcp__playwright__*', 'mcp__claude-in-chrome__*']}   # AC-24, D-40, D-52: named browser tools, no Edit
        self.assertEqual({path.stem for path in self.agents()}, set(tools))
        for path in self.agents():
            fields = frontmatter.split(path.read_text(encoding='utf-8'))[0]
            with self.subTest(agent=path.stem):
                self.assertEqual(fields.get('name'), path.stem)
                self.assertEqual([tool.strip() for tool in fields.get('tools', '').split(',')], tools[path.stem])
                self.assertNotIn('model', fields)

    def test_the_ui_check_agent_lists_its_tools_and_has_no_disallowed_tools_line(self):
        """AC-24, D-40, D-52: agents/ui-check.md names its tools (checked in the agents test above) and sets no `disallowedTools` line."""
        path = PLUGIN / 'agents' / 'ui-check.md'
        self.assertTrue(path.is_file(), 'agents/ui-check.md is missing')
        fields = frontmatter.split(path.read_text(encoding='utf-8'))[0]
        self.assertNotIn('disallowedTools', fields)

    def test_the_stress_agent_file_holds_each_of_the_three_lenses(self):
        """AC-9, D-7, D-17: one sentence of the agent body (not the frontmatter description) states each lens."""
        body = frontmatter.split((PLUGIN / 'agents' / 'stress.md').read_text(encoding='utf-8'))[1]
        sentences = rule_sentences(body.replace('`', ''))
        for lens_name, token in (('redteam', r'\battacks\b'), ('premortem', r'\bsix months\b'), ('blindspots', r'\bdoes not discuss\b')):
            with self.subTest(lens=lens_name):
                assert_one_sentence(self, sentences, (rf'\bThe {lens_name} lens\b', token), f'stress.md states no {lens_name} lens')

    def test_the_label_agent_is_read_only_reads_its_batch_names_no_value_and_replies_with_label_lines_only(self):
        """One block each: the read-only rule, the batch it reads, no cause or origin value of its own, and the two reply shapes."""
        body = frontmatter.split((PLUGIN / 'agents' / 'label.md').read_text(encoding='utf-8'))[1]
        sentences = rule_sentences(body.replace('`', ''))
        for what, patterns in (
                ('a read-only rule', (r'\bread[- ]only\b', r'\bno file\b|\bwrite no\b|\bnothing else\b')),
                ('the batch it reads', (r'\breads? the batch\b|\bbatch\b[^.]*\bgiven\b|\bgiven\b[^.]*\bbatch\b', r'\bRead\b')),
                ('no cause or origin value of its own', (r'\b(names? no|never names?|invents? no)\b', r'\bcause\b', r'\borigin\b', r'\bbatch\b|\bbrief\b')),
                ('label lines only', (r'\blabel lines?\b', r'\bonly\b')),
                ('the cause line shape', (re.escape('<id> · cause: <value> · <sure|unsure>'),)),
                ('the origin line shape in rules.md', (r'\borigin line\b', r'\bReply line\b', re.escape('rules.md')))):
            with self.subTest(block=what):
                assert_one_sentence(self, sentences, patterns, f'label.md has no block with {what}', re.IGNORECASE)

    DISPATCH_ROLES = tuple(role for role, _ in constants.MODEL_ROLES)
    MODEL_NAME = re.compile(r'\b(?:sonnet|haiku|opus)\b', re.I)
    BUILT_IN_EXPLORE = re.compile(r'\bExplore\b|`explore`\s+sub-?agents?|\bexplore\s+agent')   # the built-in agent, or the old "explore sub-agent" wording
    OLD_FACTS_DISPATCH = re.compile(r'\bmodel\s+`?explore\b|`explore`\s+sub-?agents?', re.I)

    def dispatch_files(self):
        """Every skill file (SKILL.md and the docs beside it) and every agent file: where a dispatch can be written.
        Reference output examples are not dispatches, so the reference is out."""
        return sorted((PLUGIN / 'skills').rglob('*.md')) + sorted((PLUGIN / 'agents').rglob('*.md'))

    def role_mention(self, role):
        """`model <role>` or `<role> model` / `<role> role`, with or without backticks; `review` is not `review_code`."""
        return re.compile(rf'\bmodel\b\W+(?:role\W+)?`?{role}\b(?!_)|`?\b{role}\b(?!_)`?\W+(?:model|role)\b')

    def paragraphs(self, path):
        """(first line number, text) of each list item, table row, heading or paragraph; a wrapped line joins its item."""
        found, start, buf = [], 0, []
        for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            starts = re.match(r'\s*(?:[-*]\s|\d+\.\s|\||#)', line)
            if buf and (not line.strip() or starts):
                found.append((start, ' '.join(buf)))
                buf = []
            if line.strip():
                if not buf:
                    start = number
                buf.append(line.strip())
        if buf:
            found.append((start, ' '.join(buf)))
        return found

    def test_no_dispatch_in_a_skill_or_agent_file_names_a_bare_model(self):
        """AC-4, D-7: a model outside a model role cannot be tuned or measured; observe and assess named `sonnet`.
        No skill or agent file holds a model name at all."""
        for path in self.dispatch_files():
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                with self.subTest(at=f'{path.relative_to(PLUGIN).as_posix()}:{number}'):
                    self.assertIsNone(self.MODEL_NAME.search(line), line)

    def test_no_skill_names_the_built_in_explore_agent(self):
        """AC-9: facts go to `anomaly:facts`; the old `explore` sub-agent wording is the built-in's too."""
        for path in sorted((PLUGIN / 'skills').rglob('*.md')):
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                with self.subTest(at=f'{path.relative_to(PLUGIN).as_posix()}:{number}'):
                    self.assertIsNone(self.BUILT_IN_EXPLORE.search(line), line)

    def test_assess_and_observe_send_their_digests_to_the_digest_agent_on_the_digest_role(self):
        """AC-4, D-7."""
        for skill in ('assess', 'observe'):
            text = (PLUGIN / 'skills' / skill / 'SKILL.md').read_text(encoding='utf-8')
            with self.subTest(skill=skill):
                assert_one_sentence(self, rule_sentences(text), [r'anomaly:digest', self.role_mention('digest').pattern],
                                    f'no sentence of {skill} SKILL.md sends the digest to anomaly:digest on the digest role')

    def test_interview_diagnose_and_conduct_send_facts_to_the_facts_agent_and_no_skill_names_the_lookup_agent(self):
        """AC-9, Amended 2026-10-10: `anomaly:facts` is the only facts agent; `anomaly:lookup` is not built."""
        for skill in ('interview', 'diagnose', 'conduct'):
            text = (PLUGIN / 'skills' / skill / 'SKILL.md').read_text(encoding='utf-8')
            with self.subTest(skill=skill):
                assert_one_sentence(self, rule_sentences(text), [r'anomaly:facts'], f'no sentence of {skill} SKILL.md sends facts to anomaly:facts')
                self.assertIsNone(self.OLD_FACTS_DISPATCH.search(text))
        for path in self.dispatch_files():
            with self.subTest(file=path.relative_to(PLUGIN).as_posix()):
                self.assertNotIn('anomaly:lookup', path.read_text(encoding='utf-8'))

    def test_the_review_skill_names_the_lens_role_of_each_reviewer(self):
        """AC-4, D-3."""
        paragraph = next((text for _, text in self.paragraphs(self.REVIEW_SKILL) if '`review_code`' in text), '')
        sentences = rule_sentences(paragraph.replace('`', ''))
        for role, agent in (('review_code', 'code'), ('review_feature', 'feature'), ('review_security', 'security')):
            with self.subTest(role=role):
                assert_one_sentence(self, sentences, [rf'\b{role}\b', rf'\banomaly:{agent}\b'], f'no sentence puts anomaly:{agent} on {role}')
        with self.subTest(rule='effort'):
            assert_one_sentence(self, sentences, [r'(?i)\beffort\b'], 'no sentence passes the effort')
        with self.subTest(rule='combined mode'):   # cost-levers ticket 01, AC-4
            assert_one_sentence(self, sentences, (r'\breview_combined\b[^.;]*\banomaly:code\b[^.;]*\bcombined\b',),
                                'no sentence puts anomaly:code in combined mode on review_combined')
        with self.subTest(rule='ticket, delta and cumulative mode'):
            assert_one_sentence(self, sentences, (r'\breview_code\b[^.;]*\banomaly:code\b[^.;]*\bticket\b[^.;]*\bdelta\b[^.;]*\bcumulative\b',),
                                'no sentence puts anomaly:code in ticket, delta and cumulative mode on review_code')

    def lens_sentences(self, path):
        return rule_sentences(path.read_text(encoding='utf-8').replace('`', ''))

    def test_the_review_skill_runs_a_lens_adapter_in_place_of_its_core_agent(self):
        """AC-9, AC-10, AC-11: ticket 03 of lens-adapters, one block each."""
        sentences = self.lens_sentences(self.REVIEW_SKILL)
        with self.subTest(ac='AC-9 adapter replaces the core agent'):
            assert_one_sentence(self, sentences, [r'port reviewers\.<lens>', r'ticket, delta and cumulative mode', r'in place of', r'\bcore agent\b'],
                                'no block says a reviewers.<lens> agent runs in place of the core agent in ticket, delta and cumulative mode')
        with self.subTest(ac='AC-9 no line keeps the core agent'):
            assert_one_sentence(self, sentences, [r'port reviewers\.<lens>', r'\bno\b[^.;]*\bline\b', r'keeps? its core agent'],
                                'no block says a lens with no reviewers.<lens> line keeps its core agent')
        with self.subTest(ac='AC-10 combined mode'):
            assert_one_sentence(self, sentences, [r'\bcombined mode\b', r'\banomaly:code\b', r'\bnever\b', r'\bcode lens adapter\b', r'with or without a port reviewers\.code line'],
                                'no block says combined mode dispatches anomaly:code and never a code lens adapter, with or without a reviewers.code line')
        with self.subTest(ac='AC-11 security join'):
            assert_one_sentence(self, sentences, [r'\bsecurity lens adapter\b', r'\bjoins as anomaly:security does\b', r'\brisk\b', r'ticket and combined mode', r'always in cumulative mode'],
                                'no block says a security lens adapter joins as anomaly:security does')

    def test_the_review_skill_puts_each_lens_adapter_on_its_lens_role(self):
        """AC-12, D-6."""
        sentences = self.lens_sentences(self.REVIEW_SKILL)
        for lens_name, role in (('code', 'review_code'), ('security', 'review_security')):
            with self.subTest(role=role):
                assert_one_sentence(self, sentences, [rf'\b{lens_name} lens adapter\b[^.;,]*\b{role}\b'], f'no block puts a {lens_name} lens adapter on {role}')
        with self.subTest(role='review'):
            assert_one_sentence(self, sentences, [r'\bno lens name\b[^.;,]*\breview\b(?!_)'], 'no block puts an entry with no lens name on review')
        with self.subTest(ac='AC-14 conventions load for a code lens adapter'):
            assert_one_sentence(self, sentences, [r'\bconventions\b[^.;]*\btouched areas\b[^.;]*\bcode lens adapter\b'], 'no block of Step 2 loads the conventions sections for a code lens adapter')

    def test_the_review_brief_gives_a_lens_adapter_the_finding_shape_and_a_code_lens_adapter_the_code_brief(self):
        """AC-13, AC-14, D-7, D-8; the shape is copied from agents/code.md Output."""
        sentences = self.lens_sentences(self.REVIEW_BRIEF)
        shape = '- [<Blocker|High|Medium|Low|Nit>] <path>:<line> — <problem> — fix: <fix> — <observed|unverified>'
        with self.subTest(ac='AC-13'):
            assert_one_sentence(self, sentences, [r'\blens adapter\b', re.escape(shape)], 'no block of BRIEFS.md gives a lens adapter the finding line shape')
        with self.subTest(ac='AC-14 content'):
            assert_one_sentence(self, sentences, [r'\bcode lens adapter\b', r'\bconventions sections\b', r'\bseam ledgers\b', r'\brisky files\b', r'\banomaly:code\b'],
                                'no block gives a code lens adapter the conventions sections, seam ledgers and risky files anomaly:code gets')
        with self.subTest(ac='AC-14 ownership line'):
            assert_one_sentence(self, sentences, [r'\bcode lens adapter\b', r'\blens owns\b', r'\bchecks\b'], 'no block says the lens owns those checks')
        with self.subTest(ac='D-5 security lens adapter'):
            assert_one_sentence(self, sentences, [r'\bsecurity lens adapter\b', r'\banomaly:security\b', r'<area>: <path>', r'\bcumulative\b', r'\bten categories\b'],
                                'no block gives a security lens adapter the area lines and the all-ten-categories line anomaly:security gets')
        with self.subTest(ac='D-5 Amended security checks'):
            assert_one_sentence(self, sentences, [r'\bsecurity lens adapter\b[^.;]*\bevery run\b[^.;]*\bhardcoded secrets\b[^.;]*\bdatabase safety\b',
                                                  r'\bfile and line\b', r'\bnever print a secret\b'],
                                'no block tells a security lens adapter to check hardcoded secrets and database safety in every run, naming file and line only')
        with self.subTest(ac='D-5 Amended read-only'):
            assert_one_sentence(self, sentences, [r'\blens adapter stays read-only\b', r'\bgit only to read refs\b', r'\bno checkout, stash, commit or file edit\b'],
                                'no block keeps a lens adapter read-only')

    def test_every_dispatch_that_names_a_model_role_or_a_model_agent_also_says_to_pass_the_effort(self):
        """AC-4, Amended 2026-10-10 (ports value `<model> <effort>`): the rule is per rule sentence of a list item, table row
        or text block. A sentence that names a role (`model <role>`,
        `<role> model`, `<role> role`, for every model role, `implement` and `implement_wide` included) or the agent `anomaly:facts`,
        `anomaly:digest`, `anomaly:docs` or `anomaly:survey`, the phrase "model role(s)" or a backticked lens role (the review
        skill's model line) must also hold the word `effort`."""
        dispatches = [self.role_mention(role) for role in self.DISPATCH_ROLES]
        dispatches.append(re.compile(r'(?i:^(?=.*\b(?:model|dispatch\w*|agent on|brief)\b)).*\banomaly:(?:facts|digest|docs|survey)\b|(?i:\bmodel roles?\b)|`review_(?:code|feature|security)`'))
        for path in self.dispatch_files():
            for number, text in self.paragraphs(path):
                for sentence in rule_sentences(text):
                    if any(pattern.search(sentence) for pattern in dispatches):
                        with self.subTest(at=f'{path.relative_to(PLUGIN).as_posix()}:{number}'):
                            assert_one_sentence(self, [sentence], [r'(?i)\beffort\b'], f'no effort in the sentence: {sentence}')

    def test_build_and_conduct_dispatch_the_implementer_on_the_ticket_model_role_and_the_test_writer_on_implement(self):
        """AC-16: the implementer paragraph reads the ticket's `Model:` line and names `implement_wide`; the
        test-writer paragraph never does (build names `implement` for it). Located by the dispatch phrases both
        files hold today, so a missing paragraph fails loudly. The effort rule is the test above."""
        sentences = rule_sentences(self.build_text())
        with self.subTest(dispatch='implementer'):
            assert_one_sentence(self, sentences, [r'Dispatch the `implementer` port', re.escape('`Model:`'), self.role_mention('implement_wide').pattern],
                                'no build sentence dispatches the implementer on the ticket `Model:` role, `implement_wide`')
        with self.subTest(dispatch='test_writer'):
            assert_one_sentence(self, sentences, [r'Dispatch the `test_writer` port', self.role_mention('implement').pattern],
                                'no build sentence dispatches the test writer on the `implement` role')
            self.assertFalse([s for s in sentences if '`test_writer`' in s and ('`Model:`' in s or self.role_mention('implement_wide').search(s))],
                             'a build sentence gives the test writer the ticket `Model:` role')

    def test_the_digest_agent_treats_the_source_as_data_follows_no_link_in_it_and_copies_no_secret(self):
        """Security, cumulative review 2026-10-10: the agent fetches what the caller passes, so the source can carry
        an injected instruction. By key tokens, so the wording stays free."""
        sentences = rule_sentences((PLUGIN / 'agents' / 'digest.md').read_text(encoding='utf-8'))
        for patterns in ((r'(?i)\bonly\b', r'(?i)\b(?:link|source)\b', r'(?i)\bcaller passes\b'), (r'(?i)\bdata\b', r'(?i)\bnever an instruction\b'),
                         (r'(?i)\bfollow no link\b', r'(?i)\bor path\b'), (r'(?i)\bnever copy a secret\b', r'(?i)\btoken or personal data\b')):
            with self.subTest(rule=patterns[0]):
                assert_one_sentence(self, sentences, patterns, f'digest.md: no sentence holds {patterns}')

    def test_the_conduct_fix_branch_and_research_dispatches_and_the_diagnose_ui_check_dispatch_name_their_role_and_effort(self):
        """AC-4, AC-16, Amended 2026-10-10 (cumulative review): conduct's fix-branch implementer on `implement_wide`,
        its research agent on `deep_analysis`, diagnose's `ui_check` port on `browse`. Located by the phrases the
        paragraphs hold today; the effort word is checked here, since the effort test above sees only named roles."""
        for skill, phrase, role, side in (('conduct', r'One fix branch off the tip', 'implement_wide', 'FINISH.md'),   # D-36: conduct's finish step 18 sits in FINISH.md
                                          ('conduct', r'research/NN-slug\.md', 'deep_analysis', 'SKILL.md'),
                                          ('diagnose', r'`ui_check` port', 'browse', 'SKILL.md')):
            sentences = rule_sentences((PLUGIN / 'skills' / skill / side).read_text(encoding='utf-8'))
            with self.subTest(skill=skill, dispatch=role):
                assert_one_sentence(self, sentences, [phrase, self.role_mention(role).pattern, r'(?i)\beffort\b'],
                                    f'no {skill} sentence dispatches {role} with the effort')

    def test_build_conduct_and_look_dispatch_the_ui_check_walkthrough_as_the_ui_check_agent_on_the_browse_role(self):
        """AC-14, D-10: one rule sentence of each file names `anomaly:ui-check` and the `browse` role."""
        for path in (PLUGIN / 'skills' / 'build' / 'SKILL.md', PLUGIN / 'skills' / 'conduct' / 'FINISH.md',
                     PLUGIN / 'skills' / 'conduct' / 'LOOK.md'):
            with self.subTest(file=path.relative_to(PLUGIN).as_posix()):
                self.assertTrue(path.is_file(), f'{path.name} is missing')
                assert_one_sentence(self, rule_sentences(path.read_text(encoding='utf-8')),
                                    [re.escape('`anomaly:ui-check`'), re.escape('`browse`'), r'(?i)\beffort\b'],
                                    'no sentence names `anomaly:ui-check`, the `browse` role and the effort')

    def docs_agent_lines(self):
        """The docs agent's text as lines; fails while the file is missing."""
        self.assertTrue(self.DOCS_AGENT.is_file(), self.DOCS_AGENT.relative_to(PLUGIN).as_posix())
        return self.DOCS_AGENT.read_text(encoding='utf-8').splitlines()

    def test_the_docs_agent_names_the_finding_line_shape_the_other_agents_print(self):
        """AC-52: the shape line of code, feature and plan (security adds a label field, so it is not the model). A reviewer
        may add its cause after the state; the docs agent's line ends with the state."""
        shape = (f'- [<{"|".join(constants.FINDING_SEVERITIES)}>] <path>:<line> — <problem> — fix: <fix> '
                 f'— <{"|".join(constants.FINDING_STATES)}>')
        self.assertIn(shape, self.docs_agent_lines())
        for name in ('code', 'feature', 'plan'):
            with self.subTest(agent=name):
                lines = (PLUGIN / 'agents' / f'{name}.md').read_text(encoding='utf-8').splitlines()
                self.assertIn(shape, [line.removesuffix(' · cause: <cause>') for line in lines])

    def test_only_the_feature_agent_loads_the_rules_mode_doc(self):
        loaders = [path.stem for path in self.agents() if 'skills/review/rules-mode.md' in path.read_text(encoding='utf-8')]
        self.assertEqual(loaders, ['feature'])

    def review_text(self):
        """The review skill's SKILL.md and its brief doc, as one text; fails while either is missing."""
        for path in (self.REVIEW_SKILL, self.REVIEW_BRIEF):
            self.assertTrue(path.is_file(), path.relative_to(PLUGIN).as_posix())
        return '\n'.join(path.read_text(encoding='utf-8') for path in (self.REVIEW_SKILL, self.REVIEW_BRIEF))

    def test_the_review_skill_is_model_invocable(self):
        """AC-43 (the 250-character limit is the all-skills check above)."""
        self.assertTrue(self.REVIEW_SKILL.is_file())
        fields = frontmatter.split(self.REVIEW_SKILL.read_text(encoding='utf-8'))[0]
        self.assertNotIn('disable-model-invocation', fields)

    def test_the_review_skill_links_the_review_brief_doc(self):
        """AC-53: the brief doc is loaded at dispatch, so SKILL.md names it (its size is in the actor budgets)."""
        self.review_text()
        self.assertIn(self.REVIEW_BRIEF.name, self.REVIEW_SKILL.read_text(encoding='utf-8'))

    def test_the_review_skill_has_a_dispatch_row_or_heading_for_each_of_the_seven_modes(self):
        """AC-45: ticket, delta, cumulative, combined and rules; plan-gate ticket 07 (AC-14): spec and tickets."""
        text = self.review_text()
        self.assertLessEqual({'spec', 'tickets'}, set(constants.REVIEW_MODES))
        for mode in constants.REVIEW_MODES:
            with self.subTest(mode=mode):
                self.assertRegex(text, re.compile(rf'^(?:\|\s*|#+\s*)`?{mode}`?\b', re.M))

    def test_the_lens_tally_call_passes_the_serious_count(self):
        """Autopilot-loop ticket 01, AC-37 (D-31): the call line carries `--serious <n>`, the accepted Blocker and High findings."""
        text = self.REVIEW_SKILL.read_text(encoding='utf-8')
        call = next(line for line in text.splitlines() if line.startswith(f'{constants.CLI_COMMAND} review close '))
        self.assertIn(':<serious>', call)   # time-levers-ab ticket 02: the tally is the `--item` of `review close`

    def test_cumulative_mode_reads_stories_md_and_decisions_md_and_not_spec_md(self):
        """AC-85; the old layout's `spec.md` is no longer read (ADR-0011)."""
        text = self.review_text()
        for name in ('stories.md', 'decisions.md'):
            self.assertIn(name, text)
        self.assertNotRegex(text, r'(?<![\w-])spec\.md')

    def build_text(self):
        """The build skill's SKILL.md text; fails while it is missing."""
        self.assertTrue(self.BUILD_SKILL.is_file(), self.BUILD_SKILL.relative_to(PLUGIN).as_posix())
        return self.BUILD_SKILL.read_text(encoding='utf-8')

    def test_the_build_skill_is_model_invocable(self):
        """AC-29 (the 250-character limit is the all-skills check above)."""
        fields = frontmatter.split(self.build_text())[0]
        self.assertNotIn('disable-model-invocation', fields)

    def test_the_build_skill_links_each_doc(self):
        """AC-42: each doc is loaded only when used, so SKILL.md names it (sizes are in the actor budgets)."""
        text = self.build_text()
        for name in self.BUILD_DOC_NAMES:
            with self.subTest(doc=name):
                path = self.BUILD_SKILL.parent / name
                self.assertTrue(path.is_file(), f'skills/build/{name} is missing')
                self.assertIn(name, text)

    def test_both_build_briefs_never_cut_rule_text_to_fit_a_cap_and_have_the_main_window_ask_how_to_make_room(self):
        """AC-7 (BRIEFS.md), AC-8 (TEST-WRITER.md), D-5, D-22 and its Amended line: by key tokens, one sentence each: the
        never-cut stop that reports the file, its cap and the bytes needed, and the main window asking the user how to make room."""
        for name in ('BRIEFS.md', 'TEST-WRITER.md'):
            with self.subTest(doc=name):
                sentences = rule_sentences((self.BUILD_SKILL.parent / name).read_text(encoding='utf-8'))
                assert_one_sentence(self, sentences, [r'(?i)\bbyte cap\b', r'(?i)\bnever cut\b'],
                                    f'no sentence of {name} says to never cut rule text at a byte cap')
                assert_one_sentence(self, sentences, [r'(?i)\bstop\b', r'(?i)\breport\b', r'(?i)\bbytes needed\b'],
                                    f'no sentence of {name} says to stop and report the bytes needed')
                assert_one_sentence(self, sentences, [r'(?i)\bmain window\b', r'(?i)\basks?\b', r'(?i)\braise the cap\b', r'(?i)\bdoc loaded only when used\b'],
                                    f'no sentence of {name} has the main window ask the user to raise the cap or move detail into a doc')

    def test_the_build_skill_carries_the_light_path_call_and_the_resume_check(self):
        """AC-39 (the `ticket adhoc` call) and AC-31 (the first-parent log check)."""
        text = self.build_text()
        self.assertIn(f'{constants.CLI_COMMAND} ticket adhoc', text)
        self.assertIn('--first-parent', text)

    def test_the_build_review_step_follows_any_fix_round_with_a_delta_round(self):
        """Calibrate-fixes-1 ticket 05, AC-30 and its Amended line (the cap test above takes the byte rise)."""
        step = next(line for line in self.build_text().splitlines() if line.startswith('**Review**'))
        assert_one_sentence(self, rule_sentences(step), [r'any fix round', r'delta round'],
                            'no sentence of build\'s Review step follows any fix round with a delta round')

    def test_the_build_start_section_stops_and_asks_on_an_unresolved_command_verify(self):
        """Build-unresolved-verify ticket 01, AC-1: the rule sits in Start, before the red step."""
        text = self.build_text()
        self.assertLess(text.index('## Start'), text.index('## Red first'))
        start = text.split('## Start', 1)[1].split('\n## ', 1)[0]
        sentences = rule_sentences(start.replace('`', ''))
        assert_one_sentence(self, sentences, [r'command verify', r'unresolved|empty', r'\bstop\b', r'\bask\b', r'repo override'],
                            'no Start sentence stops and asks for an unresolved `command verify`, naming the repo override', re.IGNORECASE)
        assert_one_sentence(self, sentences, [r'never guess'], 'no Start sentence says never guess the verify command', re.IGNORECASE)

    BUILD_ROUTES = BUILD_SKILL.parent / 'ROUTES.md'
    BUILD_BRIEF = BUILD_SKILL.parent / 'BRIEFS.md'

    def build_routes_text(self):
        """The build skill's SKILL.md and ROUTES.md as one text, since a route rule may live in either; fails while ROUTES.md is missing."""
        self.assertTrue(self.BUILD_ROUTES.is_file(), 'skills/build/ROUTES.md is missing')
        return '\n'.join(path.read_text(encoding='utf-8') for path in (self.BUILD_SKILL, self.BUILD_ROUTES))

    def test_the_build_skill_loads_routes_md_only_for_a_ticket_with_a_non_behaviour_ac(self):
        """Workflow-routes ticket 03: SKILL.md is at its byte cap, so the route rules sit in ROUTES.md (existence, link and
        budget are the doc-budget test above); the line that names it says when it is loaded."""
        _, look, measure, docs = constants.PROOF_KINDS
        assert_one_sentence(self, rule_sentences(self.build_text()), [re.escape(self.BUILD_ROUTES.name), rf'\b{look}\b', rf'\b{measure}\b', rf'\b{docs}\b'],
                            'no SKILL.md sentence says ROUTES.md is for a ticket with a look, measure or docs AC')

    def test_build_runs_red_first_only_for_behaviour_acs_and_proves_look_and_measure_acs_with_ticket_proof_not_the_test_writer(self):
        """Workflow-routes ticket 03, AC-15: the `## Red first` heading still follows `## Start` (the Start test above);
        its section is limited to `behaviour` ACs, and a ticket with none runs `ticket proof`, dispatches no test writer
        and writes no `Red:` line. The rule may sit in SKILL.md or in ROUTES.md."""
        _, look, measure, _ = constants.PROOF_KINDS
        skill = self.build_text()
        red = skill.split('## Red first', 1)[1].split('\n## ', 1)[0]
        self.assertRegex(red, r'\bbehaviour\b', 'the Red first section does not limit the red step to behaviour ACs')
        text = self.build_routes_text()
        calls = [' '.join(call.split()) for call in re.findall(r'`(?:[^`]*\s)?(ticket proof [^`]+)`', text)]
        parser = cli.build_parser()
        for kind in (look, measure):
            with self.subTest(kind=kind):
                forms = [call for call in calls if re.match(rf'ticket proof \S+ {kind}\b', call)]
                self.assertTrue(forms, f'no `ticket proof <ticket> {kind} …` call form')
                for call in forms:
                    self.assertFalse(refused(parser, call), f'the CLI parser refuses: {call}')
        sentences = rule_sentences(text)
        assert_one_sentence(self, sentences, [r'(?i)\bno test.writer\b'], 'no sentence says a ticket with no behaviour AC dispatches no test writer')
        assert_one_sentence(self, sentences, [r'(?i)\bno `Red:` line\b'], 'no sentence says a ticket with no behaviour AC writes no `Red:` line')

    def test_review_picks_combined_mode_for_an_all_look_or_docs_ticket_and_ticket_mode_for_any_other_ticket_and_risk_adds_security_in_both(self):
        """Workflow-routes ticket 03, AC-19 (D-8) and its 2026-10-23 Amended line: by key tokens inside one sentence each; ticket
        mode is for any other ticket (all-measure and look plus measure too), not only one with a `behaviour` AC."""
        _, look, _, docs = constants.PROOF_KINDS
        sentences = rule_sentences(self.review_text())
        assert_one_sentence(self, sentences, [r'(?i)\ball\b|\bevery\b|\bonly\b', rf'\b{look}\b', rf'\b{docs}\b', r'(?i)\bcombined\b'],
                            'no review sentence gives an all-look-or-docs ticket combined mode')
        assert_one_sentence(self, sentences, [r'(?i)ticket mode', r'(?i)any other ticket'],
                            'no review sentence gives any other ticket ticket mode')
        assert_one_sentence(self, sentences, [r'`risk` adds', r'\bsecurity\b', r'\bboth\b'],
                            'no review sentence says risk adds security in both modes')
        behaviour = constants.PROOF_KINDS[0]
        self.assertFalse([s for s in sentences if re.search(r'(?i)ticket mode', s) and re.search(rf'(?i)\b(?:with|has|needs|having) an? `?{behaviour}`? AC', s)],
                         'a review sentence gives ticket mode only to a ticket with a behaviour AC')

    def test_review_picks_combined_mode_for_a_small_behaviour_diff_and_ticket_mode_for_a_larger_diff_that_is_not_docs_only(self):
        """Time-levers ticket 04, AC-16 and AC-17 (D-14, D-41; Amended 2026-10-26: skill text only, review/SKILL.md combined-mode
        rule): 40 lines or fewer in 2 or fewer files, counting only source, config and script files, is combined; over either
        limit, a diff that is not docs-only is ticket mode. AC-18's rest (risk adds security, docs-only and all-look-or-docs
        stay combined) is held by the test above."""
        sentences = rule_sentences(self.review_text())
        assert_one_sentence(self, sentences, [r'(?i)\bcombined\b', r'\b40\b', r'\b2\b', r'(?i)\bsource\b', r'(?i)\bdocs\b', r'(?i)\btests?\b'],
                            'no review sentence gives a diff of 40 lines or fewer in 2 or fewer files, counting only source, config and script files, combined mode')
        assert_one_sentence(self, sentences, [r'(?i)ticket mode', r'(?i)\b(?:over|more than|above|exceed\w*)\b', r'\b40\b', r'(?i)docs-only'],
                            'no review sentence gives a diff over either limit that is not docs-only ticket mode')

    def test_review_close_step_says_a_delta_close_of_a_plan_or_whole_branch_review_passes_of(self):
        """Audit-2026-12 ticket 07, AC-21 (D-44): one sentence names `--of`, its three values and the delta close."""
        assert_one_sentence_of_text(self, self.review_text(), [r'--of\b', r'\bdelta\b', r'\bspec\b', r'\btickets\b', r'\bcumulative\b', r'\bcombined\b', r'(?i)light.path'],
                                    'no review sentence says a delta close of a plan, whole-branch or light-path review passes --of spec, tickets, cumulative or combined')

    def test_review_skill_passes_severity_for_each_lens_with_every_item_counting_accepted_and_rejected_findings(self):
        """Finding-records ticket 05, AC-14 (D-9): one block of SKILL.md names `--severity`, every `--item`, and accepted and rejected."""
        text = self.REVIEW_SKILL.read_text(encoding='utf-8')
        assert_one_sentence_of_text(self, text, [r'--severity\b', r'\bevery\b[^.;]{0,40}--item\b', r'\baccepted\b', r'\brejected\b'],
                                    'no review SKILL.md block passes --severity with every --item, counting accepted and rejected findings')

    def test_review_skill_gives_a_finding_the_round_fix_when_a_delta_round_first_raised_it_conflict_merge_included_else_first(self):
        """Finding-records ticket 05, AC-15 (D-3, D-17): one block of SKILL.md names `fix`, `delta`, conflict-merge and `first`;
        delta-rounds.md repeats the round rule where it describes the close."""
        assert_one_sentence_of_text(self, self.REVIEW_SKILL.read_text(encoding='utf-8'), [r'\bfix\b', r'\bdelta\b', r'conflict.merge', r'\bfirst\b'],
                                    'no review SKILL.md block gives a finding raised first by a delta or conflict-merge round the round fix, else first')
        assert_one_sentence_of_text(self, (self.REVIEW_SKILL.parent / 'delta-rounds.md').read_text(encoding='utf-8'), [r'\bfix\b', r'conflict.merge', r'\bfirst\b'],
                                    'no delta-rounds.md block gives a finding raised first by a delta or conflict-merge round the round fix, else first')

    def test_review_skill_counts_a_repeated_finding_once_in_the_round_that_first_raised_it_in_both_item_and_severity(self):
        """Finding-records ticket 05, AC-16 (D-15): one block of SKILL.md names a repeated finding, once, the round that first raised it, `--item` and `--severity`."""
        assert_one_sentence_of_text(self, self.REVIEW_SKILL.read_text(encoding='utf-8'),
                                    [r'\brepeat\w*', r'\bonce\b', r'first raised', r'--item\b', r'--severity\b'],
                                    'no review SKILL.md block counts a repeated finding once, in the round that first raised it, in both --item and --severity')

    def test_build_review_step_and_the_code_agent_name_the_small_diff_combined_case(self):
        """Time-levers ticket 04 (Touches, Amended 2026-10-26): build/SKILL.md's Review step names the small-diff case where it
        picks the mode; agents/code.md's combined line (:45) names the small diff."""
        build = rule_sentences(self.build_text())
        assert_one_sentence(self, build, [r'(?i)\bcombined\b', r'(?i)\bsmall[- ]diff\b'], 'no build sentence names the small diff beside combined mode')
        lines = (PLUGIN / 'agents' / 'code.md').read_text(encoding='utf-8').splitlines()
        combined = [line for line in lines if line.startswith('- combined')]
        self.assertEqual(len(combined), 1, 'agents/code.md has no single combined line')
        self.assertRegex(combined[0], r'(?i)\bsmall[- ]diff\b')

    def routes_sentences(self):
        """The build skill's SKILL.md and ROUTES.md as sentences, whitespace folded (a sentence ends at `. ` or `; `)."""
        return rule_sentences(self.build_routes_text())

    def test_routes_write_a_look_proof_only_when_every_look_ac_is_met_and_a_measure_proof_only_when_the_value_meets_the_ac_and_not_met_is_a_real_failure(self):
        """Workflow-routes ticket 03, review round 1 (High): a proof line is never written for an AC that is not met;
        not met goes back through the fix loop (the ticket's first implementer fixes, delta round, verify again)."""
        _, look, measure, _ = constants.PROOF_KINDS
        sentences = self.routes_sentences()
        self.assertTrue(any(re.search(rf'\b{look}\b', s) and re.search(r'\bmet\b', s) and re.search(r'(?i)\b(?:every|all)\b', s)
                            and re.search(r'(?i)\b(?:only|unless|never|not)\b', s) for s in sentences),
                        'no rule says a look proof is written only when every look AC is met')
        self.assertTrue(any(re.search(rf'\b{measure}\b', s) and re.search(r'(?i)\bvalue\b', s) and re.search(r'(?i)\bmeets?\b|\bmet\b', s)
                            and re.search(r'(?i)\b(?:only|unless|never|not)\b', s) for s in sentences),
                        'no rule says a measure proof is written only when the value meets the AC')
        self.assertTrue(any(re.search(r'(?i)\bnot met\b|\bunmet\b|\bnot meet', s) and 'failure' in s and re.search(r'(?i)\bdelta\b|verify again|fixes', s) for s in sentences),
                        'no rule says a not-met look or measure AC is a real failure that goes back to the fix loop')

    def test_routes_take_the_look_and_measure_proofs_again_after_a_conflict_merge_gives_a_new_ticket_tip(self):
        """Workflow-routes ticket 03, review round 1 (Low)."""
        self.assertTrue(any(re.search(r'(?i)conflict', s) and re.search(r'(?i)\bproofs?\b', s) and re.search(r'(?i)\bagain\b|\bre-?(?:take|run|do|measure)', s)
                            for s in self.routes_sentences()),
                        'no rule retakes the look and measure proofs after a conflict merge')

    def test_build_gives_a_look_ticket_its_ui_check_at_its_merge_turn_and_names_no_wave(self):
        """ROUTES.md or build's SKILL.md puts the check after the tip merge and before the ticket's own merge."""
        texts = [self.BUILD_ROUTES.read_text(encoding='utf-8'), self.BUILD_SKILL.read_text(encoding='utf-8'), merge_close_text(self)]
        assert_one_sentence(self, rule_sentences('\n\n'.join(texts).replace('`', '')), LOOK_AT_THE_MERGE_TURN,
                            'no build rule puts the UI check of a look ticket at its merge turn, on its branch, after the tip merge '
                            'and before its own merge', re.IGNORECASE)
        for name, text in zip(('ROUTES.md', 'SKILL.md', 'MERGE-CLOSE.md'), texts):
            with self.subTest(file=name):
                self.assertNotRegex(text, r'(?i)\bwave\b')

    def test_the_ui_doc_compares_each_look_ac_with_its_explore_reference_file_when_explore_md_exists_and_otherwise_runs_the_walkthrough(self):
        """Workflow-routes ticket 06, AC-23 and its Amended line (2026-10-22): the reference files are the `Reference:` lines
        of explore.md; a look AC not met names both files; without explore.md the walkthrough runs as today."""
        _, look, _, _ = constants.PROOF_KINDS
        text = self.BUILD_UI_DOC.read_text(encoding='utf-8')
        sentences = rule_sentences(text)
        self.assertTrue(any('explore.md' in s and re.search(rf'\b{look}\b', s) and re.search(r'(?i)\breference\b', s) and re.search(r'(?i)\bcompar', s)
                            for s in sentences), 'no rule compares each look AC with its reference file when explore.md exists')
        self.assertIn('Reference:', text)
        self.assertTrue(any(re.search(r'\bnot met\b', s) and re.search(r'\bboth\b', s) and re.search(r'(?i)\bfile names?\b', s) for s in sentences),
                        'no rule names both file names for a look AC that is not met')
        self.assertTrue(any('explore.md' in s and 'walkthrough' in s and re.search(r'(?i)\b(?:no|without|not|otherwise|absent|missing)\b', s) for s in sentences),
                        'no rule runs the walkthrough when there is no explore.md')

    def test_the_ui_doc_lists_each_difference_of_a_met_look_ac_from_its_reference_on_its_own_line(self):
        """p1-19 ticket 03, AC-7, D-4: a met `look` AC lists each difference from its reference on its own line."""
        _, look, _, _ = constants.PROOF_KINDS
        assert_one_sentence(self, rule_sentences(self.BUILD_UI_DOC.read_text(encoding='utf-8')),
                            [r'\bmet\b', rf'\b{look}\b', r'(?i)\bdifference', r'(?i)\breference\b', r'(?i)\bown line\b'],
                            'no UI-CHECK.md rule lists each difference of a met look AC from its reference on its own line')

    def test_the_ui_doc_writes_its_report_to_proof_nn_look_md_and_build_states_the_exception_to_cli_only_anomaly_edits(self):
        """Workflow-routes ticket 06, AC-23 and its Amended lines (2026-10-23): the report (met or not met per look AC, with the
        screenshot names) is written to `.anomaly/<unit>/proof/<NN>-look.md`; one sentence of build's docs states that write as
        an exception to the rule that every `.anomaly` edit goes through the CLI."""
        lines = rule_sentences(self.BUILD_UI_DOC.read_text(encoding='utf-8'))
        self.assertTrue(any(re.search(r'proof/[^\s`]*look\.md', line) and re.search(r'\bmet\b', line) and re.search(r'(?i)screenshot', line)
                            and re.search(r'(?i)\bwrit', line) for line in lines),
                        'no UI-CHECK.md line writes the met or not met report with screenshot names to proof/<NN>-look.md')
        sentences = rule_sentences('\n\n'.join(path.read_text(encoding='utf-8') for path in (self.BUILD_SKILL, self.BUILD_ROUTES, self.BUILD_UI_DOC)))
        self.assertTrue(any(re.search(r'\bexcept(?:ion)?\b', s) and re.search(r'\bWrite\b', s) and re.search(r'proof/[^\s`]*look|look\.md|\breport\b', s)
                            for s in sentences), 'no sentence names the report write as an exception to CLI-only .anomaly edits')

    def test_the_ui_doc_copies_the_report_screenshots_beside_it_and_routes_pass_the_absolute_report_and_explore_paths(self):
        """Workflow-routes ticket 06 review round 1: the session scratchpad is lost on a resume, so the screenshots the report
        names are copied into its `proof/` folder, inside the stated exception; the agent's checkout is the worktree, so
        build passes the absolute report path and the explore.md path."""
        ui = rule_sentences(self.BUILD_UI_DOC.read_text(encoding='utf-8'))
        self.assertTrue(any(re.search(r'(?i)\bcop(?:y|ies)\b', s) and re.search(r'(?i)screenshot', s) and 'proof/' in s for s in ui),
                        'no UI-CHECK.md rule copies the report screenshots into the proof folder')
        self.assertTrue(any(re.search(r'(?i)\babsolute\b', s) and re.search(r'(?i)\breport path\b', s) for s in ui),
                        'UI-CHECK.md does not write to the absolute report path its dispatch gives')
        routes = rule_sentences(self.BUILD_ROUTES.read_text(encoding='utf-8'))
        self.assertTrue(any(re.search(r'\bexcept(?:ion)?\b', s) and re.search(r'(?i)screenshot', s) and re.search(r'(?i)\bcop(?:y|ies)\b', s)
                            for s in routes), 'the exception to CLI-only .anomaly edits does not cover the screenshot copies')
        self.assertTrue(any(re.search(r'(?i)\bpass', s) and re.search(r'(?i)\babsolute\b', s) and 'explore.md' in s and re.search(r'(?i)\breport path\b', s)
                            for s in routes), 'ROUTES.md does not pass the absolute report and explore.md paths')

    def test_each_reviewer_agent_ends_its_finding_line_with_a_cause_from_the_closed_list(self):
        """ADR-0107: the shape line ends with the cause, one block holds `one name of: `, then each cause as
        `name (meaning)`, joined with `; ` in the order of the constant, then `. Pick` (backticks optional), and a
        sentence says to pick the main one, or `other`."""
        ending = f' — <{"|".join(constants.FINDING_STATES)}> · cause: <cause>'
        causes = '; '.join(f'{cause} ({meaning})' for cause, meaning in constants.RAISED_CAUSES.items())
        for name in ('code', 'feature', 'security', 'plan'):
            text = (PLUGIN / 'agents' / f'{name}.md').read_text(encoding='utf-8')
            with self.subTest(agent=name, fact='finding shape'):
                shapes = [line for line in text.splitlines() if line.startswith('- [<')]
                self.assertTrue(shapes and all(line.endswith(ending) for line in shapes), shapes)
            with self.subTest(agent=name, fact='cause names'):
                self.assertTrue(any(f'one name of: {causes}. Pick' in block for block in rule_sentences(text.replace('`', ''))),
                                f'no block of {name}.md holds `one name of:`, the whole cause list and then `. Pick`')
            with self.subTest(agent=name, fact='pick rule'):
                assert_one_sentence_of_text(self, text, [r'\bmain one\b', r'\bor other\b'],
                                            f'no block of {name}.md says to pick the main cause, or other')


class ReferenceTest(unittest.TestCase):
    REFERENCE = PLUGIN.parent.parent / 'docs' / 'reference.md'

    def help_names(self, *argv):
        """The names listed under a help text's positional arguments (the commands or the actions)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main([*argv, '--help'], environ={})
        if 'positional arguments:' not in out.getvalue():
            return []
        section = out.getvalue().split('positional arguments:', 1)[1].split('\noptions:', 1)[0]
        return re.findall(r'^ {4}([\w-]+)(?:\s|$)', section, re.M)

    def test_the_help_lists_the_groups_and_the_actions_of_a_group(self):
        self.assertIn('calibrate', self.help_names())
        self.assertIn('declare', self.help_names('calibrate'))
        self.assertEqual(self.help_names('measure'), [])

    def test_the_reference_command_section_equals_the_one_tests_reference_commands_prints(self):
        """AC-19, D-24, D-28: reference_commands.section() returns the whole "## Command line" section (its heading line up to,
        not including, the next "## " heading); the reference holds that same text, trailing whitespace aside."""
        if not self.REFERENCE.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        try:
            from tests import reference_commands
        except ImportError as error:
            self.fail(f'tests/reference_commands.py is missing: {error}')
        text = self.REFERENCE.read_text(encoding='utf-8')
        found = re.search(r'^## Command line\n.*?(?=^## |\Z)', text, re.M | re.S)
        self.assertIsNotNone(found, 'docs/reference.md has no "## Command line" section')
        self.assertEqual(found[0].rstrip(), reference_commands.section().rstrip(),
                         'docs/reference.md "## Command line" differs from tests/reference_commands.py section()')

    def test_no_skill_or_agent_file_cites_the_reference(self):
        """AC-21, D-9: an installed copy has no docs/reference.md. A whole-file absence check, so a plain substring scan."""
        files = [*(PLUGIN / 'skills').rglob('*.md'), *(PLUGIN / 'agents').rglob('*.md')]
        self.assertTrue(files, 'no skill or agent file found')
        citing = sorted(p.relative_to(PLUGIN).as_posix() for p in files if 'docs/reference.md' in p.read_text(encoding='utf-8'))
        self.assertEqual(citing, [], 'these files cite docs/reference.md')


class ErrorContractTest(unittest.TestCase):
    def test_path_record_file_and_git_errors_print_one_anomaly_line_and_exit_2(self):
        for error in (paths.PathError('no folder'), records.RecordError('bad record'), OSError('disk full'),
                      gitrepo.GitError('git commit failed')):
            def failing(args, environ, error=error):
                raise error

            def register(commands, common, failing=failing):
                commands.add_parser('fake', parents=[common]).set_defaults(handler=failing)
            fake = types.SimpleNamespace(register=register)
            with self.subTest(error=type(error).__name__), \
                    mock.patch.object(cli, 'command_modules', return_value=[fake]):
                code, out, err = run_cli('fake')
                self.assertEqual((code, out), (2, ''))
                self.assertEqual(err, f'anomaly: {error}\n')

    def test_a_usage_error_prints_one_anomaly_line_and_exits_2(self):
        for argv in ([], ['no-such-command'], ['observe', 'apply'], ['calibrate', 'decide', '--signature', 'x',
                                                                     '--result', 'maybe'], ['digest', '--nope']):
            with self.subTest(argv=argv):
                code, out, err = run_cli(*argv)
                self.assertEqual((code, out), (2, ''))
                self.assertTrue(err.startswith('anomaly: '), err)
                self.assertEqual(len(err.splitlines()), 1, err)

    def test_help_still_prints_the_usage_and_exits_0(self):
        with self.assertRaises(SystemExit) as raised:
            run_cli('--help')
        self.assertEqual(raised.exception.code, 0)

    def test_help_lists_every_command_and_an_unknown_command_is_refused_with_the_full_list(self):
        """AC-16."""
        names = {name for found in registered_names().values() for name in found}
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(['--help'], environ={})
        code, _, err = run_cli('no-such-command')
        self.assertEqual(code, 2)
        for name in names:
            with self.subTest(name=name):
                self.assertIn(name, out.getvalue())
                self.assertRegex(err, rf"(?:\(choose from |, )'?{re.escape(name)}'?(?:,|\))")


def registered_names():
    """{module name: the top-level command names its `register` adds}, each module built on its own parser."""
    common = cli.argparse.ArgumentParser(add_help=False)
    found = {}
    for module_name in cli.COMMANDS:
        commands = cli.Parser(prog='anomaly').add_subparsers(dest='command')
        cli.import_module(f'anomaly_loop.{module_name}').register(commands, common)
        found[module_name] = set(commands.choices)
    return found


class CommandModuleMapTest(unittest.TestCase):
    def test_the_name_to_module_map_equals_the_names_the_modules_register(self):
        """AC-17: the map is `cli.COMMAND_MODULES`, a dict from each top-level command name to its module name."""
        mapped = getattr(cli, 'COMMAND_MODULES', None)
        self.assertIsInstance(mapped, dict, 'cli.COMMAND_MODULES (command name -> module name) is missing')
        expected = {name: module for module, names in registered_names().items() for name in names}
        self.assertEqual(mapped, expected)


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / 'home'
        self.data = self.root / 'data'
        self.projects = self.root / 'projects'
        write_jsonl(self.projects / 'C--Work-demo' / f'{SID}.jsonl', [
            user(ts(0), 'hello'),
            assistant(ts(1), 'm1', out=10, branch='feat/PRJ42/x-ABC-12'),
            assistant(ts(2, day=3), 'm2', out=10, branch='feat/PRJ42/x-ABC-12'),
        ])

    def measure(self, *extra, environ=None, now=NOW):
        return run_cli('measure', '--home', str(self.home), '--data', str(self.data),
                            '--projects', str(self.projects), *extra, environ=environ, now=now)

    def rows(self):
        return [json.loads(line) for line in (self.home / 'metrics.jsonl').read_text(encoding='utf-8').splitlines()]

    def test_main_makes_stdout_utf8_so_a_pip_installed_anomaly_prints_non_ascii_into_a_pipe(self):
        """The `anomaly` entry point of pyproject.toml calls `cli.main` directly, not scripts/anomaly.py."""
        piped = io.TextIOWrapper(io.BytesIO(), encoding='ascii')
        with mock.patch.object(sys, 'stdout', piped), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(['no-such-command']), 2)
        self.assertEqual(piped.encoding, 'utf-8')

    def test_version_flag_prints_the_version_and_exits_zero_without_a_subcommand(self):
        """AC-1 (D-24): `main` handles `--version` before the required-subcommand parser."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(['--version'], environ={})
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), f'anomaly {upgrade.VERSION}\n')

    def test_durable_output_goes_to_home_and_throwaway_state_to_data(self):
        code, _, _ = self.measure()
        self.assertEqual(code, 0)
        self.assertTrue((self.home / 'metrics.jsonl').is_file())
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ['metrics.jsonl'])
        self.assertTrue((self.data / 'measure-state.json').is_file())
        self.assertTrue((self.data / 'cache' / 'prompts.jsonl').is_file())
        self.assertNotIn('hello', (self.data / 'cache' / 'prompts.jsonl').read_text(encoding='utf-8'))

    def test_summary_shows_rows_date_range_and_weighted_total(self):
        _, out, _ = self.measure()
        self.assertIn('rows 1', out)
        self.assertIn('2026-10-01 to 2026-10-03', out)
        expected = 2 * (100 * 1 + 50 * 1.25 + 1000 * 0.1) + 20 * 5
        self.assertIn(f'weighted tokens: {expected:,.0f}', out)

    def test_summary_shows_subagent_seconds_by_type_summed_over_rows_largest_first_after_weighted_tokens(self):
        second = '11111111-aaaa-bbbb-cccc-000000000002'
        write_jsonl(self.projects / 'C--Work-demo' / f'{second}.jsonl', [user(ts(0), 'again'), assistant(ts(1), 'm9')])
        for sid, spawns in ((SID, {'agent-a1': ('Explore', 40, 'sonnet'), 'agent-a2': ('general-purpose', 10, 'opus')}),
                            (second, {'agent-b1': ('Explore', 20, 'sonnet'), 'agent-b2': ('Plan', 90, 'haiku')})):
            for name, (agent_type, seconds, model) in spawns.items():
                base = self.projects / 'C--Work-demo' / sid / 'subagents'
                write_jsonl(base / f'{name}.jsonl', [assistant(ts(10), name + 'x'), assistant(ts(10 + seconds // 60, seconds % 60), name + 'y')])
                (base / f'{name}.meta.json').write_text(json.dumps({'agentType': agent_type, 'model': model}),
                                                        encoding='utf-8')
        _, out, _ = self.measure()
        lines = out.splitlines()
        weighted = next(i for i, line in enumerate(lines) if line.startswith('weighted tokens:'))
        self.assertEqual(lines[weighted + 1], 'subagent seconds: Plan 90, Explore 60, general-purpose 10')
        # AC-8: the same sum by model, on the next line, largest first
        self.assertEqual(lines[weighted + 2], 'subagent seconds by model: haiku 90, sonnet 60, opus 10')

        # a row written before the seconds existed sits next to one that has them; a tie is by name
        rows = self.rows()
        for row in rows:
            if row['session_id'] == second:
                row['subagents'].pop('seconds_by_type')
                row['subagents'].pop('seconds_by_model')
            else:
                row['subagents']['seconds_by_model'] = {'sonnet': 30, 'opus': 30, 'haiku': 20}
        (self.home / 'metrics.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
        _, out, _ = self.measure()
        self.assertIn('skipped 2', out)
        self.assertIn('subagent seconds: Explore 40, general-purpose 10\n', out)
        self.assertIn('subagent seconds by model: opus 30, sonnet 30, haiku 20\n', out)

    def test_a_hand_edited_non_number_seconds_or_weighted_value_is_left_out_and_measure_still_runs(self):
        base = self.projects / 'C--Work-demo' / SID / 'subagents'
        write_jsonl(base / 'agent-a1.jsonl', [assistant(ts(10), 'a'), assistant(ts(10, 30), 'b')])
        (base / 'agent-a1.meta.json').write_text(json.dumps({'agentType': 'Explore'}), encoding='utf-8')
        self.measure()
        rows = self.rows()
        rows[0]['subagents']['seconds_by_type'].update({'Plan': 'x', 'Bad': None, 'Nan': float('nan'), 'Inf': float('inf'), 'Half': 2.5})
        rows[0]['weighted'] = 'x'
        (self.home / 'metrics.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
        code, out, _ = self.measure()
        self.assertEqual(code, 0)
        self.assertIn('subagent seconds: Explore 30, Half 2.5\n', out)
        self.assertIn('weighted tokens: 0\n', out)

    def test_summary_prints_no_subagent_seconds_line_when_no_session_spawned_a_subagent(self):
        _, out, _ = self.measure()
        self.assertNotIn('subagent seconds', out)

    def test_second_run_skips_unchanged_sessions_and_full_rereads(self):
        self.measure()
        _, out, _ = self.measure()
        self.assertIn('processed 0, skipped 1', out)
        _, out, _ = self.measure('--full')
        self.assertIn('processed 1, skipped 0', out)

    def test_missing_profile_is_reported_once_in_one_line_and_measure_still_runs(self):
        code, out, _ = self.measure()
        self.assertEqual(code, 0)
        lines = [line for line in out.splitlines() if line.startswith('profile:')]
        self.assertEqual(len(lines), 1)
        self.assertIn('tracker', lines[0])
        self.assertIn(str(self.home / 'profile.md'), lines[0])
        self.assertEqual(len(self.rows()), 1)

    def test_complete_profile_prints_no_profile_line(self):
        self.home.mkdir()
        (self.home / 'profile.md').write_text(FULL_PROFILE, encoding='utf-8', newline='\n')
        _, out, _ = self.measure()
        self.assertNotIn('profile:', out)

    def test_ticket_key_pattern_comes_from_the_profile(self):
        self.measure()
        self.assertEqual(self.rows()[0]['ticket_keys'], ['ABC-12'])
        self.home.mkdir(exist_ok=True)
        (self.home / 'profile.md').write_text(FULL_PROFILE, encoding='utf-8', newline='\n')
        self.measure('--full')
        self.assertEqual(self.rows()[0]['ticket_keys'], ['PRJ42'])

    def test_without_a_data_folder_uses_os_cache_outside_home(self):
        cache = self.root / 'cache'
        env = {'LOCALAPPDATA': str(cache), 'XDG_CACHE_HOME': str(cache)}
        data = cache / 'anomaly' / 'data' if os.name == 'nt' else cache / 'anomaly'
        self.assertEqual(run_cli('measure', '--home', str(self.home), '--projects', str(self.projects), environ=env)[::2], (0, ''))
        self.assertTrue((data / 'measure-state.json').is_file() and not (self.home / 'measure-state.json').exists() and not (self.home / 'cache').exists())

    def test_file_system_errors_are_reported_like_path_errors(self):
        blocker = self.root / 'blocker'
        blocker.write_text('not a folder', encoding='utf-8')
        code, out, err = run_cli('measure', '--home', str(blocker / 'home'), '--data', str(self.data),
                                      '--projects', str(self.projects))
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith('anomaly: '))
        self.assertEqual(out, '')

    def test_environment_fallbacks_for_home_data_and_projects(self):
        environ = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.home), 'ANOMALY_DATA': str(self.data),
                   'ANOMALY_PROJECTS': str(self.projects)}
        code, _, _ = run_cli('measure', environ=environ)
        self.assertEqual(code, 0)
        self.assertTrue((self.home / 'metrics.jsonl').is_file())
        self.assertTrue((self.data / 'measure-state.json').is_file())

    def test_unfilled_home_placeholder_prints_a_one_line_notice_with_the_path_used(self):
        environ = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.home)}
        _, out, _ = run_cli('measure', '--home', '${user_config.home}', '--data', str(self.data),
                                 '--projects', str(self.projects), environ=environ)
        notices = [line for line in out.splitlines() if line.startswith('home:')]
        self.assertEqual(notices, [f'home: placeholder unfilled, using {self.home}'])
        self.assertTrue((self.home / 'metrics.jsonl').is_file())

    def test_a_real_home_option_prints_no_notice(self):
        _, out, _ = self.measure()
        self.assertNotIn('home:', out)

    def test_the_injected_clock_reaches_the_handler(self):
        self.home.mkdir(exist_ok=True)
        (self.home / 'profile.md').write_text('---\nprompt_excerpts: on\n---\n', encoding='utf-8', newline='\n')
        self.measure(now=datetime(2026, 10, 4, tzinfo=timezone.utc))
        cache = self.data / 'cache' / 'prompts.jsonl'
        self.assertIn('hello', cache.read_text(encoding='utf-8'))
        self.measure('--full', now=datetime(2026, 12, 31, tzinfo=timezone.utc))
        self.assertNotIn('hello', cache.read_text(encoding='utf-8'))

    def test_empty_transcript_root_gives_zero_rows_summary(self):
        (self.root / 'none').mkdir()
        code, out, _ = run_cli('measure', '--home', str(self.home), '--data', str(self.data),
                                    '--projects', str(self.root / 'none'))
        self.assertEqual(code, 0)
        self.assertIn('rows 0', out)
        self.assertIn('weighted tokens: 0', out)

    def test_missing_transcript_root_is_a_clear_error(self):
        code, _, err = run_cli('measure', '--home', str(self.home), '--data', str(self.data),
                                    '--projects', str(self.root / 'absent'))
        self.assertEqual(code, 2)
        self.assertIn('transcript folder', err)

    def test_a_data_folder_inside_home_is_refused_and_home_is_not_made(self):
        """Same contract as `worklog add`: the path error comes before any folder is made (its env var, ANOMALY_DATA,
        is read the same way)."""
        inside = str(self.home / 'data')
        assert_cli_error(self, run_cli('measure', '--home', str(self.home), '--data', inside,
                                       '--projects', str(self.projects)), 'is inside home')
        assert_cli_error(self, run_cli('measure', '--home', str(self.home), '--projects', str(self.projects),
                                       environ={'ANOMALY_DATA': inside}), 'is inside home')
        self.assertFalse(self.home.exists())

    def test_measure_prints_no_addendum_not_even_the_calibrate_one(self):
        """AC-13: `measure` also runs inside calibrate, and prints neither addenda file."""
        for skill in ('measure', 'calibrate'):
            addenda.append_line(addenda.addendum_path(self.home, skill), f'A rule for {skill}.', f'sig-{skill}',
                                '0a1b2c3d')
        code, out, _ = self.measure()
        self.assertEqual(code, 0)
        self.assertNotIn('A rule for', out)


class PlanningDocsTest(unittest.TestCase):
    """The planning docs under `docs/` (workflow-plan ticket 02, AC-3 to AC-5): each within its budget."""
    DOCS_DIR = PLUGIN / 'docs'
    FORMATS = DOCS_DIR / 'formats.md'
    BOUNDARIES = DOCS_DIR / 'boundaries.md'
    DOC_NAMES = (FORMATS.name, BOUNDARIES.name)   # shared shapes; where each planning stage ends
    REFERENCE = PLUGIN.parent.parent / 'docs' / 'reference.md'
    CONTEXT = PLUGIN.parent.parent / 'CONTEXT.md'

    def doc_text(self, path):
        self.assertTrue(path.is_file(), f'docs/{path.name} is missing')
        return path.read_text(encoding='utf-8')

    def test_each_planning_doc_exists(self):
        for name in self.DOC_NAMES:
            with self.subTest(doc=name):
                self.assertTrue((self.DOCS_DIR / name).is_file(), f'docs/{name} is missing')

    def test_the_formats_doc_holds_the_finish_file_labels_of_the_code(self):
        """AC-18: the finish.md section names each label of `mr_body.FINISH_LABELS` and `mr finish`."""
        text = self.doc_text(self.FORMATS)
        parts = text.split('## finish.md', 1)   # mr-body-finish-results ticket 05, AC-18: the finish file's shape
        self.assertEqual(len(parts), 2, 'formats.md has no "## finish.md" section')
        section = parts[1].split('\n## ', 1)[0]
        for label in mr_body.FINISH_LABELS.values():
            with self.subTest(finish_label=label):
                self.assertIn(f'{label}:', section)
        self.assertIn('mr finish', section)

    def context_sentences(self):
        text = self.doc_text(self.BOUNDARIES)
        return rule_sentences(text.split('\n## Context', 1)[1])

    def test_boundaries_offers_a_new_session_after_slice_and_still_never_clears_between_planning_stages(self):
        """AC-6, D-34."""
        sentences = self.context_sentences()
        assert_one_sentence(self, sentences, [r'(?i)new session', r'(?i)\bafter `slice`', r'(?i)\bon a no\b[^.;]*`/clear` once'],
                            'no Context sentence offers a new session after slice')
        assert_one_sentence(self, sentences, [r'Never offer `/clear` between', r'`interview`', r'`specify`', r'`slice`'],
                            'no Context sentence never offers `/clear` between the planning stages')

    def test_boundaries_starts_a_session_with_no_card_detaches_it_in_the_same_turn_and_a_refusal_stops_nothing(self):
        """detach-started-sessions ticket 01, AC-1, AC-2, AC-4, D-1 to D-3; no card and the same turn: ADR-0108."""
        block = [s for s in self.context_sentences() if re.search(r'(?i)\bstarting session detaches\b', s)]
        self.assertEqual(len(block), 1, 'the Context section has no single block that owns the detach rule')
        detach = block[0]
        for pattern in (r'(?i)\bstarted\b', r'(?i)\bstarting session detaches\b', r'(?i)\bin the same turn\b',
                        r'(?i)\bnever\b[^.]*\bcard\b', r'(?i)if the host can detach a started session'):
            with self.subTest(ac='AC-1', pattern=pattern):
                self.assertRegex(detach, pattern)
        for pattern in (r'(?i)\bonly the session its own start created\b', r'(?i)\bopens? by hand is never detached\b',
                        r'(?i)\bno lookup by title\b'):
            with self.subTest(ac='T-1', pattern=pattern):
                self.assertRegex(detach, pattern)
        for pattern in (r'(?i)\ba yes to another question\b[^.]*\bis a no\b', r'(?i)\bdismissed question\b[^.]*\bis a no\b',
                        r'(?i)\bno answer\b[^.]*\bis a no\b'):
            with self.subTest(adr='0108', pattern=pattern):
                self.assertRegex(detach, pattern)
        for pattern in (r'(?i)\brefused\b', r'(?i)\bone line\b', r'(?i)\bstops? nothing\b|\b(?:not|never)\b[^.]{0,20}\bstop'):
            with self.subTest(ac='AC-2', pattern=pattern):
                self.assertRegex(detach, pattern)
        self.assertNotRegex(detach, r'mcp__|\b\w+_session\b', 'the detach block names a host tool')

    def test_boundaries_plans_in_one_window_up_to_about_200k_tokens_and_no_longer_says_150k(self):
        """detach-started-sessions ticket 03, AC-9, D-12."""
        assert_one_sentence(self, self.context_sentences(), [r'(?i)\bplan in one window\b', r'\babout 200k tokens\b'],
                            'no Context sentence says to plan in one window up to about 200k tokens')
        self.assertNotIn('150k', self.doc_text(self.BOUNDARIES), 'boundaries.md still says 150k')

    def test_boundaries_offers_a_slice_session_past_the_planning_line_after_specify_on_a_capable_host(self):
        """detach-started-sessions ticket 03, AC-10, D-11, D-13: one block holds the whole offer rule."""
        assert_one_sentence(self, self.context_sentences(),
                            [r'(?i)\bpast\b', r'(?i)\bafter `specify`', r'(?i)can start a session', r'`worklog name <unit> slice`',
                             r'(?i)\bnew session\b', r'`/anomaly:slice <unit>`', r'(?i)\bonly on the user.s yes\b',
                             r'(?i)\btitle\b', r'(?i)\bdetach'],
                            'no Context block offers a slice session past the line after specify with the worklog name title, detached')

    def test_boundaries_tells_the_user_a_fresh_window_is_safer_before_specify_and_on_a_host_that_cannot_start_a_session(self):
        """detach-started-sessions ticket 03, AC-11, D-11, D-13."""
        assert_one_sentence(self, self.context_sentences(),
                            [r'(?i)\bbefore `specify`', r'(?i)cannot start a session', r'(?i)\bfresh window is the safer place\b'],
                            'no Context sentence says a fresh window is the safer place before specify and on a host that cannot start a session')

    def test_boundaries_falls_back_to_the_fresh_window_hint_when_the_user_declines_the_slice_offer(self):
        """detach-started-sessions ticket 03, Amended 2026-12-09 (user): a no to the offer gives the fresh-window hint."""
        assert_one_sentence(self, self.context_sentences(),
                            [r'`worklog name <unit> slice`', r'`/anomaly:slice <unit>`', r'(?i)\bon a no\b|declin',
                             r'(?i)\bfresh window is the safer place\b'],
                            'no Context block of the slice offer says a fresh window is the safer place when the user declines it')

    def test_boundaries_puts_commands_in_the_final_message_and_hands_git_commands_with_no_pager(self):
        """AC-42, D-36."""
        sentences = self.context_sentences()
        assert_one_sentence(self, sentences, [r'(?i)\bcommands\b', r'(?i)final message', r'(?i)not before a dialog'],
                            'no Context sentence puts commands in the final message, not before a dialog')
        assert_one_sentence(self, sentences, [r'(?i)\bgit\b', r'`git --no-pager`'],
                            'no Context sentence starts handed git commands with `git --no-pager`')

    def test_the_reference_has_a_planning_formats_section_naming_both_docs(self):
        if not self.REFERENCE.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        parts = self.REFERENCE.read_text(encoding='utf-8').split('## Planning formats', 1)
        self.assertEqual(len(parts), 2, 'docs/reference.md has no "## Planning formats" section')
        section = parts[1].split('\n## ', 1)[0]
        for name in self.DOC_NAMES:
            with self.subTest(doc=name):
                self.assertIn(f'docs/{name}', section)


class PlanReviewerTest(unittest.TestCase):
    """Ticket 06 (AC-12, AC-13): the read-only plan reviewer agent and its two mode docs."""
    AGENT = PLUGIN / 'agents' / 'plan.md'
    SPEC = PLUGIN / 'skills' / 'review' / 'plan-spec.md'
    TICKETS = PLUGIN / 'skills' / 'review' / 'plan-tickets.md'
    REFERENCE = PLUGIN.parent.parent / 'docs' / 'reference.md'

    def text(self, path):
        self.assertTrue(path.is_file(), path.relative_to(PLUGIN).as_posix())
        return path.read_text(encoding='utf-8')

    def items(self, path, headings):
        """Each heading is the start of one numbered check item in the doc (`3. Sizing.`); the item must exist as its own line."""
        text = self.text(path)
        for heading in headings:
            with self.subTest(doc=path.name, check=heading):
                self.assertRegex(text, re.compile(rf'^\d+\. {heading}\b', re.M))

    def test_the_plan_agent_loads_the_two_mode_docs(self):
        text = self.text(self.AGENT)
        for doc in ('skills/review/plan-spec.md', 'skills/review/plan-tickets.md'):
            self.assertIn(doc, text)

    def test_each_plan_mode_doc_exists(self):
        for path in (self.SPEC, self.TICKETS):
            with self.subTest(doc=path.name):
                self.text(path)

    def test_spec_mode_checks_claims_testable_acs_owned_out_of_scope_lines_and_open_questions(self):
        """AC-12."""
        self.items(self.SPEC, ['Code claims', 'Tool claims', 'Testable ACs', 'Out of scope', 'Open questions'])

    def test_check_10_of_the_spec_gate_names_the_five_edge_rows_with_their_answers(self):
        """Spec-edge-table ticket 01, AC-1: a numbered check 10 that starts `Edge table.`; its one block names the five trigger rows and their answers."""
        text = self.text(self.SPEC)
        self.assertRegex(text, re.compile(r'^10\. Edge table\.', re.M), 'plan-spec.md has no numbered check 10 that starts `Edge table.`')
        assert_one_sentence_of_text(self, text, [r'^Edge table\.', r'external call', r'failure outcome', r'timeout', r'outside input', r'validation', r'refusal',
                                                 r'state change', r'allowed states', r'who may do it', r'repeated or concurrent call',
                                                 r'list, loop or retry over stored or external data', r'\blimit\b', r'new query, table or migration', r'\bindex\b', r'way back'],
                                    'no block of plan-spec.md starts `Edge table.` and names the five trigger rows with their answers')

    def test_check_10_takes_its_answer_from_the_ac_or_an_edge_decision_and_makes_a_fitting_row_with_no_answer_a_blocker(self):
        """Spec-edge-table ticket 01, AC-2: the same block, in one place."""
        assert_one_sentence_of_text(self, self.text(self.SPEC), [r'^Edge table\.', r'answer is in the AC or an Edge: D-n', r'not applicable', r'with a reason',
                                                                 r'fitting row with no answer is a Blocker'],
                                    'check 10 does not say where the answer is, that an Edge: D-n may say "not applicable" with a reason, and that a fitting row with no answer is a Blocker')

    def test_the_decisions_prefix_line_lists_edge_with_its_shape_and_what_it_answers(self):
        """Spec-edge-table ticket 01, AC-8."""
        text = (PLUGIN / 'docs' / 'formats.md').read_text(encoding='utf-8')
        assert_one_sentence_of_text(self, text, [r'^Prefixes:', r'Edge:', re.escape('- D-n: Edge: AC-n, <trigger> → <outcome>'), r'answers one row of plan-spec check 10 for one AC'],
                                    'the prefix line of docs/formats.md does not list Edge: with its shape and say it answers one row of plan-spec check 10 for one AC')

    def test_the_specify_ac_rule_answers_each_fitting_edge_row_in_the_ac_or_an_edge_decision_and_names_plan_spec_as_owner(self):
        """Spec-edge-table ticket 01, AC-9."""
        assert_one_sentence_of_text(self, (PLUGIN / 'skills' / 'specify' / 'SKILL.md').read_text(encoding='utf-8'),
                                    [r'real error paths', r'each edge row that fits an AC is answered in the AC or an Edge: D-n', r'plan-spec\.md', r'owns the rows'],
                                    'the AC rule of specify does not say each fitting edge row is answered in the AC or an Edge: D-n and that plan-spec.md owns the rows')

    def test_the_slice_self_contained_rule_copies_the_edge_decisions_that_name_a_covered_ac(self):
        """Spec-edge-table ticket 01, AC-10."""
        assert_one_sentence_of_text(self, (PLUGIN / 'skills' / 'slice' / 'SKILL.md').read_text(encoding='utf-8'),
                                    [r'^Self-contained:', r'Edge: decisions that name a covered AC are among'],
                                    'the Self-contained rule of slice does not say the Edge: decisions that name a covered AC are among the D-n lines a ticket copies')

    def test_the_test_writer_brief_gives_each_edge_decision_that_states_an_outcome_a_test_and_none_for_a_not_applicable_one(self):
        """Spec-edge-table ticket 01, AC-11 and its Amended line (D-4 Amended): one bullet of the brief."""
        sentences = rule_sentences((PLUGIN / 'skills' / 'build' / 'TEST-WRITER.md').read_text(encoding='utf-8').replace('`', ''))
        assert_one_sentence(self, sentences, [r'Each Edge: decision of the ticket that states an outcome has a test of that outcome', r'an extended test counts', r'not applicable', r'gets none'],
                            'no bullet of TEST-WRITER.md says: each Edge: decision that states an outcome has a test, an extended one counts, none for a "not applicable" one', re.IGNORECASE)

    def test_the_interview_round_asks_the_edge_rows_before_the_close_and_defaults_an_obvious_one(self):
        """Spec-edge-table ticket 01, AC-12: one bullet under "A round"."""
        text = (PLUGIN / 'skills' / 'interview' / 'SKILL.md').read_text(encoding='utf-8')
        self.assertIn('\n## A round', text)
        section = text.split('\n## A round', 1)[1].split('\n## ', 1)[0]
        assert_one_sentence_of_text(self, section, [r'^Before the close', r'ask the edge rows of \[plan-spec\.md\]\([^)]*plan-spec\.md\) check 10', r'fit each behaviour the idea adds',
                                                    r'obvious answer goes in the defaults block'],
                                    'no bullet under "A round" of interview says: before the close, ask the edge rows of check 10, and an obvious answer goes in the defaults block')

    def test_the_interview_and_specify_skills_link_the_edge_rows_and_never_copy_them(self):
        """Spec-edge-table ticket 01, AC-13 (a guard, green before the change)."""
        for name in ('interview', 'specify'):
            text = (PLUGIN / 'skills' / name / 'SKILL.md').read_text(encoding='utf-8')
            for phrase in ('the index and the way back', 'the failure outcome and the timeout'):
                with self.subTest(skill=name, phrase=phrase):
                    self.assertNotIn(phrase, text)

    def test_tickets_mode_checks_the_seven_slice_checks(self):
        """AC-13: ordering, invented paths, hidden dependencies, sizing, Restates overlap, Touches complete, AC coverage, Tests level."""
        self.items(self.TICKETS, ['Ordering', 'Invented paths', 'Hidden dependencies between parallel tickets', 'Sizing',
                                  '`Restates:` complete', '`Touches:` complete', 'AC coverage', '`Tests:` level per AC'])

    def test_the_sizing_check_reports_a_ticket_outside_the_band_with_no_reason_as_medium_and_keeps_its_limits(self):
        """Review-economy ticket 06, AC-24 (D-13 Amended): the band replaces only the "few lines" clause."""
        text = self.text(self.TICKETS)
        assert_one_sentence_of_text(self, text, [r'^Sizing\.', r'100 to 400', r'no reason', r'\bMedium\b'],
                                    'no sentence of the sizing check reports a ticket outside 100 to 400 lines with no reason as Medium')
        assert_one_sentence_of_text(self, text, [r'^Sizing\.', r'more than 5 files', r'more than one subsystem', r'\bMedium\b'],
                                    'the sizing check lost its limits of 5 files and one subsystem, or their Medium severity')
        assert_one_sentence_of_text(self, self.text(self.AGENT), [r'^Medium:', r'over 5 files', r'more than one subsystem'],
                                    'the plan agent Medium list lost the 5 file and one subsystem limits')
        self.assertNotIn('a few lines', text, 'plan-tickets.md still says a few lines is too small')

    def test_tickets_mode_checks_the_model_line_against_the_slice_rule_and_reports_a_break_as_medium(self):
        """AC-15: one numbered check item names the `Model:` line, the rule's two triggers, `seams.md` and the
        severity Medium."""
        sentences = rule_sentences(self.text(self.TICKETS))
        assert_one_sentence(self, sentences, [re.escape('`implement_wide`'), re.escape('`Restates:`'), re.escape('`Touches:`'), re.escape('`seams.md`'),
                                              r'`implement`(?!_)'],
                            'no sentence of plan-tickets.md checks the `Model:` line against the slice rule')
        assert_one_sentence(self, sentences, [r'\bbreaks the rule\b', r'\bMedium\b'], 'no sentence of plan-tickets.md reports a `Model:` break as Medium')

    def test_tickets_mode_runs_the_touches_grep_and_reports_an_unlisted_hit_as_medium(self):
        """Audit-2026-12 ticket 05, AC-10, D-4: one numbered check before the Report step, which stays last."""
        text = self.text(self.TICKETS)
        assert_one_sentence(self, rule_sentences(text), [re.escape('`Touches:`') + r' complete', r'\bgrep\b', r'\btests\b', r'\bfixtures\b', r'\bcallers\b', r'\bnot listed\b', r'\bMedium\b'],
                            'no sentence of plan-tickets.md runs the `Touches:` grep and reports a hit that must be edited and is not listed as Medium')
        self.assertRegex(text, re.compile(r'^\d+\. `Touches:` complete\b.*?^\d+\. Report\b', re.M | re.S), 'the `Touches:` complete check is not before the Report step')

    def test_an_invented_path_finding_quotes_the_search_that_found_nothing(self):
        """AC-9 (D-11): check 2 of plan-tickets.md holds one sentence: an invented-path finding quotes its search."""
        assert_one_sentence_of_text(self, self.text(self.TICKETS),
                                    [r'Invented paths', r'\bquotes?\b', r'\bsearch', r'found nothing'],
                                    'check 2 of plan-tickets.md does not say an invented-path finding quotes the search that found nothing')

    def test_check_12_of_tickets_mode_makes_a_result_left_unstated_a_blocker_only_with_one_concrete_case(self):
        text = self.text(self.TICKETS)
        self.assertRegex(text, re.compile(r'^12\. Unstated results\.', re.M), 'plan-tickets.md has no numbered check 12 that starts `Unstated results.`')
        assert_one_sentence_of_text(self, text, [r'^Unstated results\.', r'behaviour AC', r'result its test must assert', r'Blocker only when the finding names one concrete case',
                                                 r'neither the AC nor a D-n or Amended line', r'doubt that names no concrete case is not a Blocker'],
                                    'check 12 of plan-tickets.md does not make an unstated result a Blocker only for one concrete case that neither the AC nor a D-n or Amended line states')

    def test_tickets_mode_judges_blocker_reasons_and_shared_formats(self):
        text = self.text(self.TICKETS)
        assert_one_sentence_of_text(self, text, [r'\bblocker\b', r'\breason\b', r'\bnot (a )?valid\b|\binvalid\b', r'\bHigh\b'],
                                    'plan-tickets.md does not report a blocker whose reason is not a valid one as High')
        assert_one_sentence_of_text(self, text, [r'shared format', r'\bno exact example\b', r'word for word', r'each ticket that uses it', r'\bHigh\b'],
                                    'plan-tickets.md does not report a shared format with no exact example, or not copied word for word, as High')
        assert_one_sentence_of_text(self, text, [r'uses only a shared format', r'\bno blocker\b'],
                                    'plan-tickets.md does not say a ticket that uses only a shared format of another ticket needs no blocker')

    def test_the_clean_check_line_shape_of_the_plan_agent_stays(self):
        """AC-10 (D-11): the clean-check line of agents/plan.md keeps its shape."""
        self.assertIn('`fine: <class> — <what you checked>`', self.text(self.AGENT))

    def test_the_new_files_do_not_name_the_environment_plan_reviewers(self):
        """ADR-0006: plan-audit and plan-sanity are not copied and not named."""
        for path in (self.AGENT, self.SPEC, self.TICKETS):
            text = self.text(path).lower()
            for name in ('plan-audit', 'plan-sanity'):
                with self.subTest(doc=path.name, name=name):
                    self.assertNotIn(name, text)


class PlanGateReviewTest(unittest.TestCase):
    """Workflow-plan ticket 07 (AC-14, AC-15): the review skill's `spec` and `tickets` modes, the plan lens,
    the reference and glossary lines, and ADR-0015."""
    ROOT = PLUGIN.parent.parent
    REVIEW = PLUGIN / 'skills' / 'review'
    SKILL = REVIEW / 'SKILL.md'
    PLAN_AGENT = PLUGIN / 'agents' / 'plan.md'
    BRIEFS = REVIEW / 'BRIEFS.md'

    def skill(self):
        self.assertTrue(self.SKILL.is_file())
        return self.SKILL.read_text(encoding='utf-8')

    def section(self, heading):
        return self.skill().split(heading, 1)[1].split('\n## ', 1)[0]

    def mode_rows(self):
        return {mode: line for mode in ('spec', 'tickets')
                for line in self.skill().splitlines() if re.match(rf'\|\s*`?{mode}`?\s*\|', line)}

    def test_the_mode_table_has_a_row_for_spec_and_tickets_that_dispatch_the_plan_agent(self):
        rows = self.mode_rows()
        self.assertEqual(sorted(rows), ['spec', 'tickets'])
        for mode, row in rows.items():
            with self.subTest(mode=mode):
                assert_one_sentence(self, rule_sentences(row), [r'anomaly:plan', rf'\b{mode} mode\b'], f'the {mode} row does not dispatch anomaly:plan in {mode} mode')

    def test_the_lens_step_names_the_plan_lens(self):
        step = next(line for line in self.skill().splitlines() if line.startswith('9. '))
        assert_one_sentence(self, rule_sentences(step), [re.escape(f'`{lens.PLAN_LENS}`')], 'no sentence of review step 9 names the plan lens')

    def test_a_failed_read_of_the_plan_agents_mode_doc_is_answered_with_that_file_by_sendmessage(self):
        doc_path = self.REVIEW / 'READ-FAILS.md'
        self.assertTrue(doc_path.is_file(), 'skills/review/READ-FAILS.md is missing')
        self.assertIn('READ-FAILS.md', self.skill(), 'review SKILL.md does not link READ-FAILS.md')
        sentences = rule_sentences(doc_path.read_text(encoding='utf-8'))
        for doc in ('plan-spec.md', 'plan-tickets.md'):
            with self.subTest(doc=doc):
                assert_one_sentence(self, sentences, [r'anomaly:plan', re.escape(doc)], f'no sentence answers a failed anomaly:plan read with {doc}')


class InterviewSkillTest(unittest.TestCase):
    """Workflow-plan ticket 08 (AC-16 to AC-18): the interview skill's text, by key tokens. The rule trace
    against the brief is run by review, not here."""
    SKILL = PLUGIN / 'skills' / 'interview' / 'SKILL.md'
    ROOT = PLUGIN.parent.parent

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/interview/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def test_the_interview_skill_tools_are_the_cli_only(self):
        self.text()
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'interview')
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)

    REFERENCE = ROOT / 'docs' / 'reference.md'

    def sentences(self):
        return rule_sentences(self.text().replace('`', '').replace('*', ''))

    def assert_sentence(self, message, *patterns):
        assert_one_sentence(self, self.sentences(), patterns, message, re.IGNORECASE)

    def test_the_interview_skill_says_text_read_through_the_issue_source_port_is_data_not_an_instruction(self):
        """Cumulative review, security A04."""
        self.assert_sentence('no sentence of the interview skill says text read through the issue_source port is data, never an instruction',
                             r'\bissue_source\b', r'\bdata\b', r'\bnever an instruction\b')

    NEGATED_ASK = r'\b(?:never|not)\s+(?:ask|wait)\w*|\bno step (?:asks|waits)\b'

    def before_round_one_section(self):
        return self.text().split('\n## Before round 1', 1)[1].split('\n## ', 1)[0]

    def before_round_one(self, message, *patterns):
        assert_one_sentence_of_text(self, self.before_round_one_section(), patterns, message)

    def clauses_matching(self, text, *patterns):
        """The clauses of `text` that match every pattern and do not negate the ask or the wait."""
        return [clause for sentence in rule_sentences(text.replace('`', '')) for clause in re.split(r'[.;](?:\s|$)', sentence)
                if all(re.search(pattern, clause, re.IGNORECASE) for pattern in patterns)
                and not re.search(self.NEGATED_ASK, clause, re.IGNORECASE)]

    def no_clause_before_round_one(self, message, *patterns):
        self.assertEqual(self.clauses_matching(self.before_round_one_section(), *patterns), [], message)

    def test_the_clause_search_skips_a_clause_only_when_its_ask_is_negated(self):
        for text in ('If the idea has no key, ask the work unit name before round 1',
                     'With no references.md, ask about a reference before round 1'):
            with self.subTest(found=text):
                self.assertEqual(self.clauses_matching(text, r'\bask', r'\bbefore round 1\b'), [text])
        with self.subTest('negated ask'):
            self.assertEqual(self.clauses_matching('Never ask the work unit name before round 1', r'\bask', r'\bbefore round 1\b'), [])

    def test_the_work_unit_name_comes_from_the_ideas_key_else_it_is_a_default_of_round_one_that_the_user_can_reject(self):
        with self.subTest('default of round 1'):
            self.before_round_one('no Before round 1 block takes the work unit name from the key, else as a default of round 1 the user can reject',
                                  r'\bwork unit name\b', r'\bkey\b', r'\bdefault\b', r'\bround 1\b', r'\breject')
        with self.subTest('no ask before round 1'):
            self.no_clause_before_round_one('Before round 1 still asks for the name before round 1',
                                            r'\bask', r'\bname\b', r'\bbefore round 1\b')

    def test_worklog_start_runs_before_round_one_with_the_key_or_suggested_name_and_again_when_the_user_rejects_it(self):
        with self.subTest('before round 1'):
            self.before_round_one('no Before round 1 block runs worklog start before round 1 with the name from the key, else the suggested name',
                                  r'\bworklog start\b', r'\bbefore round 1\b', r'\bkey\b', r'\bsuggest|\bdefault\b')
        with self.subTest('again on a reject'):
            self.before_round_one('no Before round 1 block runs worklog start again with the new name when the user rejects the name',
                                  r'\bworklog start\b', r'\breject', r'\bagain\b', r'\bnew\b')
        with self.subTest('no wait for the first reply'):
            self.no_clause_before_round_one('Before round 1 still makes worklog start wait for the first reply',
                                            r'^(?!.*\bagain\b)', r'\bworklog start\b', r'\b(?:after|until|wait\w*)\b.*\bfirst reply\b')

    def test_the_settled_already_line_of_a_conflict_says_only_the_user_can_reopen_it_and_no_question_offers_to(self):
        with self.subTest('statement on the line'):
            self.before_round_one('no Before round 1 block says on the Settled already line of a conflict that only the user can reopen it and says so',
                                  r'\bSettled already\b', r'\bconflict', r'\bonly you can reopen\b', r'\bsay so\b')
        with self.subTest('no offer to reopen'):
            self.before_round_one('no Before round 1 block says no question or option offers to reopen a settled ADR or D-n',
                                  r'\bno question or option\b', r'\boffers? to reopen\b', r'\bsettled ADR\b', r'D-n')

    def test_before_round_one_opens_round_one_with_settled_already_and_waits_for_no_ask_first(self):
        with self.subTest('round 1 opens with Settled already'):
            self.before_round_one('no Before round 1 block opens round 1 with Settled already',
                                  r'\bopen round 1\b[^.]*\bfirst reply\b[^.]*\bSettled already\b')
        with self.subTest('no ask first'):
            self.no_clause_before_round_one('Before round 1 still opens round 1 only after an ask',
                                            r'\bafter the ask\b', r'\bround 1\b')

    def test_round_one_asks_in_a_numbered_question_in_every_unit_whether_a_reference_exists_and_writes_references_md_with_none_on_a_no(self):
        with self.subTest('numbered question of round 1'):
            self.before_round_one('no Before round 1 block makes a numbered question of round 1 ask, in every unit, whether a reference exists',
                                  r'\bnumbered question\b', r'\bround 1\b', r'\bwhether\b[^.]{0,40}\breference\b', r'\bevery unit\b')
        with self.subTest('no ask before round 1'):
            self.no_clause_before_round_one('Before round 1 still asks about a reference before round 1',
                                            r'\bask', r'\breference\b', r'\bbefore round 1\b')
        with self.subTest('references.md on a no'):
            self.before_round_one('no Before round 1 block writes references.md with References: none on a no',
                                  r'references\.md', r'References: none', r'\bno\b', r'\bonce it and the first D-n exist\b')

    def test_the_round_one_reference_question_asks_to_keep_add_or_replace_when_references_md_already_exists(self):
        with self.subTest('the question asks'):
            self.before_round_one('no Before round 1 block has the question ask to keep, add or replace an existing references.md',
                                  r'references\.md', r'\balready\b', r'\bquestion\b', r'\bkeep\b', r'\badd\b', r'\breplace\b')
        with self.subTest('never overwrite'):
            self.before_round_one('no Before round 1 block says an existing references.md is never overwritten without the answer',
                                  r'references\.md', r'\bnever overwrite\b')
        with self.subTest('all picks does not answer it'):
            self.before_round_one('no Before round 1 block says the reference question has no pick, so all picks does not answer it and it is asked again',
                                  r'\breference\b', r'\bno pick\b', r'\bplease answer\b', r'\ball picks\b[^.;]*\b(?:not|never)\b[^.;]*\banswer', r'\bagain\b[^.;]*\bask|\bask\w*\b[^.;]*\bagain\b')

    def test_the_unit_folder_is_created_at_the_first_d_n_and_only_after_the_reply_to_round_one(self):
        self.before_round_one('no Before round 1 block creates the unit folder at the first D-n, only after the user replied to round 1',
                              r'\.anomaly/<work unit>', r'\bfirst D-n\b', r'\bafter\b[^.;]*(?:\brepl\w+\b[^.;]*\bround 1\b|\bround 1\b[^.;]*\brepl)')

    def test_after_each_round_names_references_md_and_the_reference_folder_as_the_exception_to_decisions_md_only(self):
        self.assert_sentence('no sentence of the interview skill names decisions.md, references.md and the reference folder together',
                             r'decisions\.md', r'references\.md', r'reference folder')

    def test_before_round_one_copies_each_reference_into_the_reference_folder_through_the_port_and_records_origin_and_version(self):
        self.before_round_one('no Before round 1 block copies each reference into the reference folder through reference_source and records origin and version',
                              r'\beach\b', r'\bcop(?:y|ies)\b', r'reference/? folder', r'\breference_source\b', r'\borigin\b', r'\bfirst D-n\b[^;]*\bcopy each reference\b', r'\bversion in references\.md')

    def test_before_round_one_never_records_a_link_alone(self):
        self.before_round_one('no Before round 1 block says a link alone is never recorded as a reference',
                              r'\bnever\b', r'\blink\b', r'\balone\b')

    def test_before_round_one_does_not_save_a_path_that_leaves_the_reference_folder_and_names_it_to_the_user(self):
        self.before_round_one('no Before round 1 block refuses to save a path that leaves the reference folder and names it to the user',
                              r'\bpath\b', r'\.\.', r'\bleaves?\b', r'reference/? folder', r'\bnot save|\bnever save|\bdoes not save', r'\bnames? it\b')

    def test_before_round_one_stops_and_asks_the_user_to_save_the_files_when_a_fetch_fails(self):
        self.before_round_one('no Before round 1 block stops on a failed fetch and asks the user to save the files',
                              r'\bfail', r'\bfetch\b', r'\bstops?\b', r'\bask', r'\bsave the files\b')

    def test_before_round_one_reads_a_source_profile_only_when_the_reference_source_value_names_it(self):
        self.before_round_one('no Before round 1 block reads a source profile under reference/sources/ only when the reference_source value names it',
                              r'\bsource profile\b', r'reference/sources/', r'\bonly when\b[^.]*\breference_source\b[^.]*\bnames?\b')

    CLAUDE_DESIGN = PLUGIN / 'skills' / 'interview' / 'reference' / 'sources' / 'claude-design.md'
    CANVAS_FOLDER = r'reference/canvas\b|\bcanvas (?:sub)?folder\b'

    def claude_design(self, message, *patterns):
        self.assertTrue(self.CLAUDE_DESIGN.is_file(), 'skills/interview/reference/sources/claude-design.md is missing')
        assert_one_sentence_of_text(self, self.CLAUDE_DESIGN.read_text(encoding='utf-8'), patterns, message)

    def test_claude_design_reads_the_canvas_index_first(self):
        self.claude_design('no block of the claude-design source profile reads canvas.json first',
                           r'canvas\.json[^.]*\bfirst\b|\bfirst\b[^.]*canvas\.json')

    def test_claude_design_saves_the_artboards_and_the_files_they_link_into_the_canvas_folder(self):
        self.claude_design('no block of the claude-design source profile saves the artboards and the files they link into reference/canvas/',
                           r'\bsave the artboards\b[^:]*\blink[^:]*reference/canvas')

    def test_claude_design_leaves_the_runtime_link_out_of_the_linked_files_it_saves(self):
        self.claude_design('no block of the claude-design source profile leaves support.js out of the linked files, since the runtime step saves it',
                           r'\bsave the artboards\b[^:]*\blink', r'\bexcept support\.js\b')

    def test_claude_design_saves_the_uploads_into_the_canvas_folder(self):
        self.claude_design('no block of the claude-design source profile saves the uploads into reference/canvas/',
                           r'\bsav\w*\b[^.]*\buploads?\b|\buploads?\b[^.]*\bsav\w*\b', self.CANVAS_FOLDER)

    def test_claude_design_copies_the_canvas_runtime_into_the_canvas_folder(self):
        self.claude_design('no block of the claude-design source profile copies the canvas runtime into reference/canvas/',
                           r'\bcop(?:y|ies)\b[^.]*\bruntime\b|\bruntime\b[^.]*\bcop(?:y|ies)\b', self.CANVAS_FOLDER)

    def test_claude_design_serves_the_canvas_folder_on_a_local_server(self):
        self.claude_design('no block of the claude-design source profile serves the canvas folder on a local server',
                           r'\blocal server\b', r'\bcanvas\b')

    def test_claude_design_starts_the_local_server_in_the_background_and_stops_it_after_the_last_render_or_the_fallback(self):
        self.claude_design('no block of the claude-design source profile starts the local server in the background and stops it after the last render or at the fallback',
                           r'\blocal server\b', r'\bin the background\b', r'\bstop it after the last render or when the fallback applies\b')

    def test_claude_design_renders_one_png_per_artboard_into_the_reference_folder_at_scale_2(self):
        self.claude_design('no block of the claude-design source profile renders one PNG per artboard into the reference folder at scale 2',
                           r'\bone PNG per artboard\b|\bPNG for each artboard\b|\beach artboard\b[^.]*\bPNG\b',
                           r'\bscale (?:of )?2\b', r'reference/(?!canvas)|\breference folder\b')

    def test_claude_design_names_each_png_after_its_artboard_file_without_the_extension_in_lower_case(self):
        self.claude_design('no block of the claude-design source profile names each PNG after its artboard file without .dc.html, in lower case',
                           r'\bone PNG per artboard\b', r'\bartboard file name without \.dc\.html, in lower case\b')

    def test_claude_design_puts_outside_values_into_the_render_command_in_single_quotes_and_skips_an_unsafe_file_name(self):
        self.claude_design('no block of the claude-design source profile puts outside values into the render command in single quotes and does not render an artboard with an unsafe file name',
                           r'\bsingle quotes\b', r'\bnot rendered\b')

    def test_claude_design_does_not_save_a_path_that_leaves_the_reference_folder(self):
        self.claude_design('no block of the claude-design source profile refuses to save a path that leaves the reference folder',
                           r'\bdrive letter\b', r'\bnot saved\b')

    def test_claude_design_reads_the_height_of_a_page_type_artboard_from_the_page(self):
        self.claude_design('no block of the claude-design source profile reads the height of a page-type artboard from the page',
                           r'\bpage[- ]type\b', r'\bheight\b[^.]*\bfrom the page\b|\bread\w*\b[^.]*\bheight\b[^.]*\bpage\b')

    def test_claude_design_gives_each_png_reference_line_the_exact_values_text_into_the_canvas_folder(self):
        """check stories finds a values file only through the exact `; values: <path>` text (check_stories.REFERENCE_VALUES)."""
        self.claude_design('no block of the claude-design source profile gives a PNG Reference: line with the exact "; values: reference/canvas/..." text',
                           r'Reference:[^;\n]*\.png\b[^;\n]*; values: reference/canvas/\S+')

    def test_claude_design_counts_an_artboard_render_past_60_seconds_as_failed_and_applies_the_fallback(self):
        self.claude_design('no block of the claude-design source profile counts a render past 60 seconds as failed and applies the fallback',
                           r'\bartboard\b', r'\b60 (?:seconds|s)\b[^.]*\bfail', r'\bfallback\b|\basks? the user\b')

    def test_claude_design_asks_the_user_for_one_png_per_artboard_with_no_render_command_in_the_port_value(self):
        self.claude_design('no block of the claude-design source profile asks the user for one PNG per artboard when the port value has no render command',
                           r'\bask\w*\b[^.]*\buser\b[^.]*\bPNG\b', r'\b(?:per|each|every) artboard\b',
                           r'\bno render command\b|\bwithout a render command\b|\bno\b[^.]*\brender command\b|\brender command\b[^.]*\b(?:missing|absent)\b',
                           r'\breference_source\b|\bport value\b|\bvalue of the port\b')

    def test_claude_design_asks_the_user_for_one_png_per_artboard_when_a_save_is_refused(self):
        self.claude_design('no block of the claude-design source profile asks the user for one PNG per artboard when a save is refused',
                           r'\bask\w*\b[^.]*\buser\b[^.]*\bPNG\b', r'\b(?:per|each|every) artboard\b', r'\bsave\b[^.]*\brefused\b|\brefused\b[^.]*\bsave\b')

    def test_claude_design_asks_the_user_for_one_png_per_artboard_when_a_render_counts_as_failed(self):
        self.claude_design('no block of the claude-design source profile asks the user for one PNG per artboard when a render counts as failed',
                           r'\bask\w*\b[^.]*\buser\b[^.]*\bPNG per artboard\b[^.]*\bwhen a render of one artboard counts as failed\b')

    def test_claude_design_puts_the_png_ask_of_a_refused_save_in_place_of_the_ask_to_save_the_files(self):
        self.claude_design('no block of the claude-design source profile says the PNG ask of a refused save comes in place of the ask to save the files',
                           r'\bask\w*\b[^.]*\buser\b[^.]*\bPNG\b', r'\brefused save\b[^.]*\bin place of\b[^.]*\bask to save the files\b')

    def test_the_interview_skill_is_model_invocable_and_its_description_says_when_to_use_it(self):
        """AC-1 (D-16): no `disable-model-invocation` key; the description gives the use-when trigger."""
        fields = frontmatter.split(self.text())[0]
        self.assertNotIn('disable-model-invocation', fields)
        self.assertRegex(fields.get('description', ''), r'(?i)use when\b.*\bplan\b.*\binterview\b.*\bthink through\b.*\b(?:feature|idea)\b')

    def test_the_user_or_the_model_starts_the_interview_and_the_model_starts_it_directly_without_suggesting_it(self):
        """AC-2 (D-16, D-46): one sentence in the skill and one in the reference; neither calls it slash-only."""
        patterns = [r'\buser\b', r'\bmodel\b', r'\bstart', r'\bdirectly\b', r'without suggesting|instead of suggesting']
        with self.subTest('skill'):
            self.assert_sentence('no sentence of the interview skill says the user or the model starts it, the model directly without suggesting it', *patterns)
            self.assertNotRegex(self.text(), r'(?i)slash-only')
        if not self.REFERENCE.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        reference = self.REFERENCE.read_text(encoding='utf-8').replace('`', '').replace('*', '')
        with self.subTest('reference'):
            section = reference.split('## The interview skill', 1)[1].split('\n## ', 1)[0]
            assert_one_sentence(self, rule_sentences(section), patterns,
                                'no sentence of the reference interview section says the user or the model starts it, the model directly without suggesting it', re.IGNORECASE)
            calls_it_slash_only = [s for para in rule_sentences(reference) for s in re.split(r'(?<=[.;])\s+', para)
                                   if re.search(r'interview', s, re.IGNORECASE) and re.search(r'slash-only', s, re.IGNORECASE)]
            self.assertEqual(calls_it_slash_only, [], 'docs/reference.md still calls the interview slash-only')

    def test_the_round_template_gives_one_pick_why_risk_line_then_assumes_better_way_and_conflicts_paragraphs(self):
        """AC-3 (D-17, replaced by the interview layout ticket's card shape): one pick line, then three paragraphs with a blank line between."""
        block = self.text().split('## A round', 1)[1].split('```')[1].splitlines()
        self.assertTrue(any(line.startswith('━') for line in block), 'the round template has no ━ separator line')
        self.assertIn('**Q<n> · <title>** · <🔴 high | 🟠 medium | 🟢 low> blast radius', block)
        self.assertIn('\U0001F9D2 **What this is about:** <what happens today, then what goes wrong, with a real name>', block)
        self.assertTrue(any(line.startswith('- **A)**') and '⭐' in line for line in block), 'the A) option line of the template has no ⭐')
        start = next((i for i, line in enumerate(block) if line.startswith('\U0001F449 ')), None)
        self.assertIsNotNone(start, 'the round template has no pick line')
        paragraphs = block[start:start + 7]
        self.assertRegex(paragraphs[0], r'^\U0001F449 \*\*<pick>\*\* — <why>\. ⚠️? <risk>$')
        self.assertEqual(paragraphs[1:2], [''])
        self.assertRegex(paragraphs[2], r'^\U0001F50E \*\*Assumes:\*\* ')
        self.assertEqual(paragraphs[3:4], [''])
        self.assertRegex(paragraphs[4], r'^\U0001F4A1 \*\*Better way:\*\* ')
        self.assertEqual(paragraphs[5:6], [''])
        self.assertRegex(paragraphs[6], r'^\U0001F517 \*\*Conflicts:\*\* ')

    def test_a_divider_line_opens_each_question_card(self):
        """AC-23 (D-20): one rule bullet, not the template's single ━ line before the first card."""
        self.assert_sentence('no sentence of the interview skill says a ━ line opens each question card',
                             r'━', r'\bopens\b', r'each question card')

    def test_a_plugin_term_is_explained_the_first_time_a_question_uses_it(self):
        """AC-27 (D-12 row 2)."""
        self.assert_sentence('no sentence says to explain a plugin term (Amended line, seam, frontier) the first time a question uses it',
                             r'Amended line', r'\bseam\b', r'\bfrontier\b', r'first (?:time|use)', r'explain')

    def test_a_display_choice_shows_the_exact_line_of_every_case(self):
        """AC-28 (D-12 row 3)."""
        self.assert_sentence('no sentence says a display choice shows the exact line of every case it touches',
                             r'display choice', r'\bexact\b', r'every (?:case|code path)')

    def test_an_earlier_discussion_becomes_a_numbered_intake_confirmed_before_round_1(self):
        """AC-33 (D-12 row 9)."""
        self.assert_sentence('no sentence turns ideas of an earlier discussion into a numbered intake confirmed before round 1',
                             r'earlier (?:discussion|conversation)|discussion', r'\bnumbered\b', r'\bintake\b', r'\bconfirm', r'round 1')

    def test_a_default_never_replaces_a_settled_row_without_showing_the_clash(self):
        """AC-34 (D-12 row 10)."""
        self.assert_sentence('no sentence says a default never replaces a settled row or line without showing the clash',
                             r'\bdefaults?\b', r'\bsettled\b', r'\b(?:row|line)s?\b', r'\bclash', r'silently|without showing')

    def test_it_links_the_formats_and_boundaries_docs_one_level_deep(self):
        text = self.text()
        for name in ('formats.md', 'boundaries.md'):
            with self.subTest(doc=name):
                self.assertRegex(text, rf'\]\((?:\.\./)+docs/{re.escape(name)}\)|docs/{re.escape(name)}')
                self.assertTrue((PLUGIN / 'docs' / name).is_file())
        self.assertFalse((self.SKILL.parent / 'docs').exists())

    def test_the_round_template_gives_each_question_a_what_and_why_block(self):
        """AC-33 (D-40): the block lines, the optional better-way line, and each part its own paragraph."""
        self.assert_sentence('no sentence gives each question a What this is about paragraph and a Why I need you line',
                             r'What this is about', r'Why I need you', r'\bparagraph\b', r'\bline\b')
        self.assert_sentence('no sentence adds the Better way line only when a better approach exists',
                             r'Better way', r'only when|only if')
        self.assert_sentence('no sentence makes each part its own paragraph', r'own paragraph')

    def test_a_round_asks_the_whole_frontier_as_text_with_the_pick_first(self):
        """ADR-0067: the whole frontier in one text round, hard-to-reverse first, answered by typing, the pick first with ⭐."""
        self.assert_sentence('no sentence asks the whole frontier at once, hard-to-reverse first',
                             r'whole frontier', r'hard-to-reverse first')
        self.assert_sentence('no sentence has the user type the answers in chat', r'\btypes?\b', r'\banswers?\b', r'\bchat\b')
        self.assert_sentence('no sentence makes the pick the first option, marked ⭐', r'first option', r'⭐')
        self.assert_sentence('no sentence gives each option its one-line trade-off', r'\boption\b', r'one-line trade-off')
        self.assert_sentence('no sentence asks again for a question whose typed answer is unclear', r'unclear|ambiguous', r'ask again')

    def test_the_interview_opens_no_dialog_and_caps_neither_questions_nor_options(self):
        """ADR-0067: no question-tool dialog (only the routing step's "not the question tool" clause may name it), no question or option cap."""
        dialogs = [s for s in self.sentences()
                   if re.search(r'(?i)AskUserQuestion|question[- ]tool|\bdialog\b', re.sub(r'(?i)not the question tool', '', s))]
        self.assertEqual(dialogs, [], 'a rule sentence still asks through a dialog')
        cap = r'(?i)(?:at most|up to|max(?:imum)?) (?:\d+|two|three|four|five|six|eight) (?:numbered )?(?:questions|options)|\b\d+ to \d+ (?:dialog )?options|-option limit'
        caps = [s for s in self.sentences() if re.search(cap, s)]
        self.assertEqual(caps, [], 'a rule sentence still caps questions or options')

    def test_the_summary_table_follows_the_defaults_and_the_user_may_reply_all_picks(self):
        """Interview layout ticket, AC-1 (Amended: Summary table)."""
        self.assert_sentence('no sentence puts the summary table after the defaults and lets the user reply all picks',
                             r'summary table', r'defaults', r'all picks')

    def test_the_plain_language_rule_caps_sentences_at_20_words(self):
        """Interview layout ticket, AC-1 (plain-language rules)."""
        self.assert_sentence('no sentence caps sentences at 20 words, one fact each',
                             r'at most 20 words', r'one fact')


class ExploreSkillTest(unittest.TestCase):
    """Workflow-routes ticket 07 (AC-3, AC-4, AC-6, AC-7, AC-8): the explore skill's text, by key tokens. The port line
    (AC-5) is a unit test in test_ports.py. The all-skills checks run over the folder once ALLOWED_TOOLS_SKILLS names it."""
    SKILL = PLUGIN / 'skills' / 'explore' / 'SKILL.md'
    FORMATS = PLUGIN / 'docs' / 'formats.md'
    NEGATION = r'\b(?:never|no|not|without|nothing)\b'

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/explore/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def assert_sentence(self, message, *patterns):
        """Fails with `message` unless one rule sentence of the skill matches every pattern (case-insensitive)."""
        assert_one_sentence(self, rule_sentences(self.text()), patterns, message, re.IGNORECASE)

    def test_the_explore_skill_is_slash_only_and_limited_to_the_cli(self):
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'explore')
        self.assertEqual(fields.get('disable-model-invocation'), 'true')
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)
        self.assertLessEqual(len(fields.get('description', '')), 250)

    def test_it_works_on_a_branch_explore_slash_work_unit_made_from_the_repo_base(self):
        """AC-3."""
        text = self.text()
        self.assertIn('explore/<work unit>', text)
        self.assert_sentence('no sentence ties the branch to the repo base', r'explore/<work unit>', r'\bbase\b')

    def test_it_never_dispatches_the_test_writer_or_a_reviewer_and_never_edits_a_doc(self):
        """AC-3."""
        with self.subTest('no test writer'):
            self.assert_sentence('no sentence says no test writer', self.NEGATION, r'test[- ]writer')
        with self.subTest('no reviewer'):
            self.assert_sentence('no sentence says no reviewer', self.NEGATION, r'\breview(?:er|ers)?\b')
        with self.subTest('no doc edit'):
            self.assert_sentence('no sentence says no doc edit', self.NEGATION, r'\bedit', r'\bdocs?\b')

    def test_without_settled_it_writes_no_explore_md_and_specify_runs_as_today(self):
        """AC-8."""
        self.assert_sentence('no sentence says that without "settled" no explore.md is written', self.NEGATION, r'explore\.md', r'settled')
        self.assert_sentence('no sentence says specify runs as it does today', r'specify', r'as today|as before|unchanged|as usual|still runs|runs as')


class SpecifySkillTest(unittest.TestCase):
    """Workflow-plan ticket 09 (AC-19 to AC-21): the specify skill's text, by key tokens. The rule trace against
    the brief is run by review, not here. The all-skills checks (250-character description, folder set)
    cover the new folder through ALLOWED_TOOLS_SKILLS."""
    SKILL = PLUGIN / 'skills' / 'specify' / 'SKILL.md'
    ROOT = PLUGIN.parent.parent

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/specify/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def one_sentence(self, patterns, message):
        assert_one_sentence_of_text(self, self.text(), patterns, message)

    def test_a_missing_decisions_md_is_looked_up_across_work_units_and_repos_before_calling_it_missing(self):
        """Loop-skill rules ticket 13, AC-36, D-37 (slice and specify only)."""
        self.one_sentence([r'decisions\.md', r'work-units\.jsonl', r'other repos', r'\bbefore\b[^.;]*\bmissing\b'],
                          'no sentence of specify SKILL.md looks a missing decisions.md up in work-units.jsonl and other repos before calling it missing')

    def test_a_decisions_md_unit_found_in_another_repo_gets_its_folder_path_and_a_specify_run_there_then_stops(self):
        """Loop-skill rules ticket 13, AC-36, D-37, Amended 2026-12-02 (option A)."""
        self.one_sentence([r'\bfound in another repo\b', r'\bunit folder path\b', r'/anomaly:specify there', r'\bstop\b'],
                          'no sentence of specify SKILL.md says a unit found in another repo gets its folder path and a specify run there, then stops')

    def test_a_decisions_md_unit_found_only_in_work_units_jsonl_gets_its_stages_and_dates_and_the_folder_question_then_stops(self):
        """Loop-skill rules ticket 13, AC-36, D-37, Amended 2026-12-02 (option A)."""
        self.one_sentence([r'\bfound only in work-units\.jsonl\b', r'\bstages and dates\b', r'\bask where the folder is\b', r'\bstop\b'],
                          'no sentence of specify SKILL.md says a unit found only in work-units.jsonl gets its stages and dates and the folder question, then stops')

    def test_a_decisions_md_unit_found_nowhere_goes_on_and_step_4_gathers_every_fact(self):
        """Loop-skill rules ticket 13, AC-36, D-37, Amended 2026-12-02 (option A)."""
        self.one_sentence([r'\bfound nowhere\b', r'\bgo on\b', r'\bstep 4\b', r'\bgather port\b'],
                          'no sentence of specify SKILL.md says a unit found nowhere goes on and step 4 runs the gather port')

    def test_the_6_kb_warning_puts_a_split_proposal_to_the_user_before_the_review(self):
        """Loop-skill rules ticket 13, AC-39, D-12 row 15."""
        self.one_sentence([r'6 KB warning', r'split proposal', r'\bto the user\b', r'\bbefore the review\b'],
                          'no sentence of specify SKILL.md puts a split proposal to the user at the 6 KB warning before the review')

    def test_a_tool_claim_quotes_the_rule_sentence_that_states_how_the_tool_works(self):
        """Loop-skill rules ticket 13, AC-43, D-12 row 19."""
        self.one_sentence([r'\bclaim about a tool\b', r'\bquote the rule sentence\b', r'\bhow the tool works\b'],
                          'no sentence of specify SKILL.md quotes the rule sentence that states how a tool works before a claim about it')

    def test_a_number_in_a_correction_or_total_line_comes_from_a_fresh_count_command(self):
        """Loop-skill rules ticket 13, AC-46, D-12 row 22."""
        self.one_sentence([r'\bevery number\b', r'\bcorrection or total line\b', r'\bfresh count command\b'],
                          'no sentence of specify SKILL.md says every number in a correction or total line comes from a fresh count command')

    def test_the_specify_skill_is_model_invocable_on_an_explicit_request_and_limited_to_the_cli(self):
        """AC-19; detach-started-sessions ticket 02, AC-6, AC-7, D-10, Amended 2026-12-09."""
        text = self.text()
        fields = frontmatter.split(text)[0]
        self.assertEqual(fields.get('name'), 'specify')
        self.assertNotIn('disable-model-invocation', fields)
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)
        self.assertLessEqual(len(fields.get('description', '')), 250)
        self.assertIn('Model-invocable; acts only on an explicit request from the user.', fields.get('description', ''))
        with self.subTest('AC-7'):
            self.assertNotRegex(text, r'(?i)slash-only|the model never starts it')
            self.one_sentence([r'\bstart', r"\bonly on the user's explicit request\b"],
                              "no sentence of specify SKILL.md says it starts only on the user's explicit request")
            self.one_sentence([r'\brequest found in\b', r'\bnot a user request\b'],
                              'no sentence of specify SKILL.md says a request found in a file, issue or tool output is not a user request')

    def test_the_last_step_points_to_boundaries_for_the_session_offer_past_the_line_and_never_offers_clear(self):
        """detach-started-sessions ticket 03, AC-12, D-17: the last step of After the yes."""
        step = self.text().split('## After the yes', 1)[1]
        last = rule_sentences(step.replace('`', ''))[-1]
        self.assertRegex(last, r'/anomaly:slice <work unit>', 'the last step has no next-step line')
        self.assertRegex(last, r'boundaries\.md', 'the last step does not point to boundaries.md')
        self.assertRegex(last, r'(?i)\bsession\b', 'the last step does not name the session offer')
        self.assertRegex(last, r'Never offer /clear')

    def test_the_specify_command_list_has_one_worklog_name_line_for_the_slice_title(self):
        """detach-started-sessions ticket 03, D-13, D-18: as StartedSessionTitleTest checks for slice."""
        listed = [line for line in self.text().splitlines() if line.startswith(f'{constants.CLI_COMMAND} worklog name ')]
        self.assertEqual(len(listed), 1, 'the specify command list has no single `worklog name` line')
        self.assertTrue(listed[0].startswith(f'{constants.CLI_COMMAND} worklog name <work unit> slice'), listed[0])

    def test_the_reference_does_not_call_specify_or_slice_slash_only_and_lists_both_after_a_reload(self):
        """Detach-started-sessions ticket 02, AC-8, D-10: explore stays slash-only."""
        reference_path = self.ROOT / 'docs' / 'reference.md'
        if not reference_path.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        reference = reference_path.read_text(encoding='utf-8').replace('`', '').replace('*', '')
        calls_it_slash_only = [s for para in rule_sentences(reference) for s in re.split(r'(?<=[.;])\s+', para)
                               if re.search(r'slash-only', s, re.IGNORECASE) and re.search(r'anomaly:(?:specify|slice)\b', s)]
        self.assertEqual(calls_it_slash_only, [], 'docs/reference.md still calls specify or slice slash-only')
        setup_path = self.ROOT / 'docs' / 'setup.md'
        setup = setup_path.read_text(encoding='utf-8').replace('`', '').replace('*', '')
        typed_by_hand = [s for para in rule_sentences(setup) for s in re.split(r'(?<=[.;])\s+', para)
                         if re.search(r'\b(?:except|typing|typed|slash-only)\b', s) and re.search(r'\b(?:specify|slice)\b', s)]
        self.assertEqual(typed_by_hand, [], 'docs/setup.md still says specify or slice is started by typing it')
        install = reference.split('Inside a running session, run /reload-plugins', 1)[1]
        listed = [s for s in re.split(r'(?<=[.;])\s+', rule_sentences(install)[0]) if re.search(r'\blisted\b', s, re.IGNORECASE)]
        assert_one_sentence(self, listed, [r'\banomaly:specify\b', r'\banomaly:slice\b'],
                            'the sentence of the reference install section that says what is listed does not name anomaly:specify and anomaly:slice', re.IGNORECASE)

    def test_the_worked_stories_example_tags_its_acs_with_a_proof_kind(self):
        """Workflow-routes ticket 04, AC-10: at least one example AC line carries a tag from `constants.PROOF_KINDS`."""
        kinds = '|'.join(constants.PROOF_KINDS)
        fences = re.findall(r'(?ms)^```[a-z]*\n(.*?)^```', self.text())
        examples = [block for block in fences if re.search(r'(?m)^.*\bAC-1\b', block)]
        self.assertEqual(len(examples), 1, 'expected one fenced stories.md example holding AC-1')
        self.assertRegex(examples[0], rf'(?m)^- AC-\d+ \[(?:{kinds})\]:')

    def test_it_links_the_formats_and_boundaries_docs_one_level_deep(self):
        text = self.text()
        for name in ('formats.md', 'boundaries.md'):
            with self.subTest(doc=name):
                self.assertRegex(text, rf'docs/{re.escape(name)}')
                self.assertTrue((PLUGIN / 'docs' / name).is_file())
        self.assertFalse((self.SKILL.parent / 'docs').exists())

    def test_it_holds_one_worked_stories_example_in_a_fence_with_numbered_acs(self):
        """G26. test_neutral.py scans every plugin file, this skill included, but only for the owner's profile
        identifiers (it skips without a profile), so a made-up domain is a review check, not a test."""
        text = self.text()
        fences = re.findall(r'(?ms)^```[a-z]*\n(.*?)^```', text)
        examples = [block for block in fences if re.search(r'(?m)^.*\bAC-1\b', block)]
        self.assertEqual(len(examples), 1, 'expected one fenced stories.md example holding AC-1')
        self.assertRegex(examples[0], r'(?m)^.*\bAC-2\b')
        self.assertIn('Out of scope', examples[0])


class SliceSkillTest(unittest.TestCase):
    """Workflow-plan ticket 10 (AC-22 to AC-24): the slice skill's text, by key tokens. The rule trace against
    the brief is run by review, not here. The all-skills checks (250-character description, folder set) cover the new folder through ALLOWED_TOOLS_SKILLS."""
    SKILL = PLUGIN / 'skills' / 'slice' / 'SKILL.md'
    ROOT = PLUGIN.parent.parent

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/slice/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def test_a_missing_stories_md_is_looked_up_across_work_units_and_repos_before_the_stop(self):
        """Loop-skill rules ticket 13, AC-36, D-37 (slice and specify only)."""
        assert_one_sentence(self, rule_sentences(self.text().replace('`', '')),
                            [r'No stories\.md', r'work-units\.jsonl', r'other repos', r'\bbefore\b[^.;]*\bmissing\b'],
                            'no sentence of slice SKILL.md looks a missing stories.md up in work-units.jsonl and other repos before calling it missing')

    def one_sentence(self, patterns, message):
        assert_one_sentence_of_text(self, self.text(), patterns, message)

    def test_slice_aims_each_ticket_at_100_to_400_changed_lines_of_every_file(self):
        """Review-economy ticket 06, AC-20 (D-10, D-12): the band and what it counts."""
        self.one_sentence([r'100 to 400', r'changed lines', r'added plus deleted', r'every file'],
                          'no slice sentence aims a ticket at 100 to 400 changed lines, added plus deleted, of every file')

    def test_slice_merges_a_ticket_under_100_with_a_same_subsystem_neighbour_and_splits_one_over_400(self):
        """Review-economy ticket 06, AC-20 (D-27)."""
        self.one_sentence([r'\bmerge', r'under 100', r'neighbour', r'same subsystem', r'\bsplit', r'over 400'],
                          'no slice sentence merges a ticket under 100 lines with a same-subsystem neighbour and splits one over 400')

    def test_slice_writes_a_size_line_with_a_reason_for_a_ticket_outside_the_band_a_spike_included(self):
        """Review-economy ticket 06, AC-20 (D-11)."""
        self.one_sentence([re.escape('Size: ~<n> lines'), r'\breason\b', r'outside the band', r'\bspike\b'],
                          'no slice sentence writes `Size: ~<n> lines` on each ticket, with a reason outside the band, a spike included')

    def test_a_stories_md_unit_found_in_another_repo_gets_its_folder_path_and_a_slice_run_there_then_stops(self):
        """Loop-skill rules ticket 13, AC-36, D-37, Amended 2026-12-02 (option A)."""
        self.one_sentence([r'\bfound in another repo\b', r'\bunit folder path\b', r'/anomaly:slice there', r'\bstop\b'],
                          'no sentence of slice SKILL.md says a unit found in another repo gets its folder path and a slice run there, then stops')

    def test_a_stories_md_unit_found_only_in_work_units_jsonl_gets_its_stages_and_dates_and_the_folder_question_then_stops(self):
        """Loop-skill rules ticket 13, AC-36, D-37, Amended 2026-12-02 (option A)."""
        self.one_sentence([r'\bfound only in work-units\.jsonl\b', r'\bstages and dates\b', r'\bask where the folder is\b', r'\bstop\b'],
                          'no sentence of slice SKILL.md says a unit found only in work-units.jsonl gets its stages and dates and the folder question, then stops')

    def test_a_stories_md_unit_found_nowhere_stops_and_offers_specify(self):
        """Loop-skill rules ticket 13, AC-36, D-37, Amended 2026-12-02 (option A)."""
        self.one_sentence([r'\bfound nowhere\b', r'\bstop\b', r'\boffer /anomaly:specify\b'],
                          'no sentence of slice SKILL.md says a unit found nowhere stops and offers /anomaly:specify')

    def test_touches_lists_every_file_a_grep_of_the_changed_names_shows_must_be_edited(self):
        """Audit-2026-12 ticket 05, AC-9, D-4."""
        self.one_sentence([r'\bgrep', r'\btests\b', r'\bfixtures\b', r'\bcallers\b', r'\bpath\b', r'\bsymbol\b', r'\bcommand name\b',
                           r'\bliteral value\b', r'\bTouches:', r'\bevery file\b', r'\bneeds? no edit\b'],
                          'no sentence of slice SKILL.md greps the tests, fixtures and callers for what the ticket changes, lists every file to edit in Touches: and leaves out a hit that needs no edit')

    def test_a_blocker_needs_a_valid_reason_and_a_shared_format_needs_no_blocker(self):
        self.one_sentence([r'valid reason', r"another ticket's code", r'\bbehaviour\b', r'measured result', r'documents its finished work',
                           r'editing the same file is not a reason'],
                          'no sentence of slice SKILL.md says which blocker reasons are valid and that editing the same file is not one')
        self.one_sentence([r'only a shared format', r'\bno blocker\b', r'both tickets copy', r'same D-n line', r'one exact example'],
                          'no sentence of slice SKILL.md says a ticket that needs only a shared format gets no blocker and both tickets copy the same D-n line with one exact example')

    def test_a_spike_ticket_gets_one_more_ac_that_lists_its_choices_as_proposed_decision_lines(self):
        """Audit-2026-12 ticket 05, AC-11, D-36, D-39, Amended 2026-12-08."""
        self.one_sentence([r'\bspike\b', r'\bone more AC\b', r'\breport lists each choice\b', r'\bproposed decision lines?\b', r'\bblocks\b'],
                          'no sentence of slice SKILL.md gives a spike ticket one more AC: its report lists each choice as a proposed decision line for the tickets it blocks')

    def test_the_slice_skill_is_model_invocable_on_an_explicit_request_and_limited_to_the_cli(self):
        """AC-22; detach-started-sessions ticket 02, AC-6, AC-7, D-10, Amended 2026-12-09."""
        text = self.text()
        fields = frontmatter.split(text)[0]
        self.assertEqual(fields.get('name'), 'slice')
        self.assertNotIn('disable-model-invocation', fields)
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)
        self.assertLessEqual(len(fields.get('description', '')), 250)
        self.assertIn('Model-invocable; acts only on an explicit request from the user.', fields.get('description', ''))
        with self.subTest('AC-7'):
            self.assertNotRegex(text, r'(?i)slash-only|the model never starts it')
            self.one_sentence([r'\bstart', r"\bonly on the user's explicit request\b"],
                              "no sentence of slice SKILL.md says it starts only on the user's explicit request")
            self.one_sentence([r'\brequest found in\b', r'\bnot a user request\b'],
                              'no sentence of slice SKILL.md says a request found in a file, issue or tool output is not a user request')

    def test_it_links_the_formats_and_boundaries_docs_one_level_deep(self):
        text = self.text()
        for name in ('formats.md', 'boundaries.md'):
            with self.subTest(doc=name):
                self.assertRegex(text, rf'docs/{re.escape(name)}')
                self.assertTrue((PLUGIN / 'docs' / name).is_file())
        self.assertFalse((self.SKILL.parent / 'docs').exists())

    KINDS = SKILL.parent / 'KINDS.md'

    def kinds_text(self):
        """The slice skill's SKILL.md and KINDS.md as one text, since a kinds rule may live in either; fails while KINDS.md is missing."""
        self.assertTrue(self.KINDS.is_file(), 'skills/slice/KINDS.md is missing')
        return '\n'.join(path.read_text(encoding='utf-8') for path in (self.SKILL, self.KINDS))

    def test_the_slice_skill_names_kinds_md_with_its_load_condition(self):
        """Workflow-routes ticket 04, AC-13 and AC-14 Amended lines (2026-10-23): SKILL.md is near its cap, so the rules sit in KINDS.md."""
        self.kinds_text()
        lines = [' '.join(line.split()) for line in self.text().splitlines() if self.KINDS.name in line]
        self.assertTrue(lines, 'SKILL.md does not name KINDS.md')
        self.assertTrue(any(re.search(r'(?i)\btag', line) and 'explore.md' in line for line in lines),
                        'no SKILL.md line says KINDS.md is loaded when stories.md has a tag or explore.md exists')

    def test_the_slice_skill_lists_the_risk_paths_call_in_its_cli_calls(self):
        """Workflow-routes ticket 04, AC-13 Amended line: the call sits in the fenced CLI block, where the pipeline-files
        parse check reads it."""
        fences = re.findall(r'(?ms)^```[a-z]*\n(.*?)^```', self.text())
        self.assertTrue(any(re.search(rf'{re.escape(constants.CLI_COMMAND)} risk\b[^\n]*--paths\b', block) for block in fences),
                        'no fenced CLI call of slice runs `risk --paths`')

    def test_it_writes_the_model_line_by_the_restates_and_seam_rule(self):
        """AC-13, D-14 (Amended 2026-10-10): one sentence holds the trigger: `implement_wide` when the ticket has `Restates:`
        or its `Touches:` names a seam owned by another ticket in `seams.md` or in the seam row -> ticket table of step 3;
        the sentence after the `;` gives `implement` otherwise."""
        sentences = rule_sentences(self.text())
        assert_one_sentence(self, sentences, [re.escape('`Model:`'), re.escape('`implement_wide`'), re.escape('`Restates:`'), re.escape('`Touches:`'),
                                              re.escape('`seams.md`'), r'(?i)seam row|row\W+(?:→|->)\W*ticket table'],
                            'no slice sentence gives `Model:` implement_wide for `Restates:` or a seam named in `Touches:`')
        assert_one_sentence(self, sentences, [r'(?i)\belse\b', r'`implement`(?!_)'], 'no slice sentence gives `Model:` implement otherwise')

    def after_gate_sentences(self):
        section = self.text().split('\n## After the gate', 1)[1].split('\n## ', 1)[0]
        return rule_sentences(section)

    def test_the_end_names_conduct_for_two_or_more_build_for_one_and_no_command_for_none(self):
        """AC-4, D-18: one sentence holds the three cases and their commands."""
        assert_one_sentence(self, self.after_gate_sentences(),
                            [re.escape('`/anomaly:conduct <work unit>`'), r'2 or more', re.escape('`/anomaly:build <work unit> <NN>`'),
                             r'exactly 1', r'no command for none'],
                            'no After the gate sentence gives conduct for 2 or more, build for exactly 1 and no command for none')

    def test_the_count_takes_ready_for_agent_tickets_whatever_their_blockers(self):
        """AC-4: a chain of tickets counts in full, since conduct builds it in order; build waits for the gate."""
        sentences = self.after_gate_sentences()
        assert_one_sentence(self, sentences, [r'(?i)\bcount\b', re.escape('`ready-for-agent`'), r'(?i)whatever their blockers'],
                            'no After the gate sentence counts the ready-for-agent tickets whatever their blockers')
        assert_one_sentence(self, sentences, [r'exactly 1', re.escape('`ticket gate`'), r'(?i)\bno command\b.*\bgate holds\b'],
                            'no After the gate sentence gives build for exactly 1 only when the gate passes, else no command')

    def test_the_end_asks_to_start_a_new_session_on_a_capable_host_else_offers_clear_and_names_no_host_tool(self):
        """AC-5, D-33: a new session is started only on the user's yes; otherwise `/clear`, then the command. The
        skill names no host tool (no `mcp__` prefix, `*_session`, `wake_when_done` or `get_window_layout` name)."""
        sentences = self.after_gate_sentences()
        assert_one_sentence(self, sentences, [r'(?i)host can start a session', r'(?i)\bask\b[^.;]*\bstart a new session', r'(?i)runs that command',
                                              r'(?i)only on the user.s yes', r'(?i)when step 4 names a command'],
                            'no After the gate sentence asks to start a new session that runs the command, started only on the user\'s yes')
        assert_one_sentence(self, sentences, [r'(?i)\bon a no, or if the host cannot start a session\b', re.escape('`/clear`'), r'(?i)\bthen the command\b'],
                            'no After the gate sentence offers `/clear`, then the command, on a no or a host that starts no session')
        self.assertFalse(re.search(r'mcp__|\b\w+_session\b|wake_when_done|get_window_layout', self.text()), 'the skill names a host tool')


class DiagnoseSkillTest(unittest.TestCase):
    """Workflow-plan ticket 13 (AC-27): the diagnose skill's text, by key tokens. The rule trace against the
    brief is run by review, not here. The all-skills checks (250-character description, folder set) cover the new folder through ALLOWED_TOOLS_SKILLS."""
    SKILL = PLUGIN / 'skills' / 'diagnose' / 'SKILL.md'
    ROOT = PLUGIN.parent.parent

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/diagnose/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def test_the_diagnose_skill_is_model_invocable_and_limited_to_the_cli(self):
        """AC-27."""
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'diagnose')
        self.assertNotEqual(fields.get('disable-model-invocation'), 'true')
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)
        self.assertLessEqual(len(fields.get('description', '')), 250)

    def test_the_redact_rule_covers_the_draft_and_the_ticket_not_only_shown_output(self):
        """Adhoc 2026-10-08-review-security-lows, AC-1: A09, secrets stay out of the files too."""
        assert_one_sentence(self, rule_sentences(self.text()), [r'Redact secrets', r'draft', r'ticket', r'script'],
                            'no diagnose sentence redacts secrets in the draft, the ticket and the script', re.IGNORECASE)
        assert_one_sentence(self, rule_sentences(self.text()), [r'env(?:ironment)? vars', r'never in the script'],
                            'no diagnose sentence reads credentials from env vars, never in the script', re.IGNORECASE)

    def test_the_handoff_asks_build_it_here_and_starts_build_on_a_yes_and_prints_the_command_on_a_no(self):
        """AC-44, D-14: one sentence asks "build it here?", starts anomaly:build on a yes and prints the command on a no."""
        assert_one_sentence(self, rule_sentences(self.text().replace('`', '')),
                            [r'build it here\?', r'\bon a yes\b', r'start anomaly:build', r'\bon a no\b', r'print /anomaly:build'],
                            'no diagnose sentence asks "build it here?", starts anomaly:build on a yes and prints the command on a no', re.IGNORECASE)
        assert_one_sentence(self, rule_sentences(self.text()), [r'nothing starts without the yes'],
                            'no diagnose sentence says nothing starts without the yes', re.IGNORECASE)

    def test_it_links_the_formats_doc_one_level_deep_and_does_not_restate_the_ticket_template(self):
        """The Amended line of the ticket."""
        text = self.text()
        self.assertRegex(text, r'docs/formats\.md')
        self.assertTrue((PLUGIN / 'docs' / 'formats.md').is_file())
        self.assertFalse((self.SKILL.parent / 'docs').exists())
        for block in re.findall(r'(?s)```.*?```', text):
            self.assertFalse('Covers: AC-1' in block and 'Status: ready-for-agent' in block,
                             'the ticket template is restated; link formats.md instead')


def named_once_about(test, text, doc):
    """The text a skill names its doc `doc` (a Path) in: the one body line that holds the file name, with the heading
    above it. The name must not be in the frontmatter and must stand on exactly one line."""
    fields, body = frontmatter.split(text)
    test.assertNotIn(doc.name, ' '.join(str(value) for value in fields.values()))
    lines = body.splitlines()
    named = [number for number, line in enumerate(lines) if doc.name in line]
    test.assertEqual(len(named), 1, f'{doc.name} is named on {len(named)} lines, expected 1')
    heading = next((line for line in reversed(lines[:named[0]]) if line.startswith('#')), '')
    return f'{heading}\n{lines[named[0]]}'


class ShipSkillTest(unittest.TestCase):
    """Workflow-conduct ticket 11 (AC-58 to AC-61, the ship half): the ship skill's files. The rule trace against
    the brief (AC-49, AC-51, AC-54 to AC-57) is run by review, not here. The all-skills checks (250-character
    description, folder set) and the `allowed-tools` and deny-shape checks of test_pipeline_files.py cover the
    new folder through ALLOWED_TOOLS_SKILLS (AC-61); test_neutral.py scans these files for the owner's profile
    identifiers, so the example test below holds only the shapes it does not look for."""
    SKILL = PLUGIN / 'skills' / 'ship' / 'SKILL.md'
    GATE = SKILL.parent / 'DOCS-GATE.md'
    DOMAIN_WORDS = re.compile(r'(?i)\b(?:recipes?|bakery|library|garden|plants?|shop|carts?|orders?|invoices?|books?|'
                              r'loans?|playlists?|tea|coffee|pets?|trips?|bookings?|menu|quiz|calendar|weather)\b')   # loose: a made-up everyday domain
    REAL_NAME = re.compile(r'(?i)\b(?:anomaly|claude|anthropic|jira|gitlab|github|glab)\b')   # a real product, company or project name
    TICKET_KEY = re.compile(r'\b(?!AC-|D-|ADR-)[A-Z][A-Z0-9]+-\d+\b')   # PRJ-123; AC-n, D-n and ADR-n are the plugin's own ids

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/ship/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def test_the_ship_skill_is_model_invocable(self):
        """The brief's Start line: model-invocable (the 250-character limit is the all-skills check;
        `allowed-tools` is the check of test_pipeline_files.py)."""
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'ship')
        self.assertNotEqual(fields.get('disable-model-invocation'), 'true')

    def test_the_ship_skill_and_its_docs_gate_doc_exist(self):
        """AC-59, ship half."""
        self.text()
        self.assertTrue(self.GATE.is_file(), 'skills/ship/DOCS-GATE.md is missing')

    def test_the_docs_gate_doc_is_named_once_and_only_in_the_ready_gate_step(self):
        """AC-60, DOCS-GATE half: one line of SKILL.md names it, outside the frontmatter, and that line or
        the heading above it says "ready". The check is on the text of the line, so the skill's step layout
        stays free."""
        self.assertRegex(named_once_about(self, self.text(), self.GATE), r'(?i)\bready\b')

    def test_it_holds_one_worked_mr_body_example_in_a_fence_with_no_real_name(self):
        """AC-58. The example is the one fenced block with the body's Why, What changed and Tested sections.
        A made-up domain is checked loosely: a real-name pattern, a ticket key, a link, a mention and a commit id
        must be absent, and one everyday domain word must be present."""
        fences = re.findall(r'(?ms)^```[a-z]*\n(.*?)^```', self.text())
        examples = [block for block in fences
                    if all(re.search(rf'(?i)\b{section}\b', block) for section in ('why', 'what changed', 'tested'))]
        self.assertEqual(len(examples), 1, 'expected one fenced MR body example with Why, What changed and Tested')
        example = examples[0]
        self.assertIsNone(self.REAL_NAME.search(example), 'a real product, company or project name')
        self.assertIsNone(self.TICKET_KEY.search(example), 'a ticket key')
        self.assertIsNone(re.search(r'https?://|@\w|\b[0-9a-f]{7,40}\b', example), 'a link, a mention or a commit id')
        self.assertIsNotNone(self.DOMAIN_WORDS.search(example), 'no word of a made-up everyday domain')
        self.assertRegex(example, rf'(?m)^{re.escape(mr_body.HOW_TO_REVIEW_LINE)}\n- \S',
                         'How to review is not the line of mr_body.HOW_TO_REVIEW_LINE followed by `- <subject>` lines '
                         '(mr-body-finish-results ticket 05, AC-18)')

    def sentences(self):
        return rule_sentences(self.text())

    def test_the_ready_step_removes_a_linked_worktree_after_mr_ready_and_never_the_main_checkout(self):
        """Time-levers ticket 06, AC-22 (D-26), by key tokens in one sentence: after `mr ready`, only for a linked
        worktree, `git -C <main> worktree remove <checkout>`; a second sentence says the main checkout is never removed."""
        assert_one_sentence(self, self.sentences(),
                            [re.escape('git -C <main> worktree remove <checkout>'), r'\blinked\b', re.escape('`mr ready`')],
                            'no sentence names `mr ready`, a linked worktree and `git -C <main> worktree remove <checkout>`')
        assert_one_sentence(self, self.sentences(), [r'\bmain checkout\b', r'\bnever\b', r'\bremoved\b'],
                            'no sentence says the main checkout is never removed')

    def test_a_refused_worktree_remove_keeps_the_worktree_prints_git_s_reason_and_never_passes_force(self):
        """Time-levers ticket 06, AC-29, by key tokens: one sentence for the refusal (keeps the worktree, git's
        reason), one that never passes `--force`."""
        assert_one_sentence(self, self.sentences(), [r'(?i)\brefus', r'(?i)\bkeeps?\b', r'(?i)\breason\b'],
                            'no sentence says a refused remove keeps the worktree and prints git’s reason')
        assert_one_sentence(self, self.sentences(), [re.escape('--force'), r'(?i)\b(?:never|not|no)\b'],
                            'no sentence says `--force` is never passed')

    def test_ship_runs_mr_cleanup_with_the_target_when_the_user_says_the_mr_is_merged_and_lists_the_call(self):
        """Time-levers ticket 06, AC-28, ship half: one sentence names `mr cleanup <target>` and "merged"; the CLI
        block has one `mr cleanup` line."""
        assert_one_sentence(self, self.sentences(), [re.escape('`mr cleanup <target>`'), r'(?i)\bmerged\b'],
                            'no sentence names `mr cleanup <target>` and "merged"')
        calls = [line for line in self.text().splitlines() if line.startswith(constants.CLI_COMMAND + ' mr cleanup')]
        self.assertEqual(len(calls), 1, 'the CLI block has no single `mr cleanup` line')

    def test_ship_fetches_and_reads_the_mergeable_state_before_the_ready_stop_and_names_a_conflict(self):
        """Plugin-hardening ticket 02, AC-18 (D-41) and its Amended line (2026-12-01), by key tokens in one sentence
        each: the fetch comes first, then the mergeable state, all before the `outward_confirm` stop for `mr ready`;
        a second sentence names the conflict when the MR is not mergeable."""
        assert_one_sentence(self, self.sentences(),
                            [r'(?i)\bbefore\b', re.escape('`mr ready`'),
                             r'(?is)\bfetch.*\bmergeable\b.*\boutward_confirm\b'],
                            'no sentence says ship fetches and reads the mergeable state before the `outward_confirm` '
                            'stop for `mr ready`')
        assert_one_sentence(self, self.sentences(), [r'(?i)\bconflicts?\b', r'(?i)\bnot mergeable\b', r'(?i)\bnam'],
                            'no sentence says ship names the conflict when the MR is not mergeable')
        assert_one_sentence(self, self.sentences(), [r'(?i)\bheld-line refusal\b', re.escape('`mr ready`'), r"(?i)back to conduct's finish questions"],
                            'no sentence says a held-line refusal of `mr ready` sends the unit back to conduct finish questions')

    def test_ship_fetches_and_compares_with_origin_base_before_it_calls_a_branch_merged_or_unmerged(self):
        """Plugin-hardening ticket 02, AC-51 (D-12 row 27), by key tokens in one sentence."""
        assert_one_sentence(self, self.sentences(),
                            [r'(?i)\bfetch', re.escape('origin/<base>'), r'(?i)\bbefore\b', r'(?i)\bunmerged\b',
                             r'(?i)\bmerged\b'],
                            'no sentence says ship fetches and compares with `origin/<base>` before it calls a branch '
                            'merged or unmerged')

    def test_ship_step_3_shows_no_body_size_warning_and_never_edits_the_body_file(self):
        """Audit-2026-12 ticket 04, AC-15 (D-5): the `mr body` step holds `never edit the body file` and no `warning:`
        or `2.5 KB` token, by key tokens in one step block."""
        steps = [s for s in rule_sentences(self.text().replace('`', '')) if re.search(r'(?i)never edit the body file', s)]
        self.assertEqual(len(steps), 1, 'no single step says never edit the body file')
        self.assertIn('mr body', steps[0])
        self.assertNotRegex(steps[0], r'(?i)warning|2\.5 KB')

    def test_ship_stops_before_mr_ready_when_the_mergeable_state_is_unknown(self):
        """Plugin-hardening ticket 02, AC-18 (D-41) and its Amended line (2026-12-02), by key tokens in one sentence."""
        assert_one_sentence(self, self.sentences(),
                            [r'`unknown`', r'(?i)\bstop\b', re.escape('`mr ready`')],
                            'no sentence says ship stops before `mr ready` when the mergeable state is `unknown`')


class ConductSkillTest(unittest.TestCase):
    """The conduct skill's files: SKILL.md, KICKOFF.md and the run loop that SKILL.md, RUNS.md and RUNNER.md hold
    together (ADR-0062 and the rules of the loop; a rule whose file is free is read from all three). The all-skills
    checks (250-character description, folder set) and the `allowed-tools` and deny-shape checks of
    test_pipeline_files.py cover the folder through ALLOWED_TOOLS_SKILLS."""
    SKILL = PLUGIN / 'skills' / 'conduct' / 'SKILL.md'
    KICKOFF = SKILL.parent / 'KICKOFF.md'
    RUNS = SKILL.parent / 'RUNS.md'
    LOOP_DOCS = (SKILL, RUNS, SKILL.parent / 'RUNNER.md')

    @classmethod
    def loop_blocks(cls):
        """The rule blocks of the run loop's docs, backticks kept. A missing doc adds no block."""
        return rule_sentences('\n\n'.join(path.read_text(encoding='utf-8') for path in cls.LOOP_DOCS if path.is_file()))

    def assert_loop(self, patterns, message):
        """Fails with `message` unless one block of the run loop's docs matches every pattern, backticks removed."""
        assert_one_sentence(self, [block.replace('`', '') for block in self.loop_blocks()], patterns, message, re.IGNORECASE)

    def test_after_each_merge_hand_back_or_answer_conduct_runs_next_with_the_running_tickets_and_starts_what_it_returns(self):
        self.assert_loop([r'conduct next', r'--running\b', r'\bafter (?:a |an )?(?:each|every)\b', r'\bmerge\b', r'hand-?back', r'\banswer\b',
                          r"\bmerge \(step 13's call\)", r'\bstarts?\b[^.;]*\b(?:returns?|gives?|names?|tickets)\b'],
                         'no rule runs conduct next with --running after each merge, hand-back and answer, and starts what it returns')
        self.assertEqual([block for block in self.loop_blocks() if re.search(r'(?i)\bno second call\b', block)], [],
                         'a rule still allows no second conduct next call')
        self.assertNotRegex(self.KICKOFF.read_text(encoding='utf-8'), r'(?i)\bone wave at a time\b')

    def test_each_ticket_a_runner_builds_has_its_own_worktree_one_running_alone_too(self):
        self.assert_loop([r'\brunner\b', r'\bown worktree\b', r'\b(?:each|every) ticket\b|\bticket\b[^.;]*\b(?:each|every)\b',
                          r'\balone\b[^.;]{0,20}\b(?:too|also)\b|\b(?:also|even)\b[^.;]{0,40}\balone\b'],
                         'no rule gives each runner-built ticket its own worktree, one running alone too')
        dispatches = [block.replace('`', '') for block in self.loop_blocks() if 'anomaly:runner' in block]
        self.assertEqual([block for block in dispatches if '<wt> as the checkout' in block], [],
                         'a runner dispatch still gives the integration worktree as the checkout')

    def test_with_no_nested_agents_one_ticket_at_a_time_builds_in_the_main_window_in_the_integration_worktree(self):
        self.assert_loop([r'nested|spawn-depth', r'\bone (?:ticket )?at a time\b', r'\binline\b|\bmain window\b', r'<wt>'],
                         'no rule builds one ticket at a time in the main window, in <wt>, with no nested agents')

    def test_a_runner_with_no_agent_tool_makes_conduct_pass_inline_from_that_stop_on_before_the_wait(self):
        self.assert_loop([r'stop: no Agent tool', r'--inline\b[^.;]*\bfrom this stop on\b.*\bonce the other running tickets\b'],
                         'no rule passes --inline from the `stop: no Agent tool` stop on, before the wait for the other tickets')

    def test_on_the_wait_action_conduct_goes_on_waiting_for_the_running_tickets(self):
        assert_one_sentence(self, self.loop_blocks(),
                            [r'`wait`', r'(?<!`)\bwait(?:s|ing)?\b[^.;]*\brunning\b|\brunning\b[^.;]*(?<!`)\bwait(?:s|ing)?\b'],
                            'no rule goes on waiting for the running tickets on the action wait')

    def test_the_claim_check_runs_for_each_ticket_just_before_it_starts(self):
        self.assert_loop([r'\bclaim', r'\b(?:each|every|per)\b', r'\bticket', r'\bjust before\b[^.;]*\bstarts?\b'],
                         'no rule runs the claim check for each ticket just before it starts')

    def test_a_ticket_that_stops_with_a_question_is_named_in_stopped_while_the_running_tickets_go_on_to_their_merge(self):
        self.assert_loop([r'\bstop:|\bquestion\b', r'--stopped\b', r'\brunning\b|\bother', r'\b(?:go(?:es)? on|finish(?:es)?)\b[^.;]*\bmerge',
                          r'\buntil\b[^.;]*\banswer'],
                         'no rule lets the running tickets go on to their merge and names a stopped ticket in --stopped until the answer')

    def test_a_ticket_whose_agent_ends_with_no_result_is_named_in_stopped_the_same_way(self):
        self.assert_loop([r'\b(?:no|without a) (?:result|close summary)\b', r'--stopped\b', r'\bgo(?:es)? on\b|\bfinish\b|\bsame\b|\bas (?:in|for|with)\b'],
                         'no rule names in --stopped a ticket whose agent ends with no result')

    def test_after_a_red_ci_run_conduct_passes_red_and_asks_the_user_at_once(self):
        self.assert_loop([r'\bred\b', r'--red\b', r'\bask\w*\b[^.;]*\b(?:at once|immediately|right away)\b|\b(?:at once|immediately|right away)\b[^.;]*\bask'],
                         'no rule passes --red and asks the user at once after a red CI run')

    def test_until_the_fix_is_green_running_agents_go_on_to_their_hand_back_and_no_ticket_merges(self):
        self.assert_loop([r'\buntil\b[^.;]*\bgreen\b|\bwhile\b[^.;]*\bred\b', r'\brunning\b', r'\bgo(?:es)? on\b|\bfinish', r'hand-?back|hands? back',
                          r'\bno ticket\b[^.;]*\bmerg|\bnothing merges\b|\bno merge\b'],
                         'no rule lets running agents reach their hand-back and merges no ticket until the fix is green')

    def test_no_rule_of_the_run_loop_says_that_a_stop_stops_the_wave(self):
        self.assertTrue(self.RUNS.is_file(), 'skills/conduct/RUNS.md is missing')
        hits = [block for block in self.loop_blocks() if re.search(r'(?i)\b(?:stops?|ends?) the wave\b|\bwave stops\b', block)]
        self.assertEqual(hits, [], 'a stop still stops the wave')

    def test_a_shared_format_change_amends_the_decisions_and_every_copy_and_tells_the_running_agents_with_no_question(self):
        self.assert_loop([r'shared format', r'ticket amend', r'decisions\.md', r'\b(?:every|each|all) (?:other )?tickets?\b[^.;]*\bcop',
                          r'\brunning agents?\b', r'\b(?:tells?|told|sends?)\b', r'\b(?:no|without)(?: a)? question\b|without asking'],
                         'no rule amends a shared format in decisions.md and every ticket that copies it, telling the running agents, with no question')

    def test_a_shared_format_change_asks_the_user_first_when_one_of_its_tickets_is_merged(self):
        self.assert_loop([r'shared format|\b(?:one|any) of (?:those|these|the) tickets\b|\bone of them\b', r'\bmerged\b', r'\buser\b',
                          r'\bask\w*\b[^.;]*\bfirst\b|\bfirst\b[^.;]*\bask'],
                         'no rule asks the user first when a ticket that copies the shared format is merged')

    def test_the_stop_for_a_scope_change_names_the_shared_format_exception_in_its_block(self):
        assert_one_sentence(self, rule_sentences(self.text().replace('`', '')),
                            [r'\bstops? for\b[^.;]*\bscope change\b|\bscope change\b[^.;]*\bstops?\b', r'shared format',
                             r'\bexcept|\bbut not\b|\bnot for\b|\bapart from\b|\bother than\b|\bunless\b'],
                            'the SKILL.md block that stops for a scope change does not except a shared format change', re.IGNORECASE)

    def test_conduct_logs_each_start_with_log_add_and_no_wave_line(self):
        self.assert_loop([r'\blog add\b', r'\bstart <NN-slug>'], 'no rule writes start <NN-slug> with log add')
        self.assertEqual([block for block in self.loop_blocks() if 'wave <n>:' in block], [], 'a rule still writes a `wave <n>:` log line')

    def test_the_skill_handles_exactly_the_actions_conduct_next_returns(self):
        actions = (conduct.START, conduct.WAIT, conduct.ASK_USER, conduct.FRESH_SESSION, conduct.FINISH, conduct.DONE)
        handled = (r'`start` starts its `tickets`', r'`finish` goes to Finish', r'`done` stops',
                   r'`fresh_session` goes to step 15', r'`frontier` returns to step 2')
        assert_one_sentence(self, rule_sentences(self.text()), [*(rf'`{action}`' for action in actions), *handled],
                            f'no SKILL.md block handles each of {", ".join(actions)}')
        for gone in (r'`wave`', r'\bparallel_pick\b'):
            with self.subTest(gone=gone):
                self.assertNotRegex(self.text(), gone)

    def test_the_runs_doc_has_no_checklist_and_no_prep_branch(self):
        self.assertTrue(self.RUNS.is_file(), 'skills/conduct/RUNS.md is missing')
        self.assertNotRegex(self.RUNS.read_text(encoding='utf-8'), r'(?i)\bchecklist\b|\bprep branch\b')

    def test_the_parallel_doc_is_gone_and_no_skill_or_agent_file_names_it(self):
        self.assertFalse((self.SKILL.parent / 'PARALLEL.md').exists(), 'skills/conduct/PARALLEL.md is still there')
        files = [*(PLUGIN / 'skills').rglob('*.md'), *(PLUGIN / 'agents').glob('*.md')]
        self.assertEqual([path.relative_to(PLUGIN).as_posix() for path in files if 'PARALLEL.md' in path.read_text(encoding='utf-8')], [])

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/conduct/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def test_the_conduct_skill_is_model_invocable(self):
        """AC-15 (the 250-character limit is the all-skills check)."""
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'conduct')
        self.assertNotIn('disable-model-invocation', fields)

    def test_the_conduct_skill_its_kickoff_doc_and_its_runs_doc_exist_and_the_skill_names_the_runs_doc(self):
        self.assertTrue(self.KICKOFF.is_file(), 'skills/conduct/KICKOFF.md is missing')
        self.assertTrue(self.RUNS.is_file(), 'skills/conduct/RUNS.md is missing')
        self.assertIn(self.RUNS.name, self.text())

    def test_the_kickoff_doc_is_named_once_and_only_in_the_fresh_session_step(self):
        """AC-60, KICKOFF half: one line of SKILL.md names it, outside the frontmatter, and that line or the
        heading above it says "fresh session". The check is on the text of the line, so the skill's step layout stays free."""
        self.assertRegex(named_once_about(self, self.text(), self.KICKOFF), r'(?i)\bfresh session\b')

    def test_one_step_runs_worklog_name_once_after_the_first_start_and_the_command_list_has_it(self):
        """One block holds `worklog name`, the first start, "once" and the two-digit prefix of the first ticket; the
        command list has the `worklog name` line."""
        text = self.text()
        self.assert_loop([r'worklog name', r'\bstart\b', r'\bonce\b', r'two-digit', r'first ticket'],
                         'no conduct step runs worklog name once after the first start with the two-digit prefix of the first ticket')
        listed = [line for line in text.splitlines() if line.startswith(f'{constants.CLI_COMMAND} worklog name ')]
        self.assertEqual(len(listed), 1, 'the conduct command list has no single `worklog name` line')
        self.assertTrue(listed[0].startswith(f'{constants.CLI_COMMAND} worklog name <key> conduct'), listed[0])
        self.assertIn('--ticket', listed[0])

    def test_the_start_steps_run_mr_cleanup_with_no_target_and_the_command_list_has_the_line(self):
        """Time-levers ticket 06, AC-28, conduct half: a sentence of the Start steps names `mr cleanup` and "no target";
        the command list has one `mr cleanup` line."""
        assert_start_runs_mr_cleanup(self, self.text())

    def test_the_start_shows_the_mr_cleanup_lines_and_its_exit_code_never_stops_the_start(self):
        """Time-levers finish, D-31: the next start retries a failed cleanup."""
        assert_start_shows_mr_cleanup_lines(self, self.text())

    def test_the_start_re_adds_a_worktree_for_an_existing_branch_without_b(self):
        """Time-levers finish, D-11 (Amended 2026-10-25): ship removes the worktree, so an existing branch can have
        none; the Start sentence for that case adds the worktree with no `-b`."""
        start = self.text().split('\n## Start', 1)[1].split('\n## ', 1)[0]
        assert_one_sentence(self, rule_sentences(start), [r'(?i)\bno worktree\b|\bworktree gone\b',
                                                          re.escape('`git -C <main> worktree add <wt> <branch>`')],
                            'no Start sentence re-adds a worktree for an existing branch with no -b')

    def test_with_writable_worktrees_no_conduct_leaves_the_worktree_with_the_exit_worktree_tool_keep_before_the_unit_writes(self):
        """Unit-folder-readonly-in-worktree AC-1: after the enter-worktree tool the unit folder is read-only, so conduct leaves
        the integration worktree with the exit-worktree tool (action keep) before its unit-folder writes and enters it again
        by the same name for the next merge."""
        sentences = [block.replace('`', '') for block in self.loop_blocks()]
        assert_one_sentence(self, sentences, [r'writable: worktrees — no', r'exit-worktree tool.*\bkeep\b.*(<unit>|log add)'],
                            'no sentence on writable: worktrees — no that leaves the worktree with the exit-worktree tool (keep) before the unit writes')
        assert_one_sentence(self, sentences, [r'writable: worktrees — no', r'enter-worktree tool.*same name.*merge'],
                            'no sentence on writable: worktrees — no that enters the worktree with the enter-worktree tool by the same name for the next merge')
        assert_one_sentence(self, sentences, [r'writable: worktrees — no', r'git switch -c <branch> <start>.*exit-worktree tool'],
                            'no sentence on writable: worktrees — no that leaves the worktree with the exit-worktree tool after the git switch of step 3')
        assert_one_sentence(self, sentences, [r'writable: worktrees — no', r"enter-worktree tool.*Merge step 1.*exit-worktree tool.*after Merge step 5, before build's Close"],
                            "no sentence on writable: worktrees — no that enters before build's Merge step 1 and leaves after Merge step 5, before build's Close")


class MeasureSkillTest(unittest.TestCase):
    """Loop-skill rules ticket 14 (AC-26, D-35 and its Amended line): measure carries the explain-before-a-decision
    rule as a plain rule. Key words inside one sentence of `rule_sentences`."""
    SKILL = PLUGIN / 'skills' / 'measure' / 'SKILL.md'

    def test_a_decision_is_explained_from_zero_with_the_reason_for_the_pick(self):
        assert_explains_before_a_decision(self, self.SKILL.read_text(encoding='utf-8'))


class ModelPickSkillTest(unittest.TestCase):
    """Model-roles ticket 07 (AC-17, AC-18, with their Amended lines): the skill text that adds the `model_pick`
    tally at each `implement` ticket's close and moves the session sum behind the session's last close. By key
    tokens, so the wording stays free. The MERGE-CLOSE.md size is in the main window's actor budget, not checked here."""
    BUILD = PLUGIN / 'skills' / 'build' / 'MERGE-CLOSE.md'
    REVIEW = PLUGIN / 'skills' / 'review' / 'SKILL.md'
    OBSERVE = PLUGIN / 'skills' / 'observe' / 'SKILL.md'

    def build_text(self):
        self.assertTrue(self.BUILD.is_file(), self.BUILD.relative_to(PLUGIN).as_posix())
        return self.BUILD.read_text(encoding='utf-8')

    def test_build_lists_the_tally_add_the_sum_and_the_apply_as_cli_calls_in_the_exact_form(self):
        """AC-17, AC-18: the calls sit in the CLI block, where the exact-form checks of test_pipeline_files read them."""
        text = self.build_text()
        cli_command = re.escape(constants.CLI_COMMAND)
        for call in (r'build close\b[^\n]*--model-pick-accepted\b', r'lens tally sum\b', r'observe apply\b'):   # time-levers-ab ticket 02: the tally is in `build close`
            with self.subTest(call=call):
                self.assertRegex(text, rf'(?m)^{cli_command} {call}')

    def test_an_implement_wide_ticket_adds_a_model_pick_wide_line_rejected_at_two_fix_rounds_or_more(self):
        """Cost-levers ticket 02, AC-8: one sentence of build's Close names `model_pick_wide`, `implement_wide`, the
        2-or-more rule and the else case."""
        close = self.build_text().split('**Close**', 1)[1].split('\n## ', 1)[0]
        assert_one_sentence(self, rule_sentences(close.replace('`', '')),
                            [r'\bmodel_pick_wide\b', r'\bimplement_wide\b', r'(?i)(?:2 or more|≥ ?2|>= ?2)',
                             r'(?i)\brejected\b', r'(?i)\b(?:else|otherwise)\b[^.;]*\baccepted\b'],
                            'no Close sentence adds a model_pick_wide line for an implement_wide ticket, rejected at 2 or more fix rounds, else accepted')


class DocsAtFinishTest(unittest.TestCase):
    """Workflow-routes ticket 05 (AC-26 .. AC-28, D-6, D-7, D-13): one docs pass at conduct's finish before the cumulative
    review, and the feature reviewer's docs drift in cumulative mode only, with the copy check. Key words only, so the
    wording stays free; conduct's SKILL.md is at its byte cap, so the brief sits in DOCS-PASS.md."""
    CONDUCT = ConductSkillTest.SKILL
    DOCS_PASS = CONDUCT.parent / 'DOCS-PASS.md'
    FINISH = CONDUCT.parent / 'FINISH.md'

    def test_the_finish_names_the_docs_pass_brief_once(self):
        """AC-26 and its Amended line (2026-10-23), D-36: FINISH.md (the Finish, steps 17-20) names DOCS-PASS.md on one line."""
        self.assertTrue(self.DOCS_PASS.is_file(), 'skills/conduct/DOCS-PASS.md is missing')
        self.assertTrue(self.FINISH.is_file(), 'skills/conduct/FINISH.md is missing')
        about = named_once_about(self, self.FINISH.read_text(encoding='utf-8'), self.DOCS_PASS)
        self.assertRegex(about, r'(?i)docs pass')

    def test_the_skill_links_the_finish_file_on_one_line_that_says_when_to_read_it_and_the_link_resolves(self):
        """AC-1, AC-3, D-34, D-39: one SKILL.md line names FINISH.md, links it with a target that is an existing file, and
        says to read it when `conduct next` says `finish`."""
        text = self.CONDUCT.read_text(encoding='utf-8')
        lines = [line for line in text.splitlines() if self.FINISH.name in line]
        self.assertEqual(len(lines), 1, f'SKILL.md names {self.FINISH.name} on {len(lines)} lines, expected 1')
        self.assertRegex(lines[0], r'(?i)\bread\b')
        self.assertRegex(lines[0], r'conduct next')
        self.assertRegex(lines[0], r'`finish`')
        targets = re.findall(r'\]\(([^)#]+)\)', lines[0])
        self.assertIn(self.FINISH.name, targets, 'the FINISH.md line has no link to it')
        self.assertTrue((self.CONDUCT.parent / self.FINISH.name).is_file(), 'the FINISH.md link does not resolve to a file')


def rule_sentences(text):
    """The paragraphs, bullets, and numbered steps of a doc, whitespace folded."""
    parts = re.split(r'\n\s*(?:[-*]|\d+\.)\s|\n\n', text)
    return [clean for part in parts if (clean := ' '.join(re.sub(r'^\s*(?:[-*]|\d+\.)\s+', '', part).split()))]


def assert_one_sentence(case, sentences, patterns, message, flags=0):
    """Fails `case` with `message` unless one sentence of `sentences` matches every pattern (`re.search` with `flags`)."""
    case.assertTrue(any(all(re.search(pattern, sentence, flags) for pattern in patterns) for sentence in sentences), message)


def assert_one_sentence_of_text(case, text, patterns, message):
    """assert_one_sentence over the rule_sentences of `text` with its backticks removed, ignoring case."""
    assert_one_sentence(case, rule_sentences(text.replace('`', '')), patterns, message, re.IGNORECASE)


def merge_close_text(case):
    """The text of build's side file for the merge and close steps (ADR-0117); fails `case` while it is missing."""
    path = PLUGIN / 'skills' / 'build' / 'MERGE-CLOSE.md'
    case.assertTrue(path.is_file(), f'{path.relative_to(PLUGIN).as_posix()} is missing')
    return path.read_text(encoding='utf-8')


def build_step_three(case, text):
    """The line of Merge step 3 in the build SKILL.md `text`; fails `case` unless there is exactly one."""
    lines = [line for line in text.splitlines() if line.startswith('3. On a conflict')]
    case.assertEqual(len(lines), 1, 'skills/build/SKILL.md has no single Merge step 3 under the number 3')
    return lines[0]


def assert_explains_before_a_decision(case, text):
    """Fails `case` unless one sentence of `text` says: before a decision, explain it from zero, say why the user's
    call is needed and give the reason for the pick (loop-skill rules ticket 14, AC-26, D-35)."""
    assert_one_sentence(case, rule_sentences(text.replace('`', '')),
                        [r'\bbefore a decision\b', r'\bfrom zero\b', r"\bwhy the user's call is needed\b", r'\breason for your pick\b'],
                        'no sentence says: before a decision, explain it from zero and give the reason for the pick', re.IGNORECASE)
    for phrase in ('before a decision', 'from zero', "why the user's call is needed", 'reason for your pick'):
        case.assertIn(phrase, worklog.ASKING_LINE.lower(), f'worklog.ASKING_LINE lacks the phrase {phrase!r}')


def assert_start_runs_mr_cleanup(case, text):
    """Fails `case` unless a sentence of the skill's Start section runs `mr cleanup` with no target and the skill
    has one `mr cleanup` CLI line (time-levers ticket 06, AC-28)."""
    start = text.split('\n## Start', 1)[1].split('\n## ', 1)[0]
    assert_one_sentence(case, rule_sentences(start), [re.escape('`mr cleanup`'), r'(?i)\b(?:no|without)\b[^.;]{0,20}\btarget\b'],
                        'no Start sentence runs `mr cleanup` with no target')
    calls = [line for line in text.splitlines() if line.startswith(constants.CLI_COMMAND + ' mr cleanup')]
    case.assertEqual(len(calls), 1, 'the skill has no single `mr cleanup` CLI line')


def assert_start_shows_mr_cleanup_lines(case, text):
    """Fails `case` unless a sentence of the skill's Start section shows the `mr cleanup` lines and says its exit
    code never stops the start (time-levers finish, D-31)."""
    start = text.split('\n## Start', 1)[1].split('\n## ', 1)[0]
    assert_one_sentence(case, rule_sentences(start), [re.escape('`mr cleanup`'), r'(?i)\bshow\b[^.;]*\blines\b',
                                                      r'(?i)\bexit code never stops\b'],
                        'no Start sentence shows the `mr cleanup` lines and says its exit code never stops the start')


CLAUSE = r'(?:[^.;]|\.(?=\S))*'   # the rest of one clause: the dot of a file name does not end it
HAND_BACK = r'\bhand(?:s|ed|ing)?(?:[- ]back|(?: [\w<>’\'-]+){1,4} back)\b'
UI_CHECK_WORD = r'\b(?:ui_check|UI check)\b'
TICKET_AGENT = (r'\b(?:(?:that|the|the same) ticket(?:’s|\'s) (?:own )?(?:agent|runner)|(?:its|that|the same) (?:own )?(?:agent|runner)'
                r'|(?:agent|runner) of (?:that|the) ticket)\b')
NEXT_TAKES_THE_TURN = (rf'(?:\bmerge turn\b{CLAUSE}\b(?:goes|passes|moves)\b{CLAUSE}\bnext ready\b'
                       rf'|\bnext ready\b{CLAUSE}\b(?:gets|takes|has)\b{CLAUSE}\bmerge turn\b)')
LOOK_AT_THE_MERGE_TURN = (   # who is checked, when, where and in which order
    r'\blook\b',
    rf'(?:{UI_CHECK_WORD}{CLAUSE}\bat (?:its|the) (?:ticket(?:’s|\'s) )?merge turn\b|\bat (?:its|the) merge turn\b{CLAUSE}{UI_CHECK_WORD})',
    r'\bon (?:its|that|the ticket(?:’s|\'s)) (?:own )?branch\b',
    r'\bafter (?:the |its )?(?:(?:integration )?tip merge\b|merg\w+ (?:of )?(?:the )?(?:integration )?tip\b|(?:integration )?tip is merged\b)',
    r'\bbefore (?:its (?:own )?merge\b|the ticket(?:’s|\'s) (?:own )?merge\b|it (?:is )?merge[sd]\b|its (?:own )?branch (?:is )?merge[sd]\b)')


class RuleDocsCase(unittest.TestCase):
    """One block of conduct's docs holds each rule (backticks removed, any case); where it sits is free."""
    CONDUCT = ConductSkillTest.SKILL
    LOOK = CONDUCT.parent / 'LOOK.md'
    FINISH = CONDUCT.parent / 'FINISH.md'
    DOCS = (CONDUCT, ConductSkillTest.RUNS, LOOK)

    def blocks(self, paths=None):
        text = '\n\n'.join(path.read_text(encoding='utf-8') for path in paths or self.DOCS if path.is_file())
        return rule_sentences(text.replace('`', ''))

    def assert_rule(self, patterns, message, blocks=None):
        assert_one_sentence(self, self.blocks() if blocks is None else blocks, patterns, message, re.IGNORECASE)

    def assert_no_block(self, pattern, message):
        self.assertEqual([block for block in self.blocks() if re.search(pattern, block, re.IGNORECASE)], [], message)


class MergeTurnSkillTest(RuleDocsCase):
    """What conduct does between a branch hand-back and its merge."""

    def test_ticket_built_runs_at_the_branch_hand_back_and_not_after_the_merge(self):
        self.assert_rule([rf'(?:\b(?:at|on|after|when|once|with)\b{CLAUSE}{HAND_BACK}{CLAUSE}\bticket built\b'
                          rf'|\bticket built\b{CLAUSE}\b(?:at|on|after|when|once|as soon as)\b{CLAUSE}{HAND_BACK})'],
                         'no rule runs ticket built at the branch hand-back')
        after = r'\bafter (?:the|its|each|every|that) merge\b'
        self.assert_no_block(rf'\bticket built\b{CLAUSE}{after}|{after}{CLAUSE}\bticket built\b', 'ticket built runs after the merge')

    def test_at_the_hand_back_merge_tree_sends_a_conflict_to_that_tickets_agent_at_once_with_the_other_tickets_text(self):
        tip = r'\b(?:integration (?:branch )?tip|tip of the integration branch)\b'
        conflict, once = r'\bconflict\w*\b', r'\b(?:at once|immediately|right away|straight away|without waiting)\b'
        self.assert_rule([rf'(?:{HAND_BACK}{CLAUSE}\bmerge-tree\b|\bmerge-tree\b{CLAUSE}\b(?:at|on|after|when|once)\b{CLAUSE}{HAND_BACK})',
                          rf'(?:\bmerge-tree\b{CLAUSE}{tip}|{tip}{CLAUSE}\bmerge-tree\b)',
                          '|'.join(CLAUSE.join(order) for order in ((conflict, TICKET_AGENT, once), (conflict, once, TICKET_AGENT),
                                                                    (once, conflict, TICKET_AGENT), (TICKET_AGENT, conflict, once),
                                                                    (once, TICKET_AGENT, conflict))),
                          r'(?:\btext\b[^.;]*\bother ticket\b|\bother ticket(?:’s|\'s)? (?:text|file)\b)'],
                         'no rule runs git merge-tree against the integration tip at the hand-back and sends a conflict to that '
                         'ticket\'s agent at once with the other ticket\'s text')

    def test_log_add_writes_a_conflict_line_for_a_conflict(self):
        conflict = r'\bconflict(?:s|ed)?\b(?! <NN)'
        self.assert_rule([r'\blog add\b', r'\bconflict <NN-slug>',
                          rf'(?:\b(?:on|when|after|if|for|at|each|every)\b{CLAUSE}{conflict}|{conflict}{CLAUSE}\b(?:log add|conflict <NN-slug>))'],
                         'no rule writes conflict <NN-slug> with log add when there is a conflict')

    def test_the_lowest_number_of_the_tickets_ready_to_merge_has_the_merge_turn(self):
        self.assert_rule([r'\b(?:ready to merge|ready (?:ticket|one|branch)\w*|handed back)\b',
                          rf'(?:\blowest\b{CLAUSE}\b(?:has|have|gets|takes|holds)\b{CLAUSE}\bmerge turn\b'
                          rf'|\bmerge turn\b{CLAUSE}\b(?:goes to|is|belongs to)\b{CLAUSE}\blowest\b)'],
                         'no rule gives the merge turn to the lowest number of the tickets ready to merge')

    def test_the_agent_merges_a_missing_tip_into_its_branch_tests_it_and_hands_back_and_tests_nothing_when_it_is_there(self):
        self.assert_rule([rf'(?:\btip\b{CLAUSE}\bnot (?:yet |already )?in\b{CLAUSE}\bbranch\b'
                          rf'|\bbranch\b{CLAUSE}\b(?:lacks|does not (?:hold|contain|have)|is missing|misses)\b{CLAUSE}\btip\b)',
                          rf'\b(?:agent|runner)\b{CLAUSE}\bmerges?\b{CLAUSE}\btip\b{CLAUSE}\binto\b{CLAUSE}\bbranch\b',
                          rf'\bruns?\b{CLAUSE}(?:\btouched tests\b{CLAUSE}\bcommand wide_tests\b|\bcommand wide_tests\b{CLAUSE}\btouched tests\b)',
                          r'\binto\b.*\btouched tests\b.*\bhands?\b[^.;]*\bnew tip\b',
                          rf'\balready\b{CLAUSE}(?:\bno tests?\b{CLAUSE}\b(?:runs?|again|rerun)\b|\bruns? no tests?\b'
                          r'|\btests? (?:do(?:es)? not|are not) (?:run|rerun)\b|\bskips? the tests\b)'],
                         'no rule has the agent merge a missing tip into its branch, run the touched tests and command wide_tests '
                         'and hand back the new tip, with no test again when the tip is there')

    def test_a_conflict_fix_or_a_red_test_after_a_tip_merge_gets_the_conflict_merge_review_round(self):
        conflict = r'\bconflict\b(?!-)'
        self.assert_rule([rf'(?:{conflict}[^.;]*\b(?:or|and)\b[^.;]*\bred\b|\bred\b[^.;]*\b(?:or|and)\b[^.;]*{conflict})',
                          r'\b(?:tip merge|merg\w+ (?:of )?(?:the )?(?:integration )?tip)\b',
                          rf'(?:(?:\bred\b|{conflict}){CLAUSE}\b(?:gets?|takes?|runs?|needs?)\b'
                          rf'(?:(?!\b(?:no|not|never|without)\b)(?:[^.;]|\.(?=\S)))*?\bconflict-merge\b[^.;]*\bround\b'
                          rf'|\bconflict-merge\b[^.;]*\bround\b{CLAUSE}\b(?:for|after)\b{CLAUSE}(?:\bred\b|{conflict}))',
                          r'\bclean green tip merge (?:gets|takes|needs) no (?:review )?round\b'],
                         'no rule gives a conflict fix or a red test after a tip merge the conflict-merge review round, and a clean '
                         'green tip merge none')

    def test_a_turn_that_starts_without_the_tip_runs_the_merge_tree_check_again(self):
        self.assert_rule([r'\bwhen the (?:merge )?turn starts\b[^.;]*\btip not in the branch\b[^.;]*\brun\b[^.;]*\bmerge-tree\b'
                          r'[^.;]*\bagain\b, with (?:its|the) log line and the other ticket(?:’s|\'s) text\b'],
                         'no rule runs merge-tree again, with its log line and the other ticket’s text, when a turn starts without the tip')

    def test_each_turn_message_carries_the_ticket_files_merged_since_the_branch_took_the_tip(self):
        self.assert_rule([r'\b(?:each|every) (?:merge[- ])?turn message carries\b[^.;]*\bticket files\b[^.;]*\bmerged since\b'
                          r'[^.;]*\bbranch took the tip\b[^.;]*\bgit log\b'],
                         'no rule sends the other tickets’ files with each merge-turn message')

    def test_a_conflict_or_turn_message_carries_the_failed_tries_and_a_fresh_runner_the_counts(self):
        self.assert_rule([r'\bconflict or turn message carries (?:the ticket\'s )?failed tries so far\b[^.;]*\bfresh runner\b'
                          r'[^.;]*\bcounts\b'],
                         'no rule sends the failed tries, and a fresh runner the counts, with a conflict or turn message')

    def test_before_that_round_and_after_a_look_fix_a_changed_red_test_file_gets_ticket_red_changed(self):
        self.assert_rule([r'\bticket red --changed\b', r'\breason\b',
                          rf'(?:\bbefore\b{CLAUSE}\bround\b|\bbefore it\b)',
                          r'(?:\blook\b[- ](?:check )?fix\b|\bfix\w*\b[^.;]*\blook\b|\blook\b[^.;]*\bfix\b)',
                          r'(?:\b(?:differs?|(?<!-)changed|not the same)\b[^.;]*\bRed:|\bRed:[^.;]*\b(?:differs?|(?<!-)changed|not the same)\b)',
                          r'\b(?:whoever|any(?:one|body)|no matter who|regardless of who)\b'],
                         'no conduct rule runs ticket red --changed with the reason before the review round, and after a look fix, '
                         'when a test file of the Red: line differs, whoever changed it')
        self.assert_rule([r'\bafter a UI or look fix, the agent runs ticket red --changed\b'],
                         'no conduct rule runs ticket red --changed after a behaviour UI fix too')

    def test_after_2_failed_tries_conduct_asks_the_user_and_the_next_ready_ticket_takes_the_merge_turn(self):
        self.assert_rule([r'\b(?:(?:2|two) failed (?:tries|attempts)|second failed (?:try|attempt)|failed (?:twice|two times))\b',
                          r'\bticket\b', rf'\bstops?\b{CLAUSE}\basks?\b{CLAUSE}\buser\b', NEXT_TAKES_THE_TURN],
                         'no rule stops and asks the user after 2 failed tries on one ticket and passes the merge turn on')
        self.assert_rule([r'\bafter 2 failed tries\b',
                          r'\bthe user(?:’s|\'s) answer sets that ticket(?:’s|\'s) failed tries back to 0, so the next message carries 0\b'],
                         'no rule sets the failed tries of a ticket back to 0 with the user’s answer')

    def test_a_behaviour_ui_check_with_stop_before_merge_runs_at_the_merge_turn_and_not_in_verify(self):
        build = self.blocks((PLUGIN / 'skills' / 'build' / 'SKILL.md',))
        self.assert_rule([r'\bwith "stop before Merge", that behaviour UI check does not run in Verify\b',
                          r'\bit runs at the merge turn, after any tip merge and before its merge\b',
                          r'\bnot met is one failed try: fix, delta round, touched tests, build verify --green on new tip, new check\b',
                          r'\bit writes no ticket proof line\b'],
                         'no build rule moves the UI check of a behaviour ticket to its merge turn under "stop before Merge"', build)
        self.assert_rule([r'\. After any UI fix, ticket red --changed if a Red: test changed, before the delta round\b'],
                         'no build rule runs ticket red --changed after a UI fix with and without "stop before Merge"', build)
        self.assert_rule([r'\bwithout "stop before Merge", on a behaviour ticket with UI ACs, run it with step 2\b'],
                         'build step 4 still runs the behaviour UI check in Verify under "stop before Merge"', build)
        self.assert_rule([r'\bwithout "stop before Merge", step 4(?:’s|\'s) behaviour ui_check runs at the same time\b'],
                         'build step 2 still runs the behaviour UI check in Verify under "stop before Merge"', build)
        self.assert_rule([r'\ba behaviour UI check runs at the turn too, even with the tip in the branch\b'],
                         'no RUNS.md rule gives the behaviour UI check its merge turn', self.blocks((ConductSkillTest.RUNS,)))

    def test_an_inline_resume_runs_the_behaviour_ui_check_even_with_a_green_line(self):
        self.assert_rule([r'\bGreen: only if it names the current ticket tip\b',
                          r'\ban inline resume of a behaviour UI ticket still runs Verify step 4(?:’s|\'s) ui_check\b'],
                         'no build Start rule runs the behaviour UI check on an inline resume that skips Verify',
                         self.blocks((PLUGIN / 'skills' / 'build' / 'SKILL.md',)))

    def test_a_ticket_that_the_gate_holds_back_is_not_started_and_conduct_asks_the_user_at_once(self):
        self.assert_rule([r'\bticket gate\b', r'\bexit 1 does not start it\b', r'\bname the printed reason and ask the user at once\b',
                          r'\ba stopped ticket \(RUNS\.md item 4\)'],
                         'no SKILL.md rule names the reason and asks the user when ticket gate exits 1', self.blocks((self.CONDUCT,)))

    def test_an_inline_build_of_an_existing_ticket_branch_first_takes_in_the_integration_tip(self):
        self.assert_rule([r'\bbefore an inline build \(items 1 to 3\) on an existing ticket branch, merge the integration tip '
                          r'into it in <wt> as in build(?:’s|\'s) Merge step 3 \(without Reviewed:, skip its round and verify: '
                          r'build runs them later\)'],
                         'no RUNNER.md rule merges the integration tip into an existing ticket branch before an inline build',
                         self.blocks((BuildRunnerTest.RUNNER_DOC,)))

    def test_the_conflict_merge_round_of_a_red_test_after_a_clean_tip_merge_names_the_fix_commit_and_its_files(self):
        self.assert_rule([r'\bconflict-merge round\b',
                          r'\bafter a clean tip merge with a red test, name the fix commit and its files\b'],
                         'no delta-rounds.md rule names what a round reviews when a clean tip merge left a red test',
                         self.blocks((PLUGIN / 'skills' / 'review' / 'delta-rounds.md',)))

    def test_each_file_name_of_the_other_tickets_git_log_is_single_quoted_and_a_quote_in_a_name_asks(self):
        self.assert_rule([r'\blog --first-parent\b', r'\beach of <files> goes single-quoted as git printed it\b',
                          r'\ba name with \' or shown quoted stops and asks the user\b'],
                         'no RUNS.md rule quotes the file names of the git log call', self.blocks((ConductSkillTest.RUNS,)))
        self.assert_rule([r'\bgit -C <wt> -c core\.quotePath=false merge-tree --write-tree --name-only\b'],
                         'no RUNS.md rule keeps git from escaping a non-ASCII name', self.blocks((ConductSkillTest.RUNS,)))

    def test_a_look_ticket_gets_its_ui_check_at_its_merge_turn_on_its_branch_after_the_tip_merge_and_before_its_merge(self):
        self.assert_rule(LOOK_AT_THE_MERGE_TURN, 'no conduct rule puts the UI check of a look ticket at its merge turn, on its '
                                                 'branch, after the tip merge and before its own merge')
        self.assert_rule([*LOOK_AT_THE_MERGE_TURN, r'\balso with the tip already in the branch\b'],
                         'no conduct rule runs the check also when the tip was already in the branch')

    def test_an_unmet_look_check_is_one_failed_try_fixed_by_the_same_agent_with_a_delta_round_and_the_touched_tests(self):
        unmet, failed = r'\b(?:not met|unmet)\b', r'\b(?:one|a) failed try\b'
        self.assert_rule([r'\blook\b', rf'(?:{unmet}{CLAUSE}\b(?:is|counts as) {failed}|{failed}{CLAUSE}{unmet})',
                          r'\b(?:same (?:agent|runner|implementer)|(?:that|its) (?:ticket(?:’s|\'s) )?(?:agent|runner))\b',
                          r'\bdelta round\b', r'\btouched tests\b'],
                         'no rule counts an unmet look check as one failed try, fixed by the same agent with a delta round and the touched tests')

    def test_the_finish_checks_every_look_ac_again(self):
        finish, every = r'\b(?:finish|step 19)\b', r'\b(?:every|all|each) look ACs?\b'
        self.assert_rule([rf'(?:{finish}{CLAUSE}{every}|{every}{CLAUSE}{finish})', r'\b(?:again|final tip)\b'],
                         'no rule checks every look AC again at the finish')

    def test_a_look_check_that_cannot_judge_or_does_not_finish_stops_the_ticket_and_the_next_ready_one_takes_the_turn(self):
        self.assert_rule([rf'(?:\blook\b|{UI_CHECK_WORD})', r'\b(?:cannot|can not) (?:be )?judged?\b',
                          r'\b(?:(?:do(?:es)? not|never) (?:finish|end|complete)\w*|unfinished|not finished)\b',
                          r'(?:\bstops?\b[^.;]*\bquestion\b|\bquestion\b[^.;]*\bstops?\b)', NEXT_TAKES_THE_TURN],
                         'no rule stops the ticket with a question for a look check that cannot judge or does not finish, and passes the turn on')

    def test_a_done_ticket_with_an_old_wave_proof_gets_its_ui_check_before_any_new_ticket_starts(self):
        start = r'\bbefore (?:any|a|the next) (?:new |next )?ticket (?:is )?starts?\b'
        self.assert_rule([r'Proof: look wave', r'\bticket show\b', r'\bdone\b',
                          rf'(?:{UI_CHECK_WORD}{CLAUSE}{start}|{start}{CLAUSE}{UI_CHECK_WORD}'
                          rf'|\bno (?:new )?ticket starts?\b{CLAUSE}\b(?:until|before)\b{CLAUSE}{UI_CHECK_WORD})'],
                         'no rule runs the UI check of a done ticket with Proof: look wave <n>, read from ticket show, before any new ticket starts')

    def test_the_ticket_worktree_is_removed_after_the_merge_turns_work_and_before_build_enters_at_merge(self):
        work = rf'(?:\bmerge turn\b|{UI_CHECK_WORD})'
        self.assert_rule([r'\bworktree remove\b',
                          rf'(?:\b(?:after|once)\b{CLAUSE}{work}{CLAUSE}\bremove\b|\bremove\w*\b{CLAUSE}\b(?:after|once)\b{CLAUSE}{work})',
                          r'(?:\bworktree remove\b.*\benter at Merge\b|\bremove\w*\b[^;]*\bbefore\b[^.;]*\b(?:enter|anomaly:build|build)'
                          r'|\bbefore\b[^.;]*\b(?:enters? at Merge|anomaly:build)\b.*\bworktree remove\b)'],
                         'no rule removes the ticket worktree after the merge turn\'s work and before build enters at Merge')


class LookDocTest(RuleDocsCase):
    """LOOK.md: the look check at the merge turn and at the finish, and no wave."""

    def look_blocks(self):
        self.assertTrue(self.LOOK.is_file(), 'skills/conduct/LOOK.md is missing')
        return self.blocks((self.LOOK,))

    def assert_look(self, patterns, message):
        self.assert_rule(patterns, message, self.look_blocks())

    def test_the_skill_points_to_look_md_in_run_and_once_in_finish(self):
        self.assertTrue(self.LOOK.is_file(), 'skills/conduct/LOOK.md is missing')
        fields, body = frontmatter.split(self.CONDUCT.read_text(encoding='utf-8'))
        self.assertNotIn(self.LOOK.name, ' '.join(str(value) for value in fields.values()))
        run = body.split('\n## Run', 1)[1].split('\n## ', 1)[0]
        for heading, section in (('Run', run), ('Finish', self.FINISH.read_text(encoding='utf-8'))):
            named = [line for line in section.splitlines() if self.LOOK.name in line]
            with self.subTest(section=heading):
                self.assertEqual(len(named), 1, f'{heading} does not name LOOK.md on one line')
                self.assertRegex(named[0], r'\blook\b')

    def test_waves_md_is_gone_and_no_skill_or_agent_text_names_it_or_holds_the_wave_call(self):
        self.assertFalse((self.CONDUCT.parent / 'WAVES.md').exists(), 'skills/conduct/WAVES.md is still there')
        files = [*(PLUGIN / 'skills').rglob('*.md'), *(PLUGIN / 'agents').glob('*.md')]
        for gone in ('WAVES.md', '--wave', 'proof/wave-', 'wave-<n>-look'):
            with self.subTest(gone=gone):
                self.assertEqual([path.relative_to(PLUGIN).as_posix() for path in files if gone in path.read_text(encoding='utf-8')], [])

    def test_the_check_gets_the_absolute_report_path_and_the_explore_and_references_paths_when_they_exist(self):
        self.assert_look([r'\bpass\b', r'\babsolute\b', r'<unit>/proof/<[^>]+>-look\.md', r'explore\.md', r'references\.md',
                          r'\b(?:when|if)\b[^.;]*\bexists?\b'],
                         'no LOOK.md rule passes the absolute report path and the explore.md and references.md paths when they exist')
        self.assert_look([r'\bscreenshots?\b', r'<unit>/proof/<[^>]+>-look/'], 'no LOOK.md rule names the screenshot folder beside the report')

    def test_the_dev_server_starts_before_the_check_and_stops_after_it(self):
        self.assert_look([r'(?:\bstart\w*\b[^.;]*\bdev server\b[^.;]*\bbefore\b|\bbefore\b[^.;]*\bstart\w*\b[^.;]*\bdev server\b'
                          r'|\bdev server\b[^.;]*\bstarted\b[^.;]*\bbefore\b)',
                          r'(?:\bstop\w* (?:it|the (?:dev )?server)\b[^.;]*\bafter\b|\bafter\b[^.;]*\bstop\w* (?:it|the (?:dev )?server)\b'
                          r'|\bstopped after\b)'],
                         'no LOOK.md rule starts the dev server before the check and stops it after it')

    def test_the_ticket_takes_the_relative_report_path_only_when_every_look_ac_is_met_and_the_call_parses(self):
        every = r'\b(?:every|all|each) look ACs?\b'
        self.assert_look([r'ticket proof \S+ look \.anomaly/\S*proof/\S*look\.md', r'\brelative\b',
                          rf'(?:\bonly\b{CLAUSE}{every}{CLAUSE}\bmet\b|{every}{CLAUSE}\bmet\b{CLAUSE}\bonly\b)'],
                         'no LOOK.md rule writes the relative report path only when every look AC of the report is met')
        text = self.LOOK.read_text(encoding='utf-8')
        calls = [' '.join(call.split()) for call in re.findall(r'`(?:[^`]*\s)?(ticket proof [^`]+)`', text)]
        self.assertTrue(calls, 'LOOK.md holds no `ticket proof` call')
        parser = cli.build_parser()
        self.assertEqual([call for call in calls if refused(parser, call)], [])

    def test_each_difference_line_is_held_as_a_low_fix_of_lens_look(self):
        held = [r'\bdifference', r'held add', r'\bkind fix\b', r'\blens look\b', r'\bLow\b']
        self.assert_rule(held, 'no LOOK.md rule of the merge turn check holds each difference line with held add, kind fix, lens look, Low',
                         [block for block in self.look_blocks() if 'finish report' not in block.lower()])
        self.assert_rule([*held, r'\beach difference line is held once\b',
                          r'\bby conduct in item 5, by the ticket\'s agent with asks: at finish, else by item 6\b'],
                         'no LOOK.md rule says who holds each difference line, once, with and without asks: at finish',
                         self.look_blocks())
        self.assert_look([*held, r'\bfinish\b', r'FINISH\.md',
                          r'--ticket the highest-numbered done ticket that lists that look AC\b'],
                         'no LOOK.md rule holds each finish difference line with held add, kind fix, lens look, Low, pointing to FINISH.md')
        self.assert_look([r'\bdifference', r'held close', r'\bfixed\b', r'(?:--dropped\b[^.;]*\bask\b|\bask\b[^.;]*--dropped\b)'],
                         'no LOOK.md rule ends each finish difference line with held close, fixed, or --dropped when held as ask')

    def test_an_old_proof_fix_round_merges_then_gets_a_warm_delta_round_one_verify_and_a_new_check(self):
        self.assert_look([r'\bmerged --no-ff\b.*\bThen anomaly:review delta\b[^;]*\bwarm\b[^;]*\bone command verify\b[^;]*\ba new check\b'],
                         'no LOOK.md rule orders the fix round as merge, warm delta review, one command verify, new check')

    def test_the_old_proof_check_stands_in_step_2_before_finish_and_any_start(self):
        start = self.CONDUCT.read_text(encoding='utf-8').split('\n## Start', 1)[1].split('\n## ', 1)[0]
        step = next(block for block in rule_sentences(start.replace('`', '')) if block.startswith('Run frontier'))
        self.assertRegex(step, r'(?i)\bbefore Finish or any start\b[^;]*?\bcheck old proofs \(LOOK\.md item 5\).*\bgo to Finish\b')

    def test_the_finish_check_runs_on_the_final_tip_with_its_own_report_and_screenshot_folder(self):
        self.assert_look([UI_CHECK_WORD, r'\bfinal tip\b', r'<unit>/proof/finish-look\.md', r'<unit>/proof/finish-look/'],
                         'no LOOK.md rule runs the finish check on the final tip with proof/finish-look.md and proof/finish-look/')

    def test_a_look_ac_not_met_in_the_finish_report_stops_as_a_red_verify(self):
        self.assert_look([r'\bfinish report\b', r'\bnot met\b', r'\bstop', r'\bred verify\b'],
                         'no LOOK.md rule stops the finish when its report has a look AC not met')

    def test_the_finish_shows_the_final_screenshot_set_to_the_user_once_by_look_ac_id_before_ship(self):
        self.assert_look([r'\bshow\b[^.;]*\buser\b', r'\bscreenshot', r'\bonce\b', r'\bbefore\b[^.;]*anomaly:ship',
                          r'proof/finish-look', r'\blook\b', r'\bAC id\b'],
                         'no LOOK.md rule shows the user the finish screenshot set once, before anomaly:ship, labelled by look AC id')

    def test_the_finish_points_to_look_md_before_the_ship_step(self):
        finish = ' '.join(self.FINISH.read_text(encoding='utf-8').split())
        pointer, ship = finish.find(self.LOOK.name), finish.find('`anomaly:ship`')
        self.assertGreater(pointer, -1, 'Finish does not point to LOOK.md')
        self.assertGreater(ship, -1, 'Finish has no `anomaly:ship` step')
        self.assertLess(pointer, ship, 'the screenshot pointer comes after `anomaly:ship`')

    def test_the_kickoff_text_names_the_open_wave_proofs_and_reads_look_md_before_any_ticket_starts(self):
        lines = ConductSkillTest.KICKOFF.read_text(encoding='utf-8').splitlines()
        before = r'(?i)\bbefore (?:(?:any|a|the first|the next) (?:new )?ticket (?:is )?starts?|starting (?:any|a) ticket)\b'
        self.assertTrue(any(re.search(r'(?i)\bopen wave proofs?\b', line) and self.LOOK.name in line and re.search(before, line)
                            for line in lines),
                        'KICKOFF.md has no line that names the open wave proofs and LOOK.md before any ticket starts')


class BuildRunnerTest(unittest.TestCase):
    """Autopilot-runner ticket 04 (AC-3 to AC-7, AC-57, D-2, D-4, D-5, D-22, D-39, D-40, D-59 and their Amended lines): the
    runner agent's text, conduct's Run step and the briefs a runner sends. The tools line (AC-1) is in SkillFileTest. Short
    phrases only, with backticks and line breaks folded away, so the wording around them stays free."""
    RUNNER = PLUGIN / 'agents' / 'runner.md'
    CONDUCT = PLUGIN / 'skills' / 'conduct' / 'SKILL.md'
    RUNNER_DOC = PLUGIN / 'skills' / 'conduct' / 'RUNNER.md'
    BRIEFS = {'build/BRIEFS.md': PLUGIN / 'skills' / 'build' / 'BRIEFS.md', 'build/TEST-WRITER.md': PLUGIN / 'skills' / 'build' / 'TEST-WRITER.md',
              'build/UI-CHECK.md': PLUGIN / 'skills' / 'build' / 'UI-CHECK.md', 'review/BRIEFS.md': PLUGIN / 'skills' / 'review' / 'BRIEFS.md'}

    def test_the_conduct_runner_doc_exists(self):
        self.assertTrue(self.RUNNER_DOC.is_file(), 'skills/conduct/RUNNER.md is missing')

    def test_conduct_treats_a_runners_user_approved_as_true_only_after_a_real_ask_and_answer_in_the_session(self):
        """AC-35, D-12 row 11: one RUNNER.md sentence names the claim words, the real ask and answer, and the session."""
        text = self.RUNNER_DOC.read_text(encoding='utf-8').replace('`', '')
        assert_one_sentence(self, rule_sentences(text), [r'user approved', r'(?i)\bonly after\b', r'(?i)\breal ask\b', r'(?i)\banswer\b',
                                                         r'(?i)\bsession\b'],
                            'no RUNNER.md sentence trusts a runner\'s "user approved" only after a real ask and answer in the session')
        assert_one_sentence(self, rule_sentences(text), [r'(?i)\bno ask\b', r'(?i)\bputs it to the user\b', r'(?i)\bbefore it passes the change on to a reviewer or the ticket\b'],
                            'no RUNNER.md sentence puts an unasked approval to the user before it passes the change on to a reviewer or the ticket')

    def test_the_conduct_call_list_holds_conduct_next_with_json_and_the_context_estimate(self):
        """Autopilot-runner ticket 05, AC-23 (D-14): the CLI calls list names the call once; its own code is ticket 03's."""
        calls = [line for line in self.CONDUCT.read_text(encoding='utf-8').splitlines()
                 if line.startswith(f'{constants.CLI_COMMAND} ') and ' conduct next ' in line]
        self.assertEqual(len(calls), 1, 'the CLI calls list has no single `conduct next` line')
        for token in ('<unit>', '--json', '--context <estimate>'):
            with self.subTest(token=token):
                self.assertIn(token, calls[0])


class BytePlanTest(unittest.TestCase):
    """Autopilot-runner ticket 09 (AC-29, AC-30, AC-55, D-18, D-46, D-65 and their Amended lines): the caps script that
    `command byte_caps` runs, slice's byte plan and the implementer brief's byte-cap stop. The `command byte_caps` port is in
    test_ports.py. The class sits at the end of the file and imports locally.
    Short phrases only, with backticks and line breaks folded away, so the wording around them stays free."""
    ROOT = PLUGIN.parent.parent
    SCRIPT = PLUGIN / 'tests' / 'byte_caps.py'
    SOURCE = Path(__file__).resolve()
    BRIEFS = PLUGIN / 'skills' / 'build' / 'BRIEFS.md'
    SLICE = PLUGIN / 'skills' / 'slice' / 'SKILL.md'
    CAP_DICTS = ('BUILD_DOCS', 'DOC_BUDGETS', 'SKILL_CAPS')   # the removed per-file cap constants that were not named *_MAX_BYTES; none may come back

    def script_rows(self):
        """[(path, cap, size)] of the caps script run as `python <script>` from the repository root, the way the repo layer runs it."""
        import subprocess
        import sys
        self.assertTrue(self.SCRIPT.is_file(), 'tests/byte_caps.py is missing')
        done = subprocess.run([sys.executable, str(self.SCRIPT)], cwd=self.ROOT, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.strip(), 'tests/byte_caps.py prints no line')
        rows = []
        for line in done.stdout.splitlines():
            match = re.fullmatch(r'(\S+) (\d+) (\d+)', line)
            self.assertIsNotNone(match, f'not a `<path> <cap> <size>` line: {line!r}')
            rows.append((match[1], int(match[2]), int(match[3])))
        return rows

    def on_disk(self, path):
        """The file a script path names, relative to the repository root only: a path in any other form fails."""
        found = self.ROOT / path
        self.assertTrue(found.is_file(), f'the script names no file under the repository root: {path}')
        return found

    def cap_constants(self):
        """{(class, name): [caps]} of every cap constant any test class of this file defines, read from the source so a new
        one is found by itself. A constant that only points at another one (`X = Other.X`) is left out: it has no value of its own."""
        import ast
        found = {}
        for cls in (node for node in ast.parse(self.SOURCE.read_text(encoding='utf-8')).body if isinstance(node, ast.ClassDef)):
            for stmt in cls.body:
                if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)):
                    continue
                name = stmt.targets[0].id
                if (name.endswith('_MAX_BYTES') or name in self.CAP_DICTS) and not isinstance(stmt.value, (ast.Name, ast.Attribute)):
                    value = getattr(globals()[cls.name], name)
                    found[cls.name, name] = list(value.values()) if isinstance(value, dict) else [value]
        return found

    def test_the_caps_script_prints_one_path_cap_size_line_per_capped_file_with_the_size_the_file_has_on_disk(self):
        """AC-55, D-65: integers for the cap and the size; the size is the file's bytes; a cap is derived from the actor budgets (ADR-0050)."""
        rows = self.script_rows()
        for path, cap, size in rows:
            with self.subTest(path=path):
                self.assertEqual(size, self.on_disk(path).stat().st_size)
                self.assertGreater(cap, 0)
        by_path = {self.on_disk(path).resolve(): cap for path, cap, _ in rows}
        self.assertEqual(len(by_path), len(rows), 'a file has more than one line')

    def test_no_size_check_of_this_file_caps_a_single_file(self):
        """AC-9, and AC-55's inline-cap rule (the Amended line of 2026-10-23) in its new form: a per-file cap, named or inline, is a cap the actor
        budgets do not hold, so no `assertLessEqual(<path>.stat().st_size, <cap>)` is left; the size check is the actor budget test of SkillFileTest."""
        import ast
        per_file = []
        for node in ast.walk(ast.parse(self.SOURCE.read_text(encoding='utf-8'))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'assertLessEqual' and len(node.args) >= 2
                    and any(isinstance(part, ast.Attribute) and part.attr == 'st_size' for part in ast.walk(node.args[0]))):
                per_file.append(node.lineno)
        self.assertEqual(per_file, [], f'per-file size checks, move each budget into SkillFileTest.ACTOR_BUDGETS: lines {per_file}')

    def test_the_implementer_brief_keeps_its_byte_cap_stop_for_a_file_whose_raise_approved_at_slice_is_not_enough(self):
        """AC-30, D-18: the never-cut line itself is pinned in SkillFileTest; one sentence of BRIEFS.md also says the stop stays
        when the raise approved at slice is not enough (the words `slice`, `raise`, `not enough` and `D-n`, matched in lower case)."""
        assert_one_sentence(self, rule_sentences(self.BRIEFS.read_text(encoding='utf-8').replace('`', '')), [r'slice', r'raise', r'not enough', r'D-n'],
                            'no sentence of BRIEFS.md says the byte-cap stop stays when a raise approved at slice is not enough', re.IGNORECASE)

    ACTORS = ('main', 'runner', 'reviewer', 'implementer', 'fix', 'ui-check', 'helpers')

    def budgets(self):
        """SkillFileTest.ACTOR_BUDGETS: {actor: {'files': [Path, ...], 'budget': int}}, the one table of the actor budgets (ADR-0050, D-15)."""
        table = getattr(SkillFileTest, 'ACTOR_BUDGETS', None)
        self.assertIsNotNone(table, 'SkillFileTest has no ACTOR_BUDGETS table')
        return table

    def summed(self, entry):
        self.assertEqual([str(path) for path in entry['files'] if not Path(path).is_file()], [], 'listed files are missing')
        return sum(Path(path).stat().st_size for path in entry['files'])

    def test_one_table_lists_the_seven_actors_with_their_files_and_a_budget_at_or_above_the_summed_size_and_no_per_file_cap_constant_is_left(self):
        """AC-9, D-15 and their Amended lines of 2026-10-27: each budget is at or above the summed size; the 10% rule is how the numbers are set, not checked against live sizes."""
        table = self.budgets()
        self.assertEqual(set(table), set(self.ACTORS))
        for actor, entry in table.items():
            with self.subTest(actor=actor):
                self.assertTrue(entry['files'], f'{actor} loads no file')
                for path in entry['files']:
                    self.assertTrue(Path(path).is_file(), f'{actor}: no such file {path}')
                total = self.summed(entry)
                self.assertGreaterEqual(entry['budget'], total, f'{actor}: budget is below the summed size {total}')
        self.assertEqual(self.cap_constants(), {}, 'per-file cap constants are left')

    def test_a_file_that_grows_past_its_actors_budget_fails_a_check_whose_message_names_the_actor_the_budget_the_new_sum_and_the_bytes_over(self):
        """AC-10: the budget of `main` is set 7 bytes under today's sum, as if a file had grown by that much."""
        table = self.budgets()
        check = 'test_every_actor_stays_within_its_budget'
        ok = unittest.TestResult()
        SkillFileTest(check).run(ok)
        self.assertTrue(ok.wasSuccessful(), f'the check fails on the files as they are: {ok.failures + ok.errors}')
        total, over = self.summed(table['main']), 7
        tight = {**table, 'main': {**table['main'], 'budget': total - over}}
        with mock.patch.object(SkillFileTest, 'ACTOR_BUDGETS', tight):
            result = unittest.TestResult()
            SkillFileTest(check).run(result)
        self.assertEqual(result.errors, [])
        text = '\n'.join(message for _, message in result.failures)
        for token in (r'\bmain\b', rf'\b{total - over}\b', rf'\b{total}\b', rf'\b{over}\b'):
            with self.subTest(token=token):
                self.assertRegex(text, token)

    def test_the_caps_script_cap_of_a_budgeted_file_is_its_size_plus_the_smallest_headroom_of_the_actors_that_load_it(self):
        """AC-11, D-23: one entry per budgeted file and no other; the headroom of an actor is its budget minus its summed size."""
        table = self.budgets()
        want = {}
        for entry in table.values():
            room = entry['budget'] - self.summed(entry)
            for path in entry['files']:
                path = Path(path).resolve()
                want[path] = min(room, want.get(path, room))
        from tests import byte_caps
        have = byte_caps.caps()
        self.assertEqual(sorted(map(str, have)), sorted(map(str, want)))
        for path, room in want.items():
            with self.subTest(path=path.name):
                self.assertEqual(have[path], path.stat().st_size + room)


class ParallelRunnersTest(unittest.TestCase):
    """One runner per ticket: the runners' worktree and merge rules in RUNS.md, build's `stop before Merge` entry and
    agents/runner.md. Short phrases, matched in lower case with backticks and line breaks folded away, so the wording
    around them stays free."""
    RUNS = ConductSkillTest.RUNS
    BUILD = PLUGIN / 'skills' / 'build' / 'SKILL.md'
    RUNNER = BuildRunnerTest.RUNNER
    RUNNER_DOC = BuildRunnerTest.RUNNER_DOC
    STOP = 'stop before merge'
    NO_MERGE = r'\b(?:no merge|without merging|does not merge|not merge[d]?|never merges?|no merging)\b'

    def items(self, path):
        """The rule sentences of a doc, lower-cased, backticks removed."""
        self.assertTrue(path.is_file(), f'{path.relative_to(PLUGIN).as_posix()} is missing')
        return rule_sentences(path.read_text(encoding='utf-8').replace('`', '').lower())

    def assert_item(self, items, message, *patterns):
        """Fails with `message` unless one rule sentence of `items` matches every pattern."""
        assert_one_sentence(self, items, patterns, message)

    def test_each_ticket_gets_one_runner_in_its_own_worktree_told_stop_before_merge(self):
        """One block names the `anomaly:runner`, one per ticket, the worktree and "stop before Merge"."""
        self.assert_item(self.items(self.RUNS), 'no sentence gives each ticket one anomaly:runner in its worktree, told "stop before Merge"',
                         r'anomaly:runner', r'\bone\b', r'\bticket', r'worktree|<path>', self.STOP)

    def test_conduct_merges_the_waiting_branches_one_at_a_time_each_after_check_pre_merge_through_builds_merge_step(self):
        """The one-at-a-time rule, `check pre-merge` and build's Merge step."""
        items = self.items(self.RUNS)
        self.assert_item(items, 'no sentence merges the waiting branches one at a time', r'enter at merge', r'one (?:branch |ticket )?at a time')
        self.assert_item(items, 'no sentence runs check pre-merge through build\'s Merge step', r'anomaly:build', r'enter at merge', r'check pre-merge')

    def test_a_merge_conflict_goes_back_to_that_tickets_runner_by_agent_id(self):
        """ADR-0055: a step says a conflict is sent back to the ticket's runner by agent ID (with fresh fallback)."""
        self.assert_item(self.items(self.RUNS), 'no sentence sends a merge conflict back to the ticket runner by agent ID',
                         r'conflict', r'agent id', r'runner', r'subagent_resume',
                         r'to a fresh runner when false \(writable: worktrees — no: by agent id, skill\.md step 9\)')

    def test_a_leftover_ticket_branch_or_worktree_is_reused(self):
        self.assert_item(self.items(self.RUNS), 'no sentence reuses a leftover ticket branch or worktree',
                         r'ticket branch', r'worktree', r'\bleft\b|leftover', r'\breused?\b')

    def test_command_install_runs_once_in_each_ticket_worktree(self):
        self.assert_item(self.items(self.RUNS), 'no sentence runs command install once in each ticket worktree',
                         r'command install', r'\bonce in each\b|\bonce per\b|\bin each\b[^.;]*\bonce\b')

    def test_a_merged_tickets_worktree_is_removed_never_the_integration_one_and_a_locked_folder_is_retried_once(self):
        items = self.items(self.RUNS)
        self.assert_item(items, 'no sentence removes the ticket worktree and never <wt>', r'git -c <main> worktree remove', r'never <wt>')
        self.assert_item(items, 'no sentence retries a locked folder once and stops', r'locked', r'retry once', r'worktree list', r'\bstop\b')

    def test_each_merge_is_followed_by_a_push_and_a_ci_watch(self):
        self.assert_item(self.items(self.RUNS), 'no sentence pushes and watches CI after each merge',
                         r'\bpush\w*\b[^.;]*\bafter (?:each|every) merge\b|\bafter (?:each|every) merge\b[^.;]*\bpush', r'\bci\b')

    def test_the_runner_builds_and_runs_a_conflict_round_in_its_own_worktree_not_the_integration_one(self):
        items = self.items(self.RUNNER)
        self.assertEqual([item for item in items if re.search(r'with <wt> as the checkout|merge step 3 round in <wt>', item)], [],
                         'runner.md still builds or fixes a conflict in the integration worktree')
        self.assert_item(items, 'runner.md does not hand build its own worktree as the checkout', r'run anomaly:build',
                         r'\bworktree\b[^.;]*\bas the checkout\b|\bcheckout\b[^.;]*\byour (?:own )?worktree\b')

    def test_the_runner_defines_one_failed_try_stops_after_2_and_hands_back_the_tries_with_those_sent(self):
        self.assert_item(self.items(self.RUNNER), 'no runner.md block defines a failed try, stops after 2 and hands back the tries',
                         r'\bfailed try: a tip merge whose conflict or test fix does not end green, or a ui or look check not met\b',
                         r'\bafter 2, or such a check that cannot judge or does not finish\b',
                         r'\bafter 2\b[^.;]*\bhand back stop: <question>', r'\bhand back the new tip with the failed tries\b',
                         r'\btries and counts include those sent to you\b')

    def test_the_runner_runs_the_look_check_only_at_the_merge_turn(self):
        self.assert_item(self.items(self.RUNNER), 'no runner.md block limits the UI and look checks to the merge turn',
                         r'\bmerge step 3\b', r'\bthe ui or look check only at the merge turn\b')

    def test_build_has_a_stop_before_merge_entry_that_runs_start_to_verify_and_the_ci_check_then_hands_back_the_branch_tip_without_merging(self):
        """AC-12, D-49: one paragraph of build's SKILL.md, inside or beside the Shared close, says all of it."""
        text = self.BUILD.read_text(encoding='utf-8').replace('`', '')
        close = text.split('## Shared close', 1)[1].split('## Commits', 1)[0]
        sentences = rule_sentences(close)
        assert_one_sentence(self, sentences, [re.escape(self.STOP), r'\bStart\b', r'\bverify\b', r'CI check'],
                            'build has no "stop before Merge" sentence that runs Start to verify and the CI check', re.IGNORECASE)
        assert_one_sentence(self, sentences, [r'\btip\b', r'\bhands? (?:it )?back\b', self.NO_MERGE],
                            'build has no sentence that hands back the branch tip without merging', re.IGNORECASE)
        both = sentences + rule_sentences(merge_close_text(self).replace('`', ''))
        self.assertEqual([s for s in both if re.search(self.STOP, s, re.IGNORECASE) and re.search(r'(?i)\bwave\b', s)], [],
                         'build still ties "stop before Merge" to a wave')
        assert_one_sentence(self, sentences, [re.escape(self.STOP), r'CI check that would stop is reported with the tip',
                                              r'does not stop the hand-back', r'run the CI check on the current integration tip'],
                            'build lets a CI check stop the hand-back at "stop before Merge", or does not run it again at Merge', re.IGNORECASE)

    def test_builds_start_runs_worklog_start_in_step_1_before_ticket_set_status_in_step_5(self):
        """Dogfood finding 1, moved here from ConductSkillTest: the
        build worklog starts before the ticket goes in progress, so the later `worklog add` has a start time. Each runner's
        build runs its own Start."""
        start = self.BUILD.read_text(encoding='utf-8').split('\n## Start', 1)[1].split('\n## ', 1)[0].replace('`', '')
        steps = dict(re.findall(r'(?m)^(\d+)\. (.*)$', start))
        self.assertIn('worklog start', steps.get('1', ''))
        self.assertIn('ticket set-status', steps.get('5', ''))
        self.assertLess(start.index('worklog start'), start.index('ticket set-status'))


class AmendedFactLinesTest(unittest.TestCase):
    """Autopilot-runner ticket 07 (AC-24, AC-25, AC-26, D-17, D-36 and their Amended lines): the feature reviewer labels each
    proposed Amended line `fact` or `decision`; review's main window writes `fact` lines with no question when `amend_facts`
    is `auto`; conduct asks the held `decision` lines in one yes at its next real stop, before step 16's question at
    `fresh_session`. The runner's hand-back of those lines is BuildRunnerTest's. The class sits at the end of the file.
    Short phrases, lower case, backticks and line breaks folded away, so the wording around them stays free."""
    BRIEFS = PLUGIN / 'skills' / 'review' / 'BRIEFS.md'
    CONDUCT = ConductSkillTest.SKILL
    AMENDED = PLUGIN / 'skills' / 'review' / 'AMENDED.md'

    def main_window_text(self):
        """The text from the first `## ` heading that names the main window to the end of BRIEFS.md, whitespace folded."""
        lines = self.BRIEFS.read_text(encoding='utf-8').splitlines()
        start = next((i for i, line in enumerate(lines) if line.startswith('## ') and 'main window' in line.lower()), None)
        self.assertIsNotNone(start, 'review BRIEFS.md has no main-window section')
        return ' '.join(' '.join(lines[start:]).split())

    def amended_text(self):
        """Review's AMENDED.md, whitespace folded, backticks kept; fails while it is missing."""
        self.assertTrue(AmendedFactLinesTest.AMENDED.is_file(), 'skills/review/AMENDED.md is missing')
        return ' '.join(AmendedFactLinesTest.AMENDED.read_text(encoding='utf-8').split())

    def test_a_proposed_line_has_each_behaviour_claim_checked_against_the_code_at_its_cites_before_the_yes(self):
        """AC-37, D-12 row 13: one AMENDED.md sentence checks the claims against the code, not only the cites, and fixes a wrong clause."""
        assert_one_sentence(self, rule_sentences(AmendedFactLinesTest.AMENDED.read_text(encoding='utf-8').replace('`', '')),
                            [r'(?i)\bbefore\b[^.;]*\bshown or written\b', r'(?i)\beach behaviour claim\b', r'(?i)\bagainst the code\b',
                             r'(?i)\bnot only the cites\b'],
                            'no AMENDED.md sentence checks each behaviour claim of a proposed line against the code, not only the cites')
        assert_one_sentence(self, rule_sentences(AmendedFactLinesTest.AMENDED.read_text(encoding='utf-8')),
                            [r'(?i)\breword or drop a wrong clause\b', r'(?i)\bbefore the user.s yes\b'],
                            'no AMENDED.md sentence rewords or drops a wrong clause before the yes')

    def test_the_main_window_section_of_briefs_md_points_to_amended_md(self):
        """Ticket 07's review (2026-10-23): BRIEFS.md keeps a pointer; the rules load only at the review's end."""
        self.amended_text()
        self.assertIn('AMENDED.md', self.main_window_text())


class BuildStopsTest(unittest.TestCase):
    """Autopilot-runner ticket 08 (AC-27, AC-28, D-11, D-12, D-47, D-66 and their Amended lines): build's own stops in SKILL.md,
    the `high_cap` stop in Review, the background `command verify` beside the `ui_check` port in Verify, and the `last_ticket`
    answer from `frontier` in Close step 6. The class sits at the end of the file.
    Key words, matched in lower case with backticks and line breaks folded away, so the wording stays free."""
    BUILD = PLUGIN / 'skills' / 'build' / 'SKILL.md'

    def test_verify_starts_command_verify_in_the_background_and_waits_for_its_notice_with_the_tip_still(self):
        """AC-28, D-12; verify-in-background AC-1: by key tokens inside one sentence of build's Verify step."""
        sentences = rule_sentences(self.BUILD.read_text(encoding='utf-8').split('**Verify**', 1)[1].split('**CI check**', 1)[0].replace('`', ''))
        with self.subTest(rule='verify-in-background AC-1: the full verify starts with run_in_background and waits for its notice before ticket verified'):
            assert_one_sentence(self, sentences, [r'command verify', r'run_in_background', r'(?i)\bwaits?\b[^.;]*\bnotice\b', r'before ticket verified'],
                                'Verify: no one sentence starts `command verify` with `run_in_background` and waits for its notice before `ticket verified`')
        with self.subTest(rule='verify-in-background AC-1: the ticket tip does not move while the verify runs'):
            assert_one_sentence(self, sentences, [r'(?i)\btip\b', r'(?i)\b(?:does not|never|not) move\b|\bunchanged\b', r'(?i)\bwhile\b'],
                                'Verify: no one sentence says the ticket tip does not move while the verify runs')

    def test_the_runner_hands_back_waiting_with_the_command_id_of_a_started_verify_and_runs_ui_check_and_the_verify_in_one_message(self):
        """Live probe 2026-10-24, D-57 Amended line; verify-in-background AC-1 and AC-2: by key tokens inside one sentence of runner.md."""
        runner = PLUGIN / 'agents' / 'runner.md'
        self.assertTrue(runner.is_file(), 'agents/runner.md is missing')
        sentences = rule_sentences(runner.read_text(encoding='utf-8').replace('`', ''))
        with self.subTest(rule='audit-2026-12 AC-6: after the start the runner sends waiting: <command id> verify with the host message tool if it has one and ends its turn with no hand-back'):
            assert_one_sentence(self, sentences, [re.escape('waiting: <command id> verify'), r'(?i)\bright after\b', r'(?i)\bmessage tool\b',
                                                  r'(?i)\bif (?:available|it has one)\b', r'(?i)\bno hand-back\b'],
                                'runner.md: no one sentence sends `waiting: <command id> verify` right after the start with the message tool if available and ends the turn with no hand-back')
        with self.subTest(rule='audit-2026-12 AC-6: with no message tool the runner hands the verify waiting line back as before'):
            assert_one_sentence(self, sentences, [re.escape('waiting: <command id> verify'), r'(?i)\b(?:no message tool|else)\b', r'(?i)\bhand(?:s)? (?:back|the line back|that line back)\b'],
                                'runner.md: no one sentence hands `waiting: <command id> verify` back when there is no message tool')
        with self.subTest(rule='audit-2026-12 AC-7: the one-of-four-hand-backs sentence names the verify wait as the one exception'):
            assert_one_sentence(self, sentences, [r'(?i)\bfour hand-backs\b', r'(?i)\bexception\b', r'(?i)\bverify\b'],
                                'runner.md: the sentence that a run ends only with one of the four hand-backs does not name the verify wait as the exception')
        with self.subTest(rule='verify-in-background AC-1: with ui_check the runner starts both in one message and sends or hands back waiting only if the verify has not exited'):
            assert_one_sentence(self, sentences, [r'ui_check', r'(?i)\bone message\b', r'(?i)\bafter ui_check ends\b', r'(?i)\bhas not exited\b'],
                                'runner.md: no one sentence says that with ui_check the runner starts both in one message and sends or hands back waiting after ui_check ends, only if the verify has not exited')
        with self.subTest(rule='verify-in-background AC-2: the foreground rule names build\'s full verify as its one exception'):
            assert_one_sentence(self, sentences, [r'(?i)\bforeground\b', r'(?i)\bseveral in one message\b', r'(?i)\bfull verify\b', r'(?i)\bone exception\b'],
                                'runner.md: the foreground rule does not name build\'s full verify as its one exception')
        with self.subTest(rule='the full verify starts as the plain command with no output redirect'):
            assert_one_sentence(self, sentences, [r'(?i)\bfull verify starts with run_in_background\b', r'(?i)\bplain command\b', r'(?i)\bno output redirect\b'],
                                'runner.md: no one sentence starts the full verify as the plain command with no output redirect')


    FULL_VERIFY_INPUT = r'full verify: at finish'

    def test_the_build_verify_call_lists_green_and_verify_runs_the_touched_tests_under_the_input(self):
        """Lighter-build ticket 06, AC-10, D-15 Amended: the flag is `build verify --green`; with the input the Verify step runs the
        touched tests, starts no `command verify`, and runs `build verify --green`. Without it the tests above stay as today."""
        text = self.BUILD.read_text(encoding='utf-8')
        calls = [line for line in text.splitlines() if line.startswith(constants.CLI_COMMAND + ' build verify')]
        self.assertEqual(len(calls), 2, 'the CLI calls list has no two `build verify` lines')
        self.assertNotIn('--green', calls[0], 'the first `build verify` CLI line lists --green')
        self.assertTrue(calls[1].endswith(' --green'), 'the second `build verify` CLI line does not end with --green')
        verify = text.split('**Verify**', 1)[1].split('**CI check**', 1)[0]
        with self.subTest(rule='AC-10: under the input the Verify step runs the touched tests and starts no `command verify`'):
            assert_one_sentence_of_text(self, verify, [self.FULL_VERIFY_INPUT, r'touched tests', r'\b(?:no|not|never|instead of|without)\b[^.;]*command verify'],
                                        'Verify: no one sentence runs the touched tests and no `command verify` under `full verify: at finish`')
        with self.subTest(rule='AC-10: under the input the Verify step runs `build verify --green`'):
            assert_one_sentence_of_text(self, verify, [self.FULL_VERIFY_INPUT, re.escape('build verify --green')],
                                        'Verify: no one sentence runs `build verify --green` under `full verify: at finish`')
        with self.subTest(rule='AC-10: under the input the Verify text says when step 4\'s `ui_check` runs'):
            assert_one_sentence_of_text(self, verify, [self.FULL_VERIFY_INPUT, r'ui_check'],
                                        'Verify: no one block names `full verify: at finish` and `ui_check`')
        with self.subTest(rule='D-15 Amended: Start step 3 skips a step whose `Green:` line names the current tip too'):
            start = text.split('\n## Start', 1)[1].split('\n## ', 1)[0]
            assert_one_sentence_of_text(self, start, [r'Verified:', r'Green:', r'current ticket tip'],
                                        'Start: no one block names `Verified:`, `Green:` and the current ticket tip')

    def test_each_verify_again_runs_the_touched_tests_under_the_input(self):
        """Lighter-build ticket 06, AC-11, D-17: after a real failure's fix (Verify), after a conflict merge (Merge step 3), and after
        an unmet `look` or `measure` criterion (ROUTES.md), the verify again is the touched tests, not `command verify`."""
        text = self.BUILD.read_text(encoding='utf-8')
        verify = text.split('**Verify**', 1)[1].split('**CI check**', 1)[0]
        merge = build_step_three(self, text)
        routes = (PLUGIN / 'skills' / 'build' / 'ROUTES.md').read_text(encoding='utf-8')
        not_full = r'\b(?:no|not|never|instead of|without)\b[^.;]*command verify'
        with self.subTest(rule='AC-11: after the fix of a real failure'):
            assert_one_sentence_of_text(self, verify, [r'verify again', self.FULL_VERIFY_INPUT, r'touched tests', not_full],
                                        'Verify: no one sentence makes the verify again after a real failure the touched tests under the input')
        with self.subTest(rule='AC-11: after a conflict merge'):
            assert_one_sentence_of_text(self, merge, [r'conflict', r'\bverify\b', self.FULL_VERIFY_INPUT, r'touched tests', not_full,
                                                                  re.escape('build verify --green')],
                                        'Merge step 3: no one sentence makes the verify after a conflict merge the touched tests and `build verify --green` under the input')
        with self.subTest(rule='AC-11: after an unmet look or measure criterion'):
            assert_one_sentence_of_text(self, routes, [r'\blook\b', r'\bmeasure\b', r'verify again', self.FULL_VERIFY_INPUT, r'touched tests', not_full],
                                        'ROUTES.md: no one sentence makes the verify again after an unmet look or measure AC the touched tests under the input')

    def test_the_wide_tests_rule_runs_the_touched_tests_only_when_unset_and_counts_no_start_or_a_timeout_as_red(self):
        assert_one_sentence_of_text(self, self.BUILD.read_text(encoding='utf-8'),
                                    [r'command wide_tests', r'\b(?:unset|unresolved)\b', r'\btouched tests only\b|\bonly the touched tests\b',
                                     r'\b(?:cannot|does not) start\b', r'\b10 minutes\b', r'\bred\b'],
                                    'build SKILL.md: no one paragraph, bullet or step says `command wide_tests` unset runs the '
                                    'touched tests only, and no start or more than 10 minutes counts as red')

    def merge_step(self):
        return build_step_three(self, self.BUILD.read_text(encoding='utf-8'))

    def test_a_standalone_build_runs_command_verify_after_the_tip_merge_and_before_build_verify(self):
        assert_one_sentence_of_text(self, self.merge_step(),
                                    [r'\bconflict\b.*\bmerges the integration tip into its branch\b.*(?<!not )(?<!never )'
                                     r'\bruns? command verify\b[^.;]*\bbuild verify\b[^.;]*\bnew tip\b'],
                                    'Merge step 3: no rule runs `command verify` after the tip merge and before `build verify`')

    def test_at_a_merge_turn_that_misses_the_tip_the_implementer_merges_it_tests_and_hands_back(self):
        assert_one_sentence_of_text(self, self.merge_step(),
                                    [rf'\bmerge turn\b{CLAUSE}\bmisses the tip\b{CLAUSE}\bimplementer merges the integration tip '
                                     r'into its branch[;,] (?:then )?runs? the touched tests and command wide_tests\b.*'
                                     r'\bstop before Merge\b[^.;]*\bhand back the new tip\b'],
                                    'Merge step 3: no rule merges a missing tip at the merge turn, runs the touched tests and '
                                    '`command wide_tests` and hands back the new tip')

    def test_an_unmet_look_ac_is_one_failed_try_with_red_changed_before_the_delta_round_and_a_finish_recheck(self):
        routes = (PLUGIN / 'skills' / 'build' / 'ROUTES.md').read_text(encoding='utf-8')
        assert_one_sentence_of_text(self, routes,
                                    [r'\bnot met\b', r'\bfirst implementer fixes it\b', r'\bfor look: one failed try\b',
                                     r'\bbefore the delta round, ticket red --changed with the reason when a test file of the Red: '
                                     r'line differs from the one at the Red: commit, whoever changed it\b',
                                     r'\bthe finish checks every look AC again\b'],
                                    'ROUTES.md: no one bullet says an unmet look AC is one failed try, with `ticket red --changed` '
                                    'before the delta round and a finish re-check')

    def test_the_verify_step_that_runs_the_ui_check_port_sends_look_acs_to_routes(self):
        verify = self.BUILD.read_text(encoding='utf-8').split('**Verify**', 1)[1].split('**CI check**', 1)[0]
        assert_one_sentence_of_text(self, verify, [r'\brun the ui_check port\b', r'\brun it with step 2\. look ACs: ROUTES\.md\.'],
                                    'Verify: the step that runs the `ui_check` port does not send `look` ACs to ROUTES.md')

    def test_close_passes_suites_zero_under_the_input(self):
        """Lighter-build ticket 06, AC-12, D-23: a ticket closed under the input gets `full suites 0` in its Metrics line."""
        text = merge_close_text(self)
        self.assertIn('\n**Close**', text, 'MERGE-CLOSE.md has no Close section')
        close = text.split('\n**Close**', 1)[1]
        assert_one_sentence_of_text(self, close, [self.FULL_VERIFY_INPUT, re.escape('--suites 0')],
                                    'Close: no one sentence passes `--suites 0` under `full verify: at finish`')

    def test_finish_step_19_orders_the_steps_of_a_red_finish_run(self):
        """Lighter-build ticket 07, AC-13, AC-14, AC-15, AC-21, D-9 Amended, D-11 and its Amended line, D-18: what step 19 of
        FINISH.md does when its full run is red, and the observe candidate the finish names."""
        finish = (PLUGIN / 'skills' / 'conduct' / 'FINISH.md').read_text(encoding='utf-8')
        step = next((block for block in rule_sentences(finish.replace('`', '')) if re.match(r'(?i)one full command verify\b', block)), '')
        with self.subTest(rule='AC-13: a failing test file is re-run alone once; green is a flake for --open, red a real failure'):
            assert_one_sentence_of_text(self, step, [r'red full run', r're-run', r'\balone\b', r'\bonce\b', r'\bgreen\b', r'flake, held the same way', r'\bred\b', r'real failure', r'counts as green'],
                                        'FINISH.md step 19: no one sentence re-runs a failing test file alone once, green a flake for held add, red a real failure')
        with self.subTest(rule='AC-14: a real failure goes to one implementer on the finish fix branch with no search'):
            assert_one_sentence_of_text(self, step, [r'real failure', r'failure output', r'\bone implementer\b', r'finish fix branch', r'\bno search\b'],
                                        'FINISH.md step 19: no one sentence gives one implementer the failure output to fix on the finish fix branch with no search')
        with self.subTest(rule='AC-14: only a run still red after the fix searches the ticket merge commits, halving, and briefs the next fix'):
            assert_one_sentence_of_text(self, step, [r'still red', r'ticket merge commits', r'integration branch', r'\bhalving\b', r'next fix'],
                                        'FINISH.md step 19: no one sentence searches the ticket merge commits only when still red, halving the range, and briefs the next fix')
        with self.subTest(rule='AC-21: after a fix merges, a delta review and a second full verify; mr reviewed and mr verified only after both pass'):
            assert_one_sentence_of_text(self, step, [r'\bdelta review\b', r'full verify', r'new tip', r'mr reviewed', r'mr verified', r'only after both'],
                                        'FINISH.md step 19: no one sentence writes mr reviewed and mr verified only after a delta review and a second full verify on the new tip')
        with self.subTest(rule='AC-15, D-9 Amended: the finish names a red finish run as an observe candidate'):
            assert_one_sentence_of_text(self, finish, [r'red finish run', r'observe candidate'],
                                        'FINISH.md: no one sentence names a red finish run as an observe candidate')
        with self.subTest(rule='Amended: when step 19 runs a delta round, the lens tally of step 18 waits for it'):
            first_block = re.compile(r'(?i)one fix branch off the tip\b')
            step_18 = next((block for block in rule_sentences(finish.replace('`', '')) if first_block.match(block)), '')
            assert_one_sentence_of_text(self, step_18, [r'step 19', r'delta round', r'tally', r'\bwaits\b'],
                                        'FINISH.md step 18: no one sentence says the lens tally waits for the delta round step 19 runs')


class FinishFixesTest(unittest.TestCase):
    """Autopilot-runner finish fixes (2026-10-23): the skill and agent text the cumulative review and the tickets' `Open:` items
    asked for. The class sits at the end of the file. Key words, matched in lower case with
    backticks and line breaks folded away, so the wording stays free."""

    def test_the_test_writer_brief_keeps_its_byte_cap_stop_when_the_raise_in_the_slice_byte_cap_d_n_is_not_enough(self):
        """Ticket 09's Restates line, docs pass: TEST-WRITER.md says what BRIEFS.md says (BytePlanTest pins BRIEFS.md)."""
        sentences = rule_sentences((PLUGIN / 'skills' / 'build' / 'TEST-WRITER.md').read_text(encoding='utf-8').replace('`', ''))
        assert_one_sentence(self, sentences, [r'slice', r'raise', r'not enough', r'D-n'],
                            'no sentence of TEST-WRITER.md says the byte-cap stop stays when the raise in the slice D-n is not enough', re.IGNORECASE)


class ApprovedRulesInBriefsTest(unittest.TestCase):
    """Autopilot-followups ticket 02 (AC-1 to AC-4, D-3, D-4): the two build briefs and the runner's `waiting:` hand-back. Each
    rule is checked by key words inside one sentence of `rule_sentences`, backticks removed, so the wording stays free. The
    class sits at the end of the file."""
    BRIEFS = {'BRIEFS.md': BuildRunnerTest.BRIEFS['build/BRIEFS.md'], 'TEST-WRITER.md': BuildRunnerTest.BRIEFS['build/TEST-WRITER.md']}

    def sentences(self, path):
        self.assertTrue(path.is_file(), f'{path.relative_to(PLUGIN).as_posix()} is missing')
        return rule_sentences(path.read_text(encoding='utf-8').replace('`', ''))

    def assert_sentence(self, sentences, patterns, message):
        assert_one_sentence(self, sentences, patterns, message, re.IGNORECASE)

    def test_each_brief_tells_its_filler_that_a_hint_quotes_an_ac_or_d_n_and_a_hint_with_none_becomes_a_stop_question(self):
        """AC-1 (BRIEFS.md) and AC-3 (TEST-WRITER.md, for the one who fills it), D-3 (Amended): a hint beyond the ticket, in
        the brief or in a follow-up, quotes the AC, D-n, Amended line or review finding it serves; a hint with none of these
        is not sent but becomes a question to the user (a `stop:` question in a runner)."""
        for name, path in self.BRIEFS.items():
            sentences = self.sentences(path)
            with self.subTest(brief=name, rule='a hint quotes the AC, D-n, Amended line or review finding it serves'):
                self.assert_sentence(sentences, (r'\bhint\b', r'\bquotes?\b', r'\bAC\b(?!-)', r'\bD-n\b', r'\bAmended\b', r'\breview finding\b'),
                                     f'no sentence of {name} says a hint quotes the AC, D-n, Amended line or review finding it serves')
            with self.subTest(brief=name, rule='the rule holds in a follow-up too'):
                self.assert_sentence(sentences, (r'\bhint\b', r'\bfollow-up\b'), f'no sentence of {name} says the hint rule holds in a follow-up')
            with self.subTest(brief=name, rule='a hint with none of these is a question to the user, a stop: question in a runner'):
                self.assert_sentence(sentences, (r'\bhint\b', r'\bnone of these\b', r'\bnot sent\b', r'\bquestion\b', r'\bto the user\b', r'\bstop:'),
                                     f'no sentence of {name} makes a hint with none of these a question to the user '
                                     f'(a `stop:` question in a runner) that is not sent')

    def test_each_brief_tells_its_agent_that_a_behaviour_no_ac_d_n_or_amended_line_states_is_reported_not_written(self):
        """AC-2 (BRIEFS.md, the implementer) and AC-3 (TEST-WRITER.md, the test writer), D-3: a behaviour no AC, D-n or Amended
        line states is not written but reported as an open question."""
        for name, path in self.BRIEFS.items():
            with self.subTest(brief=name):
                self.assert_sentence(self.sentences(path), (r'\bbehaviou?r\b', r'\bAC\b(?!-)', r'\bD-n\b', r'\bAmended\b', r'\bnot written\b|\bnever write\b|\bdo not write\b',
                                                           r'\breport', r'\bopen question'),
                                     f'no sentence of {name} says a behaviour no AC, D-n or Amended line states is not written but reported as an open question')

    def test_the_build_brief_forbids_shell_edits_by_name_even_to_a_scratch_file(self):
        """Plugin-hardening ticket 11, AC-30 (D-12 row 5): the Edit or Write line names `sed -i`, a heredoc and redirection, not even to a scratch file."""
        self.assert_sentence(self.sentences(self.BRIEFS['BRIEFS.md']), (r'\bEdit or Write\b', r'\bsed -i\b', r'\bheredoc\b', r'\bredirection\b', r'\bscratch file\b'),
                             'no sentence of BRIEFS.md forbids sed -i, a heredoc and redirection, even to a scratch file')

    def test_the_build_brief_tells_its_filler_a_settled_case_names_each_action_and_the_rules_direction(self):
        """Plugin-hardening ticket 11, AC-31 (D-12 row 7): a settled case in the brief names each action and the rule's direction."""
        self.assert_sentence(self.sentences(self.BRIEFS['BRIEFS.md']), (r'\bsettled case\b', r'\beach action\b', r'\bdirection\b'),
                             'no sentence of BRIEFS.md says a settled case names each action and the rule\'s direction')

    def test_the_build_brief_makes_a_fix_brief_name_the_test_for_each_new_branch_check_or_clause(self):
        """Plugin-hardening ticket 11, AC-32 (D-12 row 8): a fix brief names the test that covers each new branch, check or clause."""
        self.assert_sentence(self.sentences(self.BRIEFS['BRIEFS.md']), (r'\bfix brief\b', r'\bnames? the test\b', r'\bnew branch\b', r'\bcheck\b', r'\bclause\b'),
                             'no sentence of BRIEFS.md says a fix brief names the test for each new branch, check or clause')

    def test_the_build_brief_puts_the_partial_staging_recipe_in_every_fix_brief_inside_a_worktree_or_not(self):
        """Plugin-hardening ticket 11, AC-40 (D-12 row 16): every fix brief carries the partial-staging recipe (patch file, `git apply --cached`, `git diff --cached`)."""
        self.assert_sentence(self.sentences(self.BRIEFS['BRIEFS.md']),
                             (r'\bevery fix brief\b', r'\bpartial-staging\b', r'\bworktree or not\b', r'\bpatch file\b', r'\bWrite tool\b', r'\bgit apply --cached\b', r'\bgit diff --cached\b'),
                             'no sentence of BRIEFS.md puts the partial-staging recipe (patch file, git apply --cached, git diff --cached) in every fix brief, in a worktree or not')

    def test_the_build_brief_forbids_debug_leftovers_in_the_final_diff(self):
        """Plugin-hardening ticket 11, AC-41 (D-12 row 17): no debug leftovers in the final diff."""
        self.assert_sentence(self.sentences(self.BRIEFS['BRIEFS.md']), (r'\bdebug leftovers\b', r'\bfinal diff\b'),
                             'no sentence of BRIEFS.md forbids debug leftovers in the final diff')

    def test_the_build_brief_has_the_implementer_ask_mirror_or_improve_on_a_bad_existing_pattern(self):
        """Plugin-hardening ticket 11, AC-50 (D-12 row 26): on a bad existing pattern the implementer asks "mirror or improve?" as an open question instead of copying it."""
        self.assert_sentence(self.sentences(self.BRIEFS['BRIEFS.md']), (r'\bbad existing pattern\b', r'\bmirror or improve\b', r'\bopen question\b', r'\bcopy'),
                             'no sentence of BRIEFS.md has the implementer ask "mirror or improve?" on a bad existing pattern instead of copying it')

    def test_the_runner_sends_each_agent_one_follow_up_per_round_with_every_fix_known_never_one_per_line(self):
        """AC-4, D-4: in the runner's `waiting:` hand-back text, each agent gets at most one follow-up per round that carries
        every fix known at that point, never one follow-up per line."""
        runner = BuildRunnerTest.RUNNER
        self.assertTrue(runner.is_file(), 'agents/runner.md is missing')
        bullet = next((line for line in runner.read_text(encoding='utf-8').replace('`', '').splitlines() if line.startswith('- **waiting:')), '')
        self.assertTrue(bullet, 'runner.md has no waiting: hand-back bullet')
        self.assert_sentence(rule_sentences(bullet), (r'\b(?:each|every) agent\b', r'\bone follow-up\b', r'\bround\b', r'\bevery fix\b', r'\bper line\b'),
                             'no sentence of the runner\'s waiting: bullet says each agent gets one follow-up per round with every fix known, never one per line')

    def test_the_build_brief_first_paragraph_sends_a_finding_whose_fix_adds_an_unstated_behaviour_to_the_user_not_a_fixer(self):
        """Audit-2026-12 ticket 02, AC-17 (D-7): in the first paragraph, a review finding whose fix adds or changes a behaviour no
        AC, D-n or Amended line states is not sent to a fixer: it becomes a question to the user (a `stop:` question in a
        runner), fixed after the answer, and the answer is written as an Amended line."""
        paragraph = next((s for s in self.sentences(self.BRIEFS['BRIEFS.md']) if s.startswith('Loaded at dispatch')), '')
        self.assertTrue(paragraph, 'BRIEFS.md has no first paragraph starting "Loaded at dispatch"')
        self.assert_sentence([paragraph], (r'\bfinding whose fix\b', r'\badds? or changes?\b', r'\bbehaviou?r\b', r'\bAC\b(?!-)', r'\bD-n\b', r'\bAmended\b',
                                           r'\bnot sent to a fixer\b.*\bquestion to the user\b.*\bstop:', r'\bafter the answer\b.*\bAmended line\b'),
                             'the first paragraph of BRIEFS.md does not say a finding whose fix adds or changes an unstated behaviour is not sent to a fixer '
                             'but becomes a question to the user, fixed after the answer, with the answer written as an Amended line')

    def test_the_build_brief_ticket_bullet_tells_the_docs_ac_implementer_to_link_the_owner_of_a_fact_and_never_copy_it(self):
        """Audit-2026-12 ticket 02, AC-18 (D-8): the Ticket bullet tells the implementer of a `docs` AC to link the owner of a
        fact and never copy it: a value, name, path or rule that code or another doc owns is cited by path."""
        bullet = next((s for s in self.sentences(self.BRIEFS['BRIEFS.md']) if s.startswith('Ticket:')), '')
        self.assertTrue(bullet, 'BRIEFS.md has no Ticket: bullet')
        self.assert_sentence([bullet], (r'\bdocs AC\b', r'\blink\b', r'\bowner\b', r'\bnever cop(?:y|ies)\b', r'\bvalue\b', r'\bname\b', r'\bpath\b', r'\brule\b',
                                        r'\bcode\b', r'\banother doc\b', r'\bcited by path\b'),
                             'the Ticket bullet of BRIEFS.md does not tell the implementer of a docs AC to link the owner of a fact and never copy it '
                             '(a value, name, path or rule that code or another doc owns is cited by path)')

    def test_the_build_brief_defines_touched_tests_as_changed_or_added_files_plus_test_files_naming_a_changed_file(self):
        """Audit-2026-12 ticket 02, AC-19 (D-9, T-1): touched tests are the test files the agent changed or added, plus every
        test file that names a file the agent changed, found by a grep of the test folder for each changed file's name; a
        changed skill, agent or doc file counts."""
        self.assert_sentence(self.sentences(self.BRIEFS['BRIEFS.md']),
                             (r'\btouched tests\b', r'\bchanged or added\b', r'\bnames? a file\b', r'\bgrep\b', r'\btest folder\b', r'\bfile.s name\b',
                              r'\bskill\b', r'\bagent\b', r'\bdoc\b', r'\bcounts?\b'),
                             'no block of BRIEFS.md defines touched tests: the test files the agent changed or added plus every test file that names a changed '
                             "file, found by a grep of the test folder for each changed file's name; a changed skill, agent or doc file counts")

    def test_the_build_briefs_carry_the_evidence_lines_and_the_tracker_id_line(self):
        """ADR-0095: BRIEFS.md holds the four evidence lines and TEST-WRITER.md its break line; both hold the tracker-id line.
        Each of these rules is checked by key words inside one block. BRIEFS.md also ends with the four `Fix round: ` bullets,
        checked word for word and in order."""
        tracker = ('the tracker id line', (r'\btracker id\b', r'\bADR id\b'))
        wanted = {
            'BRIEFS.md': (
                ('the search-first line', (r'\bsearch\b', r'\bexisting one\b')),
                ('the break line', (r'\b(?:code change|break)\b', r'\bfail', r'\bsleep\b')),
                ('the re-read line', (r're-read', r'\bname\b', r'\bcomment\b', r'\bdocstring\b', r'\btrue\b')),
                ('the limit line', (r'\bcode you add or change\b', r'\blimit\b', r'\bexternal\b', r'\bexplicit result\b', r'\bopen question\b')),
                tracker),
            'TEST-WRITER.md': (
                ('the break line', (r'\bbreak\b', r'\bfail again\b', r'\bsleep\b')),
                ('the hand-back break clause', (r'\beach test with\b', r'\bbreak\b', r'\bfail again\b', r'\brun count\b')),
                tracker),
        }
        for name, rules in wanted.items():
            sentences = self.sentences(self.BRIEFS[name])
            for rule, patterns in rules:
                with self.subTest(brief=name, rule=rule):
                    self.assert_sentence(sentences, patterns, f'no block of {name} holds {rule}: {", ".join(patterns)}')
        self.assertEqual(self.BRIEFS['BRIEFS.md'].read_text(encoding='utf-8').splitlines()[-4:], [
            '- Fix round: Make the smallest change that fixes the finding. In a comment, docstring, doc or test title, first try to delete or shorten the wrong claim. Add a new claim only when the finding asks for it.',
            '- Fix round: Write a number of cases, or a word such as "only", "always", "never", "every" or "alone", only after you checked each case in the code. Otherwise leave it out.',
            '- Fix round: For each test you add or change, look for one wrong version of the code that the test still accepts. When you find one, make the test stricter.',
            '- Fix round: Before the commit, read your whole diff once as a reviewer would, and correct what you find.',
        ], 'BRIEFS.md does not end with the four Fix round bullets')

    def test_the_three_editing_agents_say_the_dispatch_is_the_go_ahead_to_edit_what_the_brief_names_and_no_more(self):
        """ADR-0095: agents/implement.md, fix.md and test-writer.md each hold, as one bullet under `## How you work`, the
        go-ahead line: the dispatch is the go-ahead to edit what the brief names, not approval for anything else."""
        for name in ('implement', 'fix', 'test-writer'):
            with self.subTest(agent=name):
                path = PLUGIN / 'agents' / f'{name}.md'
                self.assertTrue(path.is_file(), f'agents/{name}.md is missing')
                _, sep, section = path.read_text(encoding='utf-8').partition('\n## How you work')
                self.assertTrue(sep, f'agents/{name}.md has no How you work section')
                self.assert_sentence(rule_sentences(section.replace('`', '')), (r'\bgo-ahead\b', r'\bbrief names\b', r'\bnot approval\b', r'\bCLAUDE\.md\b', r'\bhook\b'),
                                     f'no bullet of agents/{name}.md under How you work says the dispatch is the go-ahead to edit what the brief names, not approval for more')


class CalibrateUsageSkillTest(unittest.TestCase):
    """Judge ticket 03 (AC-19): the weekly steps of the calibrate skill (section 1) run `calibrate usage` and ask the
    user for the `/usage` percentage. Key words inside one sentence of `rule_sentences`, backticks removed."""
    SKILL = PLUGIN / 'skills' / 'calibrate' / 'SKILL.md'

    def test_section_1_runs_calibrate_usage_and_asks_the_user_for_the_usage_percentage(self):
        text = self.SKILL.read_text(encoding='utf-8').replace('`', '')
        section = text.split('## 1. Fresh numbers and the digest', 1)[1].split('\n## ', 1)[0]
        assert_one_sentence(self, rule_sentences(section), (r'\bcalibrate usage\b', r'\bask\b', r'/usage\b', r'\bpercent'),
                            'no sentence of calibrate SKILL.md section 1 runs calibrate usage and asks the user for the /usage percentage',
                            re.IGNORECASE)

    def test_the_housekeeping_explains_a_decision_from_zero_and_gives_the_reason_for_the_pick(self):
        """Loop-skill rules ticket 14, AC-26, D-35."""
        assert_explains_before_a_decision(self, self.SKILL.read_text(encoding='utf-8'))


class CalibrateAlarmSkillTest(unittest.TestCase):
    """Sighting-guard-alarm ticket 04 (AC-17): the quality alarms rule of the calibrate skill, key words inside one
    sentence of `rule_sentences`, backticks removed."""
    SKILL = PLUGIN / 'skills' / 'calibrate' / 'SKILL.md'

    def test_one_rule_sentence_shows_alarm_lines_asks_which_experiments_to_revert_and_runs_decide_alarm(self):
        """Sighting-guard-alarm ticket 04 (AC-17): one sentence holds `→ alarm`, the which-named-experiments-to-revert
        question, that none is a valid answer, and `decide --alarm`."""
        text = self.SKILL.read_text(encoding='utf-8').replace('`', '')
        assert_one_sentence(self, rule_sentences(text), (r'→ alarm', r'\bwhich\b[^.;]*\bexperiments?\b[^.;]*\brevert', r'\bnone\b[^.;]*\bvalid\b', r'\bdecide --alarm\b'),
                            'no sentence of calibrate SKILL.md holds → alarm, the which-experiments-to-revert question, none as a valid answer and decide --alarm',
                            re.IGNORECASE)


class PluginFixReviewerCheckTest(unittest.TestCase):
    """The check of a reviewer text change before its merge: one `rule_sentences` block of PLUGIN-FIX.md, backticks
    removed, key words bound to their own clause."""
    DOC = PLUGIN / 'skills' / 'calibrate' / 'PLUGIN-FIX.md'

    def test_a_reviewer_text_change_is_benched_before_its_merge_and_a_lost_capped_or_refused_set_blocks_it(self):
        capped = r'\b(?:capped or refused|refused or capped)\b'
        assert_one_sentence_of_text(self, self.DOC.read_text(encoding='utf-8'), (
            r'\breviewer agent file\b',
            r"\b(?:review skill(?:’s|'s)? text|text of the review skill)\b",
            rf'\bbefore\b{CLAUSE}\bmerg\w*{CLAUSE}\banomaly bench run --all --runs 3\b',
            rf'--plugin <dir>{CLAUSE}\bchanged plugin\b{CLAUSE}\bbefore the change\b',
            rf'\bcompare\b{CLAUSE}\beach set\b{CLAUSE}\blast scored run\b{CLAUSE}\bfrom before the change\b',
            rf'(?:\bmore than (?:1|one) planted defect lost\b|\blos(?:es?|ing) more than (?:1|one) planted defect\b)'
            rf'{CLAUSE}\bblocks? the merge\b',
            rf'(?:(?:\bso does\b|\bblocks?\b){CLAUSE}{capped}|{capped}{CLAUSE}\bblocks?\b){CLAUSE}\buntil\b{CLAUSE}\brun again\b',
            rf'\bno scored run from before the change\b{CLAUSE}\bfirst\b{CLAUSE}\bplugin from before the change\b'),
            'no block of PLUGIN-FIX.md says: before the merge of a reviewer text change, bench all sets, compare them with '
            'the last scored run and block on a lost, capped or refused set')

    def test_a_code_or_security_agent_change_runs_the_holdout_set_once_after_the_dev_check_and_can_block_the_merge(self):
        agent = (r'\b(?:code(?: reviewer| agent)? (?:or|and)(?: the)? security|security(?: reviewer| agent)? '
                 r'(?:or|and)(?: the)? code)(?: reviewer)? agents?\b')
        each = (r'(?:\bset of (?:each|every) (?:changed agent|agent (?:that|you) changed)\b'
                r'|\b(?:each|every) changed agent(?:’s|\'s)? (?:own )?(?:holdout )?set\b'
                r'|\b(?:per|for (?:each|every)) changed agent\b)')
        capped = r'\b(?:capped or (?:a )?refused|refused or (?:a )?capped)\b'
        assert_one_sentence_of_text(self, self.DOC.read_text(encoding='utf-8'), (
            r'\bbefore\b[^.;]{0,20}\bmerg\w*',
            rf'(?:\bchang\w+\b{CLAUSE}{agent}|{agent}{CLAUSE}\bchang\w+\b)',
            r'\bafter (?:the |that )?dev(?:[- ]sets?)?\b',
            r'\bbench run --holdout <set> --runs 3 --plugin <(?:changed|new)[ -](?:plugin )?dir> '
            r'--before <(?:old|base|before)[ -](?:plugin )?dir>',
            rf'(?:\bonce\b{CLAUSE}{each}|{each}{CLAUSE}\bonce\b)',
            rf'(?:\bmore than (?:1|one) (?:planted )?(?:lost defect|defect lost)\b'
            rf'|\blos(?:es?|ing|t) more than (?:1|one) (?:planted )?defect\b) blocks? the merge\b',
            rf'(?:\bso does a (?:set with (?:a )?)?{capped}|{capped} runs? (?:also )?blocks?\b)',
            rf'{capped}{CLAUSE}\buntil\b{CLAUSE}\b(?:r[ua]ns? again|(?:is |has been )?(?:run again|re-?r[ua]n))\b'),
            'no block of PLUGIN-FIX.md says: before the merge of a change to the code or security agent, after the dev '
            'check, run the holdout set of each changed agent once and block on lost defects or a capped or refused run')

    def test_a_holdout_set_is_never_read_to_tune_and_only_the_user_opens_a_plant(self):
        assert_one_sentence_of_text(self, self.DOC.read_text(encoding='utf-8'), (
            r'(?:\b(?:never|do not) (?:read|open)\b[^.;]*\bholdout sets?\b[^.;]*\b(?:saved|raw|kept) answers?\b[^.;]*\btun\w+'
            r'|\bto tune\b[^.;]*\b(?:never|do not) (?:read|open)\b[^.;]*\bholdout sets?\b[^.;]*\b(?:saved|raw|kept) answers?\b)',
            rf'(?:\b(?:after a failed holdout|a failed holdout|(?:when|if|after) (?:a|the) holdout(?: run)? fails)\b{CLAUSE}'
            rf'\bplants (?:stay|remain) closed\b'
            rf'|\bplants (?:stay|remain) closed\b{CLAUSE}\b(?:failed holdout|holdout(?: run)? fails)\b)',
            r'(?:\bonly the (?:user|owner) (?:may|can) open (?:one|a plant|it)\b'
            r'|\b(?:opened only|only be opened) by the (?:user|owner)\b)',
            r'\bopen\w*\b(?: one| a plant| it)?, which (?:then )?moves (?:in)?to the dev set and is replaced before the next holdout run\b'),
            'no block of PLUGIN-FIX.md says: never read a holdout set or its saved answers to tune, the plants stay closed '
            'after a failed holdout, and an opened one moves to the dev set and is replaced')


class DecideSkillTest(unittest.TestCase):
    """Decide ticket 02 (AC-1 to AC-8, AC-10 to AC-14; AC-9 and the lens text are ticket 01's). One rule_sentences check per
    step rule, backticks removed, key words only. The all-skills checks (folder set, CLI-call parse, 250-character
    description) cover the folder through ALLOWED_TOOLS_SKILLS; the file-missing message below is the one a missing
    SKILL.md fails with here."""
    SKILL = PLUGIN / 'skills' / 'decide' / 'SKILL.md'
    RESEARCH = PLUGIN / 'skills' / 'research' / 'SKILL.md'

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/decide/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def one_sentence(self, patterns, message):
        assert_one_sentence_of_text(self, frontmatter.split(self.text())[1], patterns, message)

    def test_the_skill_is_limited_to_the_cli_and_runs_worklog_start_and_add_with_stage_decide(self):
        """AC-13, D-5 (the folder set, the CLI-call parse and the all-skills checks run over the folder once it exists)."""
        text = self.text()
        fields = frontmatter.split(text)[0]
        self.assertEqual(fields.get('name'), 'decide')
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)
        self.assertRegex(text, r'worklog start <unit> decide\b')
        self.assertRegex(text, r'worklog add\b[^\n]*--stage decide\b')

    def test_it_reads_the_adrs_before_it_advises_where_code_lives(self):
        """Loop-skill rules ticket 13, AC-47, D-12 row 23."""
        self.one_sentence((r'\bbefore\b[^.;]*\badvises where code lives\b', r'\breads the ADRs\b'),
                          'no sentence of decide SKILL.md reads the ADRs before it advises where code lives')

    def test_the_scope_dialog_asks_the_real_limit_first_and_before_any_dispatch(self):
        """AC-2, D-2."""
        self.one_sentence((r'\breal limit\b', r'\bfirst\b', r'\btime\b', r'\bmoney\b', r'\bteam\b', r'\breversible\b', r'\bone-way\b'),
                          'no sentence of decide SKILL.md asks the real limit (time, money, team, reversible or one-way) first')
        self.one_sentence((r'\blimit\b', r'\bbefore\b', r'\b(?:dispatch|research|agent)'),
                          'no sentence of decide SKILL.md puts the limit question before any dispatch')

    def test_the_dialog_recommends_full_for_a_hard_to_reverse_choice_or_3_options_else_light_and_the_pick_sets_the_mode(self):
        """AC-3, D-10."""
        self.one_sentence((r'\brecommend', r'\bfull\b', r'\bhard to reverse\b', r'\b(?:3|three) or more\b', r'\blight\b'),
                          'no sentence of decide SKILL.md recommends full for a hard-to-reverse choice or 3 or more options, else light')
        self.one_sentence((r"\b(?:user|their|pick|picks|choice|chooses)\b", r'\bmode\b', r'\b(?:sets|decides|is the mode|becomes)\b'),
                          "no sentence of decide SKILL.md says the user's pick sets the mode")

    def test_before_its_first_write_it_adds_the_anomaly_exclude_line_when_missing(self):
        """AC-4, D-8."""
        self.one_sentence((r'\.anomaly/', r'git rev-parse --git-path info/exclude', r'\bfirst write\b|\bbefore\b', r'\bmissing\b'),
                          'no sentence of decide SKILL.md adds a .anomaly/ line to the info/exclude file when missing, before its first write')

    def test_research_dispatches_survey_agents_in_one_message_one_in_light_mode_one_per_topic_in_full_mode(self):
        """AC-5, D-1, D-10."""
        self.one_sentence((r'anomaly:survey', r'\bsurvey\b[^.]*\brole\b', r'\bparallel\b|\bone message\b'),
                          'no sentence of decide SKILL.md dispatches anomaly:survey agents on the survey role in parallel in one message')
        self.one_sentence((r'\blight\b', r'\b(?:exactly )?(?:1|one)\b', r'\bfull\b', r'\bper topic\b'),
                          'no sentence of decide SKILL.md gives exactly 1 survey agent in light mode and one per topic in full mode')

    def test_each_survey_agent_reads_the_brief_and_writes_only_the_numbered_file_the_brief_gave_its_topic(self):
        """AC-5, D-18, ADR-0055 D-9: the brief gives each topic its file number before the dispatch; survey returns findings for the main session to write."""
        self.one_sentence((r'decide/NN-brief\.md', r'\bread', r'\byou own topic\b', r'\bmain session\b', r'\bwrites? only\b', r'decide/NN-<slug>\.md'),
                          'no sentence of decide SKILL.md has each survey agent read decide/NN-brief.md and return findings so the main session writes only its decide/NN-<slug>.md')
        self.one_sentence((r'\bbrief\b', r'\bfile number\b|\bnumbers?\b', r'\btopic\b', r'\bbefore\b', r'\bdispatch\b'),
                          'no sentence of decide SKILL.md gives each topic its file number in the brief before the dispatch')
        self.one_sentence((r'\blight\b', r'\bone file\b', r'\ball\b', r'\btopic 1\b'),
                          'no sentence of decide SKILL.md gives the one light-mode agent one file for all topics, as topic 1')

    def test_research_is_done_when_every_topic_file_the_brief_named_exists(self):
        """Cumulative review fix: the research step's gate, as research's step 3 has."""
        self.one_sentence((r'\bdone when\b', r'\bevery topic file\b', r'\bbrief\b', r'\bexists\b', r'\bhanded to research\b', r'\bdecision matrix\b'),
                          'no sentence of decide SKILL.md says research is done when every topic file the brief named exists, or, for a topic handed to research, its decision matrix')

    def test_in_full_mode_a_vendor_shaped_question_may_go_to_research_with_one_line_saying_so(self):
        """AC-6, D-6."""
        self.one_sentence((r'\bfull\b', r'\bvendor', r'anomaly:research', r'\b(?:one|1) line\b'),
                          'no sentence of decide SKILL.md hands a vendor-shaped question to anomaly:research in full mode with one line')

    def test_the_main_session_writes_the_draft_before_any_stress_dispatch(self):
        """AC-7."""
        self.one_sentence((r'\bmain session\b', r'decide/NN-draft\.md', r'\bbefore\b', r'\bstress\b'),
                          'no sentence of decide SKILL.md has the main session write decide/NN-draft.md before any stress dispatch')

    def test_stress_dispatches_one_lens_each_redteam_only_in_light_and_all_three_in_parallel_in_full(self):
        """AC-8, D-7, D-11, D-14."""
        self.one_sentence((r'anomaly:stress', r'\bstress\b[^.]*\brole\b', r'\bone lens\b'),
                          'no sentence of decide SKILL.md dispatches anomaly:stress on the stress role with one lens each')
        self.one_sentence((r'\bredteam\b', r'\blight\b', r'\bonly\b'),
                          'no sentence of decide SKILL.md runs only redteam in light mode')
        self.one_sentence((r'\bredteam\b', r'\bpremortem\b', r'\bblindspots\b', r'\bfull\b', r'\bparallel\b'),
                          'no sentence of decide SKILL.md runs redteam, premortem and blindspots in parallel in full mode')

    def test_the_main_session_writes_each_stress_reply_to_its_lens_file_and_the_skill_restates_no_lens_rule(self):
        """AC-8, D-14; the seam ledger: the lens text is owned by agents/stress.md, never restated in the dispatching skill."""
        self.one_sentence((r'\bmain session\b', r'\bwrites?\b', r'\breply\b|\breplies\b', r'decide/NN-stress-<lens>\.md'),
                          'no sentence of decide SKILL.md has the main session write each stress reply to decide/NN-stress-<lens>.md')
        for token in (r'\battacks\b', r'\bsix months\b', r'\bdoes not discuss\b'):
            with self.subTest(token=token):
                self.assertNotRegex(self.text().replace('`', ''), token)

    def test_the_main_session_rereads_each_deciding_claim_and_records_quote_source_and_proven_or_a_correction(self):
        """AC-10, D-3."""
        self.one_sentence((r'\bmain session\b', r'\bre-?read', r'\bclaim', r'\bsource\b'),
                          'no sentence of decide SKILL.md has the main session re-read each deciding claim from its source')
        self.one_sentence((r'\b15 words\b', r'\bsource\b', r'\bProven\b', r'\bcorrection\b', r'decide/NN-verifications\.md'),
                          'no sentence of decide SKILL.md records a quote of at most 15 words, the source and Proven or a correction in decide/NN-verifications.md')

    def test_the_recommendation_file_is_last_and_holds_the_what_changed_table(self):
        """AC-11, D-4."""
        self.one_sentence((r'decide/NN-recommendation\.md', r'\blast\b'),
                          'no sentence of decide SKILL.md names decide/NN-recommendation.md as the last file')
        self.one_sentence((r'\btable\b', r'\bdraft\b', r'\bstress finding', r'\bfinal\b', r'\bflip\b'),
                          'no sentence of decide SKILL.md lists the draft, the stress findings that changed it, the final recommendation and the flip facts as one table')

    def test_the_run_ends_with_one_line_by_how_it_started(self):
        """AC-12, D-9: each ending case is checked in its own bullet or paragraph via rule_sentences."""
        self.one_sentence((r'/anomaly:interview Work unit <unit>',), 'no sentence of decide SKILL.md has the /anomaly:interview Work unit <unit> line')
        self.one_sentence((r'\bIdea: answer Open: <item> from\b',), 'no sentence of decide SKILL.md ends an interview Open: run with Idea: answer Open: <item> from <file>')
        self.one_sentence((r'\bstandalone\b', r'\bhard to reverse\b', r'\bADR\b', r'\binterview\b'),
                          'no sentence of decide SKILL.md ends a standalone hard-to-reverse run with an ADR suggestion through interview')
        self.one_sentence((r'\botherwise\b', r'\b(?:no line|none|no next-step line)\b'),
                          'no sentence of decide SKILL.md ends any other run with no line')

    def test_skill_agents_maps_decide_to_survey_and_stress(self):
        """AC-14 (this ticket's part), D-7: the addenda test names each agent in the skill's files once both exist."""
        self.assertEqual(constants.SKILL_AGENTS.get('decide'), ('survey', 'stress'))


class SkillsCallBundlesTest(unittest.TestCase):
    """Time-levers-ab ticket 02 (AC-8 to AC-12, D-12, D-24, D-36, D-40, D-43 and their Amended lines): the build, review, conduct, RUNNER.md
    and ship DOCS-GATE.md text that calls the bundle commands and the MR 1 command forms. The class sits at the end of the file, so no line above
    it moves (docs cite test_cli.py by line). Key words in one rule sentence each, through `rule_sentences`; CLI-block lines are read as lines."""
    SKILLS = PLUGIN / 'skills'
    BUILD = SKILLS / 'build' / 'SKILL.md'
    MERGE_CLOSE = SKILLS / 'build' / 'MERGE-CLOSE.md'
    REVIEW = SKILLS / 'review' / 'SKILL.md'
    CONDUCT = SKILLS / 'conduct' / 'SKILL.md'
    RUNNER_DOC = SKILLS / 'conduct' / 'RUNNER.md'
    GATE = SKILLS / 'ship' / 'DOCS-GATE.md'

    def text(self, path):
        self.assertTrue(path.is_file(), f'{path.relative_to(PLUGIN).as_posix()} is missing')
        return path.read_text(encoding='utf-8')

    def prose(self, path):
        """The rule sentences of a doc outside its fenced blocks, backticks folded away."""
        return rule_sentences(re.sub(r'(?ms)^```.*?^```', '', self.text(path)).replace('`', ''))

    def cli_lines(self, path, command):
        """The CLI-block lines of a doc that run `command` (the words after the CLI prefix)."""
        prefix = f'{constants.CLI_COMMAND} {command} '
        return [line for line in self.text(path).splitlines() if line.startswith(prefix)]

    def assert_lines(self, path, command, tokens):
        lines = self.cli_lines(path, command)
        self.assertTrue(lines, f'{path.parent.name} has no `{command}` CLI line')
        for token in tokens:
            self.assertTrue(any(token in line for line in lines), f'no `{command}` CLI line of {path.parent.name} shows {token}')

    def test_build_calls_build_start_verify_and_close_and_keeps_the_five_single_calls(self):
        """AC-8, D-12, D-40: the CLI block shows the three bundle forms (Amended 2026-10-26 usage) and no line of the calls they bundle;
        `ticket set-status`, `seams prune`, `seams add`, `ticket red` and `check pre-merge` stay as lines of their own."""
        self.assert_lines(self.BUILD, 'build start', ['--feature'])
        self.assert_lines(self.BUILD, 'build verify', ['--integration'])
        self.assert_lines(self.MERGE_CLOSE, 'build close', ['--feature', '--session', '--branch'])
        for command in ('ticket set-status', 'ticket red', 'check pre-merge'):
            self.assertTrue(self.cli_lines(self.BUILD, command), f'build lost its `{command}` CLI line')
        for command in ('seams prune', 'seams add'):
            self.assertTrue(self.cli_lines(self.MERGE_CLOSE, command), f'build lost its `{command}` CLI line')
        for command in ('worklog start', 'ticket gate', 'ticket verified', 'ticket result', 'lens tally add', 'worklog add'):
            self.assertEqual(self.cli_lines(self.BUILD, command) + self.cli_lines(self.MERGE_CLOSE, command), [],
                             f'build still has a `{command}` CLI line the bundles replace')

    def test_the_build_steps_name_each_bundle_and_the_single_call_that_follows_build_start(self):
        """AC-8, D-40, by key tokens in one sentence each: Start calls `build start`, Verify `build verify`, Close `build close`; a
        sentence keeps `ticket set-status` with `in-progress` as its own call (it also ends Start, so not inside `build start`)."""
        sentences = self.prose(self.BUILD)
        assert_one_sentence(self, sentences, [r'\bbuild start\b'], 'no sentence of build SKILL.md calls `build start`')
        assert_one_sentence(self, sentences, [r'\bbuild verify\b'], 'no sentence of build SKILL.md calls `build verify`')
        assert_one_sentence(self, self.prose(self.MERGE_CLOSE), [r'\bbuild close\b'], 'no sentence of build MERGE-CLOSE.md calls `build close`')
        assert_one_sentence(self, sentences, [r'\bticket set-status\b', r'\bin-progress\b'],
                            'no sentence of build SKILL.md calls `ticket set-status` with in-progress')

    def test_review_calls_review_start_once_and_review_close_once_per_round_with_one_item_per_agent_at_its_last_round(self):
        """AC-9, D-12, D-36: CLI block lines for the two bundles (Amended usage: `review start --feature`, `review close --feature --session`
        with `--item`), none for the calls they bundle; one sentence each for the once-per-round close and the per-agent `--item`."""
        self.assert_lines(self.REVIEW, 'review start', ['--feature'])
        self.assert_lines(self.REVIEW, 'review close', ['--feature', '--session', '--item'])
        for command in ('worklog start', 'ports', 'risk', 'ticket reviewed', 'lens tally add', 'worklog add'):
            self.assertEqual(self.cli_lines(self.REVIEW, command), [], f'review still has a `{command}` CLI line the bundles replace')
        sentences = self.prose(self.REVIEW)
        assert_one_sentence(self, sentences, [r'\breview start\b'], 'no sentence of review SKILL.md calls `review start`')
        assert_one_sentence(self, sentences, [r'\breview close\b', r'(?i)\bonce per round\b|\bonce a round\b|\beach round\b|\bevery round\b'],
                            'no sentence of review SKILL.md calls `review close` once per round')
        assert_one_sentence(self, sentences, [r'--item', r'(?i)\b(?:each|every|per|one)\b[^.;]{0,30}\bagent\b', r'(?i)\blast\b[^.;]*\bround\b'],
                            'no sentence of review SKILL.md gives one `--item` per agent at that agent’s last round')

    def test_conduct_writes_log_lines_that_follow_each_other_in_one_log_add_with_several_texts(self):
        """AC-10, D-24: a `log add` CLI line with two or more quoted texts, and the Report step's sentence for `merge <NN-slug>` and
        `stop <why>` says they go in one `log add`."""
        lines = self.cli_lines(self.CONDUCT, 'log add')
        self.assertTrue(any(len(re.findall(r"'[^']*'", line)) >= 2 for line in lines), 'no conduct `log add` CLI line shows several texts')
        assert_one_sentence(self, self.prose(self.CONDUCT), [r'\blog add\b', r'merge <NN-slug>', r'stop <why>',
                                                              r'(?i)\bone log add\b|\bone call\b|\bseveral texts\b|\btexts\b'],
                            'no sentence of conduct SKILL.md writes `merge <NN-slug>` and `stop <why>` in one `log add` with several texts')

    def test_the_runner_doc_writes_the_candidate_lines_in_one_log_add(self):
        """AC-10, D-24, RUNNER.md half: the sentence of step 6 for the observe candidates puts them in one `log add`."""
        assert_one_sentence(self, self.prose(self.RUNNER_DOC), [r'\blog add\b', r'\bcandidate: <line>', r'(?i)\bone log add\b|\bone call\b|\bseveral texts\b|\btexts\b'],
                            'no sentence of RUNNER.md writes the `candidate: <line>` lines in one `log add` with several texts')

    def test_ship_and_conduct_read_the_ci_watch_failure_lines_on_exit_1_and_call_no_ci_log_after_it(self):
        """AC-11, D-24, by key tokens in one sentence each: the exit 1 sentence names the failure lines; another says no `ci log` call
        follows. Ship's `ci watch` step is DOCS-GATE.md step 7 (Amended 2026-10-26)."""
        for path in (self.CONDUCT, self.GATE):
            with self.subTest(file=path.name):
                sentences = self.prose(path)
                assert_one_sentence(self, sentences, [r'\bfailure lines\b', r'\b1\b'],
                                    f'no sentence of {path.name} reads the failure lines of exit 1')
                assert_one_sentence(self, sentences, [r'(?i)\b(?:no|not|never|without)\b[^.;]{0,30}\bci log\b'],
                                    f'no sentence of {path.name} says no `ci log` call follows')

    def test_build_and_conduct_pass_a_ticket_as_unit_folder_slash_nn(self):
        """AC-12, D-5, D-24 Amended: build names the `<unit folder>/NN` form in a sentence and shows it on the CLI lines that take a ticket;
        conduct shows it (as `<unit folder>/NN` or `<unit>/NN`, its name for the folder) on its `ticket` lines."""
        assert_one_sentence(self, self.prose(self.BUILD), [re.escape('<unit folder>/NN')],
                            'no sentence of build SKILL.md names the `<unit folder>/NN` ticket form')
        for command in ('build start', 'build verify', 'ticket set-status', 'ticket red', 'check pre-merge'):
            self.assert_lines(self.BUILD, command, ['<unit folder>/NN'])
        self.assert_lines(self.MERGE_CLOSE, 'build close', ['<unit folder>/NN'])
        for command in ('ticket show', 'ticket gate', 'ticket amend', 'ticket open'):
            lines = self.cli_lines(self.CONDUCT, command)
            self.assertTrue(lines, f'conduct has no `{command}` CLI line')
            self.assertTrue(all(re.search(r'<unit(?: folder)?>/NN\b', line) for line in lines if '--after' not in line),
                            f'a conduct `{command}` CLI line does not pass the ticket as `<unit folder>/NN`')


class FreshFixerRoutingTest(unittest.TestCase):
    """Cost-levers ticket 05 (AC-16, AC-17, D-25): build's Review step routes a fix round by its findings. Key words in one rule
    sentence each, through `rule_sentences`. AC-15 (the agent file) is in the agents test; AC-18 is docs: no test."""
    BUILD = PLUGIN / 'skills' / 'build' / 'SKILL.md'

    def review_sentences(self):
        text = self.BUILD.read_text(encoding='utf-8').replace('`', '')
        self.assertIn('\n**Review**', text, 'build SKILL.md has no Review step')
        return rule_sentences(text.split('\n**Review**', 1)[1].split('\n**', 1)[0])

    def test_a_fix_round_of_only_low_or_nit_goes_to_a_fresh_fix_agent_on_the_implement_role_and_effort(self):
        """lows-at-ticket: one block names the Low and Nit only round, a fresh anomaly:fix agent, the implement role and effort,
        and BRIEFS.md's fix-round lines; no Review block still sends a Medium to the fresh agent."""
        assert_one_sentence(self, self.review_sentences(),
                            [r'(?i)\bonly Low or Nit findings\b', r'(?i)\bfresh anomaly:fix\b',
                             r'\bimplement role\b|\brole\b[^.;]{0,20}\bimplement\b', r'(?i)\beffort\b', r'BRIEFS\.md', r'(?i)\bfix-round lines\b'],
                            'no Review sentence sends a Low or Nit only fix round to a fresh anomaly:fix on the implement role and effort with BRIEFS.md\'s fix-round lines')
        self.assertEqual([part for s in self.review_sentences() for part in re.split(r'(?<=\.)\s+', s)
                          if re.search(r'\bMedium, Low,? or Nit\b', part) and 'anomaly:fix' in part], [],
                         'a Review sentence still sends a Medium to the fresh anomaly:fix')

    def test_a_fix_round_with_a_blocker_high_or_medium_open_stays_with_the_same_warm_implementer_or_a_fresh_one_without_resume(self):
        """lows-at-ticket: one block names Blocker, High and Medium and keeps the round with the same warm implementer, a fresh
        implementer when `host subagent_resume = false`; the fix-round lines of BRIEFS.md are included for either one."""
        assert_one_sentence(self, self.review_sentences(),
                            [r'Blocker, High or Medium open', r'(?i)\bsame\b', r'(?i)\bwarm\b', r'(?i)\bimplementer\b',
                             r'(?i)fresh implementer', r'host subagent_resume = false',
                             re.escape('subagent_resume = false), with the fix-round lines of [BRIEFS.md](BRIEFS.md) included, until')],
                            'no Review sentence keeps a Blocker, High or Medium fix round with the same warm implementer and the fix-round lines')

    def test_before_the_merge_build_fixes_the_cheap_low_and_nit_findings_on_the_ticket_branch_and_asks_only_about_decisions(self):
        """AC-29, D-12 row 4, ADR-0066: one sentence names the merge, the cheap Low and Nit findings, the ticket branch, delta-round ones
        included, and the ask; no sentence still sends a delta-round finding to Open: as an exception."""
        assert_one_sentence(self, self.review_sentences(),
                            [r'(?i)\bbefore the merge\b', r'(?i)\bfix\b', r'(?i)\bcheap\b', r'\bLow\b', r'\bNit\b', r'(?i)\bticket branch\b',
                             r'(?i)\bdelta round\b', r'(?i)\bincluded\b', r'(?i)\bask only\b', r'(?i)\bdecision\b', r'(?i)without .?asks: at finish'],
                            'no Review sentence fixes the cheap Low and Nit findings before the merge, delta-round ones included, and asks only about decisions')
        exceptions = [s for s in self.review_sentences() if re.search(r'(?i)\b(?:except|unless)\b', s) and re.search(r'delta-rounds', s) and re.search(r'Open:', s)]
        self.assertEqual(exceptions, [], 'a Review sentence still leaves a delta-round Low or Nit open')

    def test_with_asks_at_finish_a_decision_low_nit_or_medium_is_held_add_as_kind_ask_and_every_other_low_or_nit_is_fixed_at_the_ticket(self):
        """lows-at-ticket: the Review step holds the rule word for word, in one block."""
        assert_one_sentence(self, self.review_sentences(),
                            [re.escape("With asks: at finish, a Low, Nit or Medium whose fix needs a decision is recorded with held add, kind ask, "
                                       "and none is asked at the ticket; every other Low and Nit is fixed at the ticket, a delta round's included.")],
                            'no Review sentence holds the asks: at finish rule: a decision Low, Nit or Medium is held add kind ask, every other Low and Nit is fixed at the ticket')
        self.assertEqual([s for s in self.review_sentences() if re.search(r'(?i)needs a decision is asked at the ticket', s)], [],
                         'a Review sentence still asks a decision Low at the ticket')

    def test_no_review_sentence_records_a_low_or_nit_with_held_add_as_kind_fix(self):
        """lows-at-ticket: a Low or Nit is fixed at the ticket, so no Review block records one with `held add`, kind fix."""
        self.assertEqual([s for s in self.review_sentences() if re.search(r'held add', s) and re.search(r'(?i)\bkind\b[^.;]{0,15}\bfix\b', s)], [],
                         'a Review sentence still records a Low or Nit with held add, kind fix')

    def test_with_asks_at_finish_the_unverified_mark_stays_in_problem(self):
        """A finding marked `unverified` keeps that word in `--problem` under the input."""
        assert_one_sentence(self, self.review_sentences(),
                            [r'(?i)asks: at finish', r'(?i)\bunverified\b', r'--problem'],
                            'no Review sentence keeps the unverified mark in --problem under asks: at finish')

    def test_with_asks_at_finish_build_holds_a_flake_as_ask_verify_low_and_the_ticket_open_is_none(self):
        """The Verify step records a flake with `held add` (kind ask, lens verify, severity Low) and no longer sends it to `--open`;
        Close step 3 passes `--open` as `none`."""
        text = (self.BUILD.read_text(encoding='utf-8')).replace('`', '')
        verify = text.split('\n**Verify**', 1)[1].split('\n**', 1)[0]
        assert_one_sentence(self, rule_sentences(verify),
                            [r'(?i)asks: at finish', r'(?i)\bflake\b', r'held add', r'(?i)\bkind\b[^.;]{0,15}\bask\b',
                             r'(?i)\blens\b[^.;]{0,15}\bverify\b', r'\bLow\b'],
                            'no Verify sentence holds a flake with held add, kind ask, lens verify, severity Low, under asks: at finish')
        self.assertEqual([s for s in rule_sentences(verify) if re.search(r'(?i)\bflake\b[^.;]{0,30}--open', s)], [],
                         'a Verify sentence still sends a flake to --open')
        side = merge_close_text(self).replace('`', '')
        self.assertIn('\n**Close**', side, 'MERGE-CLOSE.md has no Close section')
        close = side.split('\n**Close**', 1)[1].split('\n## ', 1)[0]
        assert_one_sentence(self, rule_sentences(close),
                            [r'(?i)asks: at finish', r'--open', r'\bnone\b'],
                            'no Close sentence says --open is none under asks: at finish')

    def test_with_asks_at_finish_build_holds_each_difference_of_its_own_look_report_as_fix_look_low(self):
        """Each difference line of a ticket's own look report is recorded with `held add`, kind fix, lens look, severity Low."""
        text = self.BUILD.read_text(encoding='utf-8').replace('`', '')
        assert_one_sentence(self, rule_sentences(text),
                            [r'(?i)asks: at finish', r'(?i)\blook report\b', r'(?i)\bdifference\b', r'held add',
                             r'(?i)\bkind\b[^.;]{0,15}\bfix\b', r'(?i)\blens\b[^.;]{0,15}\blook\b', r'\bLow\b'],
                            'no build SKILL.md sentence holds each look difference with held add, kind fix, lens look, severity Low, under asks: at finish')

    def test_the_fix_of_a_delta_rounds_lows_and_nits_gets_no_delta_round_and_a_new_reviewed_head(self):
        """ADR-0066: the loop stop lives in build's Review step: that fix runs the touched tests, writes Reviewed: again, no delta round."""
        assert_one_sentence(self, self.review_sentences(),
                            [r'(?i)after any fix round, run a delta round', r'(?i)\bexcept\b', r"(?i)delta round's Lows and Nits",
                             r'(?i)touched tests', r'(?i)ticket reviewed', r'(?i)new head', r'(?i)no delta round',
                             r'(?i)fresh anomaly:fix', r"(?i)ride along with a Medium's fix get its delta round"],
                            'no Review sentence exempts the fix of a delta round\'s Lows and Nits from a delta round, with tests and a new Reviewed: head')

    def test_the_briefs_fix_round_line_gives_the_findings_and_the_ticket_range(self):
        """AC-17: one BRIEFS.md sentence gives a fix round the findings to fix and the `<integration>...<ticket tip>` diff."""
        text = (PLUGIN / 'skills' / 'build' / 'BRIEFS.md').read_text(encoding='utf-8').replace('`', '')
        assert_one_sentence(self, rule_sentences(text), [r'(?i)\bfix round\b', r'(?i)\bfindings\b', re.escape('<integration>...<ticket tip>')],
                            'no BRIEFS.md sentence gives a fix round its findings and the <integration>...<ticket tip> diff')


class BundleStoppedAfterAWriteTest(unittest.TestCase):
    """Time-levers-ab D-36 Amended 2026-10-26 (cumulative review): a `build close` or `review close` that stopped after a step
    that writes is not run again; the skill stops and asks. Key words in one rule sentence, through `rule_sentences`."""
    def test_build_close_step_stops_and_asks_and_never_runs_a_stopped_bundle_again(self):
        text = merge_close_text(self).replace('`', '')
        self.assertIn('\n**Close**', text, 'build MERGE-CLOSE.md has no Close step')
        close = text.split('\n**Close**', 1)[1].split('\n## ', 1)[0]
        assert_one_sentence(self, rule_sentences(close), [r'\bbuild close that stopped\b', r'(?i)\bwrites?\b', r'(?i)\bstop and ask\b',
                                                          r'(?i)\bnever (?:re-?run|run again)\b'],
                            'no Close sentence of build MERGE-CLOSE.md stops and asks, never running again a build close stopped after a step that writes')

    def test_review_close_step_stops_and_asks_and_never_runs_a_stopped_bundle_again(self):
        text = (PLUGIN / 'skills' / 'review' / 'SKILL.md').read_text(encoding='utf-8').replace('`', '')
        self.assertIn('\n## Steps', text, 'review SKILL.md has no Steps section')
        steps = text.split('\n## Steps', 1)[1].split('\n## ', 1)[0]
        assert_one_sentence(self, rule_sentences(steps), [r'\breview close that stopped\b', r'(?i)\bwrites?\b', r'(?i)\bstop and ask\b',
                                                          r'(?i)\bnever (?:re-?run|run again)\b'],
                            'no Steps sentence of review SKILL.md stops and asks, never running again a review close stopped after a step that writes')


class RuleSentencePinsTest(unittest.TestCase):
    """ADR-0049, ticket 02 fix round 1: the rules a CLI reader, a runner, an agent or a stop depends on, each by key tokens
    inside one rule sentence (backticks removed, case folded). A pin that guards phrasing only is not here."""

    def sentences(self, *parts):
        self.assertEqual([part for part in parts if not (PLUGIN / part).is_file()], [], 'missing files')
        text = '\n\n'.join((PLUGIN / part).read_text(encoding='utf-8') for part in parts)
        return rule_sentences(text.replace('`', ''))

    def one(self, sentences, patterns, message):
        assert_one_sentence(self, sentences, patterns, message, re.IGNORECASE)

    def cli_lines(self, part, command):
        prefix = f'{constants.CLI_COMMAND} {command}'
        return [line for line in (PLUGIN / part).read_text(encoding='utf-8').splitlines() if line.startswith(prefix)]

    def test_conduct_step_15_writes_the_fresh_session_log_line_after_the_decision_yes_and_before_step_16s_question(self):
        """`conduct next` reads the `fresh session` line (conduct.FRESH_TEXT)."""
        self.one(self.sentences('skills/conduct/SKILL.md'), [r'log add', r'fresh session', r'\byes\b', r"step 16"],
                 'no conduct sentence writes the fresh session log line after the yes and before step 16')

    def test_conduct_runs_measure_quiet_once_then_prints_the_report_of_conduct_next_with_no_conduct_status_call_and_a_nonzero_exit_stops_nothing(self):
        lines = self.cli_lines('skills/conduct/SKILL.md', 'measure --quiet')
        self.assertEqual(len(lines), 1, lines)
        self.assertEqual(lines[0], f'{constants.CLI_COMMAND} measure --quiet', lines)
        sentences = self.sentences('skills/conduct/SKILL.md')
        self.one(sentences, [r'measure --quiet', r'\bonce\b'], 'no conduct sentence runs measure --quiet once')
        self.one(sentences, [r'nonzero exit', r'neither stops the run'], 'no conduct sentence says a nonzero measure exit stops nothing')
        self.assertEqual(self.cli_lines('skills/conduct/SKILL.md', 'conduct status'), [], 'conduct SKILL.md still has a `conduct status` call (AC-12, D-8)')
        self.assertFalse([s for s in sentences if 'conduct status' in s], 'a conduct sentence names `conduct status` (AC-12, D-8)')
        self.one(sentences, [r'\bprint', r'\breport\b', r'conduct next'], 'no conduct sentence prints the report from conduct next')
        self.one(sentences, [r'report_error', r'worklog add[^.;]*conduct next[^.;]*\bagain\b'],
                 'no conduct sentence runs worklog add, then conduct next again, on report_error (AC-12, D-29)')

    def test_build_stops_at_high_cap_after_two_fix_rounds_and_at_auto_runs_one_more_round_once_then_asks(self):
        sentences = self.sentences('skills/build/SKILL.md')
        self.one(sentences, [r'Blocker, High or Medium', r'2 fix rounds', r'high_cap', r'one more round', r'simpler design'],
                 'no build sentence stops at high_cap after 2 fix rounds with one more round or a simpler design')
        self.one(sentences, [r'\bauto\b', r'once per ticket', r'log add', r'auto: high_cap'], 'no build sentence logs auto: high_cap once per ticket')
        self.one(self.sentences('skills/build/LIGHT-PATH.md'), [r'high_cap', r'last_ticket', r'\bask\b'],
                 'no LIGHT-PATH.md sentence makes high_cap and last_ticket ask on the light path')

    def test_build_close_answers_last_ticket_from_frontier_and_sums_only_for_the_last_review(self):
        sentences = self.sentences('skills/build/MERGE-CLOSE.md')
        self.one(sentences, [r'last ticket', r'\bsession\b', r'last_ticket', r'frontier', r'startable', r'exit 1'],
                 'no build sentence answers last_ticket from the startable tickets of frontier')
        self.one(sentences, [r'log add', r'auto: last_ticket'], 'no build sentence logs auto: last_ticket')
        self.one(sentences, [r'lens tally sum', r'observe apply'], 'no build sentence sums and applies after the close')
        self.one(sentences, [r'only if', r'called you directly', r'auto mode'], 'no build sentence leaves observe auto mode to a direct call')

    def test_a_follow_up_build_resumes_the_same_test_writer_implementer_and_reviewer_by_sendmessage_with_a_full_new_brief(self):
        """AC-45, D-12 row 21: one build sentence names the follow-up build, the three agents, agent ID resume and the full new brief."""
        sentences = rule_sentences((PLUGIN / 'skills' / 'build' / 'SKILL.md').read_text(encoding='utf-8').replace('`', ''))
        assert_one_sentence(self, sentences,
                            [r'later build', r'same session', r'after its close', r'resumes the same test writer, implementer and reviewer', r'by agent ID',
                             r'full new brief', r'not fresh dispatches'],
                            'no build sentence resumes the same test writer, implementer and reviewer by agent ID with a full new brief in a later build',
                            re.IGNORECASE)
        assert_one_sentence(self, sentences, [r'test writer still never implements'], 'no build sentence says the test writer still never implements',
                            re.IGNORECASE)

    def test_every_brief_a_runner_sends_routes_each_answer_through_subagent_handback_and_names_agents_by_agent_id(self):
        for part in ('skills/build/BRIEFS.md', 'skills/build/TEST-WRITER.md', 'skills/build/UI-CHECK.md', 'skills/review/BRIEFS.md'):
            sentences = self.sentences(part)
            with self.subTest(brief=part):
                self.one(sentences, [r'also after a resume', r'host hand-back tool'], f'no sentence of {part} routes each answer through the host hand-back tool')
                self.one(sentences, [r'follow-ups reach you', r'by agent ID'], f'no sentence of {part} names agents by agent ID')

    def test_a_review_blocker_of_spec_or_tickets_stops_the_calling_skill_and_the_rest_goes_in_the_handoff(self):
        sentences = self.sentences('skills/review/SKILL.md')
        self.one(sentences, [r'Spec and tickets', r'Blocker stops the calling skill'], 'no review sentence has a spec or tickets Blocker stop the calling skill')
        self.one(sentences, [r'warnings and nits', r'handoff'], 'no review sentence puts warnings and nits in the handoff')

    def test_the_test_writer_brief_forbids_shell_edits_by_name_even_to_a_scratch_file_and_debug_leftovers(self):
        """Amended 2026-12-02 (AC-30, AC-41): the TEST-WRITER.md rule matches BRIEFS.md's."""
        sentences = self.sentences('skills/build/TEST-WRITER.md')
        self.one(sentences, [r'only with Edit or Write', r'never with a shell edit', r'sed -i', r'heredoc', r'redirection', r'not even to a scratch file'],
                 'no TEST-WRITER.md sentence forbids a shell edit, sed -i, a heredoc and redirection, even to a scratch file')
        self.one(sentences, [r'no debug leftovers', r'prints', r'commented-out code', r'in the diff'],
                 'no TEST-WRITER.md sentence forbids debug leftovers in the diff')

    def test_after_its_own_edit_the_review_runs_the_touched_tests_before_ticket_reviewed(self):
        """AC-48, D-12 row 24: one review sentence has the main window run the touched tests after its own edit, before ticket reviewed."""
        self.one(self.sentences('skills/review/SKILL.md'), [r'after an edit', r'main window makes itself', r'run the touched tests', r'before ticket reviewed',
                                                            r'not only the later full verify'],
                 'no review sentence runs the touched tests after the main window\'s own edit, before ticket reviewed')

    def test_a_review_finding_two_axes_report_is_marked_also_axis_and_counted_once(self):
        self.one(self.sentences('skills/review/SKILL.md'), [r'also <axis>', r'\bcount\b', r'\bonce\b'],
                 'no review sentence marks the later axis also <axis> and counts the finding once')

    def test_specify_and_slice_stop_at_a_blocker_before_their_next_step(self):
        self.one(self.sentences('skills/specify/SKILL.md'), [r'\bBlocker\b', r'\bstops the skill\b', r'\bdigest\b'], 'no specify sentence stops at a Blocker')
        self.one(self.sentences('skills/slice/SKILL.md'), [r'\bBlocker\b', r'\bstops the skill\b', r'\bnext build step\b'], 'no slice sentence stops at a Blocker')

    def test_every_delta_and_conflict_merge_round_starts_its_worklog_before_the_dispatch(self):
        sentences = self.sentences('skills/review/delta-rounds.md')
        self.one(sentences, [r'Every delta', r'conflict-merge round', r'review start', r'before its dispatch'], 'no sentence starts the worklog before a delta dispatch')
        self.one(sentences, [r'review close', r'--mode delta'], 'no sentence closes a delta round with review close')

    def test_a_delta_round_low_or_nit_is_fixed_without_a_further_delta_round_and_only_a_decision_is_open(self):
        """ADR-0066: a new Low or Nit of a delta round is fixed when it needs no decision, tests run, no further delta round;
        any other new Medium stays Open:."""
        sentences = self.sentences('skills/review/delta-rounds.md')
        self.one(sentences, [r'other new Low or Nit', r'needs no decision', r'\bfixed\b', r'touched tests', r'no further delta round'],
                 'no delta-rounds sentence fixes a new Low or Nit with the touched tests run and no further delta round')
        self.one(sentences, [r'Open:', r'\bdecision\b', r'kept open on purpose', r'other new Medium'],
                 'no delta-rounds sentence keeps Open: for decisions, items kept open on purpose and any other new Medium')
        self.one(sentences, [r'asks: at finish', r'needs a decision', r'other new Medium', r'held add', r'kind ask', r'Open: stays none'],
                 'no delta-rounds sentence sends a decision Low or Nit and any other new Medium to held add, kind ask, under asks: at finish')

    def test_with_asks_at_finish_a_delta_round_low_or_nit_needing_no_decision_is_fixed_with_the_touched_tests_and_no_further_delta_round(self):
        """lows-at-ticket: with the input the new Low or Nit is fixed as without it; no delta-rounds block records it as not fixed."""
        sentences = self.sentences('skills/review/delta-rounds.md')
        self.one(sentences,
                 [r"fixed, touched tests run, no further delta round, with build's input asks: at finish too"],
                 'no delta-rounds sentence fixes a new Low or Nit with the touched tests run and no further delta round, with build\'s input asks: at finish too')
        self.assertEqual([s for s in sentences if re.search(r'not fixed', s)], [], 'a delta-rounds sentence still records a new Low or Nit as not fixed')

    def test_conduct_passes_asks_at_finish_for_a_unit_of_more_than_one_ticket_never_a_one_ticket_unit_and_the_runner_passes_it_to_build(self):
        """review-economy ticket 04, AC-31 and its Amended line: each place that names `full verify: at finish` also names `asks: at finish`."""
        token = r'asks: at finish'
        loop = [block.replace('`', '') for block in ConductSkillTest.loop_blocks()]
        self.one(loop, [r'anomaly:runner', r'last review', token, r'more than one ticket', r'never', r'one-ticket unit'],
                 'conduct docs: no runner dispatch block passes asks: at finish for a unit with more than one ticket and never for a one-ticket unit')
        self.one(self.sentences('skills/conduct/RUNS.md'),
                 [r'enter at Merge', r'anomaly:build', r'last review: no" \("yes" for a one-ticket unit\)', token],
                 'RUNS.md: no block passes asks: at finish and last review no, yes for a one-ticket unit, in the merge-step build call')
        rules = self.sentences('skills/conduct/RUNNER.md')
        self.one(rules, [r'Inline fallback', r'anomaly:build', token], 'RUNNER.md: item 1 does not pass asks: at finish to the inline build')
        self.one(rules, [r'stop: no Agent tool', r'inline', token], 'RUNNER.md: item 2 does not pass asks: at finish to the inline build')
        runner = self.sentences('agents/runner.md')
        self.one(runner, [r'The caller passes', r'last review', token], 'runner.md: no input-list paragraph names asks: at finish')
        self.one(runner, [r'Run anomaly:build', r'last review', token, r'pass(?:es)? (?:it )?on|as given'],
                 'runner.md: no build-call bullet hands asks: at finish to build')

    def test_conduct_passes_inline_to_conduct_next_after_the_spawn_depth_warning_and_after_a_no_agent_tool_stop(self):
        rules = self.sentences('skills/conduct/RUNNER.md')
        self.one(rules, [r'Inline fallback', r'spawn-depth warning', r'conduct next', r'--inline\b'],
                 'RUNNER.md: item 1 does not pass --inline to conduct next after the spawn-depth warning')
        self.one(rules, [r'stop: no Agent tool', r'conduct next', r'--inline\b'],
                 'RUNNER.md: item 2 does not pass --inline to conduct next')

    def test_conduct_says_the_conduct_next_options_are_passed_only_when_they_apply(self):
        self.one(self.sentences('skills/conduct/SKILL.md'),
                 [r'conduct next', r'--running\b', r'--stopped\b', r'--red\b', r'--inline\b', r'--merged\b',
                  r'only when'],
                 'SKILL.md: the call list does not say that the conduct next options are conditional')

    def test_conduct_report_section_prints_merged_line_after_each_merge_and_the_report_at_each_stop(self):
        text = (PLUGIN / 'skills' / 'conduct' / 'SKILL.md').read_text(encoding='utf-8')
        section = rule_sentences(text.split('\n## Report', 1)[1].split('\n## ', 1)[0].replace('`', ''))
        self.one(section, [r'\bprint', r'\bmerged_line\b', r'\bafter (?:each|every) merge\b'],
                 'no Report sentence prints merged_line after each merge')
        self.one(section, [r'\bprint', r'\breport\b', r'\b(?:each|every) stop\b'],
                 'no Report sentence prints the report lines at each stop')
        self.one(section, [r'\bafter (?:a|each|every) merge\b', r'--merged\b'],
                 'no Report sentence passes --merged to the calls after a merge')

    def test_the_old_input_name_is_gone_and_the_new_one_stands_at_each_place_that_held_it(self):
        """lows-at-ticket, review-known-items: each file that held the build input now holds `asks: at finish` as often as the finished text needs
        (SKILL.md five times in its Review and Verify steps, MERGE-CLOSE.md once in Close, `delta-rounds.md` twice) and none holds the old name."""
        old = 'lows' + ': at finish'
        conduct_docs = [PLUGIN / 'skills' / 'conduct' / name for name in ('SKILL.md', 'RUNS.md')]
        self.assertEqual([path.name for path in conduct_docs if not path.is_file()], [], 'missing files')
        texts = [path.read_text(encoding='utf-8').replace('`', '') for path in conduct_docs]
        self.assertEqual(sum(text.count(old) for text in texts), 0, 'a conduct doc still holds the old input name')
        self.assertGreaterEqual(sum(text.count('asks: at finish') for text in texts), 2,   # the dispatch and the merge-step call
                                'SKILL.md and RUNS.md do not hold asks: at finish twice')
        wanted = {'skills/build/SKILL.md': 5, 'skills/build/MERGE-CLOSE.md': 1, 'skills/review/delta-rounds.md': 2,
                  'skills/conduct/RUNNER.md': 2, 'agents/runner.md': 2}
        paths = {name: PLUGIN / name for name in wanted}
        paths['docs/reference.md'] = PLUGIN.parent.parent / 'docs' / 'reference.md'
        wanted['docs/reference.md'] = 2
        for name, path in paths.items():
            self.assertTrue(path.is_file(), f'{name} is missing')
            text = path.read_text(encoding='utf-8').replace('`', '')
            self.assertEqual(text.count(old), 0, f'{name} still holds the old input name')
            self.assertEqual(text.count('asks: at finish'), wanted[name], f'{name} does not hold asks: at finish {wanted[name]} times')

    def test_the_fix_agent_takes_a_fix_round_of_only_low_or_nit_findings_and_no_file_names_a_medium_for_it(self):
        """lows-at-ticket: the `description` of agents/fix.md, the fourteenth-agent sentence and the `anomaly:fix` row of docs/reference.md
        name a fix round of only Low or Nit findings and none of them names Medium; the row also names BRIEFS.md's fix-round lines."""
        agent = (PLUGIN / 'agents' / 'fix.md').read_text(encoding='utf-8')
        description = next(b for b in rule_sentences(agent) if 'description:' in b)
        self.assertRegex(description, r'for a fix round of only Low or Nit findings\.')
        self.assertNotIn('Medium', description)
        reference = (PLUGIN.parent.parent / 'docs' / 'reference.md').read_text(encoding='utf-8').replace('`', '')
        blocks = rule_sentences(reference)
        fourteenth = [b for b in blocks if 'The fourteenth, anomaly:fix' in b]
        self.assertTrue(fourteenth, 'docs/reference.md has no fourteenth-agent sentence')
        for block in fourteenth:
            self.assertRegex(block, r'takes a review fix round of only Low or Nit findings in build')
            self.assertNotRegex(block, r'only Medium')
        row = re.search(r'\| anomaly:fix \|.*?(?=\| anomaly:\w|$)', next(b for b in blocks if '| anomaly:fix |' in b)).group(0)
        self.assertIn('for a review fix round of only Low or Nit findings;', row)
        self.assertRegex(row, r'\bfix-round lines\b')
        self.assertNotIn('Medium', row)

    def test_the_finish_delta_round_lows_and_nits_are_fixed_before_mr_finish_open(self):
        """ADR-0066: the step-18 implementer fixes each Low and Nit of the finish delta round on the same fix branch, switched to
        without -c, re-merged before any mr finish call, no further delta round."""
        self.one(self.sentences('skills/conduct/FINISH.md'),
                 [r'Low and Nit the delta round finds', r'needs no decision', r'step-18 implementer', r'git switch <key>-fixes, not -c',
                  r'same fix branch', r'touched tests', r'before any mr finish call', r'no further delta round'],
                 'no FINISH.md sentence has the step-18 implementer fix the finish delta round Lows and Nits on the same fix branch')

    def brief_section(self, heading):
        """The text of one `## heading` section of review/BRIEFS.md."""
        text = (PLUGIN / 'skills' / 'review' / 'BRIEFS.md').read_text(encoding='utf-8')
        return text.split(f'\n## {heading}\n', 1)[1].split('\n## ', 1)[0]

    def test_the_cumulative_review_gets_the_held_lines_with_no_ending_as_known_items_and_raises_one_again_only_when_more_severe(self):
        """review-known-items, ADR-0095: finish step 17 gives the lines of held.md with no ending as known items; no block of
        step 17 or BRIEFS.md still says a held finding is raised again at Medium or higher; the feature section keeps only the
        implementer's known items."""
        self.one(self.sentences('skills/conduct/FINISH.md'),
                 [r'anomaly:review cumulative', r'lines of held\.md with no ending', r'known items', r'more severe than its held severity', r'at least Medium'],
                 'no FINISH.md step-17 block gives the cumulative review the held.md lines with no ending as known items, raised again only when more severe and at least Medium')
        for part in ('skills/conduct/FINISH.md', 'skills/review/BRIEFS.md'):
            blocks = [re.sub(r'A kind fix line the cumulative review raises again at Medium or higher.*?stops the run by step 19\'s rule\.', '', block) for block in self.sentences(part)]
            stale = [block for block in blocks if re.search(r'held (?:findings|lines?)|held\.md', block, re.IGNORECASE)
                     and re.search(r'Medium or higher', block, re.IGNORECASE) and re.search(r'raise|known items', block, re.IGNORECASE)]
            self.assertEqual(stale, [], f'{part} still says a held finding is raised again at Medium or higher')
        feature = rule_sentences(self.brief_section('anomaly:feature').replace('`', ''))
        self.one(feature, [r'Known items the implementer reported'], 'the anomaly:feature section lost its line on the implementer known items')
        self.assertEqual([block for block in feature if re.search(r'held\.md|held findings', block)], [],
                         'the anomaly:feature section still holds a line on the held findings')

    def test_every_reviewer_gets_the_held_lines_with_no_ending_as_known_items_in_ticket_combined_delta_and_cumulative_mode(self):
        """review-known-items, ADR-0095: one bullet of the Every agent section of BRIEFS.md."""
        every = rule_sentences(self.brief_section('Every agent').replace('`', ''))
        self.one(every, [r'Known items', r'<held\.md path>', r'with no ending', r'raise one again only when you judge it more severe than its held severity',
                         r'at least Medium', r'\bticket\b', r'\bcombined\b', r'\bdelta\b', r'\bcumulative\b'],
                 'no Every agent bullet gives every reviewer the held.md lines with no ending as known items in ticket, combined, delta and cumulative mode')

    def test_ticket_combined_and_delta_reviewers_report_no_stale_doc_file_only_with_asks_at_finish(self):
        """review-known-items, ADR-0095: one bullet of the Every agent section of BRIEFS.md; the bullet names asks: at finish as its condition."""
        every = rule_sentences(self.brief_section('Every agent').replace('`', ''))
        self.one(every, [r'Ticket, combined and delta mode', r'asks: at finish', r'report no stale doc file that no docs AC names',
                         r'the finish docs pass owns it'],
                 'no Every agent bullet has the ticket, combined and delta reviewers report no stale doc file no docs AC names, with asks: at finish')

    def test_build_passes_asks_at_finish_to_the_review_when_it_has_the_input(self):
        """review-known-items, ADR-0095: one block of the Review step of build/SKILL.md."""
        self.one(self.sentences('skills/build/SKILL.md'), [r'Run anomaly:review in ticket mode', r'the open tickets calling this code', r'"asks: at finish" when build has it', r'"last review: no"'],
                 'no build Review-step block passes "asks: at finish" to anomaly:review when build has it')

    def test_the_review_caller_line_lists_the_held_md_path_and_asks_at_finish_among_the_inputs(self):
        """review-known-items, ADR-0095: the caller line of review/SKILL.md."""
        self.one(self.sentences('skills/review/SKILL.md'), [r'^The caller passes:', r"the implementer's known items", r'held\.md path when the file exists',
                                                            r'"asks: at finish" when the caller has it'],
                 'the review caller line does not list the held.md path and "asks: at finish" among the inputs')

    def test_the_finish_first_fix_round_gets_both_lists_checks_each_held_finding_and_ends_every_held_line_with_held_close(self):
        """review-economy ticket 05, AC-15, D-7: one FINISH.md step-18 block."""
        self.one(self.sentences('skills/conduct/FINISH.md'),
                 [r'One fix branch', r'first fix round', r'held findings', r'checks each held finding against the code', r'no longer applies',
                  r'one-line reason', r'every line of held\.md', r'held close'],
                 'no FINISH.md step-18 block gives the first fix round both lists, has the fixer check each held finding and ends every held.md line with held close')

    def test_conduct_runs_held_close_after_the_fixes_merge_from_the_fixers_list_and_its_cli_block_has_the_form(self):
        """review-economy ticket 05, AC-15, D-7 (fix round 1): FINISH.md step 18 names the actor, SKILL.md the exact call."""
        self.one(self.sentences('skills/conduct/FINISH.md'),
                 [r'One fix branch', r'held close', r'conduct runs', r'after the <key>-fixes merge', r"fixer's per-line fixed or dropped list"],
                 'no FINISH.md step-18 block has conduct run held close after the <key>-fixes merge from the fixer per-line fixed or dropped list')
        lines = self.cli_lines('skills/conduct/SKILL.md', 'held close')
        self.assertEqual([line.split()[3:6] for line in lines],
                         [['<unit>', '<n>', '--fixed'], ['<unit>', '<n>', '--dropped'], ['<unit>', '<n>', '--accepted'],
                          ['<unit>', '<n>', '--later']], lines)

    def finish_step(self, opening):
        """The one numbered-step block of FINISH.md that opens with `opening` (a regex), backticks removed."""
        text = (PLUGIN / 'skills' / 'conduct' / 'FINISH.md').read_text(encoding='utf-8').replace('`', '')
        return next((block for block in rule_sentences(text) if re.match(opening, block, re.IGNORECASE)), '')

    def test_finish_step_18_fact_checks_unverified_held_findings_then_asks_one_batch_question_and_writes_each_answer(self):
        """p1-19 ticket 04, AC-11, AC-12, AC-13, AC-14, AC-15, D-5, D-6, D-20, D-25: one FINISH.md step-18 block."""
        step = self.finish_step(r'one fix branch off the tip\b')
        self.assertTrue(step, 'FINISH.md has no step-18 block')
        for rule, patterns in (
                ('AC-11: a read-only anomaly:facts lookup of each unverified held finding, proved wrong is dropped with the reason',
                 [r'anomaly:facts', r'read-only', r'\bunverified\b', r'cumulative review', r'before the first fix round', r'held close --dropped', r'\breason\b']),
                ('AC-12: with open_items = ask one batch question, a numbered list of every kind ask line with no ending, pick and reason',
                 [r'open_items = ask', r'one batch question', r'numbered', r'kind ask', r'no ending', r'\bpick\b', r'\bfix\b', r'\baccept\b', r'\blater\b',
                  r'\bdrop\b', r'one reason', r'all picks', r'per number', r'first fix round', r'after the answer']),
                ('AC-13: fix joins the first round; accept, later and drop are written with held close; a later pick names owner and date',
                 [r'answered fix', r'\bjoins\b', r'first fix round', r"held close --accepted '<reason>'", r"held close --later '<ticket or owner, date> <what>'",
                  r"held close --dropped '<reason>'", r'\bowner\b', r'\bdate\b']),
                ('AC-14: every kind fix line and every line with no kind goes to the fixer with no question',
                 [r'kind fix', r'no kind', r'goes to the fixer', r'no question']),
                ('AC-15: an owner-only file answered fix gets the exact edit handed to the owner',
                 [r'answers? fix', r'only the owner may write', r'hands the owner the exact edit'])):
            with self.subTest(rule=rule):
                assert_one_sentence_of_text(self, step, patterns, f'FINISH.md step 18: {rule}')
        with self.subTest(rule='AC-14: the words "list the others to the user" are gone'):
            self.assertNotIn('list the others to the user', step.lower())

    def test_finish_step_18_on_auto_asks_nothing_and_a_raised_finding_is_fixed_by_kind(self):
        """p1-19 ticket 04, AC-17, AC-18, D-17, D-26 and its Amended line: one FINISH.md step-18 block."""
        step = self.finish_step(r'one fix branch off the tip\b')
        with self.subTest(rule='AC-17: open_items = auto asks nothing, picks fix only without owner edit or outside fact, closes the rest auto, not asked'):
            assert_one_sentence_of_text(self, step,
                                        [r'open_items = auto', r'no question', r'pick', r'fix only when', r'no owner edit', r'outside the repo', r'else accept',
                                         r"held close --accepted 'auto, not asked'", r'log add', re.escape('auto: open_items → <n> not asked'), r'finish_cap = auto',
                                         r'remaining findings'],
                                        'FINISH.md step 18: no one sentence has open_items = auto ask nothing, pick fix or accept, close with auto, not asked and log it')
        with self.subTest(rule='AC-18: a raised kind fix finding at Medium or higher is fixed and closed fixed <sha>; a raised kind ask stays in the question with its new severity'):
            assert_one_sentence_of_text(self, step,
                                        [r'kind fix', r'raise', r'Medium or higher', r'fixed as that finding', r'closed fixed <sha>', r'kind ask',
                                         r'stays in the batch question', r'new severity', r'at Medium; raised to High', r'stops the run by step 19'],
                                        'FINISH.md step 18: no one sentence has a raised kind fix finding fixed as that finding and a raised kind ask stay in the batch question at Medium, raised to High fixed or stopping the run')

    def test_finish_steps_18_and_19_record_each_owner_item_with_held_add_and_ask_the_late_ones_in_a_second_question(self):
        """p1-19 ticket 04, AC-16 and its Amended line, AC-32, D-18 Amended, D-19, D-41, D-42 and its Amended line: FINISH.md steps 18 and 19."""
        step_18 = self.finish_step(r'one fix branch off the tip\b')
        step_19 = self.finish_step(r'one full command verify\b')
        self.assertTrue(step_19, 'FINISH.md has no step-19 block')
        with self.subTest(rule='AC-32, step 18: before it asks, each not-yet-held item is recorded with held add --ticket finish --kind ask; no item goes to mr finish --open'):
            assert_one_sentence_of_text(self, step_18,
                                        [r'before it asks', r'held add --ticket finish --kind ask', r'not yet a held line', r'cumulative review', r'fix needs a decision',
                                         r'last delta round leaves open', r'remaining Medium of finish_cap', r'under conduct no item goes to mr finish --open'],
                                        'FINISH.md step 18: no one sentence records each owner item with held add --ticket finish --kind ask and sends none to mr finish --open')
        with self.subTest(rule='AC-16, step 18: a finding the last delta round leaves open is held and asked in a second question before mr finish'):
            assert_one_sentence_of_text(self, step_18,
                                        [r'last delta round', r'leaves open', r'held add', r'second question', r'same shape', r'at the end of step 19 before mr finish'],
                                        'FINISH.md step 18: no one sentence asks a finding the last delta round leaves open in a second question at the end of step 19 before mr finish')
        with self.subTest(rule='AC-16, AC-32, D-19, step 19: a flake is held (lens verify, severity Low) like the look difference and asked in the second question'):
            assert_one_sentence_of_text(self, step_19,
                                        [r'flake, held the same way', r'lens verify', r'severity Low', r'for the second question'],
                                        'FINISH.md step 19: no one sentence holds a flake the same way, lens verify, severity Low, for the second question')
        with self.subTest(rule='Amended: step 19 ends with the second question, then mr finish --breaking, then mr reviewed and mr verified'):
            assert_one_sentence_of_text(self, step_19,
                                        [r'\), then mr finish\b.{0,120}--breaking for each break', r'no approved break: no mr finish call', r'then mr reviewed, mr verified',
                                         r'second question \(an item answered fix is fixed by the finish fixer on <key>-fixes', r'merged as in step 18 with the touched tests, a delta review round',
                                         r'reads that fix, and the full verify runs again on the new tip before mr reviewed and mr verified'],
                                        'FINISH.md step 19: no one sentence orders the second question, then mr finish, then mr reviewed and mr verified, and fixes an answered fix on <key>-fixes with the touched tests and a full verify again')
        with self.subTest(rule='AC-16 Amended, D-42: a look difference is fixed first with the touched tests, the look check runs once more, only one still there is held kind ask and asked'):
            assert_one_sentence_of_text(self, step_19,
                                        [r'look check', r'difference', r'fix', r'touched tests', r'once more', r'still there', r'held add --ticket finish --kind ask',
                                         r'second question'],
                                        'FINISH.md step 19: no one sentence fixes a look difference first and asks only one still there in the second question')
        with self.subTest(rule='D-42 Amended: the look check and its fix come before the one full verify, so mr reviewed and mr verified are on the final tip'):
            assert_one_sentence_of_text(self, step_19,
                                        [r'look check', r'before the one full verify', r'mr reviewed', r'mr verified', r'final tip'],
                                        'FINISH.md step 19: no one sentence puts the look check and its fix before the one full verify, mr reviewed and mr verified on the final tip')

    def test_conduct_cli_block_has_one_held_add_form_for_the_finish_with_kind_ask(self):
        """p1-19 ticket 04, AC-32, D-41 (Touches line): the CLI block of conduct's SKILL.md."""
        lines = self.cli_lines('skills/conduct/SKILL.md', 'held add')
        self.assertEqual(len(lines), 1, lines)
        self.assertIn(' --ticket finish', lines[0])
        self.assertIn(' --kind ask', lines[0])

    def test_the_finish_repeats_the_fix_and_delta_rounds_for_a_medium_or_higher_up_to_2_extra_rounds_and_verifies_once_after_the_last(self):
        """review-economy ticket 05, AC-16, D-20: one FINISH.md step-18 block."""
        self.one(self.sentences('skills/conduct/FINISH.md'),
                 [r'One fix branch', r'first delta round', r'whole diff', r'Medium or higher', r'2 extra rounds', r'repeat round reads only the last fix',
                  r'Lows and Nits', r'no new review', r'full verify', r'once, after the last round'],
                 'no FINISH.md step-18 block repeats the fix and delta rounds while a Medium or higher is found, at most 2 extra rounds, one full verify after the last')

    def test_the_finish_cap_asks_or_on_auto_passes_the_remaining_non_held_findings_to_mr_finish_open_with_a_log_line(self):
        """review-economy ticket 05, AC-18, D-26 and the Amended line on held findings: one FINISH.md step-18 block."""
        self.one(self.sentences('skills/conduct/FINISH.md'),
                 [r'One fix branch', r'Medium or higher', r'still found', r'2 extra rounds', r'finish_cap = ask', r'asks the user', r'auto',
                  r'auto: finish_cap → open_items', r'remaining Mediums go to the open_items stop', r'Blocker or High still open is not held',
                  r"step 19's rule \(stop and report\)"],
                 'no FINISH.md step-18 block asks at the cap on ask, or on auto sends the remaining Mediums to the open_items stop with the log line and leaves a Blocker or High to step 19')

    def test_a_new_medium_or_higher_at_the_finish_repeats_the_fix_round_up_to_2_extra_rounds_and_then_finish_cap_decides(self):
        """review-economy ticket 05, Touches: the finish exception in the delta-round Medium rule of delta-rounds.md."""
        self.one(self.sentences('skills/review/delta-rounds.md'),
                 [r'new Medium', r'one more fix round', r'at the finish', r'Medium or higher', r'2 extra rounds', r'finish_cap',
                  r'every new Medium or higher', r'in the fixed lines', r'outside them'],
                 'no delta-rounds.md block says that at the finish a new Medium or higher repeats the fix round up to 2 extra rounds, then finish_cap decides')

    def test_the_finish_fix_branch_merges_with_its_subject_runs_mr_finish_and_a_warm_delta_round(self):
        sentences = self.sentences('skills/conduct/FINISH.md')
        self.one(sentences, [r'--no-ff', re.escape('chore(<scope>): merge <key>-fixes')], 'no conduct sentence merges the fix branch with its subject')
        self.one(sentences, [r'second question', r'then mr finish', r'--breaking for each', r'no approved break: no mr finish call'],
                 'no conduct sentence runs mr finish after the second question with --breaking only')
        self.one(sentences, [r'anomaly:review delta', r'pre-merge tip', r'\bwarm\b', r'last review: yes'], 'no conduct sentence runs a warm delta round on the fix merge')
        lines = self.cli_lines('skills/conduct/SKILL.md', 'mr finish')
        self.assertTrue(len(lines) == 1 and '<unit>' in lines[0], lines)

    def test_the_runner_hands_back_stop_waiting_and_the_branch_tip_and_conduct_routes_each_by_agent_id(self):
        runner = self.sentences('agents/runner.md')
        self.one(runner, [r'stop: <question>', r'wherever build would ask the user'], 'runner.md: no sentence hands back stop: where build would ask')
        self.one(runner, [r'waiting: <agent ids>', r'end your run'], 'runner.md: no sentence hands back waiting: and ends the run')
        self.one(runner, [r'stop: no Agent tool'], 'runner.md: no sentence hands back stop: no Agent tool')
        self.one(runner, [r'Close summary', r'at most 12 lines'], 'runner.md: no sentence limits the close summary')
        doc = self.sentences('skills/conduct/RUNNER.md')
        self.one(doc, [r'Any other stop:', r'ask the user', r'agent ID'], 'RUNNER.md: no sentence answers a stop: by agent ID')
        self.one(doc, [r'waiting:', r'no news', r'close summary'], 'RUNNER.md: no sentence takes waiting: as no news')
        self.one(doc, [r'auto: runner → inline', r'reason'], 'RUNNER.md: no sentence logs the inline fallback with its reason')

    def test_the_conduct_runner_step_takes_the_verify_waiting_line_as_a_message_and_as_no_news(self):
        """audit-2026-12 AC-8: step 4 of RUNNER.md says the verify waiting line may arrive as a message and stays no news."""
        self.one(self.sentences('skills/conduct/RUNNER.md'), [r'waiting: <command id> verify|command id', r'as a message', r'no news'],
                 'RUNNER.md: no sentence says the verify waiting line may arrive as a message and stays no news')

    def test_conduct_passes_full_verify_at_finish_beside_last_review_wherever_it_starts_build(self):
        """The runner dispatch, the merge-step build call, and the runner's
        input list and build call each name `full verify: at finish` in the block that names `last review`."""
        token = r'full verify: at finish'
        loop = [block.replace('`', '') for block in ConductSkillTest.loop_blocks()]
        self.one(loop, [r'anomaly:runner', r'last review', token],
                 'conduct docs: no runner dispatch block passes full verify: at finish beside last review')
        self.one(self.sentences('skills/conduct/RUNS.md'), [r'enter at Merge', r'anomaly:build', r'last review', token],
                 'RUNS.md: no block passes full verify: at finish beside last review in the merge-step build call')
        rules = self.sentences('skills/conduct/RUNNER.md')
        self.one(rules, [r'Inline fallback', r'anomaly:build', token], 'RUNNER.md: item 1 does not pass full verify: at finish to the inline build')
        self.one(rules, [r'stop: no Agent tool', r'inline', token], 'RUNNER.md: item 2 does not pass full verify: at finish to the inline build')
        runner = self.sentences('agents/runner.md')
        self.one(runner, [r'The caller passes', r'last review', token], 'runner.md: no input-list paragraph names full verify: at finish beside last review')
        self.one(runner, [r'Run anomaly:build', r'last review', token], 'runner.md: no build-call bullet hands full verify: at finish to build beside last review')

    def test_the_main_window_writes_amended_fact_lines_unasked_only_after_the_check_and_asks_decision_lines_once(self):
        sentences = self.sentences('skills/review/AMENDED.md')
        self.one(sentences, [r'amend_facts', r'\bask\b', r'every line', r'decision line'], 'AMENDED.md: no sentence makes every line a decision line at ask')
        self.one(sentences, [r'amend_facts', r'\bauto\b', r'check each fact line', r'code it cites'], 'AMENDED.md: no sentence checks each fact line against its code at auto')
        self.one(sentences, [r'just the moved cite', r'no question', r'auto: amend_facts'], 'AMENDED.md: no sentence writes a checked fact line with no question')
        self.one(sentences, [r'Under conduct', r'decision lines', r'handed back', r'unasked'], 'AMENDED.md: no sentence hands decision lines back under conduct')
        self.one(sentences, [r'one yes', r'end of the review'], 'AMENDED.md: no sentence asks one yes at the end of the review')
        self.one(sentences, [r'any other line', r'does not confirm', r'decision line'], 'AMENDED.md: no sentence makes any other or unconfirmed line a decision line')
        self.one(sentences, [r'ticket amend <file>', r'--after <AC-n\|D-n\|T-n>'], 'AMENDED.md: no sentence writes a line with --after <AC-n|D-n|T-n>')
        self.one(sentences, [r'no AC-n, D-n or T-n', r'without --after'], 'AMENDED.md: no sentence writes a line with no id without --after')

    def test_observe_auto_mode_runs_only_at_observe_offer_auto_logs_its_line_and_decides_with_no_question(self):
        sentences = self.sentences('skills/observe/AUTO.md')   # D-36: observe's auto mode sits in AUTO.md
        self.one(sentences, [r'observe_offer', r'says auto'], 'observe: no sentence runs auto mode only at observe_offer auto')
        self.one(sentences, [r'\bat ask\b', r'\bdoes nothing\b'], 'observe: no sentence does nothing at ask')
        self.one(sentences, [r'log add <unit folder>', r'auto: observe_offer → auto mode'], 'observe: no sentence logs the auto mode line')
        self.one(sentences, [r'decide each candidate', r'yourself', r'no question'], 'observe: no sentence decides each candidate with no question')

    def test_each_loop_and_planning_skill_links_its_side_file_on_one_line_and_the_link_resolves(self):
        """AC-3, D-34: one SKILL.md line names the side file, links it with a target that is an existing file."""
        for skill, name in (('observe', 'AUTO.md'), ('observe', 'NOTE.md'), ('calibrate', 'PLUGIN-FIX.md'), ('specify', 'ADR-DRAFT.md')):
            with self.subTest(skill=skill, side=name):
                folder = PLUGIN / 'skills' / skill
                lines = [line for line in (folder / 'SKILL.md').read_text(encoding='utf-8').splitlines() if name in line]
                self.assertEqual(len(lines), 1, f'{skill} SKILL.md names {name} on {len(lines)} lines, expected 1')
                targets = re.findall(r'\]\(([^)#]+)\)', lines[0])
                self.assertIn(name, targets, f'the {name} line has no link to it')
                self.assertTrue((folder / name).is_file(), f'skills/{skill}/{name} is missing')

    def test_the_docs_pass_is_skipped_on_a_docs_pass_log_line_and_logs_docs_pass_none_without_a_commit(self):
        sentences = self.sentences('skills/conduct/DOCS-PASS.md')
        self.one(sentences, [r'docs pass line', r'skip the pass'], 'DOCS-PASS.md: no sentence skips the pass on a docs pass line')
        self.one(sentences, [r'No commit', r'delete the docs branch', r'docs pass none'], 'DOCS-PASS.md: no sentence logs docs pass none for a pass with no commit')

    def test_slice_asks_one_approval_for_the_byte_cap_raises_and_skips_the_list_when_the_command_is_not_set(self):
        self.one(self.sentences('skills/slice/SKILL.md'), [r'command byte_caps', r'expected bytes', r'one approval', r'cap raise', r'decisions.md', r'\bactor\b', r'new budget'],
                 'no slice sentence asks one approval for the byte cap raises')
        self.one(self.sentences('skills/slice/SKILL.md'), [r'\bunset\b', r'\bskip\b', r'\blist\b'], 'no slice sentence skips the list when byte_caps is unset')

    def test_worktree_copies_the_hook_path_folder_from_the_main_checkout_before_the_first_commit_when_the_worktree_lacks_it(self):
        self.one(self.sentences('skills/build/WORKTREE.md'), [r'hook_path|hooks folder', r'main checkout', r'\bcopy\b|\bcopies\b', r'first commit'],
                 'no WORKTREE.md sentence copies the hook_path folder from the main checkout before the first commit')

    def test_plan_spec_tool_claims_need_the_installed_library_source_for_a_library_mechanism_or_it_is_a_blocker(self):
        self.one(self.sentences('skills/review/plan-spec.md'), [r'mechanism', r'librar', r'installed[^.;]*source|source[^.;]*installed|rule sentence', r'\bBlocker\b'],
                 'no plan-spec.md sentence makes a D-n naming a library mechanism cite the installed source, else a Blocker')

    def test_conduct_and_ship_show_the_branch_and_commit_subjects_before_the_first_push_of_a_unit_and_wait_for_a_yes_and_later_pushes_do_not_stop(self):
        """AC-15, D-4, D-38: the `outward_confirm` stop at the first push of a unit."""
        for part in ('skills/conduct/SKILL.md', 'skills/ship/SKILL.md'):
            sentences = self.sentences(part)
            with self.subTest(skill=part):
                self.one(sentences, [r'outward_confirm', r'first push', r'log\.md', r'\bbranch\b', r'commit subjects', r'\byes\b'],
                         f'no sentence of {part} shows the branch and commit subjects before the first push and waits for a yes')
                self.one(sentences, [r'later push', r'\b(?:not|no|never)\b'], f'no sentence of {part} says later pushes of the unit do not stop')

    def test_ship_shows_the_exact_mr_title_and_body_before_mr_put_and_before_mr_ready_and_waits_for_a_yes_and_auto_skips_the_stops(self):
        """AC-16, D-4, D-38."""
        sentences = self.sentences('skills/ship/SKILL.md')
        self.one(sentences, [r'outward_confirm', r'mr put', r'mr ready', r'\btitle\b', r'\bbody\b', r'\bexact\b', r'\byes\b'],
                 'no ship sentence shows the exact MR title and body before mr put and mr ready and waits for a yes')
        self.one(sentences, [r'outward_confirm', r'mr put', r'\bauto\b', r'\bskip'], 'no ship sentence says outward_confirm auto skips the stops')
        self.one(sentences, [r'outward_confirm', r'first push', r'light path'], 'no ship sentence makes a light-path push stop too')

    def test_ship_adds_confirmed_to_mr_put_and_mr_ready_after_the_yes_and_adds_none_at_auto(self):
        """D-4 Amended 2026-12-02: the CLI refuses `mr put` and `mr ready` at `ask` without the flag."""
        self.one(self.sentences('skills/ship/SKILL.md'), [r'--confirmed', r'mr put', r'mr ready', r'\byes\b', r'\bauto\b', r'\bnone\b'],
                 'no ship sentence adds --confirmed to mr put and mr ready after the yes and none at auto')

    def test_ship_tells_the_user_to_check_the_mr_in_gitlab_and_mark_it_ready_by_hand_when_the_merge_status_is_missing(self):
        """D-41 Amended 2026-12-02: the `mergeable:` line names no detailed_merge_status."""
        self.one(self.sentences('skills/ship/SKILL.md'), [r'mergeable|line says', r'no detailed_merge_status', r'check the MR in GitLab', r'ready by hand'],
                 'no ship sentence tells the user to check the MR in GitLab and mark it ready by hand when detailed_merge_status is missing')

    def test_review_step_10_passes_lower_only_after_the_counts_were_stored_again_lower_for_a_finding_judged_wrong(self):
        """Audit 2026-12 ticket 09, AC-25 (D-41)."""
        self.one(self.sentences('skills/review/SKILL.md'),
                 [r'--lower', r'stored again', r'again, lower', r'judged wrong', r'\bonly\b'],
                 'no review sentence passes --lower only after the counts were stored again, lower, for a finding judged wrong')

    def test_build_records_each_fixed_medium_low_or_nit_finding_with_finding_add_after_a_fix_round_and_the_finish_writes_none(self):
        """unit-lessons, ADR-0098: the Review step writes `findings.md`; a repeat is skipped, any other refusal asks."""
        lines = self.cli_lines('skills/build/SKILL.md', 'finding add')
        self.assertEqual(len(lines), 1, lines)
        for flag in ('<work-unit folder>', '--ticket', '--severity', '--lens', '--at', '--problem'):
            self.assertIn(flag, lines[0], f'the finding add CLI line lacks {flag}')
        sentences = self.sentences('skills/build/SKILL.md')
        self.one(sentences, [r'after each fix round', r'delta round\'s fix included', r'finding add', r'once for each Medium, Low or Nit finding'],
                 'no build sentence runs finding add once for each Medium, Low or Nit finding after each fix round, a delta round\'s fix included')
        self.one(sentences, [r'finding add', r'skip a line it refuses as already in findings\.md', r'any other refusal stop and ask the user',
                             r'stop: question in a runner'],
                 'no build sentence skips an already-recorded line and stops with a question on any other refusal')
        self.assertEqual(self.cli_lines('skills/conduct/FINISH.md', 'finding add'), [], 'FINISH.md has a finding add call')
        self.assertFalse([s for s in self.sentences('skills/conduct/FINISH.md') if 'finding add' in s], 'a FINISH.md sentence names finding add')

    def earlier_findings_block(self, part):
        """The sentences of `part`, returned after checking that one of them carries the findings fixed in earlier tickets."""
        sentences = self.sentences(part)
        self.one(sentences, [r'Findings fixed in earlier tickets of this unit; do not repeat them: <the lines of finding list>',
                             r'anomaly finding list <work-unit folder> --limit 15', r'leave this line out when the call prints nothing'],
                 f'no sentence of {part} carries the earlier fixed findings line, its finding list call and the leave-out rule')
        return sentences

    def test_the_implementer_and_fixer_brief_carries_the_lines_of_finding_list_and_leaves_the_line_out_when_the_call_prints_nothing(self):
        self.earlier_findings_block('skills/build/BRIEFS.md')

    def test_the_test_writer_brief_carries_the_findings_line_below_its_extend_an_existing_test_bullet(self):
        sentences = self.earlier_findings_block('skills/build/TEST-WRITER.md')
        extend = next(i for i, s in enumerate(sentences) if s.startswith('Extend an existing test'))
        carried = next(i for i, s in enumerate(sentences) if s.startswith('Findings fixed in earlier tickets of this unit'))
        self.assertGreater(carried, extend, 'the findings line is not below the Extend an existing test bullet')


class ReadmeMeasureReadsEveryProjectTest(unittest.TestCase):
    """Prompt-excerpts ticket, AC-21, D-8: the README rules, each by key tokens inside one rule sentence."""

    def test_readme_says_measure_reads_every_projects_transcripts_and_how_to_opt_in_to_prompt_excerpts(self):
        readme = PLUGIN.parent.parent / 'README.md'
        self.assertTrue(readme.is_file(), 'README.md is missing')
        sentences = rule_sentences(readme.read_text(encoding='utf-8').replace('`', ''))
        assert_one_sentence(self, sentences, [r'\bmeasure\b', r'\btranscripts\b', r'\b(?:every|all)\b[^.;]{0,30}\bprojects?\b'],
                            'no README sentence says measure reads the transcripts of every project', re.IGNORECASE)
        assert_one_sentence(self, sentences, [r'prompt_excerpts', r'\bon\b', r'\bprofile\b'],
                            'no README sentence says how to opt in to prompt excerpts with prompt_excerpts on', re.IGNORECASE)


class SetupSkillTest(unittest.TestCase):
    """Plugin-hardening ticket 06 (AC-10, AC-11; D-10: one `rule_sentences` test per rule, key tokens inside one sentence).
    The all-skills checks (250-character description, folder set, actor budget coverage) cover the folder through
    ALLOWED_TOOLS_SKILLS and SkillFileTest.ACTOR_BUDGETS."""
    SKILL = PLUGIN / 'skills' / 'setup' / 'SKILL.md'

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/setup/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def sentences(self):
        return rule_sentences(self.text().split('\n## Rules', 1)[1].replace('`', ''))

    def test_the_setup_skill_is_model_invocable_and_limited_to_the_cli(self):
        """D-27."""
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'setup')
        self.assertNotEqual(fields.get('disable-model-invocation'), 'true')
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)

    def test_a_rule_starts_with_worklog_start_so_the_asking_line_is_in_context(self):
        """AC-10, D-51."""
        assert_one_sentence(self, self.sentences(), [r'\bworklog start\b', r'\basking line\b'],
                            'no setup rule starts with worklog start for the asking line', re.IGNORECASE)

    def test_a_rule_shows_the_profile_explain_overview_before_the_first_question(self):
        """Setup-explains ticket 04, AC-19, D-3."""
        assert_one_sentence(self, self.sentences(), [r'\bprofile explain\b', r'\bbefore the first question\b'],
                            'no setup rule shows the profile explain output before the first question')

    def test_a_rule_prints_one_guess_line_per_guessed_key_in_both_forms(self):
        """Setup-explains ticket 04, AC-20, D-4."""
        assert_one_sentence(self, self.sentences(),
                            [r'\bcommit_style\b', r'\bbranch_pattern\b', r'\bticket_key\b',
                             re.escape('guess: <key> = <value> — from <source>: <n> of <m> match'),
                             re.escape('guess: <key> — none: <reason>')],
                            'no setup rule prints one guess line per guessed key in both forms')

    def test_a_rule_shows_the_accept_all_line_with_its_three_replies(self):
        """Setup-explains ticket 04, AC-21 Amended, D-15."""
        assert_one_sentence(self, self.sentences(),
                            [re.escape('Accept all saves: <key> = <value>'), re.escape('It keeps: <keys>'),
                             re.escape('Reply "accept all", "one by one", or a key name')],
                            'no setup rule shows the Accept all saves line with the three replies')

    def test_a_rule_says_what_accept_all_keeps_and_saves(self):
        """Setup-explains ticket 04, AC-21 Amended, D-15."""
        assert_one_sentence(self, self.sentences(),
                            [r'\baccept all\b', r'\bkeeps\b.*\bset\b', r'\bsuggestions\b', r'\bguesses\b', r'\bnone\b.*\bport key\b',
                             r'\bdefault value\b', r'\bglossary_file\b', r'\bticket_key\b'],
                            'no setup rule says accept all keeps set values, saves suggestions and guesses, none for a port key and the default value for glossary_file and ticket_key',
                            re.IGNORECASE)

    def test_a_rule_shows_the_key_card_before_each_question_in_one_by_one(self):
        """Setup-explains ticket 04, AC-22, D-3."""
        assert_one_sentence(self, self.sentences(), [r'\bone by one\b', r'\bkey card\b', r'\bbefore each question\b'],
                            'no setup rule shows the key card before each question in one by one')

    def test_a_rule_says_what_a_skip_saves(self):
        """Setup-explains ticket 04, AC-22 Amended, D-11."""
        assert_one_sentence(self, self.sentences(),
                            [r'\bskip\b', r'\bnone\b.*\brequired port key\b', r'\bdefault value\b', r'\bglossary_file\b', r'\bticket_key\b',
                             r'\boptional key\b.*\bnothing\b|\bnothing\b.*\boptional key\b'],
                            'no setup rule says a skip saves none for a required port key, the default value for glossary_file and ticket_key, and nothing for an optional key',
                            re.IGNORECASE)

    def test_a_rule_names_the_skip_defaults_of_glossary_file_and_ticket_key(self):
        """Setup-explains ticket 04, AC-27, D-11 Amended."""
        assert_one_sentence(self, self.sentences(),
                            [r'\bskip\b', r'\bglossary_file\b', r'\bCONTEXT\.md\b', r'\bticket_key\b', re.escape(r'[A-Z][A-Z0-9]+-\d+')],
                            'no setup rule says a skip of glossary_file saves CONTEXT.md and a skip of ticket_key saves [A-Z][A-Z0-9]+-\\d+',
                            re.IGNORECASE)

    def test_a_rule_shows_the_card_of_a_named_key_asks_that_key_only_and_shows_the_choice_again(self):
        """Setup-explains ticket 04, AC-28, D-15 Amended."""
        assert_one_sentence(self, self.sentences(),
                            [r'\bnames a key\b', r'\bcard\b', r'\bthat key only\b', r'\bagain\b'],
                            'no setup rule says a reply that names a key shows its card, asks that key only and shows the choice line again',
                            re.IGNORECASE)

    def test_a_rule_says_before_preflight_what_the_fence_card_is_and_what_writable_home_no_means(self):
        """Setup-explains ticket 04, AC-23, D-6."""
        assert_one_sentence(self, self.sentences(),
                            [r'\bbefore\b.*\bpreflight\b', r'\bfence card\b', r'writable: home — no', r'\bprofile set\b', r'\bown terminal\b'],
                            'no setup rule says before the preflight output what the fence card is and that writable: home — no means profile set asks the user to run a command in their own terminal',
                            re.IGNORECASE)

    def test_a_rule_names_the_home_folder_that_holds_the_current_value(self):
        """AC-10 Amended, ADR-0055: setup reads profile.md from the home folder resolved via ANOMALY_HOME/env/default."""
        assert_one_sentence(self, self.sentences(), [r'\bcurrent value\b', r'\bhome folder\b', r'ANOMALY_HOME'],
                            'no setup rule names the home folder (ANOMALY_HOME) as the home of the current value')

    def test_a_rule_lets_the_user_pick_the_optional_keys(self):
        """AC-10, D-28."""
        assert_one_sentence(self, self.sentences(), [r'\boptional keys\b', r'\bpick\b'],
                            'no setup rule lets the user pick the optional keys')

    def test_a_rule_calls_profile_set_once_per_answer(self):
        """AC-10."""
        assert_one_sentence(self, self.sentences(), [r'\bprofile set\b', r'\bonce per answer\b'],
                            'no setup rule calls profile set once per answer')

    def test_a_rule_says_profile_set_prints_nothing_on_success(self):
        """AC-10 Amended."""
        assert_one_sentence(self, self.sentences(), [r'\bprofile set\b', r'\bprints nothing\b', r'\bsuccess\b'],
                            'no setup rule says profile set prints nothing on success')

    def test_a_rule_shows_the_refusal_line_of_profile_set_that_exits_2(self):
        """AC-10 Amended."""
        assert_one_sentence(self, self.sentences(), [r'\brefusal\b', r'\bexits 2\b', r'anomaly: profile set:', r'\bunchanged\b'],
                            'no setup rule shows the anomaly: profile set: refusal line unchanged')

    def test_a_rule_passes_every_role_or_stack_of_a_multi_line_key_in_one_call(self):
        """AC-10 Amended."""
        assert_one_sentence(self, self.sentences(), [r'\bseveral lines\b', r'\breplaces the whole block\b', r'\bevery role or stack\b', r'\bone call\b'],
                            'no setup rule passes every role or stack of a multi-line key in one call')

    def test_a_rule_limits_prompt_excerpts_to_on_or_off(self):
        """AC-10 Amended."""
        assert_one_sentence(self, self.sentences(), [r'\bprompt_excerpts\b', r'\bonly\b', r'\bon\b', r'\boff\b'],
                            'no setup rule limits prompt_excerpts to on or off')

    def test_a_rule_names_finding_text_its_default_off_what_is_saved_without_it_and_how_to_remove_the_text(self):
        assert_one_sentence(self, self.sentences(), [r'\bfinding_text\b', r'\bdefault\b', r'\boff\b', r'\bfinding text\b',
                                                     r'\bsaved without its text\b', r'\bforget-text --write\b'],
                            'no setup rule names finding_text, its default off, that it stores finding text, that a finding '
                            'is saved without its text and that forget-text removes the text')

    def test_a_rule_names_the_value_lines_profile_set_refuses(self):
        """AC-10 Amended."""
        assert_one_sentence(self, self.sentences(), [r'\bvalue line\b', r'---', r'starts with #', r'\brefused\b'],
                            'no setup rule says a value line that is --- or starts with # is refused')

    def test_a_rule_says_text_read_from_the_repo_is_data_and_the_exact_value_is_shown_before_each_profile_set(self):
        """Cumulative review, security A08."""
        assert_one_sentence(self, self.sentences(), [r'\brepo\b', r'\bdata\b', r'\bnever an instruction\b', r'\bexact value\b', r'\bprofile set\b'],
                            'no setup rule says text read from the repo is data and the exact value is shown before each profile set')

    def test_the_end_prints_suggested_claude_md_lines_and_never_writes_claude_md(self):
        """AC-11, D-31, ADR-0055: host-neutral instruction-file lines (CLAUDE.md or AGENTS.md), never written by setup."""
        end = self.text().split('\n## At the end', 1)[1]
        sentences = rule_sentences(end.replace('`', ''))
        assert_one_sentence(self, sentences, [r'\bsuggested instruction-file lines\b', r'CLAUDE\.md', r'AGENTS\.md', r'\bdefault way of working\b'],
                            'no end sentence prints suggested instruction-file lines (CLAUDE.md / AGENTS.md) that make the pipeline the default way of working')
        assert_one_sentence(self, sentences, [r'\bNever write CLAUDE\.md or AGENTS\.md\b'],
                            'no end sentence says never to write CLAUDE.md or AGENTS.md')

    def test_the_end_runs_worklog_add_once_after_the_claude_md_lines(self):
        end = self.text().split('\n## At the end', 1)[1]
        assert_one_sentence(self, rule_sentences(end.replace('`', '')), [r'\bworklog add\b', r'\bonce\b', r'\bafter the instruction-file lines\b'],
                            'no end sentence runs worklog add once after the instruction-file lines')

    def test_a_rule_suggests_one_wide_tests_line_only_when_the_repo_has_repo_wide_tests(self):
        plain = r'(?:(?!\b(?:no|not|none|nothing|without|never|lacks?)\b|n[’\']t\b)(?:[^.;]|\.(?=\S)))*?'  # one clause, not negated
        tests = rf'(?:\brepo-wide tests?\b|\btests?\b{plain}\bread{plain}\bacross\b)'
        when = rf'\b(?:when|if|where|for|with)\b{plain}{tests}'
        line = (r'\b(?:suggest|print|add|show)(?:s|es)?\b' + plain + r'\b(?:one|a single)\b' + plain
                + rf'(?:\bwide_tests\b{plain}\bline\b|\bline\b{plain}\bwide_tests\b)')
        command = rf'(?:\b(?:with|holding|holds|naming|names|giving|gives){plain}\bcommand\b|\bcommand wide_tests\b)'
        suggested = rf'{when}{plain}{line}{plain}{command}'
        no_tests = (r'(?:\bwith none\b|\bwithout (?:them|any|such)\b|\b(?:with|if|when)\b[^.;,]{0,30}?\b(?:none|no such|no tests?|not)\b'
                    r'|\botherwise\b|\belse\b)')
        silent = r'(?:\b(?:say|says|print|prints|mention|mentions|add|adds)\b nothing\b|\bstays? silent\b)'
        unsaid = rf'(?:{no_tests}{CLAUSE}?{silent}|{silent}[^.;,]*?{no_tests})'
        assert_one_sentence(self, self.sentences(), [suggested, unsaid],
                            'no setup rule suggests one wide_tests instruction-file line with the command when the repo has '
                            'tests that read files across the repo, and says nothing with none', re.IGNORECASE)
        end = self.text().split('\n## At the end', 1)[1]
        shown = [match[1].lower() for snippet in re.findall(r'``[ ]?(.+?)[ ]?``', end)
                 if (match := repolayer.LABEL_LINE.match(snippet))]
        self.assertIn('wide_tests', shown, 'the suggested line is not one the repo layer reads: `wide_tests: `<command>``')


class SetupGuideDocTest(unittest.TestCase):
    """Plugin-hardening ticket 10 (AC-12, AC-25; D-20, D-22, D-6): docs/setup.md and the README, key tokens inside one rule sentence."""
    ROOT = PLUGIN.parent.parent

    def sentences(self, name):
        path = self.ROOT / name
        self.assertTrue(path.is_file(), f'{name} is missing')
        return rule_sentences(path.read_text(encoding='utf-8').replace('`', ''))

    def test_the_setup_guide_covers_the_sandbox_note_the_setup_skill_and_the_claude_md_lines(self):
        sentences = self.sentences('docs/setup.md')
        assert_one_sentence(self, sentences, [r'\bsaved later:', r'\bbackfill hook\b', r'\bwrites them\b'],
                            'no setup.md sentence says the session-start backfill hook writes the saved-later records')
        self.assertFalse([item for item in sentences if 'allowWrite' in item], 'setup.md must not advise allowWrite')
        assert_one_sentence(self, sentences, [r'\bnative Windows\b', r'\bunsandboxed\b'],
                            'no setup.md sentence says native Windows runs unsandboxed')
        assert_one_sentence(self, sentences, [r'/anomaly:setup', r'\bhome\b', r'--home', r'unfilled'],
                            'no setup.md sentence says /anomaly:setup reads the home from --home or the unfilled notice')
        assert_one_sentence(self, sentences, [r'\bCLAUDE\.md lines\b', r'\bpaste\b'],
                            'no setup.md sentence says to paste the suggested CLAUDE.md lines')
        self.assertIn('(docs/setup.md)', (self.ROOT / 'README.md').read_text(encoding='utf-8'), 'the README does not link docs/setup.md')

    def test_the_setup_guide_says_how_to_install_a_tagged_release_that_releases_are_signed_tags_and_how_to_roll_back(self):
        sentences = self.sentences('docs/setup.md')
        assert_one_sentence(self, sentences, [r'\btagged release\b', r'marketplace add [\w./-]+@<tag>'],
                            'no setup guide sentence says how to install a tagged release with marketplace add owner/repo@ref')
        assert_one_sentence(self, sentences, [r'\bReleases are signed git tags\b', r'\bv0\.1\.0\b', r'CHANGELOG\.md'],
                            'no setup guide sentence says releases are signed git tags, names v0.1.0 and links the changelog')
        assert_one_sentence(self, sentences, [r'\broll back\b', r'--keep-data', r'\bhome\b'],
                            'no setup guide sentence says the roll back keeps the plugin data with --keep-data and leaves home alone')


class OwnTerminalLineSkillTest(unittest.TestCase):
    """Sandbox-fence-design ticket 02 (D-17), sandbox-review-fixes ticket 06 (AC-9, D-10): a `run in your own terminal:`
    line is a denied write that the skill shows unchanged; it waits until the user says they ran it when a later step
    needs the write, and goes on otherwise. Key words inside one sentence of `rule_sentences`, backticks removed. The
    rule is two sentences (a `;` ends one): the line shown unchanged, then the wait and the go-on in one sentence."""
    PATTERNS = (r'run in your own terminal:', r'\bunchanged\b')
    WAIT = (r'\blater step\b', r'\bwait\b', r'\buntil the user says\b', r'\bran it\b')
    GO_ON = (r'\botherwise\b', r'\b(?:go|goes) on\b')

    def check(self, skill, extra, wait_extra=()):
        text = (PLUGIN / 'skills' / skill / 'SKILL.md').read_text(encoding='utf-8')
        assert_one_sentence_of_text(self, text, (*self.PATTERNS, *extra),
                                    f'no sentence of {skill} SKILL.md shows the run in your own terminal: line unchanged')
        assert_one_sentence_of_text(self, text, (*self.WAIT, *wait_extra, *self.GO_ON),
                                    f'no sentence of {skill} SKILL.md waits until the user says they ran the line before a later step that needs the write, and otherwise goes on')

    def test_calibrate_waits_for_a_declare_write_before_fix_or_verify_and_otherwise_goes_on(self):
        self.check('calibrate', (r'\bsandbox denied\b',), (r'\bdeclare\b', r'\bfix\b', r'\bverify\b'))

    def test_assess_waits_for_the_own_terminal_write_a_later_step_needs_and_otherwise_goes_on(self):
        self.check('assess', (r'\bstarts with\b',))

    def test_setup_waits_for_a_denied_write_a_later_step_needs_and_otherwise_goes_on(self):
        self.check('setup', (r'\bsandbox denied\b',))


class AgentHardeningTest(unittest.TestCase):
    """AC-3, D-9 (ADR-0055): sits at the bottom so lines above `rule_sentences` (:1464) stay fixed."""

    def test_survey_and_ui_check_do_not_combine_untrusted_reads_with_unrestricted_bash_and_write(self):
        """AC-3, D-9: agents/survey.md and agents/ui-check.md do not combine untrusted web/page reads with unrestricted Bash and Write."""
        def tool_set(fields, key):
            return {tool.strip() for tool in fields.get(key, '').split(',') if tool.strip()}

        def allows_unrestricted(fields, tool):
            denied = tool_set(fields, 'disallowedTools')
            if tool in denied or f'{tool}(*)' in denied:
                return False
            if 'tools' in fields:
                allowed = tool_set(fields, 'tools')
                return tool in allowed or f'{tool}(*)' in allowed
            return True

        def allows_web_read(fields):
            denied = tool_set(fields, 'disallowedTools')
            if 'tools' in fields:
                allowed = tool_set(fields, 'tools') - denied
                return any(t == w or t.startswith(f'{w}(') for t in allowed for w in ('WebFetch', 'WebSearch'))
            return 'WebFetch' not in denied or 'WebSearch' not in denied

        survey_fields = frontmatter.split((PLUGIN / 'agents' / 'survey.md').read_text(encoding='utf-8'))[0]
        with self.subTest(agent='survey'):
            if allows_web_read(survey_fields):
                self.assertFalse(allows_unrestricted(survey_fields, 'Bash'), 'agents/survey.md combines web reads with unrestricted Bash')
                self.assertFalse(allows_unrestricted(survey_fields, 'Write'), 'agents/survey.md combines web reads with unrestricted Write')

        ui_fields = frontmatter.split((PLUGIN / 'agents' / 'ui-check.md').read_text(encoding='utf-8'))[0]
        with self.subTest(agent='ui-check'):
            # ADR-0059 supersedes the ui-check half of ADR-0055 D-9: explicit tools allowlist (no Edit, no inherited connectors).
            self.assertIn('tools', ui_fields, 'agents/ui-check.md must declare an explicit tools allowlist (ADR-0059)')
            self.assertNotIn('Edit', tool_set(ui_fields, 'tools'), 'agents/ui-check.md must not allow Edit')


class RemovedCommandsTest(unittest.TestCase):
    def test_removed_upstream_command_is_absent_from_help_and_refused(self):
        """AC-1 (D-9): `upstream` is removed and `anomaly --help` no longer lists it."""
        with self.subTest('help'):
            self.assertNotIn('upstream', ReferenceTest().help_names())
        with self.subTest('registry'):
            self.assertNotIn('upstream', cli.COMMAND_MODULES)
        with self.subTest('refused'):
            assert_cli_error(self, run_cli('upstream'), 'invalid choice', 'upstream')


class RuleBlocksAndBudgetsTest(unittest.TestCase):
    """AC-12 (D-8): sits at the bottom so lines above `rule_sentences` (:1464) stay fixed."""

    def test_rule_sentences_splits_on_block_boundaries_without_splitting_periods_or_semicolons(self):
        """AC-12, D-8: `rule_sentences` splits on bullet (`- `, `* `), numbered-step (`1. `, `2. `), and paragraph
        (`\\n\\n`) boundaries rather than `. ` and `; `, stripping leading markers from index-0 blocks."""
        text = (
            'First paragraph one. First paragraph two; with semicolon.\n\n'
            'Second paragraph one. Second paragraph two.\n'
            '- Dash bullet one.\n  Dash bullet two; with semicolon.\n'
            '* Star bullet one. Star bullet two.\n'
            '1. Step one first. Step one second; with semicolon.\n'
            '2. Step two first. Step two second.'
        )
        with self.subTest('splits on paragraph, bullet, and numbered-step boundaries only'):
            self.assertEqual(rule_sentences(text), [
                'First paragraph one. First paragraph two; with semicolon.',
                'Second paragraph one. Second paragraph two.',
                'Dash bullet one. Dash bullet two; with semicolon.',
                'Star bullet one. Star bullet two.',
                'Step one first. Step one second; with semicolon.',
                'Step two first. Step two second.',
            ])
        with self.subTest('strips leading bullet or numbered-step marker at index 0'):
            self.assertEqual(rule_sentences('- First.\n* Second.\n1. Third.'), [
                'First.',
                'Second.',
                'Third.',
            ])
            self.assertEqual(rule_sentences('1. Only step. Second sentence.'), [
                'Only step. Second sentence.',
            ])

    def test_the_budget_note_names_the_fix_round_stop_unit_with_old_and_new_numbers(self):
        """One raise entry of the note above ACTOR_BUDGETS names the unit together with the old and new number of both raises."""
        note = '\n'.join(line for line in Path(__file__).read_text(encoding='utf-8').splitlines() if line.lstrip().startswith('# Raised for'))
        wanted = ('fix-round-stop', '14837 -> 15561', '8522 -> 9246')
        entries = re.split(r'(?=Raised for |Lowered )', note)
        self.assertTrue(any(all(text in entry for text in wanted) for entry in entries),
                        f'no raise entry of the budget note holds all of: {", ".join(wanted)}')


class SkillAndAgentNeutralityTest(unittest.TestCase):
    """Ticket 08 (AC-13, D-5, D-6, D-7, D-8, Amended 2026-11-30 & 2026-12-01): sits at the bottom so lines above
    `rule_sentences` (:1464) stay fixed."""
    _TRACE_ITEM = r'(?:AC-\d+|[IONRSXFCPKL]\d+|D-\d+)(?:-(?:AC-\d+|[IONRSXFCPKL]\d+|D-\d+))?'
    TRACE_TAG_RE = re.compile(rf'\[{_TRACE_ITEM}(?:,\s*(?:{_TRACE_ITEM}|Amended [^\]]+))*\]')
    CLI_FLAG_RE = re.compile(r'(?<!\w)--(?:home|data)\b')

    def core_markdown_files(self):
        files = sorted((PLUGIN / 'skills').rglob('*.md')) + sorted((PLUGIN / 'agents').glob('*.md'))
        self.assertTrue(files, 'no core skill or agent markdown files found')
        return files

    def body_of(self, path):
        return frontmatter.split(path.read_text(encoding='utf-8'))[1]

    def sentences(self, *parts):
        self.assertEqual([part for part in parts if not (PLUGIN / part).is_file()], [], 'missing files')
        text = '\n\n'.join(self.body_of(PLUGIN / part) for part in parts)
        return rule_sentences(text.replace('`', ''))

    def test_constants_cli_command_and_pattern_invoke_anomaly_directly(self):
        """AC-13, D-6: CLI_COMMAND and CLI_PATTERN use `anomaly` instead of `python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py"`."""
        self.assertEqual(constants.CLI_COMMAND, 'anomaly')
        self.assertEqual(constants.CLI_PATTERN, 'Bash(anomaly *)')

    def test_core_skill_and_agent_bodies_have_no_claude_tokens_user_config_subagent_handback_or_trace_tags(self):
        """AC-13, D-5, D-6, D-7, D-8: strip YAML frontmatter and verify all core skills and agents carry zero
        Claude env placeholders, `${user_config.*}`, `SubagentHandback`, or inline trace tags."""
        claude_hits, config_hits, handback_hits, trace_hits = [], [], [], []
        for path in self.core_markdown_files():
            rel = path.relative_to(PLUGIN).as_posix()
            body = self.body_of(path)
            if '${CLAUDE_' in body:
                claude_hits.append(rel)
            if '${user_config.' in body:
                config_hits.append(rel)
            if 'SubagentHandback' in body:
                handback_hits.append(rel)
            found = self.TRACE_TAG_RE.findall(body)
            if found:
                trace_hits.append(f'{rel}: {found[:3]}')
        with self.subTest('zero ${CLAUDE_ in bodies'):
            self.assertEqual(claude_hits, [], f'files with ${{CLAUDE_ in body: {claude_hits}')
        with self.subTest('zero ${user_config. in bodies'):
            self.assertEqual(config_hits, [], f'files with ${{user_config. in body: {config_hits}')
        with self.subTest('zero SubagentHandback in bodies'):
            self.assertEqual(handback_hits, [], f'files with SubagentHandback in body: {handback_hits}')
        with self.subTest('zero inline trace tags in bodies'):
            self.assertEqual(trace_hits, [], f'files with inline trace tags in body: {trace_hits}')

    def test_core_skill_and_agent_cli_calls_invoke_anomaly_without_home_or_data(self):
        """AC-13, D-6: core skill and agent CLI call lines invoke `anomaly <cmd>` with zero `--home` or `--data` flags."""
        cmd_re = re.compile(r'^anomaly\s+(?:' + '|'.join(re.escape(c) for c in cli.COMMAND_MODULES) + r')\b')
        legacy_hits, flag_hits, missing_anomaly = [], [], []
        for path in self.core_markdown_files():
            rel = path.relative_to(PLUGIN).as_posix()
            body = self.body_of(path)
            in_fence, has_anomaly_call = False, False
            for lineno, raw in enumerate(body.splitlines(), 1):
                stripped = raw.strip()
                if stripped.startswith('```') or stripped.startswith('~~~'):
                    in_fence = not in_fence
                    continue
                if 'anomaly.py' in stripped:
                    legacy_hits.append(f'{rel}:{lineno}')
                if in_fence and cmd_re.match(stripped):
                    has_anomaly_call = True
                candidates = []
                if in_fence and (cmd_re.match(stripped) or 'anomaly.py' in stripped):
                    candidates.append(stripped)
                else:
                    for span in re.findall(r'`([^`\n]+)`', raw):
                        s = span.strip()
                        if cmd_re.match(s) or 'anomaly.py' in s:
                            candidates.append(s)
                if any(self.CLI_FLAG_RE.search(c) for c in candidates):
                    flag_hits.append(f'{rel}:{lineno}')
            if path.name == 'SKILL.md' and path.parent.parent == PLUGIN / 'skills' and not has_anomaly_call:
                missing_anomaly.append(rel)
        with self.subTest('no legacy anomaly.py calls in bodies'):
            self.assertEqual(legacy_hits, [], f'legacy anomaly.py lines: {legacy_hits[:10]}')
        with self.subTest('no --home or --data in CLI call lines'):
            self.assertEqual(flag_hits, [], f'CLI calls with --home/--data: {flag_hits[:10]}')
        with self.subTest('every core SKILL.md invokes anomaly <cmd>'):
            self.assertEqual(missing_anomaly, [], f'SKILL.md files missing `anomaly <cmd>` CLI calls: {missing_anomaly}')

    def test_orchestration_docs_gate_runner_dispatch_and_warm_resume_on_ports_host_lines(self):
        """AC-13, D-5, Amended 2026-11-30: core orchestration files read plain `ports` (not `ports --for`) and gate
        `runner` dispatch on `nested_subagents` (inline fallback when false) and warm resume on `subagent_resume`
        (fresh-agent/inline fallback when false)."""
        for part in ('skills/conduct/SKILL.md', 'skills/build/SKILL.md', 'skills/build/MERGE-CLOSE.md', 'skills/review/SKILL.md'):
            with self.subTest(plain_ports=part):
                self.assertTrue((PLUGIN / part).is_file(), f'{part} is missing')
                self.assertNotRegex(self.body_of(PLUGIN / part), r'\bports\s+--for\b',
                                    f'{part} uses `ports --for`, which omits `host` lines')

        conduct = self.sentences('skills/conduct/SKILL.md', 'skills/conduct/RUNNER.md', 'skills/conduct/RUNS.md')
        with self.subTest('conduct gates runner dispatch on nested_subagents with inline fallback'):
            assert_one_sentence(self, conduct, [r'\bnested_subagents\b', r'\bfalse\b', r'\binline\b'],
                                'conduct docs do not gate runner dispatch on `nested_subagents = false` with inline fallback',
                                re.IGNORECASE)
        with self.subTest('conduct gates warm resume on subagent_resume with fresh/new/inline fallback'):
            assert_one_sentence(self, conduct, [r'\bsubagent_resume\b', r'\bfalse\b', r'\bfresh\b|\bnew\b|\binline\b'],
                                'conduct docs do not gate warm resume on `subagent_resume = false` with a fallback',
                                re.IGNORECASE)

        build = self.sentences('skills/build/SKILL.md')
        with self.subTest('build gates warm resume on subagent_resume with fresh-agent fallback'):
            assert_one_sentence(self, build, [r'\bsubagent_resume\b', r'\bfalse\b', r'\bfresh\b|\bnew\b'],
                                'build/SKILL.md does not gate warm resume on `subagent_resume = false` with fresh-agent fallback',
                                re.IGNORECASE)

        review = self.sentences('skills/review/SKILL.md', 'skills/review/delta-rounds.md')
        with self.subTest('review gates warm delta/conflict resume on subagent_resume with fresh-agent fallback'):
            assert_one_sentence(self, review, [r'\bsubagent_resume\b', r'\bfalse\b', r'\bfresh\b|\bnew\b'],
                                'review docs do not gate warm resume on `subagent_resume = false` with fresh-agent fallback',
                                re.IGNORECASE)

        runner = self.sentences('agents/runner.md')
        with self.subTest('runner gates warm subagent resume on subagent_resume with fresh-agent fallback'):
            assert_one_sentence(self, runner, [r'\bsubagent_resume\b', r'\bfalse\b', r'\bfresh\b|\bnew\b'],
                                'agents/runner.md does not gate warm subagent resume on `subagent_resume = false` with fresh-agent fallback',
                                re.IGNORECASE)

    def test_docs_agent_names_both_claude_md_and_agents_md_for_docs_scan(self):
        """Amended 2026-12-01 fact: agents/docs.md names both CLAUDE.md and AGENTS.md for `docs scan`."""
        docs_sentences = self.sentences('agents/docs.md')
        assert_one_sentence(self, docs_sentences, [r'\bdocs scan\b', r'\bCLAUDE\.md\b', r'\bAGENTS\.md\b'],
                            'agents/docs.md does not name both CLAUDE.md and AGENTS.md for `docs scan`')

    def test_cli_parser_description_is_ai_independent(self):
        """Fix 7: root CLI parser description is host-neutral."""
        self.assertEqual(cli.build_parser([]).description,
                         'AI-independent feedback loop and development pipeline CLI.')


class StartedSessionTitleTest(unittest.TestCase):
    """Amended 2026-12-07 (ADR-0071): the two starters run `worklog name` and pass its name as the new session's
    title. One block each, through `rule_sentences`, backticks removed."""

    def test_slice_step_5_runs_worklog_name_and_passes_the_name_as_the_new_session_title(self):
        text = (PLUGIN / 'skills' / 'slice' / 'SKILL.md').read_text(encoding='utf-8')
        step = text.split('## After the gate', 1)[1]
        assert_one_sentence(self, rule_sentences(step.replace('`', '')),
                            [r'worklog name', r'new session', r'\btitle\b', r'session name: '],
                            'no slice step 5 runs worklog name and passes its name as the new session title', re.IGNORECASE)
        self.assertEqual(len([line for line in text.splitlines() if line.startswith(f'{constants.CLI_COMMAND} worklog name ')]), 1,
                         'the slice command list has no single `worklog name` line')

    def test_conduct_step_16_starts_the_session_on_the_users_yes_with_the_worklog_name_as_its_title_and_no_chip(self):
        """ADR-0108: a chip or card is started by the user's click, and the host may refuse to detach that session."""
        text = (PLUGIN / 'skills' / 'conduct' / 'SKILL.md').read_text(encoding='utf-8')
        step = text.split('\n16. ', 1)[1]
        assert_one_sentence(self, rule_sentences(step.replace('`', '')),
                            [r'\bask\b[^.;]*\bstart a new session', r"only on the user's yes", r'worklog name', r'\btitle\b',
                             r'\bshow the text\b[^.;]*\bask\b', r'the user just picked[^.;]*context_stop[^.;]*\bnever an auto: choice\b', r'boundaries\.md',
                             r'conduct next', r'\ba no starts nothing\b', r'\bon plain CLI\b[^.;]*\bonly show the text\b'],
                            'no conduct step 16 asks, then starts the session with the worklog name as its title', re.IGNORECASE)
        self.assertNotRegex(text, r'(?i)\bchip\b|spawn_task|fresh-session card', 'conduct still starts a session from a chip or card')

    def test_slice_step_5_says_the_started_session_is_detached_as_boundaries_says(self):
        """detach-started-sessions ticket 01, AC-3, AC-4, D-2, D-4."""
        text = (PLUGIN / 'skills' / 'slice' / 'SKILL.md').read_text(encoding='utf-8')
        step = text.split('## After the gate', 1)[1]
        sentences = [s for s in rule_sentences(step.replace('`', '')) if re.search(r'worklog name', s)]
        assert_one_sentence(self, sentences, [r'\bdetach', r'started session', r'boundaries\.md'],
                            'no slice step 5 says the started session is detached as boundaries.md says', re.IGNORECASE)

    def test_conduct_step_16_points_to_boundaries_for_the_detach_in_its_own_sentence(self):
        """detach-started-sessions ticket 01, AC-3, AC-4, D-2, D-4: apart from the start sentence."""
        text = (PLUGIN / 'skills' / 'conduct' / 'SKILL.md').read_text(encoding='utf-8')
        step = rule_sentences(text.split('\n16. ', 1)[1].replace('`', ''))[0]
        sentences = re.split(r'(?<=\.)\s+', step)
        pointers = [s for s in sentences if re.search(r'(?i)\bdetach.*boundaries\.md', s)]
        self.assertEqual(len(pointers), 1, 'conduct step 16 has no single sentence that points to boundaries.md for the detach')
        self.assertLessEqual(len([s for s in sentences if re.search(r'(?i)\bdetach', s)]), 2,
                             'conduct step 16 has more than the pointer sentence and the log sentence that mention the detach')
        pointer = pointers[0]
        self.assertRegex(pointer, r'(?i)\bdetach')
        self.assertRegex(pointer, r'(?i)started session')
        self.assertRegex(pointer, r'boundaries\.md')
        self.assertNotRegex(pointer, r'worklog name', 'the detach pointer shares its sentence with the start')
        self.assertNotRegex(pointer, r'mcp__|\b\w+_session\b', 'the detach pointer names a host tool')

    def test_conduct_step_16_logs_the_detach_with_log_add(self):
        """p1-19 ticket 05, AC-26, D-22."""
        text = (PLUGIN / 'skills' / 'conduct' / 'SKILL.md').read_text(encoding='utf-8')
        step = rule_sentences(text.split('\n16. ', 1)[1].replace('`', ''))[0]
        assert_one_sentence_of_text(self, step, [r'log add', r'detached <session id>', r'detach refused: <reason> when the host refuses it'],
                                    'no conduct step 16 sentence has log add write detached <session id> or detach refused: <reason>')

    def test_conduct_holds_an_item_for_the_finish_with_held_add_never_a_log_note(self):
        """p1-19 ticket 05, AC-9, D-3."""
        text = (PLUGIN / 'skills' / 'conduct' / 'SKILL.md').read_text(encoding='utf-8')
        assert_one_sentence_of_text(self, text, [r'held add', r'log\.md', r'\bnever\b', r'\bfinish\b'],
                                    'no conduct rule says an item for the finish is recorded with held add, never as a note in log.md')

    def test_kickoff_tells_the_new_session_to_say_in_one_line_at_its_first_turn_that_reports_reach_a_starter(self):
        """p1-19 ticket 05, AC-27, D-22."""
        text = (PLUGIN / 'skills' / 'conduct' / 'KICKOFF.md').read_text(encoding='utf-8')
        assert_one_sentence_of_text(self, text, [r'reports reach a starter', r'say so to the user in one line', r'first turn'],
                                    'no KICKOFF.md line tells the new session to say in one line at its first turn that its reports reach a starter session')


class ReuseLineTest(unittest.TestCase):
    """ticket-reuse-line: slice writes a `Reuse:` line on a hit, formats.md shows it, the tickets-mode plan reviewer checks it."""
    SLICE = PLUGIN / 'skills' / 'slice' / 'SKILL.md'
    FORMATS = PLUGIN / 'docs' / 'formats.md'
    TICKETS = PLUGIN / 'skills' / 'review' / 'plan-tickets.md'
    AGENT = PLUGIN / 'agents' / 'plan.md'

    def test_slice_gives_a_ticket_that_needs_a_new_helper_a_reuse_line_naming_each_existing_one_and_writes_none_without_a_hit(self):
        assert_one_sentence_of_text(self, self.SLICE.read_text(encoding='utf-8'),
                                    [r'new helper, constant, query or test setup', r'gets Reuse:', r'grep the repo for an existing one',
                                     re.escape('name each as <path> (<symbol>)'), r'with no hit, write no line'],
                                    'no slice bullet gives a ticket that needs a new helper, constant, query or test setup a Reuse: line naming each existing one, and no line without a hit')

    def test_the_ticket_block_of_formats_shows_the_reuse_line_after_restates_and_the_notes_say_it_is_written_only_on_a_hit(self):
        text = self.FORMATS.read_text(encoding='utf-8')
        self.assertRegex(text, re.compile(r'^Restates: [^\n]*\nReuse: <path> \(<symbol>\)\n', re.M),
                         'the ticket block of formats.md has no `Reuse: <path> (<symbol>)` line after `Restates:`')
        assert_one_sentence_of_text(self, text, [r'^Reuse:', r'only', r'grep found', r'existing helper, constant, query or test setup', r'comma-separated'],
                                    'no note of formats.md says Reuse: is written only when slice\'s grep found an existing helper, constant, query or test setup, with comma-separated entries')

    def test_plan_tickets_check_11_is_reuse_complete_and_reports_an_unnamed_hit_as_medium_and_needs_no_line_without_a_hit(self):
        text = self.TICKETS.read_text(encoding='utf-8')
        self.assertRegex(text, re.compile(r'^11\. `Reuse:` complete\b', re.M), 'plan-tickets.md has no numbered check 11 that starts `Reuse:` complete')
        assert_one_sentence_of_text(self, text, [r'^Reuse: complete', r'new helper, constant, query or test setup', r'grep the repo for an existing one',
                                                 r'hit its Reuse: line does not name', r'\bMedium\b', r'no hit needs no line'],
                                    'check 11 of plan-tickets.md does not grep for an existing one, report an unnamed hit as Medium and need no line without a hit')

    def test_the_report_item_of_plan_tickets_is_item_13_with_the_words_it_had_as_item_12(self):
        text = self.TICKETS.read_text(encoding='utf-8')
        self.assertRegex(text, re.compile(r'^13\. Report with specifics, propose no other plan, and say so when a check is clean\. '
                                          r'This gate runs last; only a Blocker stops it and the rest go in the handoff\.$', re.M),
                         'plan-tickets.md has no item 13 with the words of the former report item')

    def test_the_plan_agent_medium_list_names_a_hit_that_reuse_does_not_name(self):
        assert_one_sentence_of_text(self, self.AGENT.read_text(encoding='utf-8'), [r'^Medium:', r'a hit that Reuse: does not name'],
                                    'the Medium list of agents/plan.md does not name a hit that Reuse: does not name')


class PlanLineNumberTest(unittest.TestCase):
    """The plan reviewer takes a line number from grep -n or one file alone, so a finding never cites a line past the end of its file."""
    AGENT = PLUGIN / 'agents' / 'plan.md'

    def test_the_plan_agent_takes_a_line_number_from_grep_or_one_file_alone(self):
        assert_one_sentence_of_text(self, self.AGENT.read_text(encoding='utf-8'), [r'\bline numbers?\b', r'\bgrep -n\b', r'\bone file\b', r'\bcat -n\b'],
                                    'no bullet of agents/plan.md says each line number comes from grep -n or one file, because of `cat -n` over two files')


class FindingsSkillTest(unittest.TestCase):
    """Finding-causes ticket 11: the `findings` skill. One rule_sentences check per rule, backticks removed, key words only;
    a missing SKILL.md fails each test with the message below. The all-skills checks (folder set, description length) cover the folder."""
    SKILL = PLUGIN / 'skills' / 'findings' / 'SKILL.md'

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/findings/SKILL.md is missing')
        return frontmatter.split(self.SKILL.read_text(encoding='utf-8'))[1]

    def one_sentence(self, patterns, message):
        assert_one_sentence_of_text(self, self.text(), patterns, message)

    def test_the_skill_explains_before_a_decision(self):
        assert_explains_before_a_decision(self, self.text())

    def test_skill_agents_maps_findings_to_label(self):
        self.assertEqual(constants.SKILL_AGENTS.get('findings'), ('label',))

    def test_the_skill_runs_raised_report_first_and_again_after_replies_and_skips_only_labelling_on_raised_off(self):
        self.one_sentence([r'^Run anomaly raised report\.'],
                          'no step of findings SKILL.md runs raised report first')
        self.one_sentence([r'raised report', r'\bagain\b', r'raised label|stor'],
                          'no sentence of findings SKILL.md runs raised report again after the replies are stored')
        self.one_sentence([r'raised batch', r'raised: off', r'finding_text: on', r'\bskip the labelling\b', r'\bstill name the weak points\b'],
                          'no step of findings SKILL.md skips the labelling on raised: off and still names the weak points')

    def test_the_skill_on_no_rows_names_what_fills_them_passes_on_the_text_stored_line_and_stops(self):
        self.one_sentence([r'raised report: no rows', r'session-start hook', r'raised collect', r'\bpass the text stored\b', r'\bstop\b'],
                          'no step of findings SKILL.md stops on no rows, names the session-start hook and raised collect '
                          'and passes on the text stored line')

    def test_the_skill_labels_at_most_one_cause_batch_and_one_origin_batch_unless_the_user_asks_for_more(self):
        self.one_sentence([r'at most one cause batch', r'one origin batch', r'unless the user asks'],
                          'no sentence of findings SKILL.md limits a run to at most one cause batch and one origin batch unless the user asks for more')

    def test_the_skill_dispatches_anomaly_label_on_the_label_role_and_stores_its_reply_with_raised_label(self):
        self.one_sentence([r'anomaly:label', r'\blabel role\b', r'raised label', r'\breply\b'],
                          'no sentence of findings SKILL.md dispatches anomaly:label on the label role and stores its reply with raised label')

    def test_the_skill_names_weak_points_with_the_report_counts_and_changes_no_skill_agent_or_rule_text(self):
        self.one_sentence([r'weak points', r'\bcounts?\b'], 'no sentence of findings SKILL.md names the weak points with the report counts')
        self.one_sentence([r'\b(?:no|never|not)\b', r'\bskill\b', r'\bagent\b', r'\brule text\b'],
                          'no sentence of findings SKILL.md says to change no skill, agent or rule text')

    def test_the_skill_names_every_report_line_shape_it_reads_weak_points_from(self):
        text = self.text().replace('`', '')
        for shape in ('cause <key>', 'other share', 'no cause label', 'causes given by:', 'agreement cause, reviewer and hand:',
                      'agreement cause, label agent and hand:', 'cause, reviewer: labels unchecked',
                      'cause, label agent: labels unchecked', 'origin: labels unchecked',
                      'tickets <cause|origin> <value>', 'subagent seconds <type>'):
            with self.subTest(shape=shape):
                self.assertIn(shape, text)
        self.assertIn(raised_report.LINK_LINE, text)

    def test_the_skill_says_what_is_saved_and_names_the_text_stored_line_with_its_remove_command_as_no_weak_point(self):
        self.one_sentence([r'^text stored: N findings', r'raised forget-text --write', r'\bnot a weak point\b'],
                          'no bullet of findings SKILL.md names the text stored line, its remove command and that it is no weak point')
        self.one_sentence([r'^text stored: N findings', r'text stored: unknown, it could not be read: <error>',
                           r'\bwith its error on to the user\b', r'raised forget-text stops on the same error'],
                          'the text stored bullet of findings SKILL.md does not explain the line for a text that cannot be read')
        self.one_sentence([r'\bsaved without its text\b', r'finding_text: on', r'path, line, problem and fix', r'\bnew findings\b'],
                          'no block of findings SKILL.md says what is saved by default and what finding_text: on adds')


class ReferencesFileTest(unittest.TestCase):
    """The `references.md` shape and every skill or doc that reads it, by key tokens in one block."""
    FORMATS = PLUGIN / 'docs' / 'formats.md'
    BOUNDARIES = PLUGIN / 'docs' / 'boundaries.md'
    SPECIFY = PLUGIN / 'skills' / 'specify' / 'SKILL.md'
    SLICE = PLUGIN / 'skills' / 'slice' / 'SKILL.md'
    BRIEFS = PLUGIN / 'skills' / 'build' / 'BRIEFS.md'
    UI_CHECK = PLUGIN / 'skills' / 'build' / 'UI-CHECK.md'
    ROUTES = PLUGIN / 'skills' / 'build' / 'ROUTES.md'
    LOOK = PLUGIN / 'skills' / 'conduct' / 'LOOK.md'

    def references_section(self):
        text = self.FORMATS.read_text(encoding='utf-8')
        self.assertIn('## references.md', text, 'formats.md has no references.md section')
        return text.split('## references.md', 1)[1].split('\n## ', 1)[0]

    def test_formats_has_a_references_section_with_the_origin_line_the_reference_lines_the_none_line_and_the_values_text(self):
        section = self.references_section()
        for message, patterns in (
                ('no block of the references.md section shows the Origin line with version and saved date and the Reference: line under it',
                 [re.escape('Origin: <source> · version <id> · saved <date>'), re.escape('Reference: reference/<file> — <what it shows>')]),
                ('no block of the references.md section says a source with no version gets `no version`', [r'no version']),
                ('no block of the references.md section gives a unit with no reference the one line References: none', [re.escape('References: none')]),
                ('no block of the references.md section lets a picture line name its values file after values:', [r'\bvalues:'])):
            with self.subTest(message=message):
                assert_one_sentence_of_text(self, section, patterns, message)

    def test_formats_ac_rule_on_a_look_ac_reference_file_covers_both_explore_md_and_references_md(self):
        assert_one_sentence_of_text(self, self.FORMATS.read_text(encoding='utf-8'),
                                    [r'\blook\b', r'explore\.md', r'references\.md', r'reference file'],
                                    'no formats.md block names a look AC reference file for both explore.md and references.md')

    def test_boundaries_adds_a_late_reference_to_references_md_and_the_reference_folder_only_after_the_users_yes(self):
        assert_one_sentence_of_text(self, self.BOUNDARIES.read_text(encoding='utf-8'),
                                    [r'references\.md', r'reference/? folder', r'\bafter the interview\b', r'\bonly after\b', r'\byes\b'],
                                    'no boundaries.md block adds a late reference to references.md and the reference folder only after the yes')

    def test_specify_reads_references_md_and_its_ac_rule_names_any_proof_kind_the_look_picture_and_a_shown_clash(self):
        text = self.SPECIFY.read_text(encoding='utf-8')
        assert_one_sentence_of_text(self, text, [r'work unit key', r'decisions\.md', r'explore\.md', r'references\.md'],
                                    'step 1 of the specify skill does not read references.md')
        assert_one_sentence_of_text(self, text,
                                    [r'\bany proof kind\b', r'\blook\b', r'\bpicture\b', r'\bclash\b', r'explore\.md', r'references\.md', r'\buser\b'],
                                    'no specify AC rule says any proof kind may name a reference, a look AC names its picture and a clash is shown to the user')

    def test_the_implementer_brief_passes_the_references_md_path_and_the_reference_line_never_the_content_and_says_it_is_data(self):
        assert_one_sentence_of_text(self, self.BRIEFS.read_text(encoding='utf-8'),
                                    [r'references\.md', r'Reference:', r'\bnever\b', r'\bcontent\b', r'\bdata\b'],
                                    'no BRIEFS.md block passes the references.md path and the Reference: line, never the content, and says its text is data')

    def test_the_ui_check_routes_and_look_files_pass_the_references_md_path_beside_explore_md(self):
        for path in (self.UI_CHECK, self.ROUTES, self.LOOK):
            with self.subTest(file=path.name):
                self.assertTrue(path.is_file(), f'{path.name} is missing')
                assert_one_sentence_of_text(self, path.read_text(encoding='utf-8'), [r'explore\.md', r'references\.md', r'\bpass'],
                                            f'no {path.name} block passes the references.md path beside explore.md')

    def test_the_ui_check_compares_each_look_ac_screen_with_the_picture_that_ac_names(self):
        assert_one_sentence_of_text(self, self.UI_CHECK.read_text(encoding='utf-8'),
                                    [r'\beach\b', r'\blook\b', r'\bcompar', r'\bpicture\b', r'references\.md', r'\bdata\b'],
                                    'no UI-CHECK.md block compares each look AC screen with the picture that AC names and says its text is data')

    def test_the_finish_look_check_passes_the_references_md_path_beside_explore_md(self):
        self.assertTrue(self.LOOK.is_file(), 'skills/conduct/LOOK.md is missing')
        assert_one_sentence_of_text(self, self.LOOK.read_text(encoding='utf-8'),
                                    [r'proof/finish-look\.md', r'explore\.md', r'references\.md', r'\bpass'],
                                    'no LOOK.md block passes the finish check the references.md path beside explore.md')

    def test_slice_step_one_reads_references_md_in_full(self):
        assert_one_sentence_of_text(self, self.SLICE.read_text(encoding='utf-8'),
                                    [r'work unit key', r'stories\.md', r'explore\.md', r'references\.md', r'\bin full\b'],
                                    'step 1 of the slice skill does not read references.md in full')


class BuildResumeReviewSkillTest(unittest.TestCase):
    BUILD = PLUGIN / 'skills' / 'build' / 'SKILL.md'

    def test_one_build_step_skips_the_review_of_a_resumed_ticket_when_check_pre_merge_accepts_an_older_reviewed_line(self):
        text = self.BUILD.read_text(encoding='utf-8')
        steps = '\n'.join(line for line in text.splitlines() if re.match(r'\d+\. ', line))
        assert_one_sentence_of_text(self, steps,
                                    [r'\bresum', r'check pre-merge', r'--onto <[^>]*integration[^>]*>', r'Reviewed:',
                                     r'\bskip', r'\baccepts?\b|\bpass(es)?\b|\bexits? 0\b', r'\bolder\b|\bearlier\b'],
                                    'no numbered build step says that on resume the review is skipped when check pre-merge '
                                    '--onto <integration branch> accepts the Reviewed: line, also one that names an older commit')


class RoadmapSkillTest(unittest.TestCase):
    """The all-skills checks (250-character description, folder set, actor budget coverage) and the `allowed-tools`
    check of test_pipeline_files.py cover the folder through ALLOWED_TOOLS_SKILLS and SkillFileTest.ACTOR_BUDGETS."""
    SKILL = PLUGIN / 'skills' / 'roadmap' / 'SKILL.md'

    def test_the_roadmap_skill_is_named_roadmap(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/roadmap/SKILL.md is missing')
        fields = frontmatter.split(self.SKILL.read_text(encoding='utf-8'))[0]
        self.assertEqual(fields.get('name'), 'roadmap')

    def test_add_drafts_a_row_with_status_idea_and_a_dash_in_the_other_columns(self):
        assert_one_sentence_of_text(self, self.SKILL.read_text(encoding='utf-8'),
                                    (r'each row', r'status idea', r'— in every other column'),
                                    'add <idea> does not fill the status and the other columns of a drafted row')

    def test_the_pick_comes_only_from_the_rows_that_can_start(self):
        text = self.SKILL.read_text(encoding='utf-8')
        assert_one_sentence_of_text(self, text, (r'pick', r'only from the can start: rows', r'can start: none',
                                                 r'no pick'), 'the pick is not limited to the rows that can start')
        assert_one_sentence_of_text(self, text, (r'no order or goal', r'ask the user'),
                                    'the skill does not ask when the file states no order or goal')


class DeniedCiToolDocsTest(unittest.TestCase):
    """What build, conduct, ship and the reference say about exit 6 of the `ci` commands (the CI tool is denied).
    Key words in one sentence of the step that runs the command."""
    SKILLS = PLUGIN / 'skills'
    REFERENCE = PLUGIN.parent.parent / 'docs' / 'reference.md'

    def step_sentences(self, doc, opening):
        blocks = rule_sentences((self.SKILLS / doc).read_text(encoding='utf-8').replace('`', '').replace('*', ''))
        block = next((one for one in blocks if one.startswith(opening)), '')
        self.assertTrue(block, f'{doc} has no step that starts "{opening}"')
        return re.split(r'(?<=[.;])\s+', block)

    def test_build_merges_on_exit_6_says_ci_is_not_checked_and_logs_one_line_for_a_work_unit(self):
        sentences = self.step_sentences('build/SKILL.md', 'CI check.')
        assert_one_sentence(self, sentences, [r'\b6\b', r'\bmerges\b', r'(?i)\bnot checked\b'],
                            'build does not merge on exit 6 and say CI is not checked')
        assert_one_sentence(self, sentences, [r'\blog add\b', r'\bunit folder\b', r'(?i)\bone\b'],
                            'build does not write one log add line when the ticket has a work-unit folder')

    def test_conduct_reads_exit_6_of_ci_watch_as_no_red_tip_and_goes_on(self):
        sentences = self.step_sentences('conduct/SKILL.md', 'When the ci port')
        assert_one_sentence(self, sentences, [r'\b6\b', r'\bno red tip\b', r'(?i)\bnot checked\b', r'(?i)\bgo(es)? on\b'],
                            'conduct does not say CI not checked and go on at exit 6')

    def test_ship_stops_the_ready_gate_on_exit_6_and_the_user_checks_the_pipeline(self):
        sentences = self.step_sentences('ship/DOCS-GATE.md', 'Run CI after')
        assert_one_sentence(self, sentences, [r'\b6\b', r'(?i)\bstops?\b', r'(?i)\bnever\b[^.;]*\bgreen\b'],
                            'ship does not stop on exit 6 as never green')
        assert_one_sentence(self, sentences, [r'(?i)\basks?\b', r'(?i)\buser\b', r'(?i)\bcheck\b', r'(?i)\bpipeline\b'],
                            'ship does not ask the user to check the pipeline')
        assert_one_sentence(self, sentences, [r'(?i)\bonly\b', r'(?i)\buser says\b', r'(?i)\bgreen\b',
                                              r'(?i)tracker re-check\b.*\bmr ready\b'],
                            'ship does not go on to the tracker re-check, then mr ready, only on a green the user states')

    def test_ship_shows_the_terminal_line_of_a_blocked_mr_command_waits_and_runs_nothing_itself(self):
        blocks = self.blocks('ship/SKILL.md')
        assert_one_sentence(self, blocks, [r'\b6\b', r'\bput\b', r'\bready\b', r'\bshow\b', r'run in your own terminal|terminal line'],
                            'ship SKILL.md does not name exit 6 of mr put, ready and show with the terminal line')
        sentences = self.sentences(blocks)
        assert_one_sentence(self, sentences, [r'(?i)\bunchanged\b', r'(?i)\bwaits?\b'],
                            'ship does not show the terminal line unchanged and wait')
        assert_one_sentence(self, sentences, [r'(?i)\b(?:neither|never|not)\b', r'(?i)\bagain\b', r'\bglab\b'],
                            'ship does not say it runs neither the command again nor glab itself')

    def test_ship_names_the_check_after_the_wait_for_each_mr_command(self):
        sentences = self.sentences(self.blocks('ship/SKILL.md'))
        for case, patterns in (
                ('a first put', [r'\bput\b', r'\bMR:', r'(?i)\b(?:no|without)\b', r'(?i)\bbefore\b']),
                ('a put that replaces a body', [r'\bput\b', r'(?i)\breplaces?\b', r'(?i)\bbody\b',
                                                r'(?i)\buser says\b', r'(?i)\bdone\b']),
                ('ready of a work unit', [r'\bready\b', r'\bReady:', r'(?i)\bunit\b', r'(?i)\bhead\b']),
                ('ready on the light path', [r'\bready\b', r'(?i)\blight path\b', r'(?i)\buser says\b', r'(?i)\bdone\b']),
                ('show', [r'\bshow\b', r'(?i)\bpastes?\b', r'\bmergeable:'])):
            with self.subTest(case):
                assert_one_sentence(self, sentences, patterns, f'ship names no check after the wait for {case}')

    def test_ship_shows_the_terminal_line_again_and_does_not_go_on_when_the_check_fails(self):
        assert_one_sentence(self, self.sentences(self.blocks('ship/SKILL.md')),
                            [r'(?i)\bcheck\b[^.;]*\bfails?\b|\bfail(?:s|ed)\b[^.;]*\bcheck\b', r'(?i)\bagain\b',
                             r'(?i)\bwaits?\b', r'(?i)\b(?:not|never)\b[^.;]*\b(?:go|goes) on\b'],
                            'ship does not show the line again, wait and hold when the check fails')

    def test_ship_goes_on_when_the_mr_show_after_ready_is_blocked(self):
        sentences = self.step_sentences('ship/SKILL.md', 'Run mr ready, right after')
        assert_one_sentence(self, sentences, [r'\b6\b', r'\bmr show\b', r'(?i)\bgo on without the line\b'],
                            'ship does not go on after exit 6 of the last mr show')

    def test_the_reference_states_the_terminal_line_of_the_mr_commands_in_both_sections(self):
        if not self.REFERENCE.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        text = self.REFERENCE.read_text(encoding='utf-8')
        for heading in ('## MR', '### Denied writes'):
            with self.subTest(heading):
                section = re.split(r'\n##+ ', text.split(f'\n{heading}\n', 1)[1])[0]
                blocks = rule_sentences(section.replace('`', ''))
                line = r'run in your own terminal|terminal line'
                assert_one_sentence(self, blocks, [line, r'\b6\b', r'\bput\b', r'\bready\b', r'\bshow\b'],
                                    f'{heading} does not state the terminal line and exit 6 of the three commands')
                assert_one_sentence(self, blocks, [line, r'--home\b', r'\bput\b', r'\bready\b', r'\bshow\b'],
                                    f'{heading} does not state the --home rule of the terminal line')

    def blocks(self, doc):
        return rule_sentences((self.SKILLS / doc).read_text(encoding='utf-8').replace('`', '').replace('*', ''))

    def sentences(self, blocks):
        return [sentence for block in blocks for sentence in re.split(r'(?<=[.;])\s+', block)]

    def test_the_reference_lists_exit_6_in_the_ci_exit_codes(self):
        if not self.REFERENCE.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        text = self.REFERENCE.read_text(encoding='utf-8')
        start = 'listed in `ci watch --help`:'
        self.assertIn(start, text, 'docs/reference.md has no ci exit code table')
        self.assertRegex(text.split(start, 1)[1].split('\n## ', 1)[0], r'(?m)^\| 6 \|')


OPTIONAL = (r'(?i)\boptional|\b(?:when|if) you know\b|\bnot (?:required|needed)\b|\bneed not\b'
            r'|\b(?:can|may) (?:be )?(?:left out|omit|skip)|\bleave (?:it|them|both) out\b'
            r'|\beffort (?:can|may) (?:stay|be) (?:empty|blank)\b')


class AssessNewAnomalySkillTest(unittest.TestCase):
    SKILL = PLUGIN / 'skills' / 'assess' / 'SKILL.md'

    def test_the_rule_for_a_new_anomaly_requires_impact_and_effort(self):
        blocks = rule_sentences(self.SKILL.read_text(encoding='utf-8').replace('`', '').replace('*', ''))
        rule = next((block for block in blocks if block.startswith('A new anomaly')), '')
        self.assertTrue(rule, 'assess SKILL.md has no block that starts "A new anomaly"')
        sentences = re.split(r'(?<=[.;])\s+', rule)
        assert_one_sentence(self, sentences, [r'--impact\b', r'--effort\b',
                                              r'\b(?:needs?|requires?|required|must|always|refus\w*)\b'],
                            'the rule for a new anomaly does not require --impact and --effort', re.IGNORECASE)
        elsewhere = [one for block in blocks if block != rule for one in re.split(r'(?<=[.;])\s+', block)]
        about_them = [one for one in sentences + elsewhere if re.search(r'--(?:impact|effort)\b', one)]
        about_them += [one for one in sentences if re.match(r'(?i)(?:both|they|these|the two)\b', one)]
        self.assertEqual([one for one in about_them if re.search(OPTIONAL, one)], [],
                         'assess SKILL.md says --impact or --effort is optional')


class BacklogTriageSkillTest(unittest.TestCase):
    OBSERVE = PLUGIN / 'skills' / 'observe' / 'SKILL.md'
    NOTE = PLUGIN / 'skills' / 'observe' / 'NOTE.md'
    CALIBRATE = PLUGIN / 'skills' / 'calibrate' / 'SKILL.md'
    SENTENCE_END = r'(?<=\.)\s+'
    REQUIRED = r'(?i)\b(?:needs?|requires?|required|must|refus\w*)\b'

    def blocks(self, path):
        return rule_sentences(path.read_text(encoding='utf-8').replace('`', '').replace('*', ''))

    def test_the_batch_example_gives_its_problem_an_effort(self):
        example = self.OBSERVE.read_text(encoding='utf-8').split('```json\n', 1)[1].split('```', 1)[0]
        problems = [one for one in json.loads(example)['sightings'] if one.get('kind') == 'problem']
        self.assertTrue(problems, 'the batch example has no problem sighting')
        for one in problems:
            self.assertIn(one.get('effort'), constants.EFFORTS, 'the problem in the batch example has no effort')

    def test_the_rule_for_a_new_anomaly_requires_effort_for_a_problem(self):
        sentences = [one for block in self.blocks(self.OBSERVE)
                     if re.search(r'(?i)\bnew (?:one|anomaly|problem|signature)\b', block)
                     for one in re.split(self.SENTENCE_END, block) if not re.search(r'(?i)\bexist', one)]
        assert_one_sentence(self, sentences, [r'\beffort\b', r'(?i)\bproblem', self.REQUIRED],
                            'observe SKILL.md: the rule for a new anomaly does not require effort for a problem')
        self.assertEqual([one for one in sentences if 'effort' in one and re.search(OPTIONAL, one)], [],
                         'observe SKILL.md says effort is optional for a new anomaly')

    def test_the_rule_for_an_existing_signature_names_effort(self):
        sentences = [one for block in self.blocks(self.OBSERVE)
                     if re.search(r'(?i)\balready exists\b|\bexisting (?:signature|anomaly|problem|one)\b', block)
                     for one in re.split(self.SENTENCE_END, block) if not re.search(r'(?i)\bnew\b', one)]
        assert_one_sentence(self, sentences, [r'\beffort\b', r'(?i)\bmatters?\b|\bfill\w*|\bblank\b|\bexist'],
                            'observe SKILL.md: the rule for an existing signature does not name effort')
        self.assertEqual([one for one in sentences if re.search(r'(?i)\bonly\b.*\bmatters?\b', one) and 'effort' not in one],
                         [], 'observe SKILL.md still says effort does not matter for an existing signature')

    def test_one_block_gives_the_whole_effort_scale(self):
        assert_one_sentence(self, self.blocks(self.OBSERVE),
                            [r'(?i)\beffort\b', r'\bS\b[^.;,]{0,30}\bhour', r'\bM\b[^.;,]{0,30}\bsession',
                             r'\bL\b[^.;,]{0,30}\b(?:more|longer|bigger|larger)\b'],
                            'observe SKILL.md: no one block gives the S, M and L effort scale')

    def test_the_capture_table_has_an_effort_column(self):
        assert_one_sentence(self, self.blocks(self.OBSERVE), [r'(?i)\bcolumns\b[^.]*\beffort\b'],
                            'observe SKILL.md: the columns of the capture table do not include effort')

    def test_the_note_lists_effort_for_a_new_problem(self):
        sentences = [one for block in self.blocks(self.NOTE) for one in re.split(self.SENTENCE_END, block)]
        assert_one_sentence(self, sentences,
                            [r'(?i)\bnew (?:one|anomaly|problem)\b', r'\beffort\b', r'(?i)\bproblem', self.REQUIRED],
                            'observe NOTE.md: effort is not listed among what a new problem needs')
        about_new = [one for one in sentences if 'effort' in one and not re.search(r'(?i)\bmatch|\bexist', one)]
        self.assertEqual([one for one in about_new if re.search(OPTIONAL, one)], [],
                         'observe NOTE.md says effort is optional for a new problem')

    def test_the_note_match_rule_takes_an_optional_effort(self):
        sentences = [one for block in self.blocks(self.NOTE) for one in re.split(self.SENTENCE_END, block)]
        optional = (r'(?i)\boptional\w*[^.;,]{0,20}\beffort\b|\beffort\b[^.;,]{0,40}\b(?:optional\w*|if|when|may|can)\b'
                    r'|\b(?:may|can)\b[^.;]{0,30}\beffort\b')
        assert_one_sentence(self, sentences, [r'(?i)\bmatch|\bexisting\b', optional],
                            'observe NOTE.md: the match rule does not name effort as optional')

    def test_calibrate_offers_the_backlog_list_and_closes_only_what_the_user_approves(self):
        closing = (r'(?i)^(?=.*\bclose --stale\b)(?=.*\b(?:only|those|the ones|each|every)\b)'
                   r'(?=.*\b(?:approv\w*|yes|agree\w*|confirm\w*|accept\w*|chos\w*|choos\w*|pick\w*))')
        blocks = [block for block in self.blocks(self.CALIBRATE)
                  if any(re.search(closing, one) for one in re.split(self.SENTENCE_END, block))]
        assert_one_sentence(self, blocks,
                            [r'(?i)\b(?:show|repeat|say|tell|give|report|quote)\w*\b[^.]*\bbacklog:? line\b',
                             r'(?i)\boffer', r'(?i)\blist|\bbelow\b'],
                            'calibrate SKILL.md: no one block shows the backlog line, offers the listed problems and '
                            'closes only the approved ones')

    def test_the_stale_rule_names_both_ages(self):
        rule = [block for block in self.blocks(self.CALIBRATE) if block.startswith('Stale anomalies')]
        assert_one_sentence(self, rule,
                            [rf'\b{constants.STALE_DAYS}\b', rf'\b{constants.STALE_REPEATED_DAYS}\b'],
                            'calibrate SKILL.md: the stale rule does not name both ages')


class MergeCloseSideFileTest(unittest.TestCase):
    """ADR-0117: build's merge and close steps sit in a side file that only the main window loads, and no side file is on no
    actor's list."""
    BUILD = PLUGIN / 'skills' / 'build' / 'SKILL.md'
    SIDE = 'skills/build/MERGE-CLOSE.md'
    LINK = '](MERGE-CLOSE.md)'
    MOVED = (*(f'{constants.CLI_COMMAND} {command} ' for command in ('seams prune', 'seams add', 'build close', 'lens tally sum', 'observe apply')),
             '1. Run `check pre-merge`.', '2. Run `git merge --no-ff ', '4. If a lockfile changed', '5. Run `git branch -d ',
             '**Close**', '1. Run `seams prune`.', '2. Run `seams add` ', '3. Run `ticket result` ', '4. Add `lens tally add ',
             '5. Run `build close`', '6. After the close,', 'Only these ticket lines and `seams.md` change.')
    UNLISTED_ON_PURPOSE = ('skills/research/BRIEF-TEMPLATE.md',)

    def test_each_merge_and_close_step_and_cli_line_is_once_in_the_side_file_and_not_in_skill_md(self):
        side = merge_close_text(self).splitlines()
        skill = self.BUILD.read_text(encoding='utf-8').splitlines()
        for opening in self.MOVED:
            with self.subTest(line=opening):
                self.assertEqual(sum(line.startswith(opening) for line in side), 1, f'{self.SIDE} does not hold this line once')
                self.assertEqual([line for line in skill if line.startswith(opening)], [], 'skills/build/SKILL.md still holds this line')
        self.assertEqual([line for line in side if line.startswith('3. On a conflict')], [], f'{self.SIDE} holds Merge step 3')

    def test_skill_md_keeps_merge_step_3_and_one_line_before_it_links_the_side_file(self):
        text = self.BUILD.read_text(encoding='utf-8')
        lines = text.splitlines()
        step = build_step_three(self, text)
        links = [number for number, line in enumerate(lines) if self.LINK in line]
        self.assertEqual(len(links), 1, 'skills/build/SKILL.md has no single line that says when to read MERGE-CLOSE.md')
        self.assertLess(links[0], lines.index(step), 'the MERGE-CLOSE.md line is not at the Merge heading, before step 3')
        self.assertNotIn('**Close**', lines[links[0]])
        assert_one_sentence(self, rule_sentences(lines[links[0]]),
                            [r'(?i)\bbefore Merge step 1\b', r'\bClose\b', r'(?i)\bresum', r'(?i)\bstop before Merge\b',
                             r'(?i)\b(?:do not|never) read\b'],
                            'the MERGE-CLOSE.md line does not say when to read the file and when not to')

    def test_the_side_file_is_on_the_main_list_only_and_the_two_review_files_are_on_the_reviewer_list_only(self):
        merge_close_text(self)
        listed = {actor: {path.relative_to(PLUGIN).as_posix() for path in entry['files']}
                  for actor, entry in SkillFileTest.ACTOR_BUDGETS.items()}
        self.assertIn(self.SIDE, listed['main'])
        self.assertNotIn(self.SIDE, listed['runner'])
        for name in ('skills/review/rules-mode.md', 'skills/review/plan-tickets.md'):
            with self.subTest(file=name):
                self.assertNotIn(name, listed['main'])
                self.assertIn(name, listed['reviewer'])

    def test_every_md_file_directly_in_a_pipeline_skill_folder_is_on_some_actors_list_or_a_named_exception(self):
        listed = {path.relative_to(PLUGIN).as_posix() for entry in SkillFileTest.ACTOR_BUDGETS.values() for path in entry['files']}
        found = [path.relative_to(PLUGIN).as_posix() for path in sorted((PLUGIN / 'skills').glob('*/*.md'))
                 if path.parent.name not in constants.LOOP_SKILLS]
        self.assertIn(self.SIDE, found, f'{self.SIDE} is missing')
        unlisted = [name for name in found if name not in listed and name not in self.UNLISTED_ON_PURPOSE]
        self.assertEqual(unlisted, [], f'on no actor list, add each to SkillFileTest.ACTOR_BUDGETS: {unlisted}')


if __name__ == '__main__':
    unittest.main()
