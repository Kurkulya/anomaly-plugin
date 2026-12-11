# ADR-0093: The review-economy levers ship on a failed replay and are judged on real runs

Status: Proposed; an exception to ADR-0040 for the fix rule of ADR-0091 and the size band of ADR-0092 · Date: 2026-12-11 · Owner: VK · Revisit-by: 2027-02-28

Decision: the fix rule (ADR-0091) and the size band (ADR-0092) merge although the A/B replay of the fix rule printed `fail` and the replay of the size band did not run. The fix rule is judged on real runs through one calibrate experiment declared before the merge; a `revert` verdict takes it off `main`. The size band is judged by ADR-0092's own Revisit triggers.
Why: the replay's one clean B run used 1 fix round where main used 3 and 4, and cost about 12% less, but took about 10% more whole-run minutes on a 2-ticket unit; the second B run stopped on a refused commit, so the replay holds one valid B sample. A further replay costs about an hour and $20 on a toy unit, while real units are larger and hold more Lows to hold.
Revisit: when the calibrate experiment ends `revert`, `inconclusive` or `unproven`; when ADR-0092's Revisit triggers fire; when a unit built with the fix rule hits `finish_cap`; or 2027-02-28.

## Context

ADR-0040 lets a lever land only after an A/B replay passes, and ADR-0090 judges these two levers on whole-run minutes. The replay of the fix rule (ticket 08 of the review-economy unit) ran conduct through the finish from 2 frozen tickets, twice per arm:

| Run | Whole-run minutes | Dollars | Hidden tests |
|---|---|---|---|
| A-1, main | 14.2 | 6.18 | 12 of 12 |
| A-2, main | 14.8 | 5.69 | 12 of 12 |
| B-1, fix rule | 15.9 | 5.25 | 12 of 12 |
| B-2, fix rule | 8.3 | 2.24 | 5 of 12 |

B-2 stopped at its second ticket because the permission classifier refused the implementer's commit, so its tests and its 2 Highs come from an unfinished run. The minutes condition fails on B-1 alone. The replay of the size band (ticket 09) did not run.

## Decision

- Both levers merge with the review-economy unit.
- Before the merge, `anomaly calibrate declare` records one experiment on the anomaly `fix-rounds-spawn-new-nits`, measured on build sessions, with the primary metric `weighted tokens` and the quality guard `late-catch sightings`, which the digest's quality alarm also watches (ADR-0054). After the merge, `anomaly calibrate fix` dates the change, and `anomaly calibrate verify` judges it at its check-by date.
- The experiment judges the fix rule only. The size band makes fewer, larger tickets, so a per-session number rises with it whatever its effect (ADR-0090); the band is judged by ADR-0092's Revisit triggers.
- A `revert` verdict takes the fix rule off `main` in one change: the `lows: at finish` input of conduct and build, the held rule of the review skill, the `held add` and `held close` commands and `held.md`, the Still open listing of held findings in `mr body`, the repeat loop of the finish's fix round and the `finish_cap` user stop. An `inconclusive` or `unproven` verdict keeps it and sends the decision to the user at the next calibrate.
- When ADR-0092's triggers take the band off, these go together: the band and the `Size:` line in slice, the plan reviewer's band rule, and the `Size:` warnings of `check slice`.
- The bench's `run_minutes` judge (ADR-0090) stays in every case.
- Tickets 08 and 09 of the unit close with this ADR as their waiver.

## Why

- The fix rule did what it was built for in the one clean B run: one fix round in place of three or four, and lower cost. Minutes rose because the finish's fix round paid back the time, which a 2-ticket unit with few Lows shows at its worst.
- A real unit has more tickets and more Lows per ticket, which is where holding them saves a round each.
- The experiment is declared before any real-run data, so its metric and guard cannot be picked after the fact.

## Alternatives rejected

- Take tickets 02 to 05 off the branch, as the ticket's gate said: the one clean B sample is too thin to remove a lever whose cost and fix-round effect point the other way.
- Rerun the replay for a second clean B run: about an hour and $20 more, on a unit too small to show the held-Low saving.
- Judge the replay on dollars in place of minutes: a pass rule changed after the result is the bias ADR-0040 guards against.
- One experiment for both levers: its per-session metric would lean toward `revert` for the band.

## Consequences

- Real-run data has no control arm; the size band lands in the same window and also moves per-session tokens, so the fix rule's verdict carries that confound.
- The bench's handling of a run that stops early (a `blocked:` or an account error) is not fixed here: such a run still counts as a sample.
