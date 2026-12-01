# ADR-0057: Prompt excerpts are opt-in

Status: Proposed · Date: 2026-12-01 · Owner: VK · Revisit-by: 2027-03-01

Decision: `measure` keeps no prompt excerpt unless the profile sets `prompt_excerpts: on`; the default is `off`. When excerpts are on, `metrics.redact()` also removes the credential shapes that `privacy.py` refuses. The README states that `measure` reads the transcripts of every project.
Why: `measure` runs at every session start and copies the first 200 characters of each typed prompt, from every project, into the data folder for 30 days. That is a second copy of confidential work, also from projects that never use the plugin, and today's redaction misses short keys, names and phone numbers.
Revisit: when a user asks for the repeated-prompts section back by default, or 2027-03-01.

## Context

At commit `52982409`, the start hook runs `measure --quiet` (`plugins/anomaly/hooks/hooks.json:4-21`). `read_user` keeps `redact(text[:PROMPT_SOURCE_CHARS])[:PROMPT_CHARS]` per prompt (`plugins/anomaly/anomaly_loop/metrics.py:396`, `:411`). `redact()` (`plugins/anomaly/anomaly_loop/metrics.py:103-125`) catches 4 shapes only. The only reader is the digest's repeated-prompts tally (`plugins/anomaly/anomaly_loop/repeats.py:84-86`). ADR-0003:17 allows a redacted prompt cache in the data folder, so this ADR narrows when it is filled; it does not reverse ADR-0003. `privacy.py:28` imports `metrics`, so `metrics` cannot import `privacy` at module level.

## Decision

- New optional profile key `prompt_excerpts` (`on` | `off`, default `off`), in `OPTIONAL_KEYS` (`plugins/anomaly/anomaly_loop/profile.py:19`).
- Off: no excerpt is written. On: excerpts as today, with the `privacy.py` credential shapes removed too.
- The credential patterns (`CREDENTIAL`, `BEARER`) move to `metrics.py` and `privacy.py` reuses them (D-47).
- With excerpts off, `measure` empties the prompt cache, so excerpts kept earlier go at the next run.
- The README names the all-project scan and the opt-in key.

## Why

Opt-in removes the copy for every user who does not want the feature, at the cost of one profile line for the users who do. Stronger redaction alone would still copy names and project text by default.

## Alternatives rejected

- Keep excerpts on with stronger redaction: still a default copy of confidential text.
- Remove excerpts and the repeated-prompts section: loses a feature some users rely on.

## Accepted risks

- [ ] The repeated-prompts section is empty for every user who does not opt in — owner: VK, revisit 2027-03-01
- [ ] The all-project scan itself stays; only its stored excerpts change — owner: VK, revisit 2027-03-01

## Revisit

When a user asks for excerpts on by default, when a per-project exclude list is requested, or 2027-03-01.

## Sources

Commit `52982409` (code facts); `.anomaly/plugin-hardening/decisions.md` D-8, D-9, D-43, D-47.
