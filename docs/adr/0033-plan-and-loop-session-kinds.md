# ADR-0033: `plan` and `loop` session kinds

Status: Proposed · Date: 2026-10-23 · Owner: VK · Revisit-by: 2027-01-23

Decision: two session kinds join `build`, `research`, `config`, `debug` and `unknown`: `plan`, for a session that used interview, specify, slice or explore, and `loop`, for one that used calibrate, measure, observe or assess. The order is an override, then `build`, then `plan`, then `loop`, then `config`, else `unknown`. The two skill lists are core constants, since they name this plugin's own skills; as with `build_skills`, a bare name matches that skill from any plugin. `calibrate declare --kind` and observe's kind correction accept both.
Why: 73 sessions in 14 days were `unknown`; planning and loop sessions land there because only `build_skills` and the config folder set a kind.
Revisit: when `unknown` still holds more than a third of sessions a month after the change, or 2027-01-23.

## Context

A kind is worked out at read time, never stored. An earlier unit left a `plan` kind to a later unit, noting that a new kind touches trends, calibrate, profile and observe.

## Alternatives rejected

- Only `plan`: loop sessions would stay in `unknown`.
- No new kinds, with observe's correction by hand: it was used too rarely to matter.

## Accepted risks

- [ ] Trend lines split per kind, so an experiment declared on `unknown` or `config` loses the sessions that move to `plan` or `loop`; a check before the change found 0 of 42 experiment records in the anomaly home declared with kind `unknown` or `config` (2026-10-23). Owner: VK · Revisit: 2027-01-23.

## Sources

- `plugins/anomaly/anomaly_loop/trends.py:78-91`; `plugins/anomaly/anomaly_loop/constants.py:52-53`, `:161` at 6a95e19.
