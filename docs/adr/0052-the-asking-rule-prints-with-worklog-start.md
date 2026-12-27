# ADR-0052: The asking rule prints with worklog start

Status: Accepted; partly superseded by ADR-0067 (the AskUserQuestion dialog-placement clause) · Date: 2026-10-28 · Owner: VK · Revisit-by: 2027-01-28

Decision: every decision a plugin skill puts to the user opens with what it is about, from zero, and why the user's call is needed; the reason for the pick stays in the recommendation, and a better way is named when one exists. The rule lives once, in code: `worklog start` prints it as one `asking:` line right after its `start:` line. The interview round template shows the block.
Why: the user often could not tell what a decision question was about, and answered with a question instead of a choice. About 15 skills ask decisions, and no doc is read by all of them: only `formats.md` and `boundaries.md` are shared, by 4 planning skills, and a linked doc is read only when the model opens it. 13 skills call `worklog start` at their start, so its output is in context when they ask.
Revisit: when a skill that asks decisions does not call `worklog start` and a confusing question is sighted there; or 2027-01-28.

## Context

Decisions are asked in interview, specify, slice, decide, explore, build, conduct, review, calibrate and observe. Only interview has a question template (`Assumes:`, `Recommend:`, `Risk:`). Plain-language and explain-the-term rules lived in the user's memory, not in skill text. ADR-0023 already prints user addenda through `worklog start`.

## Decision

- `worklog start` prints the `asking:` line after `start:` and before any addenda.
- The interview template gains a `🧒 What this is about:` line and a `Why I need you:` line under each question, and a `💡 Better way:` line only when a better approach exists; for an AskUserQuestion dialog the block goes in the text before the dialog.
- A fact request (a session id, a command, a ticket key) gets no block.
- The user's own global CLAUDE.md carries the same rule for every window; that line is outside the plugin.

## Why

- One source, always seen: a copy in every skill drifts, and a shared doc may never be opened.
- The reason for a pick is written once, next to its risk.

## Alternatives rejected

- One sentence in each asking skill: about 15 copies that drift.
- A shared `docs/asking.md` linked from each skill: the model reads a linked doc only when it chooses to.
- The rule only in the interview template: most asks are in other skills.

## Accepted risks

- [ ] A rule in CLI output is an unusual place; a skill author may not know it exists. Owner: VK · revisit 2027-01-28.
- [ ] Each `worklog start` prints about 300 B more. Owner: VK · revisit 2027-01-28.
- [ ] assess, calibrate, measure, observe and pilot never call `worklog start`; calibrate and observe ask decisions without the line. Owner: VK · revisit 2027-01-28.

## Revisit

When a skill that asks decisions does not call `worklog start` and a confusing question is sighted there; or 2027-01-28.

## Sources

f4bb706 (main at specify).

Amended 2026-12-27: the rule no longer lives only in code: beside `ASKING_LINE` in `plugins/anomaly/anomaly_loop/worklog.py`, the skills `assess`, `calibrate`, `findings`, `measure` and `observe`, which do not call `worklog start`, each hold a copy in their SKILL.md. The `pilot` skill is removed (ADR-0065).
