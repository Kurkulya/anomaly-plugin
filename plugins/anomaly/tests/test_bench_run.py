"""`bench run <set>`: builds a set's scratch copy, starts the agent once through the host's headless runner
and prints the `bench score` lines (p2-16-bench-run ticket 01). The unit tests inject a fake runner or a fake
`run_limited`; the one CLI test fakes the `claude` process, so no real `claude` ever starts."""
import contextlib
import importlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from anomaly_loop import bench, paths
from anomaly_loop.files import RecordError
from tests.fixtures import BENCH, run_cli

REAL_POPEN = subprocess.Popen
SETS = ('code', 'security', 'feature', 'feature-rules', 'feature-cumulative', 'docs', 'plan-spec', 'plan-tickets')
FINDING = '- [High] shelf/paging.py:13 — off by one — fix: use < — observed'
DOCS_SUBJECTS = ['docs(notes): add the notes store and its two ADRs',
                 'refactor(notes): replace the per-call file read with an in-memory cache']
AGENTS = ('code', 'feature', 'security', 'plan', 'docs', 'mine')
MODELS = {'review': 'm-review', 'review_code': 'm-code', 'review_feature': 'm-feature', 'review_security': 'm-security'}


def bench_run():
    return importlib.import_module('anomaly_loop.bench_run')


def git(folder, *args):
    done = subprocess.run(['git', *args], cwd=folder, capture_output=True, text=True, encoding='utf-8')
    return done.stdout


def tree(folder, base='HEAD'):
    return set(git(folder, 'ls-tree', '-r', '--name-only', base).split())


def files_of(folder):
    return {path.relative_to(folder).as_posix() for path in Path(folder).rglob('*') if path.is_file()}


def paths_in(prompt):
    """The existing files and folders the prompt names, by their words."""
    found = []
    for word in re.split(r'\s+', prompt):
        word = word.strip('.,:;\'"`()[]')
        if word and (Path(word).is_absolute() and Path(word).exists()):
            found.append(Path(word))
    return found


def names_reachable(prompt):
    names = set()
    for path in paths_in(prompt):
        names.add(path.name)
        if path.is_dir():
            names.update(child.name for child in path.iterdir())
    return names


class FakeRunner:
    """The host's headless runner: records its arguments and what the scratch copy held at the call."""

    def __init__(self, result_text=FINDING, capped=False, error=None):
        self.result_text, self.capped, self.error, self.calls = result_text, capped, error, []

    def run(self, **kwargs):
        scratch = Path(kwargs['scratch'])
        self.calls.append({**kwargs, 'head': tree(scratch), 'before': tree(scratch, 'HEAD~1'),
                           'prompt_paths': [str(path) for path in paths_in(kwargs['prompt'])],
                           'names': names_reachable(kwargs['prompt']),
                           'unit_dirs': [path for path in paths_in(kwargs['prompt']) if (path / 'stories.md').is_file()],
                           'subjects': git(scratch, 'log', '--reverse', '--format=%s').splitlines(),
                           'last_body': git(scratch, 'log', '-1', '--format=%b').strip()})
        if self.error:
            raise self.error
        return {'start': 'a', 'end': 'b', 'exit_code': 0, 'timed_out': False, 'capped': self.capped,
                'session_id': 's', 'result_text': self.result_text, 'answer': {'result': self.result_text}}


class RunCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.scratch_root = self.root / 'scratch'
        self.scratch_root.mkdir()
        patch = mock.patch.object(tempfile, 'tempdir', str(self.scratch_root))
        patch.start()
        self.addCleanup(patch.stop)
        self.data, self.home, self.plugin = self.root / 'data', self.root / 'home', self.root / 'plugin'
        (self.plugin / 'agents').mkdir(parents=True)
        for name in AGENTS:
            (self.plugin / 'agents' / f'{name}.md').write_text(f'# {name}\n', encoding='utf-8')

    def run_set(self, name, runner, **changes):
        options = {'host': 'claude', 'runner': runner, 'plugin': self.plugin, 'data': self.data, 'home': self.home,
                   'models': MODELS, 'max_usd': 1.0, 'max_minutes': 1.0}
        options.update(changes)
        return bench_run().run_set(name, **options)

    def refused(self, name, runner, *fragments, **changes):
        with self.assertRaises(RecordError) as caught:
            self.run_set(name, runner, **changes)
        for fragment in fragments:
            self.assertIn(fragment, str(caught.exception))
        if runner is not None:
            self.assertEqual(runner.calls, [])
        return str(caught.exception)


class ScratchLayoutTest(RunCase):
    def test_a_base_and_change_set_is_two_commits_the_second_laid_over_the_first(self):
        runner = FakeRunner()
        self.run_set('code', runner)
        call = runner.calls[0]
        base, change = files_of(BENCH / 'code' / 'base'), files_of(BENCH / 'code' / 'change')
        self.assertEqual(call['before'], base)
        self.assertEqual(call['head'], base | change)

    def test_the_docs_set_takes_its_two_commit_messages_from_commits_md_base_first(self):
        runner = FakeRunner()
        self.run_set('docs', runner)
        call = runner.calls[0]
        self.assertEqual(call['subjects'], DOCS_SUBJECTS)
        self.assertEqual(call['last_body'], 'A second read of the same file now costs nothing.')
        self.assertEqual(call['before'], files_of(BENCH / 'docs' / 'base'))

    def test_a_checkout_and_unit_set_commits_the_checkout_and_copies_the_unit_to_a_folder_outside_it(self):
        runner = FakeRunner()
        self.run_set('plan-spec', runner)
        call = runner.calls[0]
        self.assertEqual(call['head'], files_of(BENCH / 'plan' / 'spec' / 'checkout'))
        unit = call['unit_dirs']
        self.assertTrue(unit, call['prompt'])
        self.assertFalse(Path(call['scratch']).resolve() in Path(unit[0]).resolve().parents)

    def test_a_rules_set_copies_brief_md_and_skill_md_for_the_prompt(self):
        runner = FakeRunner()
        self.run_set('feature-rules', runner)
        self.assertTrue({'brief.md', 'SKILL.md'} <= runner.calls[0]['names'], runner.calls[0]['prompt'])


class ScratchCleanupTest(RunCase):
    def assert_scratch_gone(self, runner):
        self.assertEqual(len(runner.calls), 1)
        self.assertFalse(Path(runner.calls[0]['scratch']).exists())

    def test_the_scratch_copy_is_deleted_after_a_run(self):
        runner = FakeRunner()
        self.run_set('code', runner)
        self.assert_scratch_gone(runner)

    def test_the_scratch_copy_is_deleted_when_the_run_fails(self):
        runner = FakeRunner(error=RecordError('cannot run claude: boom'))
        with self.assertRaises(RecordError):
            self.run_set('code', runner)
        self.assert_scratch_gone(runner)

    def test_the_scratch_copy_is_deleted_when_the_run_was_capped(self):
        runner = FakeRunner(capped=True)
        self.run_set('code', runner)
        self.assert_scratch_gone(runner)


class RunnerCallTest(RunCase):
    def test_the_agent_starts_headless_with_its_name_the_plugin_folder_and_the_installed_plugin_off(self):
        runner = FakeRunner()
        self.run_set('feature-rules', runner)
        call = runner.calls[0]
        self.assertIn(call['agent'], ('feature', 'anomaly:feature'))
        self.assertEqual(Path(call['snapshot']), self.plugin)
        self.assertTrue(call['plugin_off'])

    def test_the_runner_command_has_agent_plugin_dir_model_the_caps_and_a_setting_that_turns_the_plugin_off(self):
        commands = []

        def fake_limited(command, folder, timeout, env=None, text=None):
            commands.append((list(command), timeout))
            return subprocess.CompletedProcess(command, 0, json.dumps({'result': FINDING}), ''), False

        from anomaly_loop.hosts.claude.replay import ClaudeReplayRunner
        self.run_set('code', ClaudeReplayRunner(), run_limited=fake_limited, max_usd=2.5, max_minutes=1.5,
                     model='m-x')
        command, timeout = commands[0]

        def option(name):
            return command[command.index(name) + 1]

        self.assertIn(option('--agent'), ('code', 'anomaly:code'))
        self.assertEqual(Path(option('--plugin-dir')), self.plugin)
        self.assertEqual(option('--model'), 'm-x')
        self.assertEqual(float(option('--max-budget-usd')), 2.5)
        self.assertEqual(timeout, 90)
        enabled = json.loads(option('--settings'))['enabledPlugins']
        self.assertTrue(enabled and not any(enabled.values()), enabled)

    def test_the_runner_builds_the_old_replay_command_when_given_no_agent_and_no_plugin_off(self):
        commands = []

        def fake_limited(command, folder, timeout, env=None, text=None):
            commands.append(list(command))
            return subprocess.CompletedProcess(command, 0, '{}', ''), False

        from anomaly_loop.hosts.claude.replay import ClaudeReplayRunner
        ClaudeReplayRunner().run(scratch=self.root, snapshot=self.plugin, home=self.home, prompt='go',
                                 max_budget_usd='5', run_limited=fake_limited)
        self.assertEqual(commands[0][1:], ['-p', '--output-format', 'json', '--plugin-dir', str(self.plugin),
                                           '--permission-mode', 'auto', '--max-budget-usd', '5'])


class PromptTest(RunCase):
    def prompt_of(self, name, **changes):
        runner = FakeRunner()
        self.run_set(name, runner, **changes)
        call = runner.calls[0]
        text = call['prompt']
        for path in sorted({str(call['scratch']), *call['prompt_paths']}, key=len, reverse=True):
            text = text.replace(path, '<path>')
        return call['prompt'], text

    def test_each_mode_has_one_fixed_prompt_with_the_run_paths_filled_in(self):
        modes = {'ticket': 'code', 'rules': 'feature-rules', 'cumulative': 'feature-cumulative', 'docs': 'docs',
                 'spec': 'plan-spec', 'tickets': 'plan-tickets'}
        fixed = {mode: self.prompt_of(name)[1] for mode, name in modes.items()}
        self.assertEqual(len(set(fixed.values())), len(modes), fixed)
        for mode, name in modes.items():
            self.assertEqual(self.prompt_of(name)[1], fixed[mode])
            self.assertIn('<path>', fixed[mode])
        for name in ('security', 'feature'):
            self.assertEqual(self.prompt_of(name)[1], fixed['ticket'])

    def test_the_mode_option_overrides_the_mode_the_folder_gives(self):
        self.assertEqual(self.prompt_of('code', mode='cumulative')[1], self.prompt_of('feature-cumulative')[1])


class ScoreTest(RunCase):
    def test_the_raw_output_is_kept_in_the_data_folder_and_scored_by_bench_score_code(self):
        text = f'RAWMARK prose\n{FINDING}\n'
        lines = self.run_set('code', FakeRunner(result_text=text))
        kept = [path for path in files_of(self.data) if 'RAWMARK' in (self.data / path).read_text(encoding='utf-8')]
        self.assertTrue(kept, files_of(self.data))
        fixture = bench.load_fixture(str(BENCH / 'code' / 'defects.json'))
        run = bench.score_run(fixture, bench.parse_findings(text, 'run'))
        self.assertEqual(list(lines), bench.render(fixture, [run]))


class RefusalTest(RunCase):
    def test_a_host_without_a_headless_runner_is_told_to_run_the_set_by_hand_and_nothing_runs(self):
        message = self.refused('code', None, host='codex')
        self.assertEqual(message, 'bench run: no headless runner for host codex; run the set by hand (docs/reference.md)')
        self.assertEqual(list(self.scratch_root.iterdir()), [])
        self.assertFalse(self.data.exists() and files_of(self.data))

    def test_an_unknown_set_is_refused_with_the_list_of_sets(self):
        runner = FakeRunner()
        message = self.refused('nope', runner, 'nope')
        for name in SETS:
            self.assertIn(name, message)
        self.assertEqual(list(self.scratch_root.iterdir()), [])

    def test_a_plugin_folder_without_the_agents_file_is_refused_with_the_path_named(self):
        (self.plugin / 'agents' / 'code.md').unlink()
        self.refused('code', FakeRunner(), str(self.plugin / 'agents' / 'code.md'))

    def test_a_run_without_max_usd_and_max_minutes_is_refused_with_both_flags_named(self):
        self.refused('code', FakeRunner(), '--max-usd', '--max-minutes', max_usd=None, max_minutes=None)


class ModelAndPluginTest(RunCase):
    def model_of(self, name, **changes):
        runner = FakeRunner()
        self.run_set(name, runner, **changes)
        return runner.calls[0]['model']

    def test_the_model_is_the_role_the_pipeline_dispatches_the_agent_with(self):
        for name, role in (('code', 'review_code'), ('feature', 'review_feature'), ('feature-rules', 'review_feature'),
                           ('security', 'review_security'), ('plan-spec', 'review'), ('docs', 'review')):
            with self.subTest(set=name):
                self.assertEqual(self.model_of(name), MODELS[role])
        with self.subTest(set='a user agent'):
            self.assertEqual(self.model_of('code', agent='mine'), MODELS['review'])

    def test_the_model_option_overrides_the_role(self):
        self.assertEqual(self.model_of('code', model='m-x'), 'm-x')

    def test_the_plugin_folder_is_the_one_the_cli_runs_from_unless_the_plugin_option_names_another(self):
        runner = FakeRunner()
        self.run_set('code', runner, plugin=None)
        self.assertEqual(Path(runner.calls[0]['snapshot']), paths.DEFAULT_PLUGIN_ROOT)
        self.run_set('code', runner)
        self.assertEqual(Path(runner.calls[1]['snapshot']), self.plugin)


class BenchRunCliTest(unittest.TestCase):
    def test_bench_run_on_the_fake_claude_prints_the_bench_score_lines(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        reply = json.dumps({'type': 'result', 'subtype': 'success', 'session_id': 's', 'result': FINDING + '\n'})

        class FakeProcess:
            returncode = 0

            def __init__(self, command):
                self.args = command

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def communicate(self, text=None, timeout=None):
                return reply, ''

        def popen(command, *args, **kwargs):
            if Path(str(command[0])).stem.lower() == 'claude':
                return FakeProcess(command)
            return REAL_POPEN(command, *args, **kwargs)

        environ = {paths.HOST_ENV: 'claude',
                   paths.ANOMALY_HOME_ENV: str(root / 'home'), paths.ANOMALY_DATA_ENV: str(root / 'data')}
        with mock.patch('subprocess.Popen', popen), mock.patch.object(tempfile, 'tempdir', str(root)):
            code, out, err = run_cli('bench', 'run', 'code', '--max-usd', '1', '--max-minutes', '1', environ=environ)
        self.assertEqual(code, 0, err)
        self.assertIn('fixture code: 10 planted defects, 3 decoys', out)
        self.assertIn('found: 1 of 10', out)
        self.assertIn('median of 1 run', out)


class ModeLayoutRefusalTest(RunCase):
    def test_a_mode_that_reads_more_than_the_repository_is_refused_for_a_set_without_it(self):
        self.refused('code', FakeRunner(), 'mode spec needs a set with checkout/ and unit/', mode='spec')
        self.refused('code', FakeRunner(), 'mode rules needs a set with brief.md and SKILL.md', mode='rules')
        self.refused('feature-rules', FakeRunner(), 'mode ticket needs a set with base/ and change/', mode='ticket')
        self.assertEqual(list(self.scratch_root.iterdir()), [])


class ModelEffortTest(RunCase):
    def test_a_role_value_with_an_effort_word_gives_only_the_model_word_to_the_runner(self):
        runner = FakeRunner()
        self.run_set('code', runner, models={**MODELS, 'review_code': 'm-code high'})
        self.assertEqual(runner.calls[0]['model'], 'm-code')

    def test_a_model_argument_with_an_effort_word_gives_only_the_model_word_to_the_runner(self):
        runner = FakeRunner()
        self.run_set('code', runner, model='m-x high')
        self.assertEqual(runner.calls[0]['model'], 'm-x')


class RunFolderTest(RunCase):
    def test_only_the_raw_answer_stays_in_the_data_folder_after_a_rules_run(self):
        self.run_set('feature-rules', FakeRunner())
        kept = files_of(self.data)
        self.assertEqual(len(kept), 1, kept)
        self.assertTrue(next(iter(kept)).endswith('.txt'), kept)

    def test_remove_tree_makes_a_read_only_file_writable_and_removes_it(self):
        folder = self.root / 'repo'
        (folder / '.git').mkdir(parents=True)
        locked = folder / '.git' / 'pack'
        locked.write_text('x', encoding='utf-8')
        os.chmod(locked, stat.S_IREAD)
        real_unlink = os.unlink

        def unlink(path, *, dir_fd=None):
            if not os.stat(path, dir_fd=dir_fd).st_mode & stat.S_IWRITE:
                raise PermissionError(path)
            real_unlink(path, dir_fd=dir_fd)

        with mock.patch('os.unlink', unlink):
            bench_run().remove_tree(folder)
        self.assertFalse(folder.exists())


class BadModelsCliTest(unittest.TestCase):
    def test_a_bad_models_line_is_refused_and_nothing_runs(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / 'home').mkdir()
        (root / 'home' / 'profile.md').write_text('---\nmodels:\n  review: opus bogus\n---\n', encoding='utf-8')
        environ = {paths.HOST_ENV: 'claude',
                   paths.ANOMALY_HOME_ENV: str(root / 'home'), paths.ANOMALY_DATA_ENV: str(root / 'data')}
        def popen(command, *args, **kwargs):
            if Path(str(command[0])).stem.lower() == 'claude':
                raise AssertionError('claude must not start')
            return REAL_POPEN(command, *args, **kwargs)

        with mock.patch('subprocess.Popen', popen):
            code, out, err = run_cli('bench', 'run', 'code', '--max-usd', '1', '--max-minutes', '1', environ=environ)
        self.assertNotEqual(code, 0)
        self.assertIn('review', err)
        self.assertFalse((root / 'data').exists())


class SequenceRunner(FakeRunner):
    """A fake runner whose Nth call answers with the Nth text."""

    def __init__(self, texts):
        super().__init__()
        self.texts = list(texts)

    def run(self, **kwargs):
        self.result_text = self.texts[len(self.calls)]
        return super().run(**kwargs)


class ChooseSetsTest(RunCase):
    """`run_command` with the arguments the `bench run` action declares (ticket 02): the host's runner and the
    models come from a faked port resolution, so no profile and no real `claude` is involved."""

    def command(self, runner, **changes):
        from anomaly_loop import ports
        args = {'set': None, 'all': False, 'runs': 1, 'agent': None, 'fixture': None, 'max_usd': 1.0,
                'max_minutes': 1.0, 'model': None, 'plugin': str(self.plugin), 'mode': None, 'home': str(self.home),
                'host': 'claude', 'data': str(self.data)}
        args.update(changes)
        resolution = types.SimpleNamespace(
            home=self.home, host_name='claude', host=types.SimpleNamespace(replay=runner),
            models={role: types.SimpleNamespace(value=value) for role, value in MODELS.items()})
        out = io.StringIO()
        with mock.patch.object(ports, 'resolve', return_value=resolution), \
                mock.patch.object(ports, 'checked', return_value=resolution), contextlib.redirect_stdout(out):
            code = bench_run().run_command(types.SimpleNamespace(**args), {})
        return code, out.getvalue().splitlines()

    def test_all_runs_the_eight_plugin_sets_in_the_order_of_the_list(self):
        runner = FakeRunner()
        code, lines = self.command(runner, all=True)
        self.assertEqual(code, 0)
        self.assertEqual(len(runner.calls), 8)
        self.assertEqual([line[len('fixture '):].split(':')[0] for line in lines if line.startswith('fixture ')],
                         ['code', 'security', 'feature', 'feature rules mode', 'feature cumulative mode', 'docs',
                          'plan spec', 'plan tickets'])

    def test_runs_n_starts_the_set_n_times_and_scores_the_median_as_bench_score_does(self):
        texts = [FINDING, 'no findings', FINDING]
        runner = SequenceRunner(texts)
        code, lines = self.command(runner, set='code', runs=3)
        self.assertEqual(code, 0)
        self.assertEqual(len(runner.calls), 3)
        fixture = bench.load_fixture(str(BENCH / 'code' / 'defects.json'))
        scored = [bench.score_run(fixture, bench.parse_findings(text, 'run')) for text in texts]
        self.assertEqual(lines, bench.render(fixture, scored))

    def test_runs_above_the_cap_is_refused_with_the_cap_named_and_nothing_runs(self):
        from anomaly_loop import constants
        runner = FakeRunner()
        with self.assertRaises(RecordError) as caught:
            self.command(runner, set='code', runs=constants.BENCH_MAX_RUNS + 1)
        self.assertIn(str(constants.BENCH_MAX_RUNS), str(caught.exception))
        self.assertEqual(runner.calls, [])
        self.assertEqual(list(self.scratch_root.iterdir()), [])

    def test_a_users_agent_runs_on_a_users_fixture_named_by_the_fixture_value_of_its_defects_json(self):
        fixture_dir = self.root / 'mine-fixture'
        shutil.copytree(BENCH / 'code', fixture_dir)
        defects = json.loads((fixture_dir / 'defects.json').read_text(encoding='utf-8'))
        defects['fixture'] = 'my own set'
        (fixture_dir / 'defects.json').write_text(json.dumps(defects), encoding='utf-8')
        runner = FakeRunner()
        code, lines = self.command(runner, agent='mine', fixture=str(fixture_dir))
        self.assertEqual(code, 0)
        self.assertEqual(len(runner.calls), 1)
        self.assertIn(runner.calls[0]['agent'], ('mine', 'anomaly:mine'))
        self.assertEqual(runner.calls[0]['head'], files_of(fixture_dir / 'base') | files_of(fixture_dir / 'change'))
        self.assertTrue(lines[0].startswith('fixture my own set:'), lines)
        self.assertTrue(any(path.startswith('bench-run/my own set-') for path in files_of(self.data)),
                        files_of(self.data))

    def test_a_fixture_value_with_a_slash_names_its_raw_answer_file_with_a_safe_name(self):
        fixture_dir = self.root / 'mine-fixture'
        shutil.copytree(BENCH / 'code', fixture_dir)
        defects = json.loads((fixture_dir / 'defects.json').read_text(encoding='utf-8'))
        defects['fixture'] = 'my/own set'
        (fixture_dir / 'defects.json').write_text(json.dumps(defects), encoding='utf-8')
        code, lines = self.command(FakeRunner(), agent='mine', fixture=str(fixture_dir))
        self.assertEqual(code, 0)
        self.assertTrue(lines[0].startswith('fixture my/own set:'), lines)
        raw = [path for path in files_of(self.data) if path.startswith('bench-run/')]
        self.assertEqual(len(raw), 1, raw)
        self.assertTrue(raw[0].startswith('bench-run/my-own set-') and '/' not in raw[0][len('bench-run/'):], raw)

    def test_runs_below_one_is_refused_and_nothing_runs(self):
        from anomaly_loop import constants
        for runs in (0, -1):
            with self.subTest(runs=runs):
                runner = FakeRunner()
                with self.assertRaises(RecordError) as caught:
                    self.command(runner, set='code', runs=runs)
                self.assertEqual(str(caught.exception), f'bench run takes 1 to {constants.BENCH_MAX_RUNS} runs')
                self.assertEqual(runner.calls, [])

    def test_fixture_without_agent_is_refused_and_nothing_runs(self):
        runner = FakeRunner()
        with self.assertRaises(RecordError) as caught:
            self.command(runner, fixture=str(self.root / 'mine-fixture'))
        self.assertEqual(str(caught.exception), 'bench run: --fixture needs --agent')
        self.assertEqual(runner.calls, [])

    def test_agent_runs_on_a_set_name_or_on_all(self):
        runner = FakeRunner()
        code, _ = self.command(runner, set='code', agent='mine')
        self.assertEqual(code, 0)
        self.assertEqual(len(runner.calls), 1)
        self.assertIn(runner.calls[0]['agent'], ('mine', 'anomaly:mine'))
        with self.subTest(all=True):
            runner = FakeRunner()
            code, _ = self.command(runner, all=True, agent='mine')
            self.assertEqual(code, 0)
            self.assertEqual(len(runner.calls), 8)
            self.assertTrue(all(call['agent'] in ('mine', 'anomaly:mine') for call in runner.calls))

    def test_flags_that_conflict_are_refused_naming_both_and_nothing_runs(self):
        cases = [({'all': True, 'set': 'code'}, '--all and a set name'),
                 ({'all': True, 'fixture': 'f', 'agent': 'mine'}, '--all and --fixture'),
                 ({'set': 'code', 'fixture': 'f', 'agent': 'mine'}, 'a set name and --fixture'),
                 ({'agent': 'mine'}, '--agent needs a set name, --all or --fixture')]
        for changes, words in cases:
            with self.subTest(changes=changes):
                runner = FakeRunner()
                with self.assertRaises(RecordError) as caught:
                    self.command(runner, **changes)
                self.assertIn(words, str(caught.exception))
                self.assertEqual(runner.calls, [])


class ListSetsCliTest(unittest.TestCase):
    def test_bench_run_with_no_set_prints_the_plugin_sets_and_exits_0_without_starting_claude(self):
        def popen(command, *args, **kwargs):
            if Path(str(command[0])).stem.lower() == 'claude':
                raise AssertionError('claude must not start')
            return REAL_POPEN(command, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            environ = {paths.HOST_ENV: 'claude', paths.ANOMALY_HOME_ENV: str(Path(tmp) / 'home'),
                       paths.ANOMALY_DATA_ENV: str(Path(tmp) / 'data')}
            with mock.patch('subprocess.Popen', popen):
                code, out, err = run_cli('bench', 'run', environ=environ)
            self.assertEqual(code, 0, err)
            for name in SETS:
                self.assertIn(name, out)
            self.assertFalse((Path(tmp) / 'data').exists())


if __name__ == '__main__':
    unittest.main()
