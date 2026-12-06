# ADR-0061: Records denied by a Bash sandbox are backfilled from transcripts, and agents work behind a fence card

Status: Proposed; partly supersedes ADR-0001 (backfill's status and seen mark live in home), ADR-0004 (the backfill line prints at every start until marked seen) and ADR-0026 (`measure` moves to a `startup|resume` group of its own) · Date: 2026-12-04 · Owner: VK · Revisit-by: 2027-03-04

Decision: under a Bash sandbox, a new `backfill` command, run by the `SessionStart` hook outside the sandbox, rebuilds the `worklog` rows and `observe` batches that sandboxed CLI calls failed to write, from the session transcripts; every other denied home access prints `run in your own terminal: <command>`; a `preflight` builds a fence card that working agents get in their briefs, and a blocked agent stops with `blocked:`.
Why: the sandbox makes home read-only for every Bash call, so each record the pipeline writes is lost today, and a close bundle that fails stops every ticket; a probe run (Linux, sandbox on) showed the transcript holds each denied call, its arguments and each observe batch in full.
Revisit: when Claude Code documents a plugin folder writable inside the sandbox, when the transcript format changes, when the macOS denial text is probed, or 2027-03-04.

## Context

Under the sandbox only the project folder and the temp folder are writable. A denied write in the CLI is an OSError, printed as `anomaly: [Errno 30] Read-only file system: '<path>'` with exit 2 (the CLI prints every OSError this way). It is not a `PermissionError`: Python raises that for errno 1 and 13 only. The data folder is also denied, and a sandboxed Bash call gets no `CLAUDE_PLUGIN_DATA`.

The build and review skills write their rows through the `build close` and `review close` bundles, which stop at the first failing step; `build close` runs `lens tally add` (data folder) before `worklog add`, so under the sandbox the row is never tried.

The probe run showed: an observe batch is the full `content` of one Write tool_use; a subagent's calls are in `<session>/subagents/agent-*.jsonl`, with the parent's session id, and a tool_result can appear twice there; the failed `observe apply` names the batch only in its `--file` argument.

## Decision

- **`backfill`** (`anomaly_loop/backfill.py`, reusing the transcript readers of `metrics.py`; it joins the Claude host tier when the ai-independent-core change lands) runs as an async handler in a second `SessionStart` group with matcher `startup|resume`, together with `measure`; neither waits for the other (`hooks/hooks.json`); the `startup` group keeps only the nudge. It reads the main transcript and every subagent file of each session.
- **A denied call** is a tool result with `is_error: true` whose last `anomaly:` line of the result, not counting the bundle stop line, is `anomaly: [Errno N]`, N = 1, 13 or 30, and no `work unit:` line. Calls match in both forms, `anomaly <cmd>` and `python "<root>/scripts/anomaly.py" <cmd>`.
- **Rows** come from denied `worklog add`, `build close` and `review close` calls: feature, ticket and mode from the arguments, session from `--session` else the entry's `sessionId`, `date` and `ended` from the entry's UTC timestamp in local time, no `started` and no `doc_bytes`. Each bundle call is its own row; bare `worklog add` retries collapse on feature + stage + ticket + session. Each row carries `call: <tool_use_id>`, and a rerun skips every id already in home. The first run stores a since time in the status (`since`); a denied call whose entry is older is never rebuilt (`denied_events` in `backfill.py`).
- **Observe batches** are the last Write to the `--file` path before a denied `observe apply`, applied through the same checks as `observe apply` (ADR-0003). Backfill trusts the `anomaly: [Errno N]` line in the session's own tool result, so a sandboxed session can have a validated batch or row written into home; this adds nothing beyond what a real denied call already gets rebuilt, and the checks of ADR-0003 still apply. The call id of each batch applied is kept in the status (`applied`); a later run does not apply that batch again.
- **Commits:** only the paths backfill wrote, when home is a git repository (ADR-0001's rule). Each run first commits the work-units file when an earlier run left it uncommitted, and the observe files of a batch whose commit failed (the status names them), and a stored commit failure clears only after that commit succeeds.
- **Status** (counts over every transcript on disk, the last run's failure, a seen mark, the since time and the applied batch ids) lives in one file in home, rewritten and committed only when it changes. The size, mtime and counts of each transcript at the last good run live in a separate file in the data folder, never committed (throwaway state, ADR-0001), so a run skips a transcript unchanged since then; with no data folder it reads every transcript. The nudge prints a line while records could not be rebuilt, counting only those not yet marked seen by `backfill --status`, and when a run failed; `backfill --status` prints the detail.
- **A close bundle stopped only by a denied write at `worklog add` or `lens tally add` is not a stop** (a denied write at `ticket result` or `ticket reviewed` still stops and asks)**:** the skill prints `record deferred to backfill: <bundle>` and goes on, since backfill rebuilds the lens tally too (next item).
- **The lens tally** of such a close is written by `backfill` to the data folder, from the denied call's `--item` arguments (`review close`) or `--model-pick-*` arguments (`build close`), through the owner function of `lens tally add`, with `call: <tool_use_id>` on each line (a `build close` pick whose `tally:` line is in the denied result is not rebuilt, and a `review close` stopped at `lens tally add` is read although its result holds `work unit:`); a rerun skips every id already in the tally file. Backfill then sums each such session as `lens tally sum` does and records the result in home's lens file as `observe apply` would (a larger total replaces the session's line, the same total writes nothing), so the counts reach home. Without a data folder nothing is written.
- **Every other denied home access** (`calibrate` actions with addenda, `assess record`, `profile set`, `upstream`, a denied seen mark) prints `run in your own terminal: cd <current folder> && <the exact command line>`, writes nothing more and exits 0; an argument, the current folder or a path holding `'` or `\` or a character that is not printable (other than a newline) is refused and keeps `anomaly:` and exit 2 (`denied.pasteable`). On native Windows (`sys.platform == 'win32'`) nothing is routed: an OSError of errno 1, 13 or 30 keeps `anomaly: <message>` and exit 2, since Windows has no sandbox and the route could only hide a real error such as a locked file (`denied.routed`). `upstream` probes the anomaly file and `INDEX.md` with `denied.require_writable` before it sends, so a denied home gets the terminal line and no send; it is the exception that exits 2 after a send, for a write that still fails (see "Denied writes" in `docs/reference.md`).
- **`preflight`** probes writes in home, project and temp, runs `--version` of `git`, `python3` and the `mr` and `ci` tools, and compares the repo's commands with readable deny rules as text (the settings scan's sources plus the console settings cache), printing `not checked` for a missing source. Outside a git repository it probes the current folder as the project and prints `not checked` for the repo commands. It never runs a repo command, saves nothing, and prints `sandbox: none` on native Windows. `conduct` runs it once and passes the card into runner briefs, and the runner into the `implement`, `fix`, `test-writer` and `ui-check` briefs (the runner never dispatches `survey`; `decide`, `research` and `tests` pass the card to it).
- **A blocked agent** returns `blocked: <command> — <reason>` with its work state; the runner relays it as `stop:`, naming both routes: run it in your own terminal, or ask your admins to allow it. No resume loop.

## Why

The transcript is written by Claude Code, not by a sandboxed command, so the content of a rebuilt batch cannot be planted from inside the sandbox past the checks of ADR-0003, which stay the boundary for it. One command reads both kinds of records in one scan. The `call:` id makes reruns safe even when the data folder is cleared. Status in home is the one place both a hook run and a sandboxed `--status` read, which the data folder is not.

## Alternatives rejected

- **Park files in a temp folder and move them later:** the hook and the CLI may not see the same temp folder, and it needs a second write path.
- **Park files in the project's `.anomaly/`:** `.anomaly/` is ignored only locally, so a cloned repo that tracks such files would deliver them; held as the fallback if the transcript stops carrying batches.
- **Resume a blocked agent:** under deny rules with no escape hatch most blocks are permanent, so a resume delays the same stop.
- **Status in the data folder:** a sandboxed Bash call resolves another data folder, so `--status` would read nothing and its seen mark would be denied.

## Accepted risks

- [ ] The transcript format is undocumented; a shape change can make backfill find no call and print nothing. Owner: VK · Revisit: 2027-03-04.
- [ ] A sandboxed session whose transcript is deleted before the next session start loses its records with no line. Owner: VK · Revisit: 2027-03-04.
- [ ] The same home holds only for the default home: a sandboxed Bash call falls back to `~/.claude/anomaly`, while the hook uses a configured `CLAUDE_PLUGIN_OPTION_HOME` (the ADR-0026 split). Owner: VK · Revisit: 2027-03-04.
- [ ] The macOS denial text is not probed; errno 1 is the expected match. Owner: VK · Revisit: 2026-12-11.
- [ ] The lens sum reads only the hook's data folder, while a sandboxed Bash call may use another one (see Context); a session whose own tally writes partly succeeded there gets a partial sum: refused as smaller and kept as `<session>#lens`, or recorded as a low first line. Owner: VK · Revisit: 2026-12-11.
- [ ] On Windows, the rewrite of the status file fails while another process holds it open, as ADR-0026 accepts for `metrics.jsonl`; no code. Owner: VK · Revisit: 2027-03-04.
- [ ] The console settings cache is undocumented, so the preflight's deny check is a hint. Owner: VK · Revisit: 2027-03-04.
- [ ] The hook writes data derived from sandboxed work outside the sandbox; the policy owners read this ADR before merge. Owner: VK · Revisit: 2026-12-11.
- [x] This change and the ai-independent-core change (ADR-0055) both edit `hooks.json`, `scans.py`, `nudge.py`, `upstream` and the pipeline skills; whichever merges second moves `backfill.py` into the Claude host tier, drops `upstream` from the terminal route and folds the two `SessionStart` groups. Owner: VK · Revisit: at the second merge. Closed 2026-12-06: the Claude logic of `backfill.py` moved to `hosts/claude/` at commit `ee20354e` (first move `382f5e12`).
- [ ] A denied call whose Bash call exits 0, and a denied call that shares its Bash result with a call that succeeded, are not rebuilt: backfill matches only `is_error: true` results with no `work unit:` line. Owner: VK · Revisit: 2026-12-11.

## Revisit

When Claude Code documents a sandbox-writable plugin folder (drop the rebuild), when the transcript format changes, after the macOS probe, or 2027-03-04.

## Sources

Main at 0012fd61, which this builds on, without the ai-independent-core change.
