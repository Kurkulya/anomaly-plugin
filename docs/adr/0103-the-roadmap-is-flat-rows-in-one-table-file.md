# ADR-0103: The roadmap is flat rows in one table file, with a parent link and a derived tree

Status: Proposed; replaces none; keeps ADR-0011 (a work unit is a flat folder under `.anomaly/`) · Date: 2026-12-19 · Owner: VK · Revisit-by: 2027-03-19

Decision: work bigger than one work unit is tracked as roadmap rows in one markdown table file per repo, `.anomaly/roadmap.md`. A row has a stable ID that is a free token, at most one parent row named in a `Parent` column, a `Depends on` list, a stored status and a `Unit` cell that names zero, one or more work units. The tree and the dependency graph are built again on every read; there is no cache. A row with children holds no status of its own: it is derived from the children. The status of a row with no children is stored and set by the owner; a finished unit never sets it. Nested unit folders are rejected. The commands `anomaly roadmap check`, `frontier`, `tree` and `set` read and change the file, and the skill `roadmap` cuts a big scope into rows after the owner approves a numbered list.

Why: a hand-kept roadmap of 71 rows had a "can start now" list of 24 IDs that was recomputed by hand, and no command read the file. A survey of trackers found a parent link on a flat item in every networked tracker it could verify, depth limits of 3 to 8 levels, and no tool with unlimited nesting. A code survey found at least 10 functions in 6 files that resolve a unit as a direct child of `.anomaly/`, and a work-unit key that must be one token, so a unit inside a unit would change every stage. A row owns no branch and no merge request, so nesting rows costs nothing in the stages. A full parse of 3,000 small files took 34 ms in a measurement, so a cache would add a staleness risk for no gain.

Revisit: when a roadmap passes about 10,000 rows; when the depth limit of 4 refuses a real tree; when stored statuses drift from the units often enough that the owner wants them derived; or 2027-03-19.

## Context

A work unit is one feature in one folder with one integration branch and one merge request (ADR-0011). Its tickets carry a `Blocked by:` line, and the CLI computes cycles, waves and a frontier for them. Above the units there was only a markdown table kept by hand, with a `Depends on` column that no code read.

Three designs were compared: units that hold child units to any depth; flat rows with links, where a row can point to a unit; and an external tracker behind the `tracker` port.

## Decision

- **Storage.** One table file per repo. Columns are found by header name: `ID`, `Status` and `Depends on` are required, `Parent`, `Unit`, `Title` and `Evidence` are optional, other columns are ignored. Text outside tables is ignored.
- **Identity.** An ID is a free token and never encodes the parent, so a row keeps its ID when it moves. IDs are never renumbered or reused.
- **Hierarchy.** Any row may be a parent. A row has at most one parent. The check refuses a tree deeper than 4 levels.
- **Dependencies.** Any row may depend on any row. A dependency on a parent waits for all its children, and a parent's dependencies hold for each child. A cycle, and a row that depends on its own ancestor or descendant, are refused. A ticket never depends on a ticket of another unit.
- **Status.** Stored for a row with no children and set by the owner; derived for a parent. Beside a row that names a unit, the commands print that unit's state and warn on a clash.
- **Writes.** `roadmap set` changes a row and refuses a change that breaks the checks. The `roadmap` skill writes rows after an approved list. No other stage writes to the file.

## Why

- The file is git-excluded, so the merge conflicts that shared plan files cause in other tools do not apply, and the owner already edits one file.
- An ID that encodes the parent breaks every cite when a row moves.
- The proof of a row is its "done when" text, which only the owner can judge; a merged unit can still wait for a measure.
- Choosing rows, parents and dependencies is judgement work, which is the job of a skill; checking them is fixed work, which is the job of a command.

## Alternatives rejected

- **Nested unit folders.** Every function that finds a unit by its folder would change, and a parent unit would have no branch and no merge request.
- **One file per row.** A folder under `.anomaly/` is listed as a unit today, and the owner would open many files to see the whole.
- **An external tracker.** The `tracker` port is a free-text value with no adapter code, and the source of truth would leave the repo.
- **A cache or index file.** A second copy that can go stale, for a read that takes milliseconds.

## Consequences

- The CLI gets its first markdown table reader.
- "Unit done" means ready or merged, because the `Merged:` line exists only after `mr cleanup` has run.
- A critical path, stage writes to the roadmap and a third route in `interview` are left out and carry an owner line in the unit's stories.
