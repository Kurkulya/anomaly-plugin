# ADR-0038: Conduct follows the parallel picks of `conduct next`

Status: Proposed; partly supersedes ADR-0035 (its size sentence, ADR-0035:17); partly superseded by [ADR-0109](0109-conduct-starts-a-ticket-when-its-blockers-are-merged.md) (the wave parts) and by [ADR-0110](0110-a-blocker-needs-a-reason-and-tickets-may-share-files.md) (the share-no-path rule) · Date: 2026-10-24 · Owner: VK · Revisit-by: 2027-01-24

Decision: `plugins/anomaly/skills/conduct/PARALLEL.md` step 1 no longer moves a `par` ticket to `seq` for its size. A `parallel` wave of `conduct next` runs its `par` tickets in parallel and its `seq` tickets after them, as given.
Why: the size rule had no data source, so the main window demoted picks on its own guess, and a wave that `conduct next` called parallel ran one ticket after the other.
Revisit: after the next three parallel waves, or 2027-01-24.

## Context

Conduct step 8 sends every `parallel` wave through the PARALLEL.md checklist (`plugins/anomaly/skills/conduct/SKILL.md:49`). Step 1 of the checklist restated the pick rule of `conduct next`, then added "Move a `par` ticket smaller than medium (ticket size) to `seq`." (`plugins/anomaly/skills/conduct/PARALLEL.md:5`). The rule came in with commit 02debdc as "medium or larger (size from the ticket)", but no ticket has a size line: the ticket shape lists none (`plugins/anomaly/docs/formats.md:75-93`), `ticket.py` parses none (`plugins/anomaly/anomaly_loop/ticket.py:229-269`) and `wave_step` says so (`plugins/anomaly/anomaly_loop/conduct.py:155`). ADR-0035:17 kept the rule as "a conduct judgement". In one run `conduct next` printed `mode: parallel` with two `par` tickets, and the main window then built them one after the other because one was "smaller than medium".

## Decision

- PARALLEL.md step 1 holds no rule that moves a `par` ticket to `seq`. The rest of the step stays: the checklist line per ticket, the share-no-path rule, the `look` tickets, and the run of the wave as a sequence when fewer than two tickets are `par`.
- Conduct runs the `par` and `seq` picks of `conduct next` as given. A tiny `par` ticket gets its own worktree and runner.
- **Partly supersedes ADR-0035**, only its sentence that the "medium or larger" rule stays a conduct judgement, since tickets carry no size line (ADR-0035:17). The rest of ADR-0035 stands.
- `docs/reference.md` no longer says conduct may move a `par` ticket to `seq` for its size. A skill-text check on step 1 (`plugins/anomaly/tests/test_cli.py`, `test_the_checklist_step_takes_its_par_and_seq_reasons_from_conduct_next`) fails when a sentence of step 1 moves a `par` ticket to `seq`.

## Why

A choice that code already made should not be made again in skill prose from a value nobody records. The size gave the main window nothing to read, so each wave was a guess, and the guess overruled `conduct next`, the part that can be tested.

## Alternatives rejected

- A `Size:` line written by slice and checked in code: for a small docs ticket beside a code ticket the result is the same as today, and it adds a new field in five places.
- A small `par` ticket built inline beside the runners: still a guess about size, and more build work in the main window.

## Accepted risks

- [ ] Tiny `par` tickets cost a runner start: a one-line docs ticket in a parallel wave gets its own worktree and runner (about 28K start tokens and one `command install`). Owner: VK · Revisit: after the next three parallel waves.

## Sources

- Commit 02debdc (the size rule came in with the conduct parallel path) and commit fa18f2a (the red test for PARALLEL.md step 1).
- `plugins/anomaly/skills/conduct/PARALLEL.md:5`, `plugins/anomaly/skills/conduct/SKILL.md:49`, `plugins/anomaly/docs/formats.md:75-93`, `plugins/anomaly/anomaly_loop/ticket.py:229-269`, `plugins/anomaly/anomaly_loop/conduct.py:155` and `docs/adr/0035-user-stops-decided-by-conduct-next.md:17` at fa18f2a.
