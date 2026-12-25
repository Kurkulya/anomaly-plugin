# ADR-0114: An experiment can be judged on fix rounds per ticket

Status: Proposed; extends ADR-0002 (a new metric) and ADR-0009 (its sample and due rule for this metric only) · Date: 2026-12-25 · Owner: VK · Revisit-by: 2027-03-25

Decision: `fix rounds per ticket` is an experiment metric: the mean fix-round count of the merged tickets, typed at `build close` and stored in home. The permutation test shuffles whole work units, not tickets. An experiment on it is due after 40 counted tickets of 5 or more units, or at its check date, and needs 20 tickets and 5 units on each side. The reviewer benchmark score is no metric: it is a check before the merge of a change to reviewer or review text.
Why: in an analysis of the backlog in December 2026, 82 % of the unfixed problems were not seen again either, so a count of sightings cannot show that a fix worked. Nearly every ticket has a fix-round count, and fix rounds go with cost.
Revisit: after the first three verdicts on this metric; when a typed count is found wrong; when a change to reviewer text merges without the benchmark; or 2027-03-25.

## Context

ADR-0002 gives each experiment one metric. Most experiments used `sightings since the fix` and ended `unproven`. The fix-round count stood only on the ticket file, which `calibrate` does not read. ADR-0009 judges sessions, but one session can build many tickets, and the tickets of one unit are alike.

## Decision

- The count is the typed one, stored on the ticket's `build` line with its changed lines. A ticket without a count is left out and shown, never read as 0.
- Before: tickets merged in the 28 days before the fix day. After: tickets merged after it, of units that began after it. A unit is never split.
- The levels of ADR-0009 stay: chance alone at 10 % or less, and a change of 15 % or more.
- The share of tickets with 2 or more rounds and the median changed lines are shown beside the verdict and are not tested.
- A change to reviewer or review text runs the reviewer benchmark before its merge. Each set is compared with its last scored run from before the change. A set that loses more than 1 planted defect, or has no score, blocks the merge.

## Why

- The logged repeat reviews miss the last Low or Nit fix, which gets no repeat review by design. In 221 tickets the typed count was never below the logged one.
- In a simulation on 194 tickets of 36 units, 40 tickets after the fix showed a real 30 % cut 82 % of the time on the mean and 62 % on the share with 2 or more rounds.
- Weaker reviewers find less, so fix rounds would fall while quality drops. The benchmark sees that before the merge.

## Alternatives rejected

- Counting logged repeat reviews: misses rounds.
- A command that records each round: exact, but with no history to compare with.
- The benchmark score as a metric: 5 of 8 sets already score 100 %, so they cannot show a gain.
- The share with 2 or more rounds as the metric: at 40 tickets it sees the same 30 % cut 62 % of the time, against 82 % on the mean.
- Shuffling single tickets: treats alike tickets as independent, so chance looks smaller than it is.
- Correcting for ticket size: more rules for a shift the shown median already reveals.

## Accepted risks

- [ ] The model types the count; `build close` only warns when it is lower than the log. Owner: VK · revisit 2027-03-25.
- [ ] A real cut under about 30 % is often missed. Owner: VK · revisit 2027-03-25.
- [ ] The benchmark rule is text that a model can skip, and it does not cover build or spec text. Owner: VK · revisit 2027-03-25.
- [ ] A rule that limits fix rounds directly moves this metric by its own design. Owner: VK · revisit 2027-03-25.

## Revisit

After the first three verdicts on this metric, or 2027-03-25.

## Sources

ADR-0002, ADR-0009, ADR-0054. User decisions, 2026-12-25. Implementing commits: to be added at this unit's merge.
