# ADR-0054: A sighting guard is a weekly alarm in the digest

Status: Proposed; amends the guard step of ADR-0002, ADR-0009 and ADR-0018, and supersedes ADR-0053's peer rule for `rework sightings` and `late-catch sightings` · Date: 2026-10-29 · Owner: VK · Revisit-by: 2026-12-15

Decision: `verify` no longer judges a guard that counts sightings of a category: it shows the reading and names the quality alarm. A new digest section reads each of those two categories per session kind that a recent experiment declares, the last 7 days against the 28 before, with the one-way guard test of ADR-0009 (10% per line) and at least 2 sightings. A firing line names the experiments of that kind, or of no kind, with a fix day in the last 14 days; the user picks which to revert, none included, and `calibrate decide --alarm` writes each revert whatever the experiment's result. `interrupts` stays a per-experiment guard under ADR-0053.
Why: a category guard reads the whole period. On 2026-10-29 it reverted 8 of 8 experiments with 0 recurrences, and the same rise reads at every build fix day from 2026-10-20 on; with 2 to 5 fixes landing a day, ADR-0053 sends nearly every rise to the user one experiment at a time. One weekly line asks once.
Revisit: after 4 weekly alarms have fired, or 2026-12-15.

## Context

ADR-0009 reads the guard around one fix day: the 28 days before against the days since. A category guard
(`verdict.category_sightings`) counts every sighting of the category from every anomaly, so its two windows hold
every other change of that time too. ADR-0053 stopped a worse guard from reverting when other experiments landed
in the window and sent it to the user; its first accepted risk came true at once: the 8 experiments of fix day
2026-10-21 each had 19 peers, and 36 experiments landed in the 14 days to 2026-10-29. Read as a period (build
sessions, last 7 days against the 28 before), rework sightings rose 0.17 to 0.39 per session (+129%, 6% of random
splits) and late-catch sightings 0.37 to 0.76 (+104%, 2%). Pooled over all session kinds neither rise was a real
change, and the digest's 14-against-14 trend windows read rework at +54% (16%), because their baseline already held
the rise. The sightings of those 7 days have 13 (rework) and 21 (late-catch) distinct free-text targets, so no rule
can match a rise to one fix.

## Decision

- **Watched guard.** `rework sightings` and `late-catch sightings` stay allowed guard names, and `declare` says
  they are watched by the alarm. In `verify` such a guard is read and shown as `(guard, watched by the quality
  alarm)` and never sets the result: no revert, no shared `inconclusive`, no `thin`, and a `keep` does not need it.
  The reason adds `the guard <name> is watched by the quality alarm, ADR-0054` before the ADR-0009 rule, so `verify
  --again` still reads the reason as one verify wrote.
- **Quality alarm.** A digest section right after the trends. The candidates are the experiments, one per batch,
  with a fix day in the last 14 days. For each of the two categories and each session kind a candidate declares:
  the sighting rate of the last 7 days against the 28 days before, one-way, 10% per line, a 15% floor and 5
  sessions a side. It fires on a real rise with 2 or more sightings in the last 7 days. A firing line names the
  candidates of that kind or of no kind, those guarded by this category first, then the earliest fix day. Lines
  that do not fire are folded, one line per reason; kinds with sessions but no candidate are listed as not tested.
- **Revert on an alarm.** `calibrate decide --alarm <category> --result revert` is allowed for an experiment that a
  firing line names, whatever its result, and writes into every batch member; the reason is `reverted by the user
  on the <guard> alarm (<kind>); it was <old result>; ADR-0054`. `--alarm` takes no other result.
- **Unchanged:** `interrupts` as a guard, with ADR-0053; the weekly nudge, which still counts only due experiments.

## Why

- The guard reads the period, so the period is where it is judged; one line a week replaces one question per
  experiment.
- 7 against 28 days uses the verdict's own baseline and the weekly calibrate, and it fired on 2026-10-29 where the
  14-day trend windows did not.
- Only kinds a candidate declares: 32 of the 36 experiments of the 14 days to 2026-10-29 were build and 4 had no
  kind, so 2 lines a week are tested instead of 6 to 8, and pooling all kinds hid the build rise (+53%, 20%).
- The alarm never reverts by itself, so a false alarm costs one question, and the level stays at 10%; 5% loses the
  2026-10-29 rework rise (5.2%).
- 14 days of candidates: a fix from the last days of the week before shows its effect in this week's sessions.
- ADR-0053 rejected `decide` on a guard-only revert because it overrides without a new reading and loses the old
  reason; the alarm line is the new reading, and the reason keeps the old result.

## Alternatives rejected

- **Keep ADR-0053 alone:** nearly every rise has peers, so the user decides one experiment at a time with the
  same reading each time.
- **The digest's 14-day trend windows:** read the 2026-10-29 rise within noise (+54%, 16%).
- **A change-point scan for the start of the rise:** about 20 tests at 10% a week, so false alarms multiply.
- **Every kind with sessions:** 6 to 8 lines a week at 10%, so about every second quiet week shows an alarm.
- **A stricter level (5%, or 10% split over the lines):** loses the 2026-10-29 rework rise, or both rises.
- **Matching a rise to a fix by target:** targets are free text; 13 rework sightings had 13 targets.
- **A firing alarm blocks `keep`:** brings back the per-experiment question this ADR removes.
- **Drop the sighting guards from the allowed guards:** breaks declared records and `declare`.

## Accepted risks

- [ ] A lone fix that harms one small skill no longer has a floor of its own: its rise may stay under the
  period's noise. Owner: VK · revisit 2026-12-15.
- [ ] A lasting rise enters the 28-day baseline after about 4 weeks, and the alarm goes quiet without a decision.
  Owner: VK · revisit 2026-12-15.
- [ ] With 2 lines tested at 10% each, about 1 quiet week in 5 may still show an alarm (a rough upper bound; the
  two categories read the same sessions). Owner: VK · revisit 2026-12-15.
- [ ] A rise in a kind that no recent experiment declares is not tested. Owner: VK · revisit 2026-12-15.
- [ ] With 2 to 5 fixes a day, a firing line names 30 or more experiments; picking among them is the user's
  judgement, not evidence. Owner: VK · revisit 2026-12-15.
- [ ] A real `keep` can be overwritten by a firing alarm and the user's pick alone. Owner: VK · revisit 2026-12-15.
- [ ] A primary metric that counts sightings of a category keeps its per-experiment verdict and the same period
  problem. Owner: VK · revisit 2026-12-15.

## Revisit

After 4 weekly alarms have fired, or 2026-12-15: did the user revert anything on an alarm, and did the rate fall
after it?

## Sources

Read-only probes of `trends.real_change` and `verdict.sighting_counts` on the real home on 2026-10-29 (digest days
2026-10-15, 2026-10-22, 2026-10-29; 7 against 28 and 14 against 14 windows; each session kind and all kinds);
`verdict.judge`, `verdict.verdict`, `calibrate.run_declare`, `calibrate.run_decide`, `calibrate.write_result`,
`trends.trends_section` and `nudge` at 6609f3a (merge of ADR-0053).
