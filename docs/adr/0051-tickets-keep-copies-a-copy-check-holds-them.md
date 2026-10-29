# ADR-0051: Tickets keep their copies, and a copy check holds them to the source

Status: Proposed · Date: 2026-10-28 · Owner: VK · Revisit-by: 2027-01-28

Decision: the work-unit files keep the shapes of ADR-0011. A ticket still copies the `D-n`, `T-n` and `AC-n` blocks it needs. `ticket gate` and `frontier` compare each copied block of a startable ticket with its source: a missing source `Amended` line is a warning with a ready `ticket amend` fix that build runs; a changed main line is an error that stops the build for a hand fix after the user's yes.
Why: build passes the implementer only the ticket, never the spec (the "Pass only the ticket" rule of `plugins/anomaly/skills/build/BRIEFS.md` at dc698e1), so the copy is what the builder reads. Measured on 25 units: copied main lines almost never drift (1 of 695 D-n, 1 of 628 AC-n), but `Amended` lines go missing; 10 were provably missing at build start (3 D-n, 7 AC-n). A check fixes that gap without a new file shape.
Revisit: when the copy check fires on more than one ticket in five; when copied text pushes an actor over its ADR-0050 budget; or 2027-01-28.

## Context

A ticket is self-contained: slice copies every AC it covers verbatim and every `D-n` it needs, and build reads only the ticket. A later change to a decision is a dated `Amended` line under the item in `decisions.md` or `stories.md`. Nothing compared a ticket's copy with its source, so a ticket cut before an amend could be built from the old text. A decide run on 2026-10-28 (research, three stress lenses and claim checks) compared keeping this format with ID references expanded into briefs and with a structured store.

## Decision

- Kinds: `D-n` and `T-n` from `decisions.md`, `AC-n` from `stories.md`, as one fixed table; an `AC-n` copy is compared with its checkbox removed and its proof tag kept.
- A copied `Amended` line counts as present when its note text matches; the date is not compared, because `ticket amend` writes today's date.
- A ticket's own extra `Amended` lines are allowed. In-progress and done tickets and adhoc tickets are not checked.
- The fix for a missing line is the existing `ticket amend --after <id>`; `--after` also takes `T-n`.
- One helper in `ticket.py` finds a ticket's copied blocks, for the copy check and for the size warning that skips copied text.

## Why

- Copies are needed: the builder never opens the spec, by rule.
- The measured gap is in `Amended` lines, not in main lines, so a check aimed at them is enough.
- Every missing line was approved once at its source, so the fix runs without a second question; a changed main line is a changed decision, so it stops.

## Alternatives rejected

- IDs only in tickets, expanded into briefs by a CLI, with a fingerprint per cite: the implementer receives a ticket path and reads the file itself, so bare IDs would reach it unexpanded; about 40-50 files to change.
- Rewriting a decision in place with history in `log.md` and git: `.anomaly/` is git-excluded (ADR-0011), so the old text would be lost.
- A structured store (YAML or JSON) with generated Markdown views: no gain for the model, about 2 to 3 times the cost of the option above.
- Writing a source `Amended` line into every copying ticket at amend time: `ticket amend` across several tickets is not built (time-levers D-8).
- An `R-n` rules file for rules shared across units: the rules left for it already agree; an equality test over agent-file lines is an exact-wording pin (ADR-0049).
- Extending the subagent hook to chains and inline code: rejected by ADR-0022 until its revisit.

## Accepted risks

- [ ] A fixed copy shows the copy date, not the decision date, and two notes with the same text count as one. Owner: VK · revisit 2027-01-28.
- [ ] A typo fix in a source main line stops a wave. Owner: VK · revisit 2027-01-28.
- [ ] 230 missing `Amended` lines share their ticket's start day; with day-only dates it is unknown how many were stale at build start. Owner: VK · revisit 2027-01-28.

## Revisit

When the copy check fires on more than one ticket in five; when copied text pushes an actor over its ADR-0050 budget; or 2027-01-28.

## Sources

dc698e1 (main at specify).
