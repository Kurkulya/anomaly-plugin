# ADR-0031: One experiment per calibrate batch, with a limit on overdue experiments

Status: Proposed; extends ADR-0002 · Date: 2026-10-23 · Owner: VK · Revisit-by: 2027-01-23

Decision: calibrate declares one experiment per batch of fixes: `calibrate declare` takes several `--signature` values and writes the same experiment block, with one `batch: <id>` field, into each anomaly; the verdict is computed once and written into every member. A member closed as `wontfix` or `stale` keeps its `batch` id in its file but leaves the batch: it is judged alone, the others go on without it, and its sightings after the fix still count for the batch verdict. `declare` refuses a new experiment while more than 10 experiments are past their check date with no verdict: a batch counts once, a switch-over is left out (its check date alone never makes it due), and an `inconclusive` experiment counts once its moved check date has come. `calibrate fix` refuses a fix commit that adds more lines than it removes in any plugin `SKILL.md`, unless `--budget` names the line removed or merged, or why none can go; the text is recorded with the fix.
Why: with one experiment per fix, 33 experiments were pending and none kept; most single fixes never reach enough sessions for a verdict, and nothing stopped the pile from growing. In 28 days the review skill took 32 commits, build 27 and conduct 25.
Revisit: when two batch verdicts in a row are `inconclusive`, when a batch hides a fix that made things worse, or 2027-01-23.

## Context

ADR-0002 makes every fix an experiment, declared first with one metric and one guard. The calibrate skill read that as one change per experiment. One unit (workflow-routes) already shipped all its decisions as one batch under one experiment. An experiment lives inside one anomaly file, and `declare` refused a second experiment only on the same anomaly.

## Decision

ADR-0002's declare-first rule, one metric and one guard stay. What changes is the unit an experiment covers: a batch, not one fix. The ticket `Metrics:` counts stay the per-fix evidence.

## Alternatives rejected

- One experiment per fix plus the limit only: the verdicts would still come too slowly.
- A lead anomaly that holds the experiment while the others point to it: two shapes of anomaly file for one fact.
- A monthly comparison of plugin versions: declared after the changes, against ADR-0002's declare-first rule.

## Accepted risks

- [ ] A fix that makes things worse hides inside the batch total. Owner: VK · Revisit: 2027-01-23.
- [ ] The rule budget rests on judgement; a "why none can go" can wave a rule through. Owner: VK · Revisit: 2027-01-23.

## Sources

- `docs/adr/0002-every-fix-is-an-experiment.md`; `plugins/anomaly/skills/calibrate/SKILL.md:207`; `plugins/anomaly/anomaly_loop/calibrate.py:367`; `plugins/anomaly/anomaly_loop/trends.py:370`, `:426` at a684584.
