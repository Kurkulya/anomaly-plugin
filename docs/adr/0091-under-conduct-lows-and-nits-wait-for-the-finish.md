# ADR-0091: Under conduct, Lows and Nits wait for the finish, and the finish repeats only for Medium and higher

Status: Accepted; partly supersedes ADR-0066 (a ticket built under conduct no longer fixes its cheap Lows and Nits; a new Medium of the finish's delta round is fixed, not left open); partly superseded by ADR-0094 (which open items are held, how a held line ends, and that `finish_cap` at `auto` no longer writes straight to the open list) and by ADR-0097 (a Low or Nit whose fix needs no decision is fixed at the ticket) · Date: 2026-12-10 · Owner: VK

Decision: a ticket of a unit with more than one ticket, built under conduct, fixes only Blocker, High and Medium findings. Each Low or Nit whose fix needs no decision becomes a held finding: one line in the unit's `held.md`, written by `anomaly held add`. The finish fixes the held findings once, together with the cumulative review's findings. The finish's fix round and delta round repeat while a round finds a Medium or higher, at most 2 extra rounds; then the `finish_cap` user stop decides. A standalone build, the light path and a one-ticket unit keep ADR-0066's rule.
Why: 62% of first-round findings are Low or Nit, and 68% of delta rounds raise a new finding, 77% of those Low or Nit. Each ticket paid a second fix round for them. The user also wants a unit to end with nothing open that was not accepted or asked.
Revisit: when held findings fixed at the finish bring new Medium or higher findings in more than a third of units; or when the finish hits `finish_cap` in more than one unit of five.

## Context

Build fixed each cheap Low and Nit on the ticket branch before the merge, a delta round's included (ADR-0066). A typical ticket ran a review, a fix round, a delta round, and a second fix round for the delta round's Lows and Nits. The finish ran one fix round and one delta round; a new Medium outside the fixed lines went to the MR's open list. No record held a finding with its severity for a later fix: a ticket's open items are one free-text line.

## Decision

- Conduct passes the runner the input `lows: at finish` for each ticket of a unit with more than one ticket, and the runner passes it to build. With that input, a fix round holds only Blocker, High and Medium findings. A Low or Nit whose fix needs no decision is recorded with `held add`, a delta round's included. One that needs a decision is still asked at the ticket.
- `held.md` is written only by the CLI, one line per finding: ticket, severity, lens, place, problem and fix. `held close` ends a line with `fixed <sha>`, `dropped: <reason>` or `open: <reason>`.
- The cumulative review gets the held findings as known items and raises one again only at Medium or higher.
- The first finish fix round gets both lists. The fixer checks each held finding against the code first and drops one that no longer applies. The first delta round reads the whole diff of that fix.
- The fix round and its delta round repeat while a round finds a Medium or higher, at most 2 extra rounds. A repeat round reads only the last fix. A delta round's Lows and Nits are fixed with the touched tests and get no new review, as ADR-0066 set it. The full verify runs once, after the last round.
- `finish_cap` is a user stop, default `ask`. At `auto` each remaining finding goes to the MR's open list, with a log line.
- The MR body lists a held finding that ends `open:` or has no ending under Still open.

## Why

- The saving is one fix round per ticket, and a smaller first fix gives the delta round less to find.
- A loop that stops only at zero findings needs about 3 rounds on average at a 68% rate of new findings. Most of those are Low or Nit, so a loop that repeats only for Medium and higher ends in about one extra round.

## Alternatives rejected

- Fix a Low when a fix round runs anyway and hold only the delta round's: it saves only the second fix round.
- Hold findings in the ticket's open text: one free line per ticket, no severity, and the MR body would list them as open.
- Repeat the finish until a round finds nothing, with or without a cap: every fix gets a review, at about 3 rounds on average and 6 or more in one unit of ten.

## Accepted risks

- [ ] A 10-ticket unit brings about 46 held findings to one fix round, and later tickets build on unfixed names. Owner: VK.
- [ ] The last Low or Nit fix of the finish ships without a review (carried over from ADR-0066). Owner: VK.
- [ ] The 68% and 77% come from per-ticket delta rounds, not finish rounds on a larger diff. Owner: VK.
- [ ] Fix rounds per ticket fall by rule, so the `model_pick` lens (ADR-0019) and ADR-0048's fix-round line do not compare across this merge. Owner: VK.

## Revisit

When held findings fixed at the finish bring new Medium or higher findings in more than a third of units; or when the finish hits `finish_cap` in more than one unit of five.

## Sources

ADR-0066, ADR-0028, ADR-0035, ADR-0040, ADR-0090. User decisions, 2026-12-10. Implementing commits: to be added at this unit's merge.
