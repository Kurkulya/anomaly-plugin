# ADR-0032: A `stale` status that reopens on the next sighting

Status: Proposed · Date: 2026-10-23 · Owner: VK · Revisit-by: 2027-01-23

Decision: one-sighting problems last seen more than 21 days ago (was 60) are offered in calibrate's housekeeping under a new closed status `stale`. Observe's matching reopens a `stale` anomaly as `reopened`, as it does a `fixed` one; `wontfix` keeps its status. Wins are never offered. The index and the digest show the status.
Why: the backlog held 380 open anomalies, many seen once, too many to steer by. Closing them as `wontfix` would hide later sightings, because a `wontfix` match keeps its status.
Revisit: when more than one stale anomaly in five comes back within a month, or 2027-01-23.

## Context

`STALE_DAYS` was 60 and stale problems were offered as `wontfix`. The experiment check defaults to 21 days, so 21 days matches the loop's own rhythm.

## Alternatives rejected

- 21 days closed as `wontfix`: real problems would vanish from the score.
- Keep 60 days: the backlog keeps growing.

## Accepted risks

- [ ] A new status touches the constants, the index, the digest and observe's matching. Owner: VK · Revisit: 2027-01-23.

## Sources

- `plugins/anomaly/anomaly_loop/constants.py:18`, `:22`, `:46-47`; `plugins/anomaly/anomaly_loop/flags.py:213`; `plugins/anomaly/skills/observe/SKILL.md:138` at 6a95e19.

Amended 2026-12-26: ADR-0116 adds two offers. A problem seen 2 or more times is offered as `stale` after more than 60 quiet days. Above the backlog limit, `calibrate plan` also offers the quiet problems with the lowest score.
