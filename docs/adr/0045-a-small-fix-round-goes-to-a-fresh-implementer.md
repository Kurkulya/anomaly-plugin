# ADR-0045: A fix round of only Medium, Low or Nit findings goes to a fresh implementer

Status: Proposed; partly supersedes ADR-0019 (who fixes a review fix round: no longer always the same implementer); a lever under ADR-0040 · Date: 2026-10-26 · Owner: VK · Revisit-by: 2027-01-26

Decision: in build's Review step, a fix round that holds only Medium, Low or Nit findings goes to a fresh `anomaly:implement` agent on the `implement` role and effort, given the ticket, the findings and the diff `<integration>...<ticket tip>`; a round with a Blocker or High open stays with the same warm implementer. A real verify failure and a merge conflict go to the ticket's first implementer, also after a fresh-fixer round. Every fix round still gets a delta round.
Why: a warm resume of the implementer costs about 150K of context per round, and many rounds hold only small findings; ADR-0019's reason, that the author fixes the serious defects, still holds for Blocker and High.
Revisit: the A/B replay of this unit fails; fresh-fixer rounds need more delta rounds than warm ones; or 2027-01-26.

## Context

Build sent every review fix round back to the same warm implementer by SendMessage. ADR-0019 rejected "switch to a fresh agent after a failed fix round" because it breaks "the same implementer fixes Blocker and High" and starts the new agent without context. The many small rounds (Medium, Low and Nit findings only) each paid for a warm resume of about 150K. The implementer brief (`plugins/anomaly/skills/build/BRIEFS.md`) had no line for a fix round, and the verify-failure and merge-conflict lines named "the ticket's implementer", which reads two ways once a fresh agent has fixed a round.

## Decision

- A fix round of only Medium, Low or Nit findings: a fresh `anomaly:implement` agent, on the `implement` role and effort, with the implementer brief filled for the ticket, the findings and the diff. The fresh fixer is `anomaly:implement` itself, not the `implementer` port (user, 2026-10-26).
- A fix round with a Blocker or High open: the same warm implementer, until none is open or `high_cap` stops, as before.
- A real verify failure and a merge conflict: the ticket's first implementer, also after a fresh-fixer round (user, 2026-10-26).
- Any fix round gets a delta round, unchanged.
- The implementer brief gains one fix-round line: the findings to fix and the `<integration>...<ticket tip>` diff.
- This supersedes only ADR-0019's fix-round owner; its model pick by a fixed rule and the `model_pick` lens stay.
- The change is a lever under ADR-0040: the unit merges only after its A/B replay passes.

## Why

ADR-0019's reason, the author fixes the serious defects, applies to Blocker and High findings, so those rounds stay warm. A round of only Medium, Low or Nit findings goes to a fresh agent given the ticket, the findings and the diff, and stops paying for a warm resume of about 150K.

## Alternatives rejected

- Keep every fix round with the warm implementer: each small round keeps paying for a 150K resume.
- Send every fix round, Blocker and High too, to a fresh agent: breaks ADR-0019's reason, the author fixes the serious defects.
- Send the small round to the `implementer` port: the user chose the named `anomaly:implement` agent, as the acceptance criterion says.

## Accepted risks

- [ ] A fresh fixer lacks the author's context and may fix a small finding in a way that breaks a rule the author kept in mind; the delta round is the only guard. Owner: VK · revisit 2027-01-26.
- [ ] Build's Verify step 1 runs "the agent's touched tests", which reads two ways after a fresh-fixer round. Owner: VK · revisit 2027-01-26.
- [ ] The owner's memory note on warm agents for a fix round must state the same split; it lives outside the repository and is checked by the owner at the ready gate. Owner: VK · revisit 2027-01-26.

## Revisit

The decision flips if the A/B replay of this unit fails, if fresh-fixer rounds need more delta rounds than warm rounds did, or if a fresh fixer's change breaks a rule a delta round misses. Or 2027-01-26.

## Sources

ADR-0019; ADR-0040. Red test in 037c43b; merge of ticket 03 in 5e0b017. Finish fixes: 000ebc3 (the brief's fix-round line), cc51f31 (the first implementer). Changed files: `plugins/anomaly/skills/build/SKILL.md` (Review, Verify, Merge step 3), `plugins/anomaly/skills/build/BRIEFS.md`.
