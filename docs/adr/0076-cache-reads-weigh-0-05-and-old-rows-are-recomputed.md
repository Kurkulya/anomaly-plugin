# ADR-0076: Cache reads weigh 0.05 and old rows are recomputed

Status: Proposed · Date: 2026-12-07 · Owner: VK · Revisit-by: 2027-06-07

Decision: the cache-read weight of weighted tokens is 0.05, not 0.1 (`WEIGHTS` in `plugins/anomaly/anomaly_loop/hosts/claude/transcript.py`; the other three weights stay). `measure` recomputes every stored row written with the old weight from the token counts the row already stores: the row `weighted` and the `weighted` of each `tokens_by_skill` and `tokens_by_agent` bucket are computed again, and each value of `model_weighted_by_agent` is scaled by new weighted / old weighted of that agent's `tokens_by_agent` bucket. A row is on the old weight when its stored `weighted` equals the old formula over its stored token counts and differs from the new formula; no field marks the weight. A row on the new weight is left as it is, and a second run changes nothing.
Why: the price file `plugins/anomaly/anomaly_loop/data/prices.json` gives cache-read / input = 0.05 for Opus (0.20 / 4) and Sonnet (0.10 / 2), 0.1 for Haiku and 0.025 for Fable. Measured 2026-12-07: with 0.1 the weighted tokens of the stored rows were about 33 % too high in total (the median session 24 % too high in one home, 31 % in the other). Every usable stored row matched the old formula exactly (968 of 968), so an old row can be told from its counts and no marker field is needed.
Revisit: when a model family with another ratio holds a real share of the dollars, or 2027-06-07.

## Context

`weighted` is one number per session, per skill and per agent: the token counts times fixed price ratios (input = 1). Trends, `verify` and the digest compare it across days, so rows written on two formulas would show a step on the day of the change.

## Decision

- `WEIGHTS['cache_read']` becomes 0.05. The old value stays as a named constant beside it, used only to recognise old rows.
- Inside `measure`'s write of `metrics.jsonl`, an old-weight row gets its weighted values computed again from its stored counts. The rule that finds an old row needs the old and the new formula over the stored counts, nothing else.
- `model_weighted_by_agent` cannot be rebuilt from counts: a row stores no model per call. Each agent's value is scaled by new weighted / old weighted of that agent's bucket. Measured 2026-12-07 on 130 transcripts with 287 agent buckets, the scaled value equalled the true one on 264; 17 were off by 1 to 6.5 % (an agent that ran on two models in one session). The row total and each `tokens_by_skill` and `tokens_by_agent` bucket are exact.

## Why

Changing the constant alone would mean old rows keep 0.1 and new rows get 0.05: a false drop of about 33 % in every trend on the change day. Recomputing the old rows removes the step, and the counts they store are enough. A row already on the new weight is found by the same test, so a second run changes nothing.

## Alternatives rejected

- Change the constant only: a false drop of about 33 % in every trend on the change day.
- Per-model cache-read weights from the price file: more exact, but a larger design. Opus and Sonnet are about 99 % of the dollars, and both are at 0.05. A later ADR may do it.
- A marker field on each row for the weight: not needed, the stored counts tell the weight (968 of 968 usable rows matched).

## Accepted risks

- [ ] `model_weighted_by_agent` of a recomputed row is off by 1 to 6.5 % for an agent that ran on two models in one session (17 of 287 buckets in the measure). Owner: VK · revisit 2027-06-07.
- [ ] Haiku (0.1) and Fable (0.025) cache reads are weighed at 0.05 as well. Owner: VK · revisit 2027-06-07.

## Revisit

When a model family with another ratio holds a real share of the dollars, or 2027-06-07.

## Sources

ADR-0002; `plugins/anomaly/anomaly_loop/data/prices.json`. Implementing commits: to be added at this unit's merge.
