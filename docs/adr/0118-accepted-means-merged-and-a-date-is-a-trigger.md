# ADR-0118: Accepted means merged, and an ADR has a date only when the date is the trigger

Status: Accepted · Date: 2026-12-27 · Owner: VK

Decision: an ADR in `docs/adr/` says `Accepted` once it is on `main`, or `Superseded` when another ADR replaces it; a test refuses any other status. An ADR names the event that reopens it. It has a revisit date only when the date itself is the trigger. `/release` shows overdue dates, and the user fixes or accepts them. No test reads today's date.
Why: on 2026-12-27, 94 of 114 ADRs said `Proposed`, most of them about shipped code, and 15 were past their date. Nobody acted on either signal.
Revisit: when a wrong ADR causes a wrong change that a date would have prevented, or when the user accepts the same overdue date at three releases in a row.

## Context

No rule said who changes `Proposed` to `Accepted`, and no code reads the two words. New ADRs got a date about 90 days ahead by habit: 37 were due in January 2027 and 58 in March 2027. 92 of those 95 also had text beside the date.

## Decision

- `Accepted` says that the decision is in force. It does not say that it is proven.
- The rules stand in `CLAUDE.md`. They are rules of this repo, not of the plugin.
- `docs scan` still reports an overdue date. It reads `Revisit-by:` first and the `Revisit:` line second, so a removed date goes from both.
- An open risk line has no revisit date either: no check reads one. A risk that an end line settles keeps its old text and date.

## Alternatives rejected

- `Accepted` only after the first revisit: needs a full review of 94 ADRs.
- No status word: drops a common ADR field.
- A test that fails on a passed date: it turns red with no code change and blocks unrelated pull requests.
- A weekly CI job: one more workflow, and a red job outside a pull request is easy to ignore.
- Keep every date: 95 reviews before the end of March 2027.

## Accepted risks

- [ ] A decision that shipped without proof, such as ADR-0093, also reads `Accepted`. Its text says so. Owner: VK.
- [ ] Nobody watches the events, so an ADR can become wrong unnoticed. Owner: VK.
- [ ] The user can accept the same overdue dates at every release. Owner: VK.

## Sources

ADR-0068, ADR-0093. User decisions, 2026-12-27.
