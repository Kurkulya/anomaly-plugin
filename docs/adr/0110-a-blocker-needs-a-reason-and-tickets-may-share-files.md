# ADR-0110: A blocker needs a real reason, and parallel tickets may share files

Status: Proposed; supersedes the share-no-path rule of ADR-0038 and the shared-path check of ADR-0035 · Date: 2026-12-22 · Owner: VK · Revisit-by: 2027-03-22

Decision: each number in `Blocked by:` carries a reason in parentheses. The reason is another ticket's code, behaviour or measured result, or documenting its finished work; the same file is not a reason. Parallel tickets may list the same file; tickets that touch one `seams.md` helper still wait for each other. A ticket that needs only a format of another ticket copies the same decision line and has no blocker.
Why: blockers set the build time, not files. Of 206 past tickets 158 had a blocker, and in a hand check of 14 suspect blockers 8 had no real need. Of 96 independent past pairs that changed one file, 14 had a text conflict when replayed.
Revisit: when more than one merged ticket in four of a unit needs a conflict fix; or 2027-03-22.

## Context

Slice had no rule for when a blocker is allowed, and one unit of 13 tickets ran as one chain, partly because four fixes edited one test file. Conduct never ran two tickets that list one file together.

## Decision

- `check slice` refuses a blocker with no reason; the plan reviewer judges whether the reason is real.
- A shared format is one `D-n` line with one exact example, copied word for word (ADR-0051).
- When a shared format must change during a build, conduct amends every copy and tells the running agents. It asks the owner first when one of those tickets is already merged.

## Why

A text conflict is cheap to see and to fix. A second design of one helper is not, so the `seams.md` rule stays.

## Alternatives rejected

- A `Contract: 01` line that conduct checks: a new blocker state in the CLI for what a copied decision already does.
- Shared tests and docs only: fewer conflicts, less gain.
- A list of files that never run in parallel: a list to keep in each repository.

## Accepted risks

- [ ] A helper that is missing from `seams.md` is not protected. Owner: VK · revisit 2027-03-22.
- [ ] A dropped blocker that was real costs rework. Owner: VK · revisit 2027-03-22.

## Sources

- Main at `f318f4d7`: `plugins/anomaly/anomaly_loop/conduct.py` (`clash`), `plugins/anomaly/skills/slice/SKILL.md`.
- Replay and hand check of past units, 2026-12-22; owner, 2026-12-22: the interview of unit `parallel-tickets`.
