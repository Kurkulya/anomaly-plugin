# ADR-0039: Metrics price tokens in list-price dollars per model and price part

Status: Proposed; extends ADR-0018 (its list-price model factors) · Date: 2026-10-24 · Owner: VK · Revisit-by: 2027-01-24

Decision: `measure` adds a `cost_usd` key to each session row: tokens priced at the API list price of their model and price part, with 5-minute and 1-hour cache writes apart, from one dated price table. `weighted` and every older key keep their meaning. Dollars are shown per merged ticket in `cost_line` and the digest, and are not an experiment metric.
Why: `weighted` prices a cache read at 0.1 of input, but Opus 5.5 and Sonnet 5.5 list 0.05 and Fable 5.1 0.025; it prices every cache write at 1.25, but the main session writes the 1-hour cache at 2; and it ignores the model, so an Opus token counts like a Sonnet token. The roadmap ranks levers by money second, so the yardstick must match the price list.
Revisit: when the price list changes, when the weekly `/usage` lines (4 or more) show dollars per plan percent drifting, or 2027-01-24.

## Context

`measure` reads `message.usage` and `message.model` per API call (`metrics.read_call`) and keeps tokens per model (`tokens[scope][model]`). It weights four token types with `WEIGHTS = {'input': 1, 'cache_write': 1.25, 'cache_read': 0.1, 'output': 5}` (`metrics.WEIGHTS`, since commit 46855e0) and reads only `cache_creation_input_tokens` for writes (`metrics.USAGE_FIELDS`). ADR-0018 added `MODEL_FACTORS` (haiku 0.05, sonnet 1, opus 2, fable 5), which are list-price ratios to Sonnet and are looked up by family word (`constants.MODEL_FACTORS`, commit 5e5c8ac). No code prices tokens in dollars. Transcripts carry the write split: the main session writes `ephemeral_1h_input_tokens`, subagents `ephemeral_5m_input_tokens`. ADR-0002 rejected dollar cost as an experiment yardstick, because on a seat plan cost is usage-limit pressure plus time.

## Decision

- One price table in `constants.py`, dated 2026-10-24, source https://platform.claude.com/docs/en/about-claude/pricing, USD per MTok (input, 5-minute write, 1-hour write, read, output): Opus 5.5 4 / 5 / 8 / 0.20 / 20; Sonnet 5.5 2 / 2.50 / 4 / 0.10 / 10; Haiku 5.5 0.10 / 0.125 / 0.20 / 0.01 / 0.50, and above 100K prompt tokens 0.50 / 0.625 / 1 / 0.05 / 2.50; Fable 5.1 10 / 12.50 / 20 / 0.25 / 50.
- A call finds its row by family and version in its model id (`claude-opus-5-5` → Opus 5.5), not by family word: older versions were priced differently. Sessions before 2026-10-07 used older ids, so their calls stay unpriced (a call is unpriced when its model id has no price row); every runner-era session uses a priced id.
- `cost_usd` per row: a total, and by agent, by model and by price part. A model id with no row adds nothing and is counted; a call with no write split is priced at the 5-minute rate and counted.
- Display only: `cost_line`, the digest, and the weekly `calibrate usage` check. No calibrate metric (ADR-0002 stands).
- Baseline on runner-era units (every `build` line of the unit started at or after the runner's merge to main, 2026-10-24 02:41 local time, not ADR-0034's date; a unit counts whole, with all its `build` lines), split into this repo and product repos, in list-price dollars and elapsed minutes per merged ticket (the rule and helpers of `worklog report`; the unit totals are summed, then divided by the summed merged tickets). Measured 2026-10-25 by a one-off, git-excluded script, run on a scratch copy of the home after `measure --full`, with the code of the judge branch (integration tip ed655ac; the merge commit is added with the implementing commits below):
  - This repo: 4 units, 10 merged tickets, 226.35 dollars and 233.0 elapsed minutes in total: 22.63 dollars and 23.3 minutes per merged ticket. Units range from 12.16 to 43.56 dollars and from 12.0 to 32.2 minutes per merged ticket (the two light-path units have one merged ticket each). With "unpriced" meaning a call whose model id has no price row: 0 unpriced calls; also 0 sessions with no `cost_usd` key and 0 sessions with no metrics row.
  - Product repos: 0 units. Twelve other checkouts held a `.anomaly` or `.scratch` folder; none of them holds a unit with a `build` line from 2026-10-23 on, so none reaches the cut. There is no product-repo baseline yet.
  - Left out: 1 unit still in progress when measured (the unit that implements this ADR). Listed apart, all not in the figures: 3 units with a `build` line before the cut (they started 2026-10-22 and 2026-10-23, before the runner existed on main), and 1 unit with no folder in any given repo (it is in a probe checkout). A `build` line with no start time is read by its date; a line dated on the cut's own day with no time counts as before the cut.
  - Limits: rows whose transcript is gone (176 of 496 in the scratch copy, all before 2026-10-23) keep their old keys and have no `cost_usd`; no unit of the baseline is affected.

## Why

List prices are the only published numbers for usage pressure (ADR-0018). Splitting the cache writes matters because the main session writes at 2x and subagents at 1.25x; the baseline shows their share of spend. Keeping `weighted` keeps every past verdict comparable (ADR-0013), so ADR-0002's risk on the unchecked `WEIGHTS` ratios stays open by design.

## Alternatives rejected

- Re-weighting `weighted` to 0.05 reads: breaks comparison with every past reading (ADR-0013).
- One write rate for all writes: misprices the main session, which writes the 1-hour cache.
- Dollars as an experiment metric: ADR-0002 rejected it; it stays a display number.

## Accepted risks

- [ ] A plan's real ratio may differ from list prices; the weekly `/usage` lines measure it. Owner: VK · revisit 2027-01-24.
- [ ] The price table goes stale silently when prices change. Owner: VK · revisit 2027-01-24.

## Revisit

When the price list changes, when 4 or more `/usage` lines exist, or 2027-01-24.

## Sources

Commit 5e5c8ac (model-weighted tokens per agent, ADR-0018); commit 46855e0 (`WEIGHTS` in `metrics.py`). Implementing commits: the ticket merges e04e750d, 7e52cd6a, ed655ac6 and 7ec06ddf; the merge of the finish fixes follows in the same merge request.
