"""Generic fallback runtime host integration."""
from collections.abc import Mapping
from dataclasses import dataclass

from ...constants import MODEL_EFFORTS, MODEL_FALLBACKS, MODEL_ROLES
from ..base import HostCapabilities, PackagingSpec, valid_model_with_effort

ROLE_DEFAULTS = {role: 'default' for role, _ in MODEL_ROLES if role not in MODEL_FALLBACKS}
MODEL_HINT = f'must be a model, or a model and an effort ({", ".join(MODEL_EFFORTS)})'


@dataclass(frozen=True)
class GenericHost:
    """Fallback stateless host for unsupported or generic AI runtimes."""

    name: str = 'generic'
    packaging: PackagingSpec = PackagingSpec()
    hooks: None = None
    transcript: None = None
    capabilities: HostCapabilities = HostCapabilities(subagent_resume=False, nested_subagents=False)
    role_defaults: Mapping[str, str] = None  # type: ignore[assignment]
    replay: None = None
    model_hint: str = MODEL_HINT

    def __post_init__(self) -> None:
        if self.role_defaults is None:
            object.__setattr__(self, 'role_defaults', dict(ROLE_DEFAULTS))

    def valid_model(self, value: str) -> bool:
        """Return True for `<model>` or `<model> <effort>`."""
        return valid_model_with_effort(value, MODEL_EFFORTS)

    def env_warnings(self, environ: Mapping[str, str]) -> tuple[str, ...]:
        """Return no environment warnings on the generic host."""
        return ()


HOST = GenericHost()
