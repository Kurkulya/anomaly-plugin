# ADR-0029: Proof kinds pick a ticket's route

Status: Proposed; partly superseded by [ADR-0111](0111-a-ticket-branch-takes-in-the-tip-and-is-tested-before-it-merges.md) (the wave proof of `look` tickets) · Date: 2026-10-22 · Owner: VK · Revisit-by: 2027-01-22

Decision: every acceptance criterion names what proves it — `behaviour` (an automated test), `look` (a screenshot check), `measure` (a measured number) or `docs` (a review of a doc that is the deliverable) — and a ticket's route through `build` follows from the kinds of the criteria it covers. Red first applies only to `behaviour`; a ticket with no `behaviour` criterion has no red step and records a `Proof:` line instead, and a ticket with only `look` or `docs` criteria gets a combined-mode review. An untagged criterion counts as `behaviour`.
Why: one route for every kind of work made a 10-ticket UI unit take 8 hours: 305 build minutes, 15 fix rounds, 39 reviewer passes, and 441 test lines deleted later because tests pinned looks that changed. A test that pins a look breaks on each design change and proves nothing a screenshot does not; a look is judged by a person looking.
Revisit: when a `look` or `docs` tag hides a defect that a red test would have caught, when the late-catch guard of the workflow-routes experiment is worse, or 2027-01-22.

## Context

`build` ran one route for every ticket: a separate test-writer dispatch writes a red test, the implementer makes it green, ticket-mode review runs two reviewers, and `check pre-merge` requires a `Red:` line unless any `Red-changed:` reason exists. The only branch in that route was a docs-only diff, judged by the agent. A decision from the first pipeline design said "no tiny-logic exception to red first: the test writer always goes first"; it was never an ADR. Neither an AC line nor a ticket line carried a kind, and the `Tests:` line was free text that the CLI only checked for presence.

## Decision

- The AC line in `stories.md` carries the kind: `- AC-n [behaviour|look|measure|docs]: <criterion>`; tickets copy it. `check stories` refuses any other word.
- Red first, a separate test-writer dispatch and the red commit apply to `behaviour` criteria only.
- `ticket proof` writes `Proof: look <ui_check report path>` or `Proof: measure <command> = <value>`. `check pre-merge` accepts a ticket with no `Red:` line when it has a `Red-changed:` line, as before, or when it has no `behaviour` criterion and a `Proof:` line for each `look` and `measure` kind it uses. Every ticket with a `look` or `measure` criterion needs those `Proof:` lines, a `Red:` or `Red-changed:` line or not.
- The work unit gains a `.anomaly/<unit>/proof/` folder: the `ui_check` agent writes each look report there with the Write tool (`<NN>-look.md`, `wave-<n>-look.md`, `finish-look.md`) and copies the report's screenshots into `proof/<report stem>/` beside it, so a later session still has them.
- In a parallel wave, a look ticket merges with `Proof: look wave <n>`; only a passing wave `ui_check` report replaces it (a failing one starts a fix round and a new check), and conduct starts no next wave and `mr verified` refuses while one is open.
- A ticket with only `look` or `docs` criteria gets a combined-mode review; `risk` still adds security.
- `ui_check` compares a `look` criterion with the explore reference when there is one (ADR-0030); the user sees the final screenshots once, at the finish.
- The spec plan reviewer checks every tag: a non-`behaviour` tag on a criterion a test can fail on is High.
- This replaces the unnumbered first-design line "no tiny-logic exception to red first".

## Why

The baseline unit spent 130 minutes on red tests and first implementations and 122 minutes after the first review, most of it on look changes; 53% of the implementer's edits were docs and 5% were tests. Untagged criteria keep the old route, so no existing unit changes.

## Alternatives rejected

- Red DOM or screenshot tests for looks: they pin values that change with each design decision.
- The kind on the ticket's `Tests:` line, set by slice: the kind belongs to the claim, which is known at specify.
- No per-ticket review for look tickets: look tickets still had 2 and 3 High findings in the baseline unit.

## Accepted risks

- [ ] A behaviour criterion tagged `look` ships with no test; only the spec plan reviewer stands between them. Owner: VK · Revisit: 2027-01-22.
- [ ] Combined mode puts two checklists on one agent, which has missed feature findings before. Owner: VK · Revisit: 2027-01-22.

## Sources

- `b43a46e` (main at the time of writing: the route, the red check in `check pre-merge` and the review modes).
