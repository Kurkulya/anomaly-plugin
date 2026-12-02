"""Codex runtime host integration."""
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from ...constants import MODEL_EFFORTS, MODEL_FALLBACKS, MODEL_ROLES
from ..base import HostCapabilities, PackagingSpec, valid_model_with_effort

ROLE_DEFAULTS = {role: 'default' for role, _ in MODEL_ROLES if role not in MODEL_FALLBACKS}
MODEL_HINT = f'must be a model, or a model and an effort ({", ".join(MODEL_EFFORTS)})'


@dataclass(frozen=True)
class CodexHost:
    """Codex host specification and model rules."""

    name: str = 'codex'
    packaging: PackagingSpec = PackagingSpec(
        skills_dir='.agents/skills',
        agents_dir='.agents/agents',
        # Non-Claude hosts ignore Claude frontmatter tool lists; untrusted-read agents (`survey`, `ui-check`) rely on host tool sandboxing.
        strip_frontmatter_keys=('allowed-tools', 'tools', 'disallowedTools'),
    )
    hooks: None = None
    transcript: None = None
    capabilities: HostCapabilities = HostCapabilities(subagent_resume=False, nested_subagents=False)
    role_defaults: Mapping[str, str] = MappingProxyType(ROLE_DEFAULTS)
    replay: None = None
    model_hint: str = MODEL_HINT

    def valid_model(self, value: str) -> bool:
        """Return True for `<model>` or `<model> <effort>`."""
        return valid_model_with_effort(value, MODEL_EFFORTS)

    def env_warnings(self, environ: Mapping[str, str]) -> tuple[str, ...]:
        """Return no environment warnings (Claude env vars do not apply on Codex)."""
        return ()


HOST = CodexHost()
