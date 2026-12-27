# ADR-0071: A started session gets its name at start, from `worklog name`

Status: Accepted; extends ADR-0069; partly superseded by [ADR-0108](0108-a-session-starts-on-a-yes-not-from-a-card.md) (conduct's chip as a starter) · Date: 2026-12-07 · Owner: VK · Revisit-by: 2027-03-07

Decision: the starters that open a session for the user (slice step 5, conduct's chip) run `worklog name` and pass the name as the new session's title at start. `worklog name <key> <stage>` prints the stage's own form, the one `worklog start` prints (build `<unit> · build · <NN>`, conduct `<unit> · conduct · from <NN>`, conduct with no `--ticket` `<unit> · conduct`), so one function owns the name parts. The session-name hook is not changed.
Why: the desktop app keeps a title a tool gave a session (its record's `titleSource: tool`, set by `start_session` or a chip title) and takes a title change from the CLI only for `titleSource: auto`. The hook of ADR-0069 writes a `custom-title` record that the app then ignores for a started session. The rule is the app's, not anomaly's; the only way to a right title there is to give it at start.
Revisit: when the desktop app changes how it takes a CLI title for a session with a tool-given title; or 2027-03-07.

## Context

ADR-0069 names a session from a printed `session name:` line through a `UserPromptSubmit` hook. A probe of the desktop app records on 2026-12-07 (84 records) found one session started by a tool with a title: its record said `titleSource: tool`, and the app title stayed the given title although the transcript's last `custom-title` was the hook's name. A session opened by hand had `titleSource: auto`; the app moved its first title to `previousTitles` and showed the hook's name. A time limit after the title was set and the resume path were tested as other causes and did not explain it. The probe covers two sessions and the app's own code was not read.

## Decision

- `worklog name <key> <stage> [--ticket <NN>]` builds the name with the same function as `worklog start`. `--ticket` is optional; given, it is two digits.
- Slice step 5 runs it before it proposes the new session (the first startable ticket as `<NN>`) and passes the name as the title. Conduct step 16 runs it for the chip, with the first entry of `conduct next`'s `tickets` as `--ticket`, or none when the action has none (`fresh_session`, `finish`).
- With `session_names` off, `worklog name` prints nothing and the starter keeps its own title.

## Why

- One owner for the name: a second copy of the rule in a skill would drift from `worklog start`.
- The starter is the one place that sees the title before the app records its source.

## Alternatives rejected

- Make the hook rename a started session: the app ignores the CLI title for it.
- Name only conduct's chip: slice step 5 starts the conduct or build session the same way and has the same gap.
- Let each starter build the name text itself: two copies of the rule.

## Accepted risks

- [ ] A session a person or Claude starts by hand with `start_session` outside these two starters keeps its given title. Owner: VK · revisit 2027-03-07.
- [ ] The app rule rests on two probed sessions; a person checks the title of a session started by slice and by the chip. Owner: VK · revisit 2027-03-07.

Amended 2026-12-27: the ADR about the `ANOMALY_HOME` export also had the number 0071 before; it is now [ADR-0119](0119-session-start-hook-exports-anomaly-home.md).
