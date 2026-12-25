# ADR-0113: The user's cost of a merged ticket is reply minutes, prompts and approvals

Status: Proposed; extends ADR-0039 (its per-merged-ticket display) · Date: 2026-12-25 · Owner: VK · Revisit-by: 2027-03-25

Decision: `measure` stores two new numbers per session. `reply_min` adds up the waits from Claude's last output to the user's next typed message or dialog answer, each wait at most 5 minutes. `approvals` counts the question dialogs and permission prompts the user answered with a click. The digest shows both, and the stored `human_prompts`, per merged ticket below the dollars and elapsed minutes. All three are display only.
Why: dollars and elapsed minutes measure the machine. A change that saves tokens and stops more often for the user looks like a win without these numbers.
Revisit: when one of the numbers becomes an experiment metric, when several sessions often wait for the user at the same time, when a Claude Code version drops or renames `permissionDecision`, or 2027-03-25.

## Context

A metrics row holds `active_min`, which adds up the activity of the main session and its subagents, so Claude's work counts too. It holds `human_prompts` and `ask_user_questions`, but no time of the user and no record of who approved a tool call. The digest shows list-price dollars and elapsed minutes per merged ticket (ADR-0039).

## Decision

- A wait starts at the last assistant, tool-result or interrupt entry of the main transcript and ends at the user's reply. One stop gives at most one wait. A message sent by another session, or typed while Claude works, gives none. A dialog's wait runs from its tool call to its answered result.
- The 5-minute limit is a constant of its own, so a change to it does not change `active_min`.
- Waits of sessions that overlap are added up.
- An approval is a tool result whose decision source is `user_temporary`, `user_permanent` or `user_reject`. An automatic match of a saved rule, and a prompt closed without an answer, are none.
- A session whose tool results carry no decision field has approvals "not measured", never 0.
- Pooling follows the dollars: every session with a work-log line of the unit counts whole, and a unit with a missing number is left out of that line and counted.

## Why

- The limit keeps long reading visible and stops a break from adding hours. In a probe of 157 waits the median was 0.9 minutes, 90 % were under 4.6 minutes and the longest was 392 minutes.
- Adding up overlaps needs one number per session. Counting them once needs every wait's start and end, and changed the probe's result from 25.6 to 25.4 minutes per merged ticket.
- `human_prompts` stays as it is, because older sessions already have it and their transcripts are gone.

## Alternatives rejected

- `active_min` as the user's time: it mostly measures Claude.
- Dropping waits over the limit: long careful reading would add nothing.
- Permission prompts alone as approvals: the probe found none, because auto mode decides them.
- Reading a typed "yes" as an approval: it needs a guess about what a text means.
- A corrected prompt count: only sessions with a transcript on disk could get it, so there would be no comparison with the past.

## Accepted risks

- [ ] `reply_min` is an estimate: it misses time spent watching Claude work, and the probe covers 6 merged tickets. Owner: VK · revisit 2027-03-25.
- [ ] Claude Code calls its transcript format internal; a renamed decision value would read as 0 approvals. Owner: VK · revisit 2027-03-25.
- [ ] `human_prompts` counts some messages of other sessions and misses messages typed while Claude works (5 and 7 against 230 in the probe). Owner: VK · revisit 2027-03-25.

## Revisit

When one of the numbers becomes an experiment metric, when parallel waits become normal, when `permissionDecision` changes, or 2027-03-25.

## Sources

ADR-0039, ADR-0002. Claude Code docs: https://code.claude.com/docs/en/monitoring-usage.md (Tool decision event), https://code.claude.com/docs/en/sessions.md. User decisions, 2026-12-25. Implementing commits: to be added at this unit's merge.
