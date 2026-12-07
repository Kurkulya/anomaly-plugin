# ADR-0073: The nudge hook runs on clear and compact; the backfill line does not

Status: Proposed · Date: 2026-12-07 · Owner: VK · Revisit-by: 2027-03-07 · Partly supersedes ADR-0055 (its text says the session id is injected on `startup|resume`) and ADR-0071 (the `ANOMALY_HOME` export runs on `startup|resume`)

Decision: the `nudge` hook has its own `SessionStart` group with the matcher `startup|resume|clear|compact`; `measure` and `backfill` stay in a second group on `startup|resume`. On a `clear` or `compact` start the nudge leaves the backfill line out; the export, the session id, the upgrade notice and the weekly line stay.
Why: a person probe (ticket 04 of the smooth-upgrade unit, 2026-12-07) showed `ANOMALY_HOME` set after a start but empty after `/clear` in a sandboxed Bash call. `/clear` starts a new session with a new `CLAUDE_ENV_FILE`, and the `SessionStart` source `clear` did not match `startup|resume`, so the hook never wrote the export into the new file.
Revisit: when Claude Code keeps the env file across `/clear`, or gives Bash calls the plugin variables; or 2027-03-07.

## Context

The nudge hook did three jobs on `startup|resume`: the `ANOMALY_HOME` export (ADR-0071), the `anomaly session: <id>` context (ADR-0055) and the lines of the weekly nudge. It shared one group with `measure` and `backfill` (`plugins/anomaly/hooks/hooks.json`). The export lives in the env file of one session, so a session that `/clear` replaced lost it.

## Decision

- The nudge is a group of its own with the matcher `startup|resume|clear|compact`. `measure` and `backfill` keep `startup|resume` and run async.
- `run_nudge` in `plugins/anomaly/anomaly_loop/nudge.py` reads stdin once and asks the host hooks `keeps_backfill_line(stdin_text)` (`HooksSpec` in `plugins/anomaly/anomaly_loop/hosts/base.py`, true by default). The Claude override in `plugins/anomaly/anomaly_loop/hosts/claude/hooks.py` returns false for the sources `clear` and `compact`, and true for any other source, no source, empty stdin and bad JSON.
- The weekly marker and the last seen version marker are unchanged: they limit those lines to once per week and once per version, whatever the source.

## Why

- The backfill line is shown at every start until `backfill --status` is run. With `clear` and `compact` in the group it would repeat after each one inside one working session; the user saw it at the start already.
- The export must come back at each `clear`, because the Bash calls of the new session read the new env file only.

## Alternatives rejected

- Widening the whole group to `startup|resume|clear|compact`: `measure` and `backfill` would run again on every `/clear` and `compact`, for no new data.
- Keeping the backfill line on every source: a repeated line after each `/clear` and `compact`.
