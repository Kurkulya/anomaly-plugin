# ADR-0111: A ticket branch takes in the integration tip and is tested before it merges

Status: Proposed; supersedes the wave proof of `look` tickets in ADR-0029; adds to ADR-0088, whose single full verify per MR stands · Date: 2026-12-22 · Owner: VK · Revisit-by: 2027-03-22

Decision: at its merge turn a ticket whose branch lacks the integration tip merges the tip into the branch and runs the touched tests and the optional `command wide_tests` there; only a green branch merges. A clean merge of the tip keeps the ticket's review, because `check pre-merge` repeats the merge with git and compares the trees. A `look` ticket, and a behaviour ticket with UI ACs, get their UI check at the same moment.
Why: two branches can each pass their tests and break each other after a clean merge, and today nothing tests the merged code before the finish. In 4 past units the touched tests passed and the full run failed, so repo-wide tests join them.
Revisit: when a red finish run comes from two tickets that both passed this step; or 2027-03-22.

## Context

Build's Merge step ran no test on the merged code. Only a text conflict sent the tip into the ticket branch. `check pre-merge` demanded a review of the exact head, so any later merge commit would need a new review.

## Decision

- One ticket has the merge turn at a time, the lowest number first.
- `check pre-merge` accepts an older `Reviewed:` only when each later commit is a clean, unedited merge of the integration branch. The acceptance test is then compared at the reviewed commit. `Green:` still names the head.
- A conflict fix or a test fix gets a review round. After 2 failed tries conduct asks the owner.
- `Proof: look wave <n>` is no longer written; an open one in an old unit still blocks `mr verified`.

## Why

The integration branch gets no code that failed these tests, and a conflict and a clean merge take one path. GitHub's merge queue also tests a change on top of those ahead of it.

## Alternatives rejected

- Test after the merge and fix on top: the integration branch can be red while other tickets start from it.
- Test after the merge and revert: extra commits, and the ticket must be built on again.
- One gate at the end of the unit: a red run does not name the ticket, and published results for repair at the end are weak.
- A review of every tip merge: each parallel ticket pays for one more review.

## Accepted risks

- [ ] No reviewer reads how two clean changes work together before the cumulative review. Owner: VK · revisit 2027-03-22.
- [ ] A repository with no `wide_tests` runs the touched tests only. Owner: VK · revisit 2027-03-22.

## Sources

- Main at `f318f4d7`: `plugins/anomaly/anomaly_loop/check.py` (`pre_merge`, `acceptance_test_result`), `plugins/anomaly/skills/build/SKILL.md` (Merge).
- https://git-scm.com/docs/git-merge-tree; GitHub documentation, "Managing a merge queue"; https://arxiv.org/html/2611.00314.
- Owner, 2026-12-22: the interview of unit `parallel-tickets`.
