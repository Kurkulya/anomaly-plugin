"""Antigravity runtime host integration."""
from collections.abc import Mapping
from dataclasses import dataclass

from ..base import HostCapabilities, PackagingSpec

VALID_MODELS = ('inherit', 'pro', 'flash', 'flash_lite')
ROLE_DEFAULTS = {
    'explore': 'flash',
    'implement': 'inherit',
    'implement_wide': 'pro',
    'digest': 'flash',
    'survey': 'flash',
    'review': 'pro',
    'deep_analysis': 'pro',
    'browse': 'flash',
    'orchestrate': 'pro',
    'stress': 'pro',
}
MODEL_HINT = f'must be one of {", ".join(VALID_MODELS)}'


@dataclass(frozen=True)
class AntigravityHost:
    """Antigravity host specification and model rules."""

    name: str = 'antigravity'
    packaging: PackagingSpec = PackagingSpec(
        skills_dir='.agents/skills',
        agents_dir='.agents/agents',
        strip_frontmatter_keys=('allowed-tools', 'tools', 'disallowedTools'),
    )
    hooks: None = None
    transcript: None = None
    capabilities: HostCapabilities = HostCapabilities(subagent_resume=True, nested_subagents=False)
    role_defaults: Mapping[str, str] = None  # type: ignore[assignment]
    replay: None = None
    model_hint: str = MODEL_HINT

    def __post_init__(self) -> None:
        if self.role_defaults is None:
            object.__setattr__(self, 'role_defaults', dict(ROLE_DEFAULTS))

    def valid_model(self, value: str) -> bool:
        """Return True when `value` is one of Antigravity's supported model tiers."""
        return value in VALID_MODELS

    def env_warnings(self, environ: Mapping[str, str]) -> tuple[str, ...]:
        """Return no environment warnings (Claude env vars do not apply on Antigravity)."""
        return ()


HOST = AntigravityHost()
