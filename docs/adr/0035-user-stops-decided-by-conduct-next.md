# ADR-0035: User stops are `auto` or `ask`, and `conduct next` decides them in code

Status: Proposed; partly superseded by ADR-0036 (`conduct next` also returns the action `done`) and by ADR-0038 (no size rule) and by [ADR-0108](0108-a-session-starts-on-a-yes-not-from-a-card.md) (the fresh-session card) and by [ADR-0109](0109-conduct-starts-a-ticket-when-its-blockers-are-merged.md) (the wave parts) and by [ADR-0110](0110-a-blocker-needs-a-reason-and-tickets-may-share-files.md) (the shared-path check) · Date: 2026-10-23 · Owner: VK · Revisit-by: 2027-01-23

Decision: a `user_stops:` key in the profile or the repo override file sets six named stops to `auto` or `ask`: `parallel_pick`, `context_stop`, `last_ticket`, `observe_offer` and `amend_facts` default to `auto`, `high_cap` to `ask`; any other name is refused. A new subcommand `conduct next <unit> --json [--context <k>]` (`schema: 1`) returns the next action (`wave`, `fresh_session`, `ask_user`, `finish`) and decides the automatic stops in code. Each automatic choice writes `auto: <stop> → <choice>` to `log.md`, and the next stop report lists those lines. Past 300k tokens of context, conduct shows the fresh-session card at once.
Why: the user accepted 263 of 270 interview recommendations and said yes at every stop that only collected a yes; a run stopped at the end of waves 3, 4 and 5 for nothing else. A choice made in code can be tested; the same choice in skill prose drifts.
Revisit: when the user reverses more than one `auto:` line in ten, or 2027-01-23.

## Context

Conduct asked parallel or sequential before it applied the PARALLEL.md checklist, so the checklist could overrule the pick. Past 200k of context it asked whether to go on; the user usually went on, and one session ran to about 500k. Of 49 stops in the pipeline skills, 43 are real decisions (a scope change, a red tip, the ready gate) and stay `ask`. The planning stages keep every stop.

## Decision

- `conduct next` here returns `wave`, `fresh_session`, `ask_user` or `finish`; the action `done`, read from a `Ready:` line that `mr ready` writes, comes with the pilot (ADR-0036).
- The six names, their defaults and the refusal of other names live in the CLI; `ports` prints each with its value and source.
- `conduct next` reuses the readers of `progress` (ADR-0025). Its parallel check covers what code can see: touches that share a path and a `seams.md` owner edited by two tickets. The "medium or larger" rule stays a conduct judgement, since tickets carry no size line. The model passes its context estimate as `--context`, since no command measures context.
- Breaking: with no key, conduct no longer asks the parallel pick, the context question or the last-ticket question, writes fact-only Amended lines without a yes, and observe records without its table. Amended lines labelled `decision` no longer stop at each review's end under conduct; conduct asks them in one yes at its next real stop.

## Why

The `auto:` lines turn a synchronous yes into a list the user reviews later, and the count of reversed lines measures whether `auto` was right.

## Alternatives rejected

- Every stop settable: decision stops would be one setting away from silence.
- A fixed list in the skill text: no shape for another repository's needs.
- A full driver for every conduct step: too large a rewrite for one unit.

## Accepted risks

- [ ] During the change the skill text and `conduct next` describe the same choice; the skill defers to the CLI's `action`. Owner: VK · Revisit: 2027-01-23.
- [ ] Each idle pause past 200k rewrites up to 300k of cache. Owner: VK · Revisit: 2027-01-23.

## Sources

- `plugins/anomaly/skills/conduct/SKILL.md:48`, `:64`; `plugins/anomaly/skills/conduct/PARALLEL.md:5`; `plugins/anomaly/anomaly_loop/ticket.py:46` at 6a95e19.

Amended 2026-12-27: the user stops and their defaults are those of `USER_STOPS` (`plugins/anomaly/anomaly_loop/constants.py`), now eight, and `parallel_pick` is not one. `conduct next` prints `schema: 2` with the action `start`, `wait`, `ask_user`, `fresh_session`, `finish` or `done`, and the only user stop it decides is `context_stop`: at 300k tokens or more no ticket starts, and the fresh session waits for the running tickets that are not stopped. A shared path alone holds no ticket back: two tickets are held apart when both touch an owner file of one seam line, and a ticket with no `Touches:` path still runs only alone (`plugins/anomaly/anomaly_loop/conduct.py`).
