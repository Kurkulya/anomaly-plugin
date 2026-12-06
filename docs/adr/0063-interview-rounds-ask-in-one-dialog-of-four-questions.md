# ADR-0063: Interview rounds ask in one dialog of at most four questions

Status: Proposed; partly superseded by ADR-0067 (the round dialog, the question and option caps, the confirm dialog) · Date: 2026-12-06 · Owner: VK · Revisit-by: 2027-03-06

Decision: a round asks at most 4 questions (was 8), hard-to-reverse first. After the round's text, one AskUserQuestion dialog asks them, with the pick first as "(Recommended)". Each question is a compact card, and a summary table opens the round. Sentences have at most 20 words. This does not supersede ADR-0052: its labels `What this is about` and `Why I need you` stay.
Why: the AskUserQuestion dialog takes at most 4 questions, 2 to 4 options each, and labels of at most 5 words. An 8-question round cannot fit one dialog. Long cards hid the pick, and the user could not tell what a question was about.
Revisit: when a round needs more than 4 questions often, or the dialog limits change; or 2027-03-06.

## Context

ADR-0052 made every decision open with what it is about and why the user's call is needed. The interview template grew to eight paragraphs per question, up to 8 questions per round. The final confirm was the only dialog; every other question was text.

## Decision

- A round asks at most 4 numbered questions. After the round's text, one AskUserQuestion dialog asks them. The question block stays in the text before the dialog (ADR-0052).
- The pick is the first option, labelled "(Recommended)". Each option's description repeats its one-line trade-off.
- A `Better way` that exists is one more dialog option, `Better way: <short name>`. It counts toward the 4-option limit, so that question has at most 3 normal options.
- The final confirm stays a dialog. The rule that it is the only dialog is removed.
- Card shape: a ━ line, then `Q<n> · <title>` with the radius (🔴 high, 🟠 medium, 🟢 low), the 🧒 paragraph, the `Why I need you` line, options with a one-line trade-off and ⭐ on the pick, one 👉 line (pick, why, ⚠️ risk), then 🔎 Assumes, 💡 Better way (only when one exists) and 🔗 Conflicts.
- A summary table (#, question, radius, my pick) opens each round after Settled already, Facts pending and the defaults. The user may reply "all picks".
- Plain language: sentences have at most 20 words and one fact. The 🧒 paragraph says what happens today, then what goes wrong, with a real name. Each option states its effect on the user. No idioms or rare words.
- The `main` actor budget rises from 167470 to 168300 B (ADR-0050) for the new rule text.

## Why

- The dialog limits are fixed by the tool, so the round size follows them.
- A pick first and a trade-off in each option let the user answer in the dialog without reading the card twice.
- The `Why I need you` label matches ADR-0052 and the skill-text test, so the card keeps one name.

## Alternatives rejected

- Keep 8 questions and send two dialogs: the second round of questions waits for the first answers, and the frontier is recomputed anyway.
- Keep text-only questions: the user types an answer and the pick is not one click.
- Rename the label to `Why you`: ADR-0052 and the skill-text test name `Why I need you`; two names drift.

## Accepted risks

- [ ] A round with more than 4 open questions needs a second round. Owner: VK · revisit 2027-03-06.
- [ ] A question with a `Better way` has at most 3 normal options. Owner: VK · revisit 2027-03-06.
- [ ] The 20-word limit is a judgement the model applies; no check counts words. Owner: VK · revisit 2027-03-06.

## Revisit

When a round needs more than 4 questions often, or the dialog limits change; or 2027-03-06.

## Sources

Adhoc unit 2026-12-06-interview-question-layout-compact-questi, AC-1 and its Amended lines.
