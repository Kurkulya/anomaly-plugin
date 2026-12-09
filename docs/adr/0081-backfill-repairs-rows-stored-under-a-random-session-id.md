# ADR-0081: The session resolver reads the host's session env, and backfill repairs rows stored under a random id

Status: Proposed; extends ADR-0055 (one more session env name) and ADR-0061 (a second job for `backfill`) · Date: 2026-12-08 · Owner: VK · Revisit-by: 2027-03-08

Decision: the session resolver also reads `CLAUDE_CODE_SESSION_ID`, after the names it reads today. `anomaly backfill --repair-sessions` finds work-unit rows stored under a session id of no transcript, maps each to the session whose transcript holds the call with that id, and rewrites the rows only with `--write`, after a backup copy. Lens lines are not repaired.
Why: the host sets `CLAUDE_CODE_SESSION_ID`, the resolver did not read it, and `worklog start` then printed a new random id on every start. One session's rows landed under many ids, so a ticket's rows lost their session and with it their cost.
Revisit: when no home holds a row under an unknown session id any more (drop the option); when a second rewrite of stored rows is wanted (decide then whether rewriting gets one owner); or 2027-03-08.

## Context

ADR-0055 set the order of the session id: the `--session` option, three env names, then a token that a start command prints. The env name the Claude Code host sets was not among the three. Every `worklog start` of a session then printed `session: <a new random id>`, and the skills passed that id on. Rows with a session id of no measured session appear in the record files from the first day the host-discovery change was installed, and none before it. `lens tally sum --session <id>` sums only the lines of the id it is given, so the lens counts of the other ids of the same session did not reach home.

Until now no command changed a stored row: the record files are appended to, and a lens line is replaced only by `observe apply`.

## Decision

- **The resolver** reads `CLAUDE_CODE_SESSION_ID` after `CLAUDE_SESSION_ID`. The other names and their order stay.
- **Unknown and mappable.** A row has an unknown session id when its `session` is the session of no transcript. It can be mapped when the transcripts of exactly one session hold an `anomaly` call with `--session <that id>`; a subagent's transcript counts for its parent session.
- **Dry run first.** Without `--write` the option prints `repair: <n> work-unit rows under unknown session ids; <m> can be mapped, <k> cannot be mapped (dry run, nothing written)` and changes nothing.
- **The write.** With `--write` it writes a backup copy of `work-units.jsonl`, sets the session of each mappable row, keeps every other line byte for byte, commits home once and prints `repair: <m> work-unit rows moved to their session; backup: <path>`. A run with nothing to map prints `repair: nothing to repair`.
- **Lens lines stay** under their ids.
- **The random id stays** for a host that sets no session env.

## Why

- The mapping needs the transcript reader and the call parser that `backfill` has, and every install of the affected versions needs the same repair.
- The cost of a ticket is found through the session of its work-unit rows. The lens totals are sums over lines and do not depend on the session id, so merging lens lines would add risk (a review counted twice) for little gain.
- A dry run and a backup make the first rewrite of stored rows visible and reversible.

## Alternatives rejected

- Leave the rows: the cost per ticket stays wrong for every day between the install and the fix, and a baseline taken from those days inherits it.
- A one-time script outside the plugin: it would have to be copied to each machine by hand, and other installs would get nothing.
- Repair the lens lines too: a wrong merge counts a review twice.

## Open

- [ ] Permanent code for a one-time job. Owner: VK · revisit 2027-03-08.
- [ ] Whether a verdict reads lens rows per session was not checked; if one does, the lens lines of the affected days count as more sessions than ran. Owner: VK · revisit 2027-03-08.
