# ADR-0056: Outward steps stop for the user by default

Status: Proposed · Date: 2026-12-01 · Owner: VK · Revisit-by: 2027-03-01

Decision: a new user stop `outward_confirm`, default `ask`, guards every outward step. Before the first push of a unit, conduct and ship show the branch name and the commit subjects and wait for a yes; later pushes of the same unit do not stop. Before `mr put` and before `mr ready`, ship shows the exact MR title and body and waits for a yes. `outward_confirm: auto` skips all three stops.
Why: many teams require that a person sees the exact text before anything is posted on their behalf. Without the stop, conduct and pilot cannot be used under such a rule. The existing user-stop mechanism (ADR-0035) gives validation, `ports` output and an off switch for free.
Revisit: when pilot users report the stops as noise, or 2027-03-01.

## Context

At commit `52982409`, conduct pushes after each merge (`plugins/anomaly/skills/conduct/SKILL.md:54`), and ship pushes, opens the draft MR and marks it ready (`plugins/anomaly/skills/ship/SKILL.md:41`, `:42`, `:45`) with no step that shows the text first. An external security review of that commit (R2) named this as the one real conflict with an organisation's "show the content first" rule. User stops live in `USER_STOPS` (`plugins/anomaly/anomaly_loop/constants.py:270`) and are validated by `resolve_user_stops` (`plugins/anomaly/anomaly_loop/ports.py:338`). Conduct pushes before any MR body exists, so the first push cannot show a body.

## Decision

- `USER_STOPS` gains `('outward_confirm', 'ask')`.
- First push of a unit: show the branch and commit subjects, wait for a yes. Later pushes: no stop.
- `mr put` and `mr ready`: show the exact title and body, wait for a yes.
- `auto` skips every stop. A bench replay home must set it to `auto`, as for every stop (`require_auto_stops` in `plugins/anomaly/anomaly_loop/bench.py`).
- The CLI enforces the stop too: with `outward_confirm` at `ask`, `mr put` and `mr ready` refuse (exit 2, one `anomaly:` line that names `--confirmed`) unless the call carries `--confirmed`, which ship passes only after the user's yes. A `put` that only prints and a `ready` that writes only the `Ready:` line reach no tool and need no flag. At `auto` no flag is needed.

## Why

The default meets the strictest common rule out of the box; a user who does not need it turns it off with one profile line. One stop name covers the three steps, because they are one kind of action: something leaves the user's machine (term: outward step).

## Alternatives rejected

- A fixed stop in ship's text with no switch: blocks fast users and pilot runs for good.
- The same stop with default `auto`: users under the rule would break it until they find the key.
- A stop before every push: asks again after each merge for commits the user already approved in kind.

## Accepted risks

- [ ] A pilot-driven conduct run pauses up to 3 times per unit until the user sets `auto` — owner: VK, revisit 2027-03-01
- [ ] Later pushes of a unit add commits with no new yes — owner: VK, revisit 2027-03-01
- [ ] The first branch upload of a unit is guarded by skill text only: it sends only the branch, but the pushed branch is visible to repo readers and can start CI on the pushed code, and deleting the branch does not undo that; `mr put` and `mr ready` are CLI-gated with `--confirmed` — owner: VK, revisit 2027-03-01

## Revisit

When pilot users report the stops as noise, when a host offers its own approval step for pushes, or 2027-03-01.

## Sources

Commit `52982409` (code facts); `.anomaly/plugin-hardening/decisions.md` D-4, D-5, D-38, D-39.
