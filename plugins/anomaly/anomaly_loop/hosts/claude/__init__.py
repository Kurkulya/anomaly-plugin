"""Claude Code runtime host integration."""
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from ...constants import (MIN_SPAWN_DEPTH, MODEL_EFFORTS, MODEL_FALLBACKS, MODEL_ROLES, OVERRIDING_ENV,
                          SPAWN_DEPTH_ENV)
from ..base import HostCapabilities, HooksSpec, PackagingSpec, ReplayRunner, TranscriptImporter, valid_model_with_effort
from . import hooks, replay, settings_scan
from .transcript import ClaudeTranscriptImporter

ROLE_DEFAULTS = {role: default for role, default in MODEL_ROLES if role not in MODEL_FALLBACKS}
MODEL_HINT = f'must be a model, or a model and an effort ({", ".join(MODEL_EFFORTS)})'


def _spawn_depth(environ: Mapping[str, str]) -> int | None:
    """Return SPAWN_DEPTH_ENV as an int, or None when unset or non-integer."""
    try:
        return int(environ.get(SPAWN_DEPTH_ENV, ''))
    except ValueError:
        return None


@dataclass(frozen=True)
class ClaudeHost:
    """Claude Code host specification and model/environment rules."""

    name: str = 'claude'
    packaging: PackagingSpec = PackagingSpec(
        skills_dir='.claude/skills',
        agents_dir='.claude/agents',
        extra_skills_dirs=('hosts/claude/skills',),
    )
    hooks: HooksSpec = hooks.HOOKS
    transcript: TranscriptImporter = ClaudeTranscriptImporter()
    capabilities: HostCapabilities = HostCapabilities(subagent_resume=True, nested_subagents=True)
    role_defaults: Mapping[str, str] = MappingProxyType(ROLE_DEFAULTS)
    replay: ReplayRunner = replay.REPLAY
    settings_scan: Any = settings_scan
    model_hint: str = MODEL_HINT

    def valid_model(self, value: str) -> bool:
        """Return True for `<model>` or `<model> <effort>` with a valid Claude effort."""
        return valid_model_with_effort(value, MODEL_EFFORTS)

    def env_warnings(self, environ: Mapping[str, str]) -> tuple[str, ...]:
        """Return warnings for Claude model/effort overrides or low subagent spawn depth."""
        warnings = [
            f'{var} is set; {consequence}'
            for var, consequence in OVERRIDING_ENV
            if environ.get(var)
        ]
        depth = _spawn_depth(environ)
        if depth is not None and depth < MIN_SPAWN_DEPTH:
            warnings.append(
                f'{SPAWN_DEPTH_ENV} is {depth}, below {MIN_SPAWN_DEPTH}; '
                'it turns off the build runner, so conduct builds each ticket inline'
            )
        return tuple(warnings)


HOST = ClaudeHost()
