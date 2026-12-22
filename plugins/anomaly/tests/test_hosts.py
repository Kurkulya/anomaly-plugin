"""Host contract (`anomaly_loop.hosts`) and externalized pricing (`anomaly_loop/data/prices.json`): AC-8, D-4, D-5, D-10."""
import ast
import contextlib
import importlib
import inspect
import io
import json
import tempfile
import tomllib
import unittest
from pathlib import Path

from anomaly_loop import constants

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = Path(__file__).resolve().parents[3]
PRICES_PATH = PLUGIN_ROOT / 'anomaly_loop' / 'data' / 'prices.json'
HOSTS_DIR = PLUGIN_ROOT / 'anomaly_loop' / 'hosts'


class PricesDataTest(unittest.TestCase):
    def test_prices_json_exists_and_populates_constants(self):
        """AC-8, D-4: PRICES, LONG_PROMPT_PRICES, and MODEL_FACTORS load from anomaly_loop/data/prices.json."""
        self.assertTrue(PRICES_PATH.is_file(), f'missing {PRICES_PATH}')
        data = json.loads(PRICES_PATH.read_text(encoding='utf-8'))
        self.assertIn('prices', data)
        self.assertIn('long_prompt_prices', data)
        self.assertIn('model_factors', data)

        expected_prices = {key: tuple(row) for key, row in data['prices'].items()}
        expected_long = {key: tuple(row) for key, row in data['long_prompt_prices'].items()}
        self.assertEqual(constants.PRICES, expected_prices)
        self.assertEqual(constants.LONG_PROMPT_PRICES, expected_long)
        self.assertEqual(constants.MODEL_FACTORS, data['model_factors'])
        for key in ('opus-5-5', 'sonnet-5-5', 'haiku-5-5', 'fable-5-1'):
            self.assertIn(key, constants.PRICES)
            self.assertEqual(len(constants.PRICES[key]), len(constants.PRICE_PARTS))
        self.assertIn('haiku-5-5', constants.LONG_PROMPT_PRICES)
        for key, row in (('opus-5-6', (4, 5, 8, 0.20, 20)), ('sonnet-5-6', (2, 2.50, 4, 0.10, 10)),
                         ('fable-5-2', (8, 10, 16, 0.20, 40))):
            self.assertEqual(constants.PRICES.get(key), row, key)
        self.assertEqual(constants.PRICES_DATE, '2026-12-23')
        self.assertEqual(set(constants.MODEL_FACTORS), {'haiku', 'sonnet', 'opus', 'fable'})

        constants_src = Path(constants.__file__).read_text(encoding='utf-8')
        self.assertIn('prices.json', constants_src)

    def test_pyproject_declares_package_data_for_prices_json(self):
        """AC-8 (Amended 2026-11-30): pyproject.toml includes data/*.json for non-editable installs."""
        if not (REPO_ROOT / 'docs' / 'reference.md').is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        data = tomllib.loads((REPO_ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
        pkg_data = data.get('tool', {}).get('setuptools', {}).get('package-data', {})
        patterns = pkg_data.get('anomaly_loop', [])
        self.assertIn('data/*.json', patterns)


class HostContractTest(unittest.TestCase):
    def test_base_defines_five_plug_host_protocol_and_host_modules_conform(self):
        """AC-8, D-5, D-10: hosts/base.py defines the 5-plug Host protocol; claude, antigravity, codex, and generic conform."""
        base = importlib.import_module('anomaly_loop.hosts.base')
        hosts = importlib.import_module('anomaly_loop.hosts')

        self.assertTrue(getattr(base.Host, '_is_protocol', False), 'hosts.base.Host must be a typing.Protocol')
        # The 5 plugs: (1) packaging/install, (2) hooks, (3) transcript, (4) models+capabilities, (5) replay
        plug_attrs = ('packaging', 'hooks', 'transcript', 'capabilities', 'role_defaults', 'model_hint',
                      'valid_model', 'env_warnings', 'replay')
        for attr in plug_attrs:
            self.assertTrue(
                attr in getattr(base.Host, '__annotations__', {}) or hasattr(base.Host, attr),
                f'Host protocol missing plug attribute {attr!r}',
            )

        for name in ('claude', 'antigravity', 'codex', 'generic'):
            with self.subTest(host=name):
                mod = importlib.import_module(f'anomaly_loop.hosts.{name}')
                host = hosts.get_host(name)
                self.assertEqual(host.name, name)
                self.assertIsInstance(host, base.Host)
                self.assertIs(mod.HOST, host)
                self.assertIsInstance(host.capabilities.subagent_resume, bool)
                self.assertIsInstance(host.capabilities.nested_subagents, bool)

        # Unknown runtime hosts (e.g. cursor before a dedicated module) fall back to generic
        self.assertEqual(hosts.get_host('cursor').name, 'generic')

    def test_host_model_defaults_validation_capabilities_and_env_warnings(self):
        """AC-8, D-4, D-5: each host owns its role defaults, valid_model(), capabilities, and env warnings."""
        hosts = importlib.import_module('anomaly_loop.hosts')
        non_fallback_roles = {role for role, _ in constants.MODEL_ROLES if role not in constants.MODEL_FALLBACKS}

        claude = hosts.get_host('claude')
        antigravity = hosts.get_host('antigravity')
        generic = hosts.get_host('generic')

        self.assertEqual((claude.capabilities.subagent_resume, claude.capabilities.nested_subagents), (True, True))
        self.assertEqual((generic.capabilities.subagent_resume, generic.capabilities.nested_subagents), (False, False))

        self.assertEqual(set(claude.role_defaults), non_fallback_roles)
        self.assertEqual(set(antigravity.role_defaults), non_fallback_roles)
        self.assertEqual(set(generic.role_defaults), non_fallback_roles)

        self.assertTrue(claude.valid_model('sonnet medium'))
        self.assertFalse(claude.valid_model('sonnet turbo'))

        antigravity_models = {'inherit', 'pro', 'flash', 'flash_lite'}
        self.assertLessEqual(set(antigravity.role_defaults.values()), antigravity_models)
        for model in antigravity_models:
            self.assertTrue(antigravity.valid_model(model), model)
        self.assertFalse(antigravity.valid_model('sonnet medium'))
        self.assertFalse(antigravity.valid_model('opus'))

        self.assertEqual(set(generic.role_defaults.values()), {'default'})
        self.assertTrue(generic.valid_model('default'))
        self.assertTrue(generic.valid_model('gpt-5 high'))
        self.assertFalse(generic.valid_model(''))
        self.assertFalse(generic.valid_model('gpt-5 turbo'))
        self.assertFalse(generic.valid_model('a b c'))

        claude_env = {
            'CLAUDE_CODE_SUBAGENT_MODEL_FORCE': 'sonnet',
            'CLAUDE_CODE_EFFORT_LEVEL': 'high',
            'CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH': '1',
        }
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            claude_warnings = claude.env_warnings(claude_env)
            antigravity_warnings = antigravity.env_warnings(claude_env)
            generic_warnings = generic.env_warnings(claude_env)
        self.assertEqual((out.getvalue(), err.getvalue()), ('', ''))
        self.assertEqual(len(claude_warnings), 3)
        self.assertEqual(tuple(antigravity_warnings), ())
        self.assertEqual(tuple(generic_warnings), ())

    def test_claude_host_wires_hooks_settings_scan_and_replay_modules(self):
        """AC-11, D-10: ClaudeHost wires hooks and replay from hosts/claude/{hooks,replay}.py alongside settings_scan.py."""
        base = importlib.import_module('anomaly_loop.hosts.base')
        hosts = importlib.import_module('anomaly_loop.hosts')
        importlib.import_module('anomaly_loop.hosts.claude.hooks')
        importlib.import_module('anomaly_loop.hosts.claude.settings_scan')
        importlib.import_module('anomaly_loop.hosts.claude.replay')

        claude = hosts.get_host('claude')
        antigravity = hosts.get_host('antigravity')
        generic = hosts.get_host('generic')

        self.assertIsNotNone(claude.hooks)
        self.assertIsNotNone(claude.replay)
        self.assertIsInstance(claude.replay, base.ReplayRunner)
        self.assertIsNone(antigravity.hooks)
        self.assertIsNone(antigravity.replay)
        self.assertIsNone(generic.hooks)
        self.assertIsNone(generic.replay)

    def test_claude_host_wires_transcript_importer_and_non_claude_hosts_have_none(self):
        """AC-10, D-10: hosts/claude/transcript.py exists, is wired on ClaudeHost.transcript, and non-Claude hosts have None."""
        transcript_path = HOSTS_DIR / 'claude' / 'transcript.py'
        self.assertTrue(transcript_path.is_file(), f'missing {transcript_path}')
        base = importlib.import_module('anomaly_loop.hosts.base')
        hosts = importlib.import_module('anomaly_loop.hosts')
        importlib.import_module('anomaly_loop.hosts.claude.transcript')

        claude = hosts.get_host('claude')
        self.assertIsNotNone(claude.transcript)
        self.assertIsInstance(claude.transcript, base.TranscriptImporter)
        mod = inspect.getmodule(claude.transcript)
        self.assertIsNotNone(mod)
        self.assertEqual(mod.__name__, 'anomaly_loop.hosts.claude.transcript')
        self.assertIsNone(hosts.get_host('antigravity').transcript)
        self.assertIsNone(hosts.get_host('generic').transcript)

    def test_hosts_package_has_no_print_or_sys_exit_calls(self):
        """D-10: all Host plugs return pure dataclasses/dicts with no print() or sys.exit()."""
        self.assertTrue(HOSTS_DIR.is_dir(), f'missing {HOSTS_DIR}')
        py_files = sorted(HOSTS_DIR.rglob('*.py'))
        self.assertTrue(py_files, 'no Python modules found under anomaly_loop/hosts/')
        for path in py_files:
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name) and node.func.id in ('print', 'exit', 'quit'):
                        self.fail(f'{path}:{node.lineno}: forbidden {node.func.id}() call in hosts/')
                    if isinstance(node.func, ast.Attribute) and node.func.attr == 'exit':
                        self.fail(f'{path}:{node.lineno}: forbidden .exit() call in hosts/')
                if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                    if isinstance(node.exc.func, ast.Name) and node.exc.func.id == 'SystemExit':
                        self.fail(f'{path}:{node.lineno}: forbidden SystemExit in hosts/')

    def test_packaging_spec_maps_frontmatter_and_install_host_defaults_target_to_home(self):
        """AC-14: PackagingSpec supports key mapping/stripping; install_host defaults target to Path.home() and refuses generic."""
        from types import MappingProxyType
        from unittest import mock
        from anomaly_loop import files, host_cmd
        from anomaly_loop.hosts.base import PackagingSpec

        spec = PackagingSpec(
            skills_dir='.x/skills',
            agents_dir='.x/agents',
            strip_frontmatter_keys=('allowed-tools', 'tools'),
            map_frontmatter_keys=MappingProxyType({'tools': 'custom-tools'}),
        )
        src = '---\nname: demo\ntools: Read\nallowed-tools: Bash(anomaly *)\ndescription: d\n---\n\n# body\n'
        rendered = host_cmd.transform_markdown(src, spec)
        self.assertIn('custom-tools: Read', rendered)
        self.assertNotIn('allowed-tools', rendered)
        self.assertNotIn('\r\n', rendered)

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with mock.patch.object(Path, 'home', return_value=home):
                res = host_cmd.install_host('antigravity')
            self.assertEqual(res.target, home)
            self.assertTrue((home / '.agents' / 'skills' / 'build' / 'SKILL.md').is_file())
            with self.assertRaises(files.RecordError):
                host_cmd.install_host('generic', target=home)


if __name__ == '__main__':
    unittest.main()
