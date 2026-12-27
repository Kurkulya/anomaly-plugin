# ADR-0036: A pilot session drives a unit's conduct sessions

Status: Superseded by ADR-0065 (the pilot session); the `done` action of `conduct next` and the `Ready:` line that `mr ready` writes stay in force; partly supersedes ADR-0017 (the writers of `mr.md`) and ADR-0035 (the four actions of `conduct next`) · Date: 2026-10-23 · Owner: VK

Decision: a new skill `anomaly:pilot`, started on the user's request in the desktop app, starts a conduct session for the unit with a wake on its turn end and runs `conduct next --json` at each wake. On `fresh_session` it clears the conduct session and sends it the kickoff text; on `ask_user` it waits while the user answers in the conduct session; on `done` it reports. A refused start or clear falls back to the fresh-session card; without session tools it says it needs the desktop app and stops. A shell recipe in the reference covers unattended runs with `claude --bg`, with no code.
Why: even with build runners, a large unit may pass the context line, and each fresh session needed one click and a copied kickoff text.
Revisit: when the app documents a limit on chained starts, or when build runners leave no unit with a context handoff for a month.

## Context

A probe in the desktop app showed: a session starts a child with no click on the user's turn; a wake on the child's turn end resumes the parent; `clear_session` on an idle child empties its context while the folder, model and settings stay; a message to the cleared child starts its turn; a second start from a turn the child's event woke succeeded. Not tested: a chain of three or more such starts, and `clear_session` in the default permission mode, where the app asks the user on every call. A live pilot run (ticket 05 probe, 2026-10-24) then showed that auto mode alone is not enough for a run with no clicks: the auto mode classifier blocked the clear, a pilot session that another session started could not start the conduct session, and the app refused to clear a session the user had open on screen. With the user typing `/anomaly:pilot <unit>` in the pilot session, an allow rule for `mcp__ccd_session_mgmt__clear_session` and the conduct session not on screen, the run made 1 clear, 1 resend and 0 clicks.

## Decision

- The pilot runs only `conduct next` and decides no stop itself; at a `finish`, or a frontier `ask_user` when only tickets that wait for a person are left, it reads the `ready` field of `conduct next` (below), never `mr.md`.
- `conduct next` gains the action `done`: `mr ready` writes `Ready: <tip sha> <branch>` into the unit's `mr.md`, and `done` is returned only while that branch exists with that sha as its tip. With no MR to mark ready (the `mr` port on its core default, or no `origin`), ship's ready step still runs `mr ready`, which writes the line without calling an MR tool, so `done` comes only after ship there too; `done` is also checked when the only tickets left wait for a person.
- The term is **pilot**, not conductor, which reads too close to the stage `conduct`.
- A recorded `fresh_session`: conduct's step 15, at a `fresh_session`, writes `log add` `fresh session` after the one yes for held `decision` lines, just before step 16's card, so the pilot never clears a session with an open question. `conduct next` without `--context` returns `fresh_session` when the unit's newest `log.md` line is that line, with the line's time in a field `at`; with `--context` it ignores the line. The pilot clears and re-sends at most once per `at`: a repeated `at` means conduct stopped again before any new log line, so the pilot reports that and waits for the next wake, and never clears twice. The pilot runs `conduct next` once before the start: `done` there means it reports that the unit is already done and ends, with no session started; `finish` or `ask_user` with `ready: stale` (the `Ready:` line's branch is gone, or its tip has moved past the `Ready:` sha) means it reports that and ends, with no session started; on any other action the session starts, and an `at` it returned counts as already seen, so the first wake never clears a session over an earlier run's line. The pilot runs `conduct next` with no context figure, and no session tool reports another session's tokens, so without the line it would never see `fresh_session`.
- The kickoff text: the pilot starts and re-sends `/anomaly:conduct <unit> pilot`, and conduct rebuilds its state from the unit's files; no file holds a filled `KICKOFF.md` text. With the argument `pilot`, conduct's step 16 prints the kickoff text as plain text with no chip, so no click can start a second conduct session. The pilot cannot fill `KICKOFF.md` (it holds no branch, worktree, waves or proofs), so at a refused start or clear the fresh-session card it shows is the kickoff text `/anomaly:conduct <unit>` as plain text, and it stops.
- `wave` or `finish` at a wake means the conduct session stopped where `conduct next` sees no stop (a red tip, a scope change, the ready gate): the pilot reports the action and waits for the next wake, as for `ask_user`. A `finish` on a unit whose `mr.md` has a `Ready:` line is a stop, never a new Finish: once the merged branch is deleted, or its tip moves past the `Ready:` sha, `conduct next` returns `finish` again, with the field `ready: stale` (`schema` stays 1). `conduct next` is the one reader of the line (`mr.ready_of`, where a sha with no branch is no line); the pilot and the unattended recipe read the field, never `mr.md`. Only `mr ready` writes the line, so an MR marked ready by hand on the MR tool does not count. No field: the pilot waits as above while the conduct session runs its Finish.
- **Partly supersedes ADR-0017**, the Decision line that `mr.md` is written only by `mr put`, `mr reviewed` and `mr verified` (ADR-0017:20): `mr ready` also writes its `Ready:` line. The rest of ADR-0017 stands.
- **Partly supersedes ADR-0035**, the four actions `conduct next` returns (ADR-0035:5): it also returns `done`. The rest of ADR-0035 stands.

## Alternatives rejected

- Build runners alone: they shrink the window but do not remove the context line for long units.
- A CLI command that starts `claude` processes: duplicates the pilot for unattended runs at a higher cost; the recipe covers them.

## Accepted risks

- [ ] The limit on chained starts from side events is not documented; a long unit may hit it and fall back to one click. Owner: VK · Revisit: 2027-01-23.
- [ ] A run without clicks needs the user to type `/anomaly:pilot <unit>` in the pilot session: a pilot session that another session started cannot start the conduct session. Owner: VK · Revisit: 2027-01-23.
- [ ] A run without clicks needs a permission allow rule for `mcp__ccd_session_mgmt__clear_session`: in the default permission mode every clear asks the user, and in auto mode the classifier blocked it. Where the rule applies, every call of that tool runs with no prompt, not only the pilot's. Owner: VK · Revisit: 2027-01-23.
- [ ] A run without clicks needs the conduct session not open on screen: the app refuses to clear a session the user has open, and the pilot falls back to the fresh-session card. Owner: VK · Revisit: 2027-01-23.
- [ ] Under `context_stop: ask`, choosing a fresh session goes straight to conduct's step 16 and writes no `fresh session` line, so the pilot never sees `fresh_session`. Owner: VK · Revisit: 2027-01-23.
- [ ] Any writer with CLI access can add the `conduct: fresh session` log line and cause one clear of the conduct session per new `at`; the once-per-`at` guard limits it to one clear per line. Owner: VK · Revisit: 2027-01-23.

## Sources

- The desktop app's session tools (`start_session` with `wake_when_done`, `clear_session`, `SendMessage`), probed 2026-10-23.
- The `mcp__ccd_session_mgmt__clear_session` and `mcp__ccd_session_mgmt__get_session` tool descriptions.
- `plugins/anomaly/skills/conduct/SKILL.md:64` (step 14), `:65` (step 15), `:67` (chip mode), `:69` (step 16); `plugins/anomaly/anomaly_loop/conduct.py:178` (`is_ready`), `:196` (`next_step`); `plugins/anomaly/anomaly_loop/mr.py:483` (`ready_of`) at bf3c6ca.
- The live pilot probe of ticket 05 (its proof, 2026-10-24): the three preconditions of a run with no clicks.
