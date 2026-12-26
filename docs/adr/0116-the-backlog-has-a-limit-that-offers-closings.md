# ADR-0116: The backlog has a limit that offers closings and never refuses

Status: Proposed; extends ADR-0032 (problems seen more than once, and a second offer) and ADR-0004 (a new part of the weekly message) · Date: 2026-12-26 · Owner: VK · Revisit-by: 2027-03-26

Decision: the backlog should hold at most 150 active problems. Above that, `calibrate plan` offers the problems with the lowest score that are quiet for more than 14 days, and the weekly start message names the excess. A problem seen 2 or more times is offered as `stale` after more than 60 quiet days, whatever the size of the backlog. Nothing is refused and nothing closes without the user's yes.
Why: the backlog only grew. ADR-0032 offers only problems seen once, so a repeated problem that went quiet stayed forever.
Revisit: when more than one closed problem in five comes back within a month, when the backlog stays over the limit for four weeks, or 2027-03-26.

## Context

ADR-0032 offers problems seen once for closing after 21 quiet days. On 2026-12-26 one profile held 124 active problems and 60 active wins. 14 of the problems were seen 2 or more times and quiet for more than 60 days, and no rule offered them.

## Decision

- The limit counts active problems, not wins. A win needs no work, and ADR-0032 never offers wins, so they would fill the limit.
- A problem with an experiment that has no verdict yet is never offered.
- The status is `stale`, so the next sighting reopens the problem.

## Alternatives rejected

- Refusing new problems above the limit: fresh evidence is lost.
- Closing the lowest scores automatically: a real problem can close unseen.
- Offering repeated problems after 21 days: closes stronger evidence too early.
- Offering recent problems above the limit: a problem logged yesterday has a low score only because it had no time to repeat.
- Protecting problems for 21 days above the limit: only 14 of 124 could be offered, so the list would add almost nothing.

## Accepted risks

- [ ] The numbers 150, 60 and 14 are guesses, not measured values. Owner: VK · revisit 2027-03-26.
- [ ] Quiet days can mean that the plugin was used less. Counting sessions since the last sighting would remove this. Owner: VK · revisit 2027-03-26.
- [ ] The user can ignore the offer, so the backlog can stay over the limit. Owner: VK · revisit 2027-03-26.

## Sources

ADR-0002, ADR-0004, ADR-0032. User decisions, 2026-12-26. Implementing commits: to be added at this unit's merge.
