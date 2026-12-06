# ADR-0067: Interview rounds are text, with no question or option cap

Status: Proposed; supersedes the dialog and cap parts of ADR-0063 and the dialog-placement clause of ADR-0052 · Date: 2026-12-06 · Owner: VK · Revisit-by: 2027-03-06

Decision: a round asks the whole frontier as numbered text questions, with no cap on questions or options. The user types the answers in chat. The interview opens no question-tool dialog (AskUserQuestion on Claude Code), the final confirm included. The card shape, summary table, "all picks" reply and plain-language rules of ADR-0063 stay.
Why: the dialog limits (4 questions, 2 to 4 options, labels of at most 5 words) set the round size and cut options. The user prefers to read the full cards and type the answers.
Revisit: when typed answers are often misread; or 2027-03-06.

## Context

ADR-0063 moved each round into one question-tool dialog. The dialog's fixed limits capped a round at 4 questions and a question at 4 options, with a `Better way` counting as one of them. The final confirm was also a dialog.

## Decision

- A round asks the whole frontier at once as numbered questions, hard-to-reverse first. No cap on questions per round or options per question.
- The pick is the first option, marked ⭐, with its one-line trade-off; the 👉 line says why and the risk.
- `💡 Better way:` is its own line in the card, not an option.
- The user types the answers in chat, such as `1A, 2B`, or "all picks".
- The final confirm question is plain text. The routing question stays plain text.
- Kept from ADR-0063: the card shape, the summary table, "all picks", and the plain-language rules.

## Why

- Under the cap, a frontier of more than 4 open questions needs a second round that waits on nothing.
- The option cap dropped real options when a `Better way` existed.
- The cards hold the reasoning; the dialog repeated them in short labels.

## Alternatives rejected

- Keep the dialog and drop only the cap: the tool limit, not the skill, sets the cap.
- Back to the pre-ADR-0063 layout: the compact cards and the summary table were wanted.

## Accepted risks

- [ ] A typed answer such as `1A 2` can be ambiguous; the skill asks again. Owner: VK · revisit 2027-03-06.
- [ ] A long round is long to read. Owner: VK · revisit 2027-03-06.

## Revisit

When typed answers are often misread; or 2027-03-06.

## Sources

User request, 2026-12-06, on the branch of the interview-question-layout adhoc unit.
