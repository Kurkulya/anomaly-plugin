# ADR-0098: The findings fixed at a ticket are recorded in `findings.md`, and later briefs of the unit carry them

Status: Proposed; a findings lever of ADR-0095; replaces none · Date: 2026-12-18 · Owner: VK · Revisit-by: 2027-03-17

Decision: after each fix round at a ticket, a delta round's fix included, build runs `anomaly finding add` once for each Medium, Low or Nit finding the round fixed; the command appends one line `- <ticket> · <severity> · <lens> · <path>:<line> — <problem>` to the unit's `findings.md`. The implementer, fixer and test-writer briefs carry the output of `anomaly finding list <unit> --limit 15` (Medium lines first, then the newest) as findings not to repeat, and leave the line out when there is none. The finish fix round writes no line.
Why: one defect comes back across the tickets of one unit (an unindexed lookup 11 times, work after the commit 4 times, in the audit of 2026-12-17), and no later brief sees what an earlier ticket's review fixed. Only `held.md` keeps a finding's text today, and a fixed Medium is never held. A fixed pick rule in the CLI can be tested; a model's pick cannot.
Revisit: when the metric of ADR-0095 for this lever (repeats of one defect across the tickets of a unit) ends "cannot tell" twice; when reviewer findings become checked records (roadmap row P3-02); or 2027-03-17.

## Context

`held add` writes `held.md`, the items that wait for the finish. It refuses a Medium of kind `fix` (`plugins/anomaly/anomaly_loop/held.py`, `run_add`), so a Medium fixed at its ticket leaves no text anywhere a later ticket's brief could read. The implementer and test-writer briefs (`plugins/anomaly/skills/build/BRIEFS.md`, `plugins/anomaly/skills/build/TEST-WRITER.md`) pass only the ticket, `seams.md` and (implementer only) `explore.md`.

## Decision

- `findings.md` lives in the unit folder and is written only by `finding add`. Severity is Medium, Low or Nit; ticket is two digits; a line already in the file is refused.
- `finding list --limit <n>` prints at most n lines: Medium lines first, newest first, then Low and Nit lines, newest first.
- Build's Review step runs `finding add`; under conduct the runner runs it, since it follows the same step.
- The briefs get one line: "Findings fixed in earlier tickets of this unit; do not repeat them: <the lines of `finding list`>."

## Why

- A new file, not `held.md`: `held.md` means "waits for the finish", and `mr ready` refuses a unit with an unended held line (ADR-0094). Fixed findings mixed into it would need an ending each and would change what the MR body lists.
- A CLI pick, not a model pick: the order and the cap are a rule a test can hold.
- No finish line: no later brief reads one, and `held.md` already records the finish's items.

## Alternatives rejected

- Reuse `held.md` with a new kind: it changes the meaning of every held line and the ready check.
- Let the brief filler pick lines from the review output: no test can hold a model's pick.
- Every severity: a Blocker or High fix is a rare design change that stays with the warm implementer (ADR-0097).

## Accepted risks

- [ ] One defect repeated many times can fill the 15 lines, because the CLI cannot tell that two lines mean the same thing. Owner: VK · revisit 2027-03-01 (roadmap row P3-02).
- [ ] The metric is counted by hand from `findings.md` and `held.md` (ADR-0095). Owner: VK · revisit 2027-03-17.
