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


def build_env(home: Path, base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Isolate anomaly home, host, session, and data env vars so operator settings never leak into replay runs."""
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
    return env


class ClaudeReplayRunner:
    """Plug 5 implementation executing headless `claude -p` runs."""

    def run(
        self,
        *,
        scratch: Path,
        snapshot: Path,
        home: Path,
        prompt: str,
        max_budget_usd: str,
        timeout: float | None = None,
        run_limited: Any = None,
        agent: str | None = None,
        plugin_off: bool = False,
        model: str | None = None,
        effort: str | None = None,
    ) -> dict[str, Any]:
        """Run `claude -p` once in `scratch` and return pure result metadata without stdout/exit. `agent` adds
        `--agent`, `model` adds `--model`, `effort` adds `--effort`, and `plugin_off` adds `--settings` that turns
        the installed plugin off (`INSTALLED_PLUGINS`); with none of them the command is the one `bench replay`
        has always built."""
        if run_limited is None:
            from ...bench import run_limited as default_run_limited
            run_limited = default_run_limited
        command = [
            shutil.which('claude') or 'claude',
            '-p',
            '--output-format',
            'json',
            '--plugin-dir',
            str(snapshot),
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
        env = build_env(home)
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
            'session_id': answer.get('session_id'),
            'result_text': result_text if isinstance(result_text, str) else '',
            'answer': answer,
        }


REPLAY = ClaudeReplayRunner()
