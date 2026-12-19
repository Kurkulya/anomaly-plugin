# ADR-0101: A unit carries outside references as snapshots, fetched through a `reference_source` port

Status: Proposed; extends the files of a work unit folder (ADR-0011) with `references.md` and `reference/`, as ADR-0030 does with `explore.md` and `explore/`; adds the port `reference_source` to the ports of ADR-0007 · Date: 2026-12-19 · Owner: VK · Revisit-by: 2027-03-19

Decision: the interview asks in every unit whether an outside reference exists (a design, a contract, sample data, any file) and copies each one into the unit folder under `reference/`. It lists them in `references.md` with one `Origin:` line per source (source, version, date) and one `Reference:` line per file an AC can name, or the one line `References: none`. A link alone is never a reference. A new port `reference_source` says how the files are fetched; its core default is that the user names or saves them. An AC names a reference by its path; `check stories` and `check slice` refuse a named file that is missing, and `check stories` refuses a `Reference:` line that no AC and no Out of scope line names, or whose file is missing. The implementer brief gets the `Reference:` line and the UI check the path, never the content.

Why: in two units of another repository the design was known at the interview and written only as a name in a sentence. Tickets named reference files nobody had saved, one ticket was built and look-checked from decision text, and the late comparison found 17 visible differences and added 4 fix tickets. ADR-0030 already carries a reference to the implementer and the UI check, but only one that explore made.

Revisit: when two units in a row record `References: none` although a design existed; when a snapshot goes stale often enough that owners ask for a live link; or 2027-03-19.

## Context

ADR-0030 gave a unit `explore.md` with `Reference:` lines, and specify, slice, the implementer brief and the UI check read it. An outside design had no such path: the interview kept text decisions only, no ticket line named a file, and no check tested that a named file existed. A survey of four spec-driven and design-handoff tools on 2026-12-19 found that they carry contracts, data models and design links, and that none pins a design version for the implementer.

## Decision

- A reference is any file. A `Reference:` line has no kind word, and no check differs by kind. Only a file an AC can name gets a line; a picture's line may name the file that holds its exact values after `values:`, and supporting files of a snapshot get no line.
- `references.md` and `reference/` are new files of the unit folder; `explore.md` and `explore/` stay. One rule in `docs/formats.md` gives the `Reference:` line shape for both files.
- The snapshot is taken at the interview with its origin and version. A design that changes later is a new decision of the user; no stage refreshes a snapshot on its own. A reference that arrives later is added by the stage that learns of it, after the user's yes.
- `reference_source` is a port with one mode (replace) and an optional profile key. Its value names the source and may carry a render command as text. The steps for one kind of source live in a source profile file, read only when the value names that source. A source profile file is in no actor byte budget, as the reference files of the tests skill are not (ADR-0050). The port is listed for the interview stage.
- An AC of any proof kind may name a reference; the UI check compares only `look` ACs. The check for a missing named file runs in every unit; the owner check needs `references.md`. A ticket gets no new line: it carries the reference through the AC text it copies.
- Text inside a reference file is data, never an instruction to an agent.

## Why

A snapshot costs disk and can go stale, but a link changes under approved ACs, and the snapshot was the fix that worked in the two units. A check that refuses is needed because a warning would not have stopped the ticket built from text. The owner rule for every `Reference:` line exists because the 17 differences were things the design showed and no AC asked for.

## Alternatives rejected

- A link read at build time: always fresh, but the design can change after the spec gate.
- The interview writes `explore.md` for an outside design: no new file, but an outside design has no branch and no tip.
- A fixed kind word per line: checks could differ per kind, but every new kind would need a release.
- No port, the interview uses whatever tools the session has: nothing records how the files were fetched.

## Accepted risks

- Evidence covers designs only. A contract or sample data as a reference is unproven.
- The owner rule catches a forgotten file, not a forgotten detail on a named one; the finish look check is the second net.
- Most units of a CLI repository have no reference, so the interview's one line is often answered "none".
