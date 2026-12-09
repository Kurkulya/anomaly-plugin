# ADR-0084: The specify and slice skills are model-invocable

Status: Proposed · Date: 2026-12-09 · Owner: VK · Revisit-by: 2027-03-09

Decision: the specify and slice skills lose `disable-model-invocation` and carry the guard of conduct in their description: "Model-invocable; acts only on an explicit request from the user." Explore stays slash-only. Stage ends do not change: each stage prints its next-step line, and the model starts the next stage only when the user says so in words.
Why: a session that another session starts gets its first message as plain text, so a slash command in it loads no skill (probe in the desktop app, 2026-12-09, 1 run). A slash-only skill can then be started only by a line the user types, and the session card before slice ([ADR-0083](0083-a-started-session-is-detached-from-its-starter.md)) could not run slice.
Revisit: when the model starts a planning stage without an explicit request, when the host expands a slash command in a started session's first message, or 2027-03-09.

## Context

Interview, build, conduct and ship are model-invocable; the last three act only on an explicit request. Specify and slice were slash-only, and no ADR or decision recorded why. Conduct sessions that slice starts run today, because the model may start conduct itself from the plain text of the command.

## Decision

- The guard is the same sentence conduct uses, so one wording covers the pipeline skills only the user may start.
- In one window, the user's "yes" to the next-step line may start the next stage with no typing.
- No host module reads `disable-model-invocation`, so no host code changes.
- It merges with no A/B replay, under the exception [ADR-0083](0083-a-started-session-is-detached-from-its-starter.md) makes to ADR-0043: the change acts only on how a planning stage is started, outside every step a replay runs.

## Alternatives rejected

- Keep both slash-only and drop the session card: the long-planning case stays a manual step.
- The card tells the new session to read the skill file from disk: it goes around the key that is meant to block a model start.

## Accepted risks

- [ ] The guard is text only; no code blocks a start on a weak signal. Owner: VK · revisit 2027-03-09.
- [ ] That a started session runs a model-invocable skill from a plain-text slash line is seen in conduct sessions that slice started, not probed for specify and slice. Owner: VK · revisit 2027-03-09.
- [ ] Two more skill descriptions load in every session. Owner: VK · revisit 2027-03-09.
