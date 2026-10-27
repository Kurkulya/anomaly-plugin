import contextlib
import io
import json
import os
import re
import tempfile
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from anomaly_loop import addenda, cli, constants, frontmatter, gitrepo, lens, mr, paths, records
from tests.fixtures import NOW, PLUGIN, SID, assistant, run_cli, ts, user, write_jsonl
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
        for name in ('measure', 'index', 'digest'):
            self.assertTrue(callable(parser.parse_args([name]).handler))


class SkillFileTest(unittest.TestCase):
    SKILL_MAX_BYTES = 8 * 1024    # a pipeline skill's SKILL.md; the four loop skills are out of this check
    BUILD_SKILL_MAX_BYTES = 11600  # build only: the model_pick tally, the sum and the apply calls (model-roles ticket 07, 2026-10-10); +13: a delta round after any fix round (calibrate-fixes-1 ticket 05); +40: the port's no-ticket fallback (2026-10-12); +69: the home fallback line (calibrate 2026-10-21); +153: the proof-kind routes, ROUTES.md load line and green-step commits (workflow-routes ticket 03, 2026-10-22); +350: the stop before Merge entry and conduct's entry at Merge (autopilot-runner ticket 06, 2026-10-23); +581: the high_cap stop, the background verify beside ui_check, last_ticket from frontier and the frontier and log add CLI lines, 331 past D-63 with the user's approval (autopilot-runner ticket 08, 2026-10-23); +203: review fixes: the light path asks, the ports line, once per ticket, the look route, exit 1 (autopilot-runner ticket 08 review, 2026-10-23; the user approved the raise); +73: observe's auto mode after a direct last-ticket close, past D-63 with the user's approval (autopilot-runner ticket 10, 2026-10-23); +14: the skill named, the direct-call case joined to the last-ticket condition (autopilot-runner ticket 10 review, 2026-10-23; the user approved the raise); +93: the full verify starts with run_in_background, waits for its notice and keeps the tip still (verify-in-background, 2026-10-26; the user approved the raise); +445: the small-diff combined review (+12, ticket 04) and the rest as headroom, of which the finish fixes take +100 (10801 → 11170) (time-levers-ab ticket 03, 2026-10-26; the user approved the raise 10805 → 11250); -213: the fresh fixer removed, the cap at the file's size plus 100 (10937 + 100 = 11037) (time-levers-ab ticket 06, D-46, 2026-10-26); +563: D-29's raise for cost-levers tickets 02, 04 and 05, of which ticket 02's model_pick_wide line, the CLI pair and the no-model_pick wording take +197 (11002 → 11199) (cost-levers, D-29, 2026-10-27; the user approved the raise 11037 → 11600), and ticket 04's `anomaly:ui-check` in Verify step 4 +26 (11199 → 11225), and ticket 05's `anomaly:fix` routing and the first-implementer owner +251 (11225 → 11476)
    CONDUCT_SKILL_MAX_BYTES = 9 * 1024 + 1884  # conduct only: the fix-branch and research dispatches name roles and effort (model-roles cumulative review, 2026-10-10); +162: the fix merge subject and the `mr finish` call (mr-body-finish-results ticket 04, 2026-10-21); +137: the delta round's open findings and the no-call case (same ticket, review fix, 2026-10-21); +128: the two pointer lines to WAVES.md, in Run and in Finish (workflow-routes ticket 06, 2026-10-23); +57: the runner dispatch and its pointer to RUNNER.md (autopilot-runner ticket 04, 2026-10-23); +371: the `conduct next` call, the steps that act on its action and the auto: lines, 128 past D-63's +300 with the user's approval (autopilot-runner ticket 05, 2026-10-23); +151: held `decision` Amended lines asked at the next real stop and before the fresh-session card (autopilot-runner ticket 07, 2026-10-23; the user approved going past D-63); +129: `ticket amend` after the yes, a no writes none, the inline source and the next-wave stop (autopilot-runner ticket 07 review, 2026-10-23; the user approved the raise); +27: observe's auto mode after ship replaces ship's offer, past D-63 with the user's approval (autopilot-runner ticket 10, 2026-10-23); +8: the skill named (autopilot-runner ticket 10 review, 2026-10-23; the user approved the raise); +89: step 14 routes fresh_session and finish, the next real stop named, the D-n form and /clear after observe (autopilot-runner finish fixes, 2026-10-23; the user approved the raise); +74: the over budget mark on the MR size line (autopilot-pilot ticket 01, 2026-10-24; the user approved the raise); +52: `done` in step 8's actions and the `fresh session` log line in step 15 (autopilot-pilot ticket 02, 2026-10-24; the user approved the raise); +48: the `pilot` argument prints the kickoff text as plain text, no chip, in step 16 (autopilot-pilot ticket 03, 2026-10-24; the user approved the raise); +7: the AC-49 trace on step 13 (autopilot-pilot finish, 2026-10-24; the user approved the raise); +294: the `mr cleanup` CLI line and the start-step sentence (time-levers ticket 06, D-32, 2026-10-25); +100: one `log add` with several texts, the `ci watch` failure lines, `<unit folder>/NN` (time-levers-ab ticket 02, D-43, 2026-10-26); +50: D-29's raise, of which ticket 04's `anomaly:ui-check` in step 19 takes +20 (11048 → 11068) (cost-levers ticket 04, D-29, 2026-10-27; the user approved the raise)
    AGENT_MAX_BYTES = 6 * 1024
    RULES_DOC_MAX_BYTES = 2 * 1024   # the rules-mode doc of the feature agent, loaded only in that mode
    RULES_DOC = PLUGIN / 'skills' / 'review' / 'rules-mode.md'
    REVIEW_BRIEF_MAX_BYTES = 3 * 1024 - 91   # the review skill's reviewer brief doc, loaded at dispatch; its last section is for the main window (AC-53); +147: the SubagentHandback and agent-ID line (autopilot-runner ticket 04, 2026-10-23); +252: `fact` lines written under `amend_facts`, `decision` lines handed back under conduct (autopilot-runner ticket 07, 2026-10-23); -490: those Amended-line rules moved to AMENDED.md, a pointer stays (autopilot-runner ticket 07 review, 2026-10-23)
    DOCS_AGENT = PLUGIN / 'agents' / 'docs.md'
    REVIEW_SKILL = PLUGIN / 'skills' / 'review' / 'SKILL.md'
    REVIEW_BRIEF = PLUGIN / 'skills' / 'review' / 'BRIEFS.md'
    BUILD_SKILL = PLUGIN / 'skills' / 'build' / 'SKILL.md'
    BUILD_UI_DOC = BUILD_SKILL.parent / 'UI-CHECK.md'
    BUILD_DOCS = {   # the build skill's extra docs, each loaded only when used (AC-42), and their budgets
        'BRIEFS.md': 3 * 1024 + 512,  # the implementer brief, loaded at dispatch (raised by autopilot-followups D-18)
        'TEST-WRITER.md': 2 * 1024 + 512,  # the test-writer brief, loaded at dispatch (raised by autopilot-followups D-18)
        'WORKTREE.md': 2 * 1024,      # the commit recipe, loaded only inside a worktree
        BUILD_UI_DOC.name: 3 * 1024,  # the UI walkthrough, loaded only when Verify step 4 runs
        'ROUTES.md': 3 * 1024,        # the route rules, loaded only for a ticket with a non-behaviour AC (workflow-routes ticket 03)
    }
    REVIEW_SKILL_MAX_BYTES = 8 * 1024 + 328   # review only: the D-11 delta rule, a round for every fixed finding (calibrate-fixes-1 ticket 05); +89: one more round for a Medium the fix round wrote (calibrate 2026-10-18); +72: the home fallback line (calibrate 2026-10-21); +127: combined mode for an all-look-or-docs ticket (workflow-routes ticket 03, 2026-10-22); +16: conduct also dispatches the UI walkthrough (workflow-routes cumulative review, 2026-10-23)
    SPECIFY_SKILL_MAX_BYTES = 8 * 1024 + 19   # specify only: the explore.md read and the tagged example ACs (workflow-routes ticket 04, 2026-10-23)
    SKILL_CAPS = {'build': BUILD_SKILL_MAX_BYTES, 'conduct': CONDUCT_SKILL_MAX_BYTES, 'review': REVIEW_SKILL_MAX_BYTES, 'specify': SPECIFY_SKILL_MAX_BYTES}   # skill folder -> its own cap; the others take SKILL_MAX_BYTES
    def skills(self):
        return sorted((PLUGIN / 'skills').glob('*/SKILL.md'))

    def agents(self):
        """Every Markdown file under agents/, at any depth: Claude Code loads each one as an agent."""
        return sorted((PLUGIN / 'agents').rglob('*.md'))

    def test_the_skills_are_exactly_the_four_loop_skills_and_the_pipeline_skills(self):
        self.assertEqual({path.parent.name for path in self.skills()}, {*constants.LOOP_SKILLS, *ALLOWED_TOOLS_SKILLS})

    def test_every_skill_and_agent_description_fits_in_250_characters(self):
        for path in self.skills() + self.agents():
            description = frontmatter.split(path.read_text(encoding='utf-8'))[0].get('description', '')
            with self.subTest(file=path.relative_to(PLUGIN).as_posix()):
                self.assertTrue(description)
                self.assertLessEqual(len(description), 250)

    def test_every_pipeline_skill_fits_in_8_KB_and_every_agent_in_6_KB(self):
        for path in self.skills():
            if path.parent.name not in constants.LOOP_SKILLS:
                with self.subTest(skill=path.parent.name):
                    cap = self.SKILL_CAPS.get(path.parent.name, self.SKILL_MAX_BYTES)
                    self.assertLessEqual(path.stat().st_size, cap)
        for path in self.agents():
            with self.subTest(agent=path.stem):
                self.assertLessEqual(path.stat().st_size, self.AGENT_MAX_BYTES)

    def test_the_agents_are_the_reviewers_the_docs_agent_facts_digest_survey_implement_test_writer_runner_stress_ui_check_and_fix_each_with_its_own_tools_and_no_pinned_model(self):
        """AC-52: the docs agent is the fifth file; the size, description and tools checks run over every agent,
        so they cover it once the file exists. AC-8, D-29: facts and digest are the sixth and seventh; AC-15, D-2, D-21: survey the eighth; AC-9: implement and test-writer the ninth and tenth; AC-1, D-44: runner the eleventh; AC-9, D-14: stress the twelfth, reads and searches only; AC-13, D-22: ui-check the thirteenth, no tools line; AC-15, D-25 (cost-levers ticket 05): fix the fourteenth, the implementer's tools;
        the reviewers and the docs agent keep Bash, facts reads and searches only, digest reads and fetches, survey also runs Bash, writes files and searches and fetches the web, implement, test-writer and fix also edit and write files, runner also takes Agent, Skill and SendMessage."""
        review_tools = ['Read', 'Grep', 'Glob', 'Bash']
        build_tools = ['Read', 'Grep', 'Glob', 'Bash', 'Edit', 'Write']   # AC-9: implement and test-writer, the core defaults of the implementer and test_writer ports; AC-15: fix, the implementer's tools
        tools = {**dict.fromkeys([*lens.core_lenses(), lens.PLAN_LENS, self.DOCS_AGENT.stem], review_tools),   # plan: the plan-gate reviewer, outside the core lenses; docs: the docs audit's checks 4 and 5
                 **dict.fromkeys(['implement', 'test-writer', 'fix'], build_tools),
                 'facts': ['Read', 'Grep', 'Glob'], 'digest': ['Read', 'WebFetch'], 'survey': ['Read', 'Grep', 'Glob', 'Bash', 'Write', 'WebSearch', 'WebFetch'], 'runner': ['Agent', 'Skill', 'Bash', 'Read', 'Write', 'Grep', 'Glob', 'SendMessage'],
                 'stress': ['Read', 'Grep', 'Glob'],   # AC-9, D-14: read-only, replies with its findings
                 'ui-check': None}   # AC-13, D-22: no tools line, so it inherits the host's browser tools; the denials are in the test below
        self.assertEqual({path.stem for path in self.agents()}, set(tools))
        for path in self.agents():
            fields = frontmatter.split(path.read_text(encoding='utf-8'))[0]
            with self.subTest(agent=path.stem):
                self.assertEqual(fields.get('name'), path.stem)
                if tools[path.stem] is None:
                    self.assertNotIn('tools', fields)
                else:
                    self.assertEqual([tool.strip() for tool in fields.get('tools', '').split(',')], tools[path.stem])
                self.assertNotIn('model', fields)

    def test_the_ui_check_agent_denies_edit_and_notebook_edit_and_reports_one_line_per_ui_ac(self):
        """AC-13, D-22, Amended 2026-10-27: agents/ui-check.md sets no `tools` line (checked in the agents test above) and
        denies Edit and NotebookEdit through `disallowedTools`, Write stays allowed (the walkthrough writes its report);
        its description says it reports one line per UI AC."""
        path = PLUGIN / 'agents' / 'ui-check.md'
        self.assertTrue(path.is_file(), 'agents/ui-check.md is missing')
        fields = frontmatter.split(path.read_text(encoding='utf-8'))[0]
        self.assertEqual({tool.strip() for tool in fields.get('disallowedTools', '').split(',')}, {'Edit', 'NotebookEdit'})
        self.assertRegex(fields.get('description', ''), r'(?i)\bone line\b[^.;]*\bUI AC\b')

    def test_the_stress_agent_file_holds_each_of_the_three_lenses(self):
        """AC-9, D-7, D-17: one sentence of the agent body (not the frontmatter description) states each lens."""
        body = frontmatter.split((PLUGIN / 'agents' / 'stress.md').read_text(encoding='utf-8'))[1]
        sentences = rule_sentences(body.replace('`', ''))
        for lens_name, token in (('redteam', r'\battacks\b'), ('premortem', r'\bsix months\b'), ('blindspots', r'\bdoes not discuss\b')):
            with self.subTest(lens=lens_name):
                assert_one_sentence(self, sentences, (rf'\bThe {lens_name} lens\b', token), f'stress.md states no {lens_name} lens')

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
                self.assertIn('anomaly:digest', text)
                self.assertRegex(text, self.role_mention('digest'))

    def test_interview_diagnose_and_conduct_send_facts_to_the_facts_agent_and_no_skill_names_the_lookup_agent(self):
        """AC-9, Amended 2026-10-10: `anomaly:facts` is the only facts agent; `anomaly:lookup` is not built."""
        for skill in ('interview', 'diagnose', 'conduct'):
            text = (PLUGIN / 'skills' / skill / 'SKILL.md').read_text(encoding='utf-8')
            with self.subTest(skill=skill):
                self.assertIn('anomaly:facts', text)
                self.assertIsNone(self.OLD_FACTS_DISPATCH.search(text))
        for path in self.dispatch_files():
            with self.subTest(file=path.relative_to(PLUGIN).as_posix()):
                self.assertNotIn('anomaly:lookup', path.read_text(encoding='utf-8'))

    def test_the_review_skill_names_the_lens_role_of_each_reviewer(self):
        """AC-4, D-3."""
        paragraph = next((text for _, text in self.paragraphs(self.REVIEW_SKILL) if '`review_code`' in text), '')
        for role, agent in (('review_code', 'code'), ('review_feature', 'feature'), ('review_security', 'security')):
            with self.subTest(role=role):
                self.assertIn(f'`{role}` for `anomaly:{agent}`', paragraph)
        with self.subTest(rule='effort'):
            self.assertRegex(paragraph, r'(?i)\beffort\b')
        sentences = rule_sentences(paragraph.replace('`', ''))
        with self.subTest(rule='combined mode'):   # cost-levers ticket 01, AC-4
            assert_one_sentence(self, sentences, (r'\breview_combined\b[^.;]*\banomaly:code\b[^.;]*\bcombined\b',),
                                'no sentence puts anomaly:code in combined mode on review_combined')
        with self.subTest(rule='ticket, delta and cumulative mode'):
            assert_one_sentence(self, sentences, (r'\breview_code\b[^.;]*\banomaly:code\b[^.;]*\bticket\b[^.;]*\bdelta\b[^.;]*\bcumulative\b',),
                                'no sentence puts anomaly:code in ticket, delta and cumulative mode on review_code')

    def test_every_dispatch_that_names_a_model_role_or_a_model_agent_also_says_to_pass_the_effort(self):
        """AC-4, Amended 2026-10-10 (ports value `<model> <effort>`): the rule is per paragraph, where a paragraph is
        one list item, table row or text block with its wrapped lines. A paragraph that names a role (`model <role>`,
        `<role> model`, `<role> role`, for every model role, `implement` and `implement_wide` included) or the agent `anomaly:facts`,
        `anomaly:digest`, `anomaly:docs` or `anomaly:survey`, the phrase "model role(s)" or a backticked lens role (the review
        skill's model line) must also hold the word `effort`."""
        dispatches = [self.role_mention(role) for role in self.DISPATCH_ROLES]
        dispatches.append(re.compile(r'\banomaly:(?:facts|digest|docs|survey)\b|(?i:\bmodel roles?\b)|`review_(?:code|feature|security)`'))
        for path in self.dispatch_files():
            for number, text in self.paragraphs(path):
                if any(pattern.search(text) for pattern in dispatches):
                    with self.subTest(at=f'{path.relative_to(PLUGIN).as_posix()}:{number}'):
                        self.assertRegex(text, r'(?i)\beffort\b')

    def test_build_and_conduct_dispatch_the_implementer_on_the_ticket_model_role_and_the_test_writer_on_implement(self):
        """AC-16: the implementer paragraph reads the ticket's `Model:` line and names `implement_wide`; the
        test-writer paragraph never does (build names `implement` for it). Located by the dispatch phrases both
        files hold today, so a missing paragraph fails loudly. The effort rule is the test above."""
        parallel = PLUGIN / 'skills' / 'conduct' / 'PARALLEL.md'
        self.assertNotRegex(parallel.read_text(encoding='utf-8'), r'one `implementer` agent per|one `test_writer` dispatch per')   # each runner's build dispatches them now (autopilot-runner ticket 06, AC-12)
        path, implementer, writer = self.BUILD_SKILL, r'Dispatch the `implementer` port', r'Dispatch the `test_writer` port'
        found = self.paragraphs(path)
        name = path.relative_to(PLUGIN).as_posix()
        implementers = [text for _, text in found if re.search(implementer, text)]
        writers = [text for _, text in found if re.search(writer, text)]
        with self.subTest(file=name, dispatch='implementer'):
            self.assertEqual(len(implementers), 1, implementers)
            self.assertIn('`Model:`', implementers[0])
            self.assertRegex(implementers[0], self.role_mention('implement_wide'))
        with self.subTest(file=name, dispatch='test_writer'):
            self.assertEqual(len(writers), 1, writers)
            self.assertNotIn('`Model:`', writers[0])
            self.assertNotRegex(writers[0], self.role_mention('implement_wide'))
        phrase = 'Dispatch the `test_writer` port'
        with self.subTest(file=name, dispatch='test_writer role'):
            writer = next(text for _, text in found if phrase in text)
            self.assertRegex(writer, self.role_mention('implement'))

    def test_the_digest_agent_treats_the_source_as_data_follows_no_link_in_it_and_copies_no_secret(self):
        """Security, cumulative review 2026-10-10: the agent fetches what the caller passes, so the source can carry
        an injected instruction. By key tokens, so the wording stays free."""
        text = ' '.join((PLUGIN / 'agents' / 'digest.md').read_text(encoding='utf-8').split())
        for pattern in (r'(?i)only the (?:link|source)[^.]{0,40}caller passes', r'(?i)\bdata\b[^.]{0,40}\bnever an instruction',
                        r'(?i)follow no link or path', r'(?i)never copy a secret, token or personal data'):
            with self.subTest(rule=pattern):
                self.assertRegex(text, pattern)

    def test_the_conduct_fix_branch_and_research_dispatches_and_the_diagnose_ui_check_dispatch_name_their_role_and_effort(self):
        """AC-4, AC-16, Amended 2026-10-10 (cumulative review): conduct's fix-branch implementer on `implement_wide`,
        its research agent on `deep_analysis`, diagnose's `ui_check` port on `browse`. Located by the phrases the
        paragraphs hold today; the effort word is checked here, since the effort test above sees only named roles."""
        for skill, phrase, role in (('conduct', r'One fix branch off the tip', 'implement_wide'),
                                    ('conduct', r'Research the wave needs', 'deep_analysis'),
                                    ('diagnose', r'`ui_check` port', 'browse')):
            texts = [text for _, text in self.paragraphs(PLUGIN / 'skills' / skill / 'SKILL.md') if re.search(phrase, text)]
            with self.subTest(skill=skill, dispatch=role):
                self.assertEqual(len(texts), 1, texts)
                self.assertRegex(texts[0], self.role_mention(role))
                self.assertRegex(texts[0], r'(?i)\beffort\b')

    def test_build_conduct_and_waves_dispatch_the_ui_check_walkthrough_as_the_ui_check_agent_on_the_browse_role(self):
        """AC-14, D-10: one rule sentence of each file names `anomaly:ui-check` and the `browse` role."""
        for path in (PLUGIN / 'skills' / 'build' / 'SKILL.md', PLUGIN / 'skills' / 'conduct' / 'SKILL.md',
                     PLUGIN / 'skills' / 'conduct' / 'WAVES.md'):
            with self.subTest(file=path.relative_to(PLUGIN).as_posix()):
                assert_one_sentence(self, rule_sentences(path.read_text(encoding='utf-8')),
                                    [re.escape('`anomaly:ui-check`'), re.escape('`browse`'), r'(?i)\beffort\b'],
                                    'no sentence names `anomaly:ui-check`, the `browse` role and the effort')

    def docs_agent_lines(self):
        """The docs agent's text as lines; fails while the file is missing."""
        self.assertTrue(self.DOCS_AGENT.is_file(), self.DOCS_AGENT.relative_to(PLUGIN).as_posix())
        return self.DOCS_AGENT.read_text(encoding='utf-8').splitlines()

    def test_the_docs_agent_names_the_finding_line_shape_the_other_agents_print(self):
        """AC-52: the shape line of code, feature and plan (security adds a label field, so it is not the model)."""
        shape = (f'- [<{"|".join(constants.FINDING_SEVERITIES)}>] <path>:<line> — <problem> — fix: <fix> '
                 f'— <{"|".join(constants.FINDING_STATES)}>')
        self.assertIn(shape, self.docs_agent_lines())
        for name in ('code', 'feature', 'plan'):
            with self.subTest(agent=name):
                self.assertIn(shape, (PLUGIN / 'agents' / f'{name}.md').read_text(encoding='utf-8').splitlines())

    def test_the_docs_agent_names_both_checks_the_unrecorded_decision_commit_and_the_drifted_adr_claim(self):
        """AC-52: one line each, so a check named only in passing does not count."""
        lines = self.docs_agent_lines()
        self.assertTrue(any(re.search(r'commit', line, re.I) and re.search(r'decision', line, re.I)
                            and re.search(r'ADR', line) for line in lines), 'commit + decision + ADR on one line')
        self.assertTrue(any(re.search(r'ADR', line) and re.search(r'no longer match|drift|moved away', line, re.I)
                            for line in lines), 'ADR + drift on one line')

    def test_the_docs_agent_reads_the_adr_folder_the_caller_passes_and_each_unit_adr_folder_and_states_no_fallback(self):
        """AC-52 (Amended 2026-10-09, third line): the caller passes the ADR folder, already resolved through
        the CLI, so check.adr_folder_path stays the one owner of the fallback; each unit folder's adr/ counts
        too. No line names a fixed docs/adr or states a fallback rule."""
        lines = self.docs_agent_lines()
        text = '\n'.join(lines)
        self.assertRegex(text, r'(?i)ADR folder the caller passes')
        self.assertRegex(text, r'\bunit\b[^\n]*\badr/|\badr/[^\n]*\bunit\b')
        for line in lines:
            with self.subTest(line=line):
                self.assertNotIn('docs/adr', line)
                self.assertNotRegex(line, r'(?i)fall ?back|outside the repo|adr_folder')

    def test_the_rules_mode_doc_fits_in_2_KB_and_only_the_feature_agent_loads_it(self):
        self.assertLessEqual(self.RULES_DOC.stat().st_size, self.RULES_DOC_MAX_BYTES)
        loaders = [path.stem for path in self.agents() if 'skills/review/rules-mode.md' in path.read_text(encoding='utf-8')]
        self.assertEqual(loaders, ['feature'])

    def review_text(self):
        """The review skill's SKILL.md and its brief doc, as one text; fails while either is missing."""
        for path in (self.REVIEW_SKILL, self.REVIEW_BRIEF):
            self.assertTrue(path.is_file(), path.relative_to(PLUGIN).as_posix())
        return '\n'.join(path.read_text(encoding='utf-8') for path in (self.REVIEW_SKILL, self.REVIEW_BRIEF))

    def delta_text(self):
        """The review skill's delta rounds doc, loaded only for a delta or conflict-merge round; fails while it is missing."""
        path = self.REVIEW_SKILL.parent / 'delta-rounds.md'
        self.assertTrue(path.is_file(), path.relative_to(PLUGIN).as_posix())
        return path.read_text(encoding='utf-8')

    def test_the_review_skill_is_model_invocable_and_its_description_names_build_and_conduct(self):
        """AC-43 (the 250-character limit is the all-skills check above)."""
        self.assertTrue(self.REVIEW_SKILL.is_file())
        fields = frontmatter.split(self.REVIEW_SKILL.read_text(encoding='utf-8'))[0]
        self.assertNotIn('disable-model-invocation', fields)
        for caller in ('build', 'conduct', 'the user may'):
            self.assertIn(caller, fields.get('description', ''))

    def test_the_review_brief_doc_fits_in_3_KB_and_the_skill_links_it(self):
        """AC-53: the brief doc is loaded at dispatch, so SKILL.md names it (the 8 KB SKILL.md limit is the
        all-skills check above)."""
        self.review_text()
        self.assertLessEqual(self.REVIEW_BRIEF.stat().st_size, self.REVIEW_BRIEF_MAX_BYTES)
        self.assertIn(self.REVIEW_BRIEF.name, self.REVIEW_SKILL.read_text(encoding='utf-8'))

    def test_the_review_skill_has_a_dispatch_row_or_heading_for_each_of_the_seven_modes(self):
        """AC-45: ticket, delta, cumulative, combined and rules; plan-gate ticket 07 (AC-14): spec and tickets."""
        text = self.review_text()
        self.assertLessEqual({'spec', 'tickets'}, set(constants.REVIEW_MODES))
        for mode in constants.REVIEW_MODES:
            with self.subTest(mode=mode):
                self.assertRegex(text, re.compile(rf'^(?:\|\s*|#+\s*)`?{mode}`?\b', re.M))

    def test_every_delta_and_conflict_merge_round_starts_its_worklog_before_the_dispatch(self):
        """Dogfood AC-11: `worklog add` consumes the start, so a later round's add had none to read."""
        section = self.delta_text()
        self.assertIn('review start', section)   # time-levers-ab ticket 02: `review start` runs `worklog start`
        self.assertIn('docs-only included', section)   # calibrate-fixes-1 ticket 05: every fix round gets a delta round

    def test_the_delta_row_gives_every_agent_whose_finding_was_fixed_a_delta_round_after_any_fix_round(self):
        """Calibrate-fixes-1 ticket 05, AC-16 (D-11)."""
        text = self.REVIEW_SKILL.read_text(encoding='utf-8')
        row = ' '.join(next(line for line in text.splitlines() if line.startswith('| delta |')).split())
        self.assertIn('any fix round', row)
        self.assertIn('every agent whose finding was fixed', row)
        self.assertIn('SendMessage', row)

    def test_a_delta_round_after_only_medium_low_or_nit_fixes_reports_only_blocker_and_high_and_a_new_lower_finding_is_open(self):
        """Calibrate-fixes-1 ticket 05, AC-17 (D-11): the three clauses sit in one block of the review text."""
        text = self.REVIEW_SKILL.read_text(encoding='utf-8') + '\n\n' + self.delta_text()
        blocks = [' '.join(block.split()) for block in text.split('\n\n')]
        blocks = [block for block in blocks if 'only blocker and high' in block.lower()]
        self.assertEqual(len(blocks), 1, 'no block of the review text says a lower-fix delta round reports only Blocker and High')
        block = blocks[0]
        self.assertRegex(block.lower(), r'medium,? low,? (?:or|and) nit')
        self.assertIn('Open:', block)
        self.assertIn('no further round', block)

    def test_step_9_says_an_agent_is_done_after_its_last_delta_round_or_after_its_first_when_none_of_its_findings_was_fixed(self):
        """Calibrate-fixes-1 ticket 05, AC-18 (D-11): the old "no Blocker or High" clause is replaced."""
        text = self.REVIEW_SKILL.read_text(encoding='utf-8')
        step9 = ' '.join(next(line for line in text.splitlines() if line.startswith('9. ')).split())
        self.assertIn('last delta round', step9)
        self.assertIn('none of its findings was fixed', step9)
        self.assertNotIn('had no Blocker or High', step9)

    def test_the_lens_tally_call_passes_the_serious_count_and_step_9_defines_it(self):
        """Autopilot-loop ticket 01, AC-37 (D-31): the call line carries `--serious <n>`, the accepted Blocker and High findings."""
        text = self.REVIEW_SKILL.read_text(encoding='utf-8')
        call = next(line for line in text.splitlines() if line.startswith(f'{constants.CLI_COMMAND} review close '))
        self.assertIn(':<serious>', call)   # time-levers-ab ticket 02: the tally is the `--item` of `review close`
        step9 = ' '.join(next(line for line in text.splitlines() if line.startswith('9. ')).split())
        self.assertRegex(step9, r'(?i)\bserious\b[^.;]*\bBlocker\b[^.;]*\bHigh\b')

    def test_the_same_file_line_and_cause_from_two_axes_is_marked_also_axis_and_counted_once_in_the_lens_that_owns_the_cause(self):
        """Autopilot-loop ticket 01, AC-39 (D-32): one block of the review text holds the rule and the three owners."""
        blocks = [' '.join(block.split()) for block in self.REVIEW_SKILL.read_text(encoding='utf-8').split('\n\n')]
        rule = [block for block in blocks if '`also <axis>`' in block]
        self.assertTrue(rule, 'no block of the review skill names `also <axis>`')
        block = rule[0]
        self.assertIn('file:line', block)
        self.assertIn('same cause', block)
        self.assertRegex(block, r'(?i)\bonce\b')
        self.assertRegex(block, r'(?i)correctness\W+`code`')
        self.assertRegex(block, r'(?i)\b(?:spec|docs)\b[^.]{0,20}`feature`')
        self.assertRegex(block, r'(?i)\bOWASP\b\W+`security`')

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

    def test_the_build_skill_cli_only_anomaly_rule_names_the_diagnose_repro_script_as_its_one_exception(self):
        """Adhoc 2026-10-08-durable-runnable-repro, AC-1."""
        lines = [line for line in self.build_text().splitlines() if 'goes through the CLI' in line]
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0].lower(), r'diagnose')
        self.assertRegex(lines[0].lower(), r'repro')

    def test_the_build_skill_is_model_invocable_and_its_description_names_conduct_and_an_explicit_request(self):
        """AC-29 (the 250-character limit is the all-skills check above)."""
        fields = frontmatter.split(self.build_text())[0]
        self.assertNotIn('disable-model-invocation', fields)
        description = fields.get('description', '')
        self.assertIn('conduct', description)
        self.assertIn('explicit', description.lower())
        self.assertIn('model-invocable', description.lower())

    def test_the_build_skill_links_each_doc_within_its_budget(self):
        """AC-42: each doc is loaded only when used, so SKILL.md names it (the 8 KB SKILL.md limit is the
        all-skills check above)."""
        text = self.build_text()
        for name, max_bytes in self.BUILD_DOCS.items():
            with self.subTest(doc=name):
                path = self.BUILD_SKILL.parent / name
                self.assertTrue(path.is_file(), f'skills/build/{name} is missing')
                self.assertLessEqual(path.stat().st_size, max_bytes)
                self.assertIn(name, text)

    NEVER_CUT_LINE = ('A file at its byte cap: never cut existing rule text to fit; '
                      'stop and report the file, its cap and the bytes needed.')

    NEVER_CUT_ASK = 'The main window then asks the user to raise the cap or move detail into a doc loaded only when used.'

    def test_both_build_briefs_never_cut_rule_text_to_fit_a_cap_and_have_the_main_window_ask_how_to_make_room(self):
        """AC-7 (BRIEFS.md), AC-8 (TEST-WRITER.md), D-5, D-22 and its Amended line: each brief holds the never-cut line
        and the sentence that has the main window ask the user how to make room."""
        for name in ('BRIEFS.md', 'TEST-WRITER.md'):
            with self.subTest(doc=name):
                text = ' '.join((self.BUILD_SKILL.parent / name).read_text(encoding='utf-8').split())
                self.assertIn(self.NEVER_CUT_LINE, text)
                self.assertIn(self.NEVER_CUT_ASK, text)

    def test_the_build_skill_carries_the_light_path_call_and_the_resume_check(self):
        """AC-39 (the `ticket adhoc` call) and AC-31 (the first-parent log check)."""
        text = self.build_text()
        self.assertIn(f'{constants.CLI_COMMAND} ticket adhoc', text)
        self.assertIn('--first-parent', text)

    def test_the_ui_doc_covers_the_walkthrough_items_that_can_be_checked(self):
        """AC-41: hidden-pane values marked "not meaningful", `diff.md` for a no-visual-change ticket, images copied with `cp`."""
        text = self.BUILD_UI_DOC.read_text(encoding='utf-8')
        self.assertIn('not meaningful', text)
        self.assertIn('diff.md', text)
        self.assertRegex(text, r'(?<![\w-])cp(?![\w-])')

    def test_ticket_mode_runs_a_rules_pass_on_a_brief_and_skill_pair_the_tests_line_names(self):
        """Rule-trace ticket AC-1: the trigger lives in review, so `build` SKILL.md stays unchanged (AC-2)."""
        text = self.REVIEW_SKILL.read_text(encoding='utf-8')
        # The trigger: a ticket's `Tests:` line naming `rule trace <brief path> <SKILL.md path>`.
        trigger = re.search(r'Tests:[^\n]{0,200}rule trace|rule trace[^\n]{0,200}Tests:', text, re.I)
        self.assertIsNotNone(trigger, 'no ticket-mode trigger on a `Tests:` line naming a rule trace')
        around = text[text.rfind('\n', 0, trigger.start()) + 1:].split('\n', 1)[0].lower()  # the trigger's own line
        self.assertIn('ticket', around)
        self.assertIn('combined', around)
        self.assertIn('rules mode', around)     # the extra pass is a rules-mode pass ...
        self.assertIn('anomaly:feature', around)  # ... by the feature agent
        self.assertIn('brief', around)       # on the brief ...
        self.assertIn('skill.md', around)    # ... and SKILL.md pair
        step7 = next(line for line in text.split('\n') if line.startswith('7. '))
        self.assertIn('rules pass', step7)   # `ticket reviewed` waits for the rules pass too
        self.assertNotIn('rule trace', self.build_text().lower())

    def test_a_delta_round_on_a_rule_trace_ticket_reruns_the_rules_pass_on_the_fixed_skill(self):
        """Rule-trace ticket AC-1: rules mode has no diff range, so the re-run is review's answer to a delta request."""
        section = self.delta_text().lower()
        self.assertIn('rule trace', section)
        self.assertIn('rules', section)
        self.assertRegex(section, r'fixed|again|re-?run')

    def test_the_reference_review_section_names_the_rule_trace_pass(self):
        """Rule-trace ticket AC-1."""
        reference = PLUGIN.parent.parent / 'docs' / 'reference.md'
        if not reference.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        text = reference.read_text(encoding='utf-8')
        section = text.split('## The review skill', 1)[1].split('\n## ', 1)[0].lower()
        self.assertIn('rule trace', section)
        self.assertIn('rules', section)

    def test_the_build_review_step_follows_any_fix_round_with_a_delta_round(self):
        """Calibrate-fixes-1 ticket 05, AC-30 and its Amended line (the cap test above takes the byte rise)."""
        step = ' '.join(next(line for line in self.build_text().splitlines() if line.startswith('**Review**')).split())
        self.assertIn('any fix round', step)
        self.assertIn('delta round', step)

    def test_the_build_start_section_stops_and_asks_on_an_unresolved_command_verify(self):
        """Build-unresolved-verify ticket 01, AC-1: the rule sits in Start, before the red step."""
        text = self.build_text()
        self.assertLess(text.index('## Start'), text.index('## Red first'))
        start = text.split('## Start', 1)[1].split('\n## ', 1)[0]
        rules = [line.lower() for line in start.splitlines() if 'command verify' in line]
        self.assertEqual(len(rules), 1, 'no Start rule names `command verify`')
        self.assertIn('[i2]', rules[0], 'the new clause follows the [I2] step text')
        clause = rules[0].split('[i2]', 1)[1]      # the new clause only, not the older step text
        self.assertRegex(clause, r'unresolved|empty')
        for part in ('stop', 'ask', 'command', 'repo override', 'verify:', 'never guess'):
            self.assertIn(part, clause)

    def test_the_build_key_rule_takes_the_ports_no_ticket_fallback_on_both_paths(self):
        """No-ticket branch short-readme: a ticket with no key line uses the port's no-ticket fallback, and the Light path keeps no second [I2] rule."""
        text = self.build_text()
        start = text.split('## Start', 1)[1].split('\n## ', 1)[0]
        light = text.split('## Light path', 1)[1].split('\n## ', 1)[0]
        start_rule = next(line for line in start.splitlines() if '[I2]' in line and '<key>' in line)
        light_rule = next(line for line in light.splitlines() if '[I2]' in line)
        self.assertIn('no-ticket fallback', start_rule)
        self.assertIn('Start step 2', light_rule)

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
        lines = [' '.join(line.split()) for line in self.build_text().splitlines() if self.BUILD_ROUTES.name in line]
        self.assertTrue(lines, 'SKILL.md does not name ROUTES.md')
        self.assertTrue(any(re.search(rf'(?i)non-?behaviour|not `?behaviour|\b(?:{look}|{measure}|{docs})\b', line) for line in lines),
                        'no SKILL.md line says ROUTES.md is for a ticket with a non-behaviour AC')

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
        flat = ' '.join(text.split())
        self.assertRegex(flat, r'(?i)(?:no|not|never|without|skip)[^.]{0,60}test.?writer|test.?writer[^.]{0,60}(?:not|never|skipped)')
        self.assertRegex(flat, r'(?i)\b(?:no|without|never)\b[^.]{0,40}`Red:`[^.]{0,5}line|`Red:` line[^.]{0,40}\b(?:not|never)\b')

    def test_review_picks_combined_mode_for_an_all_look_or_docs_ticket_and_ticket_mode_for_any_other_ticket_and_risk_adds_security_in_both(self):
        """Workflow-routes ticket 03, AC-19 (D-8) and its 2026-10-23 Amended line: one block of the review text holds the
        rule; ticket mode is for any other ticket (all-measure and look plus measure too), not only one with a `behaviour` AC."""
        behaviour, look, _, docs = constants.PROOF_KINDS
        blocks = [' '.join(block.split()) for block in self.review_text().split('\n\n')]
        rule = [block for block in blocks if re.search(rf'\b{look}\b', block) and 'combined' in block and 'ticket mode' in block]
        self.assertTrue(rule, 'no review block names look ACs, combined mode and ticket mode')
        block = rule[0]
        self.assertRegex(block, rf'(?is)\b(?:{look}|{docs})\b[^.]*combined|combined[^.]*\b(?:{look}|{docs})\b')
        self.assertRegex(block, rf'(?is)\b(?:all|every|only)\b[^.]*\b{look}\b')
        self.assertRegex(block, r'(?is)ticket mode[^.]*any other ticket|any other ticket[^.]*ticket mode')
        self.assertNotRegex(block, rf'(?is)(?:with|has|needs|having) an? `?{behaviour}`? AC[^.]{{0,40}}ticket mode|ticket mode[^.;]{{0,40}}(?:with|has|needs|having) an? `?{behaviour}`? AC')
        self.assertRegex(block, r'(?is)\b(?:risk|security)\b[^.]*\b(?:both|either)\b|\b(?:both|either)\b[^.]*\b(?:risk|security)\b')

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

    def test_build_review_step_and_the_code_agent_name_the_small_diff_combined_case(self):
        """Time-levers ticket 04 (Touches, Amended 2026-10-26): build/SKILL.md:67 Review names the small-diff case where it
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

    def test_routes_name_the_look_report_path_under_proof(self):
        """Workflow-routes ticket 03, review round 1: ticket 06's ui_check brief writes `.anomaly/<unit>/proof/<NN>-look.md`."""
        self.assertRegex(self.BUILD_ROUTES.read_text(encoding='utf-8') if self.BUILD_ROUTES.is_file() else '', r'proof/[^\s`]*look')

    def test_routes_give_a_parallel_look_ticket_the_wave_proof_and_no_ui_check_of_its_own(self):
        """Workflow-routes ticket 06, AC-25 and its Amended line (2026-10-23), D-30: build/SKILL.md is at its cap, so the
        `--wave` rule sits in ROUTES.md: a look ticket of a parallel wave gets `Proof: look wave <n>` through `--wave`, not its own `ui_check`."""
        sentences = rule_sentences(self.BUILD_ROUTES.read_text(encoding='utf-8'))
        self.assertTrue(any(re.search(r'(?i)\bparallel\b', s) and '--wave' in s
                            and re.search(r'(?i)\b(?:no|not|never|without|skip)\b[^.;]{0,60}`?ui_check`?|\bown `?ui_check`?', s) for s in sentences),
                        'no ROUTES.md rule gives a parallel look ticket the --wave proof and no ui_check of its own')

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

    def test_the_ui_doc_writes_its_report_to_proof_nn_look_md_and_build_states_the_exception_to_cli_only_anomaly_edits(self):
        """Workflow-routes ticket 06, AC-23 and its Amended lines (2026-10-23): the report (met or not met per look AC, with the
        screenshot names) is written to `.anomaly/<unit>/proof/<NN>-look.md`; one sentence of build's docs states that write as
        an exception to the rule that every `.anomaly` edit goes through the CLI."""
        lines = self.BUILD_UI_DOC.read_text(encoding='utf-8').splitlines()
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

    def test_the_implementer_brief_names_the_explore_branch_as_the_design_reference_and_keeps_look_code_but_rebuilds_behaviour_code(self):
        """Workflow-routes ticket 03, AC-20 (D-4) and its Amended line: with `explore.md` present the brief names its
        `Branch:` and `Tip:` lines; look code is kept, behaviour code is rebuilt under the red test."""
        _, look, _, _ = constants.PROOF_KINDS
        behaviour = constants.PROOF_KINDS[0]
        items = [' '.join(item.split()) for item in re.split(r'\n(?=- )', self.BUILD_BRIEF.read_text(encoding='utf-8'))]
        explore = [item for item in items if 'explore.md' in item]
        self.assertTrue(explore, 'the implementer brief does not name explore.md')
        self.assertTrue(any('Branch:' in item and 'Tip:' in item and re.search(r'(?i)design reference', item) for item in explore),
                        'no brief line names explore.md Branch: and Tip: as the design reference')
        kept = [item for item in items if re.search(rf'\b{look}\b', item) and re.search(rf'\b{behaviour}\b', item)]
        self.assertTrue(kept, 'no brief line says what happens to look code and to behaviour code')
        self.assertRegex(kept[0], rf'(?is)\b{look}\b[^.]*\bkept?\b|\bkeep\b[^.]*\b{look}\b')
        self.assertRegex(kept[0], rf'(?is)\b{behaviour}\b[^.]*\brebuil[dt]|\brebuil[dt][^.]*\b{behaviour}\b')
        self.assertRegex(kept[0], r'(?i)red test')

    def test_the_implementer_brief_edits_a_doc_only_when_a_docs_ac_names_it_and_leaves_other_doc_updates_to_the_finish(self):
        """Workflow-routes ticket 03, AC-21 (D-27): the Ticket line's same-change doc update is reworded to the docs-AC rule."""
        docs = constants.PROOF_KINDS[3]
        items = [' '.join(item.split()) for item in re.split(r'\n(?=- )', self.BUILD_BRIEF.read_text(encoding='utf-8'))]
        rule = [item for item in items if re.search(rf'\b{docs}\b', item) and re.search(r'(?i)\bfinish', item)]
        self.assertTrue(rule, 'no brief line ties doc edits to a docs AC and the finish')
        self.assertRegex(rule[0], rf'(?is)\b{docs}\b[^.]*\bAC\b|\bAC\b[^.]*\b{docs}\b')
        self.assertRegex(rule[0], r'(?i)docs pass|other doc')
        for item in items:
            if 'same change' in item:
                self.assertRegex(item, rf'\b{docs}\b', 'a brief line still orders a doc update in the same change with no docs AC')

    def test_the_build_commits_section_says_one_commit_per_green_step_after_the_red_commit_with_the_code_and_its_docs_together(self):
        """Workflow-routes ticket 03, AC-22 (D-12)."""
        section = ' '.join(self.build_text().split('## Commits', 1)[1].split('\n## ', 1)[0].split())
        self.assertRegex(section, r'(?i)one commit[^.]{0,40}\bgreen\b')
        self.assertRegex(section, r'(?i)red commit')
        self.assertRegex(section, r'(?is)\bcode\b[^.]{0,60}\bdocs\b')
        self.assertRegex(section, r'(?i)\btogether\b|same commit')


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

    def gaps(self, text):
        """The command groups and `<group> <action>` pairs of the help that `text` does not name."""
        groups = self.help_names()
        self.assertTrue(groups, 'no command group read from the help')
        missing = []
        for group in groups:
            if not re.search(rf'(?:anomaly\.py\s+|`){re.escape(group)}(?![\w-])', text):
                missing.append(group)
            for action in self.help_names(group):
                if not re.search(rf'(?<![\w-]){re.escape(group)}\s+(?:[\w-]+\|)*{re.escape(action)}(?![\w-])', text):
                    missing.append(f'{group} {action}')
        return missing

    def test_the_help_lists_the_groups_and_the_actions_of_a_group(self):
        self.assertIn('calibrate', self.help_names())
        self.assertIn('declare', self.help_names('calibrate'))
        self.assertEqual(self.help_names('measure'), [])

    def test_the_reference_names_every_command_group_and_every_group_action_of_the_help(self):
        if not self.REFERENCE.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        self.assertEqual(self.gaps(self.REFERENCE.read_text(encoding='utf-8')), [])

    def test_a_reference_that_misses_a_group_or_an_action_is_reported(self):
        text = ('anomaly.py measure\nanomaly.py index\nanomaly.py digest\nanomaly.py observe list\n'
                'anomaly.py assess check|record\nanomaly.py nudge\n')
        missing = self.gaps(text)
        self.assertLessEqual({'observe apply', 'calibrate', 'calibrate plan', 'calibrate merge'}, set(missing))
        self.assertNotIn('measure', missing)
        self.assertNotIn('observe list', missing)
        self.assertNotIn('assess record', missing)

    def test_the_reference_delta_line_states_the_any_fix_round_rule_and_the_blocker_and_high_only_rule(self):
        """Calibrate-fixes-1 ticket 05, AC-19: the same rule as the review skill's AC-16 and AC-17."""
        if not self.REFERENCE.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        text = self.REFERENCE.read_text(encoding='utf-8')
        item = ' '.join(text.split('- **delta**', 1)[1].split('\n- **', 1)[0].split())
        self.assertIn('any fix round', item)
        self.assertIn('whose finding was fixed', item)
        self.assertIn('only Blocker and High', item)
        self.assertIn('Open:', item)
        self.assertIn('no further round', item)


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
                                                                     '--result', 'maybe'], ['index', '--nope']):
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
                self.assertRegex(err, rf'(?:\(choose from |, ){re.escape(name)}(?:,|\))')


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

    def test_durable_output_goes_to_home_and_throwaway_state_to_data(self):
        code, _, _ = self.measure()
        self.assertEqual(code, 0)
        self.assertTrue((self.home / 'metrics.jsonl').is_file())
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ['metrics.jsonl'])
        self.assertTrue((self.data / 'measure-state.json').is_file())
        self.assertTrue((self.data / 'cache' / 'prompts.jsonl').is_file())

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

    def test_no_data_folder_is_an_error_and_writes_nothing_into_home(self):
        code, out, err = run_cli('measure', '--home', str(self.home), '--projects', str(self.projects))
        self.assertEqual(code, 2)
        self.assertIn('data folder', err)
        self.assertEqual(out, '')
        self.assertFalse(self.home.exists())

    def test_data_folder_inside_or_equal_to_home_is_an_error(self):
        for data in (self.home / 'state', self.home, self.home / 'a' / '..' / 'b'):
            code, out, err = run_cli('measure', '--home', str(self.home), '--data', str(data),
                                          '--projects', str(self.projects))
            self.assertEqual(code, 2)
            self.assertIn('inside home', err)
            self.assertEqual(out, '')
        self.assertFalse(self.home.exists())

    def test_data_folder_next_to_home_is_fine(self):
        code, _, _ = run_cli('measure', '--home', str(self.root / 'loop'),
                                  '--data', str(self.root / 'loop-data'), '--projects', str(self.projects))
        self.assertEqual(code, 0)

    def test_file_system_errors_are_reported_like_path_errors(self):
        blocker = self.root / 'blocker'
        blocker.write_text('not a folder', encoding='utf-8')
        code, out, err = run_cli('measure', '--home', str(blocker / 'home'), '--data', str(self.data),
                                      '--projects', str(self.projects))
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith('anomaly: '))
        self.assertEqual(out, '')

    def test_environment_fallbacks_for_home_data_and_projects(self):
        environ = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.home), 'CLAUDE_PLUGIN_DATA': str(self.data),
                   'ANOMALY_PROJECTS': str(self.projects)}
        code, _, _ = run_cli('measure', environ=environ)
        self.assertEqual(code, 0)
        self.assertTrue((self.home / 'metrics.jsonl').is_file())
        self.assertTrue((self.data / 'measure-state.json').is_file())

    def test_unfilled_home_placeholder_uses_the_environment_home(self):
        environ = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.home)}
        code, _, _ = run_cli('measure', '--home', '${user_config.home}', '--data', str(self.data),
                                  '--projects', str(self.projects), environ=environ)
        self.assertEqual(code, 0)
        self.assertTrue((self.home / 'metrics.jsonl').is_file())
        self.assertFalse(Path('${user_config.home}').exists())

    def test_unfilled_home_placeholder_uses_the_default_home(self):
        fake_user_folder = {'HOME': str(self.root), 'USERPROFILE': str(self.root)}
        with mock.patch.dict(os.environ, fake_user_folder):
            code, _, _ = run_cli('measure', '--home', '${user_config.home}', '--data', str(self.data),
                                      '--projects', str(self.projects))
        self.assertEqual(code, 0)
        self.assertTrue((self.root / '.claude' / 'anomaly' / 'metrics.jsonl').is_file())

    def test_unfilled_data_placeholder_is_the_no_data_folder_error(self):
        code, _, err = run_cli('measure', '--home', str(self.home), '--data', '${CLAUDE_PLUGIN_DATA}',
                                    '--projects', str(self.projects))
        self.assertEqual(code, 2)
        self.assertIn('data folder', err)
        self.assertFalse(Path('${CLAUDE_PLUGIN_DATA}').exists())

    def test_unfilled_home_placeholder_prints_a_one_line_notice_with_the_path_used(self):
        environ = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.home)}
        _, out, _ = run_cli('measure', '--home', '${user_config.home}', '--data', str(self.data),
                                 '--projects', str(self.projects), environ=environ)
        notices = [line for line in out.splitlines() if line.startswith('home:')]
        self.assertEqual(notices, [f'home: placeholder unfilled, using {self.home}'])

    def test_a_real_home_option_prints_no_notice(self):
        _, out, _ = self.measure()
        self.assertNotIn('home:', out)

    def test_the_injected_clock_reaches_the_handler(self):
        self.measure(now=datetime(2026, 10, 4, tzinfo=timezone.utc))
        cache = self.data / 'cache' / 'prompts.jsonl'
        self.assertIn('hello', cache.read_text(encoding='utf-8'))
        self.measure('--full', now=datetime(2026, 12, 31, tzinfo=timezone.utc))
        self.assertNotIn('hello', cache.read_text(encoding='utf-8'))

    def test_options_win_over_environment(self):
        environ = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.root / 'env-home'),
                   'CLAUDE_PLUGIN_DATA': str(self.root / 'env-data')}
        self.measure(environ=environ)
        self.assertTrue((self.home / 'metrics.jsonl').is_file())
        self.assertFalse((self.root / 'env-home').exists())
        self.assertFalse((self.root / 'env-data').exists())

    def test_tilde_in_home_option_is_expanded(self):
        fake_user_folder = {'HOME': str(self.root), 'USERPROFILE': str(self.root)}
        with mock.patch.dict(os.environ, fake_user_folder):
            code, _, _ = run_cli('measure', '--home', '~/loop-home', '--data', str(self.data),
                                      '--projects', str(self.projects))
        self.assertEqual(code, 0)
        self.assertTrue((self.root / 'loop-home' / 'metrics.jsonl').is_file())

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
    DOC_BUDGETS = {FORMATS.name: 8 * 1024, BOUNDARIES.name: 2 * 1024}   # shared shapes; where each planning stage ends
    REFERENCE = PLUGIN.parent.parent / 'docs' / 'reference.md'
    CONTEXT = PLUGIN.parent.parent / 'CONTEXT.md'

    def doc_text(self, path):
        self.assertTrue(path.is_file(), f'docs/{path.name} is missing')
        return path.read_text(encoding='utf-8')

    def test_each_planning_doc_exists_within_its_budget(self):
        for name, max_bytes in self.DOC_BUDGETS.items():
            with self.subTest(doc=name):
                path = self.DOCS_DIR / name
                self.assertTrue(path.is_file(), f'docs/{name} is missing')
                self.assertLessEqual(path.stat().st_size, max_bytes)

    def test_the_formats_doc_defines_each_shared_shape(self):
        """AC-3: stories.md, the D-n and T-n lines, the ticket, the log.md line, the triage words, the
        next-step offer, the ADR front block; the finish.md lines (AC-18)."""
        text = self.doc_text(self.FORMATS)
        for token in ('## stories.md', '## decisions.md', '- D-n:', '- T-n:', 'Source:', 'Avoid:', 'Amended <date>:',
                      'Key:', 'no-ticket', 'Repro:', '## log.md', 'anomaly log add', 'ACs: AC-1',
                      'ready-for-agent', 'ready-for-human (', 'needs-info', 'wontfix', '`in-progress` and `done`',
                      '/anomaly:<name>', '- Decision:', '- Revisit:', '## Out of scope', '(verbatim', '— owner:'):
            with self.subTest(token=token):
                self.assertIn(token, text)
        parts = text.split('## finish.md', 1)   # mr-body-finish-results ticket 05, AC-18: the finish file's shape
        self.assertEqual(len(parts), 2, 'formats.md has no "## finish.md" section')
        section = parts[1].split('\n## ', 1)[0]
        for label in mr.FINISH_LABELS.values():
            with self.subTest(finish_label=label):
                self.assertIn(f'{label}:', section)
        self.assertIn('mr finish', section)

    def test_the_formats_doc_names_the_key_line_through_the_key_line_port_not_as_jira(self):
        """AC-11: the ticket shape and its key-line rule name the `key_line` port (core line `Key:`). A `Jira:`
        line is no longer read (ADR-0017), so the doc does not name it."""
        text = self.doc_text(self.FORMATS)
        self.assertIn('key_line', text)
        self.assertNotIn('Jira:', text)

    def test_the_formats_doc_repro_shape_is_the_runnable_command_without_a_red_now_suffix(self):
        """Adhoc 2026-10-08-durable-runnable-repro, AC-1: `Repro: <command>` runs as written."""
        text = self.doc_text(self.FORMATS)
        self.assertIn('Repro: <command>', text)
        self.assertNotIn('(red now)', text)

    def test_the_formats_doc_says_a_look_ac_names_its_explore_file_in_the_criterion_after_the_colon(self):
        """Workflow-routes ticket 04, AC-10 and its Amended line (2026-10-23): the file is an `explore/<file>` path from a `Reference:` line."""
        look = constants.PROOF_KINDS[1]
        section = ' '.join(self.doc_text(self.FORMATS).split('## stories.md', 1)[1].split('## decisions.md', 1)[0].split())   # the section holds a fenced example with `##` lines
        self.assertRegex(section, rf'(?s)\b{look}\b.{{0,300}}explore/<[^<>]+>')
        self.assertRegex(section, r'(?i)\bafter the colon\b')

    def test_the_boundaries_doc_names_clear_the_three_stages_and_the_context_zone(self):
        """AC-4: /clear is never offered between interview, specify and slice; the ~150k zone."""
        text = self.doc_text(self.BOUNDARIES)
        plain = text.replace('`', '')
        for rule in (r'Never offer /clear between interview, specify and slice', r'Offer /clear once, after slice',
                     r'model never runs it', r'about 150k tokens'):
            with self.subTest(rule=rule):
                self.assertRegex(plain, rule)

    def test_the_reference_has_a_planning_formats_section_naming_both_docs(self):
        if not self.REFERENCE.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        parts = self.REFERENCE.read_text(encoding='utf-8').split('## Planning formats', 1)
        self.assertEqual(len(parts), 2, 'docs/reference.md has no "## Planning formats" section')
        section = parts[1].split('\n## ', 1)[0]
        for name in self.DOC_BUDGETS:
            with self.subTest(doc=name):
                self.assertIn(f'docs/{name}', section)

    def test_the_glossary_has_a_term_line_row(self):
        if not self.CONTEXT.is_file():
            self.skipTest('no CONTEXT.md two folders above the plugin: an installed copy, not the repository')
        rows = [line for line in self.CONTEXT.read_text(encoding='utf-8').splitlines()
                if line.startswith('| **term line**')]
        self.assertEqual(len(rows), 1)
        self.assertIn('T-n', rows[0])


class PlanReviewerTest(unittest.TestCase):
    """Ticket 06 (AC-12, AC-13): the read-only plan reviewer agent and its two mode docs."""
    AGENT = PLUGIN / 'agents' / 'plan.md'
    MODE_DOC_MAX_BYTES = 3 * 1024   # each mode doc, loaded only in its mode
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

    def test_the_plan_agent_names_both_modes_returns_its_report_and_loads_the_two_mode_docs(self):
        text = self.text(self.AGENT)
        lowered = text.lower()
        for mode in ('spec', 'tickets'):
            self.assertRegex(lowered, rf'`{mode}`|\b{mode} mode\b')
        self.assertRegex(lowered, r'writes? no file|no file')
        self.assertRegex(lowered, r'final message')
        for doc in ('skills/review/plan-spec.md', 'skills/review/plan-tickets.md'):
            self.assertIn(doc, text)

    def test_each_plan_mode_doc_fits_in_3_KB(self):
        for path in (self.SPEC, self.TICKETS):
            with self.subTest(doc=path.name):
                self.text(path)
                self.assertLessEqual(path.stat().st_size, self.MODE_DOC_MAX_BYTES)

    def test_spec_mode_checks_claims_testable_acs_owned_out_of_scope_lines_and_open_questions(self):
        """AC-12."""
        self.items(self.SPEC, ['Code claims', 'Tool claims', 'Testable ACs', 'Out of scope', 'Open questions'])
        text = self.text(self.SPEC)
        self.assertRegex(text, r'cite a `file:line` or a commit')
        self.assertRegex(text, r'its source, an ADR or a probe')
        self.assertRegex(text, r'names an owner')
        self.assertRegex(text, r'left at the gate is a Blocker')

    def test_spec_mode_raises_a_high_for_a_look_measure_or_docs_tag_on_an_ac_that_states_output_or_logic_a_test_can_fail_on(self):
        """Workflow-routes ticket 04, AC-11: one numbered check item holds the rule (the 3 KB doc size is the test above)."""
        _, look, measure, docs = constants.PROOF_KINDS
        items = [' '.join(item.split()) for item in re.split(r'\n(?=\d+\. )', self.text(self.SPEC)) if re.match(r'\d+\. ', item)]
        rule = [item for item in items if re.search(r'(?i)\btags?\b', item) and all(re.search(rf'\b{kind}\b', item) for kind in (look, measure, docs))]
        self.assertTrue(rule, 'no numbered check item names a look, measure or docs tag')
        self.assertEqual(len(rule), 1, rule)
        self.assertRegex(rule[0], r'\bHigh\b')
        self.assertRegex(rule[0], r'(?i)\b(?:output|logic)\b')
        self.assertRegex(rule[0], r'(?i)test[^.]{0,20}fail')

    def test_tickets_mode_checks_the_seven_slice_checks(self):
        """AC-13: ordering, invented paths, hidden dependencies, sizing, Restates overlap, AC coverage, Tests level."""
        self.items(self.TICKETS, ['Ordering', 'Invented paths', 'Hidden dependencies between parallel tickets', 'Sizing',
                                  '`Restates:` complete', 'AC coverage', '`Tests:` level per AC'])
        self.assertIn('`Covers:` is complete', self.text(self.TICKETS))
        self.assertIn('`Restates:` lists must not share a file', self.text(self.TICKETS))

    def test_tickets_mode_checks_the_model_line_against_the_slice_rule_and_reports_a_break_as_medium(self):
        """AC-15: one numbered check item names the `Model:` line, the rule's two triggers, `seams.md` and the
        severity Medium."""
        items = [line for line in self.text(self.TICKETS).splitlines() if re.match(r'\d+\. ', line) and '`Model:`' in line]
        self.assertEqual(len(items), 1, items)
        item = items[0]
        for token in ('`implement_wide`', '`Restates:`', '`Touches:`', '`seams.md`', 'Medium'):
            with self.subTest(token=token):
                self.assertIn(token, item)
        self.assertRegex(item, r'`implement`(?!_)')

    def test_both_plan_modes_flag_an_unsettled_rule_pair_as_a_blocker_only_with_a_concrete_case(self):
        """Calibrate-fixes-1 ticket 04 (AC-13, AC-14, AC-15): one numbered check item per mode doc carries the
        unsettled-pair rule, the Blocker severity, the one concrete case, and the no-case-no-Blocker line."""
        pairs = {self.SPEC: ('two rules', 'brief', 'stories', 'decisions'),
                 self.TICKETS: ('two tickets', 'its brief')}
        for path, subjects in pairs.items():
            items = [line for line in self.text(path).splitlines() if re.match(r'\d+\. ', line) and 'unsettled' in line]
            with self.subTest(doc=path.name):
                self.assertEqual(len(items), 1, items)
            item = items[0] if items else ''
            for phrase in ('are a Blocker only when', 'concrete case', 'different actions', 'not a Blocker') + subjects:
                with self.subTest(doc=path.name, phrase=phrase):
                    self.assertIn(phrase, item)

    def test_the_reference_reviewer_agents_section_names_the_plan_agent_and_both_modes(self):
        if not self.REFERENCE.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        section = self.REFERENCE.read_text(encoding='utf-8').split('## Reviewer agents', 1)[1].split('\n## ', 1)[0]
        self.assertIn('anomaly:plan', section)
        for mode in ('spec', 'tickets'):
            self.assertRegex(section, rf'`{mode}`|\b{mode}\b')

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
                self.assertIn('anomaly:plan', row)

    def test_step_1_skips_risk_and_the_diff_for_spec_and_tickets_as_for_rules(self):
        step = next(line for line in self.skill().splitlines() if line.startswith('1. '))
        self.assertRegex(step, r'(?s)(?:\bspec\b.*\btickets\b|\btickets\b.*\bspec\b).*skip|skip.*(?:\bspec\b.*\btickets\b|\btickets\b.*\bspec\b)')

    def test_the_ports_step_names_the_plan_agent_among_the_reviewers(self):
        step = next(line for line in self.skill().splitlines() if line.startswith('2. '))
        self.assertIn('anomaly:plan', step)

    def test_the_lens_step_names_the_plan_lens(self):
        step = next(line for line in self.skill().splitlines() if line.startswith('9. '))
        self.assertIn(f'`{lens.PLAN_LENS}`', step)

    def test_a_failed_read_of_the_plan_agents_mode_doc_is_answered_with_that_file_by_sendmessage(self):
        section = self.section('## When an agent\'s read fails')
        self.assertIn('anomaly:plan', section)
        for doc in ('plan-spec.md', 'plan-tickets.md'):
            with self.subTest(doc=doc):
                self.assertIn(doc, section)

    def test_a_blocker_stops_the_calling_skill_and_warnings_and_nits_go_in_its_handoff(self):
        """AC-15."""
        text = self.skill()
        lowered = text.lower()
        self.assertRegex(lowered, r'blocker[^.\n]*(stops?|halts?)[^.\n]*(calling skill|caller)'
                                  r'|(stops?|halts?)[^.\n]*(calling skill|caller)[^.\n]*blocker')
        self.assertRegex(lowered, r'warnings?[^.\n]*nits?[^.\n]*handoff|handoff[^.\n]*warnings?[^.\n]*nits?')

    def test_a_plan_mode_delta_round_rechecks_the_changed_lines_and_the_caller_passes_the_work_unit_folder(self):
        """AC-15: a fix gets a delta round from the same agent."""
        section = (self.REVIEW / 'delta-rounds.md').read_text(encoding='utf-8').lower()
        self.assertIn('anomaly:plan', section)
        self.assertRegex(section, r'stories\.md')
        self.assertRegex(section, r'decisions\.md')
        self.assertRegex(section, r'changed')
        self.assertRegex(section, r'work-unit folder')

    def test_the_plan_agent_or_the_review_brief_carries_a_delta_line_for_the_changed_lines(self):
        """Amended 2026-10-08: `agents/plan.md` had none."""
        carriers = [path for path in (self.PLAN_AGENT, self.BRIEFS)
                    if re.search(r'(?i)(delta|re-?check)[^\n]*(changed|since)|(changed|since)[^\n]*(delta|re-?check)',
                                 path.read_text(encoding='utf-8'))]
        self.assertTrue(carriers, 'neither agents/plan.md nor review/BRIEFS.md has a plan delta line')

    def test_the_reference_review_section_names_the_spec_and_tickets_modes(self):
        if not (self.ROOT / 'docs' / 'reference.md').is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        section = (self.ROOT / 'docs' / 'reference.md').read_text(encoding='utf-8').split('## The review skill', 1)[1].split('\n## ', 1)[0]
        for mode in ('spec', 'tickets'):
            with self.subTest(mode=mode):
                self.assertRegex(section, rf'`{mode}`')
        self.assertIn('anomaly:plan', section)

    def test_the_glossary_has_one_plan_gate_row_avoiding_plan_sanity_and_claim_check(self):
        context = self.ROOT / 'CONTEXT.md'
        if not context.is_file():
            self.skipTest('no CONTEXT.md two folders above the plugin: an installed copy, not the repository')
        rows = [line for line in context.read_text(encoding='utf-8').splitlines() if line.startswith('| **plan gate**')]
        self.assertEqual(len(rows), 1)
        for token in ('spec', 'tickets', 'Blocker', 'plan-sanity', 'claim check'):
            with self.subTest(token=token):
                self.assertIn(token, rows[0])

    def test_adr_0015_is_accepted_and_adr_0011_names_it_as_partly_superseding(self):
        adrs = self.ROOT / 'docs' / 'adr'
        if not adrs.is_dir():
            self.skipTest('no docs/adr two folders above the plugin: an installed copy, not the repository')
        found = sorted(adrs.glob('0015-plan-gate-in-review-and-term-lines.md'))
        self.assertEqual(len(found), 1, 'docs/adr/0015-plan-gate-in-review-and-term-lines.md is missing')
        text = found[0].read_text(encoding='utf-8')
        self.assertRegex(text, r'(?m)^# ADR-0015\b')
        self.assertRegex(text, r'(?m)^Status: Accepted\b')
        status = next(line for line in (next(adrs.glob('0011-*.md'))).read_text(encoding='utf-8').splitlines()
                      if line.startswith('Status:'))
        self.assertIn('ADR-0015', status)
        self.assertIn('partly superseded', status)


class InterviewSkillTest(unittest.TestCase):
    """Workflow-plan ticket 08 (AC-16 to AC-18): the interview skill's text, by key tokens. The rule trace
    against the brief is run by review, not here."""
    SKILL = PLUGIN / 'skills' / 'interview' / 'SKILL.md'
    ROOT = PLUGIN.parent.parent

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/interview/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def test_the_interview_skill_fits_in_8_KB_and_its_tools_are_the_cli_only(self):
        self.text()
        self.assertLessEqual(self.SKILL.stat().st_size, SkillFileTest.SKILL_MAX_BYTES)
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'interview')
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)

    def test_the_interview_skill_is_slash_only_with_a_third_person_description_that_says_so(self):
        """AC-16: `disable-model-invocation: true`; the 250-character limit is the all-skills check above."""
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('disable-model-invocation'), 'true')
        description = fields.get('description', '')
        self.assertRegex(description.lower(), r'slash[- ]only|only as a slash|slash command')
        self.assertNotRegex(description, r'(?i)^\s*(use|run|ask)\b|\b(you|your)\b')
        self.assertNotIn('model-invocable', description.lower())

    def test_it_gathers_then_lists_settled_adrs_and_decisions_before_asking_rounds_of_at_most_8_questions(self):
        """AC-16."""
        text = self.text()
        lowered = text.lower()
        self.assertIn('gather', text)
        self.assertIn('ADR', text)
        self.assertRegex(text, r'D-n|D-\d')
        self.assertIn('settled', lowered)
        self.assertLess(*(lowered.split('---', 2)[2].index(word) for word in ('settled already', '\n## a round')))
        self.assertRegex(lowered, r'(?:at most|up to|no more than|max(?:imum)?(?: of)?)\s*8\b')
        self.assertIn('Assumes:', text)
        self.assertIn('Recommend:', text)
        self.assertRegex(text, r'Conflicts:\*{0,2} <D-n / ADR-n / none>')
        self.assertIn('defaults', lowered)
        self.assertRegex(lowered, r'low[- ]risk')
        # Adhoc 2026-10-10-readable-interview-rounds, AC-1: a round is Markdown, not plain text.
        section = text.split('\n## A round', 1)[1].split('\n## ', 1)[0]
        fence = re.search(r'```\n(.*?)\n```', section, re.S)
        self.assertIsNotNone(fence, 'the "A round" section has no fenced round template')
        template = fence.group(1).splitlines()
        # Audit-skills ticket 06 (AC-24, AC-25, D-19): icons before each bold label, bold capital option letters.
        settled, pending, defaults, question, assumes = (
            '📌 **Settled already:**', '⏳ **Facts pending:**', '✅ **Taking these defaults unless you object:**',
            '❓ **Q<n> — <title>**', '🔎 **Assumes:**')
        recommend = re.compile(r'^👉 \*\*Recommend:\*\* \*\*[A-Z]\)\*\*')
        with self.subTest('the rule says Markdown with bold labels, blank lines and list options, and no "no emoji"'):
            self.assertNotIn('no emoji', section.lower())
            rule = next((line for line in section.splitlines() if line.strip()), '')
            self.assertRegex(rule.lower(), r'^markdown\b')
            self.assertRegex(rule.lower(), r'bold labels')
            self.assertRegex(rule.lower(), r'blank line')
            self.assertRegex(rule.lower(), r'options as a list')
        with self.subTest('the template puts an icon before each bold label'):
            for label in (settled, pending, defaults, question, assumes):
                self.assertTrue(any(line.startswith(label) for line in template),
                                f'the round template has no line starting with {label}')
        with self.subTest('the Recommend line names the letter as **A)** and carries the Risk and Conflicts icons'):
            line = next((line for line in template if line.startswith('👉')), '')
            self.assertRegex(line, recommend, 'the round template has no line "👉 **Recommend:** **A)**"')
            self.assertRegex(line, r'⚠️ \*\*Risk:\*\*.*🔗 \*\*Conflicts:\*\*',
                             'the Recommend line lacks "⚠️ **Risk:**" then "🔗 **Conflicts:**"')
        with self.subTest('the template lists its options with bold capital letters'):
            for letter in 'AB':
                self.assertTrue(any(line.startswith(f'- **{letter})** ') for line in template),
                                f'the round template has no option line starting "- **{letter})** "')
            self.assertFalse([line for line in template if re.match(r'- (\*\*)?[a-z]\)', line)],
                             'the round template still has a lowercase "- a) " option line')
        with self.subTest('the template has a blank line between its blocks'):
            for label in (pending, defaults, question, assumes):
                at = next((i for i, line in enumerate(template) if line.startswith(label)), None)
                self.assertIsNotNone(at, f'the round template has no line starting with {label}')
                self.assertEqual(template[at - 1], '', f'no blank line before {label}')
            at = next((i for i, line in enumerate(template) if recommend.match(line)), None)
            self.assertIsNotNone(at, 'the round template has no Recommend line naming the letter as **A)**')
            self.assertEqual(template[at - 1], '', 'no blank line before the Recommend line')
        with self.subTest('the close table and the confirm question carry no icons'):
            close = text.split('\n## The close', 1)[1]
            self.assertIn('no icons', close.lower())
            self.assertNotRegex(close, '[⌚-⏿☀-➿⭐️\U0001f000-\U0001faff]')

    def test_it_writes_d_and_t_lines_with_a_source_after_each_round_and_edits_nothing_else(self):
        """AC-17."""
        text = self.text()
        lowered = text.lower()
        self.assertIn('decisions.md', text)
        self.assertRegex(text, r'\.anomaly/<work unit>/decisions\.md')
        self.assertIn('T-n', text)
        self.assertIn('Source:', text)
        self.assertRegex(lowered, r'after each round|after every round|each round')
        self.assertRegex(lowered, r'no other file|nothing else|no other')
        self.assertRegex(lowered, r'no commit|not commit|never commit|makes no commit|do not commit')

    def test_it_closes_with_a_decisions_table_and_one_confirm_question_a_worklog_line_and_the_specify_offer(self):
        """AC-18."""
        text = self.text()
        lowered = text.lower()
        self.assertIn('table', lowered)
        self.assertRegex(lowered, r'one confirm|single confirm|confirm question')
        self.assertIn('worklog add', text)
        self.assertIn('--stage interview', text)
        self.assertIn('--feature', text)
        self.assertIn('/anomaly:specify', text)

    def test_no_question_offers_or_reopens_a_settled_adr_or_d_n_even_when_the_idea_suggests_it(self):
        """2026-10-08-interview-settled-trap-and-open-lines AC-1: the conflict is named, not asked."""
        text = self.text()
        rules = [line for line in text.splitlines()
                 if re.search(r'\bADR\b|D-n', line) and 'settled' in line.lower()
                 and 'even when' in line.lower() and 'conflict' in line.lower()]
        self.assertTrue(rules, 'no rule line holds ADR or D-n with settled, even when and conflict')
        # Adhoc 2026-10-09-interview-settled-conflict-no-question, AC-1: a part of the idea that conflicts with a
        # settled ADR or D-n becomes an out-of-scope D-n with an owner, written without a question; no option
        # offers to reopen it, in every round and also when an owner is needed.
        rule = [line for line in text.splitlines()
                if re.search(r'(?i)conflict', line) and re.search(r'(?i)out of scope', line)
                and re.search(r'(?i)owned by that ADR', line)
                and re.search(r'(?i)without (a )?question|no question', line)]
        with self.subTest('a conflicting part is an out-of-scope D-n owned by that ADR, written without a question'):
            self.assertTrue(rule, 'no line ties conflict, out of scope, owned by that ADR and without a question')
        with self.subTest('the rule holds in every round'):
            self.assertTrue(any(re.search(r'(?i)(every|any|later) round', line) for line in rule),
                            'the conflict line does not say every round')
        with self.subTest('no question or option offers to reopen it'):
            self.assertRegex(text, r'(?i)no (question or )?option[^\n]{0,40}reopen|'
                                   r'never[^\n]{0,40}(offer|option)[^\n]{0,40}reopen')
        with self.subTest('the conflict is named under Settled already and only the user reopens it'):
            self.assertTrue(any(re.search(r'named (under|in) Settled already', line)
                                and re.search(r'(?i)only the user reopens|user (may|can) reopen', line)
                                for line in rule),
                            'the conflict line drops Settled already or the user right to reopen')

    def test_a_gap_the_user_settles_as_out_of_scope_is_a_d_n_with_an_owner_and_open_is_only_for_the_unanswered(self):
        """2026-10-08-interview-settled-trap-and-open-lines AC-1: `Open:` blocks specify. Adhoc
        2026-10-08-check-stories-owner-must-exist, AC-1: the owner must exist or carry a TODO(<owner>, revisit ...)
        key, and interview never writes a placeholder owner. Adhoc 2026-10-09-cumulative-review-fixes-eval-fixes-2,
        AC-1: with no known owner interview recommends the TODO key first; it writes `Open:` only when the user
        declines and says specify will stop on it, not that check stories will fail."""
        text = self.text()
        self.assertRegex(text, r'(?is)out of scope[^\n]*D-n[^\n]*owner|out of scope[^\n]*owner[^\n]*D-n|'
                               r'D-n[^\n]*owner[^\n]*out of scope|D-n[^\n]*out of scope[^\n]*owner')
        rule = [line for line in text.splitlines()
                if re.search(r'(?i)out of scope', line) and 'D-n' in line and re.search(r'(?i)owner', line)]
        self.assertTrue(rule, 'no line ties out of scope, D-n and owner')
        self.assertTrue(any('Source:' in line for line in rule), 'the out-of-scope D-n rule drops its Source:')
        self.assertTrue(any(re.search(r'(?i)never a `?D-n', line) for line in rule),
                        'the rule does not say the owner is not the D-n itself')
        self.assertTrue(any(re.search(r'(?i)`?Open:`?[^\n]*\bonly\b[^\n]*unanswered', line)
                            for line in text.splitlines()), 'Open: is not said to be only for the unanswered')
        self.assertRegex(text, r'(?is)`?Open:`?[^\n]*\b(?:block|blocks|stop|stops)\b[^\n]*specify|'
                               r'specify[^\n]*\b(?:block|blocks|blocked|stop|stops|stopped)\b[^\n]*`?Open:`?')
        self.assertTrue(any(re.search(r'(?i)\bexist', line) for line in rule),
                        'the rule does not say the owner must exist')
        self.assertTrue(any(re.search(r'TODO\([^)]*revisit', line) for line in rule),
                        'the rule does not name the TODO(<owner>, revisit ...) key')
        self.assertRegex(text, r'(?i)never[^\n]{0,40}placeholder')
        with self.subTest('recommends the TODO key first'):
            self.assertRegex(text, r'(?i)recommend[^\n]{0,60}TODO')
        with self.subTest('says specify stops on an Open: line'):
            self.assertRegex(text, r'(?i)specify will stop|specify stops')
        with self.subTest('no longer says check stories fails for an Open: line'):
            self.assertNotRegex(text, r'(?i)Open:[^\n]{0,80}check stories. will fail')

    def test_it_links_the_formats_and_boundaries_docs_one_level_deep(self):
        text = self.text()
        for name in ('formats.md', 'boundaries.md'):
            with self.subTest(doc=name):
                self.assertRegex(text, rf'\]\((?:\.\./)+docs/{re.escape(name)}\)|docs/{re.escape(name)}')
                self.assertTrue((PLUGIN / 'docs' / name).is_file())
        self.assertFalse((self.SKILL.parent / 'docs').exists())

    def test_the_glossary_lens_row_names_the_interviews_recommendations_and_the_three_counts(self):
        context = self.ROOT / 'CONTEXT.md'
        if not context.is_file():
            self.skipTest('no CONTEXT.md two folders above the plugin: an installed copy, not the repository')
        rows = [line for line in context.read_text(encoding='utf-8').splitlines() if line.startswith('| **lens**')]
        self.assertEqual(len(rows), 1)
        self.assertIn('interview', rows[0])
        self.assertIn('recommendations', rows[0])
        for word in ('accepted', 'rejected', 'revised'):
            with self.subTest(word=word):
                self.assertIn(word, rows[0])

    def test_the_reference_has_an_interview_skill_section_naming_the_slash_command(self):
        reference = self.ROOT / 'docs' / 'reference.md'
        if not reference.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        text = reference.read_text(encoding='utf-8')
        self.assertRegex(text, r'(?m)^## The interview skill$')
        section = text.split('## The interview skill', 1)[1].split('\n## ', 1)[0]
        self.assertIn('/anomaly:interview', section)

    def test_the_close_asks_one_routing_question_in_plain_text_and_offers_explore_or_specify(self):
        """Workflow-routes ticket 07, AC-1 and AC-2 (D-20): after the confirm, known or found by trying; plain text,
        because AskUserQuestion stays the confirm's only use."""
        close = self.text().split('\n## The close', 1)[1]
        self.assertIn('\n5. ', close)
        step = close[close.index('\n5. '):]
        with self.subTest('the routing question asks whether the answer is known or found by trying'):
            self.assertRegex(step, r'(?is)\bknown\b.{0,200}\btrying\b|\btrying\b.{0,200}\bknown\b')
            self.assertRegex(step, r'(?i)\bquestion\b')
        with self.subTest('it is plain text, never AskUserQuestion, and comes after the confirm'):
            self.assertRegex(step, r'(?i)plain text|\btext\b')
            self.assertNotRegex(step, r'(?i)(?<!not )(?<!never )(?:with|using|via) AskUserQuestion')
            self.assertRegex(step, r'(?i)after the (?:yes|confirm)')
        with self.subTest('found by trying offers explore, known keeps specify, each with the work unit'):
            self.assertRegex(step, r'(?is)\btrying\b.{0,200}/anomaly:explore <work unit>|/anomaly:explore <work unit>.{0,200}\btrying\b')
            self.assertRegex(step, r'(?is)\bknown\b.{0,200}/anomaly:specify <work unit>|/anomaly:specify <work unit>.{0,200}\bknown\b')


class ExploreSkillTest(unittest.TestCase):
    """Workflow-routes ticket 07 (AC-3, AC-4, AC-6, AC-7, AC-8): the explore skill's text, by key tokens. The port line
    (AC-5) is a unit test in test_ports.py. The all-skills checks run over the folder once ALLOWED_TOOLS_SKILLS names it."""
    SKILL = PLUGIN / 'skills' / 'explore' / 'SKILL.md'
    FORMATS = PLUGIN / 'docs' / 'formats.md'
    NEGATION = r'\b(?:never|no|not|without|nothing)\b'

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/explore/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def has_line(self, *patterns):
        """True when one line of the skill matches every pattern (case-insensitive)."""
        return any(all(re.search(pattern, line, re.I) for pattern in patterns) for line in self.text().splitlines())

    def test_the_explore_skill_is_slash_only_limited_to_the_cli_and_says_so_in_a_third_person_description(self):
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'explore')
        self.assertEqual(fields.get('disable-model-invocation'), 'true')
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)
        description = fields.get('description', '')
        self.assertLessEqual(len(description), 250)
        self.assertRegex(description.lower(), r'slash[- ]only|only as a slash|slash command')
        self.assertNotRegex(description, r'(?i)^\s*(use|run|ask)\b|\b(you|your)\b')
        self.assertLessEqual(self.SKILL.stat().st_size, SkillFileTest.SKILL_MAX_BYTES)

    def test_it_works_on_a_branch_explore_slash_work_unit_made_from_the_repo_base(self):
        """AC-3."""
        text = self.text()
        self.assertIn('explore/<work unit>', text)
        self.assertTrue(self.has_line(r'explore/<work unit>', r'\bbase\b'), 'no line ties the branch to the repo base')

    def test_it_never_dispatches_the_test_writer_or_a_reviewer_and_never_edits_a_doc(self):
        """AC-3."""
        with self.subTest('no test writer'):
            self.assertTrue(self.has_line(self.NEGATION, r'test[- ]writer'))
        with self.subTest('no reviewer'):
            self.assertTrue(self.has_line(self.NEGATION, r'\breview(?:er|ers)?\b'))
        with self.subTest('no doc edit'):
            self.assertTrue(self.has_line(self.NEGATION, r'\bedit', r'\bdocs?\b'))

    def test_each_turn_hands_the_feedback_to_one_implementer_on_the_implement_role_and_shows_the_result_through_the_feedback_port(self):
        """AC-4 (D-24)."""
        text = self.text()
        self.assertRegex(text, r'(?i)`implementer` port|\bimplementer\b[^\n]{0,40}\bport\b|\bport\b[^\n]{0,40}\bimplementer\b')
        self.assertRegex(text, r'`implement` (?:model )?role|model (?:role )?`implement`(?!_)',
                         'the implementer runs on the `implement` model role, not implement_wide')
        self.assertTrue(self.has_line(r'`feedback`', r'\bport\b', r'\bshow|\bresult'),
                        'no line shows the result through the `feedback` port')

    def test_with_no_feedback_adapter_and_no_app_port_it_stops_before_the_loop_and_asks_for_the_command_naming_the_feedback_key(self):
        """AC-6 (D-15)."""
        text = self.text()
        self.assertTrue(self.has_line(r'\bstop', r'`feedback`', r'\bcommand\b'),
                        'no line stops and asks for the feedback command')
        self.assertTrue(self.has_line(r'\boverride\b|\bkey\b', r'`feedback`'), 'the override key `feedback` is not named')
        self.assertRegex(text, r'(?i)\bapp\b[^\n]{0,40}\bport\b|`port`', 'the app port fact is not named')
        self.assertRegex(text, r'(?i)before the loop|before (?:the )?first (?:turn|round)|before (?:it )?start')

    def test_on_settled_it_appends_d_lines_with_the_next_free_number_writes_explore_md_and_saves_the_references(self):
        """AC-7 (D-25)."""
        text = self.text()
        self.assertIn('settled', text.lower())
        with self.subTest('D-n lines go to decisions.md with the next free number'):
            self.assertTrue(self.has_line(r'\bD-n\b', r'decisions\.md', r'\bappend'))
            self.assertRegex(text, r'(?i)next free|next number|next unused|lowest free')
        with self.subTest('the skill writes explore.md in the formats.md shape, which holds the branch, tip sha and reference lines'):
            self.assertTrue(self.has_line(r'explore\.md', r'formats\.md'), 'no line links explore.md to formats.md')
            self.assertTrue(self.FORMATS.is_file(), 'docs/formats.md is missing')
            parts = self.FORMATS.read_text(encoding='utf-8').split('## explore.md', 1)
            self.assertEqual(len(parts), 2, 'formats.md has no "## explore.md" section')
            section = parts[1].split('\n## ', 1)[0]
            self.assertRegex(section, r'(?m)^Branch: explore/<work unit>$')
            self.assertRegex(section, r'(?im)^Tip: <sha>$')
            self.assertRegex(section, r'(?i)one `?Reference:`? line per')
        with self.subTest('references are saved under the work unit\'s explore folder'):
            self.assertRegex(text, r'\.anomaly/<work unit>/explore/')
            self.assertRegex(text, r'(?i)screenshot')
            self.assertRegex(text, r'(?i)probe')

    def test_without_settled_it_writes_no_explore_md_and_specify_runs_as_today(self):
        """AC-8."""
        self.assertTrue(self.has_line(self.NEGATION, r'explore\.md', r'settled'),
                        'no line says that without "settled" no explore.md is written')
        self.assertTrue(self.has_line(r'specify', r'as today|as before|unchanged|as usual|still runs|runs as'),
                        'no line says specify runs as it does today')


class SpecifySkillTest(unittest.TestCase):
    """Workflow-plan ticket 09 (AC-19 to AC-21): the specify skill's text, by key tokens. The rule trace against
    the brief is run by review, not here. The all-skills checks (250-character description, 8 KB, folder set)
    cover the new folder through ALLOWED_TOOLS_SKILLS."""
    SKILL = PLUGIN / 'skills' / 'specify' / 'SKILL.md'
    ROOT = PLUGIN.parent.parent

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/specify/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def test_the_specify_skill_is_slash_only_limited_to_the_cli_and_says_so_in_a_third_person_description(self):
        """AC-19."""
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'specify')
        self.assertEqual(fields.get('disable-model-invocation'), 'true')
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)
        description = fields.get('description', '')
        self.assertLessEqual(len(description), 250)
        self.assertRegex(description.lower(), r'slash[- ]only|only as a slash|slash command')
        self.assertNotRegex(description, r'(?i)^\s*(use|run|ask)\b|\b(you|your)\b')
        self.assertLessEqual(self.SKILL.stat().st_size, SkillFileTest.SPECIFY_SKILL_MAX_BYTES)

    def test_it_writes_stories_md_and_appends_cited_d_lines_from_decisions_md(self):
        """AC-19."""
        text = self.text()
        lowered = text.lower()
        self.assertRegex(text, r'\.anomaly/<work unit>/stories\.md')
        self.assertIn('decisions.md', text)
        for part in ('Sources', 'Gathered', 'Why', 'Out of scope'):
            with self.subTest(part=part):
                self.assertIn(part, text)
        self.assertRegex(text, r'AC-n|AC-\d')
        self.assertRegex(lowered, r'verbatim')
        self.assertRegex(lowered, r'continuous|without gaps|no gap')
        self.assertRegex(text, r'D-n|D-\d')
        self.assertRegex(lowered, r'append')
        self.assertRegex(lowered, r'cite|source:')

    def test_it_tags_every_ac_with_its_proof_kind_and_a_look_ac_names_its_explore_reference_file(self):
        """Workflow-routes ticket 04, AC-10 (D-1) and its Amended line: one line holds the tag rule with the four kinds;
        a `look` AC names a `Reference:` file of `explore.md` when the unit has one."""
        lines = [' '.join(line.split()) for line in self.text().splitlines()]
        tagging = [line for line in lines if re.search(r'(?i)\btags?\b', line) and all(re.search(rf'\b{kind}\b', line) for kind in constants.PROOF_KINDS)]
        self.assertTrue(tagging, 'no line tags each AC with one of the proof kinds')
        self.assertRegex(tagging[0], r'(?i)\b(?:every|each|all)\b[^.]{0,20}\bACs?\b')
        _, look, _, _ = constants.PROOF_KINDS
        reference = [line for line in lines if 'explore.md' in line and re.search(rf'\b{look}\b', line)]
        self.assertTrue(reference, 'no line ties a look AC to explore.md')
        self.assertRegex(reference[0], r'Reference:?')

    def test_it_reads_explore_md_before_it_writes_when_the_unit_has_one(self):
        """Workflow-routes ticket 04, AC-10 Amended line: the read sits in the `## Before it writes` steps."""
        section = self.text().split('## Before it writes', 1)[1].split('\n## ', 1)[0]
        self.assertIn('explore.md', section)

    def test_the_worked_stories_example_tags_its_acs_with_a_proof_kind(self):
        """Workflow-routes ticket 04, AC-10: at least one example AC line carries a tag from `constants.PROOF_KINDS`."""
        kinds = '|'.join(constants.PROOF_KINDS)
        fences = re.findall(r'(?ms)^```[a-z]*\n(.*?)^```', self.text())
        examples = [block for block in fences if re.search(r'(?m)^.*\bAC-1\b', block)]
        self.assertEqual(len(examples), 1, 'expected one fenced stories.md example holding AC-1')
        self.assertRegex(examples[0], rf'(?m)^- AC-\d+ \[(?:{kinds})\]:')

    def test_it_never_writes_a_context_row_or_a_t_line(self):
        text = self.text()
        self.assertRegex(text, r'CONTEXT\.md')
        self.assertRegex(text, r'T-n')
        self.assertRegex(text.lower(), r'never|does not write|no `?context\.md`?|not write')

    def test_open_items_in_decisions_md_stop_it_before_it_writes_anything_and_send_the_user_to_the_interview(self):
        """Amended at ticket 09 build."""
        text = self.text()
        self.assertIn('Open:', text)
        self.assertIn('/anomaly:interview', text)
        self.assertRegex(text.lower(), r'before it writes|writes nothing|before writing|nothing is written')

    def test_it_drafts_adrs_under_the_work_unit_with_a_number_free_on_every_branch(self):
        """AC-20."""
        text = self.text()
        self.assertRegex(text, r'\.anomaly/<work unit>/adr/')
        self.assertRegex(text, r'git log --all -- [^\n]*<NNNN>')
        self.assertRegex(text.lower(), r'free on every branch|every branch')
        self.assertRegex(text, r'\.anomaly/\*/adr/')
        self.assertIn('adr_folder', text)
        self.assertNotIn('docs/adr/', text)   # AC-11: the ADR folder is named through the port

    def test_it_runs_check_stories_then_the_spec_review_then_a_digest_of_at_most_5_lines_and_waits(self):
        """AC-21, with the Blocker and warning rules of the review amendments."""
        text = self.text()
        lowered = text.lower()
        self.assertIn('check stories', text)
        self.assertRegex(text, r'anomaly:review')
        self.assertRegex(lowered, r'`?spec`? mode|mode `?spec`?')
        self.assertLess(text.index('check stories'), text.index('anomaly:review'))
        self.assertRegex(lowered, r'(?:at most|up to|no more than|max(?:imum)?(?: of)?)\s*5 lines')
        self.assertRegex(lowered, r'wait|approv')
        self.assertIn('Blocker', text)
        self.assertRegex(lowered, r'exit 1|exits 1')
        self.assertIn('warning:', text)
        self.assertIn('delta', lowered)
        self.assertIn('lens tally sum', text)
        self.assertNotRegex(text, r'anomaly:plan\b')

    def test_it_logs_one_log_line_with_a_semicolon_ended_id_list_and_a_specify_work_unit_line_without_costs(self):
        """AC-21."""
        text = self.text()
        self.assertRegex(text, r'log add\b[^\n]*--stage specify')
        self.assertRegex(text, r'ACs: AC-\d+(?:, AC-\d+)*;')
        self.assertIn('worklog add', text)
        self.assertRegex(text.lower(), r'no cost|never cost|without cost|carry no cost')

    def test_it_records_the_interview_recommendation_counts_as_the_interview_lens(self):
        text = self.text()
        self.assertRegex(text, r'lens tally add\b[^\n]*--lens interview')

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

    def test_an_out_of_scope_owner_is_a_unit_ticket_or_adr_never_the_deferring_d_n_and_the_user_is_asked(self):
        """2026-10-08-out-of-scope-owner-check AC-1. Adhoc 2026-10-08-check-stories-owner-must-exist, AC-1:
        the owner must exist or carry a TODO(<owner>, revisit ...) key, and specify never writes a placeholder.
        Adhoc 2026-10-09-cumulative-review-fixes-eval-fixes-2, AC-1: with no known owner specify keeps the Out of
        scope line with an empty owner, runs check stories and stops before the gate."""
        text = self.text()
        rule = [line for line in text.splitlines() if re.search(r'(?i)out of scope', line) and re.search(r'(?i)owner', line)]
        self.assertTrue(rule, 'no line ties out of scope and owner')
        self.assertTrue(any(re.search(r'(?i)never a `?D-n', line) for line in rule),
                        'the rule does not say the owner is not the D-n itself')
        self.assertRegex(text, r'(?i)\bask\b[^\n]*owner|owner[^\n]*\bask\b')
        self.assertTrue(any(re.search(r'(?i)\bexist', line) for line in rule),
                        'the rule does not say the owner must exist')
        self.assertTrue(any(re.search(r'TODO\([^)]*revisit', line) for line in rule),
                        'the rule does not name the TODO(<owner>, revisit ...) key')
        self.assertRegex(text, r'(?i)never[^\n]{0,40}placeholder')
        self.assertTrue(any(re.search(r'(?i)empty owner', line) for line in rule),
                        'the rule does not keep the Out of scope line with an empty owner')
        self.assertTrue(any(re.search(r'(?i)empty owner', line) and 'check stories' in line
                            and re.search(r'(?i)\bstop', line) for line in rule),
                        'the empty-owner rule does not run check stories and stop before the gate')

    def test_the_reference_has_a_specify_skill_section_naming_the_slash_command(self):
        reference = self.ROOT / 'docs' / 'reference.md'
        if not reference.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        text = reference.read_text(encoding='utf-8')
        self.assertRegex(text, r'(?m)^## The specify skill$')
        section = text.split('## The specify skill', 1)[1].split('\n## ', 1)[0]
        self.assertIn('/anomaly:specify', section)


class SliceSkillTest(unittest.TestCase):
    """Workflow-plan ticket 10 (AC-22 to AC-24): the slice skill's text, by key tokens. The rule trace against
    the brief is run by review, not here. The all-skills checks (250-character description, folder set) cover the new folder through ALLOWED_TOOLS_SKILLS."""
    SKILL = PLUGIN / 'skills' / 'slice' / 'SKILL.md'
    SKILL_MAX_BYTES = 6 * 1024 + 560   # +77: the risk --paths call, the explore.md read and the KINDS.md load line (workflow-routes ticket 04, 2026-10-23); +253: the byte-plan step and the D-n of its approved raises (autopilot-runner ticket 09, 2026-10-23); +80: the byte-cap D-n in the decision shape (autopilot-runner finish open item, 2026-10-24; the user approved the raise); +150: the changed-lines estimate and the split proposal past mr_lines (autopilot-pilot ticket 01, 2026-10-24; the user approved the raise)
    ROOT = PLUGIN.parent.parent

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/slice/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def test_the_slice_skill_is_slash_only_limited_to_the_cli_and_says_so_in_a_third_person_description(self):
        """AC-22. The size limit is 6 KB (the ticket), tighter than the 8 KB of the all-skills check."""
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'slice')
        self.assertEqual(fields.get('disable-model-invocation'), 'true')
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)
        description = fields.get('description', '')
        self.assertLessEqual(len(description), 250)
        self.assertRegex(description.lower(), r'slash[- ]only|only as a slash|slash command')
        self.assertNotRegex(description, r'(?i)^\s*(use|run|ask)\b|\b(you|your)\b')
        self.assertLessEqual(self.SKILL.stat().st_size, self.SKILL_MAX_BYTES)

    def test_it_reads_stories_and_decisions_and_shows_a_numbered_list_for_approval_before_it_writes(self):
        """AC-22."""
        text = self.text()
        lowered = text.lower()
        self.assertIn('stories.md', text)
        self.assertIn('decisions.md', text)
        self.assertRegex(lowered, r'numbered list')
        for part in ('title', 'blocked by', 'covers', 'tests'):
            with self.subTest(part=part):
                self.assertIn(part, lowered)
        self.assertRegex(lowered, r'approv')
        self.assertRegex(lowered, r'before it writes|writes nothing|before writing|nothing is written|only after')
        self.assertRegex(text, r'tickets/NN-slug\.md')

    def test_it_copies_acs_and_d_lines_verbatim_and_writes_no_line_numbers(self):
        """AC-22, with the Amended line of the ticket 05 review."""
        text = self.text()
        lowered = text.lower()
        self.assertRegex(lowered, r'verbatim')
        self.assertRegex(text, r'AC-n|AC-\d')
        self.assertRegex(text, r'D-n|D-\d')
        self.assertRegex(lowered, r'no line numbers|path:nn')
        self.assertRegex(text, r'Source:')
        self.assertRegex(lowered, r'fenced|fence')

    def test_it_writes_only_the_ready_statuses_and_none_of_the_lines_build_writes_later(self):
        """AC-22."""
        text = self.text()
        self.assertIn('ready-for-agent', text)
        self.assertIn('ready-for-human', text)
        self.assertRegex(text, r'Result:')   # named only to say that slice never writes it
        self.assertRegex(text.lower(), r'never writes?|does not write|writes none|not write')

    def test_it_names_the_key_line_through_the_key_line_port_not_as_jira(self):
        """AC-11."""
        text = self.text()
        self.assertIn('key_line', text)
        self.assertNotIn('Jira:', text)

    def test_it_links_the_formats_and_boundaries_docs_one_level_deep(self):
        text = self.text()
        for name in ('formats.md', 'boundaries.md'):
            with self.subTest(doc=name):
                self.assertRegex(text, rf'docs/{re.escape(name)}')
                self.assertTrue((PLUGIN / 'docs' / name).is_file())
        self.assertFalse((self.SKILL.parent / 'docs').exists())

    def test_term_lines_and_adr_drafts_land_in_the_first_ticket_that_needs_them_through_touches(self):
        """AC-23."""
        text = self.text()
        lowered = text.lower()
        self.assertIn('Touches:', text)
        self.assertRegex(text, r'T-n|T-\d')
        self.assertRegex(lowered, r'\badr\b')
        self.assertRegex(lowered, r'first ticket')

    KINDS = SKILL.parent / 'KINDS.md'
    KINDS_MAX_BYTES = 2 * 1024   # the route grouping, risk and explore rules, loaded only when stories.md has a tag or explore.md exists

    def kinds_text(self):
        """The slice skill's SKILL.md and KINDS.md as one text, since a kinds rule may live in either; fails while KINDS.md is missing."""
        self.assertTrue(self.KINDS.is_file(), 'skills/slice/KINDS.md is missing')
        return '\n'.join(path.read_text(encoding='utf-8') for path in (self.SKILL, self.KINDS))

    def items(self):
        """Each list item of the slice skill and KINDS.md (with its wrapped lines), whitespace folded."""
        return [' '.join(item.split()) for item in re.split(r'\n(?=\s*(?:[-*] |\d+\. ))', self.kinds_text())]

    def test_the_slice_skill_names_kinds_md_with_its_load_condition_and_kinds_md_fits_in_2_KB(self):
        """Workflow-routes ticket 04, AC-13 and AC-14 Amended lines (2026-10-23): SKILL.md is near its cap, so the rules sit in KINDS.md."""
        self.kinds_text()
        self.assertLessEqual(self.KINDS.stat().st_size, self.KINDS_MAX_BYTES)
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

    def test_slice_reads_explore_md_in_its_first_step_when_it_exists(self):
        """Workflow-routes ticket 04, AC-14 Amended line."""
        section = self.text().split('## Before it writes', 1)[1].split('\n## ', 1)[0]
        first = next(line for line in section.splitlines() if line.startswith('1. '))
        self.assertIn('explore.md', first)

    def test_it_puts_acs_into_one_ticket_when_they_share_a_route_and_their_touches_paths_share_a_parent_directory_and_does_not_limit_a_ticket(self):
        """Workflow-routes ticket 04, AC-13 (D-21) and its Amended line: a merge rule, not a limit."""
        rule = [item for item in self.items() if re.search(r'\broute\b', item) and re.search(r'(?i)parent director', item)]
        self.assertTrue(rule, 'no list item ties the route and the parent directory to one ticket')
        self.assertIn('Touches:', rule[0])
        self.assertRegex(rule[0], r'(?i)\b(?:same|share[sd]?)\b')
        self.assertRegex(rule[0], r'(?i)\bone ticket\b')
        self.assertRegex(rule[0], r'(?i)\b(?:not|never|no)\b[^.;]{0,40}\blimit|\bmerge rule\b|more than one director')

    def test_it_gives_a_behaviour_ac_whose_paths_match_risk_its_own_ticket(self):
        """Workflow-routes ticket 04, AC-13 (D-21): the paths are matched with `risk --paths`."""
        behaviour = constants.PROOF_KINDS[0]
        rule = [item for item in self.items() if re.search(r'`?\brisk\b`?', item) and re.search(rf'\b{behaviour}\b', item)]
        self.assertTrue(rule, 'no list item names a behaviour AC and risk')
        self.assertRegex(rule[0], r'(?i)\bits own ticket\b|\bown ticket\b')
        self.assertIn('risk --paths', rule[0])

    def test_with_explore_md_ticket_01_is_a_look_route_ticket_that_brings_the_kept_look_files_a_prefactor_follows_as_02_and_the_tickets_touching_them_are_blocked(self):
        """Workflow-routes ticket 04, AC-14 (D-23) and its Amended line: the items that name explore hold the rule."""
        _, look, _, _ = constants.PROOF_KINDS
        rule = ' '.join(item for item in self.items() if 'explore' in item)
        self.assertTrue(re.search(rf'\b{look}\b', rule), 'no list item ties explore to a look-route ticket')
        self.assertRegex(rule, r'(?i)\b01\b')
        self.assertRegex(rule, r'explore/<[^<>]+>')
        self.assertRegex(rule, rf'(?i)\bcovers?\b[^.;]{{0,40}}\b{look}\b[^.;]{{0,20}}\bACs\b')
        self.assertRegex(rule, r'(?i)\bprefactor\b[^.;]{0,60}\b02\b|\b02\b[^.;]{0,60}\bprefactor\b')
        self.assertRegex(rule, r'git diff --name-only[^;\n]*Tip')
        self.assertRegex(rule, r'(?i)\bspike\b[^.;]{0,40}\b02\b')
        self.assertRegex(rule, r'`<base>`[^.;]{0,80}origin/<repo base>')
        self.assertRegex(rule, r'`What to build`[^.]*`Tip:`[^.]*`Touches:`')
        self.assertRegex(rule, r'(?i)\b(?:every|each|all)\b[^.]*\btouch\w*[^.]*\bblocked\b|\bblocked\b[^.]*\b(?:every|each|all)\b[^.]*\btouch')

    def test_it_writes_the_model_line_by_the_restates_and_seam_rule(self):
        """AC-13, D-14 (Amended 2026-10-10): one line of the skill holds the whole rule: `implement_wide` when the
        ticket has `Restates:` or its `Touches:` names a seam owned by another ticket in `seams.md` or in the
        seam row -> ticket table of step 3, else `implement`."""
        lines = [line for line in self.text().splitlines() if '`Model:`' in line]
        self.assertEqual(len(lines), 1, lines)
        rule = lines[0]
        for token in ('`implement_wide`', '`Restates:`', '`Touches:`', '`seams.md`'):
            with self.subTest(token=token):
                self.assertIn(token, rule)
        self.assertRegex(rule, r'`implement`(?!_)')
        self.assertRegex(rule, r'(?i)seam row|row\W+(?:→|->)\W*ticket table')

    def test_it_runs_check_slice_then_the_tickets_review_and_a_blocker_stops_it_before_the_next_build_step(self):
        """AC-24, with the Blocker, warning and last-review rules of the review amendments."""
        text = self.text()
        lowered = text.lower()
        self.assertIn('check slice', text)
        self.assertRegex(text, r'anomaly:review')
        self.assertRegex(lowered, r'`?tickets`? mode|mode `?tickets`?')
        gate = text.split('\n## The checks and the gate', 1)[1].split('\n## ', 1)[0]
        self.assertLess(gate.index('check slice'), gate.index('anomaly:review'))
        self.assertRegex(lowered, r'exit 1|exits 1')
        self.assertIn('warning:', text)
        self.assertIn('Blocker', text)
        self.assertRegex(lowered, r'every other finding|all other findings|other findings')
        self.assertIn('delta', lowered)
        self.assertRegex(lowered, r'work-unit folder|work unit folder')
        self.assertIn('lens tally sum', text)
        self.assertRegex(lowered, r'last review')
        self.assertNotRegex(text, r'anomaly:plan\b')

    def test_it_logs_one_log_line_per_gate_result_and_a_slice_work_unit_line_without_costs(self):
        """AC-24."""
        text = self.text()
        self.assertRegex(text, r'log add\b[^\n]*--stage slice')
        self.assertRegex(text, r'worklog add\b[^\n]*--stage slice')
        self.assertRegex(text.lower(), r'no cost|never cost|without cost|carry no cost')

    def test_it_offers_the_build_of_the_first_unblocked_ticket_through_ticket_gate(self):
        """AC-24."""
        section = self.text().split('\n## After the gate', 1)[1].split('\n## ', 1)[0]
        self.assertIn('/anomaly:build <work unit>', section)
        self.assertIn('ticket gate', section)
        self.assertRegex(section.lower(), r'first ticket with no open blocker')

    def test_the_reference_has_a_slice_skill_section_naming_the_slash_command(self):
        reference = self.ROOT / 'docs' / 'reference.md'
        if not reference.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        text = reference.read_text(encoding='utf-8')
        self.assertRegex(text, r'(?m)^## The slice skill$')
        section = text.split('## The slice skill', 1)[1].split('\n## ', 1)[0]
        self.assertIn('/anomaly:slice', section)


class DiagnoseSkillTest(unittest.TestCase):
    """Workflow-plan ticket 13 (AC-27): the diagnose skill's text, by key tokens. The rule trace against the
    brief is run by review, not here. The all-skills checks (250-character description, folder set, 8 KB) cover the new folder through ALLOWED_TOOLS_SKILLS."""
    SKILL = PLUGIN / 'skills' / 'diagnose' / 'SKILL.md'
    SKILL_MAX_BYTES = 5280   # the ticket's 5 KB, raised 2026-10-10 for the facts agent and effort wording; +32: step 3 names `anomaly:ui-check` (cost-levers ticket 04, 2026-10-27; the user approved the raise)
    ROOT = PLUGIN.parent.parent

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/diagnose/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def prose(self):
        """The skill text after the frontmatter, without its fenced blocks (the CLI calls)."""
        body = frontmatter.split(self.text())[1]
        return re.sub(r'(?s)```.*?```', '', body)

    def test_the_diagnose_skill_is_model_invocable_limited_to_the_cli_and_says_it_acts_on_a_reported_bug(self):
        """AC-27. The size limit is 5248 bytes (the ticket's 5 KB, raised 2026-10-10 for the facts agent and effort
        wording), tighter than the 8 KB of the all-skills check."""
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'diagnose')
        self.assertNotEqual(fields.get('disable-model-invocation'), 'true')
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)
        description = fields.get('description', '')
        self.assertLessEqual(len(description), 250)
        self.assertRegex(description.lower(), r'reported bug|diagnose')
        self.assertNotRegex(description, r'(?i)^\s*(use|run|ask)\b|\b(you|your)\b')
        self.assertLessEqual(self.SKILL.stat().st_size, self.SKILL_MAX_BYTES)

    def test_a_red_capable_command_runs_before_any_hypothesis(self):
        """AC-27. Checked on the prose, so the CLI-call block cannot satisfy the order. Adhoc
        2026-10-09-diagnose-hypotheses-in-the-draft, AC-1: the chat-list assertion moved to the test below."""
        lowered = self.prose().lower()
        self.assertRegex(lowered, r'hypothes')
        red = re.search(r'\bred\b|red-capable|repro', lowered)
        self.assertIsNotNone(red, 'no red-capable command or repro in the prose')
        self.assertLess(red.start(), lowered.index('hypothes'))

    def test_the_ranked_hypotheses_go_into_the_draft_with_each_probe_result_and_the_explore_brief_asks_facts_only(self):
        """Adhoc 2026-10-09-diagnose-hypotheses-in-the-draft, AC-1 (replaces the chat-list rule of adhoc
        2026-10-08-diagnose-hypothesis-list-in-chat): the ranked hypotheses are a `Hypotheses` section of the
        ticket draft, each with its probe result (confirmed or refuted), and not a chat message; the explore
        brief still asks for facts only, with no question that points at a cause. Loose regexes on the lowered
        prose, so a short wording passes (5248 bytes limit)."""
        lowered = self.prose().lower()
        self.assertRegex(lowered, r'hypotheses[^\n]*\bdraft\b|\bdraft\b[^\n]*hypotheses')
        self.assertRegex(lowered, r'confirmed|refuted')
        self.assertNotRegex(lowered, r'in chat as a numbered list|own (chat )?message')
        self.assertRegex(lowered, r'before any probe file')
        self.assertRegex(lowered, r'brief[^.\n]{0,30}facts only')
        self.assertRegex(lowered, r'(never|no) (a )?(question|ask)[^.\n]{0,40}cause|never[^.\n]{0,40}cause')

    def test_the_probe_step_probes_each_listed_hypothesis_in_rank_order(self):
        """Adhoc 2026-10-09-cumulative-fixes-eval-fixes-3, AC-1: step 6 probes each listed hypothesis, in rank
        order, not only the first or the likely one. Loose regex on the lowered prose (5248 bytes limit)."""
        lowered = self.prose().lower()
        self.assertRegex(lowered, r'each (listed )?hypothes[^\n]{0,40}rank order|rank order[^\n]{0,40}each')

    def test_the_root_cause_is_cited_as_file_line_or_probe_output_else_unverified(self):
        """AC-27."""
        text = self.text()
        self.assertRegex(text, r'file:line')
        self.assertRegex(text.lower(), r'probe output')
        self.assertIn('unverified', text.lower())

    def test_it_changes_no_source_and_leaves_the_tree_clean(self):
        """AC-27."""
        lowered = self.text().lower()
        self.assertRegex(lowered, r'git status')
        self.assertRegex(lowered, r'\bclean\b')
        self.assertRegex(lowered, r'no source|changes no source|never edits|read-only')

    def test_it_writes_the_ticket_through_ticket_adhoc_from_a_draft_written_in_the_scratchpad(self):
        """AC-27, with ticket 12 (`--from`)."""
        text = self.text()
        self.assertRegex(text, r'ticket adhoc\b[^\n]*--from')
        self.assertRegex(text, r'Write tool')
        self.assertRegex(text.lower(), r'scratchpad')

    def test_the_loop_script_goes_to_adhoc_with_a_repro_name_and_the_repro_line_runs_it(self):
        """Adhoc 2026-10-08-durable-runnable-repro, AC-1: the script outlives the session; the draft stays in the
        scratchpad (the test above)."""
        text = self.text()
        self.assertRegex(text, r'\.anomaly/adhoc/\S*-repro')
        self.assertTrue(any('`Repro:`' in line and 'script' in line.lower() for line in text.splitlines()),
                        'no line says the Repro: line runs the loop script')

    def test_the_redact_rule_covers_the_draft_and_the_ticket_not_only_shown_output(self):
        """Adhoc 2026-10-08-review-security-lows, AC-1: A09, secrets stay out of the files too."""
        match = re.search(r'Redact secrets[^.]*\.', self.text())
        self.assertIsNotNone(match, 'the skill has no "Redact secrets" sentence')
        sentence = match.group(0).lower()
        self.assertIn('draft', sentence)
        self.assertIn('ticket', sentence)
        self.assertIn('script', sentence)
        self.assertRegex(sentence, r'env(ironment)? var')

    def test_it_logs_a_diagnose_work_unit_line(self):
        """AC-27."""
        self.assertRegex(self.text(), r'worklog add\b[^\n]*--stage diagnose')

    def test_it_offers_anomaly_build_with_the_path_of_the_adhoc_ticket(self):
        """AC-27, with the build note of the ticket."""
        text = self.text()
        self.assertRegex(text, r'anomaly:build[^\n]*\.anomaly/adhoc/|anomaly:build <adhoc ticket path>')

    def test_it_links_the_formats_doc_one_level_deep_and_does_not_restate_the_ticket_template(self):
        """The Amended line of the ticket."""
        text = self.text()
        self.assertRegex(text, r'docs/formats\.md')
        self.assertTrue((PLUGIN / 'docs' / 'formats.md').is_file())
        self.assertFalse((self.SKILL.parent / 'docs').exists())
        for block in re.findall(r'(?s)```.*?```', text):
            self.assertFalse('Covers: AC-1' in block and 'Status: ready-for-agent' in block,
                             'the ticket template is restated; link formats.md instead')

    def test_the_reference_has_a_diagnose_skill_section_naming_the_skill(self):
        reference = self.ROOT / 'docs' / 'reference.md'
        if not reference.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        text = reference.read_text(encoding='utf-8')
        self.assertRegex(text, r'(?m)^## The diagnose skill$')
        section = text.split('## The diagnose skill', 1)[1].split('\n## ', 1)[0]
        self.assertIn('anomaly:diagnose', section)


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
    SKILL_MAX_BYTES = 5 * 1024 + 730   # tighter than the 8 KB of the all-skills check; +71: the home fallback line (calibrate 2026-10-21); +25: How to review lists the merge subjects (mr-body-finish-results ticket 05, 2026-10-21); +35: step 9 offers observe only at `observe_offer` `ask` (autopilot-runner ticket 10, 2026-10-23); +25: no offer only when `conduct` called ship at `auto` (autopilot-runner ticket 10 review, 2026-10-23); +25: no /clear line either then, conduct offers it after observe (autopilot-runner finish fixes, 2026-10-23; the user approved the raise); +4: the light-path wording of step 8 (autopilot-pilot finish, 2026-10-24; the user approved the raise); +545: the `mr cleanup` CLI line, the worktree removal and the "merged" sentence (time-levers ticket 06, D-32, 2026-10-25)
    GATE_MAX_BYTES = 2 * 1024 + 72   # +72: step 7 reads the `ci watch` failure lines and calls no `ci log` after exit 1 (time-levers-ab ticket 02, D-43, 2026-10-26)
    DOMAIN_WORDS = re.compile(r'(?i)\b(?:recipes?|bakery|library|garden|plants?|shop|carts?|orders?|invoices?|books?|'
                              r'loans?|playlists?|tea|coffee|pets?|trips?|bookings?|menu|quiz|calendar|weather)\b')   # loose: a made-up everyday domain
    REAL_NAME = re.compile(r'(?i)\b(?:anomaly|claude|anthropic|jira|gitlab|github|glab)\b')   # a real product, company or project name
    TICKET_KEY = re.compile(r'\b(?!AC-|D-|ADR-)[A-Z][A-Z0-9]+-\d+\b')   # PRJ-123; AC-n, D-n and ADR-n are the plugin's own ids

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/ship/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def test_the_ship_skill_is_model_invocable_and_its_description_names_conduct(self):
        """The brief's Start line: model-invocable, and conduct calls it (the 250-character limit is the
        all-skills check; `allowed-tools` is the check of test_pipeline_files.py)."""
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'ship')
        self.assertNotEqual(fields.get('disable-model-invocation'), 'true')
        self.assertIn('conduct', fields.get('description', ''))

    def test_the_ship_skill_fits_in_5_KB_and_its_docs_gate_doc_in_2_KB(self):
        """AC-59, ship half."""
        self.text()
        self.assertTrue(self.GATE.is_file(), 'skills/ship/DOCS-GATE.md is missing')
        self.assertLessEqual(self.SKILL.stat().st_size, self.SKILL_MAX_BYTES)
        self.assertLessEqual(self.GATE.stat().st_size, self.GATE_MAX_BYTES)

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
        self.assertRegex(example, rf'(?m)^{re.escape(mr.HOW_TO_REVIEW_LINE)}\n- \S',
                         'How to review is not the line of mr.HOW_TO_REVIEW_LINE followed by `- <subject>` lines '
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


class ConductSkillTest(unittest.TestCase):
    """Workflow-conduct ticket 12 (AC-15, AC-59 to AC-61, the conduct SKILL.md and KICKOFF.md half). The other
    ACs of the ticket are checked by the rule trace of ticket 13; the PARALLEL.md checks are ticket 13's. The
    all-skills checks (250-character description, folder set) and the `allowed-tools` and deny-shape checks
    of test_pipeline_files.py cover the new folder through ALLOWED_TOOLS_SKILLS (AC-61)."""
    SKILL = PLUGIN / 'skills' / 'conduct' / 'SKILL.md'
    KICKOFF = SKILL.parent / 'KICKOFF.md'
    PARALLEL = SKILL.parent / 'PARALLEL.md'
    SKILL_MAX_BYTES = SkillFileTest.CONDUCT_SKILL_MAX_BYTES
    KICKOFF_MAX_BYTES = 1024
    PARALLEL_MAX_BYTES = 3200 + 91   # +91: the runners' tip hand-back, the inline fallbacks and the merge's counts (autopilot-runner ticket 06, 2026-10-23)

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/conduct/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def test_the_conduct_skill_is_model_invocable_and_acts_only_on_an_explicit_request(self):
        """AC-15, as the build skill's description check (the 250-character limit is the all-skills check)."""
        fields = frontmatter.split(self.text())[0]
        self.assertEqual(fields.get('name'), 'conduct')
        self.assertNotIn('disable-model-invocation', fields)
        description = fields.get('description', '').lower()
        self.assertIn('explicit', description)
        self.assertIn('model-invocable', description)

    def test_the_conduct_skill_fits_in_9_KB_its_kickoff_doc_in_1_KB_and_its_parallel_doc_in_3200_bytes(self):
        """AC-59, conduct half (the ship caps live in ShipSkillTest)."""
        self.text()
        self.assertTrue(self.KICKOFF.is_file(), 'skills/conduct/KICKOFF.md is missing')
        self.assertTrue(self.PARALLEL.is_file(), 'skills/conduct/PARALLEL.md is missing')
        self.assertLessEqual(self.SKILL.stat().st_size, self.SKILL_MAX_BYTES)
        self.assertLessEqual(self.KICKOFF.stat().st_size, self.KICKOFF_MAX_BYTES)
        self.assertLessEqual(self.PARALLEL.stat().st_size, self.PARALLEL_MAX_BYTES)

    def test_the_finish_fix_branch_step_calls_a_warm_review_delta_round_on_the_merge_before_its_trace_tags(self):
        """Calibrate-fixes-1 cumulative review (D-11, as the review skill's delta row): after the fix merge, a call of
        the review skill's delta mode (so its tally, worklog and sum run), placed before the step's trace tags. As the
        review skill's step 9 says, the delta is the last round of step 17's review: each agent tallies once, after
        it, over all its rounds."""
        step = ' '.join(next(line for line in self.text().splitlines() if 'One fix branch off the tip' in line).split())
        self.assertTrue(step.endswith(']'), 'the step does not end with its trace tags')
        after_merge = step.split('Merge `--no-ff`', 1)[-1].split('[O38', 1)[0]
        for token in ('`anomaly:review` delta', '`<pre-merge tip>..<merge>`', 'warm', '"last review: yes"',
                      "last round of step 17's review", 'tallies once', 'over all its rounds'):
            with self.subTest(token=token):
                self.assertIn(token, after_merge)
        self.assertNotIn('only this round', after_merge)

    def test_the_kickoff_doc_is_named_once_and_only_in_the_chip_mode_step(self):
        """AC-60, KICKOFF half: one line of SKILL.md names it, outside the frontmatter, and that line or the
        heading above it says "chip". The check is on the text of the line, so the skill's step layout stays free."""
        self.assertRegex(named_once_about(self, self.text(), self.KICKOFF), r'(?i)\bchip\b')

    def test_the_parallel_doc_runs_no_worklog_start_status_or_red_call_because_each_runners_build_does_its_own_start_and_red_step(self):
        """Autopilot-runner ticket 06 (AC-12, replaces the dogfood finding 1 check): a runner runs build from Start,
        so the `worklog start`, `ticket set-status` and `ticket red` calls of the old red step are build's,
        not conduct's."""
        self.assertTrue(self.PARALLEL.is_file(), 'skills/conduct/PARALLEL.md is missing')
        text = self.PARALLEL.read_text(encoding='utf-8')
        for call in ('worklog start', 'ticket set-status', 'ticket red'):
            with self.subTest(call=call):
                self.assertNotIn(call, text)

    def test_the_parallel_doc_is_named_once_and_only_in_the_parallel_pick_step(self):
        """AC-60, PARALLEL half: one line of SKILL.md names it, outside the frontmatter, and that line or the
        heading above it is about the parallel pick (the words "parallel" and "pick" or "picks")."""
        about = named_once_about(self, self.text(), self.PARALLEL)
        self.assertRegex(about, r'(?i)\bparallel\b')
        self.assertRegex(about, r'(?i)\bpicks?\b')

    def test_the_command_list_holds_measure_quiet_and_report_step_13_runs_it_before_conduct_status(self):
        """Auto-measure ticket 03 (AC-13, D-5): the command list has the `measure --quiet` line with the home and
        data options, and Report step 13 names it before `conduct status`."""
        lines = self.text().splitlines()
        calls = [line for line in lines if line.startswith('python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py"')]
        measure = [line for line in calls if ' measure --quiet' in line]
        self.assertEqual(len(measure), 1, 'the command list has no single `measure --quiet` line')
        self.assertIn("--home '${user_config.home}'", measure[0])
        self.assertIn('--data "${CLAUDE_PLUGIN_DATA}"', measure[0])
        step = next((line for line in lines if line.startswith('13. ')), '')
        self.assertTrue(step, 'no Report step 13')
        self.assertIn('measure --quiet', step, 'Report step 13 does not name `measure --quiet`')
        self.assertIn('a nonzero exit neither stops the run nor prints a line', step)
        self.assertLess(step.index('measure --quiet'), step.index('conduct status'),
                        'step 13 names `measure --quiet` after `conduct status`')

    def test_the_finish_fix_branch_step_names_the_merge_subject_and_runs_mr_finish_for_open_items_and_breaks(self):
        """Mr-body-finish-results ticket 04, AC-17 (D-7), by key tokens: step 18 gives the merge the subject
        `chore(<scope>): merge <key>-fixes`, and names `mr finish` with both options; the command list has the line."""
        lines = self.text().splitlines()
        step = ' '.join(next(line for line in lines if 'One fix branch off the tip' in line).split())
        self.assertIn('chore(<scope>): merge <key>-fixes', step)
        self.assertIn('mr finish', step)
        for option in ('--open', '--breaking'):
            with self.subTest(option=option):
                self.assertIn(option, step)
        calls = [line for line in lines if line.startswith('python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py"')]
        finish = [line for line in calls if ' mr finish ' in line]
        self.assertEqual(len(finish), 1, 'the command list has no single `mr finish` line')
        self.assertIn('<unit>', finish[0])

    def test_the_finish_fix_branch_step_records_the_open_findings_of_the_delta_round_and_calls_nothing_when_empty(self):
        """Mr-body-finish-results ticket 04, AC-17 (Amended 2026-10-21), by key tokens: a sentence of step 18 names the
        delta round, its findings and `mr finish` together; and the step says no `mr finish` call when there is
        no item and no break."""
        step = ' '.join(next(line for line in self.text().splitlines() if 'One fix branch off the tip' in line).split())
        sentences = [part for part in re.split(r'(?<=[.;:]) ', step) if 'delta' in part and 'mr finish' in part]
        self.assertTrue(sentences, 'no sentence of step 18 names the delta round and `mr finish` together')
        self.assertTrue(any('finding' in part for part in sentences), 'the delta round sentence names no findings')
        self.assertRegex(step, r'(?i)\b(no|without|skip|none|nothing)\b[^.;\[]*`mr finish`|`mr finish`[^.;\[]*'
                               r'\b(skip|none|nothing|no call)\b', 'step 18 does not say "no call" when nothing is left')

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


class PilotSkillTest(unittest.TestCase):
    """Time-levers ticket 06, AC-28, pilot half, by key tokens in one sentence (`rule_sentences`)."""
    SKILL = PLUGIN / 'skills' / 'pilot' / 'SKILL.md'

    def test_the_start_steps_run_mr_cleanup_with_no_target_and_the_command_list_has_the_line(self):
        assert_start_runs_mr_cleanup(self, self.SKILL.read_text(encoding='utf-8'))

    def test_the_start_runs_conduct_next_before_mr_cleanup(self):
        """Ticket 06 review: cleanup first would delete a merged unit's branch, and `conduct next` would then read
        its `Ready:` line as stale instead of done."""
        start = self.SKILL.read_text(encoding='utf-8').split('\n## Start', 1)[1].split('\n## ', 1)[0]
        assert_one_sentence(self, rule_sentences(start), [re.escape('`conduct next`') + r'[^.;]*' + re.escape('`mr cleanup`')],
                            'no Start sentence runs `conduct next` before `mr cleanup`')

    def test_the_start_shows_the_mr_cleanup_lines_and_its_exit_code_never_stops_the_start(self):
        """Time-levers finish, D-31: the next start retries a failed cleanup."""
        assert_start_shows_mr_cleanup_lines(self, self.SKILL.read_text(encoding='utf-8'))


class ModelPickSkillTest(unittest.TestCase):
    """Model-roles ticket 07 (AC-17, AC-18, with their Amended lines): the skill text that adds the `model_pick`
    tally at each `implement` ticket's close and moves the session sum behind the session's last close. By key
    tokens, so the wording stays free. The build SKILL.md byte cap is the all-skills size test, not checked here."""
    BUILD = PLUGIN / 'skills' / 'build' / 'SKILL.md'
    REVIEW = PLUGIN / 'skills' / 'review' / 'SKILL.md'
    OBSERVE = PLUGIN / 'skills' / 'observe' / 'SKILL.md'

    def build_text(self):
        self.assertTrue(self.BUILD.is_file(), self.BUILD.relative_to(PLUGIN).as_posix())
        return self.BUILD.read_text(encoding='utf-8')

    def close_items(self):
        """The numbered items of build's Close, each as one line of text (a wrapped line joins its item)."""
        section = self.build_text().split('**Close**', 1)[1].split('\n## ', 1)[0]
        return [' '.join(item.split('\n\n')[0].split()) for item in re.split(r'\n(?=\d+\. )', section)[1:]]

    def pick_item(self):
        """The one Close item that holds the `model_pick` rule."""
        found = [item for item in self.close_items() if 'model_pick' in item]
        self.assertEqual(len(found), 1, found)
        return found[0]

    def test_build_lists_the_tally_add_the_sum_and_the_apply_as_cli_calls_in_the_exact_form(self):
        """AC-17, AC-18: the calls sit in the CLI block, where the exact-form checks of test_pipeline_files read them."""
        text = self.build_text()
        cli_command = re.escape(constants.CLI_COMMAND)
        for call in (r'build close\b[^\n]*--model-pick-accepted\b', r'lens tally sum\b', r'observe apply\b'):   # time-levers-ab ticket 02: the tally is in `build close`
            with self.subTest(call=call):
                self.assertRegex(text, rf'(?m)^{cli_command} {call}')

    def test_the_close_item_adds_the_model_pick_tally_after_ticket_result_rejected_at_two_fix_rounds_or_more(self):
        """AC-17: `fix rounds` 2 or more -> rejected 1, else accepted 1; the count is the one passed to
        `ticket result --fix-rounds` (`ticket show` prints no Metrics line)."""
        items = self.close_items()
        item = self.pick_item()
        self.assertLess(next(i for i, text in enumerate(items) if 'ticket result' in text), items.index(item))
        self.assertIn('lens tally add', item)
        self.assertRegex(item, r'(?i)(?:2 or more|≥ ?2|>= ?2)[^.]{0,80}rejected[^.]{0,20}1[^.]{0,40}(?:else|otherwise)'
                               r'[^.]{0,40}accepted[^.]{0,20}1')
        self.assertIn('fix rounds', item)
        self.assertIn('--fix-rounds', item)

    def test_an_implement_wide_ticket_adds_no_model_pick_line(self):
        """AC-17."""
        self.assertRegex(self.pick_item(), r'(?i)`implement_wide`[^.]{0,60}\b(?:no|not|never|without)\b'
                                           r'|\b(?:no|not|never|skip|without)\b[^.]{0,60}`implement_wide`')

    def test_an_implement_wide_ticket_adds_a_model_pick_wide_line_rejected_at_two_fix_rounds_or_more(self):
        """Cost-levers ticket 02, AC-8: one sentence of build's Close names `model_pick_wide`, `implement_wide`, the
        2-or-more rule and the else case."""
        close = self.build_text().split('**Close**', 1)[1].split('\n## ', 1)[0]
        assert_one_sentence(self, rule_sentences(close.replace('`', '')),
                            [r'\bmodel_pick_wide\b', r'\bimplement_wide\b', r'(?i)(?:2 or more|≥ ?2|>= ?2)',
                             r'(?i)\brejected\b', r'(?i)\b(?:else|otherwise)\b[^.;]*\baccepted\b'],
                            'no Close sentence adds a model_pick_wide line for an implement_wide ticket, rejected at 2 or more fix rounds, else accepted')

    def test_a_ticket_without_a_model_line_is_implement_and_gets_a_model_pick_line(self):
        """AC-17, Amended 2026-10-10: adhoc and light-path tickets have no `Model:` line."""
        self.assertRegex(self.pick_item(), r'(?i)\b(?:no|without|missing|lacks?)\b[^.]{0,40}`Model:`[^.]{0,80}`implement`(?![\w])'
                                           r'|`Model:`[^.]{0,30}\b(?:missing|absent)\b[^.]{0,60}`implement`(?![\w])')

    def test_a_resumed_build_with_an_unknown_fix_rounds_count_adds_no_model_pick_line(self):
        """AC-17, Amended 2026-10-10: `ticket show` cannot give the count back."""
        self.assertRegex(self.pick_item(), r'(?i)\bunknown\b[^.]{0,60}\b(?:adds? no|no|never|skip\w*)\b[^.]{0,30}(?:line|`model_pick`)')

    def test_build_sums_and_applies_after_the_close_only_when_its_caller_said_last_review_yes(self):
        """AC-18, Amended 2026-10-10 (D-33): the tally is added at each close; only the sum waits. Build always tells
        review "last review: no"; its own caller says "last review: yes" on the user's last ticket, or `conduct` with
        one ticket (a unit of more tickets sums in conduct's cumulative review)."""
        items = self.close_items()
        close = ' '.join(items)
        for token in ('model_pick', 'lens tally sum', 'observe apply'):
            self.assertIn(token, close)
        self.assertLess(close.index('model_pick'), close.index('lens tally sum'))
        summing = [item for item in items if 'lens tally sum' in item]
        self.assertEqual(len(summing), 1, summing)
        self.assertIn('observe apply', summing[0])
        self.assertLess(summing[0].index('lens tally sum'), summing[0].index('observe apply'))
        self.assertRegex(summing[0], r'(?i)\buser\b')
        self.assertIn('last review: yes', summing[0])
        self.assertIn('`conduct`', summing[0])
        # Amended 2026-10-10 (D-33, cumulative review): a user who said neither yes nor no is asked at the close
        self.assertRegex(summing[0], r'(?i)\bask')
        self.assertIn('last ticket', summing[0])

    def test_build_tells_review_its_rounds_are_not_the_last(self):
        """AC-18, D-33: the Review paragraph passes "last review: no" in place of "last review of the session"."""
        review = self.build_text().split('**Review**', 1)[1].split('\n\n', 1)[0]
        self.assertIn('last review: no', ' '.join(review.split()))

    def test_review_step_10_keeps_the_sum_for_the_user_specify_slice_and_conduct(self):
        """AC-18, Amended 2026-10-10: step 9 keeps its number (the plan-gate test pins it), so the callers go in
        step 10."""
        step = next(line for line in self.REVIEW.read_text(encoding='utf-8').splitlines() if line.startswith('10. '))
        for token in ('lens tally sum', 'observe apply', 'user', '`specify`', '`slice`', '`conduct`', 'last review: yes'):
            with self.subTest(token=token):
                self.assertIn(token, step)

    def test_observe_lists_model_pick_among_the_fixed_lens_names(self):
        """AC-18."""
        text = ' '.join(self.OBSERVE.read_text(encoding='utf-8').split())
        names = re.search(r'fixed names[^)]*\([^)]*\)', text)
        self.assertIsNotNone(names, 'observe no longer lists the fixed lens names')
        self.assertIn('`model_pick`', names.group(0))


class LensReplaceDocsTest(unittest.TestCase):
    """Calibrate-fixes-1 ticket 02 (AC-6): the reference and review step 10 no longer say that a later lens line of
    the session is skipped or lost. The docstrings of observe.py and lens.py are checked by the ticket review."""
    REFERENCE = PLUGIN.parent.parent / 'docs' / 'reference.md'
    REVIEW = PLUGIN / 'skills' / 'review' / 'SKILL.md'

    def test_the_reference_no_longer_says_observe_apply_skips_a_lens_or_puts_each_lens_in_once(self):
        if not self.REFERENCE.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        text = ' '.join(self.REFERENCE.read_text(encoding='utf-8').split())
        for old in ('skips a lens it already logged', 'home gets each lens once', 'put each lens into home once'):
            with self.subTest(old=old):
                self.assertFalse(old in text, f'docs/reference.md still says: {old}')

    def test_review_step_10_no_longer_says_an_applied_lens_is_skipped_and_a_later_run_lost(self):
        step = next(line for line in self.REVIEW.read_text(encoding='utf-8').splitlines() if line.startswith('10. '))
        for old in ('a lens already applied in the session is skipped', 'a later run is lost'):
            with self.subTest(old=old):
                self.assertFalse(old in step, f'review step 10 still says: {old}')

    def test_the_reference_and_review_step_10_state_that_a_later_apply_replaces_the_line(self):
        """AC-6, the new contract (review round 1): the `lens tally sum` bullet and the review section line of the
        reference, and step 10."""
        step = next(line for line in self.REVIEW.read_text(encoding='utf-8').splitlines() if line.startswith('10. '))
        phrase = "a later apply replaces the session's line of each lens"
        self.assertTrue(phrase in ' '.join(step.split()), f'review step 10 lacks: {phrase}')
        if not self.REFERENCE.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        text = ' '.join(self.REFERENCE.read_text(encoding='utf-8').split())
        for phrase in ("replaces the session's line with larger ones", "replacing the session's earlier line"):
            with self.subTest(phrase=phrase):
                self.assertTrue(phrase in text, f'docs/reference.md lacks: {phrase}')

    def test_observe_says_a_capture_adds_no_entry_for_the_names_lens_tally_holds(self):
        """Review round 1 (user decision): the capture would add a second, smaller line for a name `lens tally`
        already counts; a later apply replaces or refuses it (ADR-0021)."""
        text = ' '.join((PLUGIN / 'skills' / 'observe' / 'SKILL.md').read_text(encoding='utf-8').split())
        clause = 'A capture adds no entry for those names'
        self.assertTrue(clause in text, f'observe SKILL.md lacks: {clause}')


class AmendedLinesDocsTest(unittest.TestCase):
    """Calibrate-fixes-1 ticket 03 (AC-9 .. AC-12, D-15): the feature reviewer names the file and the AC-n or D-n of
    each proposed Amended line; review's main window asks one yes at the end and writes them with `ticket amend`.
    Short phrases only: the review BRIEFS.md has a byte cap."""
    FEATURE = PLUGIN / 'agents' / 'feature.md'
    BRIEFS = PLUGIN / 'skills' / 'review' / 'BRIEFS.md'

    def main_window_text(self):
        """The text from the first `## ` heading that names the main window to the end of BRIEFS.md, whitespace folded."""
        lines = self.BRIEFS.read_text(encoding='utf-8').splitlines()
        start = next((i for i, line in enumerate(lines) if line.startswith('## ') and 'main window' in line.lower()), None)
        self.assertIsNotNone(start, 'review BRIEFS.md has no main-window section')
        return ' '.join(' '.join(lines[start:]).split())

    def test_the_feature_agent_item_11_asks_for_the_target_file_and_the_ac_n_or_d_n_of_each_proposed_amended_line(self):
        """AC-9."""
        item = next(line for line in self.FEATURE.read_text(encoding='utf-8').splitlines() if line.startswith('11. '))
        item = ' '.join(item.split())
        self.assertIn('Amended', item)
        self.assertRegex(item, r'\bfile\b')
        self.assertIn('AC-n or D-n', item)

    def test_the_main_window_shows_one_list_of_all_rounds_asks_one_yes_and_runs_ticket_amend_with_after_for_each(self):
        """AC-10."""
        text = AmendedFactLinesTest.amended_text(self)
        for phrase in ('end of the review', 'one list', 'all rounds', 'one yes',
                       "`ticket amend <file> --after <AC-n|D-n> '<text>'`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_a_proposed_line_that_names_no_ac_n_or_d_n_is_written_with_ticket_amend_and_no_after(self):
        """AC-11."""
        text = AmendedFactLinesTest.amended_text(self)
        self.assertRegex(text, r'no `?AC-n`? or `?D-n`?')
        self.assertIn("`ticket amend <file> '<text>'`", text)
        self.assertIn('without `--after`', text)

    def test_the_main_window_writes_the_lines_also_for_a_build_the_user_started_and_a_no_writes_none_and_lists_them(self):
        """AC-12, and ticket 07's review (2026-10-23): a build the user started asks; a build under conduct hands back."""
        text = AmendedFactLinesTest.amended_text(self)
        self.assertRegex(text, r'a `?build`? the user started')
        self.assertIn('a no writes none', text)
        self.assertRegex(text, r'lists? them in the handoff')


class DocsAtFinishTest(unittest.TestCase):
    """Workflow-routes ticket 05 (AC-26 .. AC-28, D-6, D-7, D-13): one docs pass at conduct's finish before the cumulative
    review, and the feature reviewer's docs drift in cumulative mode only, with the copy check. Key words only, so the
    wording stays free; conduct's SKILL.md is at its byte cap, so the brief sits in DOCS-PASS.md."""
    CONDUCT = ConductSkillTest.SKILL
    DOCS_PASS = CONDUCT.parent / 'DOCS-PASS.md'
    DOCS_PASS_MAX_BYTES = 2 * 1024   # the docs-pass brief, loaded only at the finish
    FEATURE = AmendedLinesDocsTest.FEATURE
    BRIEFS = AmendedLinesDocsTest.BRIEFS

    def finish_text(self):
        """The conduct SKILL.md text from the `## Finish` heading to the end, whitespace folded."""
        text = self.CONDUCT.read_text(encoding='utf-8')
        self.assertIn('\n## Finish', text, 'conduct SKILL.md has no Finish section')
        return ' '.join(text.split('\n## Finish', 1)[1].split())

    def test_the_finish_runs_one_docs_pass_through_the_implementer_port_before_the_cumulative_review(self):
        """AC-26: the docs-pass step names the `implementer` port and comes before the cumulative review step."""
        finish = self.finish_text()
        found = re.search(r'(?i)\bdocs pass\b', finish)
        self.assertIsNotNone(found, 'conduct Finish has no docs pass')
        review = finish.find('`anomaly:review` cumulative')
        self.assertGreater(review, -1, 'conduct Finish has no cumulative review step')
        self.assertLess(found.start(), review, 'the docs pass comes after the cumulative review')
        steps = re.split(r'\s(?=\d{1,2}\. [A-Z`])', finish)
        step = next(text for text in steps if re.search(r'(?i)\bdocs pass\b', text))
        self.assertIn('`implementer`', step, 'the docs-pass step does not name the `implementer` port')

    def test_the_finish_names_the_docs_pass_brief_once_and_the_brief_holds_amended_d_n_restates_t_n_and_link_never_copy(self):
        """AC-26 and its Amended line (2026-10-23), D-13, D-7: SKILL.md names DOCS-PASS.md on one line, in the Finish; the
        brief lists the unit's `Amended` and `D-n` lines and each ticket's `Restates:` files and `T-n` term lines, and
        says to link the owner of a fact, never copy it; the file fits its cap."""
        self.assertTrue(self.DOCS_PASS.is_file(), 'skills/conduct/DOCS-PASS.md is missing')
        about = named_once_about(self, self.CONDUCT.read_text(encoding='utf-8'), self.DOCS_PASS)
        self.assertRegex(about, r'(?i)docs pass')
        self.assertIn('Finish', about)
        self.assertLessEqual(self.DOCS_PASS.stat().st_size, self.DOCS_PASS_MAX_BYTES)
        text = ' '.join(self.DOCS_PASS.read_text(encoding='utf-8').split())
        for token in ('Amended', 'D-n', 'Restates', 'T-n'):
            with self.subTest(token=token):
                self.assertIn(token, text)
        self.assertRegex(text, r'(?i)\blink\b[^.]{0,40}\bowner\b')
        self.assertRegex(text, r'(?i)\bnever copy\b')

    def test_the_feature_reviewer_names_docs_drift_only_in_cumulative_mode_and_on_the_light_path(self):
        """AC-27: every line of feature.md that names docs drift also names the cumulative mode."""
        lines = [' '.join(line.split()) for line in self.FEATURE.read_text(encoding='utf-8').splitlines()
                 if re.search(r'(?i)docs drift', line)]
        self.assertTrue(lines, 'feature.md has no docs-drift item')
        for line in lines:
            with self.subTest(line=line[:60]):
                self.assertRegex(line, r'(?i)\bcumulative\b')

    def test_the_ticket_review_brief_no_longer_puts_docs_drift_in_scope_for_ticket_mode(self):
        """AC-27, ticket-review half: no line of the anomaly:feature brief names docs drift without the cumulative mode."""
        text = self.BRIEFS.read_text(encoding='utf-8')
        section = text.split('\n## anomaly:feature', 1)[1].split('\n## ', 1)[0]
        for line in section.splitlines():
            if re.search(r'(?i)docs drift', line):
                with self.subTest(line=line[:60]):
                    self.assertRegex(line, r'(?i)\bcumulative\b')

    def test_the_feature_reviewer_raises_a_medium_for_a_doc_that_repeats_a_literal_value_a_code_file_owns_and_the_fix_is_a_link(self):
        """AC-28, D-7: a Medium finding for a doc line that repeats a literal value a code file owns; the fix is to
        replace the copy with a link to the owner."""
        text = self.FEATURE.read_text(encoding='utf-8')
        lines = [' '.join(line.split()) for line in text.splitlines()]
        self.assertTrue([line for line in lines if 'Medium' in line and re.search(r'(?i)\bliteral value\b[^.]*\bown', line)],
                        'no line of feature.md raises a Medium for a doc that repeats a literal value a code file owns')
        self.assertRegex(' '.join(text.split()), r'(?i)replace the copy with a link to the owner')

    def test_a_one_ticket_unit_skips_the_cumulative_review_only_when_the_docs_pass_made_no_commit(self):
        """AC-26, Amended 2026-10-23 (user): step 17 no longer skips the review for one ticket; DOCS-PASS.md's main-window
        section skips it only when the docs pass made no commit, and runs it when the pass made one."""
        self.assertNotRegex(self.finish_text(), r'(?i)one ticket: no review')
        text = ' '.join(self.DOCS_PASS.read_text(encoding='utf-8').split())
        self.assertRegex(text, r'(?i)one ticket[^.]{0,60}\bno commit\b[^.]{0,30}\bskip\b[^.]{0,30}cumulative review')
        self.assertRegex(text, r'(?i)made a commit[^.]{0,20}\brun it\b')

    def test_the_implementer_brief_updates_docs_in_the_same_change_on_the_light_path(self):
        """D-6, Amended 2026-10-23 (user): the light path has no finish, so its implementer updates docs in the same change."""
        brief = SkillFileTest.BUILD_SKILL.parent / 'BRIEFS.md'
        items = [' '.join(item.split()) for item in re.split(r'\n(?=- )', brief.read_text(encoding='utf-8'))]
        self.assertTrue([item for item in items if re.search(r'(?i)\blight path\b[^.]{0,60}\bsame change\b', item)],
                        'no implementer brief line updates docs in the same change on the light path')

    def test_the_feature_reviewer_runs_docs_drift_in_combined_mode_only_on_the_light_path(self):
        """D-6 and AC-27, Amended 2026-10-23 (user): item 6 and the stale-doc High run in combined mode only on the light
        path; a look or docs ticket inside a unit, also reviewed in combined mode, is not checked for drift."""
        lines = [' '.join(line.split()) for line in self.FEATURE.read_text(encoding='utf-8').splitlines()]
        for name, found in (('item 6', [line for line in lines if line.startswith('6. Docs drift')]),
                            ('High', [line for line in lines if line.startswith('- High:')])):
            with self.subTest(line=name):
                self.assertEqual(len(found), 1)
                self.assertRegex(found[0], r'(?i)\bcombined mode on the light path\b')

    def test_the_combined_mode_brief_line_says_whether_the_run_is_the_light_path(self):
        """D-6 and AC-27, Amended 2026-10-23 (user), review round 2 of ticket 05: docs drift runs in combined mode only on
        the light path, so the anomaly:code brief's combined-mode line carries a light-path flag."""
        section = self.BRIEFS.read_text(encoding='utf-8').split('\n## anomaly:code', 1)[1].split('\n## ', 1)[0]
        combined = [line for line in section.splitlines() if line.startswith('- Combined mode:')]
        self.assertEqual(len(combined), 1, 'the anomaly:code brief has no single combined-mode line')
        self.assertRegex(combined[0], r'(?i)\blight path: <yes\|no>')

    def test_the_docs_pass_brief_names_its_role_branch_merge_and_resume_lines(self):
        """AC-26, review round 1 of ticket 05: the dispatch names `implement_wide` and effort; the main window skips the
        pass on a `docs pass` log line, runs it on a `<key>-docs` branch merged `--no-ff`, and logs `docs pass none`
        when the pass made no commit."""
        text = self.DOCS_PASS.read_text(encoding='utf-8')
        self.assertRegex(' '.join(text.split()), r'`implement_wide`[^.]{0,30}\beffort\b')
        self.assertIn('\n## Main window', text, 'DOCS-PASS.md has no main-window section')
        section = ' '.join(text.split('\n## Main window', 1)[1].split())
        self.assertRegex(section, r'`docs pass` line[^.]{0,20}\bskip the pass\b')
        self.assertRegex(section, r'`<key>-docs`[^.]{0,80}`--no-ff`')
        self.assertIn('`docs pass none`', section)


def rule_sentences(text):
    """The sentences and list items of a doc, whitespace folded (a sentence ends at `. ` or `; `)."""
    parts = re.split(r'(?<=[.;])\s+|\n\s*(?:[-*]|\d+\.)\s|\n\n', text)
    return [' '.join(part.split()) for part in parts if part.strip()]


def assert_one_sentence(case, sentences, patterns, message, flags=0):
    """Fails `case` with `message` unless one sentence of `sentences` matches every pattern (`re.search` with `flags`)."""
    case.assertTrue(any(all(re.search(pattern, sentence, flags) for pattern in patterns) for sentence in sentences), message)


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


class LookWavesTest(unittest.TestCase):
    """Workflow-routes ticket 06 (AC-24, AC-25, AC-33 conduct half, AC-34 conduct half; the `ui_check` and ROUTES.md halves
    of AC-23, AC-25 and AC-33 are in SkillFileTest). Key words only, so the wording stays free. Conduct's SKILL.md is at its
    byte cap, so SKILL.md holds one pointer line to WAVES.md in Run and one in Finish, and the wave rules may sit in any doc
    of the conduct folder (WAVES.md, PARALLEL.md)."""
    CONDUCT = ConductSkillTest.SKILL
    PARALLEL = ConductSkillTest.PARALLEL
    WAVES = CONDUCT.parent / 'WAVES.md'
    WAVES_MAX_BYTES = 3 * 1024 + 78   # the wave ui_check, the deferred proof and the final screenshot set, loaded only for a wave or unit with look ACs; +78: D-29's raise, of which ticket 04's `anomaly:ui-check` in the wave check takes +22 (3064 → 3086) (cost-levers ticket 04, D-29, 2026-10-27; the user approved the raise)

    def conduct_text(self):
        """Every doc of the conduct folder as one text: where a wave rule sits is free."""
        return '\n\n'.join(path.read_text(encoding='utf-8') for path in sorted(self.CONDUCT.parent.glob('*.md')))

    def any_sentence(self, patterns, message):
        """Fails with `message` unless one sentence of the conduct docs matches every pattern."""
        assert_one_sentence(self, rule_sentences(self.conduct_text()), patterns, message)

    def test_the_skill_points_to_waves_md_once_in_run_and_once_in_finish_and_the_doc_fits_its_cap(self):
        """AC-24, AC-25 and the Amended lines (2026-10-23, user): two pointer lines, Run (waves) and Finish, each saying it is
        for `look` tickets or ACs; the doc fits its cap."""
        self.assertTrue(self.WAVES.is_file(), 'skills/conduct/WAVES.md is missing')
        self.assertLessEqual(self.WAVES.stat().st_size, self.WAVES_MAX_BYTES)
        fields, body = frontmatter.split(self.CONDUCT.read_text(encoding='utf-8'))
        self.assertNotIn(self.WAVES.name, ' '.join(str(value) for value in fields.values()))
        self.assertEqual(body.count(self.WAVES.name), 2, 'SKILL.md does not name WAVES.md on exactly two lines')
        for heading, section in (('Run', body.split('\n## Run', 1)[1].split('\n## ', 1)[0]), ('Finish', body.split('\n## Finish', 1)[1])):
            named = [line for line in section.splitlines() if self.WAVES.name in line]
            with self.subTest(section=heading):
                self.assertEqual(len(named), 1, f'{heading} does not name WAVES.md on one line')
                self.assertRegex(named[0], r'\blook\b')

    def test_the_finish_points_to_the_screenshot_doc_before_the_ship_step(self):
        """AC-24: the final screenshot step comes before `anomaly:ship`."""
        finish = ' '.join(self.CONDUCT.read_text(encoding='utf-8').split('\n## Finish', 1)[1].split())
        pointer, ship = finish.find(self.WAVES.name), finish.find('`anomaly:ship`')
        self.assertGreater(pointer, -1, 'Finish does not point to WAVES.md')
        self.assertGreater(ship, -1, 'Finish has no `anomaly:ship` step')
        self.assertLess(pointer, ship, 'the screenshot pointer comes after `anomaly:ship`')

    def test_the_finish_shows_the_final_screenshot_set_to_the_user_once_by_look_ac_id_before_ship(self):
        """AC-24: once, labelled by `look` AC id, before `anomaly:ship`."""
        self.any_sentence((r'(?i)screenshot', r'\bonce\b', r'(?i)\buser\b'), 'no rule shows the user the screenshot set once')
        self.any_sentence((r'(?i)screenshot', r'\bAC id\b', r'\blook\b'), 'no rule labels the screenshots by look AC id')
        self.any_sentence((r'(?i)screenshot', r'\bbefore\b', r'`anomaly:ship`'), 'no rule shows the screenshots before `anomaly:ship`')

    def test_the_parallel_doc_lets_several_look_tickets_be_par_and_drops_the_one_ui_check_ticket_limit(self):
        """AC-25, D-22: the checklist rule `at most one par ticket needs the ui_check port` is replaced; a sentence says two
        or more `look` tickets can be `par`."""
        self.assertNotRegex(' '.join(self.PARALLEL.read_text(encoding='utf-8').split()), r'(?i)at most one[^.;]*`?ui_check`?')
        self.any_sentence((r'\blook\b', r'\bpar\b', r'(?i)\b(?:two or more|several|more than one|any number|each|all)\b'),
                          'no rule says several look tickets can be par')

    def test_a_wave_runs_one_ui_check_on_the_integration_tip_after_its_merges_and_each_failure_starts_one_fix_round_off_that_tip(self):
        """AC-25, D-22."""
        self.any_sentence((r'`ui_check`', r'\bwave\b', r'integration tip', r'\bmerges?\b', r'(?i)\b(?:one|once|per wave|each wave)\b'),
                          'no rule runs one ui_check per wave on the integration tip after the merges')
        self.any_sentence((r'(?i)\bfailure\b', r'(?i)\bfix round\b', r'(?i)\b(?:each|one)\b', r'\bbranch\b', r'\btip\b'),
                          'no rule starts one fix round on a branch off the tip for each failure')

    def test_conduct_calls_ticket_proof_with_wave_and_with_the_report_path_and_writes_the_report_path_only_for_a_met_wave_report(self):
        """AC-33 (conduct half), D-30: both `ticket proof` call forms parse; the report path goes on each ticket of the wave
        only when that report has every `look` AC met; a not-met report leaves the wave proof open; each failure is one fix
        round, then a new check."""
        calls = [' '.join(call.split()) for call in re.findall(r'`(?:[^`]*\s)?(ticket proof [^`]+)`', self.conduct_text())]
        parser = cli.build_parser()
        for name, form in (('--wave', r'ticket proof \S+ look --wave \S+$'), ('report path', r'ticket proof \S+ look \S*proof/\S*look\.md$')):
            with self.subTest(form=name):
                found = [call for call in calls if re.match(form, call)]
                self.assertTrue(found, f'no `ticket proof <ticket> look ...` call with the {name} in the conduct docs')
                for call in found:
                    self.assertFalse(refused(parser, call), f'the CLI parser refuses: {call}')
        self.any_sentence((r'(?i)\breport\b', r'\bmet\b', r'(?i)\b(?:only|unless)\b', r'(?i)\b(?:every|all)\b', r'(?i)\bticket'),
                          'no rule writes the report path on each ticket only when every look AC is met')
        self.any_sentence((r'\bnot met\b', r'(?i)\bopen\b'), 'no rule leaves the wave proof open for a not-met report')
        self.any_sentence((r'(?i)\bfailure\b', r'(?i)\bfix round\b', r'(?i)\bnew (?:`?ui_check`? )?check\b|\bagain\b|\bre-?runs?\b'),
                          'no rule follows each fix round with a new check')

    def test_conduct_starts_no_next_wave_while_a_wave_proof_is_open_and_names_the_ticket(self):
        """AC-34 (conduct half): the open `Proof: look wave <n>` line is read from `ticket show`; no next wave while one is
        open; the stop names the ticket."""
        self.any_sentence((r'(?i)\bnext wave\b', r'(?i)\bopen\b', r'(?i)\bwave proof\b|Proof: look wave', r'(?i)\b(?:no|not|never|stop|stops|wait|waits|refuse|refuses)\b',
                           r'(?i)\bnam\w*\b[^.;]*\bticket'), 'no rule starts no next wave while a wave proof is open, naming the ticket')
        self.any_sentence((r'ticket show', r'Proof: look wave'), 'no rule reads the open wave proof from ticket show')

    def test_a_wave_fix_round_merge_gets_a_warm_delta_round_then_one_verify_then_the_new_check(self):
        """Ticket 06 review round 1: as build's fix rounds and conduct's step 18, a wave fix round is reviewed and verified."""
        self.any_sentence((r'(?i)\bfix round\b', r'\bmerge\b', r'`anomaly:review` delta[^;]*\bwarm\b[^;]*`command verify`[^;]*`ui_check`'),
                          'no rule runs a warm delta round and one verify after a wave fix round merge, before the new ui_check')

    def test_the_finish_set_comes_from_the_step_19_check_on_the_final_tip_and_its_named_report(self):
        """Ticket 06 review round 1: a wave report can show a screen a later wave changed, so the set shown once comes
        from step 19's `ui_check` on the final tip, whose report has a named path in `proof/`."""
        self.any_sentence((r'`ui_check`', r'final tip', r'(?i)\bstep 19\b'), 'no rule runs the finish ui_check on the final tip')
        self.any_sentence((r'(?i)screenshot', r'\bonce\b', r'proof/finish-look\.md'), 'the screenshot set does not come from the finish report')

    def test_the_wave_check_gets_the_absolute_report_and_explore_paths_and_the_report_path_goes_only_on_wave_proof_tickets(self):
        """Ticket 06 review round 1 (Lows): the agent's checkout is the worktree, so the dispatch passes absolute paths; the
        report path goes only on tickets that hold `Proof: look wave <n>`, not on a `par` ticket with no look AC."""
        self.any_sentence((r'(?i)\bpass\b', r'(?i)\babsolute\b', r'proof/wave-[^\s`]*look\.md', r'explore\.md'),
                          'the wave check is not passed the absolute report and explore.md paths')
        self.any_sentence((r'\bmet\b', r'(?i)\bonly\b', r'\bholds?\b[^.;]*Proof: look wave'),
                          'the met report path is not limited to the tickets that hold the wave proof')

    def test_the_kickoff_text_names_the_open_wave_proofs_and_waves_md(self):
        """Ticket 06 review round 1, AC-34 Amended line: a fresh or chip session never reads WAVES.md unless KICKOFF.md
        names the open wave proofs and the doc."""
        lines = ConductSkillTest.KICKOFF.read_text(encoding='utf-8').splitlines()
        self.assertTrue(any(re.search(r'(?i)\bopen wave proofs?\b', line) and self.WAVES.name in line for line in lines),
                        'KICKOFF.md has no line that names the open wave proofs and WAVES.md')

    def test_a_look_ac_not_met_in_the_finish_report_stops_as_a_red_verify(self):
        """Ticket 06 review round 2: `mr verified` reads only open wave proofs, so a failed final look must stop the finish."""
        self.any_sentence((r'(?i)\bfinish report\b', r'\bnot met\b', r'(?i)\bstop', r'(?i)\bred verify\b'),
                          'no rule stops the finish when its report has a look AC not met')


class FinishFileAdrTest(unittest.TestCase):
    """Mr-body-finish-results ticket 01, AC-19."""
    ADRS = PLUGIN.parent.parent / 'docs' / 'adr'

    def test_adr_0028_names_the_finish_file_and_its_only_writer(self):
        if not self.ADRS.is_dir():
            self.skipTest('no docs/adr two folders above the plugin: an installed copy, not the repository')
        found = sorted(self.ADRS.glob('0028-*.md'))
        self.assertEqual(len(found), 1, 'docs/adr/0028-*.md is missing')
        text = found[0].read_text(encoding='utf-8')
        self.assertIn('finish.md', text)
        self.assertIn('mr finish', text)


class ReadmeMetricTest(unittest.TestCase):
    """Workflow-routes ticket 09, AC-32."""
    README = PLUGIN.parent.parent / 'README.md'
    METRIC = 'active minutes per merged ticket'

    def test_the_readme_names_the_metric_its_formula_and_the_sessions_it_leaves_out(self):
        if not self.README.is_file():
            self.skipTest('no README.md two folders above the plugin: an installed copy, not the repository')
        text = self.README.read_text(encoding='utf-8')
        paragraphs = [flat for flat in (' '.join(part.split()).lower() for part in re.split(r'\n\s*\n', text))
                      if self.METRIC in flat]
        self.assertTrue(paragraphs, f'README.md does not name {self.METRIC!r}')
        for words in ('divided by', 'build line', 'left out'):
            with self.subTest(words=words):
                self.assertIn(words, paragraphs[0])


class BuildRunnerTest(unittest.TestCase):
    """Autopilot-runner ticket 04 (AC-3 to AC-7, AC-57, D-2, D-4, D-5, D-22, D-39, D-40, D-59 and their Amended lines): the
    runner agent's text, conduct's Run step and the briefs a runner sends. The tools line (AC-1) is in SkillFileTest. Short
    phrases only, with backticks and line breaks folded away, so the wording around them stays free."""
    RUNNER = PLUGIN / 'agents' / 'runner.md'
    CONDUCT = PLUGIN / 'skills' / 'conduct' / 'SKILL.md'
    RUNNER_DOC = PLUGIN / 'skills' / 'conduct' / 'RUNNER.md'
    RUNNER_MAX_BYTES = 1024 + 89 + 160 + 64 + 16 + 47# conduct's runner hand-backs and inline fallback, loaded only at the Run step's dispatch (review fix, 2026-10-23); +89: log each runner observe candidate as candidate: (autopilot-runner finish fixes, 2026-10-23; the user approved the raise); +160 for conduct's relay of a runner's late child hand-back (fix A, 2026-10-24; the user approved the raise); +64: a command id in waiting: has no hand-back to relay (verify-in-background, 2026-10-26; the user approved the raise); +16: the command-id line says it is no news (verify-in-background review, 2026-10-26; the user approved the raise); +47: the candidate lines in one `log add` (time-levers-ab ticket 02, D-43, 2026-10-26)
    BRIEFS = {'build/BRIEFS.md': PLUGIN / 'skills' / 'build' / 'BRIEFS.md', 'build/TEST-WRITER.md': PLUGIN / 'skills' / 'build' / 'TEST-WRITER.md',
              'build/UI-CHECK.md': PLUGIN / 'skills' / 'build' / 'UI-CHECK.md', 'review/BRIEFS.md': PLUGIN / 'skills' / 'review' / 'BRIEFS.md'}

    def folded(self, path):
        self.assertTrue(path.is_file(), f'{path.relative_to(PLUGIN).as_posix()} is missing')
        return ' '.join(path.read_text(encoding='utf-8').replace('`', '').split())

    def near(self, text, start, *tokens, span=400):
        """True when one occurrence of `start` has every token within `span` characters after it."""
        return any(all(token in text[found.start():found.start() + span] for token in tokens) for found in re.finditer(re.escape(start), text))

    def test_the_runner_runs_build_through_the_skill_tool_and_names_its_close_summary_and_its_four_hand_backs(self):
        """AC-3 (the Skill tool), AC-4 (the 12-line summary and its parts), AC-5 (`stop:`), AC-6 (`waiting:`), AC-57
        (`stop: no Agent tool`), D-5 and D-40 (the SubagentHandback line and agent IDs in every brief it sends), AC-12 (`stop before Merge`)."""
        text = self.folded(self.RUNNER)
        for phrase in ('anomaly:build', 'Skill tool', 'at most 12 lines', 'merge sha', 'ticket result', 'Open:', 'auto:', 'stops', 'stop before Merge',
                       'at most 5 observe candidates', 'evidence', 'decision Amended lines', 'outside the 12-line count',
                       'stop: <question>', 'waiting: <agent id', 'stop: no Agent tool', 'SubagentHandback', 'by agent ID'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        self.assertTrue(self.near(text, 'anomaly:build', 'Skill tool', span=200), 'the runner does not run anomaly:build through the Skill tool')
        self.assertTrue(self.near(text, 'decision Amended lines', 'in full', 'outside the 12-line count', span=200),
                        'pending decision Amended lines do not follow the summary in full, outside the 12-line count')

    def test_conduct_dispatches_the_runner_on_orchestrate_answers_stop_by_agent_id_takes_waiting_as_no_news_relays_a_named_hand_back_and_stops_a_run_with_no_summary(self):
        """AC-3, AC-5, AC-6, AC-7 (the conduct half; Amended 2026-10-23: the hand-back rules live in conduct/RUNNER.md, loaded at
        dispatch): SKILL.md's Run step dispatches `anomaly:runner` on the `orchestrate` role with the ticket's absolute path,
        `<wt>` and the "last review" value, and names RUNNER.md; RUNNER.md holds the `stop:`, `waiting:` and no-summary rules."""
        text = self.folded(self.CONDUCT)
        run = text.split('## Run', 1)[-1].split('## Report', 1)[0]
        with self.subTest(rule='dispatch'):
            self.assertTrue(self.near(run, 'anomaly:runner', 'orchestrate', 'absolute path', '<wt>', 'last review'),
                            'the Run step does not dispatch anomaly:runner on orchestrate with the path, <wt> and "last review"')
            self.assertIn('RUNNER.md', run, 'the Run step does not name RUNNER.md')
        with self.subTest(rule='stop answered by agent ID'):
            self.assertTrue(self.near(self.folded(self.RUNNER_DOC), 'stop:', 'ask the user', 'answer', 'agent ID', span=300), 'no `stop:` hand-back is answered by agent ID')
        with self.subTest(rule='waiting is no news'):
            self.assertTrue(self.near(self.folded(self.RUNNER_DOC), 'waiting:', 'no news', span=300), '`waiting:` is not taken as no news')
        with self.subTest(rule='verify-in-background AC-3: a command id in waiting: has no hand-back to relay and is no news'):
            assert_one_sentence(self, rule_sentences(self.RUNNER_DOC.read_text(encoding='utf-8').replace('`', '')),
                                [r'waiting:', r'(?i)\bcommand id\b', r'(?i)\bno hand-back\b', r'(?i)\bno news\b', r'(?i)\bclose summary\b', r'stop:'],
                                'RUNNER.md: no one sentence says a command id in `waiting:` has no hand-back to relay, is no news, and conduct waits for the close summary or `stop:`')
        with self.subTest(rule='a hand-back from an agent a waiting: line names goes to that runner'):
            self.assertTrue(self.near(self.folded(self.RUNNER_DOC).lower(), 'waiting:', 'verbatim', 'agent id', 'sendmessage', 'to that runner', 'no copy'),
                            'a hand-back from an agent ID a `waiting:` line names is not sent to that runner by agent ID with SendMessage, verbatim, with no copy kept')
        with self.subTest(rule='no summary stops the wave'):
            self.assertTrue(self.near(self.folded(self.RUNNER_DOC), 'no close summary', 'stops the wave', 'ticket', 'new runner', 'ticket lines', span=400),
                            'a run with no close summary, `stop:` or `waiting:` does not stop the wave and resume from its ticket lines')

    def test_reference_and_the_adr_say_conduct_relays_a_hand_back_a_waiting_line_names_to_its_runner(self):
        """Runner hand-back routing, 2026-10-24: a `waiting:` runner's run has ended, so a late child hand-back reaches conduct,
        which sends it to the runner. reference.md's Run paragraph says so; ADR-0034 no longer says conduct ignores `waiting:`."""
        root = PLUGIN.parent.parent
        reference, adr = root / 'docs' / 'reference.md', root / 'docs' / 'adr' / '0034-build-runs-in-a-build-runner.md'
        if not reference.is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        self.assertTrue(adr.is_file(), 'docs/adr/0034-build-runs-in-a-build-runner.md is missing or renamed')

        def fold(path):
            return ' '.join(path.read_text(encoding='utf-8').replace('`', '').split()).lower()
        with self.subTest(rule='reference.md: conduct relays it to its runner'):
            run = fold(reference).split('one build runner per ticket', 1)[-1][:2500]
            self.assertTrue(self.near(run, 'waiting:', 'relays it to that runner', 'verbatim'),
                            'reference.md: the Run paragraph does not say conduct relays a hand-back a `waiting:` line names to that runner, verbatim')
        with self.subTest(rule='verify-in-background AC-4: reference.md restates the background verify, the command-id hand-back and the foreground exception'):
            sentences = rule_sentences(reference.read_text(encoding='utf-8').replace('`', ''))
            assert_one_sentence(self, sentences, [r'(?i)\bfull verify\b', r'run_in_background', r'(?i)\bnotice\b'],
                                'reference.md: no one sentence says the full verify starts with run_in_background and waits for its notice')
            assert_one_sentence(self, sentences, [r'ui_check', r'(?i)\bone message\b', r'(?i)\bafter ui_check ends\b', r'(?i)\bhas not exited\b'],
                                'reference.md: no one sentence restates that with ui_check the runner starts both in one message and hands back waiting after ui_check ends, only if the verify has not exited')
            self.assertFalse(any(re.search(r'(?i)\bfull verify runs in the foreground\b', sentence) for sentence in sentences),
                             'reference.md: a line still says the full verify runs in the foreground')
            assert_one_sentence(self, sentences, [re.escape('waiting: <command id> verify')],
                                'reference.md: no sentence restates the `waiting: <command id> verify` hand-back')
            assert_one_sentence(self, sentences, [r'(?i)\bforeground\b', r'(?i)\bseveral in one message\b', r'(?i)\bfull verify\b', r'(?i)\bone exception\b'],
                                'reference.md: the runner foreground rule does not name build\'s full verify as its one exception')
        with self.subTest(rule='ADR-0034: conduct no longer ignores waiting:'):
            self.assertNotIn('conduct ignores waiting:', fold(adr))
        with self.subTest(rule='ADR-0034: conduct sends it to that runner'):
            self.assertTrue(self.near(fold(adr), 'waiting:', 'sent to that runner', 'verbatim'),
                            'ADR-0034: the Decision does not say a reply a `waiting:` line names is sent to that runner, verbatim')

    def test_adr_0044_records_the_background_verify_with_its_sections_its_option_b_its_risk_and_why_it_is_not_a_lever(self):
        """verify-in-background AC-5: the new ADR has the house sections and a Decision that says why ADR-0040's lever rule does not apply."""
        root = PLUGIN.parent.parent
        if not (root / 'docs' / 'reference.md').is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        path = root / 'docs' / 'adr' / '0044-build-verify-runs-in-the-background.md'
        self.assertTrue(path.is_file(), 'docs/adr/0044-build-verify-runs-in-the-background.md is missing')
        text = path.read_text(encoding='utf-8')
        for heading in ('Context', 'Decision', 'Why', 'Alternatives rejected', 'Accepted risks', 'Revisit', 'Sources'):
            with self.subTest(heading=heading):
                self.assertRegex(text, rf'(?m)^## {heading}\s*$', f'ADR-0044 has no "## {heading}" section')
        section = lambda name: text.split(f'\n## {name}', 1)[1].split('\n## ', 1)[0]
        with self.subTest(rule='Alternatives rejected names option B'):
            assert_one_sentence(self, rule_sentences(section('Alternatives rejected')), [r'(?i)\boption B\b', r'(?i)\bforeground first\b', r'600'],
                                'ADR-0044: Alternatives rejected does not name option B, foreground first, background only past the 600 s limit')
        with self.subTest(rule='Accepted risks: an open item with owner VK and a revisit date'):
            self.assertRegex(section('Accepted risks'), r'(?m)^- \[ \] .*\bOwner: VK\b.*\brevisit \d{4}-\d{2}-\d{2}\b', 'ADR-0044: no `- [ ]` risk with Owner: VK and a revisit date')
            assert_one_sentence(self, rule_sentences(section('Accepted risks')), [r'(?i)\bwake-up\b', r'(?i)\b2 runs\b', r'(?i)\bone app version\b'],
                                'ADR-0044: the risk does not say the runner wake-up rests on 2 runs in one app version')
        with self.subTest(rule='Decision: not a lever under ADR-0040'):
            assert_one_sentence(self, rule_sentences(section('Decision')), [r'(?i)\bnot a lever\b', r'ADR-0040', r'(?i)\bnot lost\b', r'(?i)\bnot a faster or cheaper build\b|\bfaster\b[^.;]*\bcheaper\b'],
                                'ADR-0044: the Decision does not say the change is not a lever under ADR-0040 because its goal is a verify whose output is not lost, not a faster or cheaper build')

    def test_the_conduct_runner_doc_fits_in_1_KB(self):
        self.assertTrue(self.RUNNER_DOC.is_file(), 'skills/conduct/RUNNER.md is missing')
        self.assertLessEqual(self.RUNNER_DOC.stat().st_size, self.RUNNER_MAX_BYTES)

    def test_conduct_builds_inline_after_the_spawn_depth_warning_or_a_no_agent_tool_stop_and_writes_the_auto_line_with_the_reason(self):
        """AC-57, D-59 and its Amended lines (the rules live in conduct/RUNNER.md, Amended 2026-10-23): the `ports` warning is
        decided before dispatch; `stop: no Agent tool` after it."""
        text = self.folded(self.RUNNER_DOC)
        line = 'auto: runner → inline'
        with self.subTest(rule='the auto line'):
            self.assertIn(line, text)
            self.assertTrue(self.near(text, line, 'reason', span=200), 'the auto line is not written with the reason')
        with self.subTest(rule='spawn-depth warning from ports'):
            self.assertTrue(self.near(text, 'spawn-depth', 'ports', 'inline', span=300), 'no inline build after the spawn-depth warning from ports')
        with self.subTest(rule='stop: no Agent tool'):
            self.assertTrue(self.near(text, 'stop: no Agent tool', 'inline', span=300), 'no inline build on `stop: no Agent tool`')

    def test_every_brief_a_runner_sends_says_each_answer_goes_through_subagent_handback_also_after_a_resume_and_names_agents_by_agent_id(self):
        """D-5, D-40: the implementer, test-writer, UI-walkthrough and reviewer briefs carry the same two phrases."""
        for name, path in self.BRIEFS.items():
            text = self.folded(path)
            for phrase in ('also after a resume', 'goes through SubagentHandback', 'by agent ID'):
                with self.subTest(brief=name, phrase=phrase):
                    self.assertIn(phrase, text)

    def conduct_step(self, number):
        """One numbered step line of conduct's SKILL.md, whitespace folded, backticks kept."""
        lines = self.CONDUCT.read_text(encoding='utf-8').splitlines()
        return ' '.join(next((line for line in lines if line.startswith(f'{number}. ')), '').split())

    def test_the_conduct_call_list_holds_conduct_next_with_json_and_the_context_estimate(self):
        """Autopilot-runner ticket 05, AC-23 (D-14): the CLI calls list names the call once; its own code is ticket 03's."""
        calls = [line for line in self.CONDUCT.read_text(encoding='utf-8').splitlines()
                 if line.startswith('python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py"') and ' conduct next ' in line]
        self.assertEqual(len(calls), 1, 'the CLI calls list has no single `conduct next` line')
        for token in ('<unit>', '--json', '--context <estimate>'):
            with self.subTest(token=token):
                self.assertIn(token, calls[0])

    def test_conducts_plan_go_on_and_context_steps_run_conduct_next_and_act_on_each_action(self):
        """AC-23 (D-14, D-48 and the Amended line under AC-23): steps 8, 14 and 15 each run `conduct next`; between them
        `wave` runs the listed tickets, `ask_user` asks the named stop, `finish` goes to Finish, and `fresh_session` shows
        the fresh-session card at once with no question. Short phrases only, so the wording around them stays free."""
        steps = {number: self.conduct_step(number) for number in (8, 14, 15)}
        for number, step in steps.items():
            with self.subTest(step=number):
                self.assertIn('conduct next', step, f'step {number} does not run `conduct next`')
        joined = ' '.join(steps.values())
        with self.subTest(action='wave'):
            self.assertTrue(self.near(joined, '`wave`', 'run', 'ticket', span=200), 'no `wave` action that runs the listed tickets')
        with self.subTest(action='ask_user'):
            self.assertTrue(self.near(steps[8], '`ask_user`', 'asks its', '`parallel_pick`', '`context_stop`', span=250),
                            'step 8 has no `ask_user` action that asks the named stop')
            self.assertTrue(self.near(steps[8], '`in_progress`', 'resumes', span=60), 'step 8 does not resume an `in_progress` ticket')
            self.assertIn('without `--context`', steps[8], 'step 8 does not rerun `conduct next` without `--context`')
        with self.subTest(rule='every wave goes through step 4'):
            self.assertIn('then step 4', steps[14], 'step 14 does not send the `conduct next` result to step 4')
        with self.subTest(action='finish'):
            self.assertTrue(self.near(joined, '`finish`', 'Finish', span=200), 'no `finish` action that goes to Finish')
        with self.subTest(action='fresh_session'):
            self.assertTrue(self.near(joined, '`fresh_session`', 'card', 'no question', span=250),
                            'no `fresh_session` action that shows the fresh-session card at once with no question')

    def test_conducts_text_no_longer_asks_the_parallel_or_sequential_question_or_the_200k_question(self):
        """AC-23 (D-6, D-7, D-35): both questions leave SKILL.md; the stops are `conduct next` actions now."""
        text = self.folded(self.CONDUCT)
        for gone in ('parallel or sequential', '200k', 'go on here or in a fresh session'):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, text)

    def test_conduct_writes_an_auto_line_for_each_automatic_choice_and_the_stop_report_lists_those_lines(self):
        """AC-23 (D-6): `log add` writes `auto: <stop> → <choice>`; one sentence ties the stop report to listing the `auto:` lines."""
        text = self.folded(self.CONDUCT)
        with self.subTest(rule='the auto line'):
            self.assertTrue(self.near(text, 'log add', 'auto: <stop> → <choice>', span=120), '`log add` does not write `auto: <stop> → <choice>`')
        with self.subTest(rule='the stop report lists them'):
            sentences = re.split(r'(?<=[.;]) ', text)
            self.assertTrue(any('auto:' in part and 'report' in part and 'list' in part for part in sentences),
                            'no sentence says the stop report lists the `auto:` lines')


class BytePlanTest(unittest.TestCase):
    """Autopilot-runner ticket 09 (AC-29, AC-30, AC-55, D-18, D-46, D-65 and their Amended lines): the caps script that
    `command byte_caps` runs, slice's byte plan and the implementer brief's byte-cap stop. The `command byte_caps` port is in
    test_ports.py. The class sits at the end of the file and imports locally, so no line above it moves (docs cite test_cli.py by line).
    Short phrases only, with backticks and line breaks folded away, so the wording around them stays free."""
    ROOT = PLUGIN.parent.parent
    SCRIPT = PLUGIN / 'tests' / 'byte_caps.py'
    SOURCE = Path(__file__).resolve()
    BRIEFS = PLUGIN / 'skills' / 'build' / 'BRIEFS.md'
    SLICE = PLUGIN / 'skills' / 'slice' / 'SKILL.md'
    CAP_DICTS = ('BUILD_DOCS', 'DOC_BUDGETS')   # the cap constants that are not named *_MAX_BYTES; their values are the caps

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
        """AC-55, D-65: integers for the cap and the size; the size is the file's bytes; a cap is the constant the tests use."""
        rows = self.script_rows()
        for path, cap, size in rows:
            with self.subTest(path=path):
                self.assertEqual(size, self.on_disk(path).stat().st_size)
                self.assertGreater(cap, 0)
        by_path = {self.on_disk(path).resolve(): cap for path, cap, _ in rows}
        self.assertEqual(len(by_path), len(rows), 'a file has more than one line')
        with self.subTest(file='build BRIEFS.md'):
            self.assertEqual(by_path.get(self.BRIEFS.resolve()), SkillFileTest.BUILD_DOCS['BRIEFS.md'])
        with self.subTest(file='conduct RUNNER.md'):
            self.assertEqual(by_path.get(BuildRunnerTest.RUNNER_DOC.resolve()), BuildRunnerTest.RUNNER_MAX_BYTES)

    def test_every_cap_constant_of_this_file_has_a_line_in_the_caps_script_output(self):
        """AC-55, D-65, and the Amended line of 2026-10-23: a cap constant added to any test class without a script line fails
        here. Each constant (a dict's values one by one) needs a line of its own cap, so a value several constants share needs
        that many lines; the script reads the constants, it keeps no copy."""
        caps = [cap for values in self.cap_constants().values() for cap in values]
        self.assertGreaterEqual(len(caps), 20, 'the cap constants of this file were not found')
        have = {}
        for _, cap, _ in self.script_rows():
            have[cap] = have.get(cap, 0) + 1
        for cap in sorted(set(caps)):
            with self.subTest(cap=cap):
                self.assertGreaterEqual(have.get(cap, 0), caps.count(cap), f'{caps.count(cap)} constant(s) of {cap} bytes, {have.get(cap, 0)} script line(s)')

    def test_the_caps_script_names_exactly_the_files_the_size_checks_of_this_file_read(self):
        """AC-55: the check above matches by cap value, so a dropped file whose cap another file shares would pass it; this one
        compares paths. The loop checks read the non-loop skills, the agents, BUILD_DOCS, DOC_BUDGETS and the plan mode docs;
        every other size check reads `self.<NAME>.stat().st_size`, found in the source and resolved on its own class."""
        import ast

        def self_attribute(size):
            """NAME of a `self.<NAME>.stat().st_size` node, else None."""
            stat = size.value if isinstance(size, ast.Attribute) and size.attr == 'st_size' else None
            owner = stat.func.value if isinstance(stat, ast.Call) and isinstance(stat.func, ast.Attribute) and stat.func.attr == 'stat' else None
            return owner.attr if isinstance(owner, ast.Attribute) and isinstance(owner.value, ast.Name) and owner.value.id == 'self' else None

        files = SkillFileTest()
        want = {path for path in files.skills() if path.parent.name not in constants.LOOP_SKILLS} | set(files.agents())
        want |= {files.BUILD_SKILL.parent / name for name in files.BUILD_DOCS}
        want |= {PlanningDocsTest.DOCS_DIR / name for name in PlanningDocsTest.DOC_BUDGETS}
        want |= {PlanReviewerTest.SPEC, PlanReviewerTest.TICKETS}
        for cls in (node for node in ast.parse(self.SOURCE.read_text(encoding='utf-8')).body if isinstance(node, ast.ClassDef)):
            for node in ast.walk(cls):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'assertLessEqual' and node.args:
                    name = self_attribute(node.args[0])
                    if name:
                        want.add(getattr(globals()[cls.name], name))
        have = {(self.ROOT / path).resolve() for path, _, _ in self.script_rows()}
        self.assertEqual(sorted(map(str, have)), sorted(str(path.resolve()) for path in want))

    def test_no_size_check_of_this_file_keeps_its_cap_as_an_inline_number(self):
        """AC-55 (the Amended line of 2026-10-23 lists the inline caps `6 * 1024 + 77` and `5248`): a cap the script cannot read from a
        constant is a cap it would miss, so each `assertLessEqual(<path>.stat().st_size, <cap>)` takes a named constant."""
        import ast
        inline = []
        for node in ast.walk(ast.parse(self.SOURCE.read_text(encoding='utf-8'))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'assertLessEqual' and len(node.args) >= 2
                    and any(isinstance(part, ast.Attribute) and part.attr == 'st_size' for part in ast.walk(node.args[0]))
                    and not isinstance(node.args[1], (ast.Name, ast.Attribute, ast.Subscript))):
                inline.append(node.lineno)
        self.assertEqual(inline, [], f'size checks with an inline cap, hoist each into a named constant: lines {inline}')

    def test_slice_runs_command_byte_caps_lists_each_tickets_expected_bytes_and_asks_one_approval_for_the_cap_raises_and_skips_the_list_without_it(self):
        """AC-29, D-18, D-46: a step of `Before it writes` (the planning steps, before the numbered list is shown) names the command,
        the list of expected bytes per capped file, the one approval for every raise, the byte-cap D-n it writes to decisions.md in
        the decision shape of formats.md (its Why and Source; a finish open item, 2026-10-24) and the skip when the command is not set."""
        text = ' '.join(self.SLICE.read_text(encoding='utf-8').replace('`', '').split())
        section = text.split('## Before it writes', 1)[1].split(' ## ', 1)[0]
        tokens = ('expected bytes', 'one approval', 'raise', 'skip', 'decisions.md', 'D-n', 'Why:', 'Source:')
        self.assertIn('byte_caps', section, 'Before it writes does not name the `byte_caps` command')
        self.assertTrue(any(all(token in section[found.start():found.start() + 600] for token in tokens) for found in re.finditer('byte_caps', section)),
                        f'no step names `byte_caps` with {tokens} within 600 characters')

    def test_the_implementer_brief_keeps_its_byte_cap_stop_for_a_file_whose_raise_approved_at_slice_is_not_enough(self):
        """AC-30, D-18: the never-cut line itself is pinned in SkillFileTest; one sentence of BRIEFS.md also says the stop stays
        when the raise approved at slice is not enough (the words `slice`, `raise`, `not enough` and `D-n`, matched in lower case)."""
        text = ' '.join(self.BRIEFS.read_text(encoding='utf-8').replace('`', '').split())
        sentences = re.split(r'(?<=[.:;])\s+', text)
        self.assertTrue(any(all(word in sentence.lower() for word in ('slice', 'raise', 'not enough', 'd-n')) for sentence in sentences),
                        'no sentence of BRIEFS.md says the byte-cap stop stays when a raise approved at slice is not enough')


class ParallelRunnersTest(unittest.TestCase):
    """Autopilot-runner ticket 06 (AC-12, AC-13, D-3, D-40, D-48, D-49 and their Amended lines): the parallel wave's runners in
    PARALLEL.md, build's `stop before Merge` entry, the fourth runner hand-back in agents/runner.md and RUNNER.md item 5. The
    class sits at the end of the file so no line above it moves (docs cite test_cli.py by line). Short phrases, matched in
    lower case with backticks and line breaks folded away, so the wording around them stays free."""
    PARALLEL = ConductSkillTest.PARALLEL
    BUILD = PLUGIN / 'skills' / 'build' / 'SKILL.md'
    RUNNER = BuildRunnerTest.RUNNER
    RUNNER_DOC = BuildRunnerTest.RUNNER_DOC
    STOP = 'stop before merge'
    NO_MERGE = r'\b(?:no merge|without merging|does not merge|not merge[d]?|never merges?|no merging)\b'

    def items(self, path, numbered=True):
        """The folded, lower-cased items of a doc: a numbered step (its wrapped lines joined) or, `numbered` false, a bullet line."""
        self.assertTrue(path.is_file(), f'{path.relative_to(PLUGIN).as_posix()} is missing')
        start = r'\d+\. ' if numbered else r'(?:- |\d+\. )'
        found, buf = [], []
        for line in path.read_text(encoding='utf-8').replace('`', '').splitlines():
            if re.match(start, line) and buf:
                found.append(' '.join(' '.join(buf).split()).lower())
                buf = []
            if line.strip():
                buf.append(line.strip())
        found.append(' '.join(' '.join(buf).split()).lower())
        return found

    def item_with(self, items, *patterns):
        """The first item that matches every pattern, else None."""
        return next((item for item in items if all(re.search(pattern, item) for pattern in patterns)), None)

    def test_the_parallel_doc_gives_each_par_ticket_one_runner_in_its_own_worktree_told_stop_before_merge(self):
        """AC-12, D-3, D-40: one step names the `anomaly:runner`, `par`, one per ticket, the worktree and "stop before Merge"."""
        self.assertIsNotNone(self.item_with(self.items(self.PARALLEL), r'anomaly:runner', r'\bpar\b', r'\bone\b', r'worktree|<wt>', self.STOP),
                             'no step gives each par ticket one anomaly:runner in its worktree, told "stop before Merge"')

    def test_the_parallel_doc_no_longer_says_read_after_the_pick_no_second_question_or_that_it_replaces_the_build_call_in_step_9(self):
        """Amended 2026-10-23 (tickets 05 and 06): `conduct next` picks the mode in code and step 9 dispatches the runner."""
        text = ' '.join(self.PARALLEL.read_text(encoding='utf-8').replace('`', '').split())
        for old in ('Read after the user picks parallel', 'no second question', 'replaces the anomaly:build call'):
            with self.subTest(old=old):
                self.assertNotIn(old, text)

    def test_the_checklist_step_takes_its_par_and_seq_reasons_from_conduct_next(self):
        """AC-12 Amended 2026-10-23, D-48: step 1 names `conduct next` as the source of each ticket's `par` or `seq` reason."""
        step = next((item for item in self.items(self.PARALLEL) if item.startswith('1. ')), '')
        for token in ('conduct next', 'reason it gives', 'par', 'seq'):
            with self.subTest(token=token):
                self.assertIn(token, step)
        demotions = [sentence for sentence in rule_sentences(step)
                     if all(re.search(pattern, sentence, re.I) for pattern in (r'\b(move|put|demote|send)s?\b', r'\bpar\b', r'\bseq\b'))]
        self.assertEqual([], demotions, 'step 1 holds a rule that moves a par ticket to seq: `conduct next` already made the pick')

    def test_conduct_merges_the_waiting_branches_one_at_a_time_in_frontier_order_each_after_check_pre_merge_through_builds_merge_step(self):
        """AC-13, D-3, D-49: one step holds the order, the one-at-a-time rule, `check pre-merge` and build's Merge step; the old
        "enter at Shared close" call is gone, since each runner already ran review and verify."""
        items = self.items(self.PARALLEL)
        self.assertIsNotNone(self.item_with(items, r'frontier order', r'one (?:branch )?at a time', r'check pre-merge', r'anomaly:build', r'\bmerge\b'),
                             'no step merges the waiting branches one at a time in frontier order, each after check pre-merge, through build')
        self.assertNotIn('enter at shared close', ' '.join(items))

    def test_a_merge_conflict_goes_back_to_that_tickets_runner_by_agent_id(self):
        """AC-13, D-3, D-40: a step says a conflict is sent to the ticket's runner by SendMessage to its agent ID."""
        self.assertIsNotNone(self.item_with(self.items(self.PARALLEL), r'conflict', r'sendmessage', r'agent id', r'runner'),
                             'no step sends a merge conflict back to the ticket runner by agent ID')

    def test_build_has_a_stop_before_merge_entry_that_runs_start_to_verify_and_the_ci_check_then_hands_back_the_branch_tip_without_merging(self):
        """AC-12, D-49: one paragraph of build's SKILL.md, inside or beside the Shared close, says all of it."""
        text = self.BUILD.read_text(encoding='utf-8').replace('`', '')
        close = text.split('## Shared close', 1)[1].split('## Commits', 1)[0]
        paragraphs = [' '.join(block.split()) for block in re.split(r'\n\s*\n', close)]
        entry = next((block for block in paragraphs if self.STOP in block.lower()), '')
        self.assertTrue(entry, 'build has no "stop before Merge" entry beside the Shared close')
        for pattern in (r'\bStart\b', r'\bverify\b', r'CI check', r'\btip\b', r'(?i)\bhands? (?:it )?back\b', '(?i)' + self.NO_MERGE):
            with self.subTest(pattern=pattern):
                self.assertRegex(entry, pattern)

    def test_the_runner_passes_stop_before_merge_to_build_and_hands_back_the_branch_tip_with_no_merge_as_its_fourth_hand_back(self):
        """AC-12, Amended 2026-10-23 (ticket 04 review): agents/runner.md. The old "one of the three hand-backs" wording goes."""
        lines = self.items(self.RUNNER, numbered=False)
        self.assertNotIn('three hand-backs', ' '.join(lines))
        self.assertRegex(' '.join(lines), r'\b(?:four|fourth)\b')
        self.assertIsNotNone(self.item_with(lines, self.STOP, r'skill tool', r'\bpass\w* [^.;]{0,30}\bto build\b'), 'runner.md does not pass "stop before Merge" to build')
        self.assertIsNotNone(self.item_with(lines, self.STOP, r'\btip\b', self.NO_MERGE), 'runner.md has no hand-back of the branch tip with no merge')

    def test_the_conduct_runner_doc_does_not_stop_the_wave_on_the_stop_before_merge_hand_back(self):
        """AC-12, Amended 2026-10-23 (ticket 04 review): RUNNER.md item 5 still stops the wave on a run with no close summary,
        `stop:` or `waiting:`, and now names the "stop before Merge" hand-back as one it does not stop on."""
        step = next((item for item in self.items(self.RUNNER_DOC) if item.startswith('5. ')), '')
        self.assertIn('stops the wave', step)
        self.assertIn(self.STOP, step, 'RUNNER.md item 5 does not name the "stop before Merge" hand-back')

    def test_the_branch_tip_hand_back_carries_the_close_summary_lines_without_the_merge_sha_and_conduct_passes_them_to_builds_close(self):
        """Amended 2026-10-23 (ticket 06 review, user): the runner's tip hand-back holds every `ticket result` count, the
        `Open:` items, the `auto:` lines, the stops, the observe candidates and the pending decision Amended lines, with no
        merge sha; PARALLEL.md's merge step passes the counts and lines to build's Close, so `ticket result` and the tally get
        real counts, and keeps the decision Amended lines for conduct's next stop (build's Close has no step for them, D-36)."""
        tip = self.item_with(self.items(self.RUNNER, numbered=False), self.STOP, r'\btip\b', self.NO_MERGE) or ''
        for token in ('without the merge sha', 'suites', 'type-checks', 'reviewer passes', 'highs', 'fix rounds', 'open:',
                      'auto:', 'stops you met', 'observe candidates', 'decision amended lines', "counts and lines to build's close",
                      'keeps the decision lines for its next stop'):
            with self.subTest(token=token):
                self.assertIn(token, tip)
        self.assertIsNotNone(self.item_with(self.items(self.PARALLEL), r'enter at merge', r'counts and lines for its close', r'decision amended lines wait for conduct\'s next stop'),
                             'PARALLEL.md does not pass the hand-back counts and lines to build\'s Close')

    def test_builds_start_runs_worklog_start_in_step_1_before_ticket_set_status_in_step_5(self):
        """Dogfood finding 1, moved here from ConductSkillTest when PARALLEL.md lost its red step (ticket 06 review): the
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
    is `auto`; conduct asks the held `decision` lines in one yes at its next real stop, before the fresh-session card at
    `fresh_session`. The runner's hand-back of those lines is BuildRunnerTest's. The class sits at the end of the file so no line
    above it moves. Short phrases, lower case, backticks and line breaks folded away, so the wording around them stays free."""
    FEATURE = AmendedLinesDocsTest.FEATURE
    BRIEFS = AmendedLinesDocsTest.BRIEFS
    CONDUCT = ConductSkillTest.SKILL
    AMENDED = PLUGIN / 'skills' / 'review' / 'AMENDED.md'
    AMENDED_MAX_BYTES = 1536   # review's Amended-line rules, read by the main window only at the review's end (ticket 07 review, 2026-10-23)

    def amended_text(self):
        """Review's AMENDED.md, whitespace folded, backticks kept; fails while it is missing. AmendedLinesDocsTest calls it too."""
        self.assertTrue(AmendedFactLinesTest.AMENDED.is_file(), 'skills/review/AMENDED.md is missing')
        return ' '.join(AmendedFactLinesTest.AMENDED.read_text(encoding='utf-8').split())

    def amended_paragraph(self):
        """Review's AMENDED.md, folded and lower-cased, backticks removed (ticket 07's review moved the rules there from BRIEFS.md)."""
        return self.amended_text().replace('`', '').lower()

    def test_amended_md_fits_its_cap_and_the_main_window_section_of_briefs_md_points_to_it(self):
        """Ticket 07's review (2026-10-23): BRIEFS.md keeps a pointer; the rules load only at the review's end."""
        self.amended_text()
        self.assertLessEqual(self.AMENDED.stat().st_size, self.AMENDED_MAX_BYTES)
        self.assertIn('AMENDED.md', AmendedLinesDocsTest.main_window_text(self))

    def test_a_fact_line_names_the_file_line_that_shows_it_and_one_with_no_cite_is_a_decision_line(self):
        """Ticket 07's review (2026-10-23), in the reviewer's item 11 and in AMENDED.md."""
        item = next(line for line in self.FEATURE.read_text(encoding='utf-8').splitlines() if line.startswith('11. '))
        self.assertRegex(' '.join(item.replace('`', '').split()).lower(), r'\bfact\b.{0,200}file:line that shows it')
        self.assertRegex(self.amended_paragraph(), r'\bfact line\b.{0,60}file:line.{0,120}\bno cite\b.{0,40}\bdecision\b')

    def test_the_auto_line_goes_to_a_runners_auto_lines_or_else_to_log_add_and_the_one_list_holds_only_unwritten_lines(self):
        """Ticket 07's review (2026-10-23)."""
        text = self.amended_paragraph()
        self.assertRegex(text, r'auto: amend_facts → <ticket>.{0,120}\brunner\b.{0,60}auto: lines.{0,80}\blog add\b')
        self.assertRegex(text, r'\bone list\b.{0,40}\bnot yet written\b')

    def test_under_conduct_the_branch_covers_a_runner_and_conducts_own_window(self):
        """Ticket 07's review (2026-10-23): the caller picks the branch; an inline build under conduct also hands back."""
        text = self.amended_paragraph()
        self.assertRegex(text, r'\bunder conduct\b.{0,40}\brunner\b.{0,40}conduct.s own window')

    def go_on_text(self):
        """Conduct's `## Go on or stop` section (steps 14 and 15), folded and lower-cased, backticks removed."""
        text = self.CONDUCT.read_text(encoding='utf-8')
        section = text.split('\n## Go on or stop', 1)[1].split('\n## ', 1)[0]
        return ' '.join(section.replace('`', '').split()).lower()

    def test_the_feature_agents_proposed_amended_step_labels_each_line_fact_or_decision(self):
        """AC-24, D-17: item 11 names both labels; `fact` is a cite moved or a claim now false with what is true now."""
        item = next(line for line in self.FEATURE.read_text(encoding='utf-8').splitlines() if line.startswith('11. '))
        item = ' '.join(item.replace('`', '').split()).lower()
        self.assertRegex(item, r'\bfact\b', 'item 11 has no `fact` label')
        self.assertRegex(item, r'\bdecision\b', 'item 11 has no `decision` label')
        self.assertRegex(item, r'\bfact\b.{0,80}\bcite\b.{0,40}moved', 'item 11 does not say a moved cite is a `fact` line')
        self.assertRegex(item, r'\bnow false\b.{0,60}\btrue now\b', 'item 11 does not say a claim now false, with what is true now, is a `fact` line')

    def test_with_amend_facts_at_auto_the_main_window_checks_each_fact_line_against_the_code_it_cites_and_writes_it_with_no_question(self):
        """AC-25, D-17: the check reads the code the line cites; a confirmed line is written, and `auto: amend_facts → <ticket>` is logged."""
        text = self.amended_paragraph()
        self.assertRegex(text, r'amend_facts.{0,40}\bauto\b', 'the paragraph does not tie `amend_facts` at `auto` to the fact lines')
        self.assertRegex(text, r'\bchecks? each fact line\b.{0,80}\bcode\b.{0,40}\bcites?\b', 'the main window does not check each `fact` line against the code it cites')
        self.assertRegex(text, r'\bfact\b.{0,200}\bno question\b', 'a confirmed `fact` line is not written with no question')
        self.assertIn('auto: amend_facts → <ticket>', text)
        self.assertIn('log add <work-unit folder>', text, 'the `log add` call does not take the work-unit folder (fix round 2, 2026-10-23)')
        self.assertIn('''anomaly.py" log add <work-unit folder> --stage review '<text>\'''', SkillFileTest.REVIEW_SKILL.read_text(encoding='utf-8'),
                      "review SKILL.md's CLI block has no `log add` call (AMENDED.md points to it; extra docs keep no placeholder)")

    def test_a_fact_line_the_check_does_not_confirm_becomes_a_decision_line(self):
        """AC-25."""
        text = self.amended_paragraph()
        self.assertRegex(text, r'(?:does not confirm|not confirmed|unconfirmed).{0,60}\bdecision\b',
                         'a `fact` line the check does not confirm does not become a `decision` line')

    def test_with_amend_facts_at_ask_every_line_is_a_decision_line(self):
        """AC-25, D-17, and ticket 07's review (2026-10-23): so a runner never asks."""
        text = self.amended_paragraph()
        self.assertRegex(text, r'amend_facts.{0,40}\bask\b.{0,60}\bevery line\b.{0,40}\bdecision\b',
                         '`amend_facts` at `ask` does not make every line a `decision` line')

    def test_a_review_the_user_started_keeps_its_one_yes_at_the_end_and_under_conduct_the_decision_lines_are_handed_back_not_asked(self):
        """AC-26 (the BRIEFS half), D-36: the end-of-review yes is for a review the user started; with conduct the lines go
        back to conduct, whose next stop asks them (runner.md and conduct's steps 14 and 15 are tested below and in BuildRunnerTest)."""
        text = self.amended_paragraph()
        self.assertRegex(text, r'review the user started.{0,160}\bone yes\b.{0,80}\bend of the review\b|'
                               r'\bone yes\b.{0,80}\bend of the review\b.{0,160}review the user started',
                         'the paragraph does not keep the one yes at the end of a review the user started')
        self.assertRegex(text, r'\bconduct\b.{0,200}\bdecision\b.{0,160}\bhand', 'the paragraph does not say that under conduct the `decision` lines are handed back')

    def test_conducts_go_on_or_stop_asks_the_held_decision_lines_in_one_yes_at_the_next_real_stop_from_both_sources(self):
        """AC-26, D-36 and the 2026-10-23 Amended line: the close summary and the Branch tip hand-back are the two sources."""
        text = self.go_on_text()
        self.assertRegex(text, r'\bdecision\b.{0,300}\bone yes\b.{0,200}\bnext real stop\b|\bnext real stop\b.{0,300}\bdecision\b.{0,200}\bone yes\b',
                         'Go on or stop does not ask the held `decision` lines in one yes at the next real stop')
        self.assertRegex(text, r'\bdecision\b.{0,400}\bclose summary\b.{0,120}\bbranch tip\b|\bdecision\b.{0,400}\bbranch tip\b.{0,120}\bclose summary\b',
                         'Go on or stop does not name both sources of the held `decision` lines: the close summary and the Branch tip')
        self.assertRegex(text, r'\bbranch tip\b.{0,40}\binline\b', 'Go on or stop does not name an inline build as a source')
        self.assertRegex(text, r'\bone yes\b.{0,120}\bticket amend\b', 'Go on or stop does not write the held lines with `ticket amend` after the yes')
        self.assertIn('a no writes none', text)
        self.assertRegex(text, r'\bnext wave\b.{0,100}\breal stop\b', "a held line for a next-wave ticket does not make that wave's start a real stop")

    def test_at_fresh_session_conduct_asks_the_held_decision_lines_in_one_yes_before_the_card_and_with_none_held_shows_the_card_at_once(self):
        """AC-26, D-36 and the 2026-10-23 Amended line (user): step 15."""
        text = self.go_on_text()
        step = text[text.index('15. '):]
        self.assertRegex(step, r'\bfresh_session\b.{0,300}\bdecision\b.{0,200}\bone yes\b.{0,120}\bbefore\b.{0,60}\bcard\b',
                         'step 15 does not ask the held `decision` lines in one yes before the fresh-session card')
        self.assertRegex(step, r'\bnone held\b.{0,120}\bcard\b.{0,60}\bat once\b.{0,60}\bno question\b|\bno\b.{0,20}\bheld\b.{0,120}\bcard\b.{0,60}\bat once\b',
                         'step 15 does not show the card at once, with no question, when no decision line is held')


class BuildStopsTest(unittest.TestCase):
    """Autopilot-runner ticket 08 (AC-27, AC-28, D-11, D-12, D-47, D-66 and their Amended lines): build's own stops in SKILL.md,
    the `high_cap` stop in Review, the background `command verify` beside the `ui_check` port in Verify, and the `last_ticket`
    answer from `frontier` in Close step 6. The class sits at the end of the file so no line above it moves (docs cite
    test_cli.py by line). Key words, matched in lower case with backticks and line breaks folded away, so the wording stays free."""
    BUILD = PLUGIN / 'skills' / 'build' / 'SKILL.md'

    def section(self, start, end):
        """The folded, lower-cased text of build's SKILL.md from the `start` marker to the `end` marker, backticks removed."""
        self.assertTrue(self.BUILD.is_file(), self.BUILD.relative_to(PLUGIN).as_posix())
        text = self.BUILD.read_text(encoding='utf-8')
        self.assertIn(start, text)
        self.assertIn(end, text)
        return ' '.join(text[text.index(start):text.index(end)].replace('`', '').split()).lower()

    def test_review_stops_at_high_cap_after_two_fix_rounds_with_a_blocker_or_high_open_and_at_auto_runs_one_more_round_once_then_asks(self):
        """AC-27, D-11, D-47: the stop sits in Review (before Verify); the ask offers one more round or a simpler design; at `auto`
        the one extra round runs once, `log add` writes `auto: high_cap → …`, then the user is asked."""
        review = self.section('**Review**', '**Verify**')
        for token in ('high_cap', 'blocker or high', 'one more round', 'simpler design', 'log add'):
            with self.subTest(token=token):
                self.assertIn(token, review)
        self.assertRegex(review, r'\b(?:2|two) fix rounds\b', 'Review does not name the stop after 2 fix rounds')
        self.assertRegex(review, r'\bonce\b', 'Review does not say the extra round at `auto` runs once')
        self.assertRegex(review, r'auto: high_cap →.{0,200}\bask', 'Review does not write the `auto: high_cap →` line before it asks')

    def test_verify_for_a_behaviour_ticket_with_ui_acs_starts_command_verify_in_the_background_beside_ui_check_and_writes_ticket_verified_only_when_both_pass(self):
        """AC-28, D-12: look ACs keep the wave check (ROUTES.md has the rule; Verify names the exception)."""
        verify = self.section('**Verify**', '**CI check**')
        for token in ('background', 'behaviour', 'command verify', 'ui_check', 'ticket verified'):
            with self.subTest(token=token):
                self.assertIn(token, verify)
        self.assertRegex(verify, r'\bui acs?\b', 'Verify does not name a ticket with UI ACs')
        self.assertRegex(verify, r'background.{0,200}\bui_check\b|\bui_check\b.{0,200}\bbackground\b',
                         'Verify does not put the background `command verify` beside the `ui_check` port')
        self.assertRegex(verify, r'\b(?:meanwhile|while|same time|parallel|concurrent\w*)\b', 'Verify does not say the two run together')
        self.assertRegex(verify, r'ticket verified.{0,100}\bboth\b|\bboth\b.{0,100}ticket verified',
                         'Verify does not write `ticket verified` only when both pass')
        self.assertRegex(verify, r'\blook\b.{0,80}\bwave\b|\bwave\b.{0,80}\blook\b', 'Verify does not say `look` ACs keep the wave check')
        sentences = rule_sentences(self.BUILD.read_text(encoding='utf-8').split('**Verify**', 1)[1].split('**CI check**', 1)[0].replace('`', ''))
        with self.subTest(rule='verify-in-background AC-1: the full verify starts with run_in_background and waits for its notice before ticket verified'):
            assert_one_sentence(self, sentences, [r'command verify', r'run_in_background', r'(?i)\bwaits?\b[^.;]*\bnotice\b', r'before ticket verified'],
                                'Verify: no one sentence starts `command verify` with `run_in_background` and waits for its notice before `ticket verified`')
        with self.subTest(rule='verify-in-background AC-1: the ticket tip does not move while the verify runs'):
            assert_one_sentence(self, sentences, [r'(?i)\btip\b', r'(?i)\b(?:does not|never|not) move\b|\bunchanged\b', r'(?i)\bwhile\b'],
                                'Verify: no one sentence says the ticket tip does not move while the verify runs')

    def test_close_step_six_answers_last_ticket_of_the_session_from_frontier_when_last_ticket_is_auto_and_writes_the_auto_line(self):
        """Ticket 08's Tests line (Close step 6), D-66, D-6: yes when `frontier` lists no startable ticket after this close,
        else no; `log add` writes `auto: last_ticket → <yes|no>`."""
        build = self.BUILD.read_text(encoding='utf-8')
        self.assertIn('**Close**', build)
        close = build.split('**Close**', 1)[1].split('\n## ', 1)[0]
        items = [' '.join(item.replace('`', '').split()).lower() for item in re.split(r'\n(?=\d+\. )', close)[1:]]
        item = next((item for item in items if 'last ticket of the session' in item), '')
        self.assertTrue(item, 'no Close item asks "last ticket of the session?"')
        for token in ('frontier', 'startable', 'log add'):
            with self.subTest(token=token):
                self.assertIn(token, item)
        self.assertRegex(item, r'\blast_ticket (?:at |is )?auto\b', 'step 6 does not name the `last_ticket` stop at `auto`')
        self.assertRegex(item, r'auto: last_ticket → <?yes\|no', 'step 6 does not write the `auto: last_ticket →` line with both answers')
        self.assertRegex(item, r'\bexit 1\b', 'step 6 does not count `frontier` exit 1 (only blocked tickets) as none startable')
        self.assertRegex(item, r'\bfrontier\b.{0,120}\bstartable\b|\bstartable\b.{0,120}\bfrontier\b',
                         'step 6 does not answer from the startable tickets `frontier` lists')

    def test_the_light_path_asks_at_high_cap_and_last_ticket(self):
        """Ticket 08 review round 1 (Medium): the light path has no work-unit folder for `frontier` or `log add`, so both stops ask."""
        light = self.section('## Light path', '## Red first')
        self.assertRegex(light, r'\bhigh_cap\b.{0,30}\blast_ticket\b.{0,20}\bask\b', 'the Light path does not make `high_cap` and `last_ticket` ask')

    def test_the_runner_starts_what_it_needs_in_the_foreground_in_one_message_and_never_ends_a_turn_with_only_text_while_work_runs(self):
        """Live probe 2026-10-24, D-57 Amended line: only a turn end waits for background work, and a text-only turn end forced a partial
        hand-back, so the runner runs every agent or command it needs in the foreground, in one message, and keeps the waiting: hand-back."""
        runner = PLUGIN / 'agents' / 'runner.md'
        self.assertTrue(runner.is_file(), 'agents/runner.md is missing')
        text = ' '.join(runner.read_text(encoding='utf-8').replace('`', '').split()).lower()
        self.assertRegex(text, r'\bforeground\b.{0,300}\bone message\b', 'runner.md does not start the agents and commands it needs in the foreground, in one message')
        self.assertRegex(text, r'\bnever end a turn with only text while work runs\b', 'runner.md does not forbid a text-only turn end while work runs')
        self.assertRegex(text, r'waiting: <agent ids?> <why>.{0,200}end your run', 'runner.md lost the waiting: hand-back after a SendMessage follow-up')
        with self.subTest(rule='waiting: names every agent with a follow-up out'):
            self.assertRegex(text, r'waiting:.{0,200}\bevery agent\b[^.]{0,60}\bfollow-up', 'runner.md: waiting: does not name every agent with a follow-up out')
        with self.subTest(rule='waiting: is handed back again when the runner wakes with follow-ups still out'):
            self.assertRegex(text, r'waiting:.{0,200}\bwake with follow-ups still out\b', 'runner.md: waiting: does not cover waking with follow-ups still out')
        with self.subTest(rule='the reply may reach the runner relayed by its caller'):
            self.assertRegex(text, r'waiting:.{0,400}\brelay', 'runner.md: waiting: does not say the reply may come relayed by the caller')
        sentences = rule_sentences(runner.read_text(encoding='utf-8').replace('`', ''))
        with self.subTest(rule='verify-in-background AC-2: a started full verify is handed back as waiting: <command id> verify and ends the run'):
            assert_one_sentence(self, sentences, [re.escape('waiting: <command id> verify'), r'(?i)\bright after\b', r'(?i)\bend(?:s)? (?:your|its) run\b'],
                                'runner.md: no one sentence hands back `waiting: <command id> verify` right after the start and ends the run')
        with self.subTest(rule='verify-in-background AC-1: with ui_check the runner starts both in one message and hands back waiting only if the verify has not exited'):
            assert_one_sentence(self, sentences, [r'ui_check', r'(?i)\bone message\b', r'(?i)\bafter ui_check ends\b', r'(?i)\bhas not exited\b'],
                                'runner.md: no one sentence says that with ui_check the runner starts both in one message and hands back waiting after ui_check ends, only if the verify has not exited')
        with self.subTest(rule='verify-in-background AC-2: the foreground rule names build\'s full verify as its one exception'):
            assert_one_sentence(self, sentences, [r'(?i)\bforeground\b', r'(?i)\bseveral in one message\b', r'(?i)\bfull verify\b', r'(?i)\bone exception\b'],
                                'runner.md: the foreground rule does not name build\'s full verify as its one exception')


class AutoObserveTest(unittest.TestCase):
    """Autopilot-runner ticket 10 (AC-31 to AC-36, D-8 and its Amended line, D-21): observe's auto mode in Capture, conduct's
    Finish step 20, ship's step 9 offer and build's Close. The class sits at the end of the file so no line above it moves.
    Key words, matched in lower case with backticks and line breaks folded away, so the wording stays free."""

    def fold(self, text):
        return ' '.join(text.replace('`', '').split()).lower()

    def skill(self, name):
        path = PLUGIN / 'skills' / name / 'SKILL.md'
        self.assertTrue(path.is_file(), path.relative_to(PLUGIN).as_posix())
        return path.read_text(encoding='utf-8')

    def auto_mode(self):
        """The folded, lower-cased text of observe's Capture from the first `auto mode` to the end of Capture."""
        text = self.skill('observe')
        self.assertIn('## Capture', text)
        self.assertIn('## Note', text)
        capture = self.fold(text[text.index('## Capture'):text.index('## Note')])
        self.assertIn('auto mode', capture, 'observe SKILL.md Capture has no auto mode')
        return capture[capture.index('auto mode'):]

    def test_conduct_finish_runs_observe_capture_in_auto_mode_after_ship_from_the_runners_candidates_and_its_own_window(self):
        """AC-31, D-8 Amended line, D-21: step 20 replaces the stop where ship offers `/anomaly:observe`."""
        text = self.skill('conduct')
        self.assertIn('\n20. ', text)
        step = self.fold(text[text.index('\n20. '):])
        self.assertRegex(step, r'\bobserve\b.{0,200}\bauto\b|\bauto\b.{0,200}\bobserve\b', 'step 20 does not run observe in auto mode')
        self.assertRegex(step, r'\bafter\b.{0,40}\bship\b|\bship\b.{0,40}\bthen\b', 'step 20 does not run observe after ship')
        self.assertRegex(step, r'\bcandidates?\b', 'step 20 does not work from the runners\' observe candidates')

    def test_ship_step_nine_drops_the_observe_offer_only_when_conduct_called_it_and_observe_offer_is_auto(self):
        """AC-31, D-6, D-8, review round 1 decision: under `conduct` at `auto` conduct runs auto mode; a ship the user calls directly keeps the offer."""
        text = self.skill('ship')
        self.assertIn('\n9. ', text)
        step = self.fold(text[text.index('\n9. '):].split('\n\n', 1)[0])
        self.assertIn('observe_offer', step, 'step 9 does not name the `observe_offer` stop')
        self.assertRegex(step, r'\bconduct\b.{0,80}\bobserve_offer\b.{0,40}\bauto\b|\bobserve_offer\b.{0,40}\bauto\b.{0,80}\bconduct\b', 'step 9 does not tie dropping the offer to `conduct` and `observe_offer` at `auto`')
        self.assertRegex(step, r'\b(?:not|unless|except)\b.{0,40}\bconduct\b', 'step 9 does not keep the offer when `conduct` did not call ship')

    def test_auto_mode_records_signature_matches_and_new_candidates_backed_by_a_user_action_or_a_recorded_count_with_no_question(self):
        """AC-32, D-8, D-21: a runner's candidate counts as evidence when it rests on a recorded count."""
        auto = self.auto_mode()
        self.assertRegex(auto, r'\bno question\b|\bwithout (?:a |any )?question\b|\bnever ask\b|\bdo not ask\b', 'auto mode does not record with no question')
        self.assertRegex(auto, r'\bsignature\b.{0,200}\brecord\w*\b|\brecord\w*\b.{0,200}\bsignature\b', 'auto mode does not record every candidate that matches an existing signature')
        self.assertRegex(auto, r'\buser action\b', 'auto mode does not name a user action as evidence for a new candidate')
        self.assertRegex(auto, r'\brecorded count\b', 'auto mode does not name a recorded count as evidence for a new candidate')
        self.assertRegex(auto, r'\brunners?\b.{0,200}\bcandidates?\b|\bcandidates?\b.{0,200}\brunners?\b', 'auto mode does not take the runners\' candidates')

    def test_auto_mode_drops_impression_only_new_candidates_and_lists_the_dropped_ones_in_its_report(self):
        """AC-33, D-8: the existing step 6 only lowers such a candidate to impact 1 or drops it."""
        auto = self.auto_mode()
        self.assertRegex(auto, r'\bimpression\b.{0,200}\bdrop\w*\b|\bdrop\w*\b.{0,200}\bimpression\b', 'auto mode does not drop a candidate that rests on the agent\'s impression')
        self.assertRegex(auto, r'\b(?:list\w*|name\w*|show\w*)\b.{0,120}\bdropped\b.{0,120}\breport\b|\breport\b.{0,120}\b(?:list\w*|name\w*|show\w*)\b.{0,120}\bdropped\b',
                         'auto mode does not list the dropped candidates in its report')

    def test_auto_mode_writes_the_lens_stats_and_asks_one_question_only_for_memory_rows(self):
        """AC-34, D-8: no table and no anomaly question in auto mode; the one question is about memory."""
        auto = self.auto_mode()
        self.assertRegex(auto, r'\blens\b', 'auto mode does not write the lens stats')
        self.assertRegex(auto, r'\bone question\b.{0,120}\bmemory\b|\bmemory\b.{0,120}\bone question\b', 'auto mode does not ask one question only for memory rows')
        self.assertRegex(auto, r'\bonly\b.{0,60}\bmemory\b|\bmemory\b.{0,60}\bonly\b', 'auto mode does not limit its question to memory rows')

    def test_build_close_runs_auto_mode_after_a_last_ticket_close_only_when_the_user_called_build_directly(self):
        """AC-35, D-8 Amended line: under conduct only conduct runs auto-observe, so a runner's build never does."""
        text = self.skill('build')
        self.assertIn('**Close**', text)
        close = self.fold(text.split('**Close**', 1)[1].split('\n## ', 1)[0])
        self.assertIn('auto mode', close, 'build Close does not run observe\'s auto mode')
        self.assertRegex(close, r'\bauto mode\b.{0,300}\bdirectly\b|\bdirectly\b.{0,300}\bauto mode\b', 'build Close does not run auto mode only when the user called build directly')
        self.assertRegex(close, r'\bauto mode\b.{0,300}\b(?:conduct|runner)\b|\b(?:conduct|runner)\b.{0,300}\bauto mode\b', 'build Close does not leave auto mode to conduct under a runner')
        self.assertRegex(close, r'\bonly\b.{0,80}\bdirectly\b|\bdirectly\b.{0,80}\bonly\b', 'build Close does not say `only` for the direct call')

    def test_a_text_observe_apply_refuses_is_reported_and_its_item_dropped_never_reworded_in_auto_mode(self):
        """AC-36, D-8: no user to ask in auto mode; the existing rule to reword a refused text must not apply there."""
        auto = self.auto_mode()
        self.assertRegex(auto, r'\brefus\w*\b.{0,200}\breport\w*\b|\breport\w*\b.{0,200}\brefus\w*\b', 'auto mode does not report a text `observe apply` refuses')
        self.assertRegex(auto, r'\brefus\w*\b.{0,200}\bdrop\w*\b|\bdrop\w*\b.{0,200}\brefus\w*\b', 'auto mode does not drop the item whose text was refused')
        self.assertRegex(auto, r'\b(?:never|not|no)\b.{0,40}\breword\w*\b', 'auto mode does not forbid rewording a refused text')

    def test_auto_mode_runs_only_when_observe_offer_is_auto_and_does_nothing_at_ask(self):
        """D-6, D-35, review round 1: observe owns the `observe_offer` gate for both callers."""
        auto = self.auto_mode()
        self.assertRegex(auto, r'\bobserve_offer\b.{0,80}\bsays auto\b', 'auto mode does not run only at `observe_offer` `auto`')
        self.assertRegex(auto, r'\bat ask\b.{0,20}\b(?:does nothing|does not run)\b', 'auto mode does not do nothing at `ask`')


class FinishFixesTest(unittest.TestCase):
    """Autopilot-runner finish fixes (2026-10-23): the skill and agent text the cumulative review and the tickets' `Open:` items
    asked for. The class sits at the end of the file so no cited line above it moves. Key words, matched in lower case with
    backticks and line breaks folded away, so the wording stays free."""

    def fold(self, path):
        self.assertTrue(path.is_file(), path.relative_to(PLUGIN).as_posix())
        return ' '.join(path.read_text(encoding='utf-8').replace('`', '').split()).lower()

    def test_the_test_writer_brief_keeps_its_byte_cap_stop_when_the_raise_in_the_slice_byte_cap_d_n_is_not_enough(self):
        """Ticket 09's Restates line, docs pass: TEST-WRITER.md says what BRIEFS.md says (BytePlanTest pins BRIEFS.md)."""
        sentences = re.split(r'(?<=[.:;])\s+', self.fold(PLUGIN / 'skills' / 'build' / 'TEST-WRITER.md'))
        self.assertTrue(any(all(word in sentence for word in ('slice', 'raise', 'not enough', 'd-n')) for sentence in sentences),
                        'no sentence of TEST-WRITER.md says the byte-cap stop stays when the raise in the slice D-n is not enough')

    def test_the_runner_runs_build_for_conduct_so_builds_not_conduct_checks_hold_inside_a_runner(self):
        """Cumulative review (Low): build's Close step 6 runs observe's auto mode only when the user called build directly,
        "not `conduct`"; inside a runner, build's caller must read as `conduct`."""
        runner = (PLUGIN / 'agents' / 'runner.md').read_text(encoding='utf-8').replace('`', '').lower().splitlines()
        line = next((part for part in runner if part.startswith('- ') and 'anomaly:build' in part and 'skill tool' in part), '')
        self.assertTrue(line, 'runner.md has no bullet that runs anomaly:build through the Skill tool')
        self.assertRegex(line, r'\bfor conduct\b|\bcaller is conduct\b|\bon conduct.s behalf\b',
                         'runner.md does not say it runs build for `conduct`')

    def test_at_amend_facts_auto_only_a_fact_line_that_states_just_the_moved_cite_or_the_corrected_claim_is_written_unasked(self):
        """D-17 Amended 2026-10-23 (cumulative security review): the line names its ticket in the `auto:` line; any other
        line is asked as a `decision` line."""
        text = self.fold(AmendedFactLinesTest.AMENDED)
        self.assertRegex(text, r'\bjust the moved cite\b.{0,40}\bcorrected claim\b.{0,80}\bno question\b',
                         'AMENDED.md writes a fact line unasked without limiting it to the moved cite or the corrected claim')
        self.assertIn('auto: amend_facts → <ticket>', text)
        self.assertRegex(text, r'\bany other line\b.{0,80}\bdecision\b', 'AMENDED.md does not make any other line a `decision` line')

    def observe_auto(self):
        """Observe's Capture from `**Auto mode.**` to `## Note`, folded and lower-cased, backticks removed."""
        text = (PLUGIN / 'skills' / 'observe' / 'SKILL.md').read_text(encoding='utf-8')
        return ' '.join(text[text.index('**Auto mode.**'):text.index('## Note')].replace('`', '').split()).lower()

    def test_observe_auto_mode_for_a_work_unit_logs_the_observe_offer_auto_line_with_the_cli_block_form(self):
        """Cumulative review (Medium): each automatic stop writes its `auto:` line (D-6); `observe_offer` had none."""
        text = (PLUGIN / 'skills' / 'observe' / 'SKILL.md').read_text(encoding='utf-8')
        self.assertIn('''anomaly.py" log add <unit folder> --stage observe '<event>\'''', text, "observe's CLI block has no `log add` form")
        self.assertRegex(self.observe_auto(), r'\bwork unit\b.{0,120}\blog add\b.{0,80}auto: observe_offer → auto mode',
                         'auto mode does not log `auto: observe_offer → auto mode` for a work unit')

    def test_under_conduct_observe_auto_mode_takes_the_candidate_lines_of_the_units_log_md(self):
        """D-21 Amended 2026-10-23: conduct writes each runner candidate to log.md, so a fresh session before the finish
        keeps them; the hand-backs are no longer the source."""
        auto = self.observe_auto()
        self.assertRegex(auto, r'\bunder conduct\b.{0,120}\bcandidate: lines\b.{0,60}\blog\.md\b',
                         'auto mode does not take the `candidate:` lines of the unit\'s log.md under conduct')
        self.assertNotIn('close summaries and branch tip hand-backs', auto)

    def test_observe_auto_mode_reports_each_written_text_as_well_as_each_dropped_one(self):
        """Cumulative review (Low): the report named only what it dropped."""
        auto = self.observe_auto()
        self.assertRegex(auto, r'\bwritten:.{0,40}\beach\b.{0,40}\btext\b', 'the auto-mode report has no `written:` line of each written text')
        self.assertIn('dropped:', auto)

    CONDUCT = ConductSkillTest.SKILL

    def test_conduct_step_14_sends_fresh_session_to_step_15_finish_to_finish_and_any_other_action_to_step_4(self):
        """Ticket 05 Open (Medium): step 14 sent every action through steps 4 to 7, so a context stop or a finished unit ran a
        claim check first."""
        step = AmendedFactLinesTest.go_on_text(self).split('15. ', 1)[0]
        self.assertRegex(step, r'conduct next\b.{0,40}\bfresh_session\b.{0,20}\bstep 15\b.{0,40}\bfinish\b.{0,20}\bfinish\b.{0,40}\b(?:else|then)\b.{0,20}\bstep 4\b',
                         'step 14 does not route fresh_session to step 15, finish to Finish and the rest to step 4')

    def test_conduct_names_the_next_real_stop_and_carries_held_decision_lines_into_the_kickoff_open_decisions(self):
        """Ticket 07 Open: "next real stop" is the next stop that asks the user; a held `decision` Amended line reaches a
        fresh session through KICKOFF.md; the `ticket amend --after` form takes a D-n too."""
        self.assertRegex(AmendedFactLinesTest.go_on_text(self), r'\bnext real stop\b.{0,10}\b(?:one|the next)\b.{0,15}\bask(?:s|ing) the user\b',
                         'step 14 does not say the next real stop is the next one that asks the user')
        kickoff = next((line for line in self.fold(ConductSkillTest.KICKOFF).split('- ') if line.startswith('open decisions:')), '')
        self.assertRegex(kickoff, r'\bheld\b.{0,20}\bdecision amended lines\b', "KICKOFF.md's open decisions do not carry the held `decision` Amended lines")
        self.assertIn("ticket amend <file> --after <AC-n/D-n> '<text>'", self.CONDUCT.read_text(encoding='utf-8'))   # a `|` reads as a pipe in a CLI block (test_pipeline_files.py OPERATORS, CHAINED)

    def test_under_conduct_at_auto_ship_gives_no_clear_line_and_conduct_offers_clear_after_observe(self):
        """Ticket 10 Open: ship's `/clear` came before conduct's auto mode asked its memory question."""
        ship = (PLUGIN / 'skills' / 'ship' / 'SKILL.md').read_text(encoding='utf-8')
        step = ' '.join(ship[ship.index('\n9. '):].split('\n\n', 1)[0].replace('`', '').split()).lower()
        self.assertRegex(step, r'/clear\b.{0,20}\bnot if conduct\b.{0,80}\bobserve_offer\b.{0,20}\bauto\b',
                         'ship step 9 still gives the `/clear` line when conduct called it at `auto`')
        conduct = self.CONDUCT.read_text(encoding='utf-8')
        finish = ' '.join(conduct[conduct.index('\n20. '):].replace('`', '').split()).lower()
        self.assertRegex(finish, r'\bobserve auto mode\b.{0,80}/clear\b', 'conduct step 20 does not offer `/clear` after observe')

    def test_conduct_logs_each_runner_observe_candidate_as_a_candidate_line_on_a_close_summary_or_branch_tip(self):
        """D-21 Amended 2026-10-23: the candidates reach observe's auto mode through log.md, not through the hand-backs alone."""
        runner = self.fold(BuildRunnerTest.RUNNER_DOC)
        self.assertRegex(runner, r'\bclose summary\b.{0,20}\bbranch tip\b.{0,40}\blog add\b.{0,40}\bobserve candidate\b.{0,20}\bcandidate: <line>',
                         'RUNNER.md does not log each observe candidate as `candidate: <line>`')


class ApprovedRulesInBriefsTest(unittest.TestCase):
    """Autopilot-followups ticket 02 (AC-1 to AC-4, D-3, D-4): the two build briefs and the runner's `waiting:` hand-back. Each
    rule is checked by key words inside one sentence of `rule_sentences`, backticks removed, so the wording stays free. The
    class sits at the end of the file so no cited line above it moves."""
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

    def test_the_runner_sends_each_agent_one_follow_up_per_round_with_every_fix_known_never_one_per_line(self):
        """AC-4, D-4: in the runner's `waiting:` hand-back text, each agent gets at most one follow-up per round that carries
        every fix known at that point, never one follow-up per line."""
        runner = BuildRunnerTest.RUNNER
        self.assertTrue(runner.is_file(), 'agents/runner.md is missing')
        bullet = next((line for line in runner.read_text(encoding='utf-8').replace('`', '').splitlines() if line.startswith('- **waiting:')), '')
        self.assertTrue(bullet, 'runner.md has no waiting: hand-back bullet')
        self.assert_sentence(rule_sentences(bullet), (r'\b(?:each|every) agent\b', r'\bone follow-up\b', r'\bround\b', r'\bevery fix\b', r'\bper line\b'),
                             'no sentence of the runner\'s waiting: bullet says each agent gets one follow-up per round with every fix known, never one per line')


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


class DecideSkillTest(unittest.TestCase):
    """Decide ticket 02 (AC-1 to AC-8, AC-10 to AC-14; AC-9 and the lens text are ticket 01's). One rule_sentences check per
    step rule, backticks removed, key words only. The all-skills checks (folder set, CLI-call parse, 250-character
    description, 8 KB) cover the folder through ALLOWED_TOOLS_SKILLS; the file-missing message below is the one a missing
    SKILL.md fails with here."""
    SKILL = PLUGIN / 'skills' / 'decide' / 'SKILL.md'
    RESEARCH = PLUGIN / 'skills' / 'research' / 'SKILL.md'

    def text(self):
        self.assertTrue(self.SKILL.is_file(), 'skills/decide/SKILL.md is missing')
        return self.SKILL.read_text(encoding='utf-8')

    def one_sentence(self, patterns, message):
        assert_one_sentence(self, rule_sentences(frontmatter.split(self.text())[1].replace('`', '')), patterns, message, re.IGNORECASE)

    def test_the_skill_is_limited_to_the_cli_and_runs_worklog_start_and_add_with_stage_decide(self):
        """AC-13, D-5 (the folder set, the CLI-call parse and the all-skills 8 KB check run over the folder once it exists)."""
        text = self.text()
        fields = frontmatter.split(text)[0]
        self.assertEqual(fields.get('name'), 'decide')
        self.assertEqual(fields.get('allowed-tools'), constants.CLI_PATTERN)
        self.assertRegex(text, r'worklog start <unit> decide\b')
        self.assertRegex(text, r'worklog add\b[^\n]*--stage decide\b')

    def test_the_description_says_it_is_suggested_for_open_options_starts_on_a_yes_and_names_what_research_does(self):
        """AC-1, D-6, D-13: names `research` and what research does that decide does not (the 250-character cap is the all-skills check)."""
        description = frontmatter.split(self.text())[0].get('description', '')
        self.assertTrue(description, 'decide has no description')
        for pattern in (r'\bsuggest', r'\bopen options\b', r'\byes\b', r'\bresearch\b', r'\bvendor|\bmatrix|\bproofs?\b'):
            with self.subTest(pattern=pattern):
                self.assertRegex(description, re.compile(pattern, re.IGNORECASE))

    def test_the_research_description_names_what_decide_does(self):
        """AC-1, D-6: research is reworded to name decide (its 250-character cap is the all-skills check)."""
        description = frontmatter.split(self.RESEARCH.read_text(encoding='utf-8'))[0].get('description', '')
        self.assertRegex(description, r'\bdecide\b', 'the research description does not name decide')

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
        """AC-5, D-18: the brief gives each topic its file number before the dispatch."""
        self.one_sentence((r'decide/NN-brief\.md', r'\bread', r'\byou own topic\b', r'\bwrites? only\b', r'decide/NN-<slug>\.md'),
                          'no sentence of decide SKILL.md has each survey agent read decide/NN-brief.md and write only its decide/NN-<slug>.md')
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
        """AC-12, D-9. The command is split at `. ` by rule_sentences, so its two halves are checked as two sentences."""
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
        self.assert_lines(self.BUILD, 'build close', ['--feature', '--session', '--branch'])
        for command in ('ticket set-status', 'seams prune', 'seams add', 'ticket red', 'check pre-merge'):
            self.assertTrue(self.cli_lines(self.BUILD, command), f'build lost its `{command}` CLI line')
        for command in ('worklog start', 'ticket gate', 'ticket verified', 'ticket result', 'lens tally add', 'worklog add'):
            self.assertEqual(self.cli_lines(self.BUILD, command), [], f'build still has a `{command}` CLI line the bundles replace')

    def test_the_build_steps_name_each_bundle_and_the_single_call_that_follows_build_start(self):
        """AC-8, D-40, by key tokens in one sentence each: Start calls `build start`, Verify `build verify`, Close `build close`; a
        sentence keeps `ticket set-status` with `in-progress` as its own call (it also ends Start, so not inside `build start`)."""
        sentences = self.prose(self.BUILD)
        assert_one_sentence(self, sentences, [r'\bbuild start\b'], 'no sentence of build SKILL.md calls `build start`')
        assert_one_sentence(self, sentences, [r'\bbuild verify\b'], 'no sentence of build SKILL.md calls `build verify`')
        assert_one_sentence(self, sentences, [r'\bbuild close\b'], 'no sentence of build SKILL.md calls `build close`')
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
        for command in ('build start', 'build verify', 'build close', 'ticket set-status', 'ticket red', 'check pre-merge'):
            self.assert_lines(self.BUILD, command, ['<unit folder>/NN'])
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

    def test_a_fix_round_of_only_medium_low_or_nit_goes_to_a_fresh_fix_agent_on_the_implement_role_and_effort(self):
        """AC-16: one sentence names the Medium, Low and Nit round, a fresh anomaly:fix agent, the implement role and effort,
        and BRIEFS.md's fix-round line."""
        assert_one_sentence(self, self.review_sentences(),
                            [r'\bMedium\b', r'\bLow\b', r'\bNit\b', r'(?i)\bonly\b', r'(?i)\bfresh\b', r'anomaly:fix',
                             r'\bimplement role\b|\brole\b[^.;]{0,20}\bimplement\b', r'(?i)\beffort\b', r'BRIEFS\.md', r'(?i)\bfix-round line\b'],
                            'no Review sentence sends a Medium, Low or Nit only fix round to a fresh anomaly:fix on the implement role and effort with BRIEFS.md\'s fix-round line')

    def test_a_fix_round_with_a_blocker_or_high_open_stays_with_the_same_warm_implementer(self):
        """AC-16: one sentence names Blocker and High and keeps the round with the same warm implementer."""
        assert_one_sentence(self, self.review_sentences(),
                            [r'\bBlocker\b', r'\bHigh\b', r'(?i)\bsame\b', r'(?i)\bwarm\b', r'(?i)\bimplementer\b'],
                            'no Review sentence keeps a Blocker or High fix round with the same warm implementer')

    def test_the_briefs_fix_round_line_gives_the_findings_and_the_ticket_range(self):
        """AC-17: one BRIEFS.md sentence gives a fix round the findings to fix and the `<integration>...<ticket tip>` diff."""
        text = (PLUGIN / 'skills' / 'build' / 'BRIEFS.md').read_text(encoding='utf-8').replace('`', '')
        assert_one_sentence(self, rule_sentences(text), [r'(?i)\bfix round\b', r'(?i)\bfindings\b', re.escape('<integration>...<ticket tip>')],
                            'no BRIEFS.md sentence gives a fix round its findings and the <integration>...<ticket tip> diff')


class BundleStoppedAfterAWriteTest(unittest.TestCase):
    """Time-levers-ab D-36 Amended 2026-10-26 (cumulative review): a `build close` or `review close` that stopped after a step
    that writes is not run again; the skill stops and asks. Key words in one rule sentence, through `rule_sentences`."""
    BUILD = PLUGIN / 'skills' / 'build' / 'SKILL.md'

    def test_build_close_step_stops_and_asks_and_never_runs_a_stopped_bundle_again(self):
        text = self.BUILD.read_text(encoding='utf-8').replace('`', '')
        self.assertIn('\n**Close**', text, 'build SKILL.md has no Close step')
        close = text.split('\n**Close**', 1)[1].split('\n## ', 1)[0]
        assert_one_sentence(self, rule_sentences(close), [r'\bbuild close that stopped\b', r'(?i)\bwrites?\b', r'(?i)\bstop and ask\b',
                                                          r'(?i)\bnever (?:re-?run|run again)\b'],
                            'no Close sentence of build SKILL.md stops and asks, never running again a build close stopped after a step that writes')

    def test_review_close_step_stops_and_asks_and_never_runs_a_stopped_bundle_again(self):
        text = (PLUGIN / 'skills' / 'review' / 'SKILL.md').read_text(encoding='utf-8').replace('`', '')
        self.assertIn('\n## Steps', text, 'review SKILL.md has no Steps section')
        steps = text.split('\n## Steps', 1)[1].split('\n## ', 1)[0]
        assert_one_sentence(self, rule_sentences(steps), [r'\breview close that stopped\b', r'(?i)\bwrites?\b', r'(?i)\bstop and ask\b',
                                                          r'(?i)\bnever (?:re-?run|run again)\b'],
                            'no Steps sentence of review SKILL.md stops and asks, never running again a review close stopped after a step that writes')


if __name__ == '__main__':
    unittest.main()
