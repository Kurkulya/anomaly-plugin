# ADR-0083: A started session is detached from its starter

Status: Proposed; extends [ADR-0071](0071-a-started-session-gets-its-name-at-start.md); partly supersedes ADR-0043 (the wait of a lever the replay cannot run); partly superseded by [ADR-0108](0108-a-session-starts-on-a-yes-not-from-a-card.md) (the card, and the detach at the first turn after the start) · Date: 2026-12-09 · Owner: VK · Revisit-by: 2027-03-09

Decision: after a starter (slice step 5, conduct's card, the session card before slice) has started a session, the starting session detaches it at its first turn after the start, where the host can detach a started session. A refused detach prints one line and stops nothing. Past the planning context line, now about 200k tokens, the planning stages offer a session card only before slice.
Why: on the desktop app a started session reports each turn end to the session that started it and wakes it when it is idle. The app's session list showed a chain of four such sessions during the probe of 2026-12-09, each one started by the one above. The starter needs none of these reports: the work unit's files carry the state. The app has no switch for the reports; detaching is the only way to stop them.
Revisit: when the app offers a session start with no report, when a pilot skill (ADR-0036) is built, or 2027-03-09.

## Context

Slice step 5 and conduct step 16 offer a new session for the next command, and [ADR-0071](0071-a-started-session-gets-its-name-at-start.md) gives it its name. The desktop app nests such a session under its starter and sends the starter a note at each of its turn ends. Interview and conduct end many turns, so the starter wakes many times and reads its whole context each time.

Two probes in the desktop app on 2026-12-09: a session started from a card was detached by its starter with no prompt, and after that it had no starter and sent no note. A second session woke its starter once before the detach, because the starter learns of a card click only on its next turn.

## Decision

- The starter detaches, not the new session: that path is the one with a proof.
- The rule text names no host tool and sits once in `boundaries.md`; slice step 5 and conduct step 16 point to it.
- A conduct session that a pilot starts keeps its wake-ups (ADR-0036 needs them). No pilot skill exists yet, so no skill text names the exception.
- The planning context line moves from about 150k to about 200k tokens. Past it, a session card is offered before slice, where `stories.md` has passed the spec gate; before specify the text hint stays, because a new specify session would lose the interview dialog.
- **Partly supersedes ADR-0043**, the Decision line that a lever the frozen replay cannot run waits until the replay can run it. A skill-text change that acts only on how a session or a planning stage is started, outside every step a replay runs, merges on its skill-text tests plus one check by a person. ADR-0040's replay builds frozen tickets headless and passes only when a build gets at least 15% faster per merged ticket; this change touches no build and fires only where the host can detach a session, so a replay could never pass it and the wait would have no end. The rest of ADR-0043 stands: a change inside a step the replay runs is still a lever and still needs its replay.

## Alternatives rejected

- The new session detaches itself as its first step: no report at all, but not probed, and the start text would carry a host-specific instruction.
- Print the command as text and start no session: no report, but the user loses the one-click start.
- A card at every planning boundary: a new specify session sees only `decisions.md`.

## Accepted risks

- [ ] A detached session leaves its starter's group in the session list and is not archived with it. Owner: VK · revisit 2027-03-09.
- [ ] After a card click the starter may get 1 report before it detaches. Owner: VK · revisit 2027-03-09.
- [ ] The exception to ADR-0043 is the first one; a later change may claim it for text that does reach a build. Owner: VK · revisit 2027-03-09.
- [ ] No number proves the token saving, and that a headless session has no detach tool is not checked. Owner: VK · revisit 2027-03-09.
- [ ] Sessions the desktop app proposes by itself, outside these starters, are not detached by any plugin text. Owner: VK · revisit 2027-03-09.
- [ ] The 200k line is the owner's choice, not a measured number. Owner: VK · revisit 2027-03-09.
