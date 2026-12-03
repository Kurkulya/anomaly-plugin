# ADR-0060: Home writes from a sandbox drain through a hook, data rows only

Status: Proposed · Date: 2026-12-03 · Owner: VK · Revisit-by: 2027-03-03

Decision: when a sandboxed Bash call raises `PermissionError` on a write to `home`, `worklog add` and `observe apply` park one validated raw-input JSON file in a per-user temp folder (`<tempfile.gettempdir()>/anomaly-pending-<id>/`, where `<id>` is `str(os.getuid())` with mode `0700` on POSIX and sanitized `getpass.getuser()` on Windows; never inside a git repository). A `SessionStart` (`startup`) and `Stop` hook (timeout `10` s) running outside the sandbox checks POSIX folder ownership/mode, exits immediately when empty, and otherwise drains under `file_lock` — re-validating every payload (`worklog` schema or `observe.parse_batch` + ADR-0003), skipping already-written row IDs, writing without calling `git commit`, and unlinking each parked file. `addenda/`, `ideas/`, and `profile.md` are never auto-drained; `profile set` prints only the single validated `key: value` line (matching ADR-0058) on `PermissionError`. Users are never told to add `home` to `sandbox.filesystem.allowWrite`.
Why: `home` holds `<home>/addenda/` (loaded into Claude's instructions via CLI output, ADR-0023) and `<home>/profile.md` (tool and port config, ADR-0058). Adding `home` to `sandbox.filesystem.allowWrite` would let any sandboxed Bash command alter future instructions or tool selection. Using the per-user temp dir ensures a cloned repo cannot carry parked rows, while the hook's validation is the security boundary.
Revisit: before slicing (confirm `TMPDIR` match between sandboxed Bash and hook, and `${CLAUDE_PLUGIN_DATA}` write behaviour via probe), before merge (policy-owner review), or 2027-03-03.

## Context

At commit `0012fd61`, strict sandbox policies set `sandbox.enabled: true` and `allowUnsandboxedCommands: false`, allowing writes only inside the working directory and the per-user temp directory. Under that policy, `worklog add` (`plugins/anomaly/anomaly_loop/worklog.py:189`), `observe apply` (`plugins/anomaly/anomaly_loop/observe.py:338-348`), and `profile set` (`plugins/anomaly/anomaly_loop/profile_set.py:46`) fail with `PermissionError` on `~/.claude/anomaly`. `docs/setup.md:27-31` previously told users to add `<home>` to `sandbox.filesystem.allowWrite`, which opens `<home>/addenda/` (`plugins/anomaly/anomaly_loop/addenda.py:204`) to sandboxed writes. `conduct next` reads `<home>/work-units.jsonl` (`plugins/anomaly/anomaly_loop/conduct.py:270`) and returns `report_error` when no row exists for the unit.

## Decision

- **Pending folder:** `<tempfile.gettempdir()>/anomaly-pending-<id>/`, where `<id>` is `str(os.getuid())` with mode `0700` on POSIX, and sanitized `getpass.getuser()` on Windows (where POSIX owner/mode checks are skipped); never a hard-coded `/tmp` and never inside a git repository. Because any sandboxed command of the same user can write to the temp directory, the temp folder only prevents a cloned repo from carrying parked files in git; **validation in the drain hook is the security boundary**. On POSIX, the hook refuses the pending folder with one line unless it is not a symlink, is owned by the current uid, and has mode `0700`. Probe required before slicing: confirm sandboxed Bash and an out-of-sandbox hook resolve the same `tempfile.gettempdir()`.
- **Raw inputs only:** only `worklog add` rows and raw `observe apply` batch inputs are parked — never pre-computed files such as `INDEX.md` or `lenses.jsonl`. Each file has a unique filename (`<timestamp>-<pid>-<rand>.json`) whose stem serves as an idempotency ID so a crash between write and unlink never double-counts a row.
- **Drain hooks:** `SessionStart` (`startup`) and `Stop` in `plugins/anomaly/hooks/hooks.json` (timeout `10` s) run the drain command outside the sandbox. When the pending folder is missing or empty, `Stop` exits 0 immediately without importing heavy modules or taking `file_lock`. Otherwise it acquires `file_lock` (`plugins/anomaly/anomaly_loop/files.py:119`), rejects symlinks, re-validates every payload (`worklog` schema or `observe.parse_batch` + ADR-0003), skips IDs already recorded, appends worklog rows or runs `observe.apply_batch` (rebuilding `INDEX.md` and `lenses.jsonl` inside the hook) **without calling `git commit`**, and unlinks each file. On timeout, remaining rows stay parked and the next drain retries. Invalid files are refused without blocking sibling files. When `home` is a git repo, drained files stay uncommitted for the user to commit (keeping ADR-0001's rule that commands commit only paths they wrote).
- **Same-session continuity:** `worklog.read_report` merges parked `worklog` rows with `<home>/work-units.jsonl` (deduplicating by parked ID), so `conduct next` works mid-turn before `Stop` fires.
- **Hard boundary:** `addenda/`, `ideas/`, and `profile.md` are never written by the drain hook. `profile set <key> '<value>'` prints only the single validated `key: value` line (matching ADR-0058) plus the target `<home>/profile.md` path on `PermissionError`. `docs/setup.md` removes the `allowWrite` advice.
- **Throwaway `data` fallback:** on `PermissionError` writing to `data`, `worklog start` and `lens tally` fall back to `<tempfile.gettempdir()>/anomaly-data-<id>/`, subject to a live sandbox probe of `${CLAUDE_PLUGIN_DATA}`.

## Why

Staging in the per-user temp directory stops cloned repositories from carrying parked files and works across macOS, Linux, WSL2, and Windows. Checking POSIX folder ownership/mode blocks pre-creation attacks on shared hosts. Re-validating raw inputs inside the hook (never accepting pre-computed `INDEX.md`) enforces the exact same schema and ADR-0003 rules as direct writes. Skipping `git commit` in the hook keeps background hooks from spawning `git` outside the sandbox and respects ADR-0001. Fast-pathing empty `Stop` checks avoids per-turn overhead, and idempotency IDs + `10` s timeout make retries safe.

## Alternatives rejected

- Adding `~/.claude/anomaly` to `sandbox.filesystem.allowWrite`: lets sandboxed Bash write to `<home>/addenda/` and `<home>/profile.md`.
- Parking in `.anomaly/pending/` inside the repo: an out-of-sandbox `SessionStart` hook reading from `cwd` could ingest files committed in a cloned repository.
- Hard-coding `/tmp`: breaks native Windows and assumes an org-specific sandbox policy instead of `tempfile.gettempdir()`.
- Running `git commit` inside the drain hook: spawns `git` silently outside the sandbox at session start/stop.
- Draining on `PostToolUse` (Bash): spawns Python on every Bash call across the session.
- Adding a `userConfig` off switch to disable telemetry: adds a second plugin mode to maintain when park-and-move eliminates the error transparently.

## Accepted risks

- [ ] A hard crash or reboot before the `Stop` hook fires loses parked files still in the pending folder — owner: VK, revisit 2027-03-03
- [ ] `observe apply` batches contain free-text anomaly summaries that `calibrate` later reads into context; policy owners must confirm hook re-validation (`parse_batch` + ADR-0003) is acceptable before merge — owner: VK, revisit 2027-03-03
- [ ] If sandboxed Bash and an out-of-sandbox hook resolve different `TMPDIR` values on a host, the hook will not see parked files; gated on live probe before slicing — owner: VK, revisit 2027-03-03
- [ ] When `home` is a git repo, hook-drained writes stay uncommitted until the user commits them — owner: VK, revisit 2027-03-03

## Revisit

Before slicing (`TMPDIR` and `${CLAUDE_PLUGIN_DATA}` sandbox probes), before merge (policy-owner review), when Claude Code provides a sanctioned per-plugin durable write path from sandboxed Bash, or 2027-03-03.

## Sources

Commit `0012fd61` (code facts); `.anomaly/sandbox-support/decisions.md` D-1 to D-13, R-1, R-2.
