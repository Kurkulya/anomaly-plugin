import importlib
import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from anomaly_loop import paths

REPO_ROOT = Path(__file__).resolve().parents[3]


class PyprojectTest(unittest.TestCase):
    def test_pyproject_exposes_anomaly_entry_point_and_package_dir(self):
        if not (REPO_ROOT / 'docs' / 'reference.md').is_file():
            self.skipTest('no docs/reference.md two folders above the plugin: an installed copy, not the repository')
        pyproject = REPO_ROOT / 'pyproject.toml'
        self.assertTrue(pyproject.is_file(), f'missing {pyproject}')
        data = tomllib.loads(pyproject.read_text(encoding='utf-8'))

        project = data['project']
        self.assertEqual(project['scripts']['anomaly'], 'anomaly_loop.cli:main')
        self.assertEqual(project.get('dependencies', []), [])
        self.assertIn('3.13', project['requires-python'])
        self.assertEqual(data['tool']['setuptools']['package-dir'], {'': 'plugins/anomaly'})
        self.assertTrue(data['build-system']['requires'])
        self.assertTrue(data['build-system']['build-backend'])

        module_name, func_name = project['scripts']['anomaly'].split(':', 1)
        module = importlib.import_module(module_name)
        self.assertTrue(callable(getattr(module, func_name)))
        expected_cli = (REPO_ROOT / 'plugins' / 'anomaly' / 'anomaly_loop' / 'cli.py').resolve()
        self.assertEqual(Path(module.__file__).resolve(), expected_cli)


class PathsBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        fake_user_folder = {'HOME': self.tmp.name, 'USERPROFILE': self.tmp.name}
        patcher = mock.patch.dict(os.environ, fake_user_folder)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)


class HomeTest(PathsBase):
    def test_option_wins_over_env_and_default(self):
        env = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.root / 'from-env')}
        self.assertEqual(paths.resolve_home(str(self.root / 'from-option'), env), self.root / 'from-option')

    def test_env_wins_over_default_also_when_the_option_is_an_unfilled_placeholder(self):
        env = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.root / 'from-env')}
        for case, option in (('no_option', None), ('unfilled_placeholder', '${user_config.home}')):
            with self.subTest(case=case):
                self.assertEqual(paths.resolve_home(option, env), self.root / 'from-env')

    def test_default_is_claude_anomaly_under_the_user_folder_also_when_the_option_is_an_unfilled_placeholder(self):
        for case, option in (('no_option', None), ('unfilled_placeholder', '${user_config.home}')):
            with self.subTest(case=case):
                self.assertEqual(paths.resolve_home(option, {}), self.root / '.claude' / 'anomaly')

    def test_tilde_is_expanded_in_option_env_and_default(self):
        expected = self.root / '.claude' / 'anomaly'
        self.assertEqual(paths.resolve_home('~/.claude/anomaly', {}), expected)
        self.assertEqual(paths.resolve_home(None, {'CLAUDE_PLUGIN_OPTION_HOME': '~/.claude/anomaly'}), expected)
        self.assertEqual(paths.resolve_home('~', {}), self.root)

    def test_blank_values_count_as_unset(self):
        env = {'CLAUDE_PLUGIN_OPTION_HOME': '  '}
        self.assertEqual(paths.resolve_home('', env), self.root / '.claude' / 'anomaly')

    def test_placeholder_only_counts_when_it_is_the_whole_value(self):
        self.assertEqual(paths.resolve_home('${user_config.home}/x', {}), Path('${user_config.home}/x'))

    def test_anomaly_home_beats_claude_env_and_default_but_loses_to_option(self):
        env = {
            'ANOMALY_HOME': str(self.root / 'from-anomaly'),
            'CLAUDE_PLUGIN_OPTION_HOME': str(self.root / 'from-claude'),
        }
        self.assertEqual(paths.resolve_home(str(self.root / 'from-option'), env), self.root / 'from-option')
        for case, option in (('no_option', None), ('blank', '  '), ('unfilled', '${user_config.home}')):
            with self.subTest(case=case):
                self.assertEqual(paths.resolve_home(option, env), self.root / 'from-anomaly')
        self.assertEqual(paths.resolve_home(None, {'ANOMALY_HOME': '~/custom-home'}), self.root / 'custom-home')
        fallback_env = {'ANOMALY_HOME': '  ', 'CLAUDE_PLUGIN_OPTION_HOME': str(self.root / 'from-claude')}
        self.assertEqual(paths.resolve_home(None, fallback_env), self.root / 'from-claude')


class DataTest(PathsBase):
    def setUp(self):
        super().setUp()
        self.home = self.root / 'home'

    def test_option_wins_over_env(self):
        env = {'ANOMALY_DATA': str(self.root / 'from-env')}
        self.assertEqual(paths.resolve_data(str(self.root / 'from-option'), env, self.home),
                         self.root / 'from-option')

    def test_env_is_used_without_option(self):
        env = {'ANOMALY_DATA': str(self.root / 'from-env')}
        self.assertEqual(paths.resolve_data(None, env, self.home), self.root / 'from-env')

    def test_anomaly_data_beats_default_but_loses_to_option(self):
        env = {'ANOMALY_DATA': str(self.root / 'from-anomaly')}
        self.assertEqual(paths.resolve_data(str(self.root / 'from-option'), env, self.home),
                         self.root / 'from-option')
        for case, option in (('no_option', None), ('blank', '  '), ('unfilled', '${CLAUDE_PLUGIN_DATA}')):
            with self.subTest(case=case):
                self.assertEqual(paths.resolve_data(option, env, self.home), self.root / 'from-anomaly')
        self.assertEqual(paths.resolve_data(None, {'ANOMALY_DATA': '~/state'}, self.home), self.root / 'state')
        with mock.patch.object(sys, 'platform', 'linux'):
            fallback_env = {'ANOMALY_DATA': '${ANOMALY_DATA}', 'XDG_CACHE_HOME': str(self.root / 'xdg')}
            self.assertEqual(paths.resolve_data(None, fallback_env, self.home), self.root / 'xdg' / 'anomaly')

    def test_claude_plugin_data_is_ignored_and_the_os_cache_folder_is_used(self):
        plugin_data = {'CLAUDE_PLUGIN_DATA': str(self.root / 'from-claude')}
        cache = {'XDG_CACHE_HOME': str(self.root / 'xdg')}
        with mock.patch.object(sys, 'platform', 'linux'):
            self.assertEqual(paths.resolve_data(None, {**plugin_data, **cache}, self.home),
                             paths.resolve_data(None, cache, self.home))
            self.assertEqual(paths.resolve_data(None, plugin_data, self.home),
                             paths.resolve_data(None, {}, self.home))

    def test_tilde_is_expanded(self):
        self.assertEqual(paths.resolve_data('~/state', {}, self.home), self.root / 'state')

    def test_default_os_cache_on_windows_uses_localappdata(self):
        local_app_data = self.root / 'local'
        with mock.patch.object(sys, 'platform', 'win32'):
            for case, option, env in (
                ('unset', None, {'LOCALAPPDATA': str(local_app_data)}),
                ('unfilled', '${CLAUDE_PLUGIN_DATA}', {'LOCALAPPDATA': str(local_app_data)}),
                ('blank', '  ', {'ANOMALY_DATA': ' ', 'LOCALAPPDATA': str(local_app_data)}),
            ):
                with self.subTest(case=case):
                    self.assertEqual(paths.resolve_data(option, env, self.home), local_app_data / 'anomaly' / 'data')
            fallback = paths.resolve_data(None, {}, self.home)
            self.assertEqual(fallback, self.root / 'AppData' / 'Local' / 'anomaly' / 'data')
            self.assertFalse(fallback.resolve().is_relative_to(self.home.resolve()))

    def test_default_os_cache_on_posix_uses_xdg_cache_home_or_dot_cache(self):
        xdg_cache = self.root / 'xdg'
        with mock.patch.object(sys, 'platform', 'linux'):
            self.assertEqual(paths.resolve_data(None, {'XDG_CACHE_HOME': str(xdg_cache)}, self.home),
                             xdg_cache / 'anomaly')
            for case, option, env in (
                ('unset', None, {}),
                ('unfilled', '${CLAUDE_PLUGIN_DATA}', {}),
                ('blank', '  ', {'ANOMALY_DATA': '', 'XDG_CACHE_HOME': ' '}),
            ):
                with self.subTest(case=case):
                    self.assertEqual(paths.resolve_data(option, env, self.home), self.root / '.cache' / 'anomaly')

    def test_data_inside_or_equal_to_home_is_an_error(self):
        for data in (self.home / 'state', self.home, self.home / 'a' / '..' / 'b'):
            with self.assertRaises(paths.PathError) as raised:
                paths.resolve_data(str(data), {}, self.home)
            self.assertIn('inside home', str(raised.exception))

    def test_default_os_cache_inside_home_is_still_an_error(self):
        with mock.patch.object(sys, 'platform', 'win32'):
            with self.assertRaises(paths.PathError) as raised:
                paths.resolve_data(None, {'LOCALAPPDATA': str(self.home / 'local')}, self.home)
            self.assertIn('inside home', str(raised.exception))
        with mock.patch.object(sys, 'platform', 'linux'):
            with self.assertRaises(paths.PathError) as raised:
                paths.resolve_data(None, {'XDG_CACHE_HOME': str(self.home / 'cache')}, self.home)
            self.assertIn('inside home', str(raised.exception))

    def test_data_next_to_home_is_fine(self):
        self.assertEqual(paths.resolve_data(str(self.root / 'home-data'), {}, self.home),
                         self.root / 'home-data')


class OptionalDataTest(PathsBase):
    def setUp(self):
        super().setUp()
        self.home = self.root / 'home'

    def test_unset_blank_or_unfilled_data_falls_back_to_os_cache(self):
        local_app_data = self.root / 'local'
        with mock.patch.object(sys, 'platform', 'win32'):
            for option, env in (
                (None, {'LOCALAPPDATA': str(local_app_data)}),
                ('  ', {'ANOMALY_DATA': '', 'LOCALAPPDATA': str(local_app_data)}),
                ('${CLAUDE_PLUGIN_DATA}', {'LOCALAPPDATA': str(local_app_data)}),
            ):
                self.assertEqual(paths.resolve_data(option, env, self.home),
                                 local_app_data / 'anomaly' / 'data')
        xdg_cache = self.root / 'xdg'
        with mock.patch.object(sys, 'platform', 'linux'):
            for option, env in (
                (None, {'XDG_CACHE_HOME': str(xdg_cache)}),
                ('  ', {'ANOMALY_DATA': ' ', 'XDG_CACHE_HOME': str(xdg_cache)}),
                ('${CLAUDE_PLUGIN_DATA}', {'XDG_CACHE_HOME': str(xdg_cache)}),
            ):
                self.assertEqual(paths.resolve_data(option, env, self.home), xdg_cache / 'anomaly')

    def test_a_given_folder_resolves_like_the_required_one(self):
        env = {'ANOMALY_DATA': str(self.root / 'from-anomaly')}
        self.assertEqual(paths.resolve_data(None, env, self.home), self.root / 'from-anomaly')
        self.assertEqual(paths.resolve_data(str(self.root / 'opt'), env, self.home), self.root / 'opt')

    def test_a_given_folder_inside_home_is_still_an_error(self):
        self.assertFalse(hasattr(paths, 'resolve_optional_data'))
        with self.assertRaises(paths.PathError):
            paths.resolve_data(str(self.home / 'state'), {}, self.home)


class InputFileTest(PathsBase):
    def setUp(self):
        super().setUp()
        self.home = self.root / 'home'
        self.data = self.root / 'data'
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)

    def test_a_bare_name_that_is_no_file_here_is_the_file_of_that_name_in_the_data_folder(self):
        self.assertEqual(paths.resolve_input('batch.json', str(self.data), {}, self.home),
                         str(self.data / 'batch.json'))

    def test_a_path_a_file_here_and_standard_input_stay_as_given_and_bare_name_uses_default_data(self):
        (self.root / 'here.json').write_text('{}', encoding='utf-8')
        nested = str(Path('sub') / 'batch.json')
        for source, option in ((nested, str(self.data)), ('here.json', str(self.data)), ('-', str(self.data)),
                               (None, str(self.data)), ('', str(self.data)), ('.', str(self.data)), ('..', str(self.data))):
            with self.subTest(source=source, option=option):
                self.assertEqual(paths.resolve_input(source, option, {}, self.home), source)
        self.assertEqual(paths.resolve_input('batch.json', None, {}, self.home),
                         str(paths.resolve_data(None, {}, self.home) / 'batch.json'))


class NoticeTest(PathsBase):
    def test_unfilled_home_option_names_the_folder_used_instead(self):
        env = {'CLAUDE_PLUGIN_OPTION_HOME': str(self.root / 'from-env')}
        self.assertEqual(paths.home_notice('${user_config.home}', env),
                         f"home: placeholder unfilled, using {self.root / 'from-env'}")
        self.assertEqual(paths.home_notice(' ${x} ', {}),
                         f"home: placeholder unfilled, using {self.root / '.claude' / 'anomaly'}")

    def test_no_notice_for_a_real_blank_or_absent_option(self):
        for option in (str(self.root / 'h'), '', None, '${user_config.home}/x'):
            self.assertIsNone(paths.home_notice(option, {}))

    def test_is_unfilled_is_the_rule_first_value_uses(self):
        self.assertTrue(paths.is_unfilled('${a}'))
        self.assertFalse(paths.is_unfilled('${a}/b'))
        self.assertFalse(paths.is_unfilled(None))
        self.assertIsNone(paths.first_value('${a}', None, ' '))


class ProjectsTest(PathsBase):
    def test_option_env_then_default(self):
        self.assertEqual(paths.resolve_projects('~/t', {}), self.root / 't')
        self.assertEqual(paths.resolve_projects(None, {'ANOMALY_PROJECTS': str(self.root / 'p')}), self.root / 'p')
        self.assertEqual(paths.resolve_projects(None, {}), self.root / '.claude' / 'projects')
        self.assertEqual(paths.resolve_projects('${projects}', {}), self.root / '.claude' / 'projects')
        env = {'CLAUDE_CONFIG_DIR': str(self.root / 'cfg')}
        self.assertEqual(paths.resolve_projects(None, env), self.root / 'cfg' / 'projects')
        self.assertEqual(paths.resolve_projects('${projects}', env), self.root / 'cfg' / 'projects')
        self.assertEqual(paths.resolve_projects('~/t', env), self.root / 't')
        both = {**env, 'ANOMALY_PROJECTS': str(self.root / 'p')}
        self.assertEqual(paths.resolve_projects(None, both), self.root / 'p')
        self.assertEqual(paths.resolve_projects('~/t', both), self.root / 't')
        for unset in ('', '  ', '${CLAUDE_CONFIG_DIR}'):
            with self.subTest(config_dir=unset):
                self.assertEqual(paths.resolve_projects(None, {'CLAUDE_CONFIG_DIR': unset}),
                                 self.root / '.claude' / 'projects')


class UserConfigTest(PathsBase):
    def test_option_env_then_the_claude_folder_under_the_user_folder(self):
        self.assertEqual(paths.resolve_user_config('~/cfg', {}), self.root / 'cfg')
        env = {'ANOMALY_USER_CONFIG': str(self.root / 'from-env')}
        self.assertEqual(paths.resolve_user_config(None, env), self.root / 'from-env')
        self.assertEqual(paths.resolve_user_config(None, {}), self.root / '.claude')
        self.assertEqual(paths.resolve_user_config('${user_config.x}', {}), self.root / '.claude')


class PluginRootTest(PathsBase):
    def test_option_env_then_the_folder_that_holds_the_package(self):
        self.assertEqual(paths.resolve_plugin_root('~/p', {}), self.root / 'p')
        env = {'CLAUDE_PLUGIN_ROOT': str(self.root / 'from-env')}
        self.assertEqual(paths.resolve_plugin_root(None, env), self.root / 'from-env')
        package_parent = Path(paths.__file__).resolve().parent.parent
        self.assertEqual(paths.resolve_plugin_root(None, {}), package_parent)
        self.assertEqual(paths.resolve_plugin_root('${CLAUDE_PLUGIN_ROOT}', {}), package_parent)
        self.assertTrue((package_parent / '.claude-plugin' / 'plugin.json').is_file())


class HostTest(PathsBase):
    def test_option_beats_env_live_vars_and_default_host(self):
        env = {'ANOMALY_HOST': 'cursor', 'ANTIGRAVITY_AGENT': '1', 'CLAUDECODE': '1'}
        self.assertEqual(paths.resolve_host('codex', env, 'antigravity'), 'codex')

    def test_anomaly_host_beats_live_vars_and_default_host(self):
        env = {'ANOMALY_HOST': 'cursor', 'ANTIGRAVITY_AGENT': '1'}
        for case, option in (('no_option', None), ('blank', '  '), ('unfilled', '${host}')):
            with self.subTest(case=case):
                self.assertEqual(paths.resolve_host(option, env, 'codex'), 'cursor')

    def test_live_ai_env_vars_detect_host_over_default_host(self):
        cases = (
            ('ANTIGRAVITY_AGENT', '1', 'antigravity', 'claude'),
            ('CLAUDECODE', '1', 'claude', 'antigravity'),
            ('CLAUDE_PLUGIN_ROOT', '/plugin', 'claude', 'antigravity'),
            ('CODEX_SANDBOX', '1', 'codex', 'claude'),
            ('CODEX_CI', '1', 'codex', 'claude'),
            ('CURSOR_TRACE_ID', 'trace-1', 'cursor', 'claude'),
        )
        for env_key, env_val, expected, default_host in cases:
            with self.subTest(env_key=env_key):
                self.assertEqual(paths.resolve_host(None, {env_key: env_val}, default_host), expected)

    def test_default_host_then_claude_fallback(self):
        self.assertEqual(paths.resolve_host(None, {}, 'antigravity'), 'antigravity')
        self.assertEqual(paths.resolve_host('  ', {'ANOMALY_HOST': ''}, 'cursor'), 'cursor')
        self.assertEqual(paths.resolve_host(None, {}, None), 'claude')
        self.assertEqual(paths.resolve_host('', {'ANOMALY_HOST': '  '}, '  '), 'claude')


class SessionTest(PathsBase):
    def test_option_then_env_precedence(self):
        all_env = {
            'ANOMALY_SESSION_ID': 'from-anomaly',
            'ANTIGRAVITY_CONVERSATION_ID': 'from-antigravity',
            'CLAUDE_SESSION_ID': 'from-claude',
        }
        self.assertEqual(paths.resolve_session('from-option', all_env), 'from-option')
        for case, option in (('no_option', None), ('blank', '  '), ('unfilled', '${CLAUDE_SESSION_ID}')):
            with self.subTest(case=case):
                self.assertEqual(paths.resolve_session(option, all_env), 'from-anomaly')
        self.assertEqual(
            paths.resolve_session(None, {
                'ANOMALY_SESSION_ID': '  ',
                'ANTIGRAVITY_CONVERSATION_ID': 'from-antigravity',
                'CLAUDE_SESSION_ID': 'from-claude',
            }),
            'from-antigravity',
        )
        self.assertEqual(
            paths.resolve_session(None, {
                'ANOMALY_SESSION_ID': '',
                'ANTIGRAVITY_CONVERSATION_ID': '${ANTIGRAVITY_CONVERSATION_ID}',
                'CLAUDE_SESSION_ID': 'from-claude',
            }),
            'from-claude',
        )
        self.assertEqual(
            paths.resolve_session(None, {'CLAUDE_CODE_SESSION_ID': 'from-claude-code'}),
            'from-claude-code',
        )
        self.assertEqual(
            paths.resolve_session(None, {
                'CLAUDE_SESSION_ID': 'from-claude',
                'CLAUDE_CODE_SESSION_ID': 'from-claude-code',
            }),
            'from-claude',
        )

    def test_unset_blank_or_unfilled_returns_none(self):
        self.assertIsNone(paths.resolve_session(None, {}))
        env = {
            'ANOMALY_SESSION_ID': '',
            'ANTIGRAVITY_CONVERSATION_ID': '  ',
            'CLAUDE_SESSION_ID': '${CLAUDE_SESSION_ID}',
        }
        self.assertIsNone(paths.resolve_session('  ', env))


if __name__ == '__main__':
    unittest.main()
