"""`bench run <set>`: builds a set's scratch copy, starts the agent once through the host's headless runner
and prints the `bench score` lines (p2-16-bench-run ticket 01). The unit tests inject a fake runner or a fake
`run_limited`; the one CLI test fakes the `claude` process, so no real `claude` ever starts."""
import contextlib
import hashlib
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
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest import mock

from anomaly_loop import bench_exec, bench_score, cli, eval_spend, paths
from anomaly_loop.files import RecordError
from tests.fixtures import (BENCH, NOW, PLUGIN, TICKET_KEY, assistant, run_cli, ts, user, write_jsonl,
                            write_metrics_rows, write_text)
from tests.test_eval_spend import NOON, refusal, spend_row, spends_in_first_run, write_eval_transcript

REAL_POPEN = subprocess.Popen
SETS = ('code', 'security', 'feature', 'feature-rules', 'feature-cumulative', 'docs', 'plan-spec', 'plan-tickets')
FINDING = '- [High] board/estimates.py:6 — the estimate is a float — fix: keep whole minutes — observed'
DOCS_SUBJECTS = ['feat(apiary): add the inspection log',
                 'refactor(apiary): switch to one log file for each hive']
AGENTS = ('code', 'feature', 'security', 'plan', 'docs', 'mine')
MODELS = {'review': 'm-review', 'review_code': 'm-code', 'review_feature': 'm-feature', 'review_security': 'm-security'}


def bench_run():
    return importlib.import_module('anomaly_loop.bench_run')


def bench_history():
    return importlib.import_module('anomaly_loop.bench_history')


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


class LinuxOrder(type(Path())):
    """A path that sorts as on Linux, on every system."""

    def __lt__(self, other):
        return PurePosixPath(self.as_posix()) < PurePosixPath(other.as_posix())


class WindowsOrder(type(Path())):
    """A path that sorts as on Windows, on every system."""

    def __lt__(self, other):
        return PureWindowsPath(self.as_posix()) < PureWindowsPath(other.as_posix())


def sha_in_order(folder, names):
    """The `folder_sha` digest of these files of `folder`, read in this order."""
    digest = hashlib.sha256()
    for name in names:
        data = (folder / name).read_bytes()
        digest.update(f'{name}\0{len(data)}\0'.encode('utf-8') + data)
    return digest.hexdigest()


class FakeRunner:
    """The host's headless runner: records its arguments and what the scratch copy held at the call."""

    def __init__(self, result_text=FINDING, capped=False, error=None, exit_code=0, is_error=False):
        self.result_text, self.capped, self.error, self.calls = result_text, capped, error, []
        self.exit_code, self.is_error = exit_code, is_error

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
        return {'start': '2026-12-09T10:00:00+00:00', 'end': '2026-12-09T10:01:30+00:00', 'exit_code': self.exit_code, 'timed_out': False,
                'capped': self.capped, 'session_id': 's', 'result_text': self.result_text,
                'answer': {'result': self.result_text, 'is_error': self.is_error}}


class StepRunner(FakeRunner):
    """A fake runner whose Nth call takes the Nth step: the attributes that differ from a clean run."""

    def __init__(self, *steps):
        super().__init__()
        self.steps = steps

    def run(self, **kwargs):
        clean = {'result_text': FINDING, 'capped': False, 'error': None, 'exit_code': 0}
        vars(self).update({**clean, **self.steps[len(self.calls)]})
        return super().run(**kwargs)


class RunCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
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
                   'models': MODELS, 'max_usd': 1.0, 'max_minutes': 1.0,
                   'environ': {paths.PROJECTS_ENV: str(self.root / 'projects')}}
        options.update(changes)
        return bench_run().run_set(name, **options)

    def command(self, runner, **changes):
        from anomaly_loop import ports
        args = {'set': None, 'all': False, 'runs': 1, 'agent': None, 'fixture': None, 'max_usd': 1.0,
                'max_minutes': 1.0, 'model': None, 'plugin': str(self.plugin), 'mode': None, 'home': str(self.home),
                'host': 'claude', 'data': str(self.data), 'before': None, 'holdout': False, 'over_cap': False,
                'now': NOW}
        args.update(changes)
        resolution = types.SimpleNamespace(
            home=self.home, host_name='claude', host=types.SimpleNamespace(replay=runner),
            eval_month_usd=ports.Setting('75', 'core'), problems=())
        (self.root / 'projects').mkdir(exist_ok=True)
        environ = {paths.ANOMALY_HOME_ENV: str(self.home), paths.ANOMALY_DATA_ENV: str(self.data),
                   paths.PROJECTS_ENV: str(self.root / 'projects')}
        out = self.output = io.StringIO()
        with mock.patch.object(ports, 'resolve', return_value=resolution), \
                mock.patch.object(ports, 'checked', return_value=resolution), \
                mock.patch.object(ports, 'profile_models', return_value=dict(MODELS)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = bench_run().run_command(types.SimpleNamespace(**args), environ)
        return code, out.getvalue().splitlines()

    def score_lines(self, *texts):
        """What `bench score` prints for these answers of the `code` set."""
        answers = [self.root / f'answer{number}.txt' for number in range(1, len(texts) + 1)]
        for path, text in zip(answers, texts):
            path.write_text(text, encoding='utf-8')
        code, out, err = run_cli('bench', 'score', str(BENCH / 'code' / 'defects.json'), *map(str, answers))
        self.assertEqual(code, 0, err)
        return out.splitlines()

    def own_set(self, **extra):
        """A user's set folder of two planted defects and one decoy; `extra` goes into its defects.json."""
        folder = self.root / 'own-set'
        for layer, text in (('base', 'x = 1\n'), ('change', 'x = 20\n')):
            (folder / layer).mkdir(parents=True, exist_ok=True)
            (folder / layer / 'a.py').write_text(text, encoding='utf-8')
        items = [{'id': ident, 'min_severity': 'High', 'places': [{'file': file, 'lines': [1, 1]}]}
                 for ident, file in (('D1', 'a.py'), ('D2', 'b.py'), ('N1', 'decoy.py'))]
        (folder / 'defects.json').write_text(
            json.dumps({'fixture': 'own set', 'defects': items[:2], 'decoys': items[2:], **extra}), encoding='utf-8')
        return str(folder)

    def old_plugin(self):
        """A plugin folder whose agent files differ from the ones of the plugin under run."""
        folder = self.root / 'old-plugin'
        (folder / 'agents').mkdir(parents=True, exist_ok=True)
        for name in AGENTS:
            (folder / 'agents' / f'{name}.md').write_text(f'# {name} before\n', encoding='utf-8')
        return folder

    def holdout_call(self, fixture_dir, call, *steps, **changes):
        """One `run_set` call on a user's set at the time `call`, one run for each step (one clean run with none)."""
        runner = StepRunner(*(steps or ({},)))
        return list(self.run_set(fixture_dir, runner, agent='mine', fixture_dir=fixture_dir, call=call,
                                 runs=len(steps) or 1, **changes))

    def transcript(self, *models):
        """The transcript of the fake runner's session with one call for each of `models`; none with no models."""
        path = self.root / 'projects' / 'project' / 's.jsonl'
        path.unlink(missing_ok=True)
        if models:
            write_jsonl(path, [assistant(ts(number), f's-{number}', model=model)
                               for number, model in enumerate(models, 1)])

    def history_rows(self):
        history = self.home / 'bench-runs.jsonl'
        if not history.exists():
            return []
        return [json.loads(line) for line in history.read_text(encoding='utf-8').splitlines()]

    def edit_call(self, call, **changes):
        write_jsonl(self.home / 'bench-runs.jsonl',
                    [{**row, **changes} if row['call'] == call else row for row in self.history_rows()])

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
        self.assertEqual(eval_spend.eval_command({'cwd_first': str(call['scratch'])}), 'bench run')

    def test_the_docs_set_takes_its_two_commit_messages_from_commits_md_base_first(self):
        runner = FakeRunner()
        self.run_set('docs', runner)
        call = runner.calls[0]
        self.assertEqual(call['subjects'], DOCS_SUBJECTS)
        self.assertEqual(call['last_body'], 'Also replace the name tally with count_frames; only the name changes.')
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
                     model='m-x high')
        command, timeout = commands[0]

        def option(name):
            return command[command.index(name) + 1]

        self.assertIn(option('--agent'), ('code', 'anomaly:code'))
        self.assertEqual(Path(option('--plugin-dir')), self.plugin)
        self.assertEqual(option('--model'), 'm-x')
        self.assertEqual(option('--effort'), 'high')
        self.assertEqual(float(option('--max-budget-usd')), 2.5)
        self.assertEqual(timeout, 90)
        enabled = json.loads(option('--settings'))['enabledPlugins']
        self.assertTrue(enabled and not any(enabled.values()), enabled)

    def run_runner(self, stdout='{}', timed_out=False, **changes):
        """One `ClaudeReplayRunner.run` on a fake `run_limited`: the command, the environment and the result."""
        calls = []

        def fake_limited(command, folder, timeout, env=None, text=None):
            calls.append((list(command), dict(env)))
            return subprocess.CompletedProcess(command, 0, stdout, ''), timed_out

        from anomaly_loop.hosts.claude.replay import ClaudeReplayRunner
        options = {'scratch': self.root, 'snapshot': self.plugin, 'home': self.home, 'prompt': 'go',
                   'max_budget_usd': '5', 'run_limited': fake_limited}
        options.update(changes)
        result = ClaudeReplayRunner().run(**options)
        command, env = calls[0]
        return command, env, result

    def test_the_runner_builds_the_old_replay_command_when_given_no_agent_and_no_plugin_off(self):
        outer = {'KEPT': '1', paths.ANOMALY_DATA_ENV: 'outer-data', paths.DATA_ENV: 'outer-plugin-data'}
        with mock.patch.dict(os.environ, outer, clear=True):
            command, env, _ = self.run_runner()
        self.assertEqual(command[1:], ['-p', '--output-format', 'json', '--plugin-dir', str(self.plugin),
                                       '--permission-mode', 'auto', '--max-budget-usd', '5'])
        self.assertEqual(env, {'KEPT': '1', paths.HOME_ENV: str(self.home), paths.ANOMALY_HOME_ENV: str(self.home),
                               paths.HOST_ENV: 'claude'})

    def test_the_runner_command_takes_no_plugin_folder_the_setting_sources_and_a_session_id(self):
        session = '11111111-2222-3333-4444-555555555555'
        head = ['-p', '--output-format', 'json']
        caps = ['--permission-mode', 'auto', '--max-budget-usd', '5']
        chosen = ['--setting-sources', 'project', '--session-id', session]
        for snapshot, plugin in ((None, []), (self.plugin, ['--plugin-dir', str(self.plugin)])):
            with self.subTest(snapshot=snapshot):
                command, _, _ = self.run_runner(snapshot=snapshot, setting_sources='project', session_id=session)
                self.assertEqual(command[1:], head + plugin + caps + chosen)

    def test_the_runner_puts_a_given_data_folder_in_the_environment(self):
        with mock.patch.dict(os.environ, {paths.ANOMALY_DATA_ENV: 'outer-data'}):
            _, env, _ = self.run_runner(data=self.data)
        self.assertEqual(env[paths.ANOMALY_DATA_ENV], str(self.data))

    def test_the_returned_session_id_is_the_answers_and_the_given_one_when_no_answer_was_printed(self):
        session = '11111111-2222-3333-4444-555555555555'
        answered = '66666666-7777-8888-9999-000000000000'
        for stdout, timed_out, expected in (('', True, session),
                                            (json.dumps({'session_id': answered}), False, answered)):
            with self.subTest(stdout=stdout):
                _, _, result = self.run_runner(stdout=stdout, timed_out=timed_out, session_id=session)
                self.assertEqual(result['session_id'], expected)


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
        self.assertEqual(self.prompt_of('security')[1], fixed['ticket'])
        docs = {'rules': 'rules-mode.md', 'spec': 'plan-spec.md', 'tickets': 'plan-tickets.md'}
        for mode, doc in docs.items():
            named = PLUGIN / 'skills' / 'review' / doc
            with self.subTest(mode=mode):
                self.assertTrue(named.is_file(), named)
                self.assertIn(str(named), self.prompt_of(modes[mode], plugin=PLUGIN)[0].split())

    def test_a_relative_plugin_folder_still_gives_an_absolute_mode_doc_path(self):
        relative = PLUGIN.name
        for name in ('feature-rules', 'plan-spec', 'plan-tickets'):
            with self.subTest(set=name), contextlib.chdir(PLUGIN.parent):
                lines = self.prompt_of(name, plugin=relative)[0].splitlines()
                doc = [line.removeprefix('Mode doc: ') for line in lines if line.startswith('Mode doc: ')]
                self.assertEqual(len(doc), 1, lines)
                self.assertTrue(Path(doc[0]).is_absolute(), doc[0])

    def test_the_mode_option_overrides_the_mode_the_folder_gives(self):
        self.assertEqual(self.prompt_of('code', mode='cumulative')[1],
                         bench_run().PROMPTS['cumulative'].format(scratch='<path>'))

    def test_a_ticket_or_cumulative_prompt_names_the_spec_files_of_the_scratch_repository_sorted_one_per_line(self):
        reviewed = files_of(BENCH / 'feature' / 'base') | files_of(BENCH / 'feature' / 'change')
        ticket_set = sorted(path for path in reviewed if re.fullmatch(r'specs/[^/]+/spec\.md|tickets/[^/]+\.md', path))
        cases = (('feature', ticket_set, 'ticket'),
                 ('feature-cumulative', ['specs/firings/spec.md', 'tickets/01-save-a-plan.md',
                                         'tickets/02-time-a-plan.md'], 'cumulative'))
        for name, expected, mode in cases:
            with self.subTest(set=name):
                if name == 'feature':   # sorted: the two specs come before the ticket
                    self.assertEqual([path.split('/')[0] for path in expected], ['specs', 'specs', 'tickets'], expected)
                lines = self.prompt_of(name)[0].splitlines()
                self.assertEqual(self.prompt_of(name)[1].removesuffix('\n' + '\n'.join(expected)),
                                 self.prompt_of('code', mode=mode)[1])
                named = [[position for position, line in enumerate(lines) if line.strip().endswith(path)]
                         for path in expected]
                self.assertTrue(all(len(position) == 1 for position in named), (named, lines))
                positions = [position[0] for position in named]
                self.assertEqual(positions, sorted(positions))
        with self.subTest(set='code'):
            prompt = self.prompt_of('code')[0]
            self.assertNotIn('spec.md', prompt)
            self.assertNotIn('tickets/', prompt)


class ScoreTest(RunCase):
    def test_the_raw_output_is_kept_in_the_data_folder_and_scored_by_bench_score_code(self):
        text = f'RAWMARK prose\n{FINDING} · cause: rule-broken\n'
        lines = self.run_set('code', FakeRunner(result_text=text))
        kept = [path for path in files_of(self.data) if 'RAWMARK' in (self.data / path).read_text(encoding='utf-8')]
        self.assertTrue(kept, files_of(self.data))
        self.assertEqual(list(lines)[:-1], self.score_lines(text))
        self.assertIn('causes: 1 of 1 match (100%)', lines)

    def test_the_answers_of_a_holdout_list_are_found_through_its_row_of_the_holdout_table(self):
        sets = self.plugin / 'tests' / 'bench'
        (sets / 'holdout').mkdir(parents=True)
        shutil.move(self.own_set(holdout=True), sets / 'holdout' / 'code')
        answers = {'D1': ['rule-broken'], 'D2': ['weak-test']}
        (sets / 'causes.json').write_text(json.dumps({'holdout-code': answers}), encoding='utf-8')
        source = sets / 'holdout' / 'code' / 'defects.json'
        with mock.patch.object(paths, 'DEFAULT_PLUGIN_ROOT', self.plugin):
            self.assertEqual(bench_run().load_answers(source, bench_score.load_fixture(source)), answers)
        self.assertEqual(bench_run().HOLDOUT_SETS.get('holdout-code'), ('holdout/code', 'code'))
        self.assertEqual(bench_run().HOLDOUT_SETS.get('holdout-security'), ('holdout/security', 'security'))

    def test_a_user_fixture_prints_no_causes_line_even_when_it_is_a_copy_of_a_plugin_set(self):
        own = self.root / 'own-fixture'
        shutil.copytree(BENCH / 'code', own)
        runner = FakeRunner(result_text=f'{FINDING} · cause: rule-broken')
        lines = self.run_set('code', runner, fixture_dir=str(own), agent='mine')
        self.assertIn('fixture code: 13 planted defects, 4 decoys', lines)
        self.assertEqual([line for line in lines if line.startswith('causes:')], [])


class RefusalTest(RunCase):
    def test_a_host_without_a_headless_runner_is_told_to_run_the_set_by_hand_and_nothing_runs(self):
        message = self.refused('code', None, host='codex')
        self.assertEqual(message, 'bench run: no headless runner for host codex; run the set by hand (docs/reference.md)')
        self.assertEqual(list(self.scratch_root.iterdir()), [])
        self.assertFalse(self.data.exists() and files_of(self.data))

    def test_an_unknown_set_is_refused_with_the_list_of_sets(self):
        runner = FakeRunner()
        message = self.refused('nope', runner, 'nope')
        listed = [*SETS, 'holdout-code (needs --holdout)', 'holdout-security (needs --holdout)']
        self.assertIn(f'the sets are: {", ".join(listed)}', message)
        self.assertEqual(list(self.scratch_root.iterdir()), [])

    def test_an_answer_list_that_does_not_fit_the_set_is_refused_before_any_run(self):
        sets = self.plugin / 'tests' / 'bench'
        shutil.copytree(BENCH / 'code', sets / 'code')
        (sets / 'causes.json').write_text('{"code": {"D1": ["no-such-cause"]}}', encoding='utf-8')
        with mock.patch.object(paths, 'DEFAULT_PLUGIN_ROOT', self.plugin):
            self.refused('code', FakeRunner(), 'causes.json', 'defect D1: unknown cause no-such-cause')

    def test_a_plugin_folder_without_the_agents_file_is_refused_with_the_path_named(self):
        (self.plugin / 'agents' / 'code.md').unlink()
        self.refused('code', FakeRunner(), str(self.plugin / 'agents' / 'code.md'))

    def test_an_agent_name_that_is_not_word_characters_and_dashes_is_refused_before_its_path_is_built(self):
        (self.plugin / 'x.md').write_text('# x\n', encoding='utf-8')
        for agent in ('../x', 'a/b', 'a b'):
            with self.subTest(agent=agent):
                self.refused('code', FakeRunner(), f'bench run: bad agent name {agent}', agent=agent)
        self.assertEqual(list(self.scratch_root.iterdir()), [])

    def test_a_set_folder_holding_a_symlink_is_refused_naming_it_before_any_run(self):
        fixture_dir = self.root / 'mine-fixture'
        shutil.copytree(BENCH / 'code', fixture_dir)
        try:
            (fixture_dir / 'base' / 'link.py').symlink_to(fixture_dir / 'defects.json')
        except OSError:
            self.skipTest('this machine cannot make a symlink')
        message = self.refused('mine-fixture', FakeRunner(), fixture_dir=str(fixture_dir), agent='mine')
        self.assertEqual(message, 'bench run: mine-fixture holds a symlink: base/link.py')
        self.assertEqual(list(self.scratch_root.iterdir()), [])
        linked = self.root / 'linked-fixture'
        shutil.copytree(BENCH / 'code', linked)
        (self.root / 'elsewhere.json').write_text((linked / 'defects.json').read_text(encoding='utf-8'), encoding='utf-8')
        (linked / 'defects.json').unlink()
        (linked / 'defects.json').symlink_to(self.root / 'elsewhere.json')
        message = self.refused('linked-fixture', FakeRunner(), fixture_dir=str(linked), agent='mine')
        self.assertEqual(message, 'bench run: linked-fixture holds a symlink: defects.json')

    def test_a_model_with_more_than_two_words_is_refused_whether_it_comes_from_the_option_or_the_role(self):
        self.refused('code', FakeRunner(), 'bench run: model opus high x has more than two words', model='opus high x')
        self.refused('code', FakeRunner(), 'bench run: model a b c has more than two words',
                     models={**MODELS, 'review_code': 'a b c'})

    def test_a_run_without_max_usd_and_max_minutes_is_refused_with_both_flags_named(self):
        message = self.refused('code', FakeRunner(), max_usd=None, max_minutes=None)
        self.assertEqual(message, 'bench run: a run of code needs --max-usd and --max-minutes')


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

        (root / 'projects').mkdir()
        environ = {paths.HOST_ENV: 'claude', paths.PROJECTS_ENV: str(root / 'projects'),
                   paths.ANOMALY_HOME_ENV: str(root / 'home'), paths.ANOMALY_DATA_ENV: str(root / 'data')}
        with mock.patch('subprocess.Popen', popen), mock.patch.object(tempfile, 'tempdir', str(root)):
            code, out, err = run_cli('bench', 'run', 'code', '--runs', '1', '--max-usd', '1', '--max-minutes', '1',
                                     environ=environ)
        self.assertEqual(code, 0, err)
        self.assertIn('fixture code: 13 planted defects, 4 decoys', out)
        self.assertIn('found: 1 of 13', out)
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
        self.assertEqual(runner.calls[0]['effort'], 'high')

    def test_a_model_argument_with_an_effort_word_gives_only_the_model_word_to_the_runner(self):
        runner = FakeRunner()
        self.run_set('code', runner, model='m-x high')
        self.assertEqual(runner.calls[0]['model'], 'm-x')
        self.assertEqual(runner.calls[0]['effort'], 'high')

    def test_a_model_with_no_effort_word_gives_the_runner_no_effort(self):
        runner = FakeRunner()
        self.run_set('code', runner, model='m-x')
        self.assertIsNone(runner.calls[0].get('effort'))


class HistoryRowTest(RunCase):
    """Each run appends one row to `bench-runs.jsonl` in the anomaly home (ticket 03)."""
    KEYS = {'date', 'host', 'set', 'agent', 'model', 'effort', 'plugin', 'sha', 'dirty', 'fixture_sha', 'run', 'runs',
            'found', 'missed', 'false_high', 'found_ids', 'recall', 'precision', 'lost', 'usd', 'minutes', 'capped',
            'mode', 'prompt_sha', 'agent_sha', 'call', 'crashed', 'model_ids'}
    HEX = re.compile(r'[0-9a-f]{64}')

    def rows(self):
        history = self.home / 'bench-runs.jsonl'
        if not history.exists():
            return []
        return [json.loads(line) for line in history.read_text(encoding='utf-8').splitlines()]

    def test_a_run_appends_one_row_with_every_key_and_the_values_the_run_gives(self):
        from anomaly_loop import upgrade
        self.run_set('code', FakeRunner())
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(set(row), self.KEYS)
        fixture = bench_score.load_fixture(str(BENCH / 'code' / 'defects.json'))
        scored = bench_score.score_run(fixture, bench_score.parse_findings(FINDING, 'run'))
        self.assertEqual((row['set'], row['host'], row['agent'], row['model'], row['mode']),
                         ('code', 'claude', 'code', 'm-code', 'ticket'))
        self.assertEqual((row['run'], row['runs'], row['capped']), (1, 1, False))
        self.assertEqual(row['plugin'], upgrade.VERSION)
        self.assertEqual((row['found'], row['missed'], row['false_high']),
                         (len(scored.found), len(scored.missed), len(scored.false_high)))
        self.assertEqual(row['found_ids'], list(scored.found))
        self.assertIsNotNone(row['recall'])
        self.assertIsNotNone(row['precision'])
        self.assertAlmostEqual(row['minutes'], 1.5)
        self.assertEqual(row['date'], '2026-12-09T10:00:00+00:00')
        self.assertIsNone(row['effort'])
        self.assertIsNone(row['lost'])
        self.assertIsNone(row['usd'])
        self.assertIsNone(row['model_ids'])
        for key in ('fixture_sha', 'prompt_sha', 'agent_sha'):
            self.assertRegex(row[key], self.HEX)
        self.assertEqual(row['prompt_sha'], hashlib.sha256(bench_run().PROMPTS['ticket'].encode('utf-8')).hexdigest())
        self.assertEqual(row['agent_sha'],
                         hashlib.sha256((self.plugin / 'agents' / 'code.md').read_bytes()).hexdigest())
        self.run_set('code', FakeRunner(), models={**MODELS, 'review_code': 'm-code high'})
        self.assertEqual(self.rows()[1]['effort'], 'high')

    def test_the_row_plugin_is_null_when_the_folder_of_the_running_plugin_has_no_manifest(self):
        # the manifest of the --plugin folder is there, and its version must not reach the row
        (self.plugin / '.claude-plugin').mkdir()
        (self.plugin / '.claude-plugin' / 'plugin.json').write_text('{"version": "9.9.9"}', encoding='utf-8')
        with mock.patch.object(paths, 'DEFAULT_PLUGIN_ROOT', self.root / 'no-manifest'):
            self.run_set('code', FakeRunner(), bench_dir=BENCH)
        self.assertIsNone(self.rows()[0]['plugin'])

    def test_the_row_set_key_is_the_label_of_a_users_fixture(self):
        fixture_dir = self.root / 'mine-fixture'
        shutil.copytree(BENCH / 'code', fixture_dir)
        defects = json.loads((fixture_dir / 'defects.json').read_text(encoding='utf-8'))
        defects['fixture'] = 'my own set'
        (fixture_dir / 'defects.json').write_text(json.dumps(defects), encoding='utf-8')
        self.run_set(str(fixture_dir), FakeRunner(), agent='mine', fixture_dir=str(fixture_dir))
        self.assertEqual(self.rows()[0]['set'], 'my own set')

    def test_fixture_sha_follows_the_files_of_the_set_folder_not_their_place(self):
        def fixture_sha(place, change=None):
            folder = self.root / place
            shutil.copytree(BENCH / 'code', folder / 'code')
            if change:
                target = next((folder / 'code' / 'change').rglob('*.py'))
                target.write_bytes(target.read_bytes() + change)
            self.run_set('code', FakeRunner(), bench_dir=folder)
            return self.rows()[-1]['fixture_sha']

        first, same, other = fixture_sha('one'), fixture_sha('two'), fixture_sha('three', b'\n# changed\n')
        self.assertEqual(first, same)
        self.assertNotEqual(first, other)

    def test_fixture_sha_of_a_set_ignores_the_files_of_a_set_folder_nested_in_it(self):
        folder = self.root / 'bench'
        shutil.copytree(BENCH / 'feature', folder / 'feature')
        self.run_set('feature', FakeRunner(), bench_dir=folder)
        nested = folder / 'feature' / 'rules' / 'brief.md'
        nested.write_bytes(nested.read_bytes() + b'\nchanged\n')
        self.run_set('feature', FakeRunner(), bench_dir=folder)
        self.assertEqual(self.rows()[0]['fixture_sha'], self.rows()[1]['fixture_sha'])

    def test_fixture_sha_counts_a_defects_json_file_inside_the_code_of_the_set(self):
        folder = self.root / 'bench'
        shutil.copytree(BENCH / 'code', folder / 'code')
        inside = folder / 'code' / 'base' / 'defects.json'
        inside.write_bytes(b'[]')
        self.run_set('code', FakeRunner(), bench_dir=folder)
        inside.write_bytes(b'[ ]')
        self.run_set('code', FakeRunner(), bench_dir=folder)
        self.assertNotEqual(self.rows()[0]['fixture_sha'], self.rows()[1]['fixture_sha'])

    def test_fixture_sha_is_the_same_with_windows_and_with_linux_path_order(self):
        folder = self.root / 'set'
        names = ('a/rules.md', 'a-b/rules.md', 'docs/rules.md', 'README.md')   # part by part, letter case ignored
        for name in names:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(name.encode('utf-8'))
        expected = sha_in_order(folder, names)
        self.assertEqual([bench_run().folder_sha(kind(folder)) for kind in (WindowsOrder, LinuxOrder)],
                         [expected, expected])

    def test_fixture_sha_reads_two_names_that_differ_only_in_case_in_one_order(self):
        folder = self.root / 'set'
        folder.mkdir()
        names = ('B.md', 'b.md')
        for name in names:
            (folder / name).write_bytes(name.encode('utf-8'))
        if len(list(folder.iterdir())) < len(names):
            self.skipTest('the file system cannot hold two names that differ only in case')
        expected = sha_in_order(folder, names)
        for reverse in (False, True):
            class Listed(WindowsOrder):
                def rglob(self, pattern):
                    return sorted(super().rglob(pattern), key=str, reverse=reverse)

            with self.subTest(reverse=reverse):
                self.assertEqual(bench_run().folder_sha(Listed(folder)), expected)

    def test_usd_is_the_list_price_dollars_of_the_run_session_transcript(self):
        projects = self.root / 'projects'
        write_jsonl(projects / 'project' / 's.jsonl',
                    [assistant(ts(1), 's-1', model='claude-opus-5-5', inp=1000, out=1000)])
        self.run_set('code', FakeRunner(), environ={paths.PROJECTS_ENV: str(projects)})
        expected = bench_exec.session_dollars('s', projects, TICKET_KEY)
        self.assertIsNotNone(expected)
        self.assertEqual(self.rows()[0]['usd'], expected)

    def test_model_ids_are_the_sorted_exact_models_of_the_run_transcript_and_its_subagent_files(self):
        project = self.root / 'projects' / 'project'
        write_jsonl(project / 's.jsonl', [assistant(ts(1), 's-1', model='claude-opus-5-5'),
                                          assistant(ts(2), 's-2', model='claude-opus-5-5')])
        write_jsonl(project / 's' / 'subagents' / 'agent-a1.jsonl',
                    [assistant(ts(3), 's-3', model='claude-mystery-1-20261001')])
        self.run_set('code', FakeRunner())
        row = self.rows()[0]
        self.assertEqual(row.get('model_ids'), ['claude-mystery-1-20261001', 'claude-opus-5-5'])
        self.assertEqual(row['model'], 'm-code')

    def test_model_ids_of_a_run_transcript_with_no_model_call_are_an_empty_list(self):
        write_jsonl(self.root / 'projects' / 'project' / 's.jsonl', [user(ts(1), 'go')])
        self.run_set('code', FakeRunner())
        self.assertEqual(self.rows()[0]['model_ids'], [])

    def test_sha_is_null_outside_git_and_dirty_follows_uncommitted_files_in_a_git_plugin_folder(self):
        self.run_set('code', FakeRunner())
        self.assertIsNone(self.rows()[0]['sha'])
        git(self.plugin, 'init', '-q')
        bench_exec.scratch_commit(self.plugin, 'chore: plugin')
        head = git(self.plugin, 'rev-parse', 'HEAD').strip()
        self.run_set('code', FakeRunner())
        self.assertEqual((self.rows()[1]['sha'], self.rows()[1]['dirty']), (head, False))
        (self.plugin / 'uncommitted.txt').write_text('x', encoding='utf-8')
        self.run_set('code', FakeRunner())
        self.assertEqual((self.rows()[2]['sha'], self.rows()[2]['dirty']), (head, True))

    def test_runs_3_writes_3_rows_that_share_call_and_number_their_run_1_to_3(self):
        self.run_set('code', FakeRunner(), runs=3)
        rows = self.rows()
        self.assertEqual([row['run'] for row in rows], [1, 2, 3])
        self.assertEqual({row['runs'] for row in rows}, {3})
        self.assertEqual(len({row['call'] for row in rows}), 1)
        self.assertTrue(rows[0]['call'])

    def test_a_capped_run_writes_its_row_with_null_scores_and_its_answer_is_not_parsed(self):
        self.run_set('code', FakeRunner(capped=True, result_text=''))
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]['capped'])
        for key in ('found', 'missed', 'false_high', 'found_ids', 'recall', 'precision'):
            self.assertIsNone(rows[0][key], key)

    def test_every_row_of_a_holdout_run_is_marked_holdout_and_a_row_of_a_dev_run_keeps_its_keys(self):
        def run(second=None, call=None, **extra):
            fixture_dir = self.own_set(**extra)
            self.run_set(fixture_dir, StepRunner({}, second or {}), agent='mine', fixture_dir=fixture_dir, runs=2,
                         call=call)

        run(holdout=True, call='2026-12-01T10:00:00+00:00')
        run(holdout=True, call='2026-12-02T10:00:00+00:00')
        run({'capped': True}, holdout=True)
        with self.assertRaises(RuntimeError):
            run({'error': RuntimeError('boom')}, holdout=True)
        marked = self.rows()
        self.assertEqual(len(marked), 7)
        for row in marked:
            self.assertEqual(set(row), self.KEYS | {'holdout'})
            self.assertIs(row['holdout'], True)
            self.assertIsNone(row['lost'])
        run(holdout=False)
        self.assertEqual([set(row) for row in self.rows()[7:]], [self.KEYS, self.KEYS])


class HoldoutOutputTest(RunCase):
    """What `bench run` prints for a set whose defects.json says it is a holdout set."""
    ANSWER = '\n'.join(f'- [High] {place} — a problem — fix: a fix — observed'
                       for place in ('a.py:1', 'decoy.py:1', 'other.py:9'))

    def test_bench_run_on_a_holdout_fixture_prints_totals_only(self):
        code, lines = self.command(FakeRunner(self.ANSWER), agent='mine', fixture=self.own_set(holdout=True))
        self.assertEqual(code, 0)
        self.assertEqual(lines[:-2], [
            'fixture own set: 2 planted defects, 1 decoy',
            'run 1: found 1, found at min severity 1, missed 1, false High 2, recall 50%, '
            'precision 33% (1 of 3 findings)',
            'median of 1 run', 'found: 1 of 2', 'found at min severity: 1 of 2', 'missed: 1 of 2',
            'false High: 2 (range n/a)', 'recall: 50% (range n/a)', 'precision: 33% (range n/a)',
            'pass@1: 1 of 2 (50%)', 'pass^1: 1 of 2 (50%)'])

    def test_a_holdout_run_prints_the_no_before_line_and_no_vs_last_line_with_or_without_an_earlier_call(self):
        fixture_dir = self.own_set(holdout=True)
        for call in ('2026-12-01T10:00:00+00:00', '2026-12-05T10:00:00+00:00'):
            with self.subTest(call=call):
                lines = list(self.run_set(fixture_dir, FakeRunner(self.ANSWER), agent='mine',
                                          fixture_dir=fixture_dir, call=call))
                self.assertEqual(lines[-2], 'vs before: none (no --before given)')
                self.assertTrue(lines[-1].startswith('holdout looks: '), lines)
                self.assertEqual([line for line in lines if line.startswith('vs last')], [])

    ONE = {'result_text': '- [High] a.py:1 — a problem — fix: a fix — observed'}
    BOTH = {'result_text': ONE['result_text'] + '\n- [High] b.py:1 — a problem — fix: a fix — observed'}
    NONE = {'result_text': 'no findings'}

    def test_the_last_line_counts_the_calls_with_a_scored_row_on_this_set_and_fixture_since_the_first(self):
        fixture_dir = self.own_set(holdout=True)
        capped, crash = {'capped': True}, {'error': RuntimeError('boom')}
        self.holdout_call(fixture_dir, '2026-11-20T10:00:00+00:00', capped)
        first = self.holdout_call(fixture_dir, '2026-12-01T10:00:00+00:00', {}, {})
        self.assertEqual(first[-1], 'holdout looks: 1 since 2026-12-01')
        self.holdout_call(fixture_dir, '2026-12-02T10:00:00+00:00', {}, capped)
        with self.assertRaises(RuntimeError):
            self.holdout_call(fixture_dir, '2026-12-03T10:00:00+00:00', {}, crash)
        rows = self.history_rows()
        other = {**rows[1], 'set': 'another set', 'call': '2026-11-10T10:00:00+00:00'}
        write_jsonl(self.home / 'bench-runs.jsonl', [other, *rows])
        lines = self.holdout_call(fixture_dir, '2026-12-05T10:00:00+00:00')
        self.assertEqual(lines[-1], 'holdout looks: 4 since 2026-12-01')

        (Path(fixture_dir) / 'change' / 'new.py').write_text('y = 1\n', encoding='utf-8')
        changed = self.holdout_call(fixture_dir, '2026-12-08T10:00:00+00:00')
        self.assertEqual(changed[-1], 'holdout looks: 1 since 2026-12-08')

        dev = list(self.run_set('code', FakeRunner()))
        answer = self.root / 'answer.txt'
        answer.write_text(FINDING, encoding='utf-8')
        code, out, err = run_cli('bench', 'score', str(Path(fixture_dir) / 'defects.json'), str(answer))
        self.assertEqual(code, 0, err)
        self.assertEqual([line for line in [*dev, *out.splitlines()] if line.startswith('holdout looks')], [])

    def test_the_looks_line_skips_a_row_with_no_call_time_and_dates_the_first_call_by_time_not_by_string(self):
        earlier, later = '2026-10-25T00:30:00+02:00', '2026-10-24T23:45:00+00:00'
        row = {'holdout': True, 'set': 'own set', 'fixture_sha': 'sha', 'found_ids': []}
        no_call, naive = dict(row), {**row, 'call': '2026-10-01T10:00:00'}
        history = [no_call, naive, {**row, 'call': later}, {**row, 'call': earlier}]
        line = bench_history().looks_line(history, {'set': 'own set', 'fixture_sha': 'sha'})
        self.assertEqual(line, 'holdout looks: 2 since 2026-10-25')

    def test_before_compares_with_the_latest_clean_call_of_the_old_agent_file(self):
        fixture_dir, old = self.own_set(holdout=True), self.old_plugin()
        self.holdout_call(fixture_dir, '2026-12-01T10:00:00+00:00', self.BOTH, plugin=old)
        self.holdout_call(fixture_dir, '2026-12-03T10:00:00+00:00', self.ONE, plugin=old)
        self.holdout_call(fixture_dir, '2026-12-05T10:00:00+00:00', self.BOTH, {'capped': True}, plugin=old)
        with self.assertRaises(RuntimeError):
            self.holdout_call(fixture_dir, '2026-12-07T10:00:00+00:00', self.BOTH, {'error': RuntimeError('boom')},
                              plugin=old)
        self.holdout_call(fixture_dir, '2026-12-09T10:00:00+00:00', self.NONE)
        for day, key in enumerate(('set', 'agent', 'mode', 'fixture_sha', 'prompt_sha'), 10):
            call = f'2026-12-{day}T10:00:00+00:00'
            self.holdout_call(fixture_dir, call, self.NONE, plugin=old)
            self.edit_call(call, **{key: 'other'})
        code, lines = self.command(StepRunner(self.BOTH), agent='mine', fixture=fixture_dir, before=str(old))
        self.assertEqual(code, 0)
        self.assertEqual(lines[-2], 'vs before 2026-12-03 no-git: lost 0, gained 1')

    def test_the_before_line_counts_lost_and_gained_and_names_the_sha_and_an_old_model_that_differs(self):
        fixture_dir, old = self.own_set(holdout=True), self.old_plugin()
        sha = {'sha': '1a2b3c4d5e6f7a8b'}
        head = 'vs before 2026-12-01 1a2b3c4d: '
        cases = [(self.BOTH, self.BOTH, sha, head + 'lost 0, gained 0'),
                 (self.BOTH, self.ONE, sha, head + 'lost 1, gained 0 (within noise)'),
                 (self.BOTH, self.NONE, sha, head + 'lost 2, gained 0 — regression'),
                 (self.NONE, self.BOTH, sha, head + 'lost 0, gained 2'),
                 (self.ONE, self.ONE, {'model': 'sonnet'},
                  'vs before 2026-12-01 no-git (sonnet): lost 0, gained 0')]
        for base, new, changes, expected in cases:
            with self.subTest(expected=expected):
                (self.home / 'bench-runs.jsonl').unlink(missing_ok=True)
                self.holdout_call(fixture_dir, '2026-12-01T10:00:00+00:00', base, plugin=old)
                self.edit_call('2026-12-01T10:00:00+00:00', **changes)
                code, lines = self.command(StepRunner(new), agent='mine', fixture=fixture_dir, before=str(old))
                self.assertEqual(code, 0)
                self.assertEqual(lines[-2:], [expected, 'holdout looks: 2 since 2026-12-01'])

    def test_the_before_line_names_the_exact_model_ids_of_the_base_only_when_the_two_sets_of_ids_differ(self):
        fixture_dir, old = self.own_set(holdout=True), self.old_plugin()
        opus, newer = 'claude-opus-5-5', 'claude-opus-5-6'
        cases = [   # (what the base rows hold, the ids of this call, the brackets)
            ({'model_ids': [newer]}, (opus,), f' ({newer})'),
            ({'model_ids': [opus, newer]}, (opus,), f' ({opus}, {newer})'),
            ({'model_ids': [opus], 'model': 'sonnet'}, (opus,), ''),
            ({'model_ids': None, 'model': 'sonnet'}, (opus,), ' (sonnet)'),
            ({'model_ids': [opus], 'model': 'sonnet'}, (), ' (sonnet)'),
            ({'model_ids': [newer]}, (), ''),
        ]
        for changes, models, brackets in cases:
            with self.subTest(base=changes, models=models):
                (self.home / 'bench-runs.jsonl').unlink(missing_ok=True)
                self.transcript()
                self.holdout_call(fixture_dir, '2026-12-01T10:00:00+00:00', self.ONE, plugin=old)
                self.edit_call('2026-12-01T10:00:00+00:00', **changes)
                self.transcript(*models)
                lines = self.holdout_call(fixture_dir, '2026-12-05T10:00:00+00:00', self.ONE, before=str(old))
                self.assertEqual(lines[-2], f'vs before 2026-12-01 no-git{brackets}: lost 0, gained 0')

    def test_before_with_no_clean_call_of_the_old_agent_file_is_refused_before_any_run(self):
        fixture_dir, old = self.own_set(holdout=True), self.old_plugin()

        def refused():
            rows, runner = self.history_rows(), FakeRunner()
            with self.assertRaises(RecordError) as caught:
                self.command(runner, agent='mine', fixture=fixture_dir, before=str(old))
            message = str(caught.exception)
            self.assertIn(f'--plugin {old}', message)
            self.assertIn('--fixture', message)
            self.assertNotIn('--holdout', message)
            self.assertEqual(runner.calls, [])
            self.assertEqual(self.history_rows(), rows)

        with self.subTest(history='empty'):
            refused()
        self.holdout_call(fixture_dir, '2026-12-01T10:00:00+00:00')
        self.holdout_call(fixture_dir, '2026-12-03T10:00:00+00:00', {}, {'capped': True}, plugin=old)
        with self.subTest(history='only another agent file and a capped call'):
            refused()

    def test_with_before_a_capped_or_refused_run_keeps_its_lines_and_exits_1(self):
        fixture_dir, old = self.own_set(holdout=True), self.old_plugin()
        self.holdout_call(fixture_dir, '2026-12-01T10:00:00+00:00', self.ONE, plugin=old)
        failed = {'exit_code': 1, 'result_text': 'failed'}

        def call(*steps):
            seen = files_of(self.data)
            code, lines = self.command(StepRunner(*steps), agent='mine', fixture=fixture_dir, before=str(old),
                                       runs=len(steps))
            raws = [self.data / path for path in files_of(self.data) - seen]
            refused = [f'bench run: own set run {number} refused: claude exit code 1; raw answer {raw}'
                       for number, step in enumerate(steps, 1) if step is failed
                       for raw in raws if raw.read_text(encoding='utf-8') == 'failed']
            return code, lines, refused

        with self.subTest('capped, with one run refused'):
            code, lines, refused = call(failed, {'capped': True}, self.ONE)
            self.assertEqual(len(refused), 1)
            self.assertEqual((code, lines), (1, [*refused, 'own set: capped at $1 / 1 min — no score, no compare']))
        with self.subTest('all runs refused'):
            code, lines, refused = call(failed)
            self.assertEqual(len(refused), 1)
            self.assertEqual((code, lines), (1, refused))
        with self.subTest('some runs refused'):
            (self.home / 'bench-runs.jsonl').unlink()
            self.holdout_call(fixture_dir, '2026-12-01T10:00:00+00:00', self.ONE, plugin=old)
            code, lines, refused = call(failed, self.ONE)
            fixture = bench_score.load_fixture(str(Path(fixture_dir) / 'defects.json'))
            scored = bench_score.score_run(fixture, bench_score.parse_findings(self.ONE['result_text'], 'run'))
            self.assertEqual(len(refused), 1)
            self.assertEqual((code, lines), (1, [*refused, *bench_score.render(fixture, [scored], None),
                                                 'vs before 2026-12-01 no-git: lost 0, gained 0',
                                                 'holdout looks: 2 since 2026-12-01']))


class CapTest(RunCase):
    """Default caps from the history and the capped line (ticket 04). The capped row with null scores, the deleted
    scratch copy and the rows of a `runs=3` call are covered by HistoryRowTest and ScratchCleanupTest above."""

    def seed(self, **changes):
        row = {'set': 'code', 'agent': 'code', 'model': 'm-code', 'host': 'codex', 'mode': 'rules', 'capped': False,
               'usd': 0.75, 'minutes': 5.0}
        row.update(changes)
        return row

    def write_history(self, *rows):
        write_jsonl(self.home / 'bench-runs.jsonl', rows)

    def caps_of(self, runner):
        call = runner.calls[0]
        return call['max_budget_usd'], call['timeout']

    def test_the_default_caps_are_the_factor_times_the_first_matching_uncapped_row_in_file_order(self):
        self.write_history(self.seed(set='security', usd=9.0, minutes=90.0), self.seed(agent='feature', usd=9.0, minutes=90.0),
                           self.seed(model='other', usd=9.0, minutes=90.0), self.seed(capped=True, usd=9.0, minutes=90.0),
                           self.seed(usd=None, minutes=90.0), self.seed(), self.seed(usd=0.1, minutes=1.0))
        runner = FakeRunner()
        self.run_set('code', runner, max_usd=None, max_minutes=None)
        self.assertEqual(self.caps_of(runner),
                         (str(bench_exec.REPLAY_CAP_FACTOR * 0.75), bench_exec.REPLAY_CAP_FACTOR * 5.0 * 60))

    def test_a_row_with_null_minutes_is_skipped_for_the_default_caps(self):
        self.write_history(self.seed(usd=9.0, minutes=None), self.seed())
        runner = FakeRunner()
        self.run_set('code', runner, max_usd=None, max_minutes=None)
        self.assertEqual(self.caps_of(runner),
                         (str(bench_exec.REPLAY_CAP_FACTOR * 0.75), bench_exec.REPLAY_CAP_FACTOR * 5.0 * 60))

    def test_max_usd_overrides_only_the_dollar_cap_and_max_minutes_only_the_minutes(self):
        self.write_history(self.seed())
        runner = FakeRunner()
        self.run_set('code', runner, max_usd=3, max_minutes=None)
        self.assertEqual(self.caps_of(runner), ('3', bench_exec.REPLAY_CAP_FACTOR * 5.0 * 60))
        runner = FakeRunner()
        self.run_set('code', runner, max_usd=None, max_minutes=20)
        self.assertEqual(self.caps_of(runner), (str(bench_exec.REPLAY_CAP_FACTOR * 0.75), 20 * 60))

    def test_a_missing_flag_with_no_matching_uncapped_priced_row_is_still_refused(self):
        self.write_history(self.seed(model='other'), self.seed(capped=True), self.seed(usd=None))
        text = 'bench run: a run of code needs --max-usd and --max-minutes'
        self.assertEqual(self.refused('code', FakeRunner(), max_usd=None, max_minutes=None), text)
        self.assertEqual(self.refused('code', FakeRunner(), max_usd=None, max_minutes=20), text)

    def test_a_capped_run_gives_the_capped_line_with_the_caps_in_g_format_and_no_score_lines(self):
        self.write_history(self.seed(usd=0.8312, minutes=6.34))
        timeouts = []

        def fake_limited(command, folder, timeout, env=None, text=None):
            timeouts.append(timeout)
            return subprocess.CompletedProcess(command, -9, '', ''), True

        from anomaly_loop.hosts.claude.replay import ClaudeReplayRunner
        lines = self.run_set('code', ClaudeReplayRunner(), run_limited=fake_limited, max_usd=None, max_minutes=None)
        self.assertEqual(list(lines), ['code: capped at $1.6624 / 12.68 min — no score, no compare'])
        self.assertAlmostEqual(timeouts[0], bench_exec.REPLAY_CAP_FACTOR * 6.34 * 60)
        row = json.loads((self.home / 'bench-runs.jsonl').read_text(encoding='utf-8').splitlines()[-1])
        self.assertTrue(row['capped'])
        for key in ('found', 'missed', 'false_high', 'found_ids', 'recall', 'precision'):
            self.assertIsNone(row[key], key)
        lines = self.run_set('code', FakeRunner(capped=True), max_usd=3, max_minutes=20)
        self.assertEqual(list(lines), ['code: capped at $3 / 20 min — no score, no compare'])

    def test_one_capped_run_in_three_gives_one_capped_line_and_no_score_lines_and_all_three_rows(self):
        class CappedSecond(FakeRunner):
            def run(self, **kwargs):
                self.capped = len(self.calls) == 1
                return super().run(**kwargs)

        lines = self.run_set('code', CappedSecond(), runs=3, max_usd=3, max_minutes=20)
        self.assertEqual(list(lines), ['code: capped at $3 / 20 min — no score, no compare'])
        rows = [json.loads(line) for line in (self.home / 'bench-runs.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual([(row['run'], row['capped']) for row in rows], [(1, False), (2, True), (3, False)])


class CompareTest(RunCase):
    """The `vs last` line and the `lost` row key (ticket 05). History rows are written into the temp home from a
    template row of a real run, so their `fixture_sha` and `prompt_sha` match the run under test."""
    NOW = '2027-01-01T00:00:00+00:00'
    OLD, NEWER = '2026-12-01T10:00:00+00:00', '2026-12-05T10:00:00+00:00'

    def setUp(self):
        super().setUp()
        self.run_set('code', FakeRunner())
        self.history = self.home / 'bench-runs.jsonl'
        self.row = json.loads(self.history.read_text(encoding='utf-8').splitlines()[0])
        self.row['sha'] = '1a2b3c4d5e6f7a8b'
        self.history.unlink()

    def call_rows(self, call, *ids_per_run, **changes):
        return [{**self.row, 'call': call, 'date': call, 'run': number, 'runs': len(ids_per_run), 'found_ids': ids,
                 'capped': False, **changes} for number, ids in enumerate(ids_per_run, 1)]

    def capped_row(self, call, number, runs):
        return {**self.row, 'call': call, 'date': call, 'run': number, 'runs': runs, 'capped': True, 'found_ids': None}

    def rows(self):
        return [json.loads(line) for line in self.history.read_text(encoding='utf-8').splitlines()]

    def compare(self, *seeded, runner=None, **changes):
        write_jsonl(self.history, [row for rows in seeded for row in rows])
        lines = list(self.run_set('code', runner or FakeRunner(), call=self.NOW, **changes))
        vs = [line for line in lines if line.startswith('vs last')]
        self.assertEqual(len(vs), 1, lines)
        self.assertEqual(lines[-1], vs[0])
        return vs[0]

    def test_a_set_with_no_earlier_call_prints_the_first_row_line(self):
        self.assertEqual(self.compare(), 'vs last: none (first row for code, code)')

    def test_the_line_names_lost_and_gained_ids_in_defects_json_order_and_the_first_8_characters_of_the_sha(self):
        cases = [(['D1'], 'vs last 2026-12-01 1a2b3c4d: lost none, gained none'),
                 (['D1', 'D3'], 'vs last 2026-12-01 1a2b3c4d: lost D3, gained none (within noise)'),
                 (['D3', 'D1', 'D5'], 'vs last 2026-12-01 1a2b3c4d: lost D3 D5, gained none — regression'),
                 (['D5', 'D3'], 'vs last 2026-12-01 1a2b3c4d: lost D3 D5, gained D1 — regression')]
        for ids, expected in cases:
            with self.subTest(ids=ids):
                self.assertEqual(self.compare(self.call_rows(self.OLD, ids)), expected)

    def test_a_base_row_with_no_sha_prints_no_git_and_a_gain_with_nothing_lost(self):
        base = self.call_rows(self.OLD, [], sha=None)
        self.assertEqual(self.compare(base), 'vs last 2026-12-01 no-git: lost none, gained D1')

    def test_a_base_of_another_model_is_compared_and_names_its_model(self):
        base = self.call_rows(self.OLD, ['D1', 'D3'], model='sonnet')
        self.assertEqual(self.compare(base), 'vs last 2026-12-01 1a2b3c4d (sonnet): lost D3, gained none (within noise)')

    def test_the_line_names_the_exact_model_ids_of_the_base_only_when_the_two_sets_of_ids_differ(self):
        opus, newer = 'claude-opus-5-5', 'claude-opus-5-6'
        cases = [   # (the ids of each base run, the base model word, the ids of this call, the brackets)
            (([newer],), 'm-code', (opus,), f' ({newer})'),
            (([newer], [opus]), 'm-code', (opus,), f' ({opus}, {newer})'),
            (([opus],), 'm-code', (opus, newer), f' ({opus})'),
            (([opus],), 'sonnet', (opus,), ''),
            ((None,), 'sonnet', (opus,), ' (sonnet)'),
            (([],), 'm-code', (opus,), ''),
            (([opus],), 'sonnet', (), ' (sonnet)'),
            (([newer],), 'm-code', (), ''),
        ]
        for base_ids, word, models, brackets in cases:
            with self.subTest(base_ids=base_ids, word=word, models=models):
                rows = self.call_rows(self.OLD, *[['D1'] for _ in base_ids], model=word)
                self.transcript(*models)
                seeded = [{**row, 'model_ids': ids} for row, ids in zip(rows, base_ids)]
                self.assertEqual(self.compare(seeded), f'vs last 2026-12-01 1a2b3c4d{brackets}: lost none, gained none')

    def test_the_base_is_the_matching_call_with_the_greatest_call_key(self):
        older, newer = self.call_rows(self.OLD, ['D1', 'D3', 'D5']), self.call_rows(self.NEWER, ['D1', 'D3'])
        self.assertEqual(self.compare(newer, older),
                         'vs last 2026-12-05 1a2b3c4d: lost D3, gained none (within noise)')

    def test_a_call_with_a_capped_run_is_never_the_base(self):
        older = self.call_rows(self.OLD, ['D1', 'D3'])
        newer = [*self.call_rows(self.NEWER, ['D1', 'D3', 'D5'])[:1], self.capped_row(self.NEWER, 2, 2)]
        newer[0]['runs'] = 2
        self.assertEqual(self.compare(older, newer),
                         'vs last 2026-12-01 1a2b3c4d: lost D3, gained none (within noise)')

    def test_a_row_that_differs_in_set_agent_or_mode_is_not_a_base(self):
        others = [self.call_rows(self.NEWER, ['D1', 'D3'], **{key: 'other'}) for key in ('set', 'agent', 'mode')]
        self.assertEqual(self.compare(*others), 'vs last: none (first row for code, code)')

    def test_a_changed_fixture_or_prompt_prints_the_date_of_the_latest_uncapped_call_of_the_set(self):
        cases = [({'fixture_sha': 'other'}, 'fixture'), ({'prompt_sha': 'other'}, 'prompt'),
                 ({'fixture_sha': 'other', 'prompt_sha': 'other'}, 'fixture')]
        for changes, word in cases:
            with self.subTest(changes=changes):
                older = self.call_rows(self.OLD, ['D1'], **changes)
                newer = self.call_rows(self.NEWER, ['D1'], **changes)
                capped = [self.capped_row('2026-12-07T10:00:00+00:00', 1, 1)]
                self.assertEqual(self.compare(older, newer, capped),
                                 f'vs last: none ({word} changed since 2026-12-05; no compare)')

    def test_an_id_counts_for_a_call_when_found_in_at_least_half_of_its_rows_so_2_of_3_counts_and_1_of_3_does_not(self):
        base = self.call_rows(self.OLD, ['D1', 'D3'], ['D1'], ['D5'])
        runner = SequenceRunner([FINDING, FINDING, 'no findings'])
        self.assertEqual(self.compare(base, runner=runner, runs=3),
                         'vs last 2026-12-01 1a2b3c4d: lost none, gained none')
        self.assertEqual([row['lost'] for row in self.rows()[3:]], [[], [], []])

    def test_a_tie_counts_so_an_id_found_in_1_of_2_runs_is_part_of_the_call(self):
        base = self.call_rows(self.OLD, ['D1', 'D3'], ['D1'])
        runner = SequenceRunner([FINDING, 'no findings'])
        self.assertEqual(self.compare(base, runner=runner, runs=2),
                         'vs last 2026-12-01 1a2b3c4d: lost D3, gained none (within noise)')

    def test_every_row_of_the_call_holds_the_lost_ids_and_a_call_with_no_compare_holds_null(self):
        base = self.call_rows(self.OLD, ['D1', 'D3', 'D5'])
        self.compare(base, runner=FakeRunner(), runs=2)
        self.assertEqual([row['lost'] for row in self.rows()[1:]], [['D3', 'D5'], ['D3', 'D5']])
        self.assertEqual(self.compare(), 'vs last: none (first row for code, code)')
        self.assertEqual([row['lost'] for row in self.rows()], [None])
        self.compare(self.call_rows(self.OLD, ['D1'], fixture_sha='other'))
        self.assertEqual([row['lost'] for row in self.rows()[1:]], [None])

    def test_a_call_with_a_capped_run_prints_the_capped_line_and_no_compare_and_its_rows_hold_null(self):
        class CappedSecond(FakeRunner):
            def run(self, **kwargs):
                self.capped = len(self.calls) == 1
                return super().run(**kwargs)

        write_jsonl(self.history, self.call_rows(self.OLD, ['D1', 'D3', 'D5']))
        lines = list(self.run_set('code', CappedSecond(), runs=3, call=self.NOW))
        self.assertEqual(lines, ['code: capped at $1 / 1 min — no score, no compare'])
        self.assertEqual([row['lost'] for row in self.rows()[1:]], [None, None, None])

    def test_a_run_that_raises_on_run_2_keeps_the_rows_of_the_finished_runs_marked_crashed_and_is_never_a_base(self):
        class CrashSecond(FakeRunner):
            def run(self, **kwargs):
                self.error = RuntimeError('boom') if len(self.calls) == 1 else None
                return super().run(**kwargs)

        with self.assertRaises(RuntimeError):
            self.run_set('code', CrashSecond(), runs=2, call=self.OLD)
        rows = self.rows()
        self.assertEqual([(row['run'], row['crashed'], row['lost']) for row in rows], [(1, True, None)])
        lines = list(self.run_set('code', FakeRunner(), call=self.NOW))
        self.assertEqual(lines[-1], 'vs last: none (first row for code, code)')
        self.assertIs(self.rows()[-1]['crashed'], False)

    def test_the_base_is_the_later_call_in_time_even_when_its_key_sorts_smaller_across_a_clock_change(self):
        earlier, later = '2026-10-25T02:30:00+02:00', '2026-10-25T02:10:00+01:00'
        fixture = bench_score.load_fixture(str(BENCH / 'code' / 'defects.json'))
        stamp = {key: self.row[key] for key in ('set', 'agent', 'mode', 'fixture_sha', 'prompt_sha', 'model')}
        history = [*self.call_rows(earlier, ['D1', 'D3']), *self.call_rows(later, ['D1'])]
        line, lost = bench_history().compare_with_last(fixture, history, stamp, [{'found_ids': ['D1', 'D3']}])
        self.assertEqual((line, lost), ('vs last 2026-10-25 1a2b3c4d: lost none, gained D3', []))

    def test_a_row_with_no_call_or_a_call_time_with_no_timezone_is_skipped_and_never_raises(self):
        fixture = bench_score.load_fixture(str(BENCH / 'code' / 'defects.json'))
        stamp = {key: self.row[key] for key in ('set', 'agent', 'mode', 'fixture_sha', 'prompt_sha', 'model')}
        no_call = {key: value for key, value in self.call_rows(self.NEWER, ['D1'])[0].items() if key != 'call'}
        naive = self.call_rows('2026-12-06T10:00:00', ['D1'])
        history = [*self.call_rows(self.OLD, ['D1', 'D3']), no_call, *naive]
        line, lost = bench_history().compare_with_last(fixture, history, stamp, [{'found_ids': ['D1', 'D3']}])
        self.assertEqual((line, lost), ('vs last 2026-12-01 1a2b3c4d: lost none, gained none', []))
        changed = {**stamp, 'prompt_sha': 'other'}
        line, lost = bench_history().compare_with_last(fixture, history, changed, [{'found_ids': ['D1']}])
        self.assertEqual((line, lost), ('vs last: none (prompt changed since 2026-12-01; no compare)', None))

    def test_a_set_whose_runs_were_all_refused_prints_no_lines_at_all(self):
        write_jsonl(self.history, self.call_rows(self.OLD, ['D1']))
        refused = []
        lines = self.run_set('code', FakeRunner(result_text=''), call=self.NOW, refused=refused)
        self.assertEqual((list(lines), len(refused)), ([], 1))


class LastRowsTest(unittest.TestCase):
    """`last_rows` (ticket 06): the base row of an agent for the weekly `bench stale` line."""

    def test_a_crashed_call_a_row_with_no_agent_sha_and_a_naive_call_stamp_are_skipped_with_no_exception(self):
        row = {'agent': 'code', 'agent_sha': 'sha', 'capped': False, 'crashed': False}
        good = {**row, 'call': '2026-11-01T09:00:00+00:00', 'agent_sha': 'good'}
        history = [good,
                   {**row, 'call': '2026-11-05T09:00:00+00:00', 'crashed': True},
                   {**row, 'call': '2026-11-06T09:00:00+00:00', 'agent_sha': None},
                   {**row, 'call': '2026-11-07T09:00:00'}]
        self.assertEqual(bench_history().last_rows(history), {'code': good})

    def test_a_capped_set_of_a_call_drops_only_its_own_agent_and_not_the_clean_rows_of_another_agent_of_that_call(self):
        call = '2026-11-05T09:00:00+00:00'
        row = {'agent_sha': 'sha', 'capped': False, 'crashed': False, 'call': call}
        code = {**row, 'set': 'code', 'agent': 'code'}
        capped = {**row, 'set': 'feature', 'agent': 'feature', 'capped': True}
        earlier = {**row, 'set': 'feature', 'agent': 'feature', 'call': '2026-11-01T09:00:00+00:00'}
        self.assertEqual(bench_history().last_rows([code, capped, earlier]), {'code': code, 'feature': earlier})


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
            bench_exec.remove_tree(folder)
        self.assertFalse(folder.exists())


class BadModelsCliTest(unittest.TestCase):
    def test_a_bad_models_line_is_refused_and_nothing_runs(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / 'home').mkdir()
        (root / 'home' / 'profile.md').write_text('---\nmodels:\n  review: opus bogus\n---\n', encoding='utf-8')
        (root / 'projects').mkdir()
        environ = {paths.HOST_ENV: 'claude', paths.PROJECTS_ENV: str(root / 'projects'),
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


class DefaultModelCliTest(unittest.TestCase):
    def test_a_repo_override_of_a_model_role_in_the_current_folder_does_not_change_the_default_model_of_a_run(self):
        from anomaly_loop.hosts.claude import replay
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / 'home' / 'repos').mkdir(parents=True)
        (root / 'home' / 'profile.md').write_text('---\nmodels:\n  review_code: opus high\n---\n', encoding='utf-8')
        (root / 'home' / 'repos' / 'work.md').write_text('---\nmodels:\n  review_code: sonnet\n---\n', encoding='utf-8')
        (root / 'work').mkdir()
        previous = Path.cwd()
        os.chdir(root / 'work')
        self.addCleanup(os.chdir, previous)
        (root / 'projects').mkdir()
        environ = {paths.HOST_ENV: 'claude', paths.PROJECTS_ENV: str(root / 'projects'),
                   paths.ANOMALY_HOME_ENV: str(root / 'home'), paths.ANOMALY_DATA_ENV: str(root / 'data')}
        runner = FakeRunner()
        with mock.patch.object(replay.REPLAY, 'run', runner.run), mock.patch.object(tempfile, 'tempdir', str(root)):
            code, out, err = run_cli('bench', 'run', 'code', '--runs', '1', '--max-usd', '1', '--max-minutes', '1',
                                     environ=environ)
        self.assertEqual(code, 0, err)
        row, = (json.loads(line) for line in (root / 'home' / 'bench-runs.jsonl').read_text(encoding='utf-8').splitlines())
        self.assertEqual((row['model'], row['effort']), ('opus', 'high'))
        self.assertEqual((runner.calls[0]['model'], runner.calls[0]['effort']), ('opus', 'high'))


class SequenceRunner(StepRunner):
    """A fake runner whose Nth call answers with the Nth text."""

    def __init__(self, texts):
        super().__init__(*({'result_text': text} for text in texts))


class ChooseSetsTest(RunCase):
    """`run_command` with the arguments the `bench run` action declares (ticket 02): the host's runner comes
    from a faked port resolution and the models from a faked profile, so no profile and no real `claude` is involved."""

    def test_a_refused_answer_prints_one_refused_line_writes_no_row_and_the_call_goes_on_and_exits_non_zero(self):
        runner = SequenceRunner(['', FINDING])
        code, lines = self.command(runner, set='code', runs=2)
        self.assertNotEqual(code, 0)
        self.assertEqual(len(runner.calls), 2)
        raw = [Path(path) for path in files_of(self.data)
               if path.startswith('bench-run/') and (self.data / path).read_text(encoding='utf-8') == '']
        self.assertEqual(len(raw), 1, files_of(self.data))
        refused = [line for line in lines if raw[0].name in line]
        self.assertEqual(len(refused), 1, lines)
        self.assertIn('code', refused[0])
        self.assertRegex(refused[0].replace(raw[0].name, ''), r'\b1\b')
        rows = [json.loads(line) for line in (self.home / 'bench-runs.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual([row['run'] for row in rows], [2])

    def failed_run(self, reason, **runner_options):
        code, lines = self.command(FakeRunner(**runner_options), set='code')
        self.assertEqual(code, 1)
        raw, = (self.data / path for path in files_of(self.data) if path.startswith('bench-run/'))
        self.assertEqual(lines, [f'bench run: code run 1 refused: {reason}; raw answer {raw}'])
        self.assertFalse((self.home / 'bench-runs.jsonl').exists())

    def test_a_run_with_a_non_zero_exit_code_is_refused_like_a_refused_answer_and_writes_no_row(self):
        self.failed_run('claude exit code 1', exit_code=1)

    def test_a_run_whose_answer_is_an_error_is_refused_like_a_refused_answer_and_writes_no_row(self):
        self.failed_run('claude answered with an error', is_error=True)

    def test_a_refused_line_is_on_stderr_even_when_a_later_set_raises_a_record_error(self):
        class Raising(FakeRunner):
            def run(self, **kwargs):
                if self.calls:
                    self.calls.append(kwargs)
                    raise RecordError('boom')
                return super().run(**kwargs)

        runner = Raising(result_text='')
        with self.assertRaises(RecordError):
            self.command(runner, all=True)
        self.assertEqual(len(runner.calls), 2)
        refused = [line for line in self.output.getvalue().splitlines() if 'refused' in line]
        self.assertEqual(len(refused), 1, self.output.getvalue())

    def test_all_runs_the_eight_plugin_sets_in_the_order_of_the_list(self):
        runner = FakeRunner()
        code, lines = self.command(runner, all=True)
        self.assertEqual(code, 0)
        self.assertEqual(len(runner.calls), 8)
        self.assertEqual([line[len('fixture '):].split(':')[0] for line in lines if line.startswith('fixture ')],
                         ['code', 'security', 'feature', 'feature rules mode', 'feature cumulative mode', 'docs',
                          'plan spec', 'plan tickets'])

    def test_an_all_call_with_one_set_lacking_a_cap_is_refused_naming_it_before_any_run_and_writes_no_row(self):
        write_jsonl(self.home / 'bench-runs.jsonl', [{'set': 'code', 'agent': 'code', 'model': 'm-code', 'capped': False,
                                                      'usd': 0.75, 'minutes': 5.0}])
        runner = SequenceRunner([FINDING] * len(SETS))
        with self.assertRaises(RecordError) as caught:
            self.command(runner, all=True, max_usd=None, max_minutes=None)
        self.assertEqual(str(caught.exception), 'bench run: a run of security needs --max-usd and --max-minutes')
        self.assertEqual(runner.calls, [])
        self.assertEqual(len((self.home / 'bench-runs.jsonl').read_text(encoding='utf-8').splitlines()), 1)

    def test_runs_n_starts_the_set_n_times_and_scores_the_median_as_bench_score_does(self):
        texts = [f'{FINDING} · cause: rule-broken', 'no findings', f'{FINDING} · cause: weak-test']
        runner = SequenceRunner(texts)
        code, lines = self.command(runner, set='code', runs=3)
        self.assertEqual(code, 0)
        self.assertEqual(len(runner.calls), 3)
        self.assertEqual(lines[:-1], self.score_lines(*texts))
        self.assertIn('causes: 1 of 2 match (50%)', lines)

    def reseed(self, **changes):
        history = self.home / 'bench-runs.jsonl'
        rows = [{**json.loads(line), 'call': '2026-12-01T10:00:00+00:00', **changes}
                for line in history.read_text(encoding='utf-8').splitlines()]
        write_jsonl(history, rows)

    def test_a_regression_exits_0(self):
        self.command(FakeRunner(), set='code')
        self.reseed(found_ids=['D1', 'D3', 'D5'])
        code, lines = self.command(FakeRunner(), set='code')
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1], 'vs last 2026-12-01 no-git: lost D3 D5, gained none — regression')

    def test_in_an_all_call_one_capped_set_stops_no_other_compare_and_the_call_exits_1(self):
        class CappedFirst(FakeRunner):
            def run(self, **kwargs):
                self.capped = not self.calls
                return super().run(**kwargs)

        self.command(FakeRunner(), all=True)
        self.reseed()
        code, lines = self.command(CappedFirst(), all=True)
        self.assertEqual(code, 1)
        self.assertIn('code: capped at $1 / 1 min — no score, no compare', lines)
        self.assertEqual(len([line for line in lines if line.startswith('vs last')]), 7)
        self.assertEqual(len([line for line in lines if line == 'vs last 2026-12-01 no-git: lost none, gained none']), 7)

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
        with self.subTest(holdout=True):
            self.fake_holdout_sets()
            runner = FakeRunner()
            code, _ = self.command(runner, holdout=True, agent='mine')
            self.assertEqual(code, 0)
            self.assertEqual(len(runner.calls), 2)
            self.assertTrue(all(call['agent'] in ('mine', 'anomaly:mine') for call in runner.calls))

    def fake_holdout_sets(self):
        """Stand-ins for the two holdout sets, under a plugin root that replaces the real one for this test."""
        sets = self.plugin / 'tests' / 'bench'
        for folder in ('code', 'security'):
            shutil.copytree(self.own_set(holdout=True, fixture=f'fake {folder}'), sets / 'holdout' / folder)
        (sets / 'causes.json').write_text('{}', encoding='utf-8')
        patch = mock.patch.object(paths, 'DEFAULT_PLUGIN_ROOT', self.plugin)
        patch.start()
        self.addCleanup(patch.stop)

    def test_holdout_runs_both_holdout_sets_in_table_order_and_a_named_holdout_set_only_that_one(self):
        self.fake_holdout_sets()
        for name, ran in ((None, ['holdout-code', 'holdout-security']), ('holdout-code', ['holdout-code'])):
            with self.subTest(set=name):
                (self.home / 'bench-runs.jsonl').unlink(missing_ok=True)
                runner = FakeRunner()
                code, _ = self.command(runner, holdout=True, set=name)
                self.assertEqual(code, 0)
                self.assertEqual([row['set'] for row in self.history_rows()], ran)
                self.assertEqual(len(runner.calls), len(ran))

    def test_holdout_with_before_and_no_set_name_compares_both_holdout_sets(self):
        self.fake_holdout_sets()
        old = self.old_plugin()
        self.command(FakeRunner(), holdout=True, plugin=str(old))
        code, lines = self.command(FakeRunner(), holdout=True, before=str(old))
        self.assertEqual(code, 0)
        compared = [line for line in lines if line.startswith('vs before ')]
        self.assertEqual(len(compared), 2, lines)
        for line in compared:
            self.assertRegex(line, r'^vs before \d{4}-\d{2}-\d{2} no-git: lost 0, gained 0$')

    def test_holdout_with_before_and_a_base_for_the_first_set_only_is_refused_before_any_run_of_any_set(self):
        self.fake_holdout_sets()
        old = self.old_plugin()
        self.command(FakeRunner(), holdout=True, set='holdout-code', plugin=str(old))
        rows, runner = self.history_rows(), FakeRunner()
        with self.assertRaises(RecordError) as caught:
            self.command(runner, holdout=True, before=str(old))
        self.assertIn(f'run the same --holdout call with --plugin {old} and without --before first',
                      str(caught.exception))
        self.assertEqual(runner.calls, [])
        self.assertEqual(self.history_rows(), rows)

    def test_a_holdout_set_name_without_the_holdout_flag_is_refused_naming_the_flag_and_nothing_runs(self):
        for name in ('holdout-code', 'holdout-security'):
            with self.subTest(set=name):
                runner = FakeRunner()
                with self.assertRaises(RecordError) as caught:
                    self.command(runner, set=name)
                self.assertIn('--holdout', str(caught.exception))
                self.assertEqual(runner.calls, [])

    def test_before_is_refused_and_nothing_runs_when_it_cannot_work(self):
        old = self.old_plugin()
        empty = self.root / 'empty-plugin'
        (empty / 'agents').mkdir(parents=True)
        same = self.root / 'same-plugin'
        shutil.copytree(self.plugin, same)
        self.holdout_call(self.own_set(holdout=True), '2026-12-01T10:00:00+00:00')
        cases = [('a dev set name', None, old, {'set': 'code'}),
                 ('all sets', None, old, {'all': True}),
                 ('a fixture without the mark', False, old, {'agent': 'mine'}),
                 ('no agent file in the folder', True, empty, {'agent': 'mine'}),
                 ('the same agent file', True, same, {'agent': 'mine'})]
        for case, holdout, before, changes in cases:
            with self.subTest(case):
                if holdout is not None:
                    changes['fixture'] = self.own_set(holdout=holdout)
                runner = FakeRunner()
                with self.assertRaises(RecordError) as caught:
                    self.command(runner, before=str(before), **changes)
                self.assertNotIn('no clean call', str(caught.exception))
                self.assertEqual(runner.calls, [])

    def test_flags_that_conflict_are_refused_naming_both_and_nothing_runs(self):
        cases = [({'all': True, 'set': 'code'}, ['--all and a set name']),
                 ({'all': True, 'fixture': 'f', 'agent': 'mine'}, ['--all and --fixture']),
                 ({'set': 'code', 'fixture': 'f', 'agent': 'mine'}, ['a set name and --fixture']),
                 ({'agent': 'mine'}, ['--agent needs a set name', '--all', '--fixture', '--holdout']),
                 ({'holdout': True, 'all': True}, ['--holdout', '--all']),
                 ({'holdout': True, 'fixture': self.own_set(), 'agent': 'mine'}, ['--holdout', '--fixture']),
                 ({'holdout': True, 'set': 'code'}, ['--holdout'])]
        for changes, fragments in cases:
            with self.subTest(changes=changes):
                runner = FakeRunner()
                with self.assertRaises(RecordError) as caught:
                    self.command(runner, **changes)
                for fragment in fragments:
                    self.assertIn(fragment, str(caught.exception))
                self.assertEqual(runner.calls, [])


class ListSetsCliTest(unittest.TestCase):
    def test_the_parser_gives_bench_run_3_runs_and_bench_skill_1_run_by_default(self):
        parser = cli.build_parser()
        self.assertEqual([parser.parse_args(['bench', action]).runs for action in ('run', 'skill')], [3, 1])

    @contextlib.contextmanager
    def no_claude(self):
        """A temporary folder and an environment with its home and data inside it; starting `claude` fails. The home
        has its eval cap used up in the month of the CLI clock, and there is no transcript folder."""
        def popen(command, *args, **kwargs):
            if Path(str(command[0])).stem.lower() == 'claude':
                raise AssertionError('claude must not start')
            return REAL_POPEN(command, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            environ = {paths.HOST_ENV: 'claude', paths.ANOMALY_HOME_ENV: str(Path(tmp) / 'home'),
                       paths.ANOMALY_DATA_ENV: str(Path(tmp) / 'data'),
                       paths.PROJECTS_ENV: str(Path(tmp) / 'projects')}
            write_metrics_rows(Path(tmp) / 'home', [spend_row(82.40, day='2026-10-02')])
            with mock.patch('subprocess.Popen', popen):
                yield tmp, environ

    def test_bench_run_with_no_set_prints_the_plugin_sets_and_exits_0_without_starting_claude(self):
        with self.no_claude() as (tmp, environ):
            code, out, err = run_cli('bench', 'run', environ=environ)
            self.assertEqual((code, err), (0, ''))
            self.assertEqual(out.splitlines(),
                             [*SETS, 'holdout-code (needs --holdout)', 'holdout-security (needs --holdout)'])
            self.assertFalse((Path(tmp) / 'data').exists())

    def test_the_parser_takes_the_holdout_flag_and_a_refused_holdout_call_exits_2_without_starting_claude(self):
        with self.no_claude() as (tmp, environ):
            for argv in (('holdout-code',), ('--holdout', '--all')):
                with self.subTest(argv=argv):
                    code, out, err = run_cli('bench', 'run', *argv, environ=environ)
                    self.assertEqual(code, 2, err)
                    self.assertNotIn('unrecognized arguments', err)
                    self.assertIn('--holdout', err)
                    self.assertEqual(out, '')
            self.assertFalse((Path(tmp) / 'data').exists())

    def test_bench_run_with_before_and_no_set_exits_2_without_starting_claude(self):
        with self.no_claude() as (tmp, environ):
            code, out, err = run_cli('bench', 'run', '--before', tmp, environ=environ)
            self.assertEqual(code, 2, err)
            self.assertNotIn('unrecognized arguments', err)
            self.assertIn('--holdout', err)
            self.assertEqual(out, '')
            self.assertFalse((Path(tmp) / 'data').exists())

    def test_a_call_with_no_cap_flags_and_no_history_keeps_its_error_with_the_eval_cap_used_up(self):
        with self.no_claude() as (tmp, environ):
            code, out, err = run_cli('bench', 'run', 'code', environ=environ)
            self.assertEqual(code, 2, err)
            self.assertIn('needs --max-usd and --max-minutes', err)
            self.assertNotIn('eval', err)
            self.assertFalse((Path(tmp) / 'data').exists())


class EvalCapTest(RunCase):
    """`bench run` through the CLI against the eval cap, in December 2026."""
    CAPS = ('--max-usd', '1', '--max-minutes', '1')

    def setUp(self):
        super().setUp()
        self.projects = self.root / 'projects'
        self.projects.mkdir()
        self.home.mkdir()

    def cli_run(self, runner, *argv):
        from anomaly_loop.hosts.claude import replay
        environ = {paths.HOST_ENV: 'claude', paths.PROJECTS_ENV: str(self.projects),
                   paths.ANOMALY_HOME_ENV: str(self.home), paths.ANOMALY_DATA_ENV: str(self.data)}
        with mock.patch.object(replay.REPLAY, 'run', runner.run):
            return run_cli('bench', 'run', *argv, *self.CAPS, environ=environ, now=NOON)

    def assert_refused(self, line, *argv):
        runner = FakeRunner()
        self.assertEqual(self.cli_run(runner, 'code', '--runs', '1', *argv), (2, '', f'anomaly: {line}\n'))
        self.assertEqual(runner.calls, [])
        self.assertEqual(self.history_rows(), [])
        self.assertFalse((self.data / 'bench-run').exists())

    def test_a_used_up_eval_cap_refuses_the_call_before_any_run(self):
        write_metrics_rows(self.home, [spend_row(82.40)])
        self.assert_refused(refusal('bench run', '$82.40'))

    def test_over_cap_runs_with_a_used_up_eval_cap_and_does_not_refresh_the_metrics(self):
        write_metrics_rows(self.home, [spend_row(82.40)])
        write_eval_transcript(self.projects)
        before = (self.home / 'metrics.jsonl').read_bytes()
        runner = FakeRunner()
        code, _, err = self.cli_run(runner, 'code', '--runs', '1', '--over-cap')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(len(runner.calls), 1)
        self.assertEqual((self.home / 'metrics.jsonl').read_bytes(), before)

    def test_a_call_checks_the_eval_cap_once_and_does_all_its_runs_when_they_pass_it(self):
        runner = spends_in_first_run(FakeRunner(), self.home)
        code, _, err = self.cli_run(runner, '--holdout', '--runs', '2')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(len(runner.calls), 4)
        rows = self.history_rows()
        self.assertEqual(self.cli_run(runner, 'code', '--runs', '1'),
                         (2, '', f'anomaly: {refusal("bench run", "$82.40")}\n'))
        self.assertEqual(len(runner.calls), 4)
        self.assertEqual(self.history_rows(), rows)

    def test_a_bad_eval_cap_in_the_profile_refuses_the_call_also_with_over_cap(self):
        write_text(self.home / 'profile.md', '---\neval_month_usd: 0\n---\n')
        line = "profile key eval_month_usd: '0' must be a positive whole number of dollars"
        for argv in ((), ('--over-cap',)):
            with self.subTest(argv=argv):
                self.assert_refused(line, *argv)


class DocsTest(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[3]

    def read(self, name):
        path = self.ROOT / name
        if not path.is_file():
            self.skipTest(f'no {name} two folders above the plugin: an installed copy, not the repository')
        return path.read_text(encoding='utf-8')

    def test_the_reference_has_a_bench_run_section_naming_its_flags_row_keys_and_compare_lines(self):
        """AC-26, AC-27: the section names every flag, every row key and the three `vs last` lines; the glossary's
        A/B replay row no longer lists "bench run" as a word to avoid. It also shows the holdout run's `vs before`
        lines and its looks line."""
        found = re.search(r'^### Bench run\n.*?(?=^#{2,3} |\Z)', self.read('docs/reference.md'), re.M | re.S)
        self.assertIsNotNone(found, 'docs/reference.md has no "### Bench run" section')
        from tests.test_cli import rule_sentences
        blocks = rule_sentences(found[0])
        for flag in ('--all', '--runs', '--agent', '--fixture', '--max-usd', '--max-minutes', '--model', '--plugin',
                     '--mode', '--holdout', '--before', '--over-cap'):
            lead = '`--max-usd`, ' if flag == '--max-minutes' else ''
            self.assertTrue(any(re.match(rf'{lead}`{flag}[` ]', block) for block in blocks),
                            f'no flag bullet of the bench run section starts with {flag}')
        keys = next((block for block in blocks if block.startswith('A row of the bench history holds these keys')), '')
        self.assertTrue(keys, 'the bench run section has no row-key paragraph')
        for key in ('call', 'host', 'set', 'agent', 'model', 'effort', 'plugin', 'sha', 'dirty', 'fixture_sha', 'runs',
                    'mode', 'prompt_sha', 'agent_sha', 'date', 'run', 'capped', 'found', 'missed', 'false_high',
                    'found_ids', 'recall', 'precision', 'lost', 'usd', 'minutes', 'crashed', 'model_ids',
                    'holdout'):
            self.assertIn(f'`{key}`', keys.split('The score keys')[0], f'the row-key list lacks `{key}`')
        for token in ('vs last: none (first row for', 'vs last: none (fixture|prompt changed since', 'vs last <date>'):
            self.assertTrue(any(token in block and block.startswith('```') for block in blocks),
                            f'no code block of the bench run section holds {token}')
        for token in ('within noise', 'regression'):
            self.assertTrue(any(token in block and block.startswith('The third:') for block in blocks),
                            f'the third `vs last` bullet lacks {token}')
        for shape in (r'vs before: none \(no --before given\)',
                      r'vs before <date> <sha8[^:]*: lost <n>, gained <n>'):
            self.assertTrue(any(re.search(shape, block) and block.startswith('```') for block in blocks),
                            f'no code block of the bench run section holds {shape}')
        self.assertTrue(any('holdout looks: <n> since <date>' in block for block in blocks),
                        'no block of the bench run section holds the holdout looks line')
        row = next(line for line in self.read('CONTEXT.md').splitlines() if line.startswith('| **A/B replay**'))
        avoid = row.rstrip().rstrip('|').rsplit('|', 1)[1]
        self.assertNotIn('bench run', avoid)


if __name__ == '__main__':
    unittest.main()
