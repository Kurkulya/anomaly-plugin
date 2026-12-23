# ADR-0095: A lever aimed at fewer review findings is judged on real runs, not on an A/B replay

Status: Proposed; an exception to ADR-0040 and ADR-0043 for findings levers; replaces neither · Date: 2026-12-17 · Owner: VK · Revisit-by: 2027-03-17

Decision: a findings lever is a change to skill, agent or brief text whose aim is fewer review findings, not fewer minutes or dollars. It merges with no A/B replay. Before the merge, its work unit's decisions name one metric and its baseline; the lever is judged on real runs against that number. Findings levers land one at a time, 1 to 2 weeks apart. Six units of 2026-12 are findings levers: the spec edge table, the implementer evidence lines, the fixable Low or Nit fixed at the ticket, known items for reviewers, the record of fixed findings, and the `Reuse:` ticket line.
Why: ADR-0040's pass rule needs each B run 15% below the A mean in elapsed minutes per merged ticket, and the replay starts from frozen tickets. It cannot see a change in findings, and it never runs `specify` or `slice`, where three of the six changes live. An audit of 432 held findings (Medium, Low and Nit) on 2026-12-17 gives each lever its group and its baseline.
Revisit: when two findings levers in a row end with "cannot tell"; when the replay gains a findings condition and can start before `specify`; or 2027-03-17.

## Context

ADR-0043 calls every change to "what a skill tells the model to do" a lever, and ADR-0040 merges a lever only on an A/B pass. Two exceptions exist: ADR-0048 (cost levers, a per-dispatch token metric) and ADR-0093 (the review-economy levers, judged on real runs after a failed replay). The audit of 2026-12-17 read 432 held findings of two service repositories and this plugin and grouped them by cause; one model did the grouping and nobody checked it twice.

| Group | Findings | Medium |
|---|---|---|
| Docs stale after a change | 57 | 3 |
| Test cannot fail, or is timing-based | 41 | 4 |
| Unstated behaviour chosen silently | 40 | 21 |
| Duplicated helper, constant or test setup | 37 | 4 |
| Name, comment or id no longer true | 36 | 0 |
| Failure path mis-mapped or swallowed | 26 | 9 |
| Unvalidated input | 24 | 8 |
| New branch or path with no test | 23 | 3 |
| Race, ordering, lifecycle | 21 | 10 |
| Unbounded or unthrottled work | 16 | 11 |
| Missing state or ownership guard | 12 | 5 |
| Missing index, constraint or unsafe migration | 11 | 5 |

## Decision

- A findings lever merges with no A/B replay.
- Its unit's `decisions.md` holds one decision that names the metric and the baseline, written before the merge.
- One findings lever lands at a time. The next one lands 1 to 2 weeks later, so each metric window holds one change.
- The metric of each unit:

| Unit | Metric | Baseline |
|---|---|---|
| spec edge table | Medium findings at first review per ticket; share of held lines in the unstated-behaviour and failure-path groups | 30 of 97 held Mediums in the unstated-behaviour and failure-path groups (21 + 9); 69 of 97 in the seven groups the edge table names |
| implementer evidence lines | Low and Nit findings per ticket in the groups duplicates, weak tests, no test for a new path, stale names and ids, unbounded work, failure paths; tickets with 2 or more fix rounds | 148 Low or Nit of 432 held findings, 0.34 per ticket over 431 tickets; 40% of 431 tickets |
| fixable Low or Nit fixed at the ticket | delta rounds per ticket; finish fix rounds per unit | 1.0 to 1.1 delta rounds per ticket |
| known items for reviewers | held lines per ticket; stale-doc share | 57 of 432 |
| record of fixed findings | repeats of one defect across the tickets of a unit | none; the audit holds examples only |
| `Reuse:` ticket line | share of held lines in the duplicates group | 37 of 432 |

## Why

A replay that cannot see the effect gives a `fail` or a `pass` that says nothing about the change. Real runs are noisy, but the finding counts per severity and round are already recorded on each lens line (ADR-0087), so the metric costs no new run.

## Alternatives rejected

- A replay with a new judge rule on findings: it needs a bench change first, costs about one hour per replay, and still cannot run the spec-stage changes.
- ADR-0040 as written: no findings lever could merge until the replay starts before `specify`.
- Landing the six changes together: one metric window would hold six changes.

## Accepted risks

- [ ] A window of 1 to 2 weeks holds few tickets, so some verdicts will be "cannot tell". Owner: VK · revisit 2027-03-17.
- [ ] The audit's groups are one model's judgement. Owner: VK · revisit 2027-03-17.
- [ ] The metrics are counted by hand from the lens lines and `held.md`; no command prints them. Owner: VK · revisit 2027-03-17.

## Outcome

The six levers landed within 2 days, not 1 to 2 weeks apart, so they got one verdict on 2026-12-23: cannot tell, all kept.
