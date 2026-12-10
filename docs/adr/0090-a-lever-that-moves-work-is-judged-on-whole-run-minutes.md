# ADR-0090: A lever that moves work or changes the ticket count is judged on whole-run minutes

Status: Proposed; extends ADR-0040, replaces nothing; for this unit an exception to ADR-0043 (a plain change and a lever in one work unit) · Date: 2026-12-10 · Owner: VK · Revisit-by: 2027-03-10

Decision: an A/B replay config may name the number its result is judged on. `judge: run_minutes` judges each run by the minutes from its start to its end; without the key the result is judged on elapsed minutes per merged ticket, as ADR-0040 set it. The 15% cut and every other pass condition stay. A lever that moves work out of the `build` stage or changes how many tickets a unit has is judged on `run_minutes`. The bench change and the two levers that need it ship as one work unit.
Why: elapsed minutes per merged ticket count only `build` lines and divide by merged tickets. A lever that moves fixes to the finish then looks faster for free, and a lever that makes fewer, larger tickets can never pass.
Revisit: after the first two results judged on `run_minutes`; when a run's start-to-end time proves too noisy to see a 15% cut; or 2027-03-10.

## Context

ADR-0040 merges a lever only on an A/B `pass`: each B run at least 15% below the A mean in elapsed minutes per merged ticket. That number is the span of a unit's `build` worklog lines divided by its merged tickets. Time in conduct's finish (the cumulative review, the finish fix branch, the full verify) is outside it. Each run record already holds the run's `start` and `end`, set right before and after the headless process, and no code reads them. ADR-0043 ships a plain change and a lever as separate work units, so that the levers' "before" arm already holds the plain change.

## Decision

- The A/B config key `judge` takes `ticket_minutes` (the default, ADR-0040's rule) or `run_minutes`. Any other value is refused.
- Each A/B run record holds `run_minutes`, the minutes from `start` to `end`, null when either is missing.
- With `judge: run_minutes`, `pass` needs each B run's `run_minutes` at least 15% below the mean of the A runs that have a value. Dollars at most 1.2x, hidden tests not fewer, Blocker plus High not more, and the cap rules do not change. No A value makes the result `void`; a B run with no value fails.
- A run judged on `run_minutes` runs its work to the end: a config that tests a finish rule runs conduct through the finish, and a config that tests a slice rule runs slice and then conduct through the finish.
- Exception to ADR-0043 for this unit: the bench change (a plain change) and the two levers it judges are tickets of one work unit, the bench change first. The operator's CLI judges a replay, and the snapshot under test is only the plugin folder of the headless run, so the judging code is in neither arm.

## Why

- A lever must be judged on a number that still sees the work it moves. The run's start-to-end time sees slice, every build, and the finish.
- The exception costs nothing real: ADR-0043's reason is that a plain change inside an arm changes what the arm does, and a judging change is in no arm.

## Alternatives rejected

- Keep minutes per merged ticket and show finish minutes beside it: the judged number would still leave out the moved fixes.
- A direct measure under ADR-0047: both levers can reach 15%, and ADR-0047 keeps the A/B for those.
- Three work units (bench, fix rule, size band): three pipelines for one idea; declined by the user.

## Accepted risks

- [ ] A whole-unit run is longer and costs more than a ticket replay; one comparison is 4 whole-unit runs. Owner: VK · revisit 2027-03-10.
- [ ] No replay had run conduct through its finish when this was written. Owner: VK · revisit 2027-03-10.
- [ ] Start-to-end time includes waits that are not work (a rate limit, a slow tool); 2 runs per arm may not separate that from a 15% cut. Owner: VK · revisit 2027-03-10.
- [ ] In one work unit, a lever that fails its A/B holds back the other until it is taken off the branch. Owner: VK · revisit 2027-03-10.

## Revisit

After the first two results judged on `run_minutes`; when start-to-end time proves too noisy; or 2027-03-10.

## Sources

ADR-0040, ADR-0043, ADR-0047. User decisions, 2026-12-10. Implementing commits: to be added at this unit's merge.
