# ADR-0097: Under conduct, a fixable Low or Nit is fixed at the ticket again, and a Medium fix round stays with the warm implementer

Status: Proposed; partly supersedes ADR-0091 (a ticket built under conduct no longer holds a Low or Nit whose fix needs no decision), ADR-0094 (the input `lows: at finish` is renamed `asks: at finish`; kind `fix` stays for look differences) and ADR-0048 (a fix round with a Medium open no longer goes to `anomaly:fix`); ADR-0066's rule holds under conduct again; a findings lever of ADR-0095 · Date: 2026-12-17 · Owner: VK · Revisit-by: 2027-03-17

Decision: under conduct, build fixes each Low and Nit whose fix needs no decision at the ticket, a delta round's included, as a standalone build does (ADR-0066). Only a Low, Nit or Medium whose fix needs a decision is recorded with `held add`, kind `ask`; none is asked at the ticket and a ticket's `Open:` stays `none`. The build input that turns this on is renamed from `lows: at finish` to `asks: at finish`. A fix round with a Blocker, High or Medium open stays with the ticket's warm implementer (a fresh implementer when `host subagent_resume = false`); only a fix round of Low and Nit findings alone goes to a fresh `anomaly:fix`.
Why: holding Lows and Nits for the finish did not lower delta rounds per ticket in 3 sources (before and after the hold, delta rounds per ticket went 0.98 to 1.09, 1.13 to 1.11 and 0.53 to 1.02, in 3 sources counted by the owner on 2026-12-17). The old input name said "lows wait", which is false after this change, and a name no longer true is an audit group of 36 findings (ADR-0095). A Medium fix usually adds logic, and the warm implementer knows the ticket and its own reasons. The calibrate experiment on `fix-rounds-spawn-new-nits` (declared 2026-12-11 for ADR-0091, check by 2027-01-01) ended with result: none: the owner cut the experiment short on 2026-12-17, before it was due (calibrate verify: not due), and merged this ADR without its verdict.
Revisit: when delta rounds per ticket rise above 1.1 over the units built after the merge; when finish fix rounds per unit rise against the units built under ADR-0091; or 2027-03-17.

## Context

ADR-0091 made a ticket built under conduct hold each Low and Nit whose fix needs no decision in `held.md`, to be fixed once at the finish. ADR-0094 gave each held line a kind, `fix` or `ask`, and turned every open item of a ticket into a held line. ADR-0093 shipped the hold on a failed replay and declared one calibrate experiment on `fix-rounds-spawn-new-nits`, with the primary metric weighted tokens of build sessions. `calibrate decide` writes no result until the experiment is due, by its check date or earlier by its session count (`run_decide` in `plugins/anomaly/anomaly_loop/calibrate.py`, `experiment_due` in `plugins/anomaly/anomaly_loop/trends.py`), and this change undoes the rule under test; the owner merged it on 2026-12-17 before the experiment was due.

Since ADR-0048 (2026-10-26), a fix round of only Medium, Low or Nit findings goes to a fresh `anomaly:fix`; only a round with a Blocker or High stays with the warm implementer.

## Decision

- With `asks: at finish`, a Low, Nit or Medium whose fix needs a decision is recorded with `held add`, kind `ask`, and none is asked at the ticket; every other Low and Nit is fixed at the ticket, a delta round's included.
- A delta round's new Low or Nit that needs no decision is fixed with the touched tests run and no further delta round (ADR-0066's bound stays).
- A met `look` report difference stays a held finding of kind `fix`, fixed at the finish, at the ticket and at the wave check: a later ticket can change the same screen, and the finish runs the look check again on the final tip.
- Flakes, the finish batch question, the `held close` endings, the `mr ready` refusal and the `open_items` stop stay as ADR-0094 set them.
- Conduct passes `asks: at finish` for each ticket of a unit with more than one ticket; the runner passes it to build.
- A fix round with a Medium open stays with the warm implementer, as a round with a Blocker or High does; only a round of Low and Nit findings alone goes to a fresh `anomaly:fix`; a Medium still open after 2 fix rounds stops at `high_cap`, as a Blocker or High does.
- The change is judged on real runs (ADR-0095) by delta rounds per ticket and finish fix rounds per unit; baseline 1.0 to 1.1 delta rounds per ticket.

## Why

- The hold aimed to save a fix round per ticket. The delta rounds per ticket did not fall, so the saving did not show, while the finish carries a larger fix and later tickets build on unfixed names (ADR-0091's first accepted risk).
- A fresh fixer of a Medium works from the finding text alone; the warm implementer wrote the code and knows why.

## Alternatives rejected

- Keep the hold until the experiment's verdict alone decides: the verdict measures weighted tokens, not delta rounds, and the owner merged before the verdict.
- Keep the old input name: it would say "lows wait" for a rule where only decision items wait.
- Land the warm Medium round in its own unit: a second metric window for a change the owner wants with this one.

## Accepted risks

- [ ] Each fix draws its own small findings again (29 sightings of `fix-rounds-spawn-new-nits`); ADR-0066's bound limits it to one fix with the touched tests. Owner: VK · revisit 2027-03-17.
- [ ] A warm Medium round costs more than a fresh `anomaly:fix` round (ADR-0048's baseline: a mean of 1,311,707 weighted tokens per warm round). Owner: VK · revisit 2027-03-17.
- [ ] The metric cannot tell the effect of the warm Medium round from the effect of fixing Lows at the ticket. Owner: VK · revisit 2027-03-17.
- [ ] ADR-0091, ADR-0093 and ADR-0094 keep the old input name in their text. Owner: VK · revisit 2027-03-17.
- [ ] ADR-0048's pass line, the mean weighted tokens per `anomaly:fix` dispatch, now counts only Low and Nit rounds, so it falls by routing alone; its revisit must not read that fall as the agent's gain. Owner: VK · revisit 2027-03-17.
- [ ] The user-stop key `high_cap` keeps its name, though it now also stops a Medium still open after 2 fix rounds; a rename would touch every profile. Owner: VK · revisit 2027-03-17.

## Revisit

When delta rounds per ticket rise above 1.1 over the units built after the merge; when finish fix rounds per unit rise against the units built under ADR-0091; or 2027-03-17.

## Sources

ADR-0048, ADR-0066, ADR-0091, ADR-0093, ADR-0094, ADR-0095. User decisions, 2026-12-17. Implementing commits: to be added at this unit's merge.
