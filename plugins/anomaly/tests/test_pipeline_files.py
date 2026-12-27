"""Static checks over the text the pipeline ships (ADR-0010): skills other than the five loop
skills, their extra docs, the agent files and the files under docs/. They pass while those files do
not exist and bite as soon as a file is added.

A check reports `<file>:<line>: <what>`, never the text itself, so a finding cannot print a secret.
A command shape is looked for in every line, every `inline span` and every part of those split at
`&&`, `||`, `;` and `|`; a shape that is only mentioned (for example in a warning) is found too.
"""
import importlib.util
import json
import re
import shlex
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from anomaly_loop import bundle, cli, constants, frontmatter, upgrade
from anomaly_loop.hosts.claude import settings_scan
from anomaly_loop.scans import deny_regex, deny_rules, settings_files
from tests.fixtures import PLUGIN, plugin_files

ALLOWED_TOOLS_SKILLS = ('architecture', 'build', 'conduct', 'decide', 'diagnose', 'explore', 'interview', 'research', 'review', 'roadmap', 'setup', 'ship', 'slice', 'specify', 'tests')   # the pipeline skills whose tools are limited to the CLI
PLACEHOLDER_FREE_SKILLS = ALLOWED_TOOLS_SKILLS   # the skills whose docs other than SKILL.md hold no `${…}`

LIST_MARKER = re.compile(r'^(?:>\s*|(?:[-*+]|\d+[.)]|\$)\s+)+')   # quote and list markers in front of a call
PREFIX = re.compile(r'^(?:>\s*|(?:[-*+]|\d+[.)]|\$)\s+|[A-Za-z_]\w*=\S*\s+)+')   # quote, list marker, VAR=value
SPAN = re.compile(r'`([^`\n]+)`')
OPERATORS = re.compile(r'&&|\|\||;|\|')
INTERPRETER = r'(?:node|nodejs|deno|bun|python3?|py|ruby|perl|(?:ba|z|da)?sh|pwsh|powershell)'
INLINE_CODE = re.compile(r'(?:\S*/)?(?:(?:node|nodejs|deno|bun)\s+(?:-[a-z]*[ep][a-z]*|--eval|--print)'
                         r'|deno\s+eval|(?:ruby|perl)\s+-[a-z]*e[a-z]*|(?:python3?|py)\s+-[A-Za-z]*c[A-Za-z]*'
                         r'|(?:ba|z|da)?sh\s+-[A-Za-z]*c[A-Za-z]*|(?:pwsh|powershell)\s+(?i:-c(?:ommand)?))(?=\s|$)')
PIPE_TO_INTERPRETER = re.compile(r'(?<!\|)\|(?!\|)\s*(?:\S*/)?' + INTERPRETER + r'(?=\s|$)')
# A spaced, unquoted upper-case delimiter counts, underscores included (`cat << END_OF_FILE`). So
# `value << SHIFT_BITS` is flagged too: an accepted Low, since no pipeline text writes a shift.
HEREDOC = re.compile(r'(?:^|\s)[^\s<\d][^\s<]*\s*<<(?!<)(?:-?[\'"]?[A-Za-z_]|-?\s+(?:[\'"][\w-]+[\'"]|[A-Z_][A-Z0-9_]*\b))')
CHAINED = re.compile(r'&&|\|\||;|`|\$\(|(?<!\|)\|(?!\|)|\s\d?>>?|\s<\s|&\s*$')   # `>out.txt` and `2>&1` too
SETTINGS_FILE = re.compile(r'settings(?:\.local)?\.json')
ALLOW_RULE = re.compile(r'"allow"\s*:|permissions\.allow')
TOOL_RULE = re.compile(r'\b(?:Bash|Read|Edit|Write|WebFetch)\([^)\n]*\)')   # a rule in the text a user reads
SETTINGS_NAMERS = {'anomaly_loop/scans.py': None,   # names settings files to read them, never writes them or prints an allow rule (ADR-0023): the whole file
                   'anomaly_loop/hosts/claude/settings_scan.py': None}   # owns Claude settings file scanning (ADR-0055)
QUOTED = re.compile(r'"([^"\n]*)"|\'[^\'\n]*\'')   # a double-quoted span (group 1) or a single-quoted one, left to right
PLACEHOLDER = re.compile(r'<[^<>\n]*>')
CHECKED_PLACEHOLDERS = {'<NN>': '01', '<NN,NN>': '01,02', '<mode>': constants.REVIEW_MODES[0], '<of>': bundle.OF_CHOICES[0],
                        '<round>': 'first', '<counts>': '0,0,0,0,0'}   # placeholders whose option type refuses 1
HOME_OPTION = "--home '${user_config.home}'"
HOME_FALLBACK = 'falls back to the default home'
FREE_TEXT_OPTION = re.compile(r"(?:\bticket adhoc|\bticket amend\s+\S+(?:\s+--after\s+\S+)?|--open|--changed|--name|--owner|--replaces)(?:\s+|=)(?=\S)(?!'<|--after\b|--from\s+(?:<[^>]*>|\S+)(?:\s+--[\w-]+\s+(?:<[^>]*>|\S+))*\s*$)")


def pipeline_files(root):
    """The pipeline's own files: every file of a skill folder that is not a loop skill, host skills, the agents and docs/."""
    skills = root / 'skills'
    return ([f for f in plugin_files(skills) if f.relative_to(skills).parts[0] not in constants.LOOP_SKILLS]
            + plugin_files(root / 'hosts') + plugin_files(root / 'agents') + plugin_files(root / 'docs'))


def logical_lines(text):
    """(line number, in a fenced block, line): a line that ends with a backslash joins the next one."""
    lines, fence, number = text.splitlines(), '', 0
    while number < len(lines):
        start, line = number + 1, lines[number]
        while line.endswith('\\') and number + 1 < len(lines):
            number += 1
            line = line[:-1] + ' ' + lines[number].strip()
        number += 1
        marker = line.strip()[:3]
        if marker in ('```', '~~~') and fence in ('', marker):
            fence = '' if fence else marker
        else:
            yield start, bool(fence), line.strip()


def commands(text):
    """(line number, in code, command) for each command-like piece of the text; in code means a fenced
    line or an inline span."""
    found = []
    for number, fenced, line in logical_lines(text):
        pieces = [(line, True)] if fenced else [(line, False)] + [(span, True) for span in SPAN.findall(line)]
        for piece, code in pieces:
            piece = PREFIX.sub('', piece, count=1).strip()
            found.append((number, code, piece))
            parts = [part.strip() for part in OPERATORS.split(piece)]
            found += [(number, code, part) for part in parts if part and len(parts) > 1]
    return found


def relative(root, path):
    return path.relative_to(root).as_posix()


def deny_hits(root, rules):
    regexes = [(rule, deny_regex(rule)) for rule in rules]
    hits = set()
    for path in pipeline_files(root):
        for number, _, command in commands(path.read_text(encoding='utf-8', errors='ignore')):
            hits |= {f'{relative(root, path)}:{number}: {rule}' for rule, regex in regexes
                     if regex and regex.fullmatch(command)}
    return sorted(hits)


def shell_hits(root):
    """Inline code, a pipe into an interpreter, or a heredoc in the pipeline's text."""
    hits = set()
    for path in pipeline_files(root):
        for number, code, command in commands(path.read_text(encoding='utf-8', errors='ignore')):
            where = f'{relative(root, path)}:{number}'
            if INLINE_CODE.match(command):
                hits.add(f'{where}: inline code')
            if code and PIPE_TO_INTERPRETER.search(command):
                hits.add(f'{where}: pipe into an interpreter')
            if code and HEREDOC.search(command):
                hits.add(f'{where}: heredoc')
    return sorted(hits)


def free_text_hits(root):
    """Free text that is not in single quotes (VK D1): the shell runs `$(...)` and backticks inside double
    quotes and in a bare word, never inside single quotes. Reported: code in the pipeline's text (a fenced
    line or an inline span) with a `<placeholder>` anywhere inside double quotes, and a CLI call whose
    free-text option (the `ticket adhoc` task, the `ticket amend` text, `--open`, `--changed`, `--name`, `--owner`, `--replaces`)
    is not a single-quoted placeholder."""
    hits = set()
    for path in pipeline_files(root):
        for number, code, command in commands(path.read_text(encoding='utf-8', errors='ignore')):
            spans = [match.group(1) for match in QUOTED.finditer(command) if match.group(1) is not None]
            if code and any(PLACEHOLDER.search(span) for span in spans):
                hits.add(f'{relative(root, path)}:{number}: placeholder in double quotes')
    for name, number, call in cli_calls(root):
        if FREE_TEXT_OPTION.search(call):
            hits.add(f'{name}:{number}: free text not in single quotes')
    return sorted(hits)


def cli_calls(root):
    """(file, line number, call) for each CLI call in the pipeline's text: a fenced line or an inline span in
    the exact command form; the call is the text after the command."""
    for path in pipeline_files(root):
        for number, code, command in commands(path.read_text(encoding='utf-8', errors='ignore')):
            if code and command.startswith(constants.CLI_COMMAND + ' '):
                yield relative(root, path), number, command[len(constants.CLI_COMMAND):]


def refused(parser, call):
    """True when the CLI's own parser refuses the call: an unknown command, action or option, or a missing
    argument. Each `<placeholder>` is filled with 1, which every other argument type takes, or with its value in
    CHECKED_PLACEHOLDERS."""
    try:
        parser.parse_args(shlex.split(PLACEHOLDER.sub(lambda match: CHECKED_PLACEHOLDERS.get(match[0], '1'), call)))
    except (cli.UsageError, ValueError):
        return True
    return False


def cli_parse_hits(root):
    """CLI calls that the CLI's own parser refuses (`refused`)."""
    parser = cli.build_parser()
    return sorted({f'{name}:{number}: does not parse' for name, number, call in cli_calls(root) if refused(parser, call)})


def allowed_tools(skill_text):
    value = frontmatter.split(skill_text)[0].get('allowed-tools', '')
    return frontmatter.items(value) or re.findall(r'[A-Za-z_][\w:.-]*(?:\([^)]*\))?', value)


CLI_SUBCOMMAND = re.compile(r'\banomaly\s+(?:' + '|'.join(re.escape(c) for c in cli.COMMAND_MODULES) + r')\b')


def cli_call_hits_in(root, folder):
    """Lines of `folder`'s text that name the legacy CLI script (`anomaly.py`) or invoke `anomaly <cmd>`
    in a non-exact or chained form. In Markdown frontmatter only `allowed-tools: <the CLI pattern>` may
    name a `Bash(anomaly ...)` rule; any `anomaly.py` or other `Bash(anomaly ...)` frontmatter line is a hit."""
    allowed_line = f'allowed-tools: {constants.CLI_PATTERN}'   # docs/ is not scanned: its files are read, never run
    hits = set()
    for path in plugin_files(folder):
        text = path.read_text(encoding='utf-8', errors='ignore')
        head = frontmatter_lines(text.splitlines()) if path.suffix == '.md' else 0
        for number, fenced, line in logical_lines(text):
            if number <= head:
                if line == allowed_line:
                    continue
                if 'anomaly.py' in line or 'Bash(anomaly' in line:
                    hits.add(f'{relative(root, path)}:{number}')
                continue
            if 'anomaly.py' in line:
                hits.add(f'{relative(root, path)}:{number}')
                continue
            spans = [span for span in SPAN.findall(line) if CLI_SUBCOMMAND.search(span)]
            targets = ([line] if CLI_SUBCOMMAND.search(line) else []) if fenced else (spans or ([line] if CLI_SUBCOMMAND.search(line) else []))
            for command in targets:
                command = LIST_MARKER.sub('', command, count=1).strip()
                rest = command[len(constants.CLI_COMMAND):]
                if not command.startswith(constants.CLI_COMMAND + ' ') or CHAINED.search(rest):
                    hits.add(f'{relative(root, path)}:{number}')
    return sorted(hits)


def cli_call_hits(root, skill):
    return cli_call_hits_in(root, root / 'skills' / skill)


def placeholder_hits(root):
    """Lines of a build or review doc other than SKILL.md, or of a file under docs/, that hold a `${…}`
    placeholder: in a skill
    folder Claude Code fills `${CLAUDE_PLUGIN_ROOT}`-style placeholders only in SKILL.md (not even
    `${user_config.*}` there, ADR-0001), so in another doc one stays as written."""
    hits = []
    skill_docs = [path for skill in PLACEHOLDER_FREE_SKILLS for path in plugin_files(root / 'skills' / skill)
                  if path.name != 'SKILL.md']
    for path in skill_docs + plugin_files(root / 'docs'):   # a docs/ file is no SKILL.md, so it is never filled
        for number, line in enumerate(path.read_text(encoding='utf-8', errors='ignore').splitlines(), 1):
            if '${' in line:
                hits.append(f'{relative(root, path)}:{number}: unfilled placeholder')
    return sorted(hits)


def home_fallback_hits(root):
    """Skills whose SKILL.md has a CLI line with `--home '${user_config.home}'` but does not state the home
    fallback (`falls back to the default home`, searched with its whitespace normalised, so a line wrap does not
    hide it): Claude Code leaves the quoted value unfilled (ADR-0001) and the text must say what the script does."""
    hits = []
    for path in sorted((root / 'skills').glob('*/SKILL.md')) + sorted((root / 'hosts').glob('*/skills/*/SKILL.md')):
        text = ' '.join(path.read_text(encoding='utf-8', errors='ignore').split())
        if HOME_OPTION in text and HOME_FALLBACK not in text:
            hits.append(relative(root, path))
    return hits


def frontmatter_lines(lines):
    """How many lines the frontmatter block takes, the closing `---` included; 0 without a closed block."""
    if lines and lines[0].strip() == '---':
        for number, line in enumerate(lines[1:], start=2):
            if line.strip() == '---':
                return number
    return 0


def settings_edit_hits(root):
    """Plugin files (not the tests) that name a Claude Code settings file or print an allow rule. SETTINGS_NAMERS narrows
    the settings-file-name match only: the settings reader is exempt as a whole. A tool
    rule such as `Bash(...)` counts in the body of a Markdown file only: its frontmatter holds `allowed-tools` and the
    constant that defines the CLI pattern is code (line numbers stay true)."""
    hits = set()
    for path in plugin_files(root):
        if relative(root, path).split('/')[0] == 'tests':
            continue
        exempt = SETTINGS_NAMERS.get(relative(root, path), '')   # None: the whole file; else the literal skipped
        text = path.read_text(encoding='utf-8', errors='ignore')
        markdown = path.suffix == '.md'
        lines = text.splitlines()
        skipped = frontmatter_lines(lines) if markdown else 0
        for number, line in enumerate(lines[skipped:], start=skipped + 1):
            if (exempt is not None and SETTINGS_FILE.search(line.replace(exempt, ''))) or ALLOW_RULE.search(line) or (markdown and TOOL_RULE.search(line)):
                hits.add(f'{relative(root, path)}:{number}: settings file or allow rule')
    return sorted(hits)


def plant(root, files):
    for name, text in files.items():
        path = Path(root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8', newline='\n')


def skill_text(allowed, body='# skill\n'):
    return f'---\ndescription: d\nallowed-tools: {allowed}\n---\n{body}'


class TempPluginTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)


class SettingsFilesTest(TempPluginTest):
    def test_each_platform_reads_its_documented_managed_folder_and_the_user_files(self):
        home = self.root / 'home'
        for platform, managed in (('win32', 'C:/Program Files/ClaudeCode'),
                                  ('darwin', '/Library/Application Support/ClaudeCode'),
                                  ('linux', '/etc/claude-code')):
            with self.subTest(platform=platform):
                files = settings_files({}, platform, home)
                self.assertEqual(files[:3], [home / '.claude' / 'settings.json',
                                             home / '.claude' / 'settings.local.json',
                                             Path(managed) / 'managed-settings.json'])

    def test_a_platform_without_a_documented_managed_folder_reads_the_user_files_only(self):
        home = self.root / 'home'
        for platform in ('cygwin', 'msys', 'freebsd14'):
            with self.subTest(platform=platform):
                self.assertEqual(settings_files({}, platform, home),
                                 [home / '.claude' / 'settings.json', home / '.claude' / 'settings.local.json',
                                  home / '.claude' / 'remote-settings.json'])

    def test_the_user_folder_follows_the_config_dir_variable(self):
        files = settings_files({'CLAUDE_CONFIG_DIR': str(self.root / 'cfg')}, 'linux', self.root)
        self.assertEqual(files[0], self.root / 'cfg' / 'settings.json')

    def test_deny_rules_come_from_every_readable_file_and_a_byte_order_mark_is_read_through(self):
        (self.root / 'user.json').write_text(json.dumps({'permissions': {'deny': ['Bash(a *)']}}), encoding='utf-8')
        (self.root / 'managed.json').write_bytes(
            b'\xef\xbb\xbf' + json.dumps({'permissions': {'deny': ['Bash(b *)', 5]}}).encode('utf-8'))
        (self.root / 'broken.json').write_text('{not json', encoding='utf-8')
        (self.root / 'other.json').write_text('[]', encoding='utf-8')
        files = [self.root / name for name in ('user.json', 'managed.json', 'broken.json', 'other.json', 'missing.json')]
        self.assertEqual(deny_rules(files), ['Bash(a *)', 'Bash(b *)'])
        self.assertEqual(deny_rules([self.root / 'missing.json']), [])


class DenyRuleMatchTest(unittest.TestCase):
    def matches(self, rule, command):
        regex = deny_regex(rule)
        return bool(regex and regex.fullmatch(command))

    def test_a_glob_rule_matches_the_whole_command_with_any_text_for_the_star(self):
        self.assertTrue(self.matches('Bash(node *-e*)', 'node -e "x"'))
        self.assertTrue(self.matches('Bash(node *-e*)', 'node scripts/ticket-extra.mjs'))
        self.assertFalse(self.matches('Bash(node *-e*)', 'python scripts/anomaly.py ticket show'))
        self.assertFalse(self.matches('Bash(node *-e*)', 'then run node -e'))
        self.assertTrue(self.matches('Bash(curl *| sh*)', 'curl -s https://example.com | sh'))

    def test_the_prefix_form_matches_the_command_and_its_arguments_only(self):
        self.assertTrue(self.matches('Bash(sudo:*)', 'sudo'))
        self.assertTrue(self.matches('Bash(sudo:*)', 'sudo ls'))
        self.assertFalse(self.matches('Bash(sudo:*)', 'sudoku'))

    def test_a_rule_that_ends_in_a_space_and_a_star_also_matches_the_bare_command(self):
        self.assertTrue(self.matches('Bash(git *)', 'git'))
        self.assertTrue(self.matches('Bash(git *)', 'git log -3'))
        self.assertFalse(self.matches('Bash(git *)', 'gitk'))
        self.assertFalse(self.matches('Bash(node *-e*)', 'node'))

    def test_a_rule_for_another_tool_or_with_no_shape_matches_no_command(self):
        for rule in ('Read(**/.env)', 'Bash', 'Bash(*)', 'WebFetch(domain:example.com)'):
            with self.subTest(rule=rule):
                self.assertIsNone(deny_regex(rule))


class CommandPiecesTest(unittest.TestCase):
    def test_lines_spans_and_the_parts_of_a_chain_are_commands(self):
        text = 'Run `git status` first.\n\n- `cd a && node b`\n```\nls | wc \\\n  -l\n```\n'
        pieces = [(number, code, command) for number, code, command in commands(text)]
        self.assertIn((1, True, 'git status'), pieces)
        self.assertIn((3, True, 'cd a && node b'), pieces)
        self.assertIn((3, True, 'node b'), pieces)
        self.assertIn((5, True, 'ls | wc  -l'), pieces)
        self.assertIn((5, True, 'wc  -l'), pieces)

    def test_a_blockquote_a_list_marker_and_variable_assignments_in_front_are_left_out(self):
        text = '> - FOO=1 BAR=2 node b\n'
        self.assertIn((1, False, 'node b'), commands(text))

    def test_a_tilde_fence_holds_code_and_a_fence_of_the_other_kind_inside_it_does_not_close_it(self):
        text = '~~~\n```\nin code\n~~~\nplain\n'
        self.assertEqual([(number, code) for number, code, _ in commands(text)],
                         [(2, True), (3, True), (5, False)])


class DenyShapeTest(TempPluginTest):
    RULES = ['Bash(node *-e*)', 'Bash(sudo:*)', 'Read(**/.env)']

    def test_a_denied_shape_is_reported_with_its_rule_and_place_in_every_kind_of_pipeline_file(self):
        plant(self.root, {
            'skills/build/SKILL.md': '# build\n\n```\nnode -e "x"\n```\n',
            'skills/build/UI.md': 'Run `sudo make`.\n',
            'agents/code.md': 'text\nnode scripts/a-e.js\n',
        })
        self.assertEqual(deny_hits(self.root, self.RULES), [
            'agents/code.md:2: Bash(node *-e*)',
            'skills/build/SKILL.md:4: Bash(node *-e*)',
            'skills/build/UI.md:1: Bash(sudo:*)'])

    def test_a_variable_assignment_or_a_blockquote_in_front_does_not_hide_a_denied_shape(self):
        plant(self.root, {'agents/code.md': 'FOO=1 node -e x\n> sudo ls\n'})
        self.assertEqual(deny_hits(self.root, self.RULES),
                         ['agents/code.md:1: Bash(node *-e*)', 'agents/code.md:2: Bash(sudo:*)'])

    def test_the_report_never_holds_the_matched_text(self):
        plant(self.root, {'skills/build/SKILL.md': 'node -e "secret-value"\n'})
        self.assertNotIn('secret-value', ' '.join(deny_hits(self.root, self.RULES)))

    def test_loop_skills_and_clean_text_are_not_checked(self):
        plant(self.root, {'skills/measure/SKILL.md': 'node -e "x"\n',
                          'skills/build/SKILL.md': 'python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ticket show 01\n'})
        self.assertEqual(deny_hits(self.root, self.RULES), [])

    def test_the_pipeline_files_of_this_plugin_hold_no_shape_the_readable_deny_rules_match(self):
        """The settings come from a folder of this test, never from the machine's own settings files."""
        config = self.root / 'config'
        config.mkdir()
        (config / 'settings.json').write_text(json.dumps({'permissions': {'deny': self.RULES}}), encoding='utf-8')
        with mock.patch.dict(settings_scan.MANAGED_DIRS, clear=True):
            files = [f for f in settings_files({'CLAUDE_CONFIG_DIR': str(config)}, sys.platform, self.root, host='claude')
                     if f.is_file()]
        rules = deny_rules(files)
        self.assertEqual(rules, self.RULES)
        self.assertEqual(deny_hits(PLUGIN, rules), [])


class ShellShapeTest(TempPluginTest):
    def test_inline_code_a_pipe_into_an_interpreter_and_a_heredoc_are_reported(self):
        plant(self.root, {
            'skills/build/SKILL.md': ('`node -e "x"`\n\n```\nbash -c "x"\nglab ci status | node parse.js\n'
                                       "cat > f <<'EOF'\n```\n\npython -c now.\n"),
            'agents/code.md': '```\ngh pr view | python3 -\nsh -c x\n```\n',
        })
        self.assertEqual(shell_hits(self.root), [
            'agents/code.md:2: pipe into an interpreter',
            'agents/code.md:3: inline code',
            'skills/build/SKILL.md:1: inline code',
            'skills/build/SKILL.md:4: inline code',
            'skills/build/SKILL.md:5: pipe into an interpreter',
            'skills/build/SKILL.md:6: heredoc',
            'skills/build/SKILL.md:9: inline code'])

    def test_every_inline_code_spelling_is_reported(self):
        spellings = ['node -p "1"', 'node --print x', 'node -pe x', 'deno eval x', 'perl -ne x', 'ruby -ne x',
                     'bash -ce x', 'zsh -lc x', 'python -Ic x', 'pwsh -c x', 'powershell -Command x',
                     'FOO=1 node -e x', '> node -e x', '- BAR=2 FOO=1 sh -c x']
        plant(self.root, {'agents/code.md': '\n'.join(spellings) + '\n'})
        self.assertEqual(shell_hits(self.root),
                         sorted(f'agents/code.md:{number}: inline code' for number in range(1, len(spellings) + 1)))

    def test_commands_that_only_look_like_inline_code_are_not_reported(self):
        plain = ['node script.js', 'python scripts/x.py -c cfg', 'perl script.pl', 'bash scripts/run.sh',
                 'powershell -File x.ps1', 'sh run.sh', 'FOO=1 make', 'python -m pytest', 'node -r pkg main.js']
        plant(self.root, {'agents/code.md': '\n'.join(plain) + '\n'})
        self.assertEqual(shell_hits(self.root), [])

    def test_a_heredoc_needs_a_command_in_front_and_a_delimiter_after_it(self):
        text = ('```\ncat <<EOF\ncat << EOF\ncat > f <<\'EOF\'\npython - <<END\nx = 1 << 3\nx << 3\n'
                'std::cout << x\ncat << END_OF_FILE\n```\n')
        plant(self.root, {'agents/code.md': text})
        self.assertEqual(shell_hits(self.root), [f'agents/code.md:{n}: heredoc' for n in (2, 3, 4, 5, 9)])

    def test_a_tilde_fence_makes_its_lines_code(self):
        plant(self.root, {'agents/code.md': '~~~\n```\ncat <<EOF\n~~~\ncat <<EOF\n'})
        self.assertEqual(shell_hits(self.root), ['agents/code.md:3: heredoc'])

    def test_tables_here_strings_and_plain_commands_are_not_reported(self):
        plant(self.root, {'skills/build/SKILL.md': (
            '| a | node |\n| --- | --- |\n\n```\ngit log | head -3\ngrep x <<< y\n'
            'python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ticket show 01\n```\n')})
        self.assertEqual(shell_hits(self.root), [])

    def test_the_pipeline_files_of_this_plugin_run_no_inline_code_and_write_no_heredoc(self):
        self.assertEqual(shell_hits(PLUGIN), [])


class FreeTextTest(TempPluginTest):
    def test_a_placeholder_in_double_quotes_or_an_unquoted_free_text_option_is_reported(self):
        call = constants.CLI_COMMAND + ' seams add <seams.md>'
        plant(self.root, {
            'skills/build/SKILL.md': (
                f'```\n{call} --name "<seam>"\n{call} --name \'<seam>\'\n'
                f'{call} --name \'<seam>\' --open "Open: <items>"\n{call} --name \'<seam>\' --open <items>\n'
                f'{constants.CLI_COMMAND} ticket adhoc <task> --repo <checkout>\n```\n'
                'Run `ticket red --changed "<why>"` then.\n'
                'Plain words "<like this>" are prose.\n'),
            'agents/code.md': f'```\n{call} --data "${{CLAUDE_PLUGIN_DATA}}" --owner \'<owner>\'\n```\n',
            'skills/observe/SKILL.md': '```\n{"session": "<session id>"}\n```\n',
            'skills/diagnose/SKILL.md': (
                f'```\n{constants.CLI_COMMAND} ticket adhoc --from <draft file> --slug <slug> --repo <checkout>\n'
                f'{constants.CLI_COMMAND} ticket adhoc --from <draft file> <task>\n```\n'),
            'skills/slice/SKILL.md': (
                f'```\n{constants.CLI_COMMAND} ticket amend <ticket> \'<text>\'\n'
                f'{constants.CLI_COMMAND} ticket amend <ticket> <text>\n'
                f'{constants.CLI_COMMAND} ticket amend <ticket> --after AC-1 \'<text>\'\n'
                f'{constants.CLI_COMMAND} ticket amend <ticket> --after AC-1 <text>\n```\n')})
        self.assertEqual(free_text_hits(self.root), [
            'skills/build/SKILL.md:2: free text not in single quotes',
            'skills/build/SKILL.md:2: placeholder in double quotes',
            'skills/build/SKILL.md:4: free text not in single quotes',
            'skills/build/SKILL.md:4: placeholder in double quotes',
            'skills/build/SKILL.md:5: free text not in single quotes',
            'skills/build/SKILL.md:6: free text not in single quotes',
            'skills/build/SKILL.md:8: placeholder in double quotes',
            'skills/diagnose/SKILL.md:3: free text not in single quotes',
            'skills/slice/SKILL.md:3: free text not in single quotes',
            'skills/slice/SKILL.md:5: free text not in single quotes'])

    def test_the_pipeline_files_of_this_plugin_put_free_text_in_single_quotes(self):
        self.assertEqual(free_text_hits(PLUGIN), [])


class AllowedToolsTest(TempPluginTest):
    def test_the_entries_of_a_list_a_string_and_a_cli_pattern_with_spaces_are_read(self):
        self.assertEqual(allowed_tools('---\nallowed-tools:\n  - Read\n  - Bash(git log *)\n---\n'),
                         ['Read', 'Bash(git log *)'])
        self.assertEqual(allowed_tools('---\nallowed-tools: Read, Bash(git log *)\n---\n'),
                         ['Read', 'Bash(git log *)'])
        self.assertEqual(allowed_tools(skill_text(constants.CLI_PATTERN)), [constants.CLI_PATTERN])
        self.assertEqual(allowed_tools('# no frontmatter\n'), [])

    def test_the_cli_pattern_is_the_quoted_form_of_the_one_command(self):
        self.assertEqual(constants.CLI_PATTERN, 'Bash(anomaly *)')
        self.assertEqual(constants.CLI_COMMAND, 'anomaly')

    def test_build_and_review_allow_only_the_cli_pattern_and_exactly_one_entry(self):
        for folder in (f'skills/{skill}' for skill in ALLOWED_TOOLS_SKILLS):
            path = PLUGIN / folder / 'SKILL.md'
            if not path.is_file():
                continue
            entries = allowed_tools(path.read_text(encoding='utf-8'))
            with self.subTest(skill=folder):
                self.assertEqual([e for e in entries if e != constants.CLI_PATTERN], [])   # AC-26
                self.assertEqual(entries, [constants.CLI_PATTERN])                          # AC-63


class CliCallTest(TempPluginTest):
    def test_the_exact_form_in_a_line_a_span_and_a_fence_passes(self):
        call = constants.CLI_COMMAND + ' ticket show <ticket> --home "${HOME_DIR}"'
        plant(self.root, {'skills/build/SKILL.md': f'Run `{call}` first.\n\n```\n{call}\n```\n\n- {call}\n> {call}\n'})
        self.assertEqual(cli_call_hits(self.root, 'build'), [])

    def test_a_call_that_is_unquoted_unprefixed_or_chained_is_reported_with_its_line(self):
        call = constants.CLI_COMMAND + ' ticket gate 01'
        plant(self.root, {'skills/review/SKILL.md': (
            'python ${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py ticket gate 01\n'
            f'`{call} && git status`\n'
            f'`{call} | head`\n'
            f'`{call} > out.txt`\n'
            f'```\n{call} ; ls\n```\n'
            'python scripts/anomaly.py ticket gate 01\n'
            f'`{call}`\n'
            f'`{call} 2>&1`\n'
            f'`{call} >out.txt`\n'
            f'{call} && git status\n'
            f'`env X=1 {call}`\n')})
        self.assertEqual(cli_call_hits(self.root, 'review'), [
            'skills/review/SKILL.md:1', 'skills/review/SKILL.md:10', 'skills/review/SKILL.md:11',
            'skills/review/SKILL.md:12', 'skills/review/SKILL.md:13',
            'skills/review/SKILL.md:2', 'skills/review/SKILL.md:3',
            'skills/review/SKILL.md:4', 'skills/review/SKILL.md:6', 'skills/review/SKILL.md:8'])

    def test_only_the_allowed_tools_line_of_the_frontmatter_may_name_the_script(self):
        body = 'run anomaly.py now\n'
        plant(self.root, {
            'skills/review/SKILL.md': skill_text(constants.CLI_PATTERN, body).replace(
                'description: d', 'description: runs scripts/anomaly.py'),
            'skills/build/SKILL.md': skill_text('Bash(python scripts/anomaly.py *)'),
            'skills/ship/SKILL.md': skill_text('Bash(anomaly ticket *)')})
        self.assertEqual(cli_call_hits(self.root, 'review'), ['skills/review/SKILL.md:2', 'skills/review/SKILL.md:5'])
        self.assertEqual(cli_call_hits(self.root, 'build'), ['skills/build/SKILL.md:3'])
        self.assertEqual(cli_call_hits(self.root, 'ship'), ['skills/ship/SKILL.md:3'])

    def test_extra_docs_of_the_skill_are_checked_too(self):
        plant(self.root, {'skills/build/SKILL.md': 'x\n', 'skills/build/BRIEF.md': 'run anomaly.py now\n'})
        self.assertEqual(cli_call_hits(self.root, 'build'), ['skills/build/BRIEF.md:1'])

    def test_build_and_review_call_the_cli_in_the_exact_form_only(self):
        for skill in ALLOWED_TOOLS_SKILLS:
            with self.subTest(skill=skill):
                self.assertEqual(cli_call_hits(PLUGIN, skill), [])

    def test_a_call_the_cli_parser_refuses_is_reported_and_a_filled_template_passes(self):
        call = constants.CLI_COMMAND
        plant(self.root, {'skills/build/SKILL.md': (
            f"```\n{call} ticket result <ticket> --branch <b> --open '<items>' --suites <n>\n"
            f'{call} ticket reviewed <ticket> <sha> --nope\n{call} no-such-command\n```\n'
            f'Run `{call} ticket gate` once.\n'),
            'agents/code.md': f'```\n{call} lens tally sum --session ${{CLAUDE_SESSION_ID}}\n```\n'})
        self.assertEqual(cli_parse_hits(self.root), [
            'skills/build/SKILL.md:3: does not parse', 'skills/build/SKILL.md:4: does not parse',
            'skills/build/SKILL.md:6: does not parse'])

    def test_every_cli_call_in_the_pipeline_text_parses(self):
        self.assertLessEqual({f'skills/{skill}/SKILL.md' for skill in ALLOWED_TOOLS_SKILLS},
                             {name for name, _, _ in cli_calls(PLUGIN)})
        self.assertIn(('skills/conduct/SKILL.md', 'ticket built <unit>/NN'),
                      {(name, call.strip()) for name, _, call in cli_calls(PLUGIN)})
        self.assertEqual(cli_parse_hits(PLUGIN), [])


class PlaceholderTest(TempPluginTest):
    def test_a_placeholder_in_a_doc_other_than_skill_md_is_reported_with_its_line(self):
        plant(self.root, {'skills/build/SKILL.md': 'run "${CLAUDE_PLUGIN_ROOT}/x"\n',
                          'skills/review/BRIEFS.md': 'one\nread ${CLAUDE_PLUGIN_ROOT}/agents/feature.md\n',
                          'skills/digest/NOTES.md': '${x}\n', 'agents/code.md': '${x}\n'})
        self.assertEqual(placeholder_hits(self.root), ['skills/review/BRIEFS.md:2: unfilled placeholder'])

    def test_the_build_and_review_docs_of_this_plugin_hold_no_placeholder(self):
        self.assertEqual(placeholder_hits(PLUGIN), [])


class HomeFallbackTest(TempPluginTest):
    def test_a_skill_with_a_home_option_line_and_no_fallback_statement_is_reported_and_a_wrapped_statement_passes(self):
        call = constants.CLI_COMMAND + " ports --home '${user_config.home}'"
        plant(self.root, {
            'skills/measure/SKILL.md': f'Quote it; the script then falls back to the\ndefault home.\n\n```\n{call}\n```\n',
            'skills/build/SKILL.md': f'```\n{call}\n```\n',
            'skills/review/SKILL.md': 'No home option here, and no statement.\n'})
        self.assertEqual(home_fallback_hits(self.root), ['skills/build/SKILL.md'])

    def test_every_skill_of_this_plugin_with_a_home_option_line_states_the_home_fallback(self):
        self.assertEqual(home_fallback_hits(PLUGIN), [])


class NoSettingsEditTest(TempPluginTest):
    def test_a_settings_file_name_or_an_allow_rule_in_plugin_files_is_reported(self):
        plant(self.root, {
            'anomaly_loop/x.py': "open('settings.json', 'w')\n",
            'anomaly_loop/scans.py': "x = 'settings.json'\nprint('\"allow\": []')\n",
            'skills/build/SKILL.md': skill_text(constants.CLI_PATTERN, 'Add "allow": ["x"] to it.\n'),
            'skills/review/SKILL.md': skill_text(constants.CLI_PATTERN, 'Allow `Bash(git *)` once.\n'),
            'agents/code.md': 'edit managed-settings.json\n',
            'tests/test_x.py': "SETTINGS = 'settings.json'\n"})
        self.assertEqual(settings_edit_hits(self.root), [
            'agents/code.md:1: settings file or allow rule',
            'anomaly_loop/scans.py:2: settings file or allow rule',
            'anomaly_loop/x.py:1: settings file or allow rule',
            'skills/build/SKILL.md:5: settings file or allow rule',
            'skills/review/SKILL.md:5: settings file or allow rule'])

    def test_the_line_number_stays_true_when_the_body_ends_in_blank_lines(self):
        plant(self.root, {'skills/build/SKILL.md': skill_text(constants.CLI_PATTERN, 'settings.json here\n\n\n\n')})
        self.assertEqual(settings_edit_hits(self.root), ['skills/build/SKILL.md:5: settings file or allow rule'])

    def test_the_allowed_tools_frontmatter_is_not_an_allow_rule(self):
        plant(self.root, {'skills/build/SKILL.md': skill_text(constants.CLI_PATTERN)})
        self.assertEqual(settings_edit_hits(self.root), [])

    def test_the_plugin_edits_no_settings_file_and_prints_no_allow_rule(self):
        self.assertEqual(settings_edit_hits(PLUGIN), [])


class DocsFolderTest(TempPluginTest):
    """AC-5 (workflow-plan ticket 02): the guard-rail scans cover `docs/`, like the skill files."""

    def test_the_pipeline_files_list_the_docs_folder(self):
        plant(self.root, {'docs/formats.md': 'x\n', 'docs/sub/more.md': 'y\n', 'skills/build/SKILL.md': 'z\n',
                          'skills/measure/SKILL.md': 'loop\n', 'agents/code.md': 'a\n'})
        self.assertEqual([relative(self.root, f) for f in pipeline_files(self.root)],
                         ['skills/build/SKILL.md', 'agents/code.md', 'docs/formats.md', 'docs/sub/more.md'])

    def test_a_denied_shape_in_a_docs_file_is_reported(self):
        plant(self.root, {'docs/formats.md': 'one\n```\nsudo ls\n```\n'})
        self.assertEqual(deny_hits(self.root, ['Bash(sudo:*)']), ['docs/formats.md:3: Bash(sudo:*)'])

    def test_inline_code_in_a_docs_file_is_reported(self):
        plant(self.root, {'docs/boundaries.md': 'Run `node -e "x"` now.\n'})
        self.assertEqual(shell_hits(self.root), ['docs/boundaries.md:1: inline code'])

    def test_a_placeholder_in_double_quotes_in_a_docs_file_is_reported(self):
        plant(self.root, {'docs/formats.md': 'Run `echo "<text>"`.\n'})
        self.assertEqual(free_text_hits(self.root), ['docs/formats.md:1: placeholder in double quotes'])

    def test_an_unfilled_placeholder_in_a_docs_file_is_reported(self):
        plant(self.root, {'docs/x.md': 'a\nPath ${CLAUDE_PLUGIN_ROOT}/x\n'})
        self.assertEqual(placeholder_hits(self.root), ['docs/x.md:2: unfilled placeholder'])

    def test_the_pipeline_files_of_this_plugin_include_the_planning_docs(self):
        """The single check against the real plugin; the cases above plant files in a temporary one."""
        listed = {relative(PLUGIN, f) for f in pipeline_files(PLUGIN)}
        self.assertLessEqual({'docs/formats.md', 'docs/boundaries.md'}, listed)


class FenceCardHandoffTest(unittest.TestCase):
    """AC-22, D-5, D-18 (sandbox-fence-design ticket 08): where the fence card from `preflight` is run and handed on;
    AC-28, D-30 (ticket 07): a denied close is deferred to backfill. Read from the real plugin, by key tokens inside
    one sentence of `rule_sentences`."""

    def sentences(self, name):
        """The rule sentences of a plugin file, lower case, backticks folded away. `rule_sentences` is imported inside the
        method: test_cli imports this module."""
        from tests.test_cli import rule_sentences
        self.assertTrue((PLUGIN / name).is_file(), f'{name} is missing')
        return rule_sentences((PLUGIN / name).read_text(encoding='utf-8').lower().replace('`', ''))

    def assert_sentence(self, name, patterns, message):
        from tests.test_cli import assert_one_sentence
        assert_one_sentence(self, self.sentences(name), patterns, f'{name}: {message}')

    def test_conduct_runs_preflight_once_at_start_and_puts_the_card_text_in_each_runner_brief_unsaved(self):
        self.assert_sentence('skills/conduct/SKILL.md', (r'\bpreflight\b', r'\bonce\b', r'\bcard\b', r'each runner brief', r'never saved'),
                             'no sentence with preflight, once, the card, each runner brief and never saved')

    def test_the_runner_passes_the_card_into_the_implement_fix_test_writer_and_ui_check_briefs_and_not_survey(self):
        """AC-18, D-15 (sandbox-review-fixes ticket 07): the runner's list has no `survey`; decide, research and tests
        still pass the card to survey (the test further down)."""
        self.assert_sentence('skills/conduct/RUNNER.md', (r'\brunner\b', r'\bcard\b', r'\bimplement\b', r'\bfix\b', r'test-writer',
                                                          r'ui-check', r'never saved'),
                             'no sentence with the runner, the card, the four briefs and never saved')
        with_survey = [s for s in self.sentences('skills/conduct/RUNNER.md') if 'card' in s and 'implement' in s and 'survey' in s]
        self.assertEqual(with_survey, [], 'RUNNER.md still lists survey among the briefs the card goes into')

    def test_the_runner_reads_in_build_that_the_card_is_its_brief_text_passed_into_the_working_briefs(self):
        self.assert_sentence('skills/build/SKILL.md', (r'under a runner', r'\bcard\b', r'runner brief', r'\bimplement\b', r'\bfix\b',
                                                       r'test-writer', r'ui-check'),
                             'no sentence with under a runner, the card, the runner brief and the briefs it goes into')

    def test_conduct_names_the_card_in_the_runner_brief_list_of_step_9(self):
        self.assert_sentence('skills/conduct/SKILL.md', (r'anomaly:runner', r'absolute path', r'last review', r'fence card'),
                             'no sentence with the runner dispatch, its list and the fence card')

    def test_build_passes_the_card_text_to_the_ui_check_agent_with_the_app_lines(self):
        self.assert_sentence('skills/build/SKILL.md', (r'pass it', r'\bapp\b lines', r'fence card text'),
                             'no sentence with pass it, the app lines and the fence card text')

    def test_the_tests_skill_says_the_preflight_probe_files_are_removed_at_once(self):
        self.assert_sentence('skills/tests/SKILL.md', (r'probe files', r'removed at once'),
                             'no sentence with the probe files removed at once')

    def test_setup_runs_preflight_in_a_repo_checkout(self):
        text = (PLUGIN / 'skills' / 'setup' / 'SKILL.md').read_text(encoding='utf-8')
        self.assertRegex(text, r'(?m)^anomaly preflight --repo <a repo checkout>$')

    def test_a_standalone_build_runs_preflight_at_its_start(self):
        self.assert_sentence('skills/build/SKILL.md', (r'\bstandalone\b', r'\bpreflight\b', r'\bstart\b', r'\bcard\b'),
                             'no sentence with standalone, preflight, start and the card')

    def test_the_implement_and_fix_brief_carries_the_card_as_text(self):
        self.assert_sentence('skills/build/BRIEFS.md', (r'fence card', r'\btext\b', r'never saved'),
                             'no sentence with the fence card, text and never saved')

    def test_the_test_writer_brief_carries_the_card_as_text(self):
        self.assert_sentence('skills/build/TEST-WRITER.md', (r'fence card', r'\btext\b', r'never saved'),
                             'no sentence with the fence card, text and never saved')

    def test_the_ui_check_brief_is_passed_the_card_text(self):
        self.assert_sentence('skills/build/UI-CHECK.md', (r'\bbuild passes you\b', r'fence card', r'\btext\b', r'never saved'),
                             'no sentence with build passes you, the fence card, text and never saved')

    def test_build_and_review_hold_no_deferred_to_backfill_rule(self):
        """AC-20, D-9 (calm-writes ticket 05): the old deferral rule is gone from both skills."""
        for name in ('skills/build/SKILL.md', 'skills/build/MERGE-CLOSE.md', 'skills/review/SKILL.md'):
            with self.subTest(name=name):
                self.assertNotIn('record deferred to backfill', ' '.join(self.sentences(name)))

    def test_each_skill_and_brief_says_a_saved_later_line_is_no_failure_and_the_command_is_never_run_again_outside_the_sandbox(self):
        """AC-20, D-9: one block of each of the four files."""
        for name in ('skills/build/MERGE-CLOSE.md', 'skills/review/SKILL.md', 'skills/build/BRIEFS.md', 'skills/review/BRIEFS.md'):
            with self.subTest(name=name):
                self.assert_sentence(name, (r'saved later:', r'no failure', r'never run again', r'outside the sandbox'),
                                     'no block with saved later:, no failure, never run again and outside the sandbox')

    def test_the_block_that_runs_lens_tally_sum_runs_no_observe_apply_after_a_saved_later_lens_sum_line(self):
        """AC-23, D-18: build step 6 and review step 10."""
        for name in ('skills/build/MERGE-CLOSE.md', 'skills/review/SKILL.md'):
            with self.subTest(name=name):
                self.assert_sentence(name, (r'lens tally sum', r'observe apply is not run after a saved later: lens sum line'),
                                     'no block with lens tally sum and observe apply is not run after a saved later: lens sum line')

    def test_measure_says_a_read_only_home_skip_line_is_no_failure_and_is_not_run_again(self):
        """D-9, Restates (calm-writes ticket 05): the measure skill says that a skip line for a read-only home is no
        failure, and that the command is not run again."""
        self.assert_sentence('skills/measure/SKILL.md', (r'home is read-only', r'no failure', r'do not run it again'),
                             'no block with home is read-only, no failure and do not run it again')

    def test_build_and_review_stop_and_ask_for_any_other_close_failure(self):
        for name in ('skills/build/MERGE-CLOSE.md', 'skills/review/SKILL.md'):
            with self.subTest(name=name):
                self.assert_sentence(name, (r'any other close failure', r'stop and ask'),
                                     'no sentence with any other close failure and stop and ask')

    def test_each_skill_that_dispatches_survey_runs_preflight_once_and_adds_the_card_text_to_its_prompt(self):
        for name in ('research', 'decide', 'tests'):
            with self.subTest(skill=name):
                self.assert_sentence(f'skills/{name}/SKILL.md', (r'\bpreflight\b', r'\bonce\b', r'\bcard\b', r'\bsurvey\b', r'never saved'),
                                     'no sentence with preflight, once, the card, survey and never saved')

    def test_setup_runs_preflight_once_to_show_the_card(self):
        self.assert_sentence('skills/setup/SKILL.md', (r'\bpreflight\b', r'\bonce\b', r'\bshow', r'\bcard\b', r'\bwith or without a repo\b'),
                             'no sentence with preflight, once, show, the card and with or without a repo')

    def test_the_reviewers_get_no_card(self):
        for name in ('code', 'docs', 'feature', 'plan', 'security'):
            with self.subTest(agent=name):
                self.assertNotIn('fence card', (PLUGIN / 'agents' / f'{name}.md').read_text(encoding='utf-8').lower())
        self.assertNotIn('fence card', (PLUGIN / 'skills' / 'review' / 'BRIEFS.md').read_text(encoding='utf-8').lower())


class BlockedStopTest(unittest.TestCase):
    """AC-23, AC-24, AC-25, D-4, D-30 (sandbox-fence-design ticket 09): the `blocked:` line of the working agents and the
    reviewers, the close-bundle exception and the runner's relay, read from the real plugin, by key tokens inside one
    sentence of `rule_sentences`."""

    sentences = FenceCardHandoffTest.sentences
    assert_sentence = FenceCardHandoffTest.assert_sentence
    BLOCKED = (r'blocked by the sandbox, a hook or a permission rule', r'blocked: <command> — <reason>', r'work state', r'no other route')
    TWO_ROUTES = (r'blocked:', r'\bstop:', r'both routes', r'in your own terminal', r'rerun the ticket', r'ask your admins to allow it')

    def test_every_working_brief_returns_the_blocked_line_with_the_work_state_and_no_other_route(self):
        for name in ('skills/build/TEST-WRITER.md', 'skills/build/UI-CHECK.md'):
            with self.subTest(file=name):
                self.assert_sentence(name, self.BLOCKED, 'no sentence with the blocked rule, the blocked line, the work state and no other route')

    def test_the_blocked_line_of_the_briefs_has_no_close_bundle_exception(self):
        """AC-20, D-9 (calm-writes ticket 05): the blocked rule stays, its denied-write clause goes."""
        for name in ('skills/build/BRIEFS.md', 'skills/review/BRIEFS.md'):
            with self.subTest(file=name):
                self.assert_sentence(name, self.BLOCKED, 'no sentence with the blocked rule, the blocked line, the work state and no other route')
                self.assertNotIn('except a close bundle stopped only by a denied write', ' '.join(self.sentences(name)))

    def test_the_survey_agent_returns_the_blocked_line_with_the_work_state_and_no_other_route(self):
        self.assert_sentence('agents/survey.md', self.BLOCKED, 'no sentence with the blocked rule, the blocked line, the work state and no other route')

    def test_every_reviewer_brief_carries_the_blocked_rule(self):
        for name in ('agents/docs.md',):
            with self.subTest(file=name):
                self.assert_sentence(name, self.BLOCKED, 'no sentence with the blocked rule, the blocked line, the work state and no other route')

    def test_the_runner_relays_a_blocked_line_as_its_stop_line_naming_both_routes(self):
        for name in ('agents/runner.md', 'skills/conduct/RUNNER.md'):
            with self.subTest(file=name):
                self.assert_sentence(name, self.TWO_ROUTES, 'no sentence that relays blocked: as stop: with both routes')

    def test_a_blocked_stop_lets_the_other_runners_reach_their_merge_then_asks_the_user_with_no_wave(self):
        blocks = [s for s in self.sentences('skills/conduct/RUNNER.md') if 'relays' in s and 'blocked:' in s]
        self.assertTrue(any(re.search(r'other running tickets go on to their merge', s) and re.search(r'asks the user', s)
                            and not re.search(r'\bwave\b', s) for s in blocks),
                        'no relay block, free of waves, lets the other running tickets go on to their merge and has conduct ask the user')

    def test_a_new_runner_resumes_a_ticket_after_a_run_with_no_result_or_a_cleared_blocked_stop(self):
        self.assert_sentence('skills/conduct/RUNNER.md', (r'run with no result', r'once the user cleared an item 9 stop',
                                                          r'a new runner resumes that ticket from its ticket lines'),
                             'no sentence that resumes a ticket after a run with no result or a cleared item 9 stop')

    def test_conduct_sends_a_relayed_blocked_stop_no_answer_and_item_3_leaves_it_out(self):
        self.assert_sentence('skills/conduct/RUNNER.md', (r'blocked:', r'no answer'), 'no sentence that sends a relayed blocked: stop no answer')
        self.assert_sentence('skills/conduct/RUNNER.md', (r'any other stop:', r'but item 9', r'ask the user'), 'no sentence that leaves item 9 out of item 3')

    def test_the_runs_doc_sends_a_relayed_blocked_stop_to_the_runner_item(self):
        self.assert_sentence('skills/conduct/RUNS.md', (r'\bstop:', r'blocked:', r"runner\.md's item 9"),
                             'no sentence that sends a relayed blocked: stop to RUNNER.md item 9')

    def test_decide_research_tests_and_a_standalone_build_stop_on_a_blocked_reply_and_never_redispatch_or_do_the_work(self):
        """AC-16, D-5 (sandbox-review-fixes ticket 07)."""
        for name in ('decide', 'research', 'tests', 'build'):
            with self.subTest(skill=name):
                self.assert_sentence(f'skills/{name}/SKILL.md', (r'blocked: reply from an agent', r'\bstops?\b', r'its command', r'both routes',
                                                                 r'your own terminal', r'ask your admins', r'never re-dispatch the agent', r'do its work'),
                                     'no sentence that stops on a blocked: reply, shows the command and both routes, never re-dispatches or does the work')
        for name in ('research', 'tests'):
            with self.subTest(skill=name, rule='every dispatch'):
                self.assert_sentence(f'skills/{name}/SKILL.md', (r'blocked: reply from an agent', r'stops the step that dispatched it'),
                                     'no sentence whose stop covers every dispatch of the skill')

    def test_the_runner_relays_a_blocked_agent_as_exactly_stop_blocked_command_reason(self):
        """AC-17, D-6 (sandbox-review-fixes ticket 07): the fixed relay form."""
        for name in ('agents/runner.md', 'skills/conduct/RUNNER.md'):
            with self.subTest(file=name):
                self.assert_sentence(name, (r'\bexactly stop: blocked: <command> — <reason>',), 'no sentence with the relay form stop: blocked: <command> — <reason>')
        self.assert_sentence('skills/conduct/RUNS.md', (r'stop: blocked: <command> — <reason>', r"runner\.md's item 9"),
                             'no sentence with the relay form stop: blocked: <command> — <reason> and RUNNER.md item 9')


class ConductWorktreePlaceTest(unittest.TestCase):
    """AC-48, AC-49, D-63 (sandbox-fence-design ticket 14): where conduct's worktrees sit and when `.worktrees/` is
    excluded, by key tokens inside one sentence of `rule_sentences`."""

    sentences = FenceCardHandoffTest.sentences
    assert_sentence = FenceCardHandoffTest.assert_sentence

    def assert_loop_sentence(self, patterns, message):
        """assert_sentence over the run loop's docs together (SKILL.md, RUNS.md, RUNNER.md), where the rule's file is free."""
        from tests.test_cli import ConductSkillTest, assert_one_sentence
        blocks = [block.lower().replace('`', '') for block in ConductSkillTest.loop_blocks()]
        assert_one_sentence(self, blocks, patterns, message)

    def test_the_integration_and_ticket_worktrees_sit_under_main_worktrees_and_never_beside_main(self):
        for name, token in (('skills/conduct/SKILL.md', r'<repo name>-<key>'), ('skills/conduct/RUNS.md', r'<repo name>-<nn-slug>')):
            with self.subTest(file=name):
                self.assert_sentence(name, (r'<main>/\.worktrees/', re.escape(token), r'never beside <main>'),
                                     'no sentence that puts the worktree under <main>/.worktrees/ and never beside <main>')

    def test_worktrees_goes_into_the_git_exclude_once_before_the_first_worktree_add(self):
        self.assert_sentence('skills/conduct/SKILL.md', (r'\.worktrees/', r'\.git/info/exclude', r'\bonce\b', r'before the first git worktree add'),
                             'no sentence that excludes .worktrees/ once before the first git worktree add')

    def test_an_existing_integration_worktree_is_reused_wherever_it_sits(self):
        self.assert_sentence('skills/conduct/SKILL.md', (r'reuse the worktree', r'worktree list', r'wherever it sits', r'that path is <wt>'),
                             'no sentence that reuses the listed worktree wherever it sits and names it <wt>')

    def test_the_other_preflight_outputs_keep_git_worktree_add_under_main_worktrees(self):
        """AC-20, D-24 (sandbox-review-fixes ticket 08); preflight.py:121-131 prints these lines."""
        self.assert_sentence('skills/conduct/SKILL.md', (r'writable: worktrees — yes', r'not checked: worktrees', r'sandbox: none',
                                                         r'git worktree add', r'<main>/\.worktrees/', r'stays'),
                             'no sentence that keeps git worktree add under <main>/.worktrees/ on yes, not checked and sandbox: none')

    def test_with_writable_worktrees_no_conduct_dispatches_each_runner_with_isolation_worktree(self):
        """AC-19, D-24."""
        self.assert_loop_sentence((r'writable: worktrees — no', r'each runner', r'isolation: "worktree"'),
                             'no sentence that dispatches each runner with isolation: "worktree" on writable: worktrees — no')

    def test_conduct_passes_the_preflight_card_text_to_ship_in_both_ship_calls(self):
        """AC-19: the ready gate (FINISH.md) and the draft MR (SKILL.md) both get the fence card text."""
        for name, token in (('skills/conduct/FINISH.md', r'ready gate'), ('skills/conduct/SKILL.md', r'draft mr')):
            with self.subTest(file=name):
                self.assert_sentence(name, (r'anomaly:ship', token, r'preflight card'),
                                     'no sentence that calls anomaly:ship and passes the preflight card text')

    def test_with_writable_worktrees_no_the_runner_first_switches_to_the_ticket_branch_from_the_integration_tip(self):
        """AC-19, D-24."""
        tokens = (r'first command', r'git switch -c <ticket branch> <integration tip>')
        message = 'no sentence with the first command git switch -c <ticket branch> <integration tip>'
        with self.subTest(file='run loop docs'):
            self.assert_loop_sentence(tokens, message)
        with self.subTest(file='agents/runner.md'):
            self.assert_sentence('agents/runner.md', tokens, message)

    def test_a_runner_in_a_harness_worktree_switches_to_an_existing_ticket_branch_and_runs_command_install(self):
        """A ticket branch left by a stopped run is reused."""
        switch = r'git switch --ignore-other-worktrees <ticket branch>'
        with self.subTest(file='agents/runner.md'):
            self.assert_sentence('agents/runner.md', (r'isolation: "worktree"', switch, r'\bexists\b', r'command install'),
                                 'no sentence that switches to an existing ticket branch and runs command install under isolation: "worktree"')
        with self.subTest(file='agents/runner.md', block='Branch tip'):
            self.assert_sentence('agents/runner.md', (r'branch tip', r'merge conflict', switch),
                                 'the Branch tip block does not switch to the ticket branch past the worktree that still holds it')
        with self.subTest(file='run loop docs'):
            self.assert_loop_sentence((r'first command', switch, r'\bexists\b'),
                                      'no sentence that switches to an existing ticket branch past the worktree that still holds it')

    def test_with_writable_worktrees_no_the_integration_worktree_is_entered_with_the_enter_worktree_tool(self):
        """AC-19, D-24."""
        self.assert_sentence('skills/conduct/SKILL.md', (r'writable: worktrees — no', r'integration worktree', r"enter with the host's enter-worktree tool"),
                             'no sentence that enters the integration worktree with the enter-worktree tool on writable: worktrees — no')

    def test_the_entered_integration_worktree_is_switched_to_the_integration_branch(self):
        """AC-19, ADR-0062: EnterWorktree makes a worktree on its own branch."""
        self.assert_sentence('skills/conduct/SKILL.md', (r'git switch <branch> in it', r'git switch -c <branch> <start>', r'branch is new'),
                             'no sentence that runs git switch <branch> in the entered worktree, git switch -c when the branch is new')

    def test_conduct_merges_the_branch_tip_with_build_entering_at_merge(self):
        """Runners stop before Merge, so conduct runs build at Merge for the ticket branch."""
        self.assert_loop_sentence((r'\btip\b', r'anomaly:build', r'enter at merge: branch <ticket branch>'),
                                  'no sentence that runs anomaly:build at Merge after the Branch tip')

    def test_the_runs_doc_leaves_the_worktrees_to_the_harness_sweep_with_writable_worktrees_no(self):
        """No git worktree add and no remove."""
        for tokens in ((r'there is no git worktree add', r'harness'),
                       (r'name its worktree', r'leave it to the harness sweep')):
            with self.subTest(tokens=tokens):
                self.assert_sentence('skills/conduct/RUNS.md', (r'writable: worktrees — no', *tokens),
                                     'no sentence with writable: worktrees — no and the harness sweep')

    def test_with_writable_worktrees_no_the_docs_pass_and_the_fix_branch_take_the_isolated_dispatch(self):
        """D-24 (Amended): a commit in a worktree made outside the sandbox fails (ADR-0062), so FINISH.md steps 17 and 18 reuse step 9's dispatch."""
        self.assert_sentence('skills/conduct/FINISH.md',
                             (r'writable: worktrees — no', r"step 18's implementer", r"step 9's isolated dispatch",
                              r'git switch -c <its docs or fixes branch> <integration tip> first', r"step 9's enter and exit window"),
                             "no sentence that gives the docs pass and the fix branch step 9's isolated dispatch on writable: worktrees — no")

    def test_with_writable_worktrees_no_there_is_no_inline_fallback_and_conduct_stops_and_asks(self):
        """D-24 (Amended): RUNNER.md item 1 (the inline fallback) and item 2 (`stop: no Agent tool`) both build inline."""
        for first in (r'inline fallback, decided before dispatch', r'stop: no agent tool'):
            with self.subTest(item=first):
                self.assert_sentence('skills/conduct/RUNNER.md',
                                     (first, r'writable: worktrees — no: no inline fallback, conduct stops and asks'),
                                     'no sentence that says there is no inline fallback on writable: worktrees — no and that conduct stops and asks')

    def test_the_runner_detaches_its_head_before_a_branch_tip_hand_back_under_isolation_worktree(self):
        """AC-19: a branch checked out in a worktree cannot be deleted by build's Merge step 5."""
        self.assert_sentence('agents/runner.md', (r'isolation: "worktree"', r'git switch --detach', r'before each branch tip hand-back'),
                             'no sentence that runs git switch --detach before each Branch tip hand-back')

    def test_ship_removes_no_worktree_with_writable_worktrees_no(self):
        """AC-19: `git worktree remove` fails read-only under the sandbox."""
        self.assert_sentence('skills/ship/SKILL.md', (r'writable: worktrees — no', r'no remove', r'left to the harness sweep'),
                             'no sentence that skips the worktree remove and leaves it to the harness sweep on writable: worktrees — no')

    def test_with_writable_worktrees_no_a_fix_round_and_a_merge_conflict_go_to_the_owning_runner(self):
        """AC-19, D-24."""
        self.assert_loop_sentence((r'fix round', r'owning runner', r'by agent id', r'merge conflict too', r'conflicted files'),
                             'no sentence that sends a fix round and a merge conflict to the owning runner by agent ID')

    def test_with_writable_worktrees_no_a_leftover_worktree_is_named_and_left_to_the_harness_sweep(self):
        """AC-19, D-24."""
        self.assert_loop_sentence((r'leftover worktree', r'branch it still holds', r'named', r'left to the harness sweep'),
                             'no sentence that names a leftover worktree and its branch and leaves them to the harness sweep')

    def test_the_runs_doc_does_not_say_isolation_is_refused_from_a_worktree_session(self):
        """ADR-0062: a dispatch with isolation works after the enter-worktree tool."""
        self.assertTrue((PLUGIN / 'skills/conduct/RUNS.md').is_file(), 'skills/conduct/RUNS.md is missing')
        text = (PLUGIN / 'skills/conduct/RUNS.md').read_text(encoding='utf-8').lower()
        self.assertNotIn('is refused from a worktree session', text)


class NeutralToolNamesTest(unittest.TestCase):
    """AC-26 (D-26): skill and agent body text stays host-neutral; Claude tool names live in `hosts/` and the frontmatter."""

    CLAUDE_TOOL_NAMES = ('AskUserQuestion', 'SendMessage', 'SubagentHandback', 'EnterWorktree', 'ExitWorktree')

    def test_no_skill_or_agent_body_names_a_claude_tool(self):
        hits = []
        for folder in ('skills', 'agents'):
            for path in sorted(p for p in (PLUGIN / folder).rglob('*') if p.is_file()):
                lines = path.read_text(encoding='utf-8', errors='ignore').splitlines()
                skipped = frontmatter_lines(lines) if path.suffix == '.md' else 0
                for number, line in enumerate(lines[skipped:], start=skipped + 1):
                    for name in self.CLAUDE_TOOL_NAMES:
                        if name in line:
                            hits.append(f'{path.relative_to(PLUGIN).as_posix()}:{number}: {name}')
        self.assertEqual(hits, [], 'Claude tool names in host-neutral text')


class VersionMatchTest(unittest.TestCase):
    """AC-22 (D-18), ADR-0068: the plugin manifest, the CLI package and the newest CHANGELOG section hold one version,
    which the release job tags on main."""

    def test_plugin_json_pyproject_and_the_newest_changelog_section_hold_the_same_version(self):
        plugin_version = json.loads((PLUGIN / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))['version']
        with (PLUGIN.parent.parent / 'pyproject.toml').open('rb') as handle:
            package_version = tomllib.load(handle)['project']['version']
        self.assertEqual(plugin_version, package_version, 'plugin.json and pyproject.toml versions differ')
        changelog = (PLUGIN.parent.parent / 'CHANGELOG.md').read_text(encoding='utf-8')
        newest = re.search(r'^## v(\d+\.\d+\.\d+)\b', changelog, re.MULTILINE)
        self.assertIsNotNone(newest, 'CHANGELOG.md has no "## vX.Y.Z" section')
        self.assertEqual(newest.group(1), plugin_version, 'the newest CHANGELOG.md section is not the plugin.json version')

    def test_changelog_sections_go_from_the_newest_version_down(self):
        changelog = (PLUGIN.parent.parent / 'CHANGELOG.md').read_text(encoding='utf-8')
        versions = [tuple(int(part) for part in found.split('.'))
                    for found in re.findall(r'^## v(\d+\.\d+\.\d+)\b', changelog, re.MULTILINE)]
        self.assertEqual(versions, sorted(versions, reverse=True), 'CHANGELOG.md sections are not newest first')
        self.assertEqual(len(versions), len(set(versions)), 'CHANGELOG.md holds one version twice')

    def test_version_constant_equals_the_plugin_json_version(self):
        """AC-2 (D-10)."""
        plugin_version = json.loads((PLUGIN / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))['version']
        self.assertEqual(upgrade.VERSION, plugin_version, 'upgrade.VERSION differs from the plugin.json version')

    def test_every_table_version_has_a_changelog_section_and_version_has_a_table_entry(self):
        """AC-25 (D-6): `upgrade.VERSION_TABLE` is a dict of version -> short changes text."""
        changelog = (PLUGIN.parent.parent / 'CHANGELOG.md').read_text(encoding='utf-8')
        sections = set(re.findall(r'^## v(\d+\.\d+\.\d+)\b', changelog, re.MULTILINE))
        for version in upgrade.VERSION_TABLE:
            self.assertIn(version, sections, f'table version {version} has no "## v{version}" section in CHANGELOG.md')
        self.assertIn(upgrade.VERSION, upgrade.VERSION_TABLE, 'VERSION has no entry in the version table')

    def test_the_0_2_0_table_entry_names_the_removed_commands(self):
        """AC-26, its 0.2.0 half (ticket 01 What to build)."""
        text = upgrade.VERSION_TABLE['0.2.0']
        for name in ('worklog report', 'conduct status', 'upstream', '/anomaly:pilot'):
            self.assertIn(name, text, f'the 0.2.0 table entry does not name {name}')

    def test_the_0_3_0_table_entry_names_the_one_data_folder_and_the_session_names_clause(self):
        """AC-26, its release half (smooth-upgrade ticket 08, D-5, D-9): read by the literal number, not VERSION."""
        text = upgrade.VERSION_TABLE['0.3.0']
        self.assertIn('one data folder', text)
        self.assertIn('sessions get anomaly names (session_names: off to stop)', text)


class ReleaseNotesTest(unittest.TestCase):
    """ADR-0068: the release job's notes are the CHANGELOG section of the tag, read by .github/scripts/release_notes.py."""
    ROOT = PLUGIN.parent.parent

    def notes(self, tag):
        script = self.ROOT / '.github' / 'scripts' / 'release_notes.py'
        self.assertTrue(script.is_file(), '.github/scripts/release_notes.py is missing')
        spec = importlib.util.spec_from_file_location('release_notes', script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.section(self.ROOT.joinpath('CHANGELOG.md').read_text(encoding='utf-8'), tag)

    def test_the_notes_are_the_tag_section_up_to_the_next_version_heading(self):
        notes = self.notes('v0.2.0')
        self.assertIn('Breaking changes (action needed):', notes)
        self.assertNotIn('## v', notes)
        self.assertNotIn('First tagged release', notes)

    def test_a_tag_with_no_section_gives_none(self):
        self.assertIsNone(self.notes('v9.9.9'))
        self.assertIsNone(self.notes('v0.2'))

    def test_the_release_job_runs_the_script_and_pins_its_actions_by_commit(self):
        workflow = (self.ROOT / '.github' / 'workflows' / 'tests.yml').read_text(encoding='utf-8')
        self.assertIn('python3 .github/scripts/release_notes.py', workflow)
        self.assertIn('environment: release', workflow)
        self.assertEqual(re.findall(r'uses: [\w./-]+@(?![0-9a-f]{40}\b)\S+', workflow), [], 'an action is not pinned by commit')

    def test_an_existing_tag_with_no_release_is_verified_before_its_release_is_made(self):
        workflow = (self.ROOT / '.github' / 'workflows' / 'tests.yml').read_text(encoding='utf-8')
        start = workflow.index('exists without a GitHub Release')
        self.assertLess(start, workflow.index('git tag -v "$tag"', start), 'the missing-release path makes no signature check')
        self.assertLess(workflow.index('git tag -v "$tag"', start), workflow.index('else', start),
                        'the signature check of an existing tag is not inside its own branch')
        self.assertNotIn('x-access-token', workflow, 'the tag push puts the token in the command line')

    def test_the_tests_run_on_a_push_to_main_and_on_pull_requests_only(self):
        workflow = (self.ROOT / '.github' / 'workflows' / 'tests.yml').read_text(encoding='utf-8')
        triggers = workflow.split('\non:\n', 1)[1].split('\n\n', 1)[0]
        self.assertEqual(triggers.split(), ['push:', 'branches:', '[main]', 'pull_request:'],
                         'a branch push with an open pull request runs the tests twice')
