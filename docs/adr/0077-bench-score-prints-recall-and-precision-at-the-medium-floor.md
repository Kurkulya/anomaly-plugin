# ADR-0077: `bench score` prints recall and precision, both counted at the Medium floor

Status: Proposed · Date: 2026-12-08 · Owner: VK · Revisit-by: 2027-03-08

Decision: `bench score` prints two numbers for each run and for the median of the runs. Recall is the planted defects found, divided by the planted defects. Precision is the findings of Medium or higher that match a planted defect, divided by all findings of Medium or higher. Low and Nit findings count in neither. A run with no finding of Medium or higher has no precision (`n/a`). The match rule and the `false High` count do not change.
Why: at `f412ca09` `bench score` prints counts only, and a finding below High that matches nothing is not counted at all, so a reviewer that prints many wrong Mediums scores the same as one that prints none. Later comparisons of a reviewer prompt or model need one fixed way to count.
Revisit: when the first baseline of reviewer scores is recorded; when a repeat-run rule sets the number of runs; or 2027-03-08.

## Context

A reviewer agent is scored on a seeded-defect fixture: a small repository with planted defects and decoys, and a `defects.json` that lists their places. At `f412ca09`, `score_run` in `plugins/anomaly/anomaly_loop/bench.py` counts found, found at min severity, missed and false High. A defect is found when a finding of Medium or higher (`BENCH_FOUND_FLOOR`) matches it. A false High is a Blocker or High that matches no planted defect. A Medium, Low or Nit that matches nothing appears in no count.

The reviewer acceptance rate in the work-unit records says how many findings the user accepted, not how many defects the reviewer missed. So there is no measure of misses, and no measure of noise below High.

## Decision

- Recall of a run is found ÷ planted defects, with "found" as today.
- Precision of a run is t ÷ n. n is the number of the run's findings of Medium or higher. t is the number of those that match a planted defect.
- Two findings on one planted defect both count in t; the defect counts once in recall.
- A finding of Medium or higher on a decoy, or on nothing, counts in n only.
- A finding that matches the place of an `unverified` planted defect counts in t, also when the defect is not found because the finding is not marked unverified.
- A run with n = 0 prints `precision n/a (0 findings)`.
- The median block prints the median of the runs' recall values, and the median of precision over the runs that have one.
- A percentage is a whole number; a half rounds up; a median is taken before rounding.
- After the first run of a fixture, every finding of Medium or higher that matches no planted defect is read by hand. A real flaw is removed from the fixture text, so the fixture keeps one planted defect per defect class (ADR-0078).

## Why

- One floor for both numbers. "Found" already needs Medium or higher, so a finding that can raise recall is also a finding that can lower precision.
- Medium is the lowest severity that costs a fix round. A Nit on style is not noise of the same kind.
- The hand read keeps precision honest: a fixture can hold a real flaw that nobody planted, and a correct finding on it would count as wrong. Such a flaw is a fault of the fixture, so it is removed, not listed.

## Alternatives rejected

- Count every finding, Low and Nit too. Style Nits would pull precision down and hide the noise that costs a fix round.
- Count only Blocker and High. That is the `false High` count of today; wrong Mediums stay invisible.
- One pooled number for a lens with several fixtures. The feature modes test different rules, and a pooled number hides which mode got worse.

## Accepted risks

- Precision counts findings and recall counts defects, so the two fractions have different numerators. The run line prints `(<t> of <n> findings)` to show it.
- With about 10 planted defects, one missed defect moves recall by about 10 points. Repeat runs show how much it moves (see the Amended line below).
- Scores from before this change hold no recall or precision and cannot be compared.

Amended 2026-12-26: `bench run` does 3 runs by default. The median block adds the range (the lowest and the highest run) to the false High, recall and precision lines, and two pass lines over the k scored runs: pass@k, the planted defects found in at least one run, and pass^k, those found in every run.

## Sources

- `plugins/anomaly/anomaly_loop/bench.py` and `plugins/anomaly/anomaly_loop/constants.py` at `f412ca09` (`score_run`, `render`, `matches`, `BENCH_FOUND_FLOOR`, `BENCH_FALSE_HIGH`).
- ADR-0018 (a cheaper reviewer model must first pass a bench).
