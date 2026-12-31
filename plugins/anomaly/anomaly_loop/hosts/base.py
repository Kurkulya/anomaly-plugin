"""Pure-data 5-plug Host protocol for AI runtime integrations (ADR-0055, D-10)."""
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
import re
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

USER_PROMPT_SUBMIT_EVENT = 'UserPromptSubmit'


@dataclass(frozen=True)
class HostCapabilities:
    """Orchestration capabilities supported by an AI runtime host."""

    subagent_resume: bool
    nested_subagents: bool


@dataclass(frozen=True)
class PackagingSpec:
    """Plug 1: host packaging and frontmatter installation metadata."""

    skills_dir: str = ''
    agents_dir: str = ''
    strip_frontmatter_keys: tuple[str, ...] = ()
    map_frontmatter_keys: Mapping[str, str] = MappingProxyType({})
    extra_skills_dirs: tuple[str, ...] = ()


@dataclass(frozen=True)
class HooksSpec:
    """Plug 2: optional host hook definitions and pure-data hook formatters."""

    entries: tuple[str, ...] = ()

    def session_start(self, nudge_line: str | None, stdin_text: str = '') -> dict[str, Any]:
        """Return pure hook JSON for SessionStart."""
        return {'systemMessage': nudge_line} if nudge_line else {}

    def subagent_note(self) -> dict[str, Any] | None:
        """Return pure hook JSON for a starting subagent, or None."""
        return None

    def subagent_bash(self, data: Any) -> dict[str, Any] | None:
        """Return pure hook JSON denying a subagent shell write, or None."""
        return None

    def start_notes(self, stage: str) -> tuple[str, ...]:
        """Return host-specific guidance lines printed by `worklog start`."""
        return ()

    def session_env(self, environ: Any) -> bool:
        """Write the host's session environment at SessionStart; True when something was written."""
        return False

    def hook_only_findings(self, environ: Any, home: Any, home_source: str, home_exported: bool,
                           data: Any) -> tuple[str, ...]:
        """Sentences for the upgrade notice that only the hook process can find; none by default."""
        return ()

    def keeps_backfill_line(self, stdin_text: str) -> bool:
        """Whether the nudge keeps the backfill line at this session start; true by default."""
        return True


@runtime_checkable
class TranscriptImporter(Protocol):
    """Plug 3: optional host transcript importer."""

    def list_sessions(self, root: Path) -> Iterable[tuple[str, Path, list[Path]]]:
        """Yield `(project_dir, main_path, subagent_paths)` descriptors under `root`."""
        ...

    def session_stamp(self, main: Path, subs: Sequence[Path]) -> dict[str, list[int]]:
        """Return a comparable file-modification stamp for one session without side effects."""
        ...

    def summarize(self, session_id: str, project_dir: str, main: Path, subs: Sequence[Path],
                  ticket_key: re.Pattern[str],
                  prompt_excerpts: str | None = None) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """Return `(row, prompts)` for one session without writing files or stdout."""
        ...

    def reviewer_reports(self, root: Path,
                         stamps: dict[str, list[int]] | None = None) -> tuple[list[dict[str, Any]], int]:
        """Return `(rows, skipped)`: for each core reviewer subagent transcript under `root`, its reports in
        file order, what places it, its `transcript` path and its `stamp`; a transcript whose stamp equals the
        one in `stamps` (path -> stamp of the last run) is not read; `skipped` counts transcripts that could
        not be read."""
        ...

    def session_runs(self, main: Path, subs: Sequence[Path]) -> dict[str, Any]:
        """Return the model and tool calls of one session as plain data, times in UTC epoch seconds: `calls` (model:
        `start`, `end`, `model`, `tokens`, list-price `dollars` or None) and `tools` (`start`, `end`, `name`) of the
        main window, and `agents`, each with its `id`, `type`, `reviewer`, `parent` id or None, first `message` and
        `runs` (`start`, `end`, `calls`, `tools`). A transcript that cannot be read raises OSError."""
        ...


@runtime_checkable
class ReplayRunner(Protocol):
    """Plug 5: optional headless runner for `bench replay` (populated in Phase 2)."""

    def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Return pure replay result data without stdout/exit side effects."""
        ...


@runtime_checkable
class Host(Protocol):
    """5-plug contract every AI runtime host satisfies (pure data/dicts, zero print or exit)."""

    name: str
    packaging: PackagingSpec | None
    hooks: HooksSpec | None
    transcript: TranscriptImporter | None
    capabilities: HostCapabilities
    role_defaults: Mapping[str, str]
    model_hint: str
    replay: ReplayRunner | None

    def valid_model(self, value: str) -> bool:
        """Return True when `value` is a valid model specification for this host."""
        ...

    def env_warnings(self, environ: Mapping[str, str]) -> tuple[str, ...]:
        """Return pure warning strings for overriding or limiting host environment variables."""
        ...


def valid_model_with_effort(value: str, efforts: tuple[str, ...]) -> bool:
    """Validate `<model>` or `<model> <effort>` against `efforts`."""
    words = value.split()
    return len(words) == 1 or (len(words) == 2 and words[1] in efforts)
