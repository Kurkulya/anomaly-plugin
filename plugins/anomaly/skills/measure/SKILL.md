---
description: Refresh per-session metrics (tokens, active time, friction, tools) from session transcripts (on hosts with a transcript importer), at no model cost. Use when the user asks for metrics or fresh session numbers, or before old transcripts are deleted.
---

# measure

Turn the transcripts on this machine into one row of numbers per session, stored in the
`metrics.jsonl` file in the loop's home folder. Nothing is sent to a model: a script reads the
files and counts.

## Run it

Run this one command with the Bash tool.

```
anomaly measure
```

- The scan is incremental: only transcripts that changed since the last run are read again.
- Add `--full` to the command when the user asks for a complete re-read, after the
  `ticket_key` value in the profile has changed (old rows keep the keys they were scanned with),
  or once after an upgrade that adds row keys (for example `seconds_by_type`).

## Report back

The script prints a few lines. Pass them on in plain words:

- how many sessions were read and how many were skipped
- how many rows the file holds, the date range they cover, and the total weighted tokens
- the `subagent seconds:` line and the `subagent seconds by model:` line, when the script prints them, as they are
- the `not measured:` line, when the script prints it, as it is
- the `not readable:` line, when the script prints it, as it is
- the path of the metrics file
- on a `measure: skipped, another run holds <path>` line: say the rows were not refreshed, and offer to run it again
- on a `measure: skipped, home is read-only; the session-start hook measures` line: say the rows were not refreshed and that the session-start hook measures; it is no failure, so do not run it again

If the output has a line that starts with `profile:`, it names the profile keys that are
missing. Repeat that line once, as it is, and say that the measurement itself was not affected.
Do not ask the user to fix it now.

If the command prints an error that starts with `anomaly:`, show it unchanged and stop; never
work around it yourself.

## Rules

- Do not open transcript files yourself and do not quote anything from them. The script
  already keeps only counts, normalized shapes and identifiers.
- Do not edit `metrics.jsonl` by hand.
- Before a decision, say what it is about from zero (which part, what it does today, what goes wrong) and why the user's call is needed, and give the reason for your pick.
