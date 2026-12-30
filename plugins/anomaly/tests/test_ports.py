"""`ports`: the resolved adapter of every port, the repo-layer commands and the model roles (ADR-0007),
run in-process against a temporary home and a temporary git repository."""
import json
import re
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path

from anomaly_loop import constants, ports, ports_cli, profile, repolayer
from tests.fixtures import GitFixture, SharedRepoMixin, run_cli, write_text

LINE = re.compile(r'(\S+) (\S+) = (.*?) ?\[([^\[\]]*)\]')
PORT_NAMES = {'implementer', 'test_writer', 'conventions', 'reviewers', 'gather', 'tracker', 'issue_source',
              'ci', 'mr', 'commit', 'branch', 'ui_check', 'feedback', 'key_line', 'adr_folder',
              'reference_source'}
COMMANDS = ('verify', 'e2e', 'install', 'codegen', 'hook_path', 'byte_caps', 'wide_tests')   # byte_caps: autopilot-runner ticket 09, AC-29
IMPLEMENTER_DEFAULT = 'anomaly:implement agent with the build brief'   # the core default of the implementer port
TEST_WRITER_DEFAULT = 'anomaly:test-writer agent with the test-writer brief, never the implementer'   # of the test_writer port
LENSES = 'anomaly:code, anomaly:feature, anomaly:security'
MODEL_ROLES = ('explore', 'implement', 'implement_wide', 'digest', 'survey', 'review', 'review_code',
               'review_feature', 'review_security', 'review_combined', 'deep_analysis', 'browse', 'orchestrate', 'stress', 'label')
REVIEW_LENSES = ('review_code', 'review_feature', 'review_security')
COMBINED = 'review_combined'   # cost-levers ticket 01: the combined-mode review role, falls back to `review_code`
EFFORT_LEVELS = ('low', 'medium', 'high', 'xhigh', 'max')
OVERRIDING_ENV = ('CLAUDE_CODE_SUBAGENT_MODEL_FORCE', 'CLAUDE_CODE_EFFORT_LEVEL')
ORCHESTRATE = 'orchestrate'   # the build runner's model role; where `ports` prints it is the implementation's choice
SPAWN_DEPTH_ENV = 'CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH'
USER_STOPS = (('context_stop', 'auto'), ('last_ticket', 'auto'),
              ('observe_offer', 'auto'), ('amend_facts', 'auto'), ('high_cap', 'ask'),
              ('outward_confirm', 'ask'), ('finish_cap', 'ask'), ('open_items', 'ask'))   # (name, core default)
USER_STOP_LINE = 'user_stop {name} = {value} [{source}]'   # the printed line of one user stop
BUDGET_LINE = 'budget mr_lines = {value} [{source}]'   # the printed line of the MR size budget
PARALLEL_LINE = 'budget parallel_tickets = {value} [{source}]'   # the printed line of the ticket limit
EVAL_LINE = 'budget eval_month_usd = {value} [{source}]'   # the printed line of the eval cap
TEMPLATE = Path(__file__).resolve().parent.parent / 'templates' / 'profile.md'


def parse(out):
    """{(section, name): (value, source)} of every output line; a line of another shape fails."""
    found = {}
    for line in out.splitlines():
        match = LINE.fullmatch(line)
        if match is None:
            raise AssertionError(f'line not in the ports shape: {line!r}')
        found[match[1], match[2]] = (match[3], match[4])
    return found


class PortsCase(SharedRepoMixin, unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.repo = self.shared_build(lambda folder: GitFixture(folder / 'demo'))

    def write_profile(self, *lines):
        write_text(self.home / 'profile.md', '\n'.join(['---', *lines, '---', '']))

    def write_override(self, name, *lines):
        write_text(self.home / 'repos' / f'{name}.md', '\n'.join(['---', *lines, '---', '']))

    def ports(self, folder=None):
        code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(folder or self.repo.root))
        self.assertEqual(code, 0, err)
        self.assertNotIn('Traceback', out + err)
        return parse(out)

    def section(self, result, name):
        return {key[1]: value for key, value in result.items() if key[0] == name}


class PortTableTest(PortsCase):
    shared_repo = True

    def test_empty_profile_puts_every_port_on_its_core_default(self):
        found = self.section(self.ports(), 'port')
        self.assertEqual(set(found), PORT_NAMES)
        self.assertEqual({source for _, source in found.values()}, {'core default'})
        self.assertEqual(found['reviewers'][0], LENSES)
        self.assertEqual(found['ci'][0], 'no CI gate')
        self.assertEqual(found['commit'][0], 'type(scope): summary')
        self.assertEqual(found['branch'][0], 'feat/<slug>')
        self.assertIn('built-in browser preview', found['feedback'][0])   # workflow-routes ticket 07, AC-5
        self.assertEqual(found['reference_source'], ('the user names or saves the files', 'core default'))

    def test_implementer_test_writer_and_ui_check_core_defaults_name_their_dispatch(self):
        """AC-10: the two plugin agents are the core defaults; an adapter in the profile or the override file still
        replaces each (`test_a_profile_adapter_replaces_the_core_default_in_a_replace_port`,
        `test_a_per_stack_value_without_a_stack_is_the_adapter_for_every_stack`,
        `test_each_adapter_key_of_the_override_file_sets_its_port_line`)."""
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['implementer'], (IMPLEMENTER_DEFAULT, 'core default'))
        self.assertEqual(found['test_writer'], (TEST_WRITER_DEFAULT, 'core default'))
        self.assertEqual(found['ui_check'][0], "built-in browser walkthrough of the ticket's UI ACs")

    def test_the_tracker_and_issue_source_core_defaults_name_the_anomaly_folder(self):
        """AC-87: the CLI's root is `.anomaly`, not `.scratch`."""
        found = self.section(self.ports(), 'port')
        for name in ('tracker', 'issue_source'):
            with self.subTest(port=name):
                self.assertIn('.anomaly', found[name][0])
                self.assertNotIn('.scratch', found[name][0])

    def test_output_holds_ports_repo_commands_and_model_roles_and_nothing_from_a_profile(self):
        code, out, _ = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(code, 0)
        result = parse(out)
        self.assertEqual({key[0] for key in result} - {'user_stop', 'budget'}, {'port', 'repo', 'command', 'model', 'host'})
        self.assertNotIn('profile', out)
        self.assertNotIn('repo unknown', out)   # AC-19: no override file

    def test_a_profile_adapter_replaces_the_core_default_in_a_replace_port(self):
        self.write_profile('implementers:', '  stack-a: agent-one', 'mr_tool: some-mr-skill', 'ci: some-ci-tool',
                           'verify_ui: some-checker', 'test_writers:', '  stack-a: writer-one')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['implementer.stack-a'], ('agent-one', 'profile'))
        self.assertEqual(found['implementer'][1], 'core default')
        self.assertEqual(found['test_writer.stack-a'], ('writer-one', 'profile'))
        self.assertEqual(found['mr'], ('some-mr-skill', 'profile'))
        self.assertEqual(found['ci'], ('some-ci-tool', 'profile'))
        self.assertEqual(found['ui_check'], ('some-checker', 'profile'))

    def test_a_profile_value_replaces_the_reference_source_core_default(self):
        self.write_profile('reference_source: claude-design')
        self.assertEqual(self.section(self.ports(), 'port')['reference_source'], ('claude-design', 'profile'))

    def test_an_environment_reviewer_is_added_beside_the_three_lenses(self):
        self.write_profile('reviewers: environment-reviewer, environment-security-reviewer')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['reviewers'], (f'{LENSES}, environment-reviewer, environment-security-reviewer',
                                              'core default + profile'))

    def test_a_reviewer_list_in_brackets_or_on_several_lines(self):
        self.write_profile('reviewers: [environment-a, environment-b]', 'gather:', '  - skill-a', '  - skill-b, <skill>')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['reviewers'], (f'{LENSES}, environment-a, environment-b', 'core default + profile'))
        self.assertEqual(found['gather'], ("read the repo's code and docs, skill-a, skill-b", 'core default + profile'))

    def refused(self, file_name, *tokens):
        code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(code, 2, out)
        self.assertEqual(out, '')
        self.assertTrue(err.startswith('anomaly: '), err)
        for token in ('reviewers', file_name, *tokens):
            self.assertIn(token, err)

    def test_a_code_lens_line_gets_its_own_port_line_and_leaves_the_base_line(self):
        """AC-1 (ticket 01 of lens-adapters)."""
        self.write_profile('reviewers:', '  code: org-code')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['reviewers'], ('anomaly:feature, anomaly:security', 'core default'))
        self.assertEqual(found['reviewers.code'], ('org-code', 'profile'))
        self.assertNotIn('reviewers.security', found)

    def test_a_security_lens_line_drops_the_security_reviewer_from_the_base_line(self):
        """AC-2."""
        self.write_profile('reviewers:', '  security: org-sec')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['reviewers'], ('anomaly:code, anomaly:feature', 'core default'))
        self.assertEqual(found['reviewers.security'], ('org-sec', 'profile'))

    def test_an_entry_with_no_lens_name_stays_on_the_base_line_after_the_remaining_core_reviewers(self):
        """AC-3."""
        self.write_profile('reviewers:', '  code: org-code', '  security: org-sec', '  team-x')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['reviewers'], ('anomaly:feature, team-x', 'core default + profile'))
        self.assertEqual(found['reviewers.code'], ('org-code', 'profile'))
        self.assertEqual(found['reviewers.security'], ('org-sec', 'profile'))

    def test_a_reviewers_value_without_a_lens_line_prints_no_lens_port_line(self):
        """AC-4, the part the two tests above it do not prove: no `port reviewers.<lens>` line."""
        for lines in (('reviewers: team-a, team-b',), ('reviewers: [team-a, team-b]',),
                      ('reviewers:', '  team-a', '  team-b')):
            with self.subTest(lines=lines):
                self.write_profile(*lines)
                found = self.section(self.ports(), 'port')
                self.assertEqual(found['reviewers'], (f'{LENSES}, team-a, team-b', 'core default + profile'))
                self.assertFalse([name for name in found if name.startswith('reviewers.')])

    def test_an_override_reviewers_value_replaces_the_profiles_lens_lines_and_none_gives_the_core_three(self):
        """AC-5."""
        self.write_profile('reviewers:', '  code: profile-code')
        self.write_override('demo', 'reviewers:', '  security: override-sec', '  team-y')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['reviewers'], ('anomaly:code, anomaly:feature, team-y', 'core default + override'))
        self.assertEqual(found['reviewers.security'], ('override-sec', 'override'))
        self.assertNotIn('reviewers.code', found)
        self.write_override('demo', 'reviewers: none')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['reviewers'][0], LENSES)
        self.assertFalse([name for name in found if name.startswith('reviewers.')])

    def test_a_feature_lens_line_is_refused_naming_the_lenses_that_can_be_named(self):
        """AC-6."""
        self.write_profile('reviewers:', '  feature: org-feature')
        self.refused('profile', 'feature', 'code', 'security')

    def test_a_lens_named_twice_is_refused_naming_it(self):
        """AC-7, D-15: found before `frontmatter.nested` keeps only the last value."""
        self.write_profile('reviewers:', '  code: org-a', '  code: org-b')
        self.refused('profile', 'code')

    def test_a_name_that_is_not_a_lens_is_refused_naming_it_and_the_lenses_that_can_be_named(self):
        """AC-8."""
        self.write_profile('reviewers:', '  qa: org-qa')
        self.refused('profile', 'qa', 'code', 'security')

    def test_a_bulleted_lens_line_or_a_lens_line_with_two_agents_is_refused_naming_the_line(self):
        """AC-20, D-16."""
        for line in ('- code: org-code', 'code: a, b'):
            with self.subTest(line=line):
                self.write_profile('reviewers:', f'  {line}')
                self.refused('profile', line)

    def test_a_lens_line_inside_a_one_line_list_is_refused_naming_the_key(self):
        """Amended after D-16: a lens line stands on its own line."""
        for line, item in (('reviewers: team-a, code: org-code', 'code: org-code'),
                           ('reviewers: [code: org-code]', 'code: org-code'),
                           ('reviewers: team-a, feature: org-f', 'feature: org-f')):
            with self.subTest(line=line):
                self.write_profile(line)
                self.refused('profile', 'own line', item)

    def test_a_wrong_lens_line_in_the_override_file_is_refused_naming_that_file(self):
        """AC-6 to AC-8 read the override file too (D-13: its value is read the same way)."""
        self.write_override('demo', 'reviewers:', '  qa: org-qa')
        self.refused('demo.md', 'qa')

    def test_an_environment_conventions_source_is_listed_after_the_repos_own_docs(self):
        self.write_profile('conventions:', '  stack-a: docs/environment-conventions.md')
        found = self.section(self.ports(), 'port')
        base = found['conventions'][0]
        self.assertEqual(found['conventions'][1], 'core default')
        self.assertEqual(found['conventions.stack-a'], (f'{base}, docs/environment-conventions.md', 'core default + profile'))

    def test_a_per_stack_value_without_a_stack_is_the_adapter_for_every_stack(self):
        self.write_profile('implementers: some-agent', 'conventions: docs/environment.md', 'test_writers:',
                           '  pack:writer-tool', '  stack-a: writer-one', '  stack-b:')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['implementer'], ('some-agent', 'profile'))
        self.assertEqual(found['conventions'], ("the repo's own docs, only the sections the diff touches, docs/environment.md",
                                                'core default + profile'))
        self.assertEqual(found['test_writer'], ('pack:writer-tool', 'profile'))
        self.assertEqual(found['test_writer.stack-a'], ('writer-one', 'profile'))
        self.assertNotIn('test_writer.stack-b', found)
        resolution = ports.resolve(self.home, self.repo.root)
        self.assertEqual(ports.port(resolution, 'implementer', 'stack-x').value, 'some-agent')

    def test_an_id_with_a_colon_is_a_base_adapter_and_a_repeated_stack_keeps_its_last_value(self):
        self.write_profile('implementers: web:my-agent', '  mobile: m-agent', '  mobile: m-agent-two')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['implementer'], ('web:my-agent', 'profile'))
        self.assertEqual(found['implementer.mobile'], ('m-agent-two', 'profile'))

    def test_two_lines_without_a_stack_in_a_replace_port_are_refused_by_ports(self):
        self.write_profile('implementers:', '  agent-a', '  agent-b')
        code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(code, 2)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertIn('implementers', err)
        self.assertEqual(out, '')
        resolution = ports.resolve(self.home, self.repo.root)
        self.assertEqual(ports.port(resolution, 'implementer').value, 'agent-a')
        self.assertEqual(len(resolution.problems), 1)

    def test_two_lines_without_a_stack_in_an_extend_port_are_both_listed(self):
        self.write_profile('conventions:', '  docs/a.md', '  docs/b.md')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['conventions'], ("the repo's own docs, only the sections the diff touches, docs/a.md, "
                                                'docs/b.md', 'core default + profile'))

    def test_absent_blank_or_placeholder_values_stay_on_the_core_default(self):
        self.write_profile('ci:', 'mr_tool: <skill or command>', 'implementers:', '  stack-a: <agent id>',
                           'reviewers: <agent id>', 'conventions:', '  stack-a: <path>', 'verify_ui: <skill or tool>',
                           'models:', '  explore: <model>')
        result = self.ports()
        found = self.section(result, 'port')
        self.assertEqual(set(found), PORT_NAMES)
        self.assertEqual({source for _, source in found.values()}, {'core default'})
        self.assertEqual(self.section(result, 'model')['explore'], ('sonnet', 'core default'))

    def test_the_shipped_template_copied_unchanged_adds_only_its_real_values(self):
        shutil.copy(TEMPLATE, self.home / 'profile.md')
        result = self.ports()
        found = self.section(result, 'port')
        self.assertEqual({name for name, (_, source) in found.items() if source != 'core default'},
                         {'tracker', 'commit', 'branch'})
        self.assertEqual({source for _, source in self.section(result, 'model').values()}, {'core default'})


class ProfileKeysTest(unittest.TestCase):
    def test_every_port_key_is_a_known_profile_key_and_the_new_ones_are_optional_and_in_the_template(self):
        keys = {key for _, _, key, _ in constants.PORTS} | {constants.MODELS_KEY}
        new = keys - set(profile.PROFILE_KEYS)
        self.assertEqual(new, {'test_writers', 'conventions', 'reviewers', 'gather', 'ci', 'models',
                               'feedback', 'key_line', 'adr_folder', 'reference_source'})
        self.assertLessEqual(new, set(profile.OPTIONAL_KEYS))
        template = profile.parse_profile(TEMPLATE.read_text(encoding='utf-8'))
        self.assertLessEqual(new, set(template))
        commented = {constants.USER_STOPS_KEY, constants.MR_LINES_KEY, constants.PARALLEL_TICKETS_KEY,
                     'eval_month_usd'}   # not port keys; commented there
        self.assertLessEqual(commented, set(profile.OPTIONAL_KEYS))
        self.assertRegex(TEMPLATE.read_text(encoding='utf-8'), r'(?m)^# eval_month_usd:')
        for key in commented:
            self.assertIn(key, TEMPLATE.read_text(encoding='utf-8'))   # commented or not
        template_roles = re.findall(r'^  (\w+): <model>$', TEMPLATE.read_text(encoding='utf-8'), re.M)
        self.assertEqual(template_roles, list(MODEL_ROLES))   # one template line per role


class ModelRolesTest(PortsCase):
    shared_repo = True

    def resolved_models(self):
        return ports.resolve(self.home, self.repo.root).models

    def test_no_models_key_gives_the_core_defaults(self):
        found = self.section(self.ports(), 'model')
        self.assertEqual(list(found), list(MODEL_ROLES))
        self.assertEqual({role: found[role] for role in MODEL_ROLES if role not in (*REVIEW_LENSES, COMBINED)}, {
            'explore': ('sonnet', 'core default'),
            'implement': ('sonnet medium', 'core default'),   # cost-levers D-9, the implement effort experiment
            'implement_wide': ('sonnet', 'core default'),   # cost-levers ticket 07, AC-24
            'digest': ('sonnet', 'core default'),
            'survey': ('sonnet', 'core default'),
            'review': ('opus', 'core default'),
            'deep_analysis': ('opus', 'core default'),
            'browse': ('sonnet', 'core default'),
            'orchestrate': ('opus', 'core default'),
            'stress': ('opus', 'core default'),   # AC-14: the printed line `model stress = opus [core default]`
            'label': ('sonnet', 'core default')})
        self.assertEqual({role: found[role][0] for role in (*REVIEW_LENSES, COMBINED)},
                         {role: 'opus' for role in (*REVIEW_LENSES, COMBINED)})   # the combined role keeps today's model

    def test_the_models_key_maps_each_role_it_names(self):
        self.write_profile('models:', '  explore: model-x', '  review: model-y', '  deep_analysis: model-z')
        found = self.section(self.ports(), 'model')
        self.assertEqual(found['explore'], ('model-x', 'profile'))
        self.assertEqual(found['review'], ('model-y', 'profile'))
        self.assertEqual(found['deep_analysis'], ('model-z', 'profile'))
        self.assertEqual(found['browse'], ('sonnet', 'core default'))

    def test_each_lens_role_falls_back_to_the_review_value(self):
        self.write_profile('models:', '  review: model-y')
        models = self.resolved_models()
        for role in REVIEW_LENSES:
            with self.subTest(role=role):
                self.assertEqual(models[role].value, 'model-y')

    def test_a_profile_lens_role_overrides_the_review_fallback_for_that_lens_only(self):
        self.write_profile('models:', '  review: model-y', '  review_code: model-w')
        models = self.resolved_models()
        self.assertEqual(models['review_code'], repolayer.Setting('model-w', ports.PROFILE))
        self.assertEqual(models['review_feature'].value, 'model-y')
        self.assertEqual(models['review_security'].value, 'model-y')
        self.assertEqual(models['review'].value, 'model-y')

    def test_the_combined_review_role_falls_back_to_review_code_and_that_to_review(self):
        """Cost-levers ticket 01, AC-1: the chain is `review_combined`, `review_code`, `review`."""
        self.write_profile('models:', '  review: model-y')
        found = self.section(self.ports(), 'model')
        self.assertEqual(found[COMBINED], ('model-y', found['review_code'][1]))
        self.write_profile('models:', '  review: model-y', '  review_code: model-w')
        found = self.section(self.ports(), 'model')
        self.assertEqual(found[COMBINED], ('model-w', found['review_code'][1]))

    def test_a_combined_review_value_in_the_profile_or_the_override_leaves_review_code_unchanged(self):
        """Cost-levers ticket 01, AC-2."""
        self.write_profile('models:', '  review: model-y', f'  {COMBINED}: model-c high')
        found = self.section(self.ports(), 'model')
        self.assertEqual(found[COMBINED], ('model-c high', 'profile'))
        self.assertEqual(found['review_code'][0], 'model-y')
        self.write_override('demo', 'models:', f'  {COMBINED}: model-o')
        found = self.section(self.ports(), 'model')
        self.assertEqual(found[COMBINED], ('model-o', 'override'))
        self.assertEqual(found['review_code'][0], 'model-y')

    def test_an_invalid_combined_review_value_is_refused_with_the_message_of_any_other_role(self):
        """Cost-levers ticket 01, AC-3."""
        errors = {}
        for role in ('implement', COMBINED):
            self.write_profile('models:', f'  {role}: sonnet turbo')
            code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
            self.assertEqual((code, out), (2, ''), role)
            errors[role] = err.replace(role, '<role>')
        self.assertEqual(errors[COMBINED], errors['implement'])

    def test_a_role_value_is_a_model_or_a_model_and_an_effort_level(self):
        for effort in EFFORT_LEVELS:
            with self.subTest(effort=effort):
                self.write_profile('models:', f'  review_code: opus {effort}')
                resolution = ports.resolve(self.home, self.repo.root)
                self.assertEqual(resolution.problems, ())
                setting = resolution.models['review_code']
                self.assertEqual(setting.source, ports.PROFILE)
                self.assertEqual(setting.value, f'opus {effort}')

    def test_any_other_role_value_shape_is_a_problem_line_and_ports_prints_nothing_else(self):
        for value in ('sonnet for contained tickets', 'sonnet turbo', 'opus high please'):
            with self.subTest(value=value):
                self.write_profile('models:', f'  implement: {value}')
                code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
                self.assertEqual(code, 2)
                self.assertEqual(out, '')
                self.assertEqual(len(err.splitlines()), 1)
                self.assertTrue(err.startswith('anomaly: '), err)
                self.assertIn('implement', err)

    def test_ports_warns_once_for_each_env_var_that_overrides_the_profile_and_for_no_other(self):
        for set_vars in ((), OVERRIDING_ENV[:1], OVERRIDING_ENV[1:], OVERRIDING_ENV):
            with self.subTest(set_vars=set_vars):
                code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root),
                                         environ={name: 'x' for name in set_vars})
                self.assertEqual(code, 0, err)
                self.assertEqual(set(self.section(parse(out), 'model')), set(MODEL_ROLES))
                lines = err.splitlines()
                for name in OVERRIDING_ENV:
                    self.assertEqual(len([line for line in lines if name in line]), 1 if name in set_vars else 0, name)
                self.assertEqual(len(lines), len(set_vars))

    def test_the_models_key_maps_a_role_with_an_effort_to_its_printed_model_line(self):
        self.write_profile('models:', '  digest: haiku medium', '  survey: opus high')
        found = self.section(self.ports(), 'model')
        self.assertEqual(found['digest'], ('haiku medium', 'profile'))
        self.assertEqual(found['survey'], ('opus high', 'profile'))

    def test_a_role_written_with_a_space_or_a_hyphen_maps_to_its_role(self):
        for spelling in ('deep analysis', 'Deep-Analysis'):
            with self.subTest(spelling=spelling):
                self.write_profile('models:', f'  {spelling}: model-z')
                self.assertEqual(self.section(self.ports(), 'model')['deep_analysis'], ('model-z', 'profile'))

    def test_ports_warns_once_naming_the_build_runner_when_the_spawn_depth_is_below_2_and_otherwise_not(self):
        for value, warned in (('0', True), ('1', True), ('2', False), ('3', False), (None, False), ('abc', False)):
            with self.subTest(value=value):
                code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root),
                                         environ={} if value is None else {SPAWN_DEPTH_ENV: value})
                self.assertEqual(code, 0, err)
                parse(out)
                lines = err.splitlines()
                self.assertEqual(len(lines), 1 if warned else 0, err)   # AC-58
                if warned:
                    self.assertIn(SPAWN_DEPTH_ENV, lines[0])
                    self.assertIn('build runner', lines[0])


class UserStopsTest(PortsCase):
    """D-6, D-20: the `user_stops` key of the profile and the override file; the line is USER_STOP_LINE."""
    shared_repo = True

    def printed(self):
        code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(code, 0, err)
        parse(out)
        return [line for line in out.splitlines() if line.startswith('user_stop ')]

    def expected(self, **chosen):
        """The eight printed lines in USER_STOPS order; `chosen` maps a name to (value, source), the rest are core defaults."""
        return [USER_STOP_LINE.format(name=name, value=chosen.get(name, (default, 'core default'))[0],
                                      source=chosen.get(name, (default, 'core default'))[1])
                for name, default in USER_STOPS]

    def test_no_key_gives_high_cap_outward_confirm_and_finish_cap_and_open_items_ask_and_the_other_four_auto_all_from_the_core_default(self):
        self.assertEqual(self.printed(), self.expected())   # AC-15, AC-14, AC-17
        self.assertIn('user_stop finish_cap = ask [core default]', self.printed())   # AC-17

    def test_the_profile_key_sets_each_name_it_names_and_leaves_the_others_on_the_core_default(self):
        self.write_profile('user_stops:', '  context_stop: ask', '  high_cap: auto', '  amend_facts: ask',
                           '  finish_cap: auto')
        self.assertEqual(self.printed(), self.expected(context_stop=('ask', 'profile'), high_cap=('auto', 'profile'),
                                                       amend_facts=('ask', 'profile'),
                                                       finish_cap=('auto', 'profile')))   # AC-14, AC-17

    def test_open_items_defaults_to_ask_and_a_profile_user_stops_block_may_set_it_to_auto(self):
        self.assertIn('user_stop open_items = ask [core default]', self.printed())   # p1-19 AC-10
        self.write_profile('user_stops:', '  open_items: auto')
        self.assertEqual(self.printed(), self.expected(open_items=('auto', 'profile')))   # p1-19 AC-10

    def test_the_profile_key_sets_finish_cap_to_ask_with_the_source_profile(self):
        self.write_profile('user_stops:', '  finish_cap: ask')
        self.assertEqual(self.printed(), self.expected(finish_cap=('ask', 'profile')))   # AC-17

    def test_every_name_can_be_set_to_the_opposite_of_its_default(self):
        flipped = {name: ('ask' if default == 'auto' else 'auto', 'profile') for name, default in USER_STOPS}
        self.write_profile('user_stops:', *(f'  {name}: {value}' for name, (value, _) in flipped.items()))
        self.assertEqual(self.printed(), self.expected(**flipped))   # AC-14

    def test_the_override_file_sets_a_name_and_beats_the_profile_for_that_name_only(self):
        self.write_profile('user_stops:', '  context_stop: ask', '  last_ticket: ask')
        self.write_override('demo', 'user_stops:', '  last_ticket: auto', '  high_cap: auto')
        self.assertEqual(self.printed(), self.expected(context_stop=('ask', 'profile'), last_ticket=('auto', 'override'),
                                                       high_cap=('auto', 'override')))   # AC-14

    def test_an_override_none_puts_a_name_or_the_whole_key_on_the_core_default_with_the_source_override(self):
        self.write_profile('user_stops:', '  high_cap: auto', '  context_stop: ask')
        self.write_override('demo', 'user_stops:', '  high_cap: none')
        self.assertEqual(self.printed(), self.expected(high_cap=('ask', 'override'), context_stop=('ask', 'profile')))
        self.write_override('demo', 'user_stops: none')
        self.assertEqual(self.printed(), self.expected(**{name: (default, 'override') for name, default in USER_STOPS}))

    def test_a_set_line_without_a_name_is_one_error_line_listing_the_valid_names_and_values(self):
        for lines in (('user_stops:', '  high_cap:ask'), ('user_stops: ask',)):
            with self.subTest(lines=lines):
                self.write_profile(*lines)
                code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
                self.assertEqual(code, 2)   # D-20
                self.assertEqual(out, '')
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertTrue(err.startswith('anomaly: '), err)
                self.assertIn(repr(lines[-1].removeprefix('user_stops:').strip()), err)   # the refused line is named
                for name, _ in USER_STOPS:
                    self.assertIn(name, err)
                self.assertIn('auto', err)

    def test_an_unknown_name_or_a_bad_value_is_one_error_line_listing_the_valid_names_and_values(self):
        for where in ('profile', 'override'):
            for line in ('  bogus_stop: auto', '  context_stop: maybe'):
                with self.subTest(where=where, line=line):
                    (self.home / 'profile.md').unlink(missing_ok=True)   # only one file holds the bad line
                    (self.home / 'repos' / 'demo.md').unlink(missing_ok=True)
                    if where == 'profile':
                        self.write_profile('user_stops:', line)
                    else:
                        self.write_override('demo', 'user_stops:', line)
                    code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
                    self.assertEqual(code, 2)   # AC-16
                    self.assertEqual(out, '')
                    self.assertEqual(len(err.splitlines()), 1, err)
                    self.assertTrue(err.startswith('anomaly: '), err)
                    for name, _ in USER_STOPS:
                        self.assertIn(name, err)
                    self.assertIn('auto', err)
                    self.assertIn('ask', err)
                    self.assertIn(line.split(':')[0].strip(), err)   # the refused name is named

    def test_a_parallel_pick_line_is_one_warning_naming_parallel_tickets_and_prints_no_user_stop(self):
        """ADR-0109: the ticket limit replaces the stop, so an old line warns and `ports` goes on."""
        def line(value):
            return ('user_stops:', f'  parallel_pick: {value}')

        in_profile, in_override = 'profile key', f'{self.home / "repos" / "demo.md"} key'
        for label, profile_lines, override_lines, origin in (
                ('profile', line('ask'), (), in_profile),
                ('override', (), line('auto'), in_override),
                ('both', line('auto'), line('ask'), in_override),
                ('override none', (), line('none'), in_override),
                ('override none over the profile', line('ask'), line('none'), in_override),
                ('the override resets every stop', line('ask'), ('user_stops: none',), in_profile)):
            with self.subTest(label):
                (self.home / 'profile.md').unlink(missing_ok=True)
                (self.home / 'repos' / 'demo.md').unlink(missing_ok=True)
                if profile_lines:
                    self.write_profile(*profile_lines)
                if override_lines:
                    self.write_override('demo', *override_lines)
                code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
                self.assertEqual(code, 0, err)
                self.assertNotIn('user_stop parallel_pick', out)
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn('parallel_pick', err)
                self.assertIn('parallel_tickets', err)
                self.assertIn(origin, err)


class BudgetTest(PortsCase):
    """AC-48, D-15, D-69: the `mr_lines` key of the profile sets the MR size budget; the line is BUDGET_LINE."""
    shared_repo = True

    def printed(self, name='mr_lines'):
        code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(code, 0, err)
        parse(out)
        return [line for line in out.splitlines() if line.startswith(f'budget {name} ')]

    def test_the_ticket_limit_is_4_from_the_core_default_when_the_key_is_absent_or_empty(self):
        for lines in ((), ('parallel_tickets:',)):
            with self.subTest(lines=lines):
                self.write_profile(*lines)
                self.assertEqual(self.printed('parallel_tickets'),
                                 [PARALLEL_LINE.format(value='4', source='core default')])

    def test_a_profile_value_of_the_ticket_limit_is_printed_with_the_source_profile(self):
        for value in ('1', '6'):
            with self.subTest(value=value):
                self.write_profile(f'parallel_tickets: {value}')
                self.assertEqual(self.printed('parallel_tickets'), [PARALLEL_LINE.format(value=value, source='profile')])

    def test_a_ticket_limit_that_is_not_a_whole_number_of_1_or_more_is_one_error_line_naming_key_and_value(self):
        for value in ('0', '-5', 'abc', '1.5'):
            with self.subTest(value=value):
                self.write_profile(f'parallel_tickets: {value}')
                code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
                self.assertEqual(code, 2)
                self.assertEqual(out, '')
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertTrue(err.startswith('anomaly: profile key parallel_tickets'), err)
                self.assertIn(repr(value), err)

    def test_no_key_prints_1500_from_the_core_default(self):
        self.assertEqual(self.printed(), [BUDGET_LINE.format(value='1500', source='core default')])
        _, out, _ = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(out.splitlines()[-1], EVAL_LINE.format(value='75', source='core default'))   # the last section

    def test_a_profile_value_is_printed_with_the_source_profile(self):
        self.write_profile('mr_lines: 900')
        self.assertEqual(self.printed(), [BUDGET_LINE.format(value='900', source='profile')])
        self.write_profile('eval_month_usd: 120')
        _, out, _ = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(out.splitlines()[-1], EVAL_LINE.format(value='120', source='profile'))

    def test_only_the_profile_sets_it_an_override_file_value_changes_nothing(self):
        self.write_override('demo', 'mr_lines: 2000', 'parallel_tickets: 9')
        self.assertEqual(self.printed(), [BUDGET_LINE.format(value='1500', source='core default')])
        self.assertEqual(self.printed('parallel_tickets'), [PARALLEL_LINE.format(value='4', source='core default')])
        self.write_profile('mr_lines: 900', 'parallel_tickets: 6')
        self.assertEqual(self.printed(), [BUDGET_LINE.format(value='900', source='profile')])
        self.assertEqual(self.printed('parallel_tickets'), [PARALLEL_LINE.format(value='6', source='profile')])

    def test_an_override_file_eval_cap_is_an_unknown_key_and_does_not_change_the_cap(self):
        self.write_override('demo', 'eval_month_usd: 9000')
        for lines, value, source in (((), '75', 'core default'), (('eval_month_usd: 120',), '120', 'profile')):
            with self.subTest(source=source):
                self.write_profile(*lines)
                self.assertEqual(self.printed('eval_month_usd'), [EVAL_LINE.format(value=value, source=source)])
                _, out, _ = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
                self.assertIn('repo unknown = eval_month_usd [override]', out.splitlines())

    def test_a_value_that_is_not_a_positive_whole_number_is_one_error_line_naming_the_profile_key(self):
        for key, values, ending in (('mr_lines', ('0', '-5', 'abc', '1.5'), ''),
                                    ('eval_month_usd', ('0', '12.5', 'abc'), 'must be a positive whole number of dollars')):
            for value in values:
                with self.subTest(key=key, value=value):
                    self.write_profile(f'{key}: {value}')
                    code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
                    self.assertEqual(code, 2)
                    self.assertEqual(out, '')
                    self.assertEqual(len(err.splitlines()), 1, err)
                    self.assertTrue(err.startswith(f'anomaly: profile key {key}'), err)   # the form of user_stops
                    self.assertIn(repr(value), err)   # the refused value is named
                    self.assertIn(ending, err)


class RepoLayerTest(PortsCase):
    def commands(self, folder=None):
        found = self.section(self.ports(folder), 'command')
        self.assertEqual(set(found), set(COMMANDS))
        return found

    def test_an_empty_repository_leaves_every_command_unresolved(self):
        self.assertEqual(self.commands(), {name: ('', 'unresolved') for name in COMMANDS})

    def test_package_json_scripts_run_through_the_lockfiles_package_manager(self):
        self.repo.write('package.json', json.dumps({'scripts': {
            'test': 'unit', 'verify': 'all', 'e2e': 'browser', 'codegen': 'gen'}}))
        self.repo.write('yarn.lock', '')
        found = self.commands()
        self.assertEqual(found['verify'], ('yarn run verify', 'package.json'))
        self.assertEqual(found['e2e'], ('yarn run e2e', 'package.json'))
        self.assertEqual(found['codegen'], ('yarn run codegen', 'package.json'))
        self.assertEqual(found['hook_path'], ('', 'unresolved'))

    def test_package_json_without_a_lockfile_uses_npm_and_guesses_the_test_script(self):
        self.repo.write('package.json', json.dumps({'scripts': {'test': 'unit', 'test:e2e': 'b', 'generate': 'g'}}))
        found = self.commands()
        self.assertEqual(found['verify'], ('npm run test', 'guessed from package.json'))
        self.assertEqual(found['e2e'], ('npm run test:e2e', 'guessed from package.json'))
        self.assertEqual(found['codegen'], ('npm run generate', 'guessed from package.json'))

    def test_each_lockfile_picks_its_package_manager_and_a_frozen_install_that_runs_no_scripts(self):
        """VK D3: the guessed install never updates the lockfile and never runs package scripts."""
        self.repo.write('package.json', json.dumps({'scripts': {'verify': 'all'}}))
        for lockfile, manager, install in (
                ('yarn.lock', 'yarn', 'yarn install --frozen-lockfile --ignore-scripts'),
                ('pnpm-lock.yaml', 'pnpm', 'pnpm install --frozen-lockfile --ignore-scripts'),
                ('bun.lock', 'bun', 'bun install --frozen-lockfile --ignore-scripts'),
                ('bun.lockb', 'bun', 'bun install --frozen-lockfile --ignore-scripts'),
                ('package-lock.json', 'npm', 'npm ci --ignore-scripts'),
                (None, 'npm', 'npm install --ignore-scripts')):   # no lockfile: nothing to freeze, npm ci would fail
            with self.subTest(lockfile=lockfile):
                if lockfile:
                    self.repo.write(lockfile, '')
                found = self.commands()
                if lockfile:
                    (self.repo.root / lockfile).unlink()
                self.assertEqual(found['verify'], (f'{manager} run verify', 'package.json'))
                self.assertEqual(found['install'], (install, 'guessed from package.json'))

    def test_every_package_manager_the_repo_layer_can_pick_has_a_frozen_install(self):
        managers = {manager for _, manager in constants.LOCKFILES} | {constants.DEFAULT_PACKAGE_MANAGER}
        self.assertLessEqual(managers, set(constants.FROZEN_INSTALLS))

    def test_a_repo_file_with_a_byte_order_mark_and_crlf_lines_is_read(self):
        (self.repo.root / 'package.json').write_bytes(b'\xef\xbb\xbf{\r\n"scripts": {"e2e": "b"}\r\n}\r\n')
        (self.repo.root / 'CLAUDE.md').write_bytes(b'\xef\xbb\xbf- verify: `run-all`\r\nHook path: `.githooks`\r\n')
        found = self.commands()
        self.assertEqual(found['verify'], ('run-all', 'CLAUDE.md'))
        self.assertEqual(found['hook_path'], ('.githooks', 'CLAUDE.md'))
        self.assertEqual(found['e2e'], ('npm run e2e', 'package.json'))

    def test_pubspec_gives_the_flutter_commands_and_build_runner_codegen(self):
        self.repo.write('pubspec.yaml', '\n'.join([
            'name: demo', 'dependencies:', '  flutter:', '    sdk: flutter', 'dev_dependencies:',
            '  build_runner: ^2.0.0', '']))
        found = self.commands()
        self.assertEqual(found['verify'], ('flutter test', 'guessed from pubspec.yaml'))
        self.assertEqual(found['install'], ('flutter pub get', 'guessed from pubspec.yaml'))
        self.assertEqual(found['codegen'], ('dart run build_runner build --delete-conflicting-outputs',
                                            'guessed from pubspec.yaml'))
        self.assertEqual(found['e2e'], ('', 'unresolved'))

    def test_a_dart_package_without_flutter_uses_dart(self):
        self.repo.write('pubspec.yaml', 'name: demo\ndependencies:\n  path: ^1.0.0\n')
        found = self.commands()
        self.assertEqual(found['verify'], ('dart test', 'guessed from pubspec.yaml'))
        self.assertEqual(found['install'], ('dart pub get', 'guessed from pubspec.yaml'))
        self.assertEqual(found['codegen'], ('', 'unresolved'))

    def test_makefile_targets_are_read_by_name(self):
        self.repo.write('Makefile', 'VAR := x\n\ntest: build\n\tgo test ./...\ne2e:\n\t./e2e.sh\n'
                                    'deps:\n\tgo mod download\n')
        found = self.commands()
        self.assertEqual(found['verify'], ('make test', 'guessed from Makefile'))
        self.assertEqual(found['e2e'], ('make e2e', 'Makefile'))
        self.assertEqual(found['install'], ('make deps', 'guessed from Makefile'))
        self.assertEqual(found['codegen'], ('', 'unresolved'))

    def test_commands_named_in_claude_md_and_agents_md_come_first(self):
        self.repo.write('package.json', json.dumps({'scripts': {'test': 'unit'}}))
        self.repo.write('CLAUDE.md', '# Demo\n\nSome text about `npm run lint`.\n\n'
                                     '- verify: `python -m unittest discover`\n')
        self.repo.write('AGENTS.md', '**Codegen:** `tool gen --all`\nHook path: `.githooks`\n'
                                     'verify: `ignored because CLAUDE.md named it`\n')
        found = self.commands()
        self.assertEqual(found['verify'], ('python -m unittest discover', 'CLAUDE.md'))
        self.assertEqual(found['codegen'], ('tool gen --all', 'AGENTS.md'))
        self.assertEqual(found['hook_path'], ('.githooks', 'AGENTS.md'))
        self.assertEqual(found['install'], ('npm install --ignore-scripts', 'guessed from package.json'))

    def test_wide_tests_is_read_from_an_instruction_file_line_and_from_the_override_file(self):
        self.write_override('demo', 'wide_tests: override-wide')
        self.assertEqual(self.commands()['wide_tests'], ('override-wide', 'override'))
        for name in ('CLAUDE.md', 'AGENTS.md'):
            with self.subTest(file=name):
                self.repo.write(name, '- wide_tests: `run-wide`\n')
                self.assertEqual(self.commands()['wide_tests'], ('run-wide', name))
                (self.repo.root / name).unlink()

    def test_wide_tests_is_never_guessed_from_a_package_json_script_or_a_make_target(self):
        self.repo.write('package.json', json.dumps({'scripts': {'wide_tests': 'y', 'test:wide': 'z'}}))
        self.repo.write('Makefile', 'wide_tests:\n\t./wide.sh\n')
        self.assertEqual(self.commands()['wide_tests'], ('', 'unresolved'))

    def test_every_hook_path_label_spelling_is_read(self):
        for label in ('hook path', 'Hook_path', 'hook-path', 'hooks path', 'HOOKS_PATH'):
            with self.subTest(label=label):
                self.repo.write('AGENTS.md', f'* {label}: `.githooks`\n')
                self.assertEqual(self.commands()['hook_path'], ('.githooks', 'AGENTS.md'))

    def test_the_override_file_beats_a_guessed_command_and_fills_the_gaps(self):
        self.repo.write('package.json', json.dumps({'scripts': {'test': 'unit'}}))
        self.write_override('demo', 'verify: override-verify', 'e2e: override-e2e', 'codegen: <command>',
                            'hook_path: .githooks', 'byte_caps: python plugins/anomaly/tests/byte_caps.py')
        found = self.commands()
        self.assertEqual(found['verify'], ('override-verify', 'override'))
        self.assertEqual(found['e2e'], ('override-e2e', 'override'))
        self.assertEqual(found['hook_path'], ('.githooks', 'override'))
        self.assertEqual(found['byte_caps'], ('python plugins/anomaly/tests/byte_caps.py', 'override'))   # AC-29: slice's byte plan runs it
        self.assertEqual(found['install'], ('npm install --ignore-scripts', 'guessed from package.json'))
        self.assertEqual(found['codegen'], ('', 'unresolved'))

    def test_an_explicit_verify_script_or_target_beats_the_override_file(self):
        self.write_override('demo', 'verify: override-verify', 'e2e: override-e2e')
        self.repo.write('package.json', json.dumps({'scripts': {'verify': 'all'}}))
        self.repo.write('Makefile', 'e2e:\n\t./e2e.sh\n')
        found = self.commands()
        self.assertEqual(found['verify'], ('npm run verify', 'package.json'))
        self.assertEqual(found['e2e'], ('make e2e', 'Makefile'))

    def test_a_claude_md_line_beats_the_override_file(self):
        self.write_override('demo', 'verify: override-verify')
        self.repo.write('CLAUDE.md', 'verify: `run-all`\n')
        self.assertEqual(self.commands()['verify'], ('run-all', 'CLAUDE.md'))

    def test_hook_path_falls_back_to_the_git_hooks_path_setting_and_an_explicit_line_still_wins(self):
        self.repo.git('config', 'core.hooksPath', '.vite-hooks/_')
        self.assertEqual(self.commands()['hook_path'][0], '.vite-hooks/_')
        self.write_override('demo', 'hook_path: .githooks')
        self.assertEqual(self.commands()['hook_path'], ('.githooks', 'override'))

    def test_byte_caps_comes_only_from_the_override_file_not_from_claude_md_or_a_package_json_script(self):
        """AC-29, D-46: a CLAUDE.md line and a package.json script named `byte_caps` leave it unresolved."""
        self.repo.write('CLAUDE.md', 'byte_caps: `x`\n')
        self.repo.write('package.json', json.dumps({'scripts': {'byte_caps': 'y'}}))
        self.assertEqual(self.commands()['byte_caps'], ('', 'unresolved'))

    def test_the_override_file_gives_ui_check_app_facts_and_risk_patterns(self):
        self.write_override('demo', 'ui_check:', '  port: 4000', '  width: 1280', '  theme_key: <key>',
                            '  login_redirect: /login', 'risk_patterns:', '  - migrations/', '  - deploy/*.yaml')
        result = self.ports()
        self.assertEqual(self.section(result, 'app'), {'port': ('4000', 'override'), 'width': ('1280', 'override'),
                                                       'login_redirect': ('/login', 'override')})
        lines = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))[1].splitlines()
        self.assertEqual([line for line in lines if line.startswith('risk ')],
                         ['risk pattern = migrations/ [override]', 'risk pattern = deploy/*.yaml [override]'])

    def test_an_unknown_override_key_prints_a_repo_unknown_line_after_repo_base_in_file_order(self):
        """AC-17; the known keys of every kind (AC-19) print no line, and the exit code stays 0."""
        self.write_override('demo', 'mr_tol: override-mr', 'verify: run-all', 'ci: override-ci', 'base: release',
                            'models:', '  review: sonnet', 'ui_check:', '  port: 4000', 'risk_patterns:',
                            '  - migrations/', 'extra_key: x', 'implementers:', '  stack-a: agent-a')
        code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        parse(out)   # every line, the new ones too, is in the ports shape
        after = lines.index('repo base = release [override]') + 1
        self.assertEqual(lines[after:after + 2], ['repo unknown = mr_tol [override]', 'repo unknown = extra_key [override]'])
        self.assertEqual([line for line in lines if line.startswith('repo unknown ')], lines[after:after + 2])

    def test_the_home_wide_keys_in_an_override_file_print_as_unknown_and_change_no_other_line(self):
        """AC-18: the profile's own values for these keys stay the only ones a command reads."""
        home_wide = ('ticket_key', 'build_skills', 'plugin_repo', 'glossary_file')
        self.write_profile('ci: profile-ci', 'ticket_key: PKEY')
        before = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))[1].splitlines()
        self.write_override('demo', *(f'{key}: from-override' for key in home_wide))
        code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertEqual([line for line in lines if line.startswith('repo unknown ')],
                         [f'repo unknown = {key} [override]' for key in home_wide])
        self.assertEqual([line for line in lines if not line.startswith(('repo unknown ', 'repo override '))],
                         [line for line in before if not line.startswith('repo override ')])

    def test_the_repo_name_is_the_origin_name_else_the_checkout_folder(self):
        found = self.section(self.ports(), 'repo')
        self.assertEqual(found['name'], ('demo', 'checkout'))
        self.assertEqual(found['override'], (str(self.home / 'repos' / 'demo.md'), 'absent'))
        self.repo.git('remote', 'add', 'origin', 'https://example.invalid/group/other-name.git')
        self.write_override('other-name', 'e2e: from-other-name')
        result = self.ports()
        self.assertEqual(self.section(result, 'repo')['name'], ('other-name', 'origin'))
        self.assertEqual(self.section(result, 'repo')['override'][1], 'found')
        self.assertEqual(self.section(result, 'command')['e2e'], ('from-other-name', 'override'))

    def base(self):
        found = self.section(self.ports(), 'repo')
        self.assertIn('base', found, 'no `repo base` line')
        return found['base']

    def test_the_base_branch_is_the_override_key_else_the_origin_default_branch_else_main(self):
        """VK decision 2026-10-06: build creates the integration branch from this base."""
        self.assertEqual(self.base(), ('main', 'core default'))
        self.repo.write('README.md', 'demo\n')
        self.repo.commit(['README.md'], 'docs: start', date(2026, 10, 1))
        self.repo.git('remote', 'add', 'origin', 'https://example.invalid/group/demo.git')
        self.repo.git('update-ref', 'refs/remotes/origin/trunk', 'HEAD')
        self.repo.git('symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/trunk')
        self.assertEqual(self.base(), ('trunk', 'git'))
        self.write_override('demo', 'base: <branch>')
        self.assertEqual(self.base(), ('trunk', 'git'))
        self.write_override('demo', 'base: release')
        self.assertEqual(self.base(), ('release', 'override'))

    def test_an_origin_name_made_only_of_dots_falls_back_to_the_checkout_folder(self):
        self.repo.git('remote', 'add', 'origin', 'https://example.invalid/group/..')
        self.assertEqual(self.section(self.ports(), 'repo')['name'], ('demo', 'checkout'))

    def test_a_worktree_uses_the_name_of_its_main_checkout(self):
        self.repo.write('README.md', 'demo\n')
        self.repo.commit(['README.md'], 'docs: start', date(2026, 10, 1))
        worktree = self.root / 'demo-worktree'
        self.repo.git('worktree', 'add', '-q', '-b', 'side', str(worktree))
        self.write_override('demo', 'verify: from-demo', 'mr_tool: mr-from-demo')
        result = self.ports(worktree)
        self.assertEqual(self.section(result, 'repo')['name'], ('demo', 'checkout'))
        self.assertEqual(self.section(result, 'command')['verify'], ('from-demo', 'override'))
        self.assertEqual(self.section(result, 'port')['mr'], ('mr-from-demo', 'override'))   # AC-15

    def test_a_folder_outside_git_is_read_under_its_own_name(self):
        folder = self.root / 'plain'
        write_text(folder / 'Makefile', 'test:\n\techo ok\n')
        self.write_profile('mr_tool: profile-mr')
        result = self.ports(folder)
        self.assertEqual(self.section(result, 'repo')['name'], ('plain', 'folder'))
        self.assertEqual(self.section(result, 'command')['verify'], ('make test', 'guessed from Makefile'))
        self.assertEqual(self.section(result, 'port')['mr'], ('profile-mr', 'profile'))   # AC-16: no override file
        self.write_override('plain', 'mr_tool: mr-from-plain')
        self.assertEqual(self.section(self.ports(folder), 'port')['mr'], ('mr-from-plain', 'override'))   # AC-16

    def test_an_override_adapter_beats_the_profile_value(self):
        self.write_profile('mr_tool: profile-mr')
        self.write_override('demo', 'mr_tool: override-mr')
        self.assertEqual(self.section(self.ports(), 'port')['mr'], ('override-mr', 'override'))   # AC-1

    def test_an_override_file_that_is_absent_or_leaves_the_key_out_keeps_the_profile_value(self):
        self.write_profile('mr_tool: profile-mr')
        self.assertEqual(self.section(self.ports(), 'port')['mr'], ('profile-mr', 'profile'))   # AC-2: no file
        self.write_override('demo', 'verify: run-all')
        self.assertEqual(self.section(self.ports(), 'port')['mr'], ('profile-mr', 'profile'))   # AC-2: key not set

    def test_each_adapter_key_of_the_override_file_sets_its_port_line(self):
        """AC-3: a replace port reads `override`; an add or extend port lists the core default, then the value."""
        table = (('implementers', 'implementer', 'override-agent'), ('test_writers', 'test_writer', 'override-writer'),
                 ('conventions', 'conventions', 'docs/override.md'), ('reviewers', 'reviewers', 'override-reviewer'),
                 ('gather', 'gather', 'override-gather'), ('tracker', 'tracker', 'override-tracker'),
                 ('issue_source', 'issue_source', 'override-issues'), ('ci', 'ci', 'override-ci'),
                 ('mr_tool', 'mr', 'override-mr'), ('commit_style', 'commit', 'override-commit'),
                 ('branch_pattern', 'branch', 'override-branch'), ('verify_ui', 'ui_check', 'override-ui'),
                 ('feedback', 'feedback', 'override-feedback'),
                 ('reference_source', 'reference_source', 'override-source'),
                 ('key_line', 'key_line', 'Override'), ('adr_folder', 'adr_folder', 'docs/override/'))
        self.assertEqual({key for key, _, _ in table}, {key for _, _, key, _ in constants.PORTS})
        modes = {name: mode for name, mode, _, _ in constants.PORTS}
        for key, name, value in table:
            with self.subTest(key=key):
                self.write_override('demo', f'{key}: {value}')
                found = self.section(self.ports(), 'port')[name]
                if modes[name] == constants.REPLACE:
                    self.assertEqual(found, (value, 'override'))
                else:
                    self.assertEqual(found, (', '.join((*ports.core_default(name), value)), 'core default + override'))

    def test_an_add_or_extend_port_set_in_both_files_lists_the_core_default_then_only_the_override_value(self):
        self.write_profile('reviewers: profile-reviewer', 'gather: profile-gather',
                           'conventions: docs/profile.md')
        self.write_override('demo', 'reviewers: override-reviewer', 'gather: override-gather',
                            'conventions: docs/override.md')
        found = self.section(self.ports(), 'port')
        for key, value in (('reviewers', 'override-reviewer'), ('gather', 'override-gather'),
                           ('conventions', 'docs/override.md')):   # AC-4
            with self.subTest(port=key):
                self.assertEqual(found[key], (', '.join((*ports.core_default(key), value)), 'core default + override'))
                self.assertNotIn('profile', found[key][0])

    def test_a_blank_or_placeholder_override_value_does_not_win_over_the_profile_or_the_core_default(self):
        self.write_profile('ci: profile-ci', 'mr_tool: profile-mr', 'reviewers: profile-reviewer')
        self.write_override('demo', 'ci: <ci tool>', 'mr_tool:', 'reviewers: <agent id>', 'gather: <skill>',
                            'tracker:', 'branch_pattern: override-branch')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['branch'], ('override-branch', 'override'))   # the file is read; the lines below are not set
        self.assertEqual(found['ci'], ('profile-ci', 'profile'))   # AC-5
        self.assertEqual(found['mr'], ('profile-mr', 'profile'))
        self.assertEqual(found['reviewers'], (f'{LENSES}, profile-reviewer', 'core default + profile'))
        self.assertEqual(found['gather'][1], 'core default')
        self.assertEqual(found['tracker'][1], 'core default')

    def test_two_lines_without_a_stack_in_an_override_replace_port_are_refused_naming_the_file(self):
        self.write_override('demo', 'implementers:', '  agent-a', '  agent-b')
        code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(code, 2)   # AC-6
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertIn('demo.md', err)
        self.assertIn('implementers', err)
        self.assertEqual(out, '')

    def test_the_word_none_in_the_override_file_puts_a_port_back_on_its_core_default(self):
        self.write_profile('ci: profile-ci', 'gather: profile-gather')
        for word in ('none', 'None', 'NONE'):
            with self.subTest(word=word):
                self.write_override('demo', f'ci: {word}', f'gather: {word}')
                found = self.section(self.ports(), 'port')
                self.assertEqual(found['ci'], ('no CI gate', 'override'))   # AC-23
                self.assertEqual(found['gather'], ("read the repo's code and docs", 'override'))

    def test_an_override_none_counts_as_the_core_default_for_the_commands_that_read_the_port(self):
        """D-16: `none` prints `[override]`, yet the commands see no adapter."""
        self.write_profile('mr_tool: glab', 'ci: glab')
        self.write_override('demo', 'mr_tool: none', 'ci: None')
        resolution = ports.resolve(self.home, self.repo.root)
        self.assertIsNone(ports.adapter_name(resolution, 'mr', constants.MR_ADAPTERS, 'MR'))
        self.assertTrue(ports.port(resolution, 'ci').is_default)

    def test_the_word_none_in_the_profile_puts_every_port_key_on_its_core_default(self):
        """AC-14: any case, as on an empty profile."""
        empty = self.section(self.ports(), 'port')
        keys = [key for _, _, key, _ in constants.PORTS]
        for word in ('none', 'None', 'NONE'):
            with self.subTest(word=word):
                self.write_profile(*[f'{key}: {word}' for key in keys])
                self.assertEqual(self.section(self.ports(), 'port'), empty)

    def test_a_profile_none_in_mr_tool_gives_the_adapter_name_of_an_unset_mr_tool(self):
        """AC-17: `mr` sees no adapter, not an unknown adapter named `none`."""
        self.write_profile('mr_tool: none')
        resolution = ports.resolve(self.home, self.repo.root)
        self.assertIsNone(ports.adapter_name(resolution, 'mr', constants.MR_ADAPTERS, 'MR'))

    def test_a_profile_none_line_without_a_stack_keeps_the_core_default_and_the_override_stacks_apply(self):
        """AC-26 (D-18 Amended line 3)."""
        self.write_profile('implementers: none')
        self.write_override('demo', 'implementers:', '  web: agent-x')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['implementer'], (ports.core_default('implementer')[0], 'core default'))
        self.assertEqual(found.get('implementer.web'), ('agent-x', 'override'))

    def test_a_profile_none_line_beside_another_line_without_a_stack_is_still_a_problem(self):
        self.write_profile('implementers:', '  none', '  agent-b')
        resolution = ports.resolve(self.home, self.repo.root)
        self.assertEqual(len(resolution.problems), 1)
        self.assertIn('2 lines without a stack', resolution.problems[0])

    def test_an_unknown_override_adapter_is_an_error_naming_the_override_file(self):
        self.write_override('demo', 'mr_tool: bogus')
        with self.assertRaises(ports.RecordError) as caught:
            ports.adapter_name(ports.resolve(self.home, self.repo.root), 'mr', constants.MR_ADAPTERS, 'MR')
        self.assertIn(f"{self.home / 'repos' / 'demo.md'} key mr_tool: unknown MR adapter 'bogus'",
                      str(caught.exception))

    def test_an_override_model_role_replaces_the_profile_role_and_leaves_the_others(self):
        self.write_profile('models:', '  review: opus', '  explore: sonnet')
        self.write_override('demo', 'models:', '  review: sonnet')
        found = self.section(self.ports(), 'model')
        self.assertEqual(found['review'], ('sonnet', 'override'))   # AC-7
        self.assertEqual(found['explore'], ('sonnet', 'profile'))

    def test_an_override_models_block_sets_the_orchestrate_role(self):
        self.write_profile('models:', f'  {ORCHESTRATE}: sonnet')
        self.write_override('demo', 'models:', f'  {ORCHESTRATE}: sonnet high')
        self.assertEqual(self.section(self.ports(), 'model')[ORCHESTRATE], ('sonnet high', 'override'))   # AC-2

    def test_a_lens_role_the_override_leaves_out_takes_the_value_and_source_of_the_merged_review(self):
        self.write_profile('models:', '  review: opus', '  explore: sonnet')
        self.write_override('demo', 'models:', '  review: sonnet')
        found = self.section(self.ports(), 'model')
        for role in REVIEW_LENSES:   # AC-8
            with self.subTest(role=role):
                self.assertEqual(found[role], ('sonnet', 'override'))

    def test_an_override_implementer_replaces_that_stack_and_keeps_the_other_profile_stacks(self):
        self.write_profile('implementers:', '  go: agent-g', '  flutter: agent-f')
        self.write_override('demo', 'implementers:', '  go: agent-x')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['implementer.go'], ('agent-x', 'override'))   # AC-9
        self.assertEqual(found.get('implementer.flutter'), ('agent-f', 'profile'))

    def test_a_blank_entry_in_an_override_map_keeps_the_profile_entry(self):
        self.write_profile('implementers:', '  go: agent-g', '  flutter: agent-f', 'models:', '  review: opus')
        self.write_override('demo', 'implementers:', '  go:', '  flutter: agent-x', 'models:', '  review:',
                            '  explore: sonnet-x')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found.get('implementer.go'), ('agent-g', 'profile'))   # AC-10: a stack entry
        self.assertEqual(found['implementer.flutter'], ('agent-x', 'override'))
        models = self.section(self.ports(), 'model')
        self.assertEqual(models['review'], ('opus', 'profile'))   # AC-10: a role entry
        self.assertEqual(models['explore'], ('sonnet-x', 'override'))

    def test_an_override_model_role_of_another_shape_is_one_error_line_naming_the_role_and_the_file(self):
        self.write_override('demo', 'models:', '  implement: sonnet turbo')   # the other shapes: ModelRolesTest
        code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(code, 2)   # AC-11
        self.assertEqual(out, '')
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertIn('implement', err)
        self.assertIn('demo.md', err)

    def test_an_override_map_entry_none_removes_the_profile_entry(self):
        self.write_profile('implementers:', '  go: agent-g', '  flutter: agent-f')
        self.write_override('demo', 'implementers:', '  go: none')
        found = self.section(self.ports(), 'port')
        self.assertNotIn('implementer.go', found)   # AC-24
        self.assertEqual(found.get('implementer.flutter'), ('agent-f', 'profile'))

    def test_an_override_map_entry_none_gives_the_stack_the_profile_line_without_a_stack(self):
        """D-16: the stack takes the line without a stack, here the profile's; neither its own entry nor the core
        default."""
        self.write_profile('implementers:', '  acme-agent-p', '  go: acme-agent-g')
        self.write_override('demo', 'implementers:', '  go: none')
        go = ports.port(ports.resolve(self.home, self.repo.root), 'implementer', 'go')
        self.assertEqual((go.value, go.source, go.stack), ('acme-agent-p', 'profile', ''))

    def test_an_override_line_without_a_stack_replaces_only_the_profile_line_without_a_stack(self):
        self.write_profile('implementers:', '  agent-p', '  go: agent-g')
        self.write_override('demo', 'implementers:', '  agent-o')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['implementer'], ('agent-o', 'override'))
        self.assertEqual(found.get('implementer.go'), ('agent-g', 'profile'))

    def test_an_override_none_line_without_a_stack_puts_that_line_on_the_core_default_and_merges_the_stacks(self):
        """D-16: `none` is reserved, so it is never an adapter named `none`."""
        self.write_profile('implementers:', '  agent-p', '  go: agent-g')
        self.write_override('demo', 'implementers:', '  none', '  flutter: agent-x')
        found = self.section(self.ports(), 'port')
        self.assertEqual(found['implementer'], (ports.core_default('implementer')[0], 'override'))
        self.assertEqual(found.get('implementer.go'), ('agent-g', 'profile'))
        self.assertEqual(found.get('implementer.flutter'), ('agent-x', 'override'))

    def test_an_override_model_role_none_prints_its_core_default_with_the_source_override(self):
        self.write_profile('models:', '  explore: haiku')
        self.write_override('demo', 'models:', '  explore: none')
        self.assertEqual(self.section(self.ports(), 'model')['explore'], ('sonnet', 'override'))   # AC-24

    def test_a_lens_role_none_in_the_override_takes_the_value_and_source_of_review(self):
        self.write_profile('models:', *(f'  {role}: haiku' for role in REVIEW_LENSES))
        self.write_override('demo', 'models:', '  review: sonnet', *(f'  {role}: none' for role in REVIEW_LENSES))
        found = self.section(self.ports(), 'model')
        for role in REVIEW_LENSES:   # AC-24
            with self.subTest(role=role):
                self.assertEqual(found[role], ('sonnet', 'override'))

    def test_an_override_models_none_puts_every_role_on_its_core_default_with_the_source_override(self):
        """D-16: `none` for the whole `models` key, as for a port key."""
        self.write_profile('models:', '  explore: haiku', '  review: haiku')
        self.write_override('demo', 'models: none')
        found = self.section(self.ports(), 'model')
        self.assertEqual(found['explore'], ('sonnet', 'override'))
        self.assertEqual(found['review'], ('opus', 'override'))
        self.assertEqual(found['review_code'], ('opus', 'override'))

    def test_reading_the_repo_layer_writes_nothing_into_the_repository(self):
        for name, text in (('package.json', '{"scripts": {"test": "unit"}}'), ('Makefile', 'e2e:\n\tx\n'),
                           ('pubspec.yaml', 'name: demo\n'), ('CLAUDE.md', '- codegen: `gen`\n'),
                           ('AGENTS.md', 'text\n')):
            self.repo.write(name, text)
        self.repo.commit(['package.json', 'Makefile', 'pubspec.yaml', 'CLAUDE.md', 'AGENTS.md'], 'chore: files',
                         date(2026, 10, 1))
        self.repo.write('notes.txt', 'untracked\n')
        before = self.repo.status()
        self.ports()
        self.assertEqual(self.repo.status(), before)
        self.assertFalse((self.home / 'repos').exists())


class ResolverTest(PortsCase):
    """The resolver is the seam the `ci`, `risk` and later commands call; printing is separate."""

    def test_resolve_returns_ports_commands_risk_patterns_and_models(self):
        self.write_profile('ci: some-ci-tool', 'implementers:', '  stack-a: agent-one')
        self.write_override('demo', 'verify: run-all', 'risk_patterns:', '  - migrations/')
        resolution = ports.resolve(self.home, self.repo.root)
        self.assertEqual(ports.port(resolution, 'ci').value, 'some-ci-tool')
        self.assertFalse(ports.port(resolution, 'ci').is_default)
        self.assertTrue(ports.port(resolution, 'mr').is_default)
        self.assertEqual(ports.port(resolution, 'implementer', 'stack-a').value, 'agent-one')
        self.assertTrue(ports.port(resolution, 'implementer', 'stack-b').is_default)
        self.assertEqual(resolution.layer.commands['verify'].value, 'run-all')
        self.assertEqual(resolution.layer.risk_patterns, ('migrations/',))
        self.assertEqual(resolution.models['review'].value, 'opus')

    def test_the_key_line_and_adr_folder_ports_have_a_core_default_and_each_profile_key_replaces_it(self):
        """AC-8 (D-25): `key_line` (core `Key`) and `adr_folder` (core `docs/adr/`) are replace ports."""
        by_name = {line.name: line for line in ports.resolve_ports({})[0]}
        for name, default in (('key_line', 'Key'), ('adr_folder', 'docs/adr/')):
            with self.subTest(port=name, case='core default'):
                self.assertIn(name, by_name)
                self.assertEqual((by_name[name].value, by_name[name].source), (default, ports.CORE))
        lines, problems = ports.resolve_ports({'key_line': 'Story', 'adr_folder': 'docs/decisions/'})
        by_name = {line.name: line for line in lines}
        self.assertEqual(problems, ())
        for name, value in (('key_line', 'Story'), ('adr_folder', 'docs/decisions/')):
            with self.subTest(port=name, case='profile key'):
                self.assertIn(name, by_name)
                self.assertEqual((by_name[name].value, by_name[name].source), (value, ports.PROFILE))

    def break_repo_files(self):
        self.repo.write('package.json', '{"scripts": ')
        (self.repo.root / 'AGENTS.md').write_bytes(b'verify: `caf\xe9`\n')

    def test_ports_and_models_resolve_without_reading_the_repository(self):
        self.break_repo_files()
        self.write_profile('ci: some-ci-tool')
        resolution = ports.resolve(self.home, self.repo.root)
        self.assertEqual(ports.port(resolution, 'ci').value, 'some-ci-tool')
        self.assertEqual(resolution.models['browse'].value, 'sonnet')
        self.assertEqual(ports.port(ports.resolve(self.home), 'mr').source, 'core default')

    def test_risk_patterns_resolve_without_reading_the_repository_files(self):
        self.break_repo_files()
        self.write_override('demo', 'risk_patterns:', '  - migrations/')
        resolution = ports.resolve(self.home, self.repo.root)
        self.assertEqual(resolution.layer.risk_patterns, ('migrations/',))
        with self.assertRaises(ValueError):
            ports.command(resolution, 'verify')

    def test_command_gives_one_repo_layer_command_as_a_setting(self):
        self.write_override('demo', 'verify: run-all')
        resolution = ports.resolve(self.home, self.repo.root)
        self.assertEqual(ports.command(resolution, 'verify'), repolayer.Setting('run-all', 'override'))
        self.assertEqual(ports.command(resolution, 'e2e'), repolayer.Setting('', 'unresolved'))
        with self.assertRaises(KeyError):
            ports.command(resolution, 'deploy')


class ForStageTest(PortsCase):
    """Ticket lighter-plugin 06: `ports --for <stage>`. The stage table is `ports_cli.STAGE_PORTS`, a dict of stage
    name -> the port names and model-role names that stage uses (a tuple per stage, empty when it uses none)."""

    NOT_MENTIONS = {   # stage -> {backticked known name that is not a port or role mention: why}
        'observe': {'review': 'the skill anomaly:review, not the model role (observe/SKILL.md:178)'},
        'review': {'implement': 'a ticket Model: value in plan-tickets.md, not a model role the stage uses',
                   'implement_wide': 'a ticket Model: value in plan-tickets.md, not a model role the stage uses'},
        'explore': {'explore': 'the worklog stage name, not the model role (explore/SKILL.md:46)'},
        'calibrate': {'digest': 'the CLI command `digest`, not the model role (calibrate/SKILL.md:55)'},
    }
    VIA_COMMAND = {   # stage -> {port or role: (text its top-level .md files must hold, the reason the command reaches it)}
        'ship': {'mr': ('mr put', '`mr put` (ship/SKILL.md:26) runs the mr tool'),
                 'ci': ('ci watch', '`ci watch` (ship/SKILL.md:29) runs the ci tool'),
                 'tracker': ('tracker re-check', 'the tracker re-check (ship/SKILL.md:46) reads the tracker')},
    }

    def stage_table(self):
        return ports_cli.STAGE_PORTS   # read inside the test: a missing table fails this test, not the module

    def test_for_a_stage_prints_only_that_stages_port_and_model_lines_in_the_ports_shape(self):
        """AC-16."""
        self.write_profile('implementers:', '  stack-a: agent-one')
        full_code, full_out, full_err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(full_code, 0, full_err)
        for stage in self.stage_table():
            with self.subTest(stage=stage):
                code, out, err = run_cli('ports', '--for', stage, '--home', str(self.home),
                                         '--repo', str(self.repo.root))
                self.assertEqual(code, 0, err)
                names = set(self.stage_table()[stage])
                expected = [line for line in full_out.splitlines()
                            if LINE.fullmatch(line) and LINE.fullmatch(line)[1] in ('port', 'model')
                            and LINE.fullmatch(line)[2].split('.')[0] in names]
                self.assertEqual(out.splitlines(), expected)
                parse(out)

    def test_only_the_interview_stage_lists_the_reference_source_port(self):
        listed = [stage for stage, names in self.stage_table().items() if 'reference_source' in names]
        self.assertEqual(listed, ['interview'])

    def test_an_unknown_stage_is_one_error_line_naming_the_known_stages_and_exit_2(self):
        """AC-17."""
        code, out, err = run_cli('ports', '--for', 'no-such-stage', '--home', str(self.home),
                                 '--repo', str(self.repo.root))
        self.assertEqual(code, 2)
        self.assertEqual(out, '')
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertNotIn('Traceback', err)
        for stage in self.stage_table():
            self.assertIn(stage, err)

    def test_each_stage_table_entry_matches_the_ports_and_model_roles_its_skill_names(self):
        """AC-18: a port or role is "named" when the stage's top-level .md files hold it as a backticked token. The known
        names are the port names of constants.PORTS and the roles of constants.MODEL_ROLES; any other backticked
        token is ignored, and so is a NOT_MENTIONS token of that stage. A port a stage reaches only through a CLI
        command it runs (VIA_COMMAND, with its reason) counts as named. Every skill folder has a table entry, empty
        when the stage uses no port."""
        known = {name for name, *_ in constants.PORTS} | {role for role, _ in constants.MODEL_ROLES}
        skills = Path(__file__).resolve().parent.parent / 'skills'
        table = self.stage_table()
        stages = {folder.name for folder in skills.iterdir() if (folder / 'SKILL.md').is_file()} | set(table)
        for stage in sorted(stages):
            with self.subTest(stage=stage):
                self.assertIn(stage, table, f'{stage}: a skill folder with no table entry')
                files = sorted((skills / stage).glob('*.md'))   # D-40: the top-level side files too, not subfolders
                text = '\n'.join(path.read_text(encoding='utf-8') for path in files)
                backticked = set(re.findall(r'`([a-z_]+)`', text)) & known
                not_mentions = set(self.NOT_MENTIONS.get(stage, {}))
                self.assertEqual(not_mentions - backticked, set(), f'{stage}: a NOT_MENTIONS token its top-level .md files lack')
                for via, (command, _) in self.VIA_COMMAND.get(stage, {}).items():
                    self.assertIn(command, text, f'{stage}: its top-level .md files no longer hold the command for {via}')
                named = (backticked - not_mentions) | set(self.VIA_COMMAND.get(stage, {}))
                listed = set(table[stage])
                self.assertEqual(listed - named, set(), f'{stage}: in the table, not named by its top-level .md files')
                self.assertEqual(named - listed, set(), f'{stage}: named by its top-level .md files, missing from the table')


class ErrorContractTest(PortsCase):
    def test_a_missing_repo_folder_is_one_error_line_and_exit_2(self):
        code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.root / 'nowhere'))
        self.assertEqual(code, 2)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertNotIn('Traceback', out + err)

    def test_a_package_json_that_is_not_json_is_one_error_line_naming_it(self):
        self.repo.write('package.json', '{"scripts": ')
        code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(code, 2)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertIn('package.json', err)

    def test_a_hook_path_that_is_not_a_folder_inside_the_repository_is_one_error_line(self):
        for value in ('../hooks', 'a/../../b', '/abs/hooks', 'C:\\hooks', '~/hooks', 'my hooks'):
            with self.subTest(value=value):
                self.write_override('demo', f'hook_path: {value}')
                code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
                self.assertEqual(code, 2)
                self.assertEqual(len(err.splitlines()), 1)
                self.assertTrue(err.startswith('anomaly: hook_path'), err)
                self.assertIn('override', err)
        self.repo.write('CLAUDE.md', 'hook path: `../hooks`\n')
        code, _, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(code, 2)
        self.assertIn('CLAUDE.md', err)

    def test_a_repo_file_that_is_not_utf8_is_one_error_line_naming_it(self):
        (self.repo.root / 'AGENTS.md').write_bytes(b'verify: `caf\xe9`\n')
        code, out, err = run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root))
        self.assertEqual(code, 2)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertIn('AGENTS.md', err)
        self.assertNotIn('Traceback', out + err)


class HostScopedPortsTest(PortsCase):
    """AC-9, D-4, D-5, D-6: host capability lines, --host / env / profile default_host resolution,
    host-scoped models.<host>: (bare models: aliasing models.claude:), host valid_model(), and env warnings."""
    shared_repo = True

    def run_ports(self, *extra, environ=None):
        return run_cli('ports', '--home', str(self.home), '--repo', str(self.repo.root), *extra, environ=environ)

    def test_ports_prints_host_capability_lines_for_claude_and_generic(self):
        """AC-9, D-5: `host subagent_resume` and `host nested_subagents` reflect active host capabilities."""
        for host_arg, expected in (((), ('true', 'true')), (('--host', 'claude'), ('true', 'true')),
                                   (('--host', 'generic'), ('false', 'false'))):
            with self.subTest(host_arg=host_arg):
                code, out, err = self.run_ports(*host_arg)
                self.assertEqual((code, err), (0, ''), out)
                host_section = self.section(parse(out), 'host')
                self.assertEqual(host_section['subagent_resume'][0], expected[0])
                self.assertEqual(host_section['nested_subagents'][0], expected[1])

    def test_ports_resolves_host_from_flag_env_live_var_and_profile_default_host_ignoring_placeholders(self):
        """AC-9 (Amended 2026-11-30), D-6: --host > ANOMALY_HOST > live AI env > profile default_host > claude;
        <...> template placeholders in default_host are ignored via profile.is_set."""
        self.write_profile('default_host: generic')
        # --host beats ANOMALY_HOST, live AI env, and profile default_host
        code, out, err = self.run_ports('--host', 'antigravity',
                                        environ={'ANOMALY_HOST': 'generic', 'CLAUDECODE': '1'})
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn(self.section(parse(out), 'model')['implement'][0], {'inherit', 'pro', 'flash', 'flash_lite'})

        # ANOMALY_HOST beats live AI env and profile default_host
        code, out, err = self.run_ports(environ={'ANOMALY_HOST': 'generic', 'CLAUDECODE': '1'})
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.section(parse(out), 'host')['subagent_resume'][0], 'false')

        # live AI env beats profile default_host
        code, out, err = self.run_ports(environ={'ANTIGRAVITY_AGENT': '1'})
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn(self.section(parse(out), 'model')['implement'][0], {'inherit', 'pro', 'flash', 'flash_lite'})

        # profile default_host wins when flag and env are unset
        code, out, err = self.run_ports(environ={})
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.section(parse(out), 'host')['subagent_resume'][0], 'false')

        # AC-9 Amended: template placeholder <host> in profile default_host falls back to claude
        self.write_profile('default_host: <host>')
        code, out, err = self.run_ports(environ={})
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.section(parse(out), 'host')['subagent_resume'][0], 'true')
        self.assertEqual(self.section(parse(out), 'model')['implement'][0], 'sonnet medium')

    def test_antigravity_host_uses_its_role_defaults_valid_model_and_no_claude_env_warnings(self):
        """AC-9, D-4: under --host antigravity, defaults are inherit/pro/flash/flash_lite, valid_model() rejects
        Claude's 'sonnet medium', and Claude-only env vars emit no stderr warnings."""
        antigravity_models = {'inherit', 'pro', 'flash', 'flash_lite'}
        claude_env = {
            'CLAUDE_CODE_SUBAGENT_MODEL_FORCE': 'sonnet',
            'CLAUDE_CODE_EFFORT_LEVEL': 'high',
            'CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH': '1',
        }
        code, out, err = self.run_ports('--host', 'antigravity', environ=claude_env)
        self.assertEqual((code, err), (0, ''), out)
        result = parse(out)
        models = self.section(result, 'model')
        self.assertEqual(list(models), list(MODEL_ROLES))
        for role, (value, source) in models.items():
            with self.subTest(role=role):
                self.assertIn(value, antigravity_models)
                self.assertEqual(source, 'core default')
        host_section = self.section(result, 'host')
        self.assertIn(host_section['subagent_resume'][0], ('true', 'false'))
        self.assertIn(host_section['nested_subagents'][0], ('true', 'false'))

        # Antigravity valid_model() rejects Claude's 'sonnet medium'
        self.write_profile('models.antigravity:', '  implement: sonnet medium')
        code, out, err = self.run_ports('--host', 'antigravity')
        self.assertEqual((code, out), (2, ''))
        self.assertIn('implement', err)

        # Valid Antigravity overrides succeed and follow MODEL_FALLBACKS
        self.write_profile('models.antigravity:', '  implement: pro', '  review: flash')
        code, out, err = self.run_ports('--host', 'antigravity')
        self.assertEqual((code, err), (0, ''), out)
        models = self.section(parse(out), 'model')
        self.assertEqual(models['implement'], ('pro', 'profile'))
        self.assertEqual(models['review'], ('flash', 'profile'))
        self.assertEqual(models['review_code'], ('flash', 'profile'))

    def test_antigravity_scopes_models_without_leaking_bare_models_and_supports_repo_override(self):
        """AC-9, D-4: bare models: aliases models.claude: and never leaks into antigravity; repo overrides
        support models.antigravity: without flagging it under repo unknown."""
        self.write_profile('models:', '  implement: sonnet medium', '  review: opus',
                           'models.antigravity:', '  explore: flash_lite')
        code, out, err = self.run_ports('--host', 'antigravity')
        self.assertEqual((code, err), (0, ''), out)
        models = self.section(parse(out), 'model')
        self.assertEqual(models['explore'], ('flash_lite', 'profile'))
        self.assertNotEqual(models['implement'][0], 'sonnet medium')
        self.assertEqual(models['implement'][1], 'core default')

        self.write_override('demo', 'models.antigravity:', '  explore: pro')
        code, out, err = self.run_ports('--host', 'antigravity')
        self.assertEqual((code, err), (0, ''), out)
        self.assertNotIn('repo unknown', out)
        self.assertEqual(self.section(parse(out), 'model')['explore'], ('pro', 'override'))

    def test_claude_host_aliases_bare_models_to_models_claude_and_merges_cleanly(self):
        """AC-9, D-4: under --host claude, bare models: aliases models.claude: and models.claude: merges over it."""
        self.write_profile('models:', '  explore: haiku', '  review: sonnet',
                           'models.claude:', '  review: opus high')
        code, out, err = self.run_ports('--host', 'claude')
        self.assertEqual((code, err), (0, ''), out)
        models = self.section(parse(out), 'model')
        self.assertEqual(models['explore'], ('haiku', 'profile'))
        self.assertEqual(models['review'], ('opus high', 'profile'))

        self.write_override('demo', 'models.claude:', '  explore: sonnet')
        code, out, err = self.run_ports('--host', 'claude')
        self.assertEqual((code, err), (0, ''), out)
        self.assertNotIn('repo unknown', out)
        self.assertEqual(self.section(parse(out), 'model')['explore'], ('sonnet', 'override'))

    def test_mixed_case_host_and_empty_model_keys_normalize_cleanly(self):
        """Mixed-case host names and empty/None inputs normalize to lowercase keys without malformed models.<key>."""
        self.assertEqual(ports.model_keys_for('Antigravity'), ('models.antigravity',))
        self.assertEqual(ports.model_keys_for('CODEX'), ('models.codex',))
        self.assertEqual(ports.model_keys_for('CURSOR'), ('models.generic', 'models.cursor'))
        self.assertEqual(ports.model_keys_for(''), ('models.generic',))
        self.assertEqual(ports.model_keys_for(None), ('models.generic',))

        self.write_profile(
            'models.antigravity:', '  explore: flash_lite',
            'models.generic:', '  explore: fast', '  implement: base medium',
            'models.codex:', '  implement: gpt-5-codex high',
            'models.cursor:', '  implement: cursor-1 high',
        )
        code, out, err = self.run_ports('--host', 'Antigravity')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.section(parse(out), 'model')['explore'], ('flash_lite', 'profile'))

        code, out, err = self.run_ports('--host', 'CODEX')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(self.section(parse(out), 'model')['implement'], ('gpt-5-codex high', 'profile'))

        code, out, err = self.run_ports('--host', 'CURSOR')
        self.assertEqual((code, err), (0, ''), out)
        models = self.section(parse(out), 'model')
        self.assertEqual(models['explore'], ('fast', 'profile'))
        self.assertEqual(models['implement'], ('cursor-1 high', 'profile'))

    def test_fallback_host_merges_host_models_over_models_generic(self):
        """A fallback host like --host cursor merges models.cursor: over models.generic: in profile and repo override."""
        self.write_profile(
            'models.generic:', '  explore: fast', '  implement: base medium',
            'models.cursor:', '  implement: cursor-1 high',
        )
        code, out, err = self.run_ports('--host', 'cursor')
        self.assertEqual((code, err), (0, ''), out)
        models = self.section(parse(out), 'model')
        self.assertEqual(models['explore'], ('fast', 'profile'))
        self.assertEqual(models['implement'], ('cursor-1 high', 'profile'))
        self.assertEqual(models['digest'], ('default', 'core default'))

        self.write_override('demo', 'models.cursor:', '  explore: cursor-mini')
        code, out, err = self.run_ports('--host', 'cursor')
        self.assertEqual((code, err), (0, ''), out)
        self.assertNotIn('repo unknown', out)
        models = self.section(parse(out), 'model')
        self.assertEqual(models['explore'], ('cursor-mini', 'override'))
        self.assertEqual(models['implement'], ('cursor-1 high', 'profile'))

    def test_antigravity_repo_override_supports_whole_key_and_per_role_none(self):
        """Repo override supports per-role none and whole-key models.antigravity: none resets."""
        self.write_profile('models.antigravity:', '  explore: flash_lite', '  implement: pro')
        self.write_override('demo', 'models.antigravity:', '  explore: none')
        code, out, err = self.run_ports('--host', 'antigravity')
        self.assertEqual((code, err), (0, ''), out)
        models = self.section(parse(out), 'model')
        self.assertEqual(models['explore'], ('flash', 'override'))
        self.assertEqual(models['implement'], ('pro', 'profile'))

        self.write_override('demo', 'models.antigravity: none')
        code, out, err = self.run_ports('--host', 'antigravity')
        self.assertEqual((code, err), (0, ''), out)
        models = self.section(parse(out), 'model')
        self.assertEqual(models['explore'], ('flash', 'override'))
        self.assertEqual(models['implement'], ('inherit', 'override'))

    def test_antigravity_repo_override_invalid_model_reports_file_and_key_label(self):
        """Invalid model in repo override under models.antigravity: exits 2 naming the override file and key."""
        self.write_override('demo', 'models.antigravity:', '  explore: sonnet medium')
        code, out, err = self.run_ports('--host', 'antigravity')
        self.assertEqual((code, out), (2, ''))
        self.assertIn('demo.md', err)
        self.assertIn('key models.antigravity', err)
        self.assertIn('explore', err)
        self.assertIn('inherit, pro, flash, flash_lite', err)


if __name__ == '__main__':
    unittest.main()
