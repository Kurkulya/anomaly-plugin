# ADR-0123: A unit trace is built after the work, from records and transcripts

Status: Accepted · Date: 2026-12-28 · Owner: VK

Decision: `anomaly trace <unit>` builds one OpenTelemetry trace of a work unit after the work, from `work-units.jsonl` and the session transcripts, which it reads through the host's transcript importer. It does not use the live trace export of the AI host. The reference only explains how to turn that export on.
Why: a unit runs over several sessions and many prompts. By its documentation, Claude Code's export starts a new root span for each prompt, and an interactive session ignores a trace id from outside. So its spans do not join into one trace of a unit. The records already hold the unit, the ticket and the stage of each step, and they also cover past units.
Revisit: when an interactive Claude Code session accepts a trace id from outside, or when the transcript format changes so that calls can no longer be read.

## Context

Claude Code's trace export is in beta. Its spans know the session, but not the unit, the ticket or the stage. Checked on 2026-12-28 against its monitoring page. The stage rows hold whole minutes, and fix rounds have no row, so the exact times inside a stage come from the transcripts.

## Alternatives rejected

- Use the live export and add our steps to it: shows a unit while it runs, but gives many traces and needs a setup in every session.
- Record exact times in the build steps: correct numbers, but it changes the build text, and past units stay empty.

## Accepted risks

- [ ] The transcript format is undocumented, so an update can remove the details inside a stage. Owner: VK.
- [ ] Transcripts are deleted after about 30 days, so an older unit shows only its stages. Owner: VK.

## Sources

ADR-0001 (transcripts are deleted after 30 days), ADR-0055 (hosts and their importers), https://code.claude.com/docs/en/monitoring-usage.
