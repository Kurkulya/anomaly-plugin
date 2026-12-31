# ADR-0053: A guard rise shared with other experiments goes to the user

Status: Accepted; amends ADR-0009 (the guard step of its verdict order); its peer rule is superseded by ADR-0054 for `rework sightings` and `late-catch sightings` · Date: 2026-10-29 · Owner: VK

Decision: when an experiment's guard is worse and one or more other experiments outside its batch, of the same kind or of no kind, have a fix day from its fix day to today, `verify` does not revert on the guard. A rare-event primary whose anomaly came back still reverts, and so do worse active minutes or a worse primary. Otherwise the result is `inconclusive`, the reason names the first 2 peers, counts the rest and ends with `shared-guard rule, ADR-0053`, and the check date is set to today, so the user decides at once. `calibrate verify --again` judges a result that `verify` wrote once more.
Why: on 2026-10-29 the guard reverted 8 of 8 experiments fixed on 2026-10-21 with 0 recurrences, each with 19 peers; every build fix day from 2026-10-20 to 2026-10-24 reads the same rise, so it belongs to the period, not to one fix.
Revisit: when 3 shared `interrupts` decisions in a row go the same way.

## Context

ADR-0009 puts a worse guard first: it reverts before anything else. A category guard counts the
sightings of every anomaly of that category, so it reads the whole system. Experiments with the
same fix day and kind share both windows, so they get the same guard reading. The backlog starts
2026-09-22, so a sighting guard can be judged only from fix day 2026-10-20 on. Of the experiments
judged with such a fix day, 6 (fix day 2026-10-20) read `same`, and 8 (fix day 2026-10-21) read
`worse` on 2026-10-29: rework sightings 0.17 to 0.41 (n=169 and 39), late-catch sightings 0.38 to
0.69. Read with a made-up build fix day, rework sightings rose +110%, +139% and +214% for 10-20,
10-22 and 10-24, and late-catch sightings +66%, +98% and +134%: every one a real change for the
worse. The user kept the 8 code changes, but no command could undo the written reverts: a result
makes an experiment not due, and `decide` refuses while the numbers can judge.

## Decision

- **Peers** (`verdict.guard_peers`): experiments not in this batch, with a fix date from this fix
  day to today, of the same kind or with no kind on either side. One peer is enough.
- **Guard worse, no peer:** unchanged, `revert`.
- **Guard worse, with peers:** a rare-event primary with own sightings since the fix gives
  `revert`, and its reason says the guard also rose, shared; a count primary with worse time or a
  worse primary gives `revert` as before; otherwise `inconclusive` with the shared-guard reason.
  `verify` sets the check date to today, not 21 days out.
- **`verify --again`:** only for a result whose reason ends with a verify rule
  (`permutation test, ADR-0009`, `rare-event rule, ADR-0009`, `shared-guard rule, ADR-0053`). It
  clears the result and judges again. A non-revert result sets a reopened anomaly back to `fixed`
  when it has no sighting after its fix day. It refuses a `revert` of a fix that is an addenda line,
  because the revert removed that line.

## Why

- 8 of 8 reverted with 0 recurrences, and the same rise shows at every nearby fix day.
- More time does not separate experiments that share a window, so the check date is not moved
  out.
- A lone experiment keeps ADR-0009's quality floor.
- A recurrence and a worse primary are the experiment's own evidence, so they still revert.

## Alternatives rejected

- **A placebo fix day** (read the guard at the fix day minus k days as a control): before
  2026-10-20 the guard has no baseline, and a period rise shows at every nearby day.
- **The difference against the peers' readings**: peers on the same day have equal readings.
- **No guard for a rare-event primary**: drops the floor for a lone fix too.
- **Batching alone** (ADR-0031): one batch verdict still reverts all 8.
- **`decide` on a guard-only revert**: overrides without a new reading, and the old reason is
  lost.

## Accepted risks

- [ ] Fixes land on most days, so nearly every guard rise has peers, and the quality floor becomes
  a user decision most of the time. A period alarm in the digest may fit the sighting guard better.
  Owner: VK · revisit 2026-12-01.
- [ ] A kind-less peer, or one whose change cannot touch the guard's sessions, still counts as a
  peer. Owner: VK.
- [ ] Changes that are not experiments are never peers, so a lone experiment can still be reverted
  by a rise they caused. Owner: VK.
- [ ] A shared `inconclusive` counts as overdue for `declare`'s limit (ADR-0031) until the user
  decides. Owner: VK.

## Revisit

When 3 shared `interrupts` decisions in a row go the same way.

## Sources

`calibrate verify` of the 8 experiments on 2026-10-29 and a read-only re-run of `verdict.verdict`
on the same home; `verdict.judge`, `calibrate.run_verify`, `calibrate.run_decide` and
`trends.experiment_due` at 46b0fe0.

Amended 2026-12-27: the risk that most guard rises go to the user is gone for the sighting guards: the quality alarm of ADR-0054 watches them, and `verify` no longer judges them.
