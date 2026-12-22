# ADR-0043: A plain change merges without an A/B replay

Status: Proposed; extends ADR-0040; partly superseded by ADR-0083 (the wait of a lever the replay cannot run); one unit is an exception by ADR-0090; one unit is an exception by ADR-0106 and ADR-0107 · Date: 2026-10-25 · Owner: VK · Revisit-by: 2027-01-24

Decision: a change is a pipeline lever under ADR-0040 when it changes what an agent decides, which agent runs, or what a skill tells the model to do. A change that keeps every agent's inputs and steps the same and only makes a command or a test faster is a plain change: it is proven by a direct timing or behaviour test and merges with no A/B replay. Plain changes and levers of one roadmap unit ship as separate work units, and the levers' unit replays against the base with the plain changes already merged.
Why: ADR-0040's words ("a change meant to make builds faster or cheaper") cover every item of roadmap unit U2, but its own accepted risk says 2 runs per arm cannot see effects under about 15%; a CLI import or test-fixture saving of seconds per ticket can never pass that rule, while a direct timing measures it exactly.
Revisit: after the first three A/B results, or 2027-01-24.

## Context

Roadmap unit U2 (time levers) mixes CLI speed (lazy command imports, an early exit in the subagent Bash hook), test speed (shared git fixtures), CLI traps and cleanup with flow changes (bundled commands that skills call, a fresh fixer, combined review for small diffs, targeted tests). ADR-0040 gates every lever on an A/B replay of frozen tickets; one comparison costs about 12 ticket builds plus 4 reviews. The frozen replay builds three tickets and runs one cumulative review, so it never reaches a conduct finish.

## Decision

- Lever: changes what an agent decides, which agent runs, or what a skill tells the model to do. It merges only on an A/B `pass` (ADR-0040).
- Plain change: keeps every agent's inputs and steps the same; proven by a `measure` AC (timing before and after) or a `behaviour` AC; merges with no replay. A skill edit that only exists to use a faster command is a lever.
- A unit with both ships them as two work units: the plain one first, then the levers' unit, whose snapshot A is the base after the plain merge.
- A lever the frozen replay cannot run (a finish step, the context stop) waits until the replay can run it.

## Why

The A/B spends its cost where it has power: on changes to the agents' flow, whose effect is large and noisy. A plain change has no flow effect to see, and its saving is measured directly with no noise of different work.

## Alternatives rejected

- One MR and one A/B over every U2 item: a failed result does not say which item caused it.
- One A/B per item: about six comparisons, most of them unable to see their item's effect.
- A plain change that also edits skill text to use the faster command: the edit changes what the model does, so it is a lever.

## Accepted risks

- [ ] "Keeps every agent's inputs and steps the same" is a judgment per change; a change sorted as plain by mistake merges unjudged. The calendar experiment of ADR-0002 still runs after its merge. Owner: VK · revisit 2027-01-24.
- [ ] Levers that the frozen replay cannot run (fresh session before the finish, docs pass beside the cumulative review, the real context size) wait with no owner unit until the replay can run a conduct finish. Owner: VK · revisit 2026-12-01.

## Revisit

After the first three A/B results, or 2027-01-24.

## Sources

ADR-0040; ADR-0002. ADR-0040 landed in 7622834 (Merge pull request #36, judge-replay). Implementing commits: to be added at this unit's merge.
