# ADR-0047: A lever under the A/B floor merges on a direct measure and a calendar guard

Status: Proposed; extends ADR-0040 and ADR-0043, replaces neither; one exception in ADR-0117 (the merge and close side file) · Date: 2026-10-26 · Owner: VK · Revisit-by: 2027-01-26

Decision: a lever whose effect is under the A/B replay's 15% floor is a measured lever: it is judged by a direct measure declared before the merge and by an ADR-0002 calendar guard that calibrate declares after it. Two levers of roadmap unit U2 are measured levers: the bundled build and review commands, and the combined review for a small behaviour diff. For this unit this reopens the rule that its levers merge only on an A/B `pass`.
Why: in the replay the main window takes about 3 of 17-19 minutes per run, so a lever that cuts CLI calls cannot move elapsed time by 15%; two A/Bs failed on time while every lever fired.
Revisit: the manual check finds a Blocker or High that a small-diff ticket merged; after the first three measured levers; or 2027-01-26.

## Context

ADR-0040 merges a lever only on an A/B `pass`, which needs each B run 15% faster per merged ticket than the A mean; its own accepted risk says 2 runs per arm cannot see smaller effects. ADR-0043 took plain changes out of the A/B. The levers of U2 change what a skill tells the model to do, so they are levers, but their saving is in CLI calls and reviewer dispatches, a small part of a run's minutes. Two A/B replays of the levers on a frozen two-ticket set both printed `result: fail`: B was 9% faster in the first and slower in the second. Over the 6 complete runs (3 per arm), hidden tests were equal and B had fewer Blocker plus High findings; the 2 stopped runs are left out.

## Decision

- A measured lever names, before it merges, one direct measure of what it changes and the pass line for it, plus hidden tests and Blocker plus High not worse than without it.
- The bundles pass on 25% or more fewer CLI calls per ticket.
- The small-diff combined review passes on one reviewer fewer per small-diff ticket.
- After the merge, calibrate declares one ADR-0002 experiment: metric `active minutes per merged ticket`; guard `late-catch sightings`.
- One manual check sits outside that verdict: a Blocker or High found later in code that a small-diff ticket merged means revert. The person who runs the weekly calibrate runs this check. ADR-0002's verdict does not revert on one sighting, so the check is not part of it.
- A lever whose effect can reach 15% still needs an A/B `pass` (ADR-0040).

## Why

The A/B cannot see a saving of a few minutes in a 17-19 minute run, so it fails a lever that does what it claims. A direct count shows the saving exactly; the hidden tests and the Blocker plus High count show quality did not drop; the calendar guard and the manual check watch the one risk the count cannot see, a defect a lighter review let through.

## Alternatives rejected

- More A/B runs per arm: each run costs about 5-7 list-price dollars and 17-19 minutes, and the floor falls slowly with runs.
- Merging as a plain change (ADR-0043): these levers change which agents run, so they are not plain changes.
- Dropping the levers: the count shows the saving, and quality held in the runs.

## Accepted risks

- [ ] The evidence is post-hoc: the 8 A/B runs on file give it, of which 6 are complete (3 per arm, each of 2 merged tickets) and 2 stopped runs are left out. CLI calls per run fell from 45-50 (A: 45, 50, 48) to 30-32 (B: 30, 32, 30); per merged ticket the mean fell from 23.8 (A) to 15.3 (B), 36% fewer. Ticket 01 of the frozen set met the small-diff limits in all 3 B runs and got one reviewer (combined) against two in every A run. Hidden tests were 36/36 in all 6 complete runs; Blocker plus High averaged 1.33 for A and 0.67 for B. The pass lines were written after these runs. Owner: VK · revisit 2027-01-26.
- [ ] The reviewer count rests on ticket 01 in each B run and on ticket 02 in one, of a frozen two-ticket set. Owner: VK · revisit 2027-01-26.
- [ ] The calendar guard and the manual check need sightings that a later review links to a small-diff ticket's code; few small-diff tickets may merge before the revisit date. Owner: VK · revisit 2027-01-26.

## Revisit

The manual check finds a Blocker or High that a small-diff ticket merged; after the first three measured levers; or 2027-01-26.

## Sources

ADR-0002, ADR-0040, ADR-0043, ADR-0046. Implementing commits: the ticket merges c6eddf2 (the bundle commands), 71d8b59 (the skills call the bundles) and 3aab60d (the small-diff combined review); the finish merges 41304d2, 33e38ea and b13613d (docs, and a stopped close bundle is not run again).
