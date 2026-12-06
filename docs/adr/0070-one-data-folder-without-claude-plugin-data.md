# ADR-0070: One data folder for every process, without CLAUDE_PLUGIN_DATA

Status: Proposed; partly supersedes ADR-0055 (the `CLAUDE_PLUGIN_DATA` step of decision 3, `paths.resolve_data`) · Date: 2026-12-07 · Owner: VK · Revisit-by: 2027-03-07

Decision: `paths.resolve_data` reads `--data`, then `ANOMALY_DATA`, then the OS cache folder; it no longer reads `CLAUDE_PLUGIN_DATA`. Files in the old plugin data folder stay where they are and are no longer read; nothing moves them.
Why: Claude Code sets `CLAUDE_PLUGIN_DATA` for hook processes but not for a skill's Bash calls, and since ADR-0055 no skill passes `--data`, so hooks (`nudge`, `measure`, `backfill`) and Bash calls (`worklog`, `lens tally`, `measure` from conduct) resolve two different folders. `measure` then runs on both sides, each with its own state (the lock is in home, so they share that). One folder for every process removes the split, and drops a Claude-only variable from core code.
Revisit: when Claude Code documents a plugin data folder that Bash calls get too (inside or outside a sandbox); or 2027-03-07.

## Context

At `b77a63d8`, `resolve_data` reads `--data`, `ANOMALY_DATA`, `CLAUDE_PLUGIN_DATA`, then the OS cache folder (`plugins/anomaly/anomaly_loop/paths.py`). The hook commands in `plugins/anomaly/hooks/hooks.json` pass no `--data`. Two Bash `env` probes in desktop sessions on 2026-12-06 and 2026-12-07 showed no `CLAUDE_PLUGIN_DATA`. Under the Bash sandbox the data folder is denied to Bash calls anyway (ADR-0061), and their records reach the plugin data folder only through the `backfill` hook. The 2026-12-06 Bash-side rows there came from an older installed copy whose skills still passed `--data "${CLAUDE_PLUGIN_DATA}"`. On 2026-12-07 the plugin data folder held `measure-state.json`, `nudge-week`, `backfill-transcripts.json`, `worklog-starts.jsonl`, `lens-tally.jsonl`, `lens-batch-*` files and a `cache` folder.

## Decision

- `resolve_data`: `--data`, then `ANOMALY_DATA`, then the OS cache folder; the "inside home" check stays.
- No migration: the old folder is left as it is.

## Why

- Readers and writers share `resolve_data` (its own module rule), and that holds only when every process sees the same inputs.
- `ANOMALY_DATA` stays as the one override a user sets for every process.

## Alternatives rejected

- Keep `CLAUDE_PLUGIN_DATA` and pass `--data` again in every skill line: ADR-0055 removed those lines on purpose, and the skill cannot know the folder under every host.
- Copy the state files once from the old folder: more code and a test for a path that runs once, to save one extra nudge and one fresh scan.
- Move the fix to its own unit: the user kept it here (2026-12-07).

## Accepted risks

- [ ] One-time cost: one extra weekly nudge, a fresh `measure` and `backfill` scan (both skip rows home already holds), open start rows and unsummed `lens-tally.jsonl` lines left in the old folder (a `worklog add` of such a stage prints its no-start warning once; backfill rebuilds lost tally lines from transcripts). Owner: VK · revisit 2027-03-07.
- [ ] Claude Code deletes the plugin data folder on uninstall (ADR-0001); the OS cache folder is not deleted then. Owner: VK · revisit 2027-03-07.

## Revisit

When Claude Code documents a data folder that Bash calls get, or 2027-03-07.

## Sources

`b77a63d8` (main at specify); ADR-0001, ADR-0055, ADR-0061; `env` probes of 2026-12-06 and 2026-12-07.
