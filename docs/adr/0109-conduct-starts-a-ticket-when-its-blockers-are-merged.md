# ADR-0109: Conduct starts a ticket when its blockers are merged, with no waves

Status: Proposed; supersedes the wave parts of ADR-0035 and ADR-0038, and the wave and prep-branch parts of ADR-0062 · Date: 2026-12-22 · Owner: VK · Revisit-by: 2027-03-22

Decision: conduct has no waves. `conduct next` (schema 2) returns `start` with the tickets to start now, or `wait`; conduct names its running tickets with `--running`. At most `parallel_tickets` tickets run at once (default 4). Each ticket a runner builds has its own worktree; without runners one ticket at a time builds in the main window.
Why: a wave waits for its slowest ticket. In a simulation of 17 past units the change saves about 16% of build time together with ADR-0110, and a limit of 4 is as good as no limit.
Revisit: when the comparison over the next 3 units of 4 or more tickets shows less than 10% saved, or fix rounds or tokens per ticket rise by more than 10%; or 2027-03-22.

## Context

Conduct started a group of tickets, waited for all of them, then started the next group. The user stop `parallel_pick`, the wave report, the look check and the claim check were all tied to that group.

## Decision

- `start` takes ready tickets up to the free places, the longest chain of waiting tickets first, then the lower number.
- When a ticket stops with a question, running tickets finish and merge, and no ticket starts until the answer. A red CI run stops starts and merges, and conduct asks the owner at once.
- At the context limit the running tickets finish first, then a fresh session starts.
- The claim check runs per ticket, just before its start.
- The user stop `parallel_pick` goes away; an old line prints a warning.
- The way back is `parallel_tickets: 1`. No wave mode is kept.
- `progress --json` stays schema 1 and prints `wave: 0` (ADR-0025).

## Why

A start rule that looks at one ticket's own blockers needs no group. One design with a limit is less to test than two modes.

## Alternatives rejected

- Keep waves and only relax the file rule: about 11% saved in the same simulation, and the slowest ticket still holds the rest.
- Remove waves in a second unit, after proof: smaller risk; the owner chose one unit.
- An automatic drop of the limit after conflicts: the threshold would be a guess.

## Accepted risks

- [ ] The saving is simulated from tickets that were mostly built one after another. Owner: VK · revisit 2027-03-22.
- [ ] One question holds up tickets that have nothing to do with it. Owner: VK · revisit 2027-03-22.
- [ ] Each ticket pays for one worktree and one `command install`. Owner: VK · revisit 2027-03-22.

## Sources

- Main at `f318f4d7`: `plugins/anomaly/anomaly_loop/conduct.py` (`wave_step`, `step_object`), `plugins/anomaly/skills/conduct/`.
- Owner, 2026-12-22: the interview of unit `parallel-tickets`.
