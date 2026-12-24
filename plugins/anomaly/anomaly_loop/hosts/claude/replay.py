"""Headless `claude -p` replay driver for `bench replay` (ADR-0055, D-10)."""
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
from typing import Any

from ... import paths
from ...files import RecordError

PERMISSION_MODE = 'auto'             # claude's --permission-mode for a replay run
INSTALLED_PLUGINS = ('anomaly@anomaly-local',)   # the installed plugin ids `plugin_off` turns off in `--settings`
CAPPED_SUBTYPE = 'error_max_budget_usd'   # the result subtype of a `claude -p` run the budget cap ended


def clock() -> str:
    """Current local timestamp in ISO-8601 seconds precision."""
    return datetime.now().astimezone().isoformat(timespec='seconds')


def run_answer(stdout: str) -> dict[str, Any]:
    """Parse the JSON object `claude -p` printed, or `{}` when missing/invalid."""
    try:
        answer = json.loads(stdout)
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def hit_cap(answer: dict[str, Any], timed_out: bool) -> bool:
    """True when the wall-time limit or the budget cap (`CAPPED_SUBTYPE`) ended a run."""
    return timed_out or answer.get('subtype') == CAPPED_SUBTYPE


def build_env(home: Path, base_env: dict[str, str] | None = None, data: Path | None = None) -> dict[str, str]:
    """Isolate anomaly home, host, session, and data env vars so operator settings never leak into replay runs.
    `data` sets `ANOMALY_DATA` to the run's own data folder."""
    env = dict(os.environ if base_env is None else base_env)
    home_text = str(home)
    env[paths.HOME_ENV] = home_text
    env[paths.ANOMALY_HOME_ENV] = home_text
    env[paths.HOST_ENV] = 'claude'
    for env_name, host_name in paths.LIVE_HOST_ENVS:
        if host_name != 'claude':
            env.pop(env_name, None)
    for env_name in paths.SESSION_ENVS:
        env.pop(env_name, None)
    env.pop(paths.ANOMALY_DATA_ENV, None)
    env.pop(paths.DATA_ENV, None)
    if data is not None:
        env[paths.ANOMALY_DATA_ENV] = str(data)
    return env


class ClaudeReplayRunner:
    """Plug 5 implementation executing headless `claude -p` runs."""

    def run(
        self,
        *,
        scratch: Path,
        snapshot: Path | None,
        home: Path,
        prompt: str,
        max_budget_usd: str,
        timeout: float | None = None,
        run_limited: Any = None,
        agent: str | None = None,
        plugin_off: bool = False,
        model: str | None = None,
        effort: str | None = None,
        setting_sources: str | None = None,
        session_id: str | None = None,
        data: Path | None = None,
    ) -> dict[str, Any]:
        """Run `claude -p` once in `scratch` and return pure result metadata without stdout/exit. `snapshot` adds
        `--plugin-dir` (None leaves it out), `agent` adds `--agent`, `model` adds `--model`, `effort` adds
        `--effort`, `plugin_off` adds `--settings` that turns the installed plugin off (`INSTALLED_PLUGINS`),
        `setting_sources` adds `--setting-sources` and `session_id` adds `--session-id`; with a `snapshot` and none
        of the other options that add to the command, it is the one `bench replay` has always built. `data` is the
        run's `ANOMALY_DATA`. The returned session id is `session_id` when the answer has none."""
        if run_limited is None:
            from ...bench import run_limited as default_run_limited
            run_limited = default_run_limited
        command = [
            shutil.which('claude') or 'claude',
            '-p',
            '--output-format',
            'json',
            *([] if snapshot is None else ['--plugin-dir', str(snapshot)]),
            '--permission-mode',
            PERMISSION_MODE,
            '--max-budget-usd',
            str(max_budget_usd),
        ]
        if agent is not None:
            command += ['--agent', agent]
        if model is not None:
            command += ['--model', model]
        if effort is not None:
            command += ['--effort', effort]
        if plugin_off:
            command += ['--settings', json.dumps({'enabledPlugins': {name: False for name in INSTALLED_PLUGINS}})]
        if setting_sources is not None:
            command += ['--setting-sources', setting_sources]
        if session_id is not None:
            command += ['--session-id', session_id]
        env = build_env(home, data=data)
        start = clock()
        try:
            done, timed_out = run_limited(command, scratch, timeout, env, prompt)
        except OSError as error:
            raise RecordError(f'cannot run claude: {error}') from None
        end = clock()
        answer = run_answer(done.stdout)
        result_text = answer.get('result')
        return {
            'start': start,
            'end': end,
            'exit_code': None if timed_out else done.returncode,
            'timed_out': timed_out,
            'capped': hit_cap(answer, timed_out),
            'session_id': answer.get('session_id') or session_id,
            'result_text': result_text if isinstance(result_text, str) else '',
            'answer': answer,
        }


REPLAY = ClaudeReplayRunner()
