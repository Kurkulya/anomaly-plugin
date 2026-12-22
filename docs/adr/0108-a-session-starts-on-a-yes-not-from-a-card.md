# ADR-0108: A session starts on a yes, not from a card

Status: Proposed; partly supersedes [ADR-0083](0083-a-started-session-is-detached-from-its-starter.md) (the card, and the detach at the first turn after the start), [ADR-0035](0035-user-stops-decided-by-conduct-next.md) (the fresh-session card) and [ADR-0071](0071-a-started-session-gets-its-name-at-start.md) (conduct's chip as a starter) · Date: 2026-12-22 · Owner: VK · Revisit-by: 2027-03-22

Decision: a starter (slice step 5, conduct step 16, the session offer before slice) asks the user whether to start the next session. On the yes it starts the session itself and detaches it in the same turn. It never proposes the session as a card or chip that the user clicks.
Why: a session started from a card stays nested under its starter. The starter learns of the click only on its next turn, and after slice or conduct that turn often never comes. The desktop app's detach tool now also says that it refuses a session the user started from a suggested task.
Revisit: when the app can start a session at the top level, when it detaches a session started from a card, or 2027-03-22.

## Context

ADR-0083 let the starter detach at its first turn after the start, and its probe of 2026-12-09 detached 2 sessions started from cards. The session transcripts of this repository show what followed:

- 7 sessions that a starter started itself on the user's yes, 2026-12-09 and 2026-12-10: 7 of 7 were detached.
- 9 sessions proposed as cards for a pipeline stage, 2026-12-12 to 2026-12-19: no detach call was made for any of them.
- 1 pipeline session started on the user's yes on 2026-12-17: not detached either. The text allowed a later turn, so the detach could be forgotten; the same-turn rule closes that gap.

The refusal is read from the tool's description on 2026-12-22. It was not probed.

## Decision

- The rule sits once in `boundaries.md`; slice step 5 and conduct step 16 point to it.
- With `context_stop` at `auto`, conduct still starts no session without a yes. The question takes the place of the click on the card, so the user acts once, as before. At `ask`, a fresh session the user picks at that stop is the yes; conduct's own `auto` choice never is.
- A yes to another question, a dismissed question or no answer is a no. Conduct shows the kickoff text before it asks.
- On a no, or on a host that starts no session, conduct leaves the kickoff text it has shown, and slice offers `/clear` and the command.
- The rest of ADR-0083 stands: the starter detaches, a refused detach prints one line and stops nothing, and the context line of 200k tokens stays. Its exception to ADR-0043 covers this change too: it acts only on how a session is started, so it merges on its skill-text tests plus one check by a person, made before the merge.

## Alternatives rejected

- Keep the card and let the new session detach itself: the tool takes `self` only when another session's Claude started the session, so a card session may be refused. Not probed.
- A rule in the user's own instruction file: it covers sessions outside the plugin, but it does not reach other users of the plugin.
- Print the command and start no session: no nesting at all, but the user must open the session and paste the text.

## Accepted risks

- [ ] The session is nested for a moment, between the start and the detach. Owner: VK · revisit 2027-03-22.
- [ ] Sessions the desktop app proposes by itself, outside these starters, still nest. Owner: VK · revisit 2027-03-22.
- [ ] With `context_stop` at `ask`, the user picks the fresh session before conduct shows the kickoff text. Owner: VK · revisit 2027-03-22.
- [ ] The yes is held by skill text only; no code checks it. Owner: VK · revisit 2027-03-22.
