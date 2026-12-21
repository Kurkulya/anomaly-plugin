# ADR-0099: Every raised finding is recorded in home, read from reviewer transcripts through the host

Status: Proposed; replaces none; takes the finding-level record from roadmap row P3-02; partly superseded by ADR-0106 (nothing is stored unless `finding_text` is `on`; a line the privacy check refuses is not stored) · Date: 2026-12-18 · Owner: VK · Revisit-by: 2027-03-18

Decision: `anomaly raised collect`, run by the session-start hook, reads every report of every reviewer transcript through the host's transcript importer and stores one row per raised finding in `raised-findings.jsonl` in home. A report is one hand-back call of a reviewer, counted once per call id. A row carries its lens, severity, round, place, text, unit, ticket and outcome. Nothing is stored unless the profile key `finding_text` is `on`; the default is `off`.

Why: a rejected finding and a fixed Blocker or High have their text only in a transcript, and `review close` stores counts only. A findings audit done once by hand, on 2026-12-17, could not be repeated or compared. A probe on 2026-12-18 that read only the last report of each transcript kept 1,073 of 3,801 parsed findings, because a reviewer is resumed for each delta round.

Revisit: when reviewer output becomes checked JSON (roadmap row P3-02); when the transcript format changes or a second host gets a transcript importer; when the review path stores rejected findings itself; or 2027-03-18.

## Context

The pipeline keeps finding text in two unit files. `findings.md` holds the Medium, Low and Nit findings fixed at a ticket (ADR-0098). `held.md` holds the items that wait for the finish (ADR-0094). The lens tally holds counts by severity and round (ADR-0087), with no text. A unit folder is git-excluded and is often deleted after its merge.

Under a Bash sandbox home is read-only for every call of a session, and the session-start hook runs outside the sandbox (ADR-0061). The host interface keeps host-specific code behind five plugs, one of which is the transcript importer (ADR-0055).

The probe of 2026-12-18 read 684 reviewer transcripts with 1,343 reports. 3,801 finding lines matched the full finding-line shape and 151 did not. 2,965 came from a first report and 836 from a later one. Most hand-back calls are written twice in a transcript file with the same id.

## Decision

- **Source.** The transcript importer of a host returns, for each reviewer subagent transcript, its reports in file order. Core code never reads a transcript itself. A host with no importer skips the collect.
- **Row.** One row per finding line of the full shape, with an id built from the session, the agent, the round and the line's place, so a second collect adds nothing. `round` is the report's position in its transcript. A line of another shape is counted and never guessed.
- **Unit and ticket.** Three rules, in order: the ticket path in the prompt of the runner that dispatched the reviewer; the review row of the work-unit record whose time window holds the reviewer's start; the one unit of the session. A row that fits none is still stored.
- **Outcome.** `fixed`, `held` or `rejected` by a match of lens, severity and `path:line` in the unit's `findings.md`, `held.md` or `rejected.md`; else `unknown`. Without a `rejected.md`, `rejected` is inferred only for a Medium, Low or Nit of a done ticket that has a line of its own in `findings.md`. An outcome changes only from `unknown`.
- **Privacy.** The key `finding_text` gates every read and write, and its check runs before any other. A line the privacy check refuses is counted and not stored.
- **Running.** The hook runs the collect, async, beside `measure` and `backfill`, under its own lock, reading only changed transcripts.

## Why

- Transcripts are the only place that holds every raised finding, and the hook is the only caller that can write home under a sandbox.
- Reading through the host keeps the core free of one runtime's file layout.
- A stored row outlives its transcript and its unit folder, both of which are deleted in time.
- An opt-in key follows the default of prompt excerpts (ADR-0057): text from every repository on a machine does not reach home unasked.

## Alternatives rejected

- **Unit files only.** They hold no rejected finding, no fixed Blocker or High, and nothing older than 2026-12-18.
- **A label or text option on `finding add` and `review close`.** It changes what the build and review skills tell the model, which makes it a lever (ADR-0043), and the main and runner byte budgets had no free bytes. The exact reject record is a separate unit.
- **Reading only the last report.** It lost 72% of the findings on the probe.
- **Always on.** A teammate's home would hold finding text from every repository without a choice.

## Accepted risks

- The transcript format is not a stable contract; a change breaks the reader until the host module is fixed.
- One mapping rule reads the wording of the runner's prompt; a wording change breaks it without an error.
- For the history the outcome is `unknown` for most rows: 594 of 3,801 probed findings sat in a unit that still had an outcome file.
- A finding that no later report repeats is not thereby fixed: a delta report lists only what is new.
- Findings of a profile reviewer agent outside the four core reviewers are not collected.
