# ADR-0069: Anomaly names a session once, over any name it finds, from a printed line

Status: Proposed · Date: 2026-12-07 · Owner: VK · Revisit-by: 2027-03-07

Decision: each stage start prints `session name: <unit> · <stage>` (plus the ticket for build, and `from <NN>` once conduct picks its first wave), on every host, and saves nothing. On Claude a `UserPromptSubmit` hook reads its own session transcript, takes the first such line, and applies it as the session name on the user's next message, over whatever name the session has then: the desktop app's generated name and a name the user set by hand included. The only later write is conduct's start ticket, and it lands only while the session still shows anomaly's name.
Why: the desktop app writes a `custom-title` record for every session before any skill runs (the first words of the prompt, then a generated title about a turn later; 8 of 8 sampled transcripts on 2026-12-07), and a hand-set name writes the same record, so the hook cannot tell them apart; a rule that never overwrites would name almost no desktop session. A saved name cannot reach the hook, because under the Bash sandbox the data folder and home are denied to Bash calls (ADR-0061); the transcript holds every Bash call's output, as `backfill` already uses.
Revisit: when the manual desktop check shows the app writing its own title back over the applied name; when users report a lost hand-set name; when the transcript format changes (as for ADR-0061); or 2027-03-07.

## Context

A Claude Code hook sets the name by printing `hookSpecificOutput.sessionTitle`; this works only in `UserPromptSubmit` and `SessionStart`, and it writes the same `custom-title` transcript record as `/rename` (probe of 3 headless runs, 2026-12-07). The `UserPromptSubmit` input carries `transcript_path`, and `session_title` once the session has a name, anomaly's own applied name included (probe, 2026-12-07). Every pipeline skill runs `worklog start` first, so the unit and the stage are known at one point on every host. Conduct picks its first wave only after `worklog start`, so its start ticket comes from a second command, `worklog name`, which the conduct skill runs after that pick (`b77a63d8`).

## Decision

- The first name is the first `session name:` line in a Bash tool result of the session's own transcript; subagent transcripts are not read. A later stage's line never changes it.
- The wanted name is the first name, or the first name plus ` · from <NN>` when a later line is exactly that.
- The hook applies the wanted name when no `custom-title` record equals the first name (never applied, whatever name is there), or when the session still shows the first name (conduct adds its ticket). Otherwise it prints nothing, so a rename made after anomaly's name stays.
- `session_names: off` in the profile stops the printed line, and with it every write.

## Why

- One write per session follows from "the first stage names the session".
- The transcript's own `custom-title` records mark what was applied, so the hook keeps no state file.
- The printed line also serves hosts with no title hook, where the user names the session by hand.

## Alternatives rejected

- Write only when no name is present, or when it equals anomaly's own: desktop sessions would almost never get a name.
- `worklog start` saves the name to a file in the data folder or home for the hook: both are denied under the Bash sandbox.
- Save it in the checkout's `.anomaly/` folder, which the sandbox allows: per-session state in the repo folder, different per worktree.
- Parse the typed prompt: the interview argument is free text with no unit, and a model-started skill has no typed command.
- Refresh the name on each message (for example the tickets of the current wave): the name changes under the user; the user chose a start ticket that never goes stale.

## Accepted risks

- [ ] A name the user typed by hand before the first pipeline skill runs is replaced. Owner: VK · revisit 2027-03-07.
- [ ] The desktop app may write its generated title again after anomaly's name; the hook route was probed headless only, and a person checks the desktop list once. Owner: VK · revisit 2027-03-07.
- [ ] The name appears on the user's next message after the stage start, one turn late; a single-prompt run (`claude --bg`) gets its name only from `claude -n`. Owner: VK · revisit 2027-03-07.
- [ ] The hook reads the whole transcript on each user message (up to about 8 MB in this project on 2026-12-07), and the transcript format is not a documented contract. Owner: VK · revisit 2027-03-07.
- [ ] Skills that never run `worklog start` (assess, calibrate, measure, observe) give their sessions no name. Owner: VK · revisit 2027-03-07.

## Revisit

When the manual desktop check fails, when a lost hand-set name is reported, when the transcript format changes, or 2027-03-07.

## Sources

`b77a63d8` (main at specify); hook probes and transcript sample, 2026-12-07; ADR-0061.
