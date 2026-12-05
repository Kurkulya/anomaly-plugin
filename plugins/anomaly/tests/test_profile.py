import errno
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from anomaly_loop import constants, denied, frontmatter, ports, profile
from tests.fixtures import posix_terminal, run_cli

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

    def test_optional_upstream_keys_are_never_reported_missing(self):
        self.write(FULL)
        for key in ('upstream_tool', 'upstream_repo'):
            with self.subTest(key=key):
                self.assertNotIn(key, profile.load_profile(self.home).missing)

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

    def test_on_posix_a_denied_write_with_a_quote_in_the_interpreter_path_is_an_error_and_prints_no_terminal_line(self):
        """AC-8 (D-9 Amended): the interpreter path and the script path in the line get the same refusal."""
        with posix_terminal(), mock.patch.object(denied.sys, 'executable', "/home/o'x/bin/python3"), \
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

    def test_on_windows_a_denied_write_with_a_shell_special_character_is_an_error_and_prints_no_terminal_line(self):
        """Ticket 02 line 18 (AC-26): list2cmdline does not make cmd or PowerShell metacharacters or a newline safe."""
        windows = types.SimpleNamespace(name='nt')
        for value in ('a&calc', 'x|y', '%VAR%', 'a;b', 'a\nb', 'a`b', 'a"b', '$(x)', "a'b", 'a,b'):
            with self.subTest(value=value), mock.patch('sys.platform', 'linux'), mock.patch.object(denied, 'os', windows), \
                    mock.patch('pathlib.Path.write_bytes', side_effect=OSError(errno.EACCES, 'no')):
                code, out, err = self.set('tracker', value)
            self.assertEqual(code, 2)
            self.assertTrue(err.startswith('anomaly: '), err)
            self.assertNotIn('run in your own terminal:', out)

    def test_on_windows_a_denied_write_with_an_allowed_value_prints_the_terminal_line(self):
        """Ticket 02 line 18 (AC-26): letters, digits, a space and - _ . : / \\ = + are the allowed set."""
        windows = types.SimpleNamespace(name='nt')
        for value in (r'C:\h\x', 'feat/a-b=1+2'):
            with self.subTest(value=value), mock.patch('sys.platform', 'linux'), mock.patch.object(denied, 'os', windows), \
                    mock.patch('pathlib.Path.write_bytes', side_effect=OSError(errno.EACCES, 'no')):
                code, out, err = self.set('tracker', value)
            self.assertEqual((code, err), (0, ''))
            self.assertTrue(any(l.startswith('run in your own terminal: ') for l in out.splitlines()), out)

    def test_on_windows_the_terminal_line_is_a_powershell_call_and_an_interpreter_path_needs_no_allow_list(self):
        windows = types.SimpleNamespace(name='nt')
        python = r'C:\Program Files (x86)\Python\python.exe'
        with mock.patch('sys.platform', 'linux'), mock.patch.object(denied, 'os', windows), \
                mock.patch.object(denied.sys, 'executable', python), \
                mock.patch('pathlib.Path.write_bytes', side_effect=OSError(errno.EACCES, 'no')):
            code, out, err = self.set('tracker', 'a board')
        self.assertEqual((code, err), (0, ''))
        self.assertTrue(out.startswith(denied.PREFIX + f"& '{python}' '"), out)
        self.assertIn(' profile set tracker "a board" --home ', out)

    def test_on_windows_an_interpreter_path_is_in_single_quotes_with_each_quote_inside_doubled(self):
        """PowerShell expands `$` and backticks inside double quotes, so a path holding them stays literal."""
        windows = types.SimpleNamespace(name='nt')
        python = r"C:\Users\o'x\$x`n\python.exe"
        with mock.patch('sys.platform', 'linux'), mock.patch.object(denied, 'os', windows), \
                mock.patch.object(denied.sys, 'executable', python), \
                mock.patch('pathlib.Path.write_bytes', side_effect=OSError(errno.EACCES, 'no')):
            code, out, err = self.set('tracker', 'a board')
        self.assertEqual((code, err), (0, ''))
        self.assertTrue(out.startswith(denied.PREFIX + r"& 'C:\Users\o''x\$x`n\python.exe' '"), out)

    def test_on_windows_a_typographic_single_quote_in_an_interpreter_path_is_doubled_too(self):
        """PowerShell reads U+2018, U+2019, U+201A and U+201B as single quotes, so each is doubled like `'`."""
        windows = types.SimpleNamespace(name='nt')
        python = 'C:\\Users\\O\u2019Brien\u2018\u201a\u201b\\$(x)\\python.exe'
        with mock.patch('sys.platform', 'linux'), mock.patch.object(denied, 'os', windows), \
                mock.patch.object(denied.sys, 'executable', python), \
                mock.patch('pathlib.Path.write_bytes', side_effect=OSError(errno.EACCES, 'no')):
            code, out, err = self.set('tracker', 'a board')
        self.assertEqual((code, err), (0, ''))
        doubled = 'C:\\Users\\O\u2019\u2019Brien\u2018\u2018\u201a\u201a\u201b\u201b\\$(x)\\python.exe'
        self.assertTrue(out.startswith(denied.PREFIX + f"& '{doubled}' '"), out)

    @unittest.skipUnless(shutil.which('pwsh'), 'no pwsh on this machine')
    def test_on_windows_the_printed_line_run_by_a_real_powershell_passes_the_arguments_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / 'O\u2019Brien' / 'echo.py'
            script.parent.mkdir()
            script.write_text('import json, sys\nprint(json.dumps(sys.argv[1:]))\n', encoding='utf-8', newline='\n')
            argv = ['profile', 'set', 'a board', '--home=x+1']
            windows = types.SimpleNamespace(name='nt')
            with mock.patch.object(denied, 'os', windows), mock.patch.object(denied, 'ENTRY', script):
                printed = denied.line(argv)
            self.assertTrue(printed.startswith(denied.PREFIX))
            done = subprocess.run([shutil.which('pwsh'), '-NoProfile', '-Command', printed[len(denied.PREFIX):]],
                                  capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(json.loads(done.stdout), argv, done.stderr)

    def test_an_existing_read_only_target_is_refused_by_require_writable(self):
        target = self.home / 'x.md'
        target.write_text('x', encoding='utf-8')
        target.chmod(0o444)
        self.addCleanup(target.chmod, 0o644)
        if os.access(target, os.W_OK):
            self.skipTest('the process can write a read-only file')
        with self.assertRaises(PermissionError):
            denied.require_writable([target])

    def test_set_refuses_a_bad_key_or_value_with_exit_2_and_a_reason_and_writes_nothing(self):
        """AC-8, D-44."""
        self.assertEqual(self.set('tracker', 'a board')[0], 0)   # a valid call works, so a refusal below is the check
        before = self.path.read_bytes()
        for key, value in (('no_such_key', 'x'), ('tracker', ''), ('tracker', '   '), ('mr_tool', '<glab or gh>'),
                           ('ticket_key', '[unclosed'), ('prompt_excerpts', 'yes'), ('prompt_excerpts', 'ON')):
            with self.subTest(key=key, value=value):
                code, out, err = self.set(key, value)
                self.assertEqual((code, out), (2, ''))
                self.assertTrue(err.strip(), 'a reason is printed')
                self.assertEqual(self.path.read_bytes(), before)
        for key, value in (('prompt_excerpts', 'on'), ('prompt_excerpts', 'off')):
            with self.subTest(key=key, value=value):
                self.assertEqual(self.set(key, value)[0], 0)
                self.assertEqual(profile.load_profile(self.home).values[key], value)


class ProfileSetRefusalsTest(unittest.TestCase):
    def test_set_refuses_what_the_ports_checks_and_a_marker_line_refuse_and_writes_nothing(self):
        """Ticket 05 review round 1: the ports resolve checks and a `---` or `#` value line."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertEqual(run_cli('profile', 'set', 'tracker', 'a board', '--home', tmp)[0], 0)
            before = (home / 'profile.md').read_bytes()
            for key, value in (('mr_lines', 'abc'), ('models', 'explore: x huge'), ('user_stops', 'foo: maybe'),
                               ('tracker', '---'), ('tracker', '# note'), ('implementers', 'a: b\n---')):
                with self.subTest(key=key, value=value):
                    code, out, err = run_cli('profile', 'set', key, value, '--home', tmp)
                    self.assertEqual((code, out), (2, ''))
                    self.assertTrue(err.strip(), 'a reason is printed')
                    self.assertEqual((home / 'profile.md').read_bytes(), before)
            for key, value in (('mr_lines', '900'), ('models', 'explore: sonnet high'), ('user_stops', 'context_stop: ask')):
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
