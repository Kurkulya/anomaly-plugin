"""Acceptance tests for `anomaly host install`, Codex host registration, and multi-host docs (AC-14, AC-15, D-7, D-10)."""
import ast
import contextlib
import dataclasses
import importlib
import io
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from anomaly_loop import cli, constants, frontmatter, host_cmd, hosts, paths
from anomaly_loop.hosts.base import PackagingSpec
from tests.fixtures import PLUGIN, assert_cli_error, run_cli

REPO_ROOT = PLUGIN.parent.parent
CLAUDE_FRONTMATTER_KEYS = ('allowed-tools', 'tools', 'disallowedTools')


def _assert_no_print_or_exit_in_node(case, node, location):
    """D-10: fail when an AST subtree calls print/exit/quit/.exit() or raises SystemExit."""
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            if isinstance(child.func, ast.Name) and child.func.id in ('print', 'exit', 'quit'):
                case.fail(f'{location}:{child.lineno}: forbidden {child.func.id}() call')
            if isinstance(child.func, ast.Attribute) and child.func.attr == 'exit':
                case.fail(f'{location}:{child.lineno}: forbidden .exit() call')
        if isinstance(child, ast.Raise) and isinstance(child.exc, ast.Call):
            if isinstance(child.exc.func, ast.Name) and child.exc.func.id == 'SystemExit':
                case.fail(f'{location}:{child.lineno}: forbidden SystemExit')


def _help_actions(*argv):
    """Positional subcommand/action names printed by `<argv> --help`."""
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main([*argv, '--help'], environ={})
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class HostRegistryAndCodexTest(unittest.TestCase):
    """AC-14, D-10: `host` subcommand registration and `codex` 5-plug Host integration."""

    def test_cli_registers_host_subcommand_and_help_lists_install(self):
        """AC-14: `cli.COMMAND_MODULES` maps `'host'` to `'host_cmd'` and `anomaly host --help` lists `install`."""
        self.assertEqual(cli.COMMAND_MODULES.get('host'), 'host_cmd')
        code, out, err = _help_actions('host')
        self.assertEqual(code, 0, err)
        self.assertIn('positional arguments:', out)
        section = out.split('positional arguments:', 1)[1].split('\noptions:', 1)[0]
        actions = re.findall(r'^ {4}([\w-]+)(?:\s|$)', section, re.M)
        self.assertIn('install', actions, out)

    def test_codex_host_is_registered_conforms_to_five_plug_protocol_and_is_pure(self):
        """AC-14, D-10: `anomaly_loop.hosts.codex` is registered in `hosts.HOSTS`, conforms to `Host`, and is AST-pure."""
        base = importlib.import_module('anomaly_loop.hosts.base')
        codex_mod = importlib.import_module('anomaly_loop.hosts.codex')

        self.assertIn('codex', hosts.HOSTS)
        host = hosts.get_host('codex')
        self.assertEqual(host.name, 'codex')
        self.assertIs(hosts.HOSTS['codex'], host)
        self.assertIs(codex_mod.HOST, host)
        self.assertIsInstance(host, base.Host)

        self.assertIsInstance(host.packaging, base.PackagingSpec)
        self.assertTrue(host.packaging.skills_dir, 'codex PackagingSpec.skills_dir must be non-empty')
        self.assertTrue(host.packaging.agents_dir, 'codex PackagingSpec.agents_dir must be non-empty')
        for key in CLAUDE_FRONTMATTER_KEYS:
            self.assertIn(key, host.packaging.strip_frontmatter_keys)

        self.assertEqual(host.capabilities, base.HostCapabilities(False, False))
        self.assertIsNone(host.hooks)
        self.assertIsNone(host.transcript)
        self.assertIsNone(host.replay)

        non_fallback_roles = {role for role, _ in constants.MODEL_ROLES if role not in constants.MODEL_FALLBACKS}
        self.assertEqual(set(host.role_defaults), non_fallback_roles)
        for role, model in host.role_defaults.items():
            with self.subTest(role=role, model=model):
                self.assertTrue(host.valid_model(model), f'codex default {model!r} for {role} is invalid')
        self.assertTrue(host.valid_model('gpt-5 high'))
        self.assertTrue(host.valid_model('o3 low'))
        for invalid in ('', '   ', 'gpt-5 turbo', 'a b c'):
            with self.subTest(invalid_model=invalid):
                self.assertFalse(host.valid_model(invalid))

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            warnings = host.env_warnings({'CLAUDE_CODE_EFFORT_LEVEL': 'high'})
        self.assertEqual((out.getvalue(), err.getvalue()), ('', ''))
        self.assertEqual(tuple(warnings), ())


class HostInstallCommandTest(unittest.TestCase):
    """AC-14, D-7, D-10: `anomaly host install <host> [--target <dir>]` and pure-data install helper."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name)

    def _core_skill_names(self):
        return sorted(path.parent.name for path in (PLUGIN / 'skills').glob('*/SKILL.md'))

    def _agent_names(self):
        return sorted(path.name for path in (PLUGIN / 'agents').glob('*.md'))

    def _installed_dirs(self, target, host_name):
        """Return `(skills_root, agents_root)` installed under `target` for `host_name`."""
        host = hosts.get_host(host_name)
        self.assertIsNotNone(host.packaging)
        self.assertTrue(host.packaging.skills_dir)
        self.assertTrue(host.packaging.agents_dir)
        skills_dir = target / host.packaging.skills_dir
        agents_dir = target / host.packaging.agents_dir
        if not skills_dir.is_dir() and (target / 'skills').is_dir():
            skills_dir = target / 'skills'
        if not agents_dir.is_dir() and (target / 'agents').is_dir():
            agents_dir = target / 'agents'
        self.assertTrue(skills_dir.is_dir(), f'missing installed skills dir under {target} (expected {target / host.packaging.skills_dir})')
        self.assertTrue(agents_dir.is_dir(), f'missing installed agents dir under {target} (expected {target / host.packaging.agents_dir})')
        return skills_dir, agents_dir

    def _assert_stripped_install(self, host_name):
        code, _, err = run_cli('host', 'install', host_name, '--target', str(self.target))
        self.assertEqual((code, err), (0, ''), err)

        skills_dir, agents_dir = self._installed_dirs(self.target, host_name)
        installed_skills = sorted(path.parent.name for path in skills_dir.glob('*/SKILL.md'))
        self.assertEqual(installed_skills, self._core_skill_names())

        for rel in ('build/BRIEFS.md', 'review/BRIEFS.md', 'architecture/reference/principles.md'):
            src = PLUGIN / 'skills' / rel
            dst = skills_dir / rel
            with self.subTest(host=host_name, sibling=rel):
                self.assertTrue(dst.is_file(), f'missing sibling doc {rel}')
                self.assertEqual(dst.read_text(encoding='utf-8'), src.read_text(encoding='utf-8'))

        for skill_name in self._core_skill_names():
            src_fields, src_body = frontmatter.split((PLUGIN / 'skills' / skill_name / 'SKILL.md').read_text(encoding='utf-8'))
            dst_fields, dst_body = frontmatter.split((skills_dir / skill_name / 'SKILL.md').read_text(encoding='utf-8'))
            with self.subTest(host=host_name, skill=skill_name):
                for key in CLAUDE_FRONTMATTER_KEYS:
                    self.assertNotIn(key, dst_fields)
                if 'name' in src_fields:
                    self.assertEqual(dst_fields.get('name'), src_fields['name'])
                self.assertEqual(dst_fields.get('description'), src_fields['description'])
                self.assertEqual(dst_body.strip(), src_body.strip())

        installed_agents = sorted(path.name for path in agents_dir.glob('*.md'))
        self.assertEqual(installed_agents, self._agent_names())
        for agent_name in self._agent_names():
            src_fields, src_body = frontmatter.split((PLUGIN / 'agents' / agent_name).read_text(encoding='utf-8'))
            dst_fields, dst_body = frontmatter.split((agents_dir / agent_name).read_text(encoding='utf-8'))
            with self.subTest(host=host_name, agent=agent_name):
                for key in CLAUDE_FRONTMATTER_KEYS:
                    self.assertNotIn(key, dst_fields)
                self.assertEqual(dst_fields.get('name'), src_fields['name'])
                self.assertEqual(dst_fields.get('description'), src_fields['description'])
                self.assertEqual(dst_body.strip(), src_body.strip())

    def test_install_claude_includes_core_skills_and_agents_preserving_frontmatter(self):
        """AC-14: `anomaly host install claude --target <tmp>` installs core skills + agents, keeping Claude frontmatter."""
        code, _, err = run_cli('host', 'install', 'claude', '--target', str(self.target))
        self.assertEqual((code, err), (0, ''), err)

        skills_dir, agents_dir = self._installed_dirs(self.target, 'claude')
        installed_skills = sorted(path.parent.name for path in skills_dir.glob('*/SKILL.md'))
        self.assertEqual(installed_skills, self._core_skill_names())

        for rel in ('build/BRIEFS.md', 'review/BRIEFS.md'):
            self.assertTrue((skills_dir / rel).is_file(), f'missing sibling doc {rel}')

        build_src = frontmatter.split((PLUGIN / 'skills' / 'build' / 'SKILL.md').read_text(encoding='utf-8'))
        build_dst = frontmatter.split((skills_dir / 'build' / 'SKILL.md').read_text(encoding='utf-8'))
        self.assertEqual(build_dst[0].get('allowed-tools'), build_src[0]['allowed-tools'])
        self.assertEqual(build_dst[0].get('name'), 'build')
        self.assertEqual(build_dst[1].strip(), build_src[1].strip())

        self.assertEqual(sorted(path.name for path in agents_dir.glob('*.md')), self._agent_names())
        code_src = frontmatter.split((PLUGIN / 'agents' / 'code.md').read_text(encoding='utf-8'))
        code_dst = frontmatter.split((agents_dir / 'code.md').read_text(encoding='utf-8'))
        self.assertEqual(code_dst[0].get('tools'), code_src[0]['tools'])
        self.assertEqual(code_dst[1].strip(), code_src[1].strip())

        ui_src = frontmatter.split((PLUGIN / 'agents' / 'ui-check.md').read_text(encoding='utf-8'))
        ui_dst = frontmatter.split((agents_dir / 'ui-check.md').read_text(encoding='utf-8'))
        self.assertEqual(ui_dst[0].get('tools'), ui_src[0]['tools'])
        self.assertEqual(ui_dst[1].strip(), ui_src[1].strip())

    def test_install_antigravity_strips_claude_frontmatter_and_copies_sibling_docs(self):
        """AC-14: `anomaly host install antigravity --target <tmp>` strips Claude frontmatter, keeps sibling docs."""
        self._assert_stripped_install('antigravity')

    def test_install_codex_strips_claude_frontmatter_and_installs_skills_and_agents(self):
        """AC-14: `anomaly host install codex --target <tmp>` strips Claude frontmatter, installs all skills/agents."""
        self._assert_stripped_install('codex')

    def test_install_unknown_host_exits_2_with_anomaly_error(self):
        """AC-14: `anomaly host install unknown-host --target <tmp>` refuses with exit 2 and an `anomaly:` stderr line."""
        result = run_cli('host', 'install', 'unknown-host', '--target', str(self.target))
        assert_cli_error(self, result, 'unknown-host')
        self.assertEqual(list(self.target.iterdir()), [])

    def test_install_host_helper_returns_pure_data_without_print_or_exit(self):
        """AC-14, D-10: `host_cmd.install_host(...)` returns a pure dataclass or dict with zero print/sys.exit side effects."""
        self.assertTrue(callable(getattr(host_cmd, 'install_host', None)), 'host_cmd.install_host must exist and be callable')

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = host_cmd.install_host('antigravity', target=self.target)
        self.assertEqual((out.getvalue(), err.getvalue()), ('', ''))
        self.assertTrue(
            dataclasses.is_dataclass(result) or isinstance(result, dict),
            f'host_cmd.install_host must return a dataclass or dict, got {type(result).__name__}',
        )

        mod_path = Path(host_cmd.__file__)
        tree = ast.parse(mod_path.read_text(encoding='utf-8'), filename=str(mod_path))
        install_fn = next(
            (node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'install_host'),
            None,
        )
        self.assertIsNotNone(install_fn, 'host_cmd.py must define install_host()')
        _assert_no_print_or_exit_in_node(self, install_fn, mod_path)

    def test_transform_markdown_handles_multiline_values_empty_fields_and_all_stripped(self):
        """`frontmatter.render` indents multi-line values cleanly; `transform_markdown` handles empty and all-stripped frontmatter."""
        spec = PackagingSpec(
            skills_dir='.agents/skills',
            agents_dir='.agents/agents',
            strip_frontmatter_keys=('tools', 'allowed-tools'),
        )
        multiline = (
            '---\n'
            'name: demo\n'
            'description: >\n'
            '  First line.\n'
            '  Second line.\n'
            'tools: Read\n'
            '---\n\n'
            '# Body\n'
        )
        rendered = host_cmd.transform_markdown(multiline, spec)
        fields, body = frontmatter.split(rendered)
        self.assertEqual(fields, {'name': 'demo', 'description': '>\nFirst line.\nSecond line.'})
        self.assertEqual(body.strip(), '# Body')
        self.assertIn('description: >\n  First line.\n  Second line.\n', rendered)

        rendered_lines = frontmatter.render([('note', 'line one\n  already indented\n\nline four')])
        self.assertEqual(
            rendered_lines,
            ['---', 'note: line one', '  already indented', '', '  line four', '---'],
        )

        list_lines = frontmatter.render([('allowed-tools', '- Read\n- Grep')])
        self.assertEqual(list_lines, ['---', 'allowed-tools:', '  - Read', '  - Grep', '---'])
        parsed_list, _ = frontmatter.split('\n'.join(list_lines) + '\n')
        self.assertEqual(frontmatter.items(parsed_list['allowed-tools']), ['Read', 'Grep'])

        no_fm = '# Plain doc\n\nNo frontmatter here.\n'
        self.assertEqual(host_cmd.transform_markdown(no_fm, spec), no_fm)

        all_stripped = '---\ntools: Read\nallowed-tools: Bash(anomaly *)\n---\n\n# Body only\n'
        self.assertEqual(host_cmd.transform_markdown(all_stripped, spec), '# Body only\n')

    def _make_mini_plugin(self):
        plugin = self.target / 'plugin_src'
        (plugin / 'skills' / 'demo').mkdir(parents=True)
        (plugin / 'skills' / 'demo' / 'SKILL.md').write_text(
            '---\nname: demo\ndescription: demo skill\nallowed-tools: Bash(anomaly *)\n---\n\n# Demo\n',
            encoding='utf-8',
            newline='\n',
        )
        (plugin / 'skills' / 'demo' / 'asset.bin').write_bytes(b'\x00\x01\x02demo\xff')
        (plugin / 'agents').mkdir(parents=True)
        (plugin / 'agents' / 'helper.md').write_text(
            '---\nname: helper\ndescription: helper agent\ntools: Read\n---\n\n# Helper\n',
            encoding='utf-8',
            newline='\n',
        )
        return plugin

    def test_install_copies_non_markdown_files_atomically_and_rejects_blank_target_or_plugin_root(self):
        """Non-`.md` files copy byte-for-byte; blank `--target` or `plugin_root` fails with PathError / exit 2."""
        plugin = self._make_mini_plugin()
        dest = self.target / 'out'
        res = host_cmd.install_host('antigravity', target=dest, plugin_root=plugin)
        copied = res.skills_dir / 'demo' / 'asset.bin'
        self.assertTrue(copied.is_file())
        self.assertEqual(copied.read_bytes(), b'\x00\x01\x02demo\xff')
        self.assertFalse(copied.with_name('asset.bin.tmp').exists())

        with self.assertRaises(paths.PathError):
            host_cmd.install_host('antigravity', target='   ', plugin_root=plugin)
        with self.assertRaises(paths.PathError):
            host_cmd.install_host('antigravity', target=dest, plugin_root='   ')

        cli_res = run_cli('host', 'install', 'antigravity', '--target', '   ')
        assert_cli_error(self, cli_res, 'target')

    def test_install_adds_skills_from_a_host_extra_skills_dir(self):
        """A host's `extra_skills_dirs` entry installs its skill folders next to the core skills."""
        plugin = self._make_mini_plugin()
        extra = plugin / 'hosts' / 'antigravity' / 'skills' / 'extra'
        extra.mkdir(parents=True)
        (extra / 'SKILL.md').write_text('---\nname: extra\ndescription: e\n---\n\n# E\n', encoding='utf-8', newline='\n')
        spec = PackagingSpec(skills_dir='.agents/skills', agents_dir='.agents/agents',
                             extra_skills_dirs=('hosts/antigravity/skills',))
        host = dataclasses.replace(hosts.HOSTS['antigravity'], packaging=spec)
        with mock.patch.dict(hosts.HOSTS, {'antigravity': host}):
            res = host_cmd.install_host('antigravity', target=self.target / 'out', plugin_root=plugin)
        self.assertTrue((res.skills_dir / 'extra' / 'SKILL.md').is_file())
        self.assertTrue((res.skills_dir / 'demo' / 'SKILL.md').is_file())

    def test_claude_host_has_no_extra_skills_dir_because_claude_code_loads_only_skills(self):
        """ADR-0065: Claude Code loads plugin skills only from `skills/`, so a host-only skill folder would ship unloaded."""
        self.assertEqual(hosts.HOSTS['claude'].packaging.extra_skills_dirs, ())

    def test_install_cli_honors_plugin_root_option_and_env_fallback(self):
        """Fix 5: `anomaly host install` accepts `--plugin-root` overriding `CLAUDE_PLUGIN_ROOT` and falls back to env."""
        plugin = self._make_mini_plugin()
        other = self.target / 'other_plugin'
        (other / 'skills' / 'other').mkdir(parents=True)
        (other / 'skills' / 'other' / 'SKILL.md').write_text('---\nname: other\ndescription: o\n---\n\n# O\n',
                                                              encoding='utf-8', newline='\n')
        (other / 'agents').mkdir(parents=True)

        dest_opt = self.target / 'out_opt'
        code, _, err = run_cli('host', 'install', 'antigravity', '--target', str(dest_opt),
                               '--plugin-root', str(plugin), environ={'CLAUDE_PLUGIN_ROOT': str(other)})
        self.assertEqual((code, err), (0, ''), err)
        self.assertTrue((dest_opt / '.agents' / 'skills' / 'demo' / 'SKILL.md').is_file())
        self.assertFalse((dest_opt / '.agents' / 'skills' / 'other').exists())

        dest_env = self.target / 'out_env'
        code, _, err = run_cli('host', 'install', 'antigravity', '--target', str(dest_env),
                               environ={'CLAUDE_PLUGIN_ROOT': str(other)})
        self.assertEqual((code, err), (0, ''), err)
        self.assertTrue((dest_env / '.agents' / 'skills' / 'other' / 'SKILL.md').is_file())

    def test_install_uses_unpredictable_atomic_temp_files_and_cleans_up_on_error(self):
        """Fix 13: `_write_atomic_bytes` uses unpredictable NamedTemporaryFile and unlinks temp file on failure."""
        plugin = self._make_mini_plugin()
        dest = self.target / 'out'
        asset_dst = dest / '.agents' / 'skills' / 'demo' / 'asset.bin'
        asset_dst.parent.mkdir(parents=True)
        # Pre-existing predictable `.tmp` must be untouched (not used or overwritten).
        stale_tmp = asset_dst.with_name('asset.bin.tmp')
        stale_tmp.write_bytes(b'untouched')

        res = host_cmd.install_host('antigravity', target=dest, plugin_root=plugin)
        self.assertTrue((res.skills_dir / 'demo' / 'asset.bin').is_file())
        self.assertEqual(stale_tmp.read_bytes(), b'untouched')
        self.assertEqual(list(asset_dst.parent.glob('.asset.bin.*.tmp')), [])

        # Unlinks temp file when os.replace raises OSError or destination becomes a symlink.
        with mock.patch.object(os, 'replace', side_effect=OSError('replace failed')):
            with self.assertRaises(OSError):
                host_cmd._write_atomic_bytes(asset_dst, b'new', dest, dest.resolve())
        self.assertEqual(list(asset_dst.parent.glob('.asset.bin.*.tmp')), [])

        with mock.patch.object(host_cmd.files, 'is_link', side_effect=lambda p: p == asset_dst):
            with self.assertRaises(paths.PathError):
                host_cmd._write_atomic_bytes(asset_dst, b'new', dest, dest.resolve())
        self.assertEqual(list(asset_dst.parent.glob('.asset.bin.*.tmp')), [])

    def test_install_rejects_path_traversal_and_symlinks_on_source_and_destination(self):
        """`install_host` refuses escaping `PackagingSpec` paths and any source, destination, or temp symlinks."""
        plugin = self._make_mini_plugin()
        dest = self.target / 'out'
        dest.mkdir()

        for bad_spec in (
            PackagingSpec(skills_dir='../escape', agents_dir='.agents/agents'),
            PackagingSpec(skills_dir='.agents/skills', agents_dir='../escape'),
            PackagingSpec(skills_dir='.agents/skills', agents_dir='.agents/agents', extra_skills_dirs=('../escape',)),
        ):
            bad_host = dataclasses.replace(hosts.HOSTS['antigravity'], packaging=bad_spec)
            with self.subTest(bad_spec=bad_spec):
                with mock.patch.dict(hosts.HOSTS, {'antigravity': bad_host}):
                    with self.assertRaises(paths.PathError):
                        host_cmd.install_host('antigravity', target=dest, plugin_root=plugin)

        extra = plugin / 'hosts' / 'claude' / 'skills'
        (extra / 'extra').mkdir(parents=True)
        (extra / 'extra' / 'SKILL.md').write_text('---\nname: extra\ndescription: e\n---\n\n# E\n', encoding='utf-8')
        extra_claude = dataclasses.replace(hosts.HOSTS['claude'], packaging=PackagingSpec(
            skills_dir='.claude/skills', agents_dir='.claude/agents', extra_skills_dirs=('hosts/claude/skills',)))
        flagged_paths = [
            ('source entry', 'antigravity', plugin / 'skills' / 'demo'),
            ('source file', 'antigravity', plugin / 'skills' / 'demo' / 'asset.bin'),
            ('source agent', 'antigravity', plugin / 'agents' / 'helper.md'),
            ('extra dir', 'claude', extra),
            ('dest parent', 'antigravity', dest / '.agents' / 'skills'),
            ('dest file', 'antigravity', dest / '.agents' / 'skills' / 'demo' / 'SKILL.md'),
        ]
        for label, host_name, flagged in flagged_paths:
            with self.subTest(symlink_case=label):
                with mock.patch.dict(hosts.HOSTS, {'claude': extra_claude}), \
                        mock.patch.object(host_cmd.files, 'is_link', side_effect=lambda p, target=flagged: p == target):
                    with self.assertRaises(paths.PathError):
                        host_cmd.install_host(host_name, target=dest, plugin_root=plugin)

        outside = self.target / 'outside.txt'
        outside.write_text('secret', encoding='utf-8')
        real_link = plugin / 'skills' / 'demo' / 'escape.txt'
        try:
            os.symlink(outside, real_link)
        except OSError:
            pass
        else:
            with self.assertRaises(paths.PathError):
                host_cmd.install_host('antigravity', target=dest, plugin_root=plugin)


class HostDocsContractTest(unittest.TestCase):
    """AC-15: `CONTEXT.md`, `CLAUDE.md`, and `docs/reference.md` multi-host and cleanup contract."""

    CONTEXT_DOC = REPO_ROOT / 'CONTEXT.md'
    CLAUDE_DOC = REPO_ROOT / 'CLAUDE.md'
    REFERENCE_DOC = REPO_ROOT / 'docs' / 'reference.md'

    def _read_repo_doc(self, path):
        if not path.is_file():
            self.skipTest(f'no {path.name} two folders above the plugin: an installed copy, not the repository')
        return path.read_text(encoding='utf-8')

    def test_context_md_defines_host_distinct_from_adapter_and_drops_removed_terms(self):
        """AC-15: `CONTEXT.md` defines **host** (distinct from **adapter**) and removes deleted upstream/conduct-status terms."""
        text = self._read_repo_doc(self.CONTEXT_DOC)
        host_row = next((line for line in text.splitlines() if re.match(r'^\|\s*\*\*host\*\*\s*\|', line)), None)
        self.assertIsNotNone(host_row, 'CONTEXT.md must define **host** in the glossary table')
        self.assertRegex(host_row, r'(?i)\badapter\b', 'CONTEXT.md **host** entry must distinguish host from adapter')
        self.assertRegex(host_row, r'(?i)\b(?:runtime|hosts/)\b', 'CONTEXT.md **host** entry must explain AI runtime / hosts/')
        for removed in ('**upstream report**', '**defect report**', '**tuning report**', 'conduct status'):
            with self.subTest(removed=removed):
                self.assertNotIn(removed, text)

    def test_claude_md_documents_standalone_cli_env_vars_host_models_install_and_block_rule_sentences(self):
        """AC-15: `CLAUDE.md` documents standalone `anomaly` CLI, `ANOMALY_*`, `models.<host>:`, `anomaly host install`, and block-based `rule_sentences`."""
        text = self._read_repo_doc(self.CLAUDE_DOC)
        self.assertIsNotNone(re.search(r'`anomaly\b|pyproject\.toml', text), 'CLAUDE.md must document the standalone anomaly CLI')
        self.assertIsNotNone(re.search(r'\bANOMALY_(?:HOME|DATA|HOST|SESSION_ID|\*)', text), 'CLAUDE.md must document ANOMALY_* env vars')
        self.assertIn('models.<host>:', text)
        self.assertIn('anomaly host install', text)
        self.assertNotIn('check one sentence', text.lower())
        rule_bullet = next((block for block in text.split('\n- ') if 'rule_sentences' in block), '')
        self.assertTrue(rule_bullet, 'CLAUDE.md must document rule_sentences')
        self.assertRegex(rule_bullet, r'(?i)\b(?:bullet|step|paragraph|block)\b',
                         'CLAUDE.md rule_sentences note must describe bullet/step/paragraph blocks, not single sentences')

    def test_reference_md_defines_host_documents_cli_env_models_install_and_drops_removed_commands(self):
        """AC-15: `docs/reference.md` defines host, documents standalone CLI, ANOMALY_*, models.<host>:, host install, and drops removed commands."""
        text = self._read_repo_doc(self.REFERENCE_DOC)
        self.assertIsNotNone(re.search(r'\*\*host\*\*|hosts/<host>', text), 'docs/reference.md must define host')
        self.assertIsNotNone(
            re.search(r'(?i)\bhost\b[^.\n]*\badapter\b|\badapter\b[^.\n]*\bhost\b', text),
            'docs/reference.md must distinguish host from adapter',
        )
        for token in ('ANOMALY_HOME', 'ANOMALY_DATA', 'ANOMALY_HOST', 'ANOMALY_SESSION_ID', 'models.<host>:', 'anomaly host install'):
            with self.subTest(token=token):
                self.assertIn(token, text)
        self.assertIsNotNone(re.search(r'pyproject\.toml|pip install', text), 'docs/reference.md must document standalone anomaly CLI install')

        without_cli_section = re.sub(r'^## Command line\n.*?(?=^## |\Z)', '', text, count=1, flags=re.M | re.S)
        for stale in ('worklog report', 'conduct status', 'upstream defect', 'upstream tuning', 'upstream_tool', 'upstream_repo', 'Upstream reports'):
            with self.subTest(stale=stale):
                self.assertNotIn(stale, without_cli_section)


if __name__ == '__main__':
    unittest.main()
