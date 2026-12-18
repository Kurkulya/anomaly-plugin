"""Antigravity runtime host integration."""
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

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
    'label': 'flash',
}
MODEL_HINT = f'must be one of {", ".join(VALID_MODELS)}'


@dataclass(frozen=True)
class AntigravityHost:
    """Antigravity host specification and model rules."""

    name: str = 'antigravity'
    packaging: PackagingSpec = PackagingSpec(
        skills_dir='.agents/skills',
        agents_dir='.agents/agents',
        # Non-Claude hosts ignore Claude frontmatter tool lists; untrusted-read agents (`survey`, `ui-check`) rely on host tool sandboxing.
        strip_frontmatter_keys=('allowed-tools', 'tools', 'disallowedTools'),
    )
    hooks: None = None
    transcript: None = None
    capabilities: HostCapabilities = HostCapabilities(subagent_resume=True, nested_subagents=False)
    role_defaults: Mapping[str, str] = MappingProxyType(ROLE_DEFAULTS)
    replay: None = None
    model_hint: str = MODEL_HINT

    def valid_model(self, value: str) -> bool:
        """Return True when `value` is one of Antigravity's supported model tiers."""
        return value in VALID_MODELS

    def env_warnings(self, environ: Mapping[str, str]) -> tuple[str, ...]:
        """Return no environment warnings (Claude env vars do not apply on Antigravity)."""
        return ()


HOST = AntigravityHost()
