# ADR-0046: A small behaviour diff gets a combined review

Status: Proposed; extends ADR-0029 (its combined-mode cases), replaces nothing; a measured lever under ADR-0047 · Date: 2026-10-26 · Owner: VK · Revisit-by: 2027-01-26

Decision: a `behaviour` ticket whose diff is up to 40 lines in up to 2 files, counting only source, config and script files (no docs or test files), gets a combined-mode review: one `anomaly:code` agent in combined mode; `risk` still adds security. Over either limit, a diff that is not docs-only gets ticket mode, `anomaly:code` and `anomaly:feature`. A docs-only diff of any size and a ticket whose acceptance criteria are all `look` or `docs` keep combined mode.
Why: a small diff does not need two separate reviewers; ADR-0047's direct measure and calendar guard check the miss rate.
Revisit: the manual check of ADR-0047 finds a Blocker or High that a small-diff ticket merged; a small-diff combined review misses a finding a later review catches; or 2027-01-26.

## Context

ADR-0029 gave a combined-mode review, one agent with both checklists, to a ticket with only `look` or `docs` criteria; the review skill also gave it to a docs-only diff. Every other `behaviour` ticket got two reviewers, `anomaly:code` and `anomaly:feature`, however small its diff. No helper counts changed lines by file kind (`changed_line_count` in `plugins/anomaly/anomaly_loop/gitrepo.py` has no file filter), so the size rule is skill text the review skill applies.

## Decision

- The review skill's mode rule: a `behaviour` ticket's diff of up to 40 lines in up to 2 files, counting only source, config and script files, gets combined mode; over 40 lines or 2 files, and not docs-only, it gets ticket mode.
- The docs-only rule wins: a docs-only diff gets combined mode at any size, and the 40 lines and 2 files never count docs or test files (user, 2026-10-26).
- `risk` adds security in both modes.
- ADR-0029's rule by acceptance-criterion kind stays: a ticket with only `look` or `docs` criteria keeps combined mode.
- Build's Review step names the small-diff case where it picks the mode.
- The change is a measured lever under ADR-0047: it merges on one reviewer fewer per small-diff ticket, with hidden tests and Blocker plus High not worse, and calibrate declares ADR-0047's ADR-0002 experiment after the merge (guard `late-catch sightings`); the person who runs the weekly calibrate runs the manual check that reverts on one Blocker or High found later in a small-diff ticket's code.

## Why

Two reviewers on a diff of a few lines read the same lines twice, so a small ticket pays for two reviewers. Docs and test files are left out of the count and the docs-only rule wins, so the review skill's existing combined-mode rule stays as it is.

## Alternatives rejected

- Keep two reviewers for every `behaviour` ticket: a small ticket keeps paying for two reviewers.
- Let the size limits override the docs-only rule: a large docs-only diff would get two reviewers, against the review skill's existing rule.

## Accepted risks

- [ ] Combined mode puts two checklists on one agent, which has missed feature findings before (ADR-0029); a small diff now takes that risk too. Owner: VK · revisit 2027-01-26.
- [ ] The skill text does not say how the 40 lines are counted (added plus removed, or the larger of the two). Owner: VK · revisit 2027-01-26.
- [ ] The reviewer count (ADR-0047) rests on one or two frozen tickets that met the limits. Owner: VK · revisit 2027-01-26.

## Revisit

The decision flips if ADR-0047's manual check finds a Blocker or High that a small-diff ticket merged, or if a small-diff combined review misses a finding that a later review catches. Or 2027-01-26.

## Sources

ADR-0029; ADR-0040; ADR-0047. Red test in cf26011; merge of ticket 04 in 3b7e927. Changed files: `plugins/anomaly/skills/review/SKILL.md` (Modes), `plugins/anomaly/skills/build/SKILL.md` (Review), `plugins/anomaly/agents/code.md`.
