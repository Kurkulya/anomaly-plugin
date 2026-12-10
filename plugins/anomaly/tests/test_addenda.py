"""The addenda owner (`anomaly_loop.addenda`): where a user's addenda file lives, the stamp of the
text it adds to, the tagged line and the cap. The routing and the `calibrate fix --addendum` command
are in test_calibrate.py.

Signatures this file pins:
  addendum_path(home, name, agent=False) -> Path
  stamp(target) -> str                       target: a skill folder or one agent file
  read_lines(path) -> list[str]              the lines of the file; [] when it is missing
  append_line(path, line, signature, stamp)  -> str, the tagged line it wrote; RecordError past the cap
  log_line(anomaly, line) -> None            appends `- <line>` under the anomaly's `## Addenda log`
  print_addenda(home, skill) -> None         prints to stdout the addenda of `skill` and of the agents it dispatches
  constants.SKILL_AGENTS                     dict: skill name -> the agent names it dispatches (D-39)
  constants.SKILL_PORT_AGENTS                dict: skill name -> {port name: the agent of its core default} (D-44)
"""
import contextlib
import dataclasses
import io
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from anomaly_loop import addenda, constants, hosts, ports, records
from anomaly_loop.hosts.base import PackagingSpec
from anomaly_loop.files import RecordError
from tests.fixtures import PLUGIN, context, write_experiment_anomaly, write_text


class AddendaCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.home = self.root / 'home'

    def skill(self, name='observe', root=None, **files):
        """A skill folder under `root` (default: self.root / 'plugin') holding these files (relative path -> text)."""
        folder = (root or self.root / 'plugin') / 'skills' / name
        for relative, text in (files or {'SKILL.md': '# observe\n'}).items():
            write_text(folder / relative, text)
        return folder


class PathTest(AddendaCase):
    def test_a_skill_addendum_is_one_file_under_home_and_an_agent_addendum_is_under_agents(self):
        self.assertEqual(constants.ADDENDA_DIR, 'addenda')
        self.assertEqual(addenda.addendum_path(self.home, 'observe'), self.home / 'addenda' / 'observe.md')
        self.assertEqual(addenda.addendum_path(self.home, 'facts', agent=True),
                         self.home / 'addenda' / 'agents' / 'facts.md')


class StampTest(AddendaCase):
    def test_a_stamp_is_8_hex_characters_and_the_same_for_the_same_text(self):
        folder = self.skill(**{'SKILL.md': '# observe\n', 'references/steps.md': 'one\n'})
        self.assertRegex(addenda.stamp(folder), r'[0-9a-f]{8}')
        self.assertEqual(addenda.stamp(folder), addenda.stamp(folder))

    def test_a_stamp_depends_on_relative_paths_so_a_copy_elsewhere_has_the_same_stamp(self):
        files = {'SKILL.md': '# observe\n', 'references/steps.md': 'one\n'}
        self.assertEqual(addenda.stamp(self.skill(**files)),
                         addenda.stamp(self.skill(root=self.root / 'copy', **files)))

    def test_a_stamp_changes_when_one_byte_of_a_file_changes(self):
        folder = self.skill(**{'SKILL.md': '# observe\n', 'references/steps.md': 'one\n'})
        before = addenda.stamp(folder)
        write_text(folder / 'references' / 'steps.md', 'One\n')
        self.assertNotEqual(addenda.stamp(folder), before)

    def test_a_stamp_changes_when_a_file_is_added_or_renamed(self):
        folder = self.skill(**{'SKILL.md': '# observe\n', 'steps.md': 'one\n'})
        before = addenda.stamp(folder)
        write_text(folder / 'more.md', 'two\n')
        added = addenda.stamp(folder)
        self.assertNotEqual(added, before)
        (folder / 'more.md').rename(folder / 'other.md')
        self.assertNotEqual(addenda.stamp(folder), added)

    def test_the_stamp_of_an_agent_file_changes_with_its_bytes(self):
        agent = self.root / 'plugin' / 'agents' / 'facts.md'
        write_text(agent, 'You answer questions.\n')
        before = addenda.stamp(agent)
        self.assertRegex(before, r'[0-9a-f]{8}')
        write_text(agent, 'You answer question.\n')
        self.assertNotEqual(addenda.stamp(agent), before)


class AppendTest(AddendaCase):
    def setUp(self):
        super().setUp()
        self.path = addenda.addendum_path(self.home, 'observe')

    def test_a_line_is_written_with_its_experiment_and_stamp_and_read_back(self):
        written = addenda.append_line(self.path, 'Ask which repo before logging.', 'slow-check', '0a1b2c3d')
        self.assertEqual(written, 'Ask which repo before logging. [exp: slow-check · 0a1b2c3d]')
        self.assertEqual(self.path.read_text(encoding='utf-8'), written + '\n')
        addenda.append_line(self.path, 'Name the skill in the note.', 'late-note', '0a1b2c3d')
        self.assertEqual(addenda.read_lines(self.path), [
            'Ask which repo before logging. [exp: slow-check · 0a1b2c3d]',
            'Name the skill in the note. [exp: late-note · 0a1b2c3d]'])

    def test_a_missing_file_has_no_lines_and_the_first_line_creates_its_folders(self):
        self.assertEqual(addenda.read_lines(self.path), [])
        agent = addenda.addendum_path(self.home, 'facts', agent=True)
        addenda.append_line(agent, 'Cite the line.', 'vague-answer', '0a1b2c3d')
        self.assertEqual(addenda.read_lines(agent), ['Cite the line. [exp: vague-answer · 0a1b2c3d]'])

    def test_a_second_line_of_the_same_experiment_is_refused_and_another_experiment_is_accepted(self):
        addenda.append_line(self.path, 'Ask which repo before logging.', 'slow-check', '0a1b2c3d')
        before = self.path.read_bytes()
        with self.assertRaises(RecordError) as refused:
            addenda.append_line(self.path, 'Name the skill in the note.', 'slow-check', '0a1b2c3d')
        self.assertIn('slow-check', str(refused.exception))
        self.assertIn('observe.md', str(refused.exception))
        self.assertRegex(str(refused.exception), r'(?i)remove')   # how to clear the old line
        self.assertEqual(self.path.read_bytes(), before)
        addenda.append_line(self.path, 'Name the skill in the note.', 'slow', '0a1b2c3d')   # a prefix is another experiment
        self.assertEqual(len(addenda.read_lines(self.path)), 2)
        quoted = addenda.addendum_path(self.home, 'review')   # the tag start in a line's text, with no valid tag
        write_text(quoted, 'Quote [exp: slow-check · as written.\n')
        addenda.append_line(quoted, 'Name the skill in the note.', 'slow-check', '0a1b2c3d')
        self.assertEqual(len(addenda.read_lines(quoted)), 2)

    def test_a_sixth_line_is_refused_naming_the_file_and_the_cap_and_the_file_is_unchanged(self):
        self.assertEqual(constants.ADDENDA_MAX_LINES, 5)
        for number in range(constants.ADDENDA_MAX_LINES):
            addenda.append_line(self.path, f'Rule number {number}.', f'sig-{number}', '0a1b2c3d')
        before = self.path.read_bytes()
        with self.assertRaises(RecordError) as refused:
            addenda.append_line(self.path, 'One rule too many.', 'sig-5', '0a1b2c3d')
        self.assertIn('observe.md', str(refused.exception))
        self.assertRegex(str(refused.exception), rf'\b{constants.ADDENDA_MAX_LINES}\b')
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(len(addenda.read_lines(self.path)), constants.ADDENDA_MAX_LINES)


class LogTest(unittest.TestCase):
    def test_a_log_line_goes_last_in_the_existing_addenda_log_whatever_the_heading_case_and_no_other_section(self):
        anomaly = records.Anomaly(signature='slow-check', sections=[
            ('addenda log', '- dropped 2026-10-01 · first'), ('Merged', 'Merged into other on 2026-10-02.')])
        addenda.log_line(anomaly, 'dropped 2026-10-04 · second')
        self.assertEqual(anomaly.sections, [
            ('addenda log', '- dropped 2026-10-01 · first\n- dropped 2026-10-04 · second'),
            ('Merged', 'Merged into other on 2026-10-02.')])


class PrintTest(AddendaCase):
    """AC-11, AC-14, AC-15, D-15, D-39: what `print_addenda` writes; where each skill's call places it is in the
    tests of those commands."""
    HEADER = 'Extra rules for {skill}. They add or narrow; the core rules and invariants win on a clash.'
    HAND_OVER = 'add these lines to the brief of `anomaly:{agent}`'

    def printed(self, skill):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            addenda.print_addenda(self.home, skill)
        return out.getvalue()

    def add(self, name, rule, agent=False):
        """A line in the addenda file of `name`, with the experiment its tag names on record (D-19, D-48)."""
        addenda.append_line(addenda.addendum_path(self.home, name, agent=agent), rule, f'sig-{name}', '0a1b2c3d')
        write_experiment_anomaly(self.home, f'sig-{name}')

    def test_a_line_whose_experiment_is_not_recorded_is_not_printed_and_a_recorded_one_is(self):
        """AC-22, D-19."""
        self.add('observe', 'Ask which repo before logging.')
        addenda.append_line(addenda.addendum_path(self.home, 'observe'), 'A rule with no record.', 'no-record',
                            '0a1b2c3d')
        out = self.printed('observe')
        self.assertIn('Ask which repo before logging.', out)
        self.assertNotIn('A rule with no record.', out)

    def test_at_most_5_lines_of_one_file_are_printed(self):
        """AC-22, D-19: the cap of 5 applies on read too, for a file written past it by hand."""
        rules = [f'Rule number {number}.' for number in range(constants.ADDENDA_MAX_LINES + 1)]
        write_text(addenda.addendum_path(self.home, 'observe'),
                   ''.join(f'{rule} [exp: sig-{number} · 0a1b2c3d]\n' for number, rule in enumerate(rules)))
        for number in range(len(rules)):
            write_experiment_anomaly(self.home, f'sig-{number}')
        out = self.printed('observe')
        self.assertEqual(sum(rule in out for rule in rules), constants.ADDENDA_MAX_LINES, out)

    def test_anomaly_records_that_cannot_be_read_are_one_warning_and_no_tagged_line_is_printed(self):
        self.add('assess', 'Name the source first.')
        self.add('digest', 'Keep the digest under 100 words.', agent=True)
        folder = self.home / constants.ANOMALIES_DIR
        (folder / 'bad-record.md').write_bytes(b'---\nsignature: caf\xe9\n---\n')
        out = self.printed('assess')
        self.assertNotIn('Name the source first.', out)
        self.assertNotIn('Keep the digest under 100 words.', out)
        self.assertEqual(sum(line.startswith('warning: ') for line in out.splitlines()), 1, out)

    def test_a_skill_addendum_is_printed_under_the_core_wins_header(self):
        self.add('observe', 'Ask which repo before logging.')
        lines = self.printed('observe').splitlines()
        header = next(at for at, line in enumerate(lines) if self.HEADER.format(skill='observe') in line)
        rule = next(at for at, line in enumerate(lines) if 'Ask which repo before logging.' in line)
        self.assertLess(header, rule)

    def test_each_agent_the_skill_dispatches_is_printed_under_its_hand_over_line_and_no_other_agent(self):
        self.add('assess', 'Name the source first.')
        self.add('digest', 'Keep the digest under 100 words.', agent=True)
        self.add('facts', 'Cite the line.', agent=True)   # `assess` does not dispatch facts (D-39)
        lines = self.printed('assess').splitlines()
        hand_over = next(at for at, line in enumerate(lines) if self.HAND_OVER.format(agent='digest') in line)
        rule = next(at for at, line in enumerate(lines) if 'Keep the digest under 100 words.' in line)
        self.assertLess(hand_over, rule)
        self.assertFalse(any('Cite the line.' in line or 'anomaly:facts' in line for line in lines), lines)

    def test_each_skill_in_the_table_names_each_of_its_agents_in_its_own_files(self):
        """D-39: the table follows the skills; a skill that stops dispatching an agent fails here. A skill that
        dispatches an agent through a port (SKILL_PORT_AGENTS, D-44) does not name it: the port's core default does."""
        for skill, agents in constants.SKILL_AGENTS.items():
            texts = [path.read_text(encoding='utf-8') for path in (PLUGIN / 'skills' / skill).rglob('*')
                     if path.is_file()]
            for agent in agents:
                with self.subTest(skill=skill, agent=agent):
                    self.assertTrue(any(re.search(rf'anomaly:{agent}\b', text) for text in texts))
        for skill, port_agents in constants.SKILL_PORT_AGENTS.items():
            for port, agent in port_agents.items():
                with self.subTest(skill=skill, port=port, agent=agent):
                    self.assertTrue(any(re.search(rf'anomaly:{agent}\b', item) for item in ports.core_default(port)))

    def test_conduct_prints_the_runner_addendum(self):
        """D-44 Amended 2026-10-24."""
        self.add('runner', 'Hand back the branch tip.', agent=True)
        out = self.printed('conduct')
        self.assertIn(self.HAND_OVER.format(agent='runner'), out)
        self.assertIn('Hand back the branch tip.', out)

    def test_build_prints_the_implement_addendum_while_the_implementer_port_is_its_core_default(self):
        """D-44 Amended 2026-10-24: no profile, so the implementer port is its core default."""
        self.add('implement', 'Run the red test first.', agent=True)
        out = self.printed('build')
        self.assertIn(self.HAND_OVER.format(agent='implement'), out)
        self.assertIn('Run the red test first.', out)

    def test_build_prints_no_implement_addendum_when_the_implementer_port_or_one_stack_line_of_it_is_replaced(self):
        """D-44 Amended 2026-10-24: a profile adapter replaces the port, so its agent is not `anomaly:implement`. A
        stack the profile names runs its own agent, so `anomaly:implement` may not be the implementer either."""
        self.add('implement', 'Run the red test first.', agent=True)
        for case, profile in (('port_replaced', '---\nimplementers: some-agent\n---\n'),
                              ('one_stack_line_replaced', '---\nimplementers:\n  stack-a: some-agent\n---\n')):
            with self.subTest(case=case):
                write_text(self.home / constants.PROFILE_FILE, profile)
                self.assertEqual(self.printed('build'), '')

    def test_review_prints_no_security_addendum_and_one_note_when_a_reviewers_security_line_names_an_agent(self):
        """The code addendum always prints (combined mode runs the core code agent), even with a `code` lens line."""
        for agent in ('code', 'security', 'feature'):
            self.add(agent, f'Rule of {agent}.', agent=True)
        write_text(self.home / constants.PROFILE_FILE, '---\nreviewers:\n  code: org-code\n  security: org-sec\n---\n')
        out = self.printed('review')
        self.assertIn('Rule of feature.', out)
        self.assertIn('Rule of code.', out)
        self.assertNotIn('Rule of security.', out)
        self.assertEqual(out.count('note: the security addendum is not printed: reviewers.security names org-sec'), 1, out)

    def test_review_prints_nothing_for_a_reviewers_security_line_when_no_addenda_file_holds_lines(self):
        write_text(self.home / constants.PROFILE_FILE, '---\nreviewers:\n  security: org-sec\n---\n')
        self.assertEqual(self.printed('review'), '')

    def test_review_prints_every_addendum_and_no_note_or_warning_when_the_ports_cannot_be_read(self):
        """D-11: an override file that is not UTF-8; the review skill prints as it did before lens lines."""
        for agent in ('code', 'security', 'feature'):
            self.add(agent, f'Rule of {agent}.', agent=True)
        override = ports.resolve(self.home).layer.override_path
        override.parent.mkdir(parents=True)
        override.write_bytes(b'\xe9\n')
        out = self.printed('review')
        for agent in ('code', 'security', 'feature'):
            self.assertIn(f'Rule of {agent}.', out)
        self.assertNotIn('note:', out)
        self.assertNotIn('warning:', out)

    def test_ports_that_cannot_be_read_are_one_warning_line_and_not_a_stop(self):
        """An override file that is not UTF-8: build's port agents are skipped with one warning naming both ports."""
        self.add('implement', 'Run the red test first.', agent=True)
        override = ports.resolve(self.home).layer.override_path
        override.parent.mkdir(parents=True)
        override.write_bytes(b'\xe9\n')
        lines = self.printed('build').splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], r'^warning: .*implementer.*test_writer.*not UTF-8')

    def test_a_line_without_the_experiment_tag_is_not_printed_and_one_warning_names_the_file(self):
        self.add('observe', 'Ask which repo before logging.')
        path = addenda.addendum_path(self.home, 'observe')
        write_text(path, path.read_text(encoding='utf-8') + 'A rule with no tag.\n')
        out = self.printed('observe')
        self.assertIn('Ask which repo before logging.', out)
        self.assertNotIn('A rule with no tag.', out)
        warnings = [line for line in out.splitlines() if line.startswith('warning:')]
        self.assertEqual(len(warnings), 1, out)
        self.assertIn('observe.md', warnings[0])

    def test_a_file_that_cannot_be_read_is_one_warning_line_and_not_a_stop(self):
        for case, make in (('not-utf8', lambda path: path.write_bytes(b'\xe9\n')), ('folder', Path.mkdir)):
            with self.subTest(case):
                self.home = self.root / case
                path = addenda.addendum_path(self.home, 'observe')
                path.parent.mkdir(parents=True)
                make(path)
                lines = self.printed('observe').splitlines()
                self.assertEqual(len(lines), 1, lines)
                self.assertRegex(lines[0], r'^warning: .*observe\.md: not read \(.+\)$')

    def test_with_no_addenda_file_nothing_is_printed(self):
        self.assertEqual(self.printed('review'), '')

    def test_a_skill_that_takes_no_addenda_prints_none_even_with_a_file(self):
        """D-25 Amended: `worklog start <key> measure` must not print a measure.md."""
        self.add('measure', 'A rule for measure.')
        self.assertEqual(self.printed('measure'), '')


class ExtraSkillDirsTest(AddendaCase):
    """Fix 4: host `extra_skills_dirs` (a fixture host's `hosts/demo/skills`) resolve via `hosts.extra_skill_dirs`."""

    def test_extra_skill_dirs_and_extra_lookup_in_unit_of_plugin_part_and_rechecks(self):
        plugin = self.root / 'plugin'
        extra_dir = plugin / 'hosts' / 'demo' / 'skills' / 'extra'
        write_text(extra_dir / 'SKILL.md', '# extra\n')
        spec = PackagingSpec(skills_dir='.demo/skills', agents_dir='.demo/agents',
                             extra_skills_dirs=('hosts/demo/skills',))
        demo_host = dataclasses.replace(hosts.HOSTS['antigravity'], packaging=spec)
        patcher = mock.patch.dict(hosts.HOSTS, {'demo': demo_host})
        patcher.start()
        self.addCleanup(patcher.stop)

        self.assertEqual(hosts.extra_skill_dirs(plugin), (plugin / 'hosts' / 'demo' / 'skills',))
        self.assertEqual(addenda.unit_of(plugin, 'extra', False), extra_dir)
        self.assertEqual(addenda.unit_of(plugin, 'missing-skill', False), plugin / 'skills' / 'missing-skill')

        ctx = context(self.home, plugin_root=plugin)
        by_name = addenda.plugin_part(ctx, 'plugin:extra', None)
        self.assertEqual(by_name, addenda.PluginPart('extra', False, extra_dir))
        by_path = addenda.plugin_part(ctx, 'hosts/demo/skills/extra/SKILL.md', None)
        self.assertEqual(by_path, addenda.PluginPart('extra', False, extra_dir))
        by_abs = addenda.plugin_part(ctx, str(extra_dir / 'SKILL.md'), None)
        self.assertEqual(by_abs, addenda.PluginPart('extra', False, extra_dir))

        stamp_before = addenda.stamp(extra_dir)
        addenda.append_line(addenda.addendum_path(self.home, 'extra'), 'Check window layout.', 'extra-sig', stamp_before)
        self.assertEqual(addenda.scan_rechecks(self.home, plugin), ())
        write_text(extra_dir / 'SKILL.md', '# extra\nupdated\n')
        rechecks = addenda.scan_rechecks(self.home, plugin)
        self.assertEqual(len(rechecks), 1)
        self.assertIn('changed', rechecks[0].note)


if __name__ == '__main__':
    unittest.main()
