# ADR-0071: The session-start hook exports ANOMALY_HOME to Bash calls

Status: Proposed · Date: 2026-12-07 · Owner: VK · Revisit-by: 2027-03-07

Decision: on Claude, the `nudge` hook appends `export ANOMALY_HOME=<shell-quoted option home>` to the file named by `CLAUDE_ENV_FILE` when the plugin `home` option is set and `ANOMALY_HOME` is not, so every later Bash call of the session resolves the same home as the hooks. Skill text keeps the bare `anomaly <cmd>` (ADR-0055). A person probes the route once before it ships in a release; if a sandboxed Bash call does not receive the export, the route is dropped and the upgrade notice tells each custom-home user to set `ANOMALY_HOME` by hand.
Why: Claude Code gives the plugin option to hook processes only (`CLAUDE_PLUGIN_OPTION_HOME`), so since v0.2.0 a custom home splits: hooks write to it, skills read `~/.claude/anomaly`. v0.1.0 avoided this by passing `--home '${user_config.home}'` in every skill line, which ADR-0055 removed. The hooks docs say `CLAUDE_ENV_FILE` "is available for SessionStart, Setup, CwdChanged, and FileChanged hooks" and "Each Bash command runs the file's contents as shell code before the command itself".
Revisit: when the probe fails; when Claude Code documents plugin options for Bash calls, or `CLAUDE_ENV_FILE` for plugin hooks or under the sandbox; or 2027-03-07.

## Context

At `b77a63d8`, `resolve_home` reads `--home`, `ANOMALY_HOME`, `CLAUDE_PLUGIN_OPTION_HOME`, then `~/.claude/anomaly` (`plugins/anomaly/anomaly_loop/paths.py`). Skills call a bare `anomaly <cmd>` with no `--home` (ADR-0055). The plugin manifest reference says plugin variables "aren't present in the environment of commands Claude runs through the Bash tool". The v0.2.0 CHANGELOG asks custom-home users to set `ANOMALY_HOME` in the settings `env` block by hand. The `nudge` hook already runs on `startup|resume`, outside the sandbox, without `async` (`plugins/anomaly/hooks/hooks.json`).

## Decision

- The export runs inside the existing `nudge` hook run, in the Claude host tier (`plugins/anomaly/anomaly_loop/hosts/claude/`); `hooks.json` gets no new handler.
- It writes nothing when `ANOMALY_HOME` is set, when the option is unset or an unfilled `${...}` placeholder, or when `CLAUDE_ENV_FILE` is unset. A failed write never stops the hook's output or its exit 0.
- The upgrade notice keeps a detect-only check of the split as the fallback for a failed probe or a write that fails: with no export written, the notice names the fix. It cannot see a route that stopped silently, since the hook still writes the export then.
- The probe is a step for a person: one session with a custom home option, then `echo "$ANOMALY_HOME"` in a sandboxed Bash call.

## Why

- It fixes every custom-home user with no manual step, and only Claude host code changes.
- The fallback keeps a user informed when the probe fails or the export cannot be written.

## Alternatives rejected

- Put `--home '${user_config.home}'` back in skill text: reopens ADR-0055's neutral skill bodies; on other hosts the placeholder stays unfilled.
- Detect only and keep the manual step: every custom-home user must edit settings by hand.
- Leave it to the v0.2.0 CHANGELOG note: users who never read it keep a split home.

## Accepted risks

- [ ] Plugin hooks getting `CLAUDE_ENV_FILE`, and sandboxed Bash calls running its exports, are not documented; the probe checks one machine (Linux, WSL) only. Owner: VK · revisit 2027-03-07.
- [ ] The env file is a Claude-only route that a Claude Code change could stop without a sign; the hook still writes the export then, so neither the notice nor `doctor` reports it, and the user meets an empty profile in skills again. Owner: VK · revisit 2027-03-07.

## Revisit

When the probe fails, when Claude Code documents plugin options or the env file for Bash calls under the sandbox, or 2027-03-07.

## Sources

`b77a63d8` (main at specify); ADR-0055, ADR-0061; `git show v0.1.0:plugins/anomaly/skills/measure/SKILL.md` (the `--home '${user_config.home}'` line); Claude Code hooks docs and plugin manifest reference, read 2026-12-07.
