import errno
import os
import re
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest import mock

from anomaly_loop import constants, denied, frontmatter, ports, profile
from tests.fixtures import GitFixture, posix_terminal, run_cli, write_text

FULL = r"""---
# comment lines are ignored
tracker: local markdown files
glossary_file: CONTEXT.md
ticket_key: PRJ\d+
branch_pattern: <type>/<key>/<slug>
commit_style: <type>(<key>): <summary>
implementers:
  stack-a: agent-one
  stack-b: agent-two
mr_tool: some-skill
verify_ui: some-checker
issue_source: a tracker, read-only
---

Free text below the frontmatter is ignored.
"""


class ParseTest(unittest.TestCase):
    def test_reads_key_value_lines_and_ignores_comments_and_body(self):
        values = profile.parse_profile(FULL)
        self.assertEqual(values['tracker'], 'local markdown files')
        self.assertEqual(values['commit_style'], '<type>(<key>): <summary>')
        self.assertEqual(values['ticket_key'], r'PRJ\d+')
        self.assertNotIn('Free', ' '.join(values))

    def test_indented_lines_continue_the_previous_key(self):
        values = profile.parse_profile(FULL)
        self.assertEqual(values['implementers'], 'stack-a: agent-one\nstack-b: agent-two')

    def test_text_without_frontmatter_has_no_keys(self):
        self.assertEqual(profile.parse_profile('tracker: x\n'), {})
        self.assertEqual(profile.parse_profile(''), {})

    def test_unclosed_frontmatter_has_no_keys(self):
        self.assertEqual(profile.parse_profile('---\ntracker: x\n'), {})

    def test_one_pair_of_matching_outer_quotes_is_removed(self):
        text = '\n'.join(['---', 'a: "x y"', r"b: 'PRJ\d+'", "c: \"x'", 'd: "', 'e: ""', '---'])
        values = profile.parse_profile(text)
        self.assertEqual(values['a'], 'x y')
        self.assertEqual(values['b'], r'PRJ\d+')
        self.assertEqual(values['c'], "\"x'")
        self.assertEqual(values['d'], '"')
        self.assertEqual(values['e'], '')

    def test_crlf_line_endings_are_accepted(self):
        values = profile.parse_profile(FULL.replace('\n', '\r\n'))
        self.assertEqual(values['mr_tool'], 'some-skill')


class LoadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def write(self, text):
        (self.home / 'profile.md').write_text(text, encoding='utf-8', newline='\n')

    def test_complete_profile_has_no_missing_keys_and_no_message(self):
        self.write(FULL)
        loaded = profile.load_profile(self.home)
        self.assertTrue(loaded.exists)
        self.assertEqual(loaded.missing, [])
        self.assertIsNone(profile.missing_message(loaded))

    def test_missing_and_blank_keys_are_listed_in_template_order_in_one_line(self):
        self.write('---\ntracker: x\nglossary_file:\nmr_tool: y\n---\n')
        loaded = profile.load_profile(self.home)
        self.assertEqual(loaded.missing, ['glossary_file', 'ticket_key', 'branch_pattern', 'commit_style',
                                          'implementers', 'verify_ui', 'issue_source'])
        message = profile.missing_message(loaded)
        self.assertEqual(len(message.splitlines()), 1)
        self.assertTrue(message.startswith('profile: '))
        self.assertIn('glossary_file, ticket_key', message)
        self.assertNotIn('tracker,', message)
        self.assertIn('/anomaly:setup', message)   # AC-9, D-27

    def test_a_required_key_that_only_an_override_file_sets_is_still_named_missing(self):
        """AC-22 (D-8): the override value is read by `ports.resolve`, but never satisfies the profile's check."""
        self.write('---\ntracker: x\nglossary_file: CONTEXT.md\nticket_key: PRJ\\d+\nbranch_pattern: b\n'
                   'commit_style: c\nimplementers: i\nverify_ui: v\nissue_source: s\n---\n')
        folder = self.home / 'demo'
        folder.mkdir()
        (self.home / 'repos').mkdir()
        (self.home / 'repos' / 'demo.md').write_text('---\nmr_tool: override-mr\n---\n', encoding='utf-8', newline='\n')
        resolution = ports.resolve(self.home, folder)
        self.assertEqual(ports.port(resolution, 'mr').value, 'override-mr')   # the override is read ...
        loaded = profile.load_profile(self.home)
        self.assertEqual(loaded.missing, ['mr_tool'])   # ... and the profile is still incomplete
        self.assertIn('missing keys: mr_tool', profile.missing_message(loaded))

    def test_absent_file_reports_every_key_and_the_expected_path(self):
        loaded = profile.load_profile(self.home)
        self.assertFalse(loaded.exists)
        self.assertEqual(loaded.missing, list(profile.PROFILE_KEYS))
        message = profile.missing_message(loaded)
        self.assertEqual(len(message.splitlines()), 1)
        self.assertIn(str(self.home / 'profile.md'), message)
        for key in profile.PROFILE_KEYS:
            self.assertIn(key, message)

    def test_optional_build_skills_is_never_reported_missing(self):
        self.write(FULL)
        self.assertNotIn('build_skills', profile.load_profile(self.home).missing)
        self.assertNotIn('build_skills', profile.PROFILE_KEYS)
        self.assertIn('build_skills', profile.OPTIONAL_KEYS)

    def test_optional_prompt_excerpts_is_accepted_and_never_reported_missing(self):
        """AC-19, D-43."""
        self.write(FULL)
        self.assertIn('prompt_excerpts', profile.OPTIONAL_KEYS)
        self.assertNotIn('prompt_excerpts', profile.PROFILE_KEYS)
        self.assertNotIn('prompt_excerpts', profile.load_profile(self.home).missing)

    def test_optional_finding_text_defaults_to_off_and_the_template_holds_its_commented_line(self):
        self.assertIn('finding_text', profile.OPTIONAL_KEYS)
        self.assertEqual(profile.KEY_CARDS['finding_text'].default, 'off')
        template = Path(__file__).resolve().parent.parent / 'templates' / 'profile.md'
        self.assertIn('# finding_text: on', template.read_text(encoding='utf-8').splitlines())

    def test_the_finding_text_reader_is_true_only_for_on(self):
        for line, expected in (('finding_text: on', True), ('finding_text: off', False), ('', False),
                               ('finding_text: <on or off>', False), ('finding_text: ON', False)):
            with self.subTest(line=line):
                self.write(FULL.replace('\n---\n', f'\n{line}\n---\n', 1) if line else FULL)
                self.assertEqual(profile.finding_text(profile.load_profile(self.home)), expected)

    def test_shipped_template_copied_unchanged_is_not_complete(self):
        template = Path(__file__).resolve().parent.parent / 'templates' / 'profile.md'
        shutil.copy(template, self.home / 'profile.md')
        loaded = profile.load_profile(self.home)
        self.assertEqual(loaded.missing, ['implementers', 'mr_tool', 'verify_ui', 'issue_source'])
        self.assertEqual(loaded.invalid, [])
        self.assertEqual(profile.ticket_key_pattern(loaded).pattern, constants.DEFAULT_TICKET_KEY)

    def test_placeholder_values_count_as_missing(self):
        self.write('\n'.join([
            '---', 'tracker: <where>', 'glossary_file: CONTEXT.md', 'mr_tool: <skill or command>',
            'implementers:', '  a: <agent id>', '  b: <agent id>', 'verify_ui: do <this> now',
            'issue_source:', '  a: <x>', '  b: real-agent', '---']))
        missing = profile.load_profile(self.home).missing
        for key in ('tracker', 'mr_tool', 'implementers'):
            self.assertIn(key, missing)
        for key in ('glossary_file', 'verify_ui', 'issue_source'):
            self.assertNotIn(key, missing)

    def test_utf8_bom_does_not_empty_the_profile(self):
        (self.home / 'profile.md').write_bytes(b'\xef\xbb\xbf' + FULL.encode('utf-8'))
        loaded = profile.load_profile(self.home)
        self.assertEqual(loaded.missing, [])
        self.assertEqual(loaded.values['tracker'], 'local markdown files')

    def test_a_profile_that_is_not_utf8_reads_as_empty_and_the_line_says_why(self):
        (self.home / 'profile.md').write_bytes(b'---\ntracker: caf\xe9\n---\n')
        loaded = profile.load_profile(self.home)
        self.assertEqual(loaded.missing, list(profile.PROFILE_KEYS))
        message = profile.missing_message(loaded)
        self.assertEqual(len(message.splitlines()), 1)
        self.assertTrue(message.startswith(f'profile: {self.home / "profile.md"}: not UTF-8 text'), message)
        self.assertIn('read as empty', message)
        self.assertIn('missing keys: tracker', message)

    def test_nine_required_keys(self):
        self.assertEqual(len(profile.PROFILE_KEYS), 9)

    def test_the_key_card_table_has_one_entry_per_profile_key_and_no_other(self):
        """AC-13 (D-9, D-22): a key rule, never a wording pin."""
        table = profile.KEY_CARDS
        self.assertEqual(set(table), set(profile.PROFILE_KEYS) | set(profile.OPTIONAL_KEYS))
        self.assertEqual(len(table), len(profile.PROFILE_KEYS) + len(profile.OPTIONAL_KEYS))

    def test_the_reviewers_key_card_says_a_lens_line_replaces_the_plugin_reviewer(self):
        """AC-17 (lens-adapters ticket 01): the card text names the line shape, both lenses and the two meanings."""
        card = profile.KEY_CARDS['reviewers']
        text = ' '.join((card.meaning, card.what, card.format, card.values))
        for token in ('<lens>: <agent>', 'code', 'security', 'replace', 'added'):
            self.assertIn(token, text)

    def test_the_reference_source_key_is_optional_and_its_card_names_claude_design_as_an_example_value(self):
        self.assertIn('reference_source', profile.OPTIONAL_KEYS)
        self.assertNotIn('reference_source', profile.PROFILE_KEYS)
        card = profile.KEY_CARDS['reference_source']
        self.assertIn('claude-design', ' '.join((card.meaning, card.what, card.format, card.values)))

    def test_all_five_host_model_keys_are_optional_and_listed_in_template(self):
        host_keys = ('models.claude', 'models.antigravity', 'models.codex', 'models.cursor', 'models.generic')
        for key in host_keys:
            self.assertIn(key, profile.OPTIONAL_KEYS)
            self.assertNotIn(key, profile.PROFILE_KEYS)
        template_text = (Path(__file__).resolve().parent.parent / 'templates' / 'profile.md').read_text(encoding='utf-8')
        for host in ('claude', 'antigravity', 'codex', 'cursor', 'generic'):
            self.assertIn(host, template_text)


class TicketKeyTest(unittest.TestCase):
    def pattern(self, text):
        return profile.ticket_key_pattern(profile.Profile(values=profile.parse_profile(text), exists=True))

    def test_default_is_the_generic_shape(self):
        pattern = profile.ticket_key_pattern(profile.Profile(values={}, exists=False))
        self.assertEqual(pattern.findall('feat/ABC-123/x and XY9-7'), ['ABC-123', 'XY9-7'])
        self.assertEqual(pattern.pattern, constants.DEFAULT_TICKET_KEY)

    def test_profile_value_overrides_the_default(self):
        pattern = self.pattern('---\nticket_key: PRJ\\d+\n---\n')
        self.assertIsInstance(pattern, re.Pattern)
        self.assertEqual(pattern.findall('feat/PRJ42/ABC-12'), ['PRJ42'])

    def test_quoted_value_matches_like_the_unquoted_pattern(self):
        pattern = self.pattern('---\nticket_key: "PRJ\\d+"\n---\n')
        self.assertEqual(pattern.findall('feat/PRJ42/x'), ['PRJ42'])

    def test_placeholder_or_blank_value_falls_back_to_default(self):
        for case, text in (('placeholder', '---\nticket_key: <regex>\n---\n'), ('blank', '---\nticket_key:\n---\n')):
            with self.subTest(case=case):
                self.assertEqual(self.pattern(text).pattern, constants.DEFAULT_TICKET_KEY)

    def test_invalid_pattern_falls_back_to_default_and_is_reported(self):
        loaded = profile.Profile(values=profile.parse_profile('---\nticket_key: [oops\n---\n'), exists=True)
        self.assertEqual(profile.ticket_key_pattern(loaded).pattern, constants.DEFAULT_TICKET_KEY)
        self.assertIn('ticket_key', profile.missing_message(loaded))


class BuildSkillsTest(unittest.TestCase):
    def skills(self, text):
        return profile.build_skills(profile.Profile(values=profile.parse_profile(text), exists=True))

    def test_default_is_the_constant_without_a_profile_or_a_key(self):
        self.assertEqual(profile.build_skills(profile.Profile(values={}, exists=False)), constants.BUILD_SKILLS)
        self.assertEqual(self.skills('---\ntracker: x\n---\n'), constants.BUILD_SKILLS)

    def test_a_comma_list_overrides_the_default(self):
        self.assertEqual(self.skills('---\nbuild_skills: alpha, beta ,gamma\n---\n'),
                         ('alpha', 'beta', 'gamma'))

    def test_a_line_list_overrides_the_default_with_or_without_dashes(self):
        self.assertEqual(self.skills('---\nbuild_skills:\n  alpha\n  - beta\n---\n'), ('alpha', 'beta'))

    def test_a_slash_in_front_of_a_name_is_dropped_and_a_qualified_name_is_kept(self):
        self.assertEqual(self.skills('---\nbuild_skills: /alpha, pack:beta\n---\n'), ('alpha', 'pack:beta'))

    def test_one_pair_of_square_brackets_around_the_list_is_dropped(self):
        self.assertEqual(self.skills('---\nbuild_skills: [alpha, beta]\n---\n'), ('alpha', 'beta'))
        self.assertEqual(self.skills('---\nbuild_skills: [ /alpha ]\n---\n'), ('alpha',))

    def test_blank_and_placeholder_values_are_not_set(self):
        for text in ('build_skills:', 'build_skills: ,  ,', 'build_skills: []', 'build_skills: <skill-a>',
                     'build_skills:\n  <skill-a>\n  <skill-b>'):
            with self.subTest(text=text):
                self.assertEqual(self.skills(f'---\n{text}\n---\n'), constants.BUILD_SKILLS)

    def test_the_shipped_template_sets_no_build_skills(self):
        template = Path(profile.__file__).resolve().parent.parent / 'templates' / 'profile.md'
        self.assertEqual(self.skills(template.read_text(encoding='utf-8')), ())


class IsSetTest(unittest.TestCase):
    def test_absent_blank_and_placeholder_values_are_not_set(self):
        for value in (None, '', '<agent id>', 'stack-a: <agent id>\nstack-b: <agent id>'):
            with self.subTest(value=value):
                self.assertFalse(profile.is_set(value))

    def test_a_real_value_is_set_even_with_a_placeholder_inside(self):
        for value in ('agent-one', 'do <this> now', 'stack-a: <agent id>\nstack-b: real-agent'):
            with self.subTest(value=value):
                self.assertTrue(profile.is_set(value))


class ProfileSetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.path = self.home / 'profile.md'

    def set(self, key, value):
        return run_cli('profile', 'set', key, value, '--home', self.home.as_posix())

    def test_set_writes_one_key_creating_the_file_from_the_template_and_keeping_its_comments(self):
        """AC-7, D-29."""
        template = (Path(__file__).resolve().parent.parent / 'templates' / 'profile.md').read_text(encoding='utf-8')
        code, _, err = self.set('tracker', 'a board in the tool')
        self.assertEqual((code, err), (0, ''))
        loaded = profile.load_profile(self.home)
        self.assertEqual(loaded.values['tracker'], 'a board in the tool')
        self.assertEqual(loaded.values['glossary_file'], 'CONTEXT.md')   # the other keys stay as the template has them
        text = self.path.read_text(encoding='utf-8')
        for comment in (line for line in template.splitlines() if line.startswith('#')):
            self.assertIn(comment, text)
        code, _, _ = self.set('mr_tool', 'gh')
        self.assertEqual(code, 0)
        loaded = profile.load_profile(self.home)
        self.assertEqual((loaded.values['tracker'], loaded.values['mr_tool']), ('a board in the tool', 'gh'))
        self.assertIn('# How branches are named.', self.path.read_text(encoding='utf-8'))

    def test_a_denied_write_prints_the_terminal_line_and_any_other_write_error_is_refused(self):
        """AC-26, AC-27 (D-17): errno 1, 13 and 30 are a denial; errno 28 is an ordinary error."""
        for number in (errno.EPERM, errno.EACCES, errno.EROFS, errno.ENOSPC):
            with self.subTest(errno=number), posix_terminal(), \
                    mock.patch('pathlib.Path.write_bytes', side_effect=OSError(number, 'no')):
                code, out, err = self.set('tracker', 'a board')
                python, entry = denied.sys.executable, str(denied.ENTRY)
            self.assertFalse(self.path.exists())
            if number == errno.ENOSPC:
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith('anomaly: '), err)
                self.assertNotIn('run in your own terminal:', out)
            else:
                self.assertEqual((code, err), (0, ''))
                line = next(l for l in out.splitlines() if l.startswith('run in your own terminal: '))
                argv = ['profile', 'set', 'tracker', 'a board', '--home', self.home.as_posix()]
                quoted = 'cd /home/u/work/app && ' + shlex.join([python, entry, *argv])
                self.assertEqual(line, denied.PREFIX + quoted)

    def test_on_posix_the_terminal_line_quotes_a_current_folder_with_a_space(self):
        """AC-7 (D-3): the folder is shlex-quoted after `cd`."""
        with posix_terminal('/home/u/my work'), mock.patch('pathlib.Path.write_bytes', side_effect=OSError(errno.EACCES, 'no')):
            code, out, err = self.set('tracker', 'a board')
        self.assertEqual((code, err), (0, ''))
        self.assertTrue(out.startswith(denied.PREFIX + "cd '/home/u/my work' && "), out)
        self.assertNotIn('note:', out)   # a one-line command has no line-count note

    def test_on_windows_a_denied_write_is_an_error_and_prints_no_terminal_line(self):
        """AC-6 (D-2): Windows has no sandbox, so errno 1, 13 and 30 keep `anomaly: <message>` and exit 2."""
        for number in (errno.EPERM, errno.EACCES, errno.EROFS):
            with self.subTest(errno=number), mock.patch('sys.platform', 'win32'), \
                    mock.patch('pathlib.Path.write_bytes', side_effect=OSError(number, 'no')):
                code, out, err = self.set('tracker', 'a board')
            self.assertEqual(code, 2)
            self.assertTrue(err.startswith('anomaly: '), err)
            self.assertNotIn('run in your own terminal:', out)

    def test_on_posix_a_denied_write_with_a_quote_or_backslash_in_an_argument_is_an_error_and_prints_no_terminal_line(self):
        """AC-8 (D-9): `shlex.join` quoting is not safe in fish, so an ASCII `'` or `\\` is refused."""
        for value in ("it's", 'a\\b'):
            with self.subTest(value=value), posix_terminal(), \
                    mock.patch('pathlib.Path.write_bytes', side_effect=OSError(errno.EACCES, 'no')):
                code, out, err = self.set('tracker', value)
            self.assertEqual(code, 2)
            self.assertTrue(err.startswith('anomaly: '), err)
            self.assertNotIn('run in your own terminal:', out)

    def test_on_posix_a_denied_write_with_a_quote_or_backslash_in_the_current_folder_is_an_error_and_prints_no_terminal_line(self):
        """AC-8 (D-9 Amended): the folder that the `cd` prefix quotes gets the same refusal."""
        for folder in ("/home/o'x", '/home/a\\b'):
            with self.subTest(folder=folder), posix_terminal(folder), \
                    mock.patch('pathlib.Path.write_bytes', side_effect=OSError(errno.EACCES, 'no')):
                code, out, err = self.set('tracker', 'a board')
            self.assertEqual(code, 2)
            self.assertTrue(err.startswith('anomaly: '), err)
            self.assertNotIn('run in your own terminal:', out)

    def test_on_posix_a_denied_write_with_a_quote_in_the_interpreter_or_script_path_is_an_error_and_prints_no_terminal_line(self):
        """AC-8 (D-9 Amended): the interpreter path and the script path in the line get the same refusal."""
        for owner, name, value in ((denied.sys, 'executable', "/home/o'x/bin/python3"),
                                   (denied, 'ENTRY', PurePosixPath("/home/o'x/scripts/anomaly.py"))):
            with self.subTest(patched=name), posix_terminal(), mock.patch.object(owner, name, value), \
                    mock.patch('pathlib.Path.write_bytes', side_effect=OSError(errno.EACCES, 'no')):
                code, out, err = self.set('tracker', 'a board')
            self.assertEqual(code, 2)
            self.assertTrue(err.startswith('anomaly: '), err)
            self.assertNotIn('run in your own terminal:', out)

    def test_a_denied_write_with_a_control_character_in_an_argument_is_an_error_and_prints_no_terminal_line(self):
        """F4 (AC-26): an ESC or a carriage return could hide part of the line a person pastes."""
        for value in ('a board\x1b[2K', 'a board\r'):
            with self.subTest(value=value), posix_terminal(), \
                    mock.patch('pathlib.Path.write_bytes', side_effect=OSError(errno.EACCES, 'no')):
                code, out, err = self.set('tracker', value)
            self.assertEqual(code, 2)
            self.assertTrue(err.startswith('anomaly: '), err)
            self.assertNotIn('run in your own terminal:', out)

    def test_a_tab_in_an_argument_is_not_pasteable_and_a_newline_is(self):
        """D-9 (Amended, latest): a tab can hide a gap in the pasted line and is refused; a newline stays allowed."""
        with posix_terminal():
            for value, expected in (('a board', True), ('a board\nmore', True), ('a\tboard', False)):
                with self.subTest(value=value):
                    self.assertEqual(denied.pasteable(['profile', 'set', 'tracker', value]), expected)

    def test_a_denied_profile_set_with_a_multi_line_value_still_prints_the_terminal_line(self):
        """D-9 (Amended, latest): a multi-line `models` value is routed, not refused."""
        with posix_terminal(), mock.patch('pathlib.Path.write_bytes', side_effect=OSError(errno.EACCES, 'no')):
            code, out, err = self.set('models', 'orchestrate: a\nreview: b')
        self.assertEqual((code, err), (0, ''))
        prefix = denied.PREFIX + 'cd /home/u/work/app && '
        self.assertTrue(out.startswith(prefix), out)
        note = 'note: the command above spans 2 lines; paste all of them'
        self.assertTrue(out.endswith('\n' + note + '\n'), out)
        words = shlex.split(out[:-len(note)].strip()[len(prefix):])
        self.assertEqual(words[words.index('--home') - 1], 'orchestrate: a\nreview: b')

    def test_a_denied_write_whose_current_folder_was_deleted_keeps_the_original_error_and_exit_2(self):
        """os.getcwd() raises FileNotFoundError there; the anomaly: line names the denied write, not the folder."""
        with posix_terminal(), mock.patch.object(denied.os, 'getcwd', side_effect=FileNotFoundError(errno.ENOENT, 'gone')), \
                mock.patch('pathlib.Path.write_bytes', side_effect=OSError(errno.EACCES, 'denied here')):
            code, out, err = self.set('tracker', 'a board')
        self.assertEqual(code, 2)
        self.assertIn('denied here', err)
        self.assertNotIn('gone', err)
        self.assertNotIn('run in your own terminal:', out)

    def test_an_existing_read_only_target_is_refused_by_require_writable(self):
        target = self.home / 'x.md'
        target.write_text('x', encoding='utf-8')
        target.chmod(0o444)
        self.addCleanup(target.chmod, 0o644)
        if os.access(target, os.W_OK):
            self.skipTest('the process can write a read-only file')
        with self.assertRaises(PermissionError):
            denied.require_writable([target])

    def test_require_writable_passes_a_probe_error_that_is_no_denial_on_with_its_own_errno(self):
        """AC-7: a folder below a regular file fails the probe with ENOTDIR (ENOENT on Windows), which is not routed as
        a denial."""
        blocker = self.home / 'a-file'
        blocker.write_text('x', encoding='utf-8')
        with self.assertRaises(OSError) as raised:
            denied.require_writable([blocker / 'home' / 'x.md'])
        self.assertEqual(raised.exception.errno, errno.ENOENT if sys.platform == 'win32' else errno.ENOTDIR)
        self.assertFalse(denied.is_sandbox_denied(raised.exception))

    def test_require_writable_names_the_target_when_the_probe_is_denied(self):
        """A denied probe raises 'not writable' naming the target, not the random probe file name."""
        target = self.home / 'x.md'
        with mock.patch('tempfile.mkstemp', side_effect=OSError(errno.EACCES, 'Permission denied')):
            with self.assertRaises(PermissionError) as raised:
                denied.require_writable([target])
        self.assertEqual(raised.exception.errno, errno.EACCES)
        self.assertIn('not writable', str(raised.exception))
        self.assertEqual(raised.exception.filename, str(target))

    def test_set_refuses_a_bad_key_or_value_with_exit_2_and_a_reason_and_writes_nothing(self):
        """AC-8, D-44."""
        self.assertEqual(self.set('tracker', 'a board')[0], 0)   # a valid call works, so a refusal below is the check
        before = self.path.read_bytes()
        for key, value in (('no_such_key', 'x'), ('tracker', ''), ('tracker', '   '), ('mr_tool', '<glab or gh>'),
                           ('ticket_key', '[unclosed'), ('prompt_excerpts', 'yes'), ('prompt_excerpts', 'ON'),
                           ('session_names', 'yes'), ('session_names', 'ON'), ('session_names', ''),
                           ('finding_text', 'yes'), ('finding_text', 'ON'), ('finding_text', '')):
            with self.subTest(key=key, value=value):
                code, out, err = self.set(key, value)
                self.assertEqual((code, out), (2, ''))
                self.assertTrue(err.strip(), 'a reason is printed')
                self.assertEqual(self.path.read_bytes(), before)
        with self.subTest('AC-7 reason'):
            self.assertIn('profile set: session_names is on or off', self.set('session_names', 'maybe')[2])
        with self.subTest('finding_text reason names both values'):
            reason = self.set('finding_text', 'maybe')[2]
            self.assertRegex(reason, r'\bon\b')
            self.assertRegex(reason, r'\boff\b')
        for key, value in (('prompt_excerpts', 'on'), ('prompt_excerpts', 'off'),
                           ('session_names', 'on'), ('session_names', 'off'),
                           ('finding_text', 'on'), ('finding_text', 'off')):
            with self.subTest(key=key, value=value):
                self.assertEqual(self.set(key, value)[0], 0)
                self.assertEqual(profile.load_profile(self.home).values[key], value)


class ProfileExplainTest(unittest.TestCase):
    DASH = '—'
    PORT_KEYS = tuple(key for _, _, key, _ in constants.PORTS)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.plain = self.root / 'plain'   # a folder in no git repository
        self.plain.mkdir()

    def profile(self, *lines):
        write_text(self.home / 'profile.md', '\n'.join(['---', *lines, '---', '']))

    def explain(self, key, repo=None):
        return run_cli('profile', 'explain', key, '--home', self.home.as_posix(), '--repo', str(repo or self.plain))

    def card(self, key, repo=None):
        code, out, err = self.explain(key, repo)
        self.assertEqual((code, err), (0, ''), key)
        return out.splitlines()

    def label_line(self, lines, label):
        found = [line for line in lines if line.startswith(label)]
        self.assertEqual(len(found), 1, f'{label} in {lines}')
        return found[0]

    def git_repo(self, name, origin=None):
        repo = GitFixture(self.root / name)
        if origin:
            repo.git('remote', 'add', 'origin', origin)
        return repo

    def test_a_card_has_the_head_line_and_the_labels_of_a_required_or_an_optional_key_in_order(self):
        """AC-8 (D-14)."""
        self.profile('tracker: a board')
        for key, tail, absent in (('tracker', 'Skip keeps:', 'Default:'), ('ci', 'Default:', 'Skip keeps:')):
            with self.subTest(key=key):
                lines = self.card(key)
                kind = 'required' if key == 'tracker' else 'optional'
                self.assertTrue(lines[0].startswith(f'{key} ({kind}) {self.DASH} '), lines[0])
                self.assertTrue(lines[0].split(self.DASH, 1)[1].strip(), 'a short meaning')
                labels = [next(i for i, line in enumerate(lines) if line.startswith(label))
                          for label in ('What:', 'Used by:', tail, 'Now:')]
                self.assertEqual(labels, sorted(labels))
                self.assertFalse([line for line in lines if line.startswith(absent)])

    def test_values_and_format_labels_print_for_the_keys_d26_lists_and_no_other(self):
        """AC-9 (D-26)."""
        values = {'mr_tool': 'gh or glab', 'prompt_excerpts': 'on or off', 'session_names': 'on or off',
                  'finding_text': 'on or off', 'eval_month_usd': 'a positive whole number'}
        values_only = ('default_host', 'mr_lines')
        per_line = ('implementers', 'test_writers', 'conventions', 'models', 'models.claude', 'models.antigravity',
                    'models.codex', 'models.cursor', 'models.generic', 'user_stops')
        by_names = ('reviewers', 'gather', 'build_skills')
        for key in values:
            with self.subTest(key=key):
                lines = self.card(key)
                self.assertIn(values[key], self.label_line(lines, 'Values:'))
                self.assertFalse([line for line in lines if line.startswith('Format:')])
        self.assertIn('75', self.label_line(self.card('eval_month_usd'), 'Default:'))
        for key in values_only:
            with self.subTest(key=key):
                self.label_line(self.card(key), 'Values:')
        for key in per_line + by_names:
            with self.subTest(key=key):
                lines = self.card(key)
                shape = self.label_line(lines, 'Format:')
                if key in per_line:
                    self.assertIn('replaces every line', shape)
                self.assertFalse([line for line in lines if line.startswith('Values:')])
        for key in ('tracker', 'ci', 'glossary_file'):
            with self.subTest(key=key):
                lines = self.card(key)
                self.assertFalse([line for line in lines if line.startswith(('Values:', 'Format:'))])

    def test_now_shows_the_value_not_set_the_placeholder_or_none_by_key_kind(self):
        """AC-10 (D-14 Amended): `none (keeps the core default)` is for the 16 port keys only."""
        self.assertEqual(len(self.PORT_KEYS), 16)
        self.profile('tracker: a board', 'mr_tool: <glab or gh>', 'ci: none', 'build_skills: none', 'mr_lines: 900')
        self.assertIn('Now: a board', self.card('tracker'))
        self.assertIn('Now: 900', self.card('mr_lines'))
        self.assertIn('Now: not set', self.card('verify_ui'))
        placeholder = self.label_line(self.card('mr_tool'), 'Now:')
        self.assertTrue(placeholder.startswith('Now: not set (still the template placeholder '), placeholder)
        self.assertIn('<glab or gh>', placeholder)
        self.assertIn('Now: none (keeps the core default)', self.card('ci'))
        self.assertIn('Now: none', self.card('build_skills'))
        self.assertNotIn('Now: none (keeps the core default)', self.card('build_skills'))
        for key in self.PORT_KEYS:
            with self.subTest(key=key):
                self.profile(f'{key}: none')
                self.assertIn('Now: none (keeps the core default)', self.card(key))

    def test_a_multi_line_value_is_now_alone_then_one_indented_line_each(self):
        """AC-10 (D-14)."""
        self.profile('implementers:', '  web: agent-one', '  ios: agent-two')
        lines = self.card('implementers')
        at = lines.index('Now:')
        self.assertEqual([line.strip() for line in lines[at + 1:at + 3]], ['web: agent-one', 'ios: agent-two'])
        self.assertTrue(all(line[0].isspace() for line in lines[at + 1:at + 3]))

    def test_glossary_file_suggests_the_file_when_it_exists_in_the_repo_root_or_the_folder_outside_git(self):
        """AC-11 (D-21, Amended)."""
        with_file = self.git_repo('with-file')
        with_file.write('CONTEXT.md', 'words\n')
        without_file = self.git_repo('without-file')
        (self.plain / 'CONTEXT.md').write_text('words\n', encoding='utf-8')
        bare = self.root / 'bare'
        bare.mkdir()
        for name, repo, found in (('repo with', with_file.root, True), ('repo without', without_file.root, False),
                                  ('outside git with', self.plain, True), ('outside git without', bare, False)):
            with self.subTest(case=name):
                line = self.label_line(self.card('glossary_file', repo), 'Suggestion:')
                self.assertTrue(line.startswith(f'Suggestion: {"CONTEXT.md" if found else "none"} {self.DASH} '), line)

    def test_mr_tool_suggests_the_tool_of_the_origin_host_or_says_why_none(self):
        """AC-11 (D-21, Amended): the reasons D-21 states, in the `none — <reason>` shape."""
        cases = (('no-origin', None, f'Suggestion: none {self.DASH} (no origin remote)'),
                 ('on-github', 'ssh://git@github.com/owner/demo.git', f'Suggestion: gh {self.DASH} '),
                 ('on-gitlab', 'git@gitlab.com:group/demo.git', f'Suggestion: glab {self.DASH} '),
                 ('elsewhere', 'https://example.invalid/owner/demo.git',
                  f'Suggestion: none {self.DASH} (origin is example.invalid: no known tool)'),
                 ('local-path', '/srv/git/demo.git', f'Suggestion: none {self.DASH} (origin cannot be read)'))
        for name, origin, expected in cases:
            with self.subTest(case=name):
                line = self.label_line(self.card('mr_tool', self.git_repo(name, origin).root), 'Suggestion:')
                self.assertTrue(line.startswith(expected), line)
                if origin in (None, 'https://example.invalid/owner/demo.git', '/srv/git/demo.git'):
                    self.assertEqual(line, expected)
        with self.subTest(case='outside git'):
            self.assertEqual(self.label_line(self.card('mr_tool'), 'Suggestion:'),
                             f'Suggestion: none {self.DASH} (no git repository)')

    def test_an_origin_host_with_a_control_character_is_not_printed(self):
        repo = self.git_repo('odd-host', 'ssh://git@exa\x1bmple.invalid/owner/demo.git')
        line = self.label_line(self.card('mr_tool', repo.root), 'Suggestion:')
        self.assertEqual(line, f'Suggestion: none {self.DASH} (origin cannot be read)')
        self.assertNotIn('\x1b', line)

    def test_only_the_glossary_file_and_mr_tool_cards_print_a_suggestion(self):
        """AC-11 (D-14)."""
        for key in profile.KNOWN_KEYS:
            if key in ('glossary_file', 'mr_tool'):
                continue
            with self.subTest(key=key):
                self.assertFalse([line for line in self.card(key) if line.startswith('Suggestion:')])

    def test_an_unknown_key_exits_2_with_the_key_list_and_prints_no_card(self):
        """AC-12 (D-12)."""
        code, out, err = self.explain('no_such_key')
        self.assertEqual((code, out), (2, ''))
        self.assertEqual(len(err.strip().splitlines()), 1)
        prefix = 'anomaly: profile explain: unknown key no_such_key; the keys are '
        self.assertTrue(err.startswith(prefix), err)
        listed = err[len(prefix):]
        for key in profile.KNOWN_KEYS:
            self.assertIn(key, listed)

    def test_a_repo_that_is_not_a_folder_exits_2_with_one_anomaly_line_and_prints_no_card(self):
        """AC-29 (D-12 Amended)."""
        code, out, err = self.explain('mr_tool', self.root / 'no-such-folder')
        self.assertEqual((code, out), (2, ''))
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertIn('--repo is not a folder', err)

    NOT_FOUND = '(not found: the first save makes it from the template)'

    def overview(self, *flags, repo=None):
        code, out, err = run_cli('profile', 'explain', *flags, '--home', self.home.as_posix(),
                                 '--repo', str(repo or self.plain))
        self.assertEqual((code, err), (0, ''))
        return out.splitlines()

    def rows(self, lines, keys):
        rows = {}
        for line in lines[1:]:
            token = line.split(None, 1)[0] if line.strip() else ''
            if token in keys:
                self.assertNotIn(token, rows, 'one row per key')
                rows[token] = line
        self.assertEqual(list(rows), list(keys), 'one row per key, in order')
        return rows

    def assertCellsInOrder(self, row, key, cells):
        at = len(key)
        for cell in cells:
            found = row.find(cell, at)
            self.assertGreaterEqual(found, 0, f'{cell!r} after position {at} in {row!r}')
            at = found + len(cell)

    def test_the_overview_has_the_profile_line_then_one_row_per_required_key_in_profile_keys_order(self):
        """AC-1, AC-3, AC-4: the cells of a row are key, meaning, now, suggestion, skip keeps, in that order."""
        self.profile('tracker: a board', 'glossary_file: GLOSSARY.md', 'ticket_key: none-given-yet',
                     'implementers:', '  web: agent-one', '  ios: agent-two', 'mr_tool: <glab or gh>', 'verify_ui: none')
        lines = self.overview()
        self.assertEqual(lines[0], f'profile: {self.home / "profile.md"}')
        rows = self.rows(lines, profile.PROFILE_KEYS)
        now = {'tracker': 'a board', 'glossary_file': 'GLOSSARY.md', 'ticket_key': 'none-given-yet',
               'implementers': 'web: agent-one; ios: agent-two', 'mr_tool': f'{self.DASH} (template placeholder)',
               'verify_ui': 'none (keeps the core default)', 'branch_pattern': self.DASH, 'commit_style': self.DASH, 'issue_source': self.DASH}
        skip_keeps = {key: profile.KEY_CARDS[key].default for key in profile.PROFILE_KEYS}
        self.assertEqual(skip_keeps['glossary_file'], 'CONTEXT.md')
        self.assertEqual(skip_keeps['ticket_key'], r'[A-Z][A-Z0-9]+-\d+')
        header = lines[1]
        self.assertCellsInOrder(header, '', ['key', 'meaning', 'now', 'suggestion', 'skip keeps'])
        for key, row in rows.items():
            with self.subTest(key=key):
                cells = [now[key], skip_keeps[key]] if key in ('glossary_file', 'mr_tool') else [
                    now[key], self.DASH, skip_keeps[key]]
                self.assertCellsInOrder(row, key, cells)
                self.assertTrue(row[header.index('now'):].startswith(now[key]), 'the now cells are aligned')
                self.assertTrue(row.rstrip().endswith(skip_keeps[key]), 'skip keeps is the last column')
                meaning = row[len(key):row.find(now[key], len(key))]
                self.assertTrue(meaning.strip(), 'a meaning cell sits between the key and now')

    def test_the_first_line_says_not_found_when_profile_md_is_absent_or_cannot_be_opened(self):
        """AC-2 (Amended): an absent file, or one the system refuses to read, is `not found`."""
        path = self.home / 'profile.md'
        first = self.overview()[0]
        self.assertTrue(first.startswith(f'profile: {path} '), first)
        self.assertTrue(first.endswith(self.NOT_FOUND), first)
        path.mkdir()   # opening a folder raises OSError, as a refused read does
        first = self.overview()[0]
        self.assertTrue(first.startswith(f'profile: {path} '), first)
        self.assertTrue(first.endswith(self.NOT_FOUND), first)

    def test_the_first_line_says_cannot_be_read_for_a_file_that_is_not_utf_8_and_every_now_is_empty(self):
        """AC-2 (Amended), AC-3: the profile is then read as empty."""
        path = self.home / 'profile.md'
        path.write_bytes(b'---\ntracker: \xff\xfe\n---\n')
        lines = self.overview()
        self.assertTrue(lines[0].startswith(f'profile: {path} (cannot be read: '), lines[0])
        self.assertTrue(lines[0].endswith('; read as empty)'), lines[0])
        self.assertNotIn(self.NOT_FOUND, lines[0])
        row = self.rows(lines, profile.PROFILE_KEYS)['tracker']
        self.assertCellsInOrder(row, 'tracker', [self.DASH, self.DASH, profile.KEY_CARDS['tracker'].default])

    def test_the_glossary_file_suggestion_is_the_file_found_or_why_not_in_the_repo_root_or_outside_git(self):
        """AC-5 (Amended): outside git the folder `--repo` names is checked."""
        with_file = self.git_repo('with-file')
        with_file.write('CONTEXT.md', 'words\n')
        without_file = self.git_repo('without-file')
        (self.plain / 'CONTEXT.md').write_text('words\n', encoding='utf-8')
        bare = self.root / 'bare'
        bare.mkdir()
        found = 'CONTEXT.md (file found)'
        missing = f'{self.DASH} (no CONTEXT.md in the repo)'
        for name, repo, cell in (('repo with', with_file.root, found), ('repo without', without_file.root, missing),
                                 ('outside git with', self.plain, found), ('outside git without', bare, missing)):
            with self.subTest(case=name):
                row = self.rows(self.overview(repo=repo), profile.PROFILE_KEYS)['glossary_file']
                self.assertCellsInOrder(row, 'glossary_file', [self.DASH, cell, 'CONTEXT.md'])
                if cell == missing:
                    self.assertNotIn('(file found)', row)

    def test_the_mr_tool_suggestion_is_the_tool_of_the_origin_host_or_the_reason_there_is_none(self):
        """AC-6 (Amended), D-21: every other suggestion cell stays `—`."""
        cases = (('on-github', 'ssh://git@github.com/owner/demo.git', 'gh (origin is github.com)'),
                 ('on-gitlab', 'git@gitlab.com:group/demo.git', 'glab (origin is gitlab.com)'),
                 ('elsewhere', 'https://example.invalid/owner/demo.git',
                  f'{self.DASH} (origin is example.invalid: no known tool)'),
                 ('no-origin', None, f'{self.DASH} (no origin remote)'),
                 ('local-path', '/srv/git/demo.git', f'{self.DASH} (origin cannot be read)'))
        default = profile.KEY_CARDS['mr_tool'].default
        for name, origin, cell in cases:
            with self.subTest(case=name):
                row = self.rows(self.overview(repo=self.git_repo(name, origin).root), profile.PROFILE_KEYS)['mr_tool']
                self.assertCellsInOrder(row, 'mr_tool', [self.DASH, cell, default])
        with self.subTest(case='outside git'):
            row = self.rows(self.overview(), profile.PROFILE_KEYS)['mr_tool']
            self.assertCellsInOrder(row, 'mr_tool', [self.DASH, f'{self.DASH} (no git repository)', default])
        with self.subTest(case='other keys'):
            self.profile(*(f'{key}: v-{key}' for key in profile.PROFILE_KEYS))
            rows = self.rows(self.overview(repo=self.git_repo('gh-repo', 'git@github.com:o/d.git').root),
                             profile.PROFILE_KEYS)
            for key in profile.PROFILE_KEYS:
                if key in ('glossary_file', 'mr_tool'):
                    continue
                self.assertCellsInOrder(rows[key], key, [f'v-{key}', self.DASH, profile.KEY_CARDS[key].default])

    def test_optional_prints_one_row_per_optional_key_with_the_default_last_and_no_suggestion(self):
        """AC-7 (Amended): key, meaning, now, default; the default cell comes from the table (D-25)."""
        self.profile('build_skills: none', 'mr_lines: 900', 'models.claude:', '  explore: sonnet', '  build: opus')
        lines = self.overview('--optional')
        self.assertEqual(lines[0], f'profile: {self.home / "profile.md"}')
        rows = self.rows(lines, profile.OPTIONAL_KEYS)
        self.assertCellsInOrder(lines[1], '', ['key', 'meaning', 'now', 'default'])
        self.assertTrue(lines[1].rstrip().endswith('default'), 'default is the last header word')
        self.assertEqual(len(rows), 25)
        now = {'build_skills': 'none', 'mr_lines': '900', 'models.claude': 'explore: sonnet; build: opus'}
        for key, row in rows.items():
            with self.subTest(key=key):
                default = profile.KEY_CARDS[key].default
                self.assertCellsInOrder(row, key, [now.get(key, self.DASH), default])
                self.assertTrue(row.rstrip().endswith(default), 'default is the last column')
        self.assertEqual(profile.KEY_CARDS['mr_lines'].default, '1500')
        self.assertIn('parallel_tickets', rows)
        self.assertEqual(profile.KEY_CARDS['parallel_tickets'].default, '4')
        self.assertIn('eval_month_usd', rows)
        self.assertEqual(profile.KEY_CARDS['eval_month_usd'].default, '75')
        self.assertNotIn('suggestion', '\n'.join(lines).lower())
        self.assertFalse([key for key in profile.PROFILE_KEYS if key in rows], 'no required key row')

    def test_optional_with_a_key_exits_2_with_one_anomaly_line_and_prints_nothing(self):
        """Ticket 03 review round 1: `--optional` prints the overview, so a key beside it is refused."""
        code, out, err = run_cli('profile', 'explain', 'tracker', '--optional', '--home', self.home.as_posix(),
                                 '--repo', str(self.plain))
        self.assertEqual((code, out), (2, ''))
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertIn('--optional', err)


class ProfileSetRefusalsTest(unittest.TestCase):
    def test_set_refuses_what_the_ports_checks_and_a_marker_line_refuse_and_writes_nothing(self):
        """Ticket 05 review round 1: the ports resolve checks and a `---` or `#` value line."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertEqual(run_cli('profile', 'set', 'tracker', 'a board', '--home', tmp)[0], 0)
            before = (home / 'profile.md').read_bytes()
            for key, value in (('mr_lines', 'abc'), ('models', 'explore: x huge'), ('user_stops', 'foo: maybe'),
                               ('parallel_tickets', '0'), ('parallel_tickets', 'abc'),
                               ('eval_month_usd', '0'), ('eval_month_usd', '12.5'), ('eval_month_usd', 'abc'),
                               ('models.antigravity', 'explore: sonnet medium'), ('models.codex', 'explore: bad effort level'),
                               ('default_host', 'unknown-ai'), ('mr_tool', '""'), ('mr_tool', '"   "'), ('mr_tool', '"<glab or gh>"'),
                               ('tracker', '---'), ('tracker', '# note'), ('implementers', 'a: b\n---')):
                with self.subTest(key=key, value=value):
                    code, out, err = run_cli('profile', 'set', key, value, '--home', tmp)
                    self.assertEqual((code, out), (2, ''))
                    self.assertTrue(err.strip(), 'a reason is printed')
                    self.assertEqual((home / 'profile.md').read_bytes(), before)
            for key, value in (('mr_lines', '900'), ('models', 'explore: sonnet high'),
                               ('models.antigravity', 'explore: flash'), ('default_host', 'antigravity'),
                               ('user_stops', 'context_stop: ask'), ('eval_month_usd', '120')):
                with self.subTest(key=key, value=value):
                    self.assertEqual(run_cli('profile', 'set', key, value, '--home', tmp)[0], 0)


class WithKeyTest(unittest.TestCase):
    BLOCK = '---\n# top\nimplementers:\n  web: a\n  # note\n\n  mobile: b\ntracker: t\n---\nbody\n'

    def test_a_blank_line_inside_the_block_does_not_leave_old_lines_and_a_comment_stays(self):
        text = profile.with_key(self.BLOCK, 'implementers', 'web: c')
        self.assertEqual(text, '---\n# top\nimplementers: web: c\n  # note\n\ntracker: t\n---\nbody\n')
        self.assertEqual(profile.parse_profile(text)['implementers'], 'web: c')

    def test_a_multi_line_value_replaces_a_multi_line_block(self):
        text = profile.with_key(self.BLOCK, 'implementers', 'web: c\nios: d')
        self.assertEqual(profile.parse_profile(text)['implementers'], 'web: c\nios: d')
        self.assertEqual(profile.parse_profile(text)['tracker'], 't')

    def test_a_stray_non_key_line_does_not_end_the_old_block(self):
        text = profile.with_key('---\nimplementers:\n  web: a\nfoo bar\n  mobile: b\ntracker: t\n---\n',
                                'implementers', 'web: c')
        self.assertEqual(frontmatter.split(text)[0]['implementers'], 'web: c')
        self.assertEqual(frontmatter.split(text)[0]['tracker'], 't')

    def test_the_last_of_a_repeated_key_is_the_one_replaced(self):
        text = profile.with_key('---\ntracker: one\nmr_tool: x\ntracker: two\n---\n', 'tracker', 'three')
        self.assertEqual(text, '---\ntracker: one\nmr_tool: x\ntracker: three\n---\n')

    def test_an_absent_key_is_added_before_the_closing_line(self):
        self.assertEqual(profile.with_key('---\ntracker: t\n---\nbody\n', 'mr_tool', 'gh'),
                         '---\ntracker: t\nmr_tool: gh\n---\nbody\n')

    def test_a_text_without_a_frontmatter_block_is_refused(self):
        for text in ('', 'tracker: t\n', '---\ntracker: t\n'):
            with self.subTest(text=text), self.assertRaises(profile.RecordError):
                profile.with_key(text, 'tracker', 'x')

    def test_a_byte_order_mark_and_crlf_endings_stay(self):
        text = profile.BOM + '---\r\ntracker: t\r\n# c\r\n---\r\nbody\r\n'
        self.assertEqual(profile.with_key(text, 'tracker', 'u'), profile.BOM + '---\r\ntracker: u\r\n# c\r\n---\r\nbody\r\n')


class ListNamesTest(unittest.TestCase):
    def test_names_separated_by_commas_or_lines_with_or_without_dashes(self):
        self.assertEqual(profile.list_names('alpha, beta ,gamma'), ('alpha', 'beta', 'gamma'))
        self.assertEqual(profile.list_names('alpha\n- beta\ngamma, delta'), ('alpha', 'beta', 'gamma', 'delta'))

    def test_one_pair_of_square_brackets_is_dropped(self):
        self.assertEqual(profile.list_names('[alpha, pack:beta]'), ('alpha', 'pack:beta'))

    def test_blank_placeholder_values_and_placeholder_items_give_no_names(self):
        for value in (None, '', ' ,  ,', '[]', '<agent id>'):
            with self.subTest(value=value):
                self.assertEqual(profile.list_names(value), ())
        self.assertEqual(profile.list_names('alpha, <agent id>'), ('alpha',))


if __name__ == '__main__':
    unittest.main()
