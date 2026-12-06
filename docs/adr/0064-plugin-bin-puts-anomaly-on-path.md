# ADR-0064: The Claude plugin ships `bin/anomaly`, so skills call a bare `anomaly` after a marketplace-only install

Status: Proposed · Date: 2026-12-06 · Owner: VK · Revisit-by: 2027-03-06

Decision: the plugin ships `plugins/anomaly/bin/anomaly`, a `sh` script that runs `python "<its folder>/../scripts/anomaly.py" "$@"`; skill and agent text keeps the bare `anomaly <cmd>` form of ADR-0055, and nothing has to be installed on PATH besides `python`.
Why: the Claude Code docs say a plugin's top-level `bin/` executables are on the `PATH` of the Bash tool's shell while the plugin is enabled, and `${CLAUDE_PLUGIN_ROOT}` is not set in Bash commands, so `bin/` is the only neutral way a marketplace-only install reaches the CLI; the hooks already need `python`, so the script adds no new requirement.
Revisit: when Claude Code documents `bin/` under the Bash sandbox, when claude.ai or Cowork accept a plugin with `bin/`, when a second Claude-side install route lands, or 2027-03-06.

## Context

ADR-0055 makes skill text neutral: it calls `anomaly <cmd>`, and a standalone install gets that command from `pip install -e` (root `pyproject.toml`, `[project.scripts]`). A Claude marketplace install only copies the plugin folder, so before this decision a skill's call failed with "command not found" (the branch's `README.md:12` and `docs/setup.md:19` ask only for `python` on PATH). `main` at `v0.1.0` avoided this by writing `python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py"` in every SKILL.md.

Claude Code docs, read 2026-12-06:
- https://code.claude.com/docs/en/plugins/components.md, "Executables": `bin/` executables are "on the `PATH` of the Bash tool's shell while the plugin is enabled"; and "claude.ai and Cowork don't install a plugin that has a top-level `bin/` directory". The page says nothing about `bin/` under the Bash sandbox or for hooks.
- https://code.claude.com/docs/en/plugins/manifest-reference.md, "Environment variables": plugin variables "aren't present in the environment of commands Claude runs through the Bash tool".

## Decision

- `plugins/anomaly/bin/anomaly` is a POSIX `sh` script, executable in git, that finds its own folder and runs `python` on `../scripts/anomaly.py` with every argument unchanged.
- Hooks keep calling `${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py` directly: hook commands get that variable.
- The live install check of unit `p1-02-merge-core` proves the call with the Bash sandbox on and off.

## Why

- One neutral skill text for every host (ADR-0055) and one requirement (`python`) for the Claude install.
- A shell script, not a Python file with a `python3` shebang, so the Python name stays the one the hooks use.

## Alternatives rejected

- **Back to `python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py"` in skill text:** works today, but undoes ADR-0055's neutral text.
- **A Python `bin/anomaly` with a `#!/usr/bin/env python3` line:** adds `python3` as a second name to have on PATH.
- **Ask users to `pip install` the CLI:** a marketplace install would no longer be enough on its own (roadmap-2026-12 D-9).

## Consequences

- claude.ai and Cowork do not install the plugin at all.
- If the Bash sandbox drops `bin/` from PATH, every skill call fails there; the live install check runs with the sandbox on to catch it.
- On native Windows the Bash tool runs Git Bash, which runs the `sh` script; a sandboxed PowerShell command does not get `bin/` on PATH (plugins/components).

## Follow-ups

- [ ] Claude Code does not document `bin/` under the Bash sandbox; the live install check is the only proof. Owner: VK · Revisit: 2027-03-06.

## Sources

ADR-0055 (bare `anomaly <cmd>` in skill text); ADR-0061 (the Bash sandbox makes home read-only); the two Claude Code docs pages above, read 2026-12-06.
