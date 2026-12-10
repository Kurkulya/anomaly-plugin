# ADR-0066: Delta-round Lows and Nits are fixed, not left open

Status: Proposed; partly superseded by ADR-0091 (under conduct, a ticket's Lows and Nits wait for the finish) · Date: 2026-12-06 · Owner: VK · Revisit-by: 2027-03-06

Decision: a Low or Nit that a delta round finds is fixed when its fix needs no decision. The fix runs the touched tests and gets no further delta round. The same holds for the delta round after the finish's fix merge. `Open:` holds only items that need a decision, items kept open on purpose, and a delta round's new Medium outside the lines the fix round wrote.
Why: units ended with cheap Lows and Nits still open, because the rule sent each delta-round Low or Nit to `Open:` and only a unit with a finish fixed them, once. The user wants every cheap item fixed.
Revisit: when the fixes without a delta round bring new defects; or 2027-03-06.

## Context

`skills/review/delta-rounds.md` sent each new lower finding of a delta round to `Open:`, with no further round. Build fixed cheap Lows and Nits before the merge except those. The finish's fix round picked up ticket `Open:` items, but a Low or Nit its own delta round found went to `mr finish --open`. The rule existed to stop a loop: a fix gets a review, the review finds a nit, the nit gets a fix, and so on.

## Decision

- A delta round's new Low or Nit that needs no decision is fixed. The touched tests run. No further delta round follows, so the chain ends there.
- A delta round's new Medium outside the lines the fix round wrote stays on `Open:`, as before: a Medium fix is too large to skip review.
- Build's Review step fixes the cheap Lows and Nits of a delta round before the merge, like the others. That fix runs the touched tests and writes `Reviewed:` again on the new head; the "a delta round after any fix round" rule does not apply to it.
- The finish's step-18 implementer fixes the Lows and Nits its delta round finds on the same fix branch (`git switch`, not `-c`) and merges it again, before any `mr finish` call. Other open findings still go to `mr finish --open`.
- `Open:` holds only decision items, items kept open on purpose, and those Mediums.

## Why

- The loop stop moves from "leave it open" to "no review of the last fix". One extra fix round per chain costs less than an open list the user must read and clear.
- A cheap Low or Nit has a known fix by definition, so leaving it open saves no decision.

## Alternatives rejected

- Keep the rule and let only the finish fix them: a unit without a finish leaves them open, and the finish's own delta round leaves new ones.
- One more delta round on each last fix: the loop comes back.

## Accepted risks

- [ ] The last fix gets no review; a defect in it goes unseen until the cumulative or a later review. The touched tests run. Owner: VK · revisit 2027-03-06.
- [ ] In the finish, no review comes after the last fix: it ships with only the step 19 verify. Owner: VK · revisit 2027-03-06.
- [ ] The runner's files grow by the longer rule, within its byte budget (ADR-0050). Owner: VK · revisit 2027-03-06.

## Revisit

When the fixes without a delta round bring new defects; or 2027-03-06.

## Sources

User request, 2026-12-06.
