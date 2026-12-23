# ADR-0103: The roadmap is flat rows in one table file, checked by one read command

Status: Proposed; replaces none; keeps ADR-0011 (a work unit is a flat folder under `.anomaly/`) · Date: 2026-12-19, cut to a smaller scope 2026-12-22 · Owner: VK · Revisit-by: 2027-03-19

Decision: work bigger than one work unit is tracked as roadmap rows in one markdown table file per repo, `.anomaly/roadmap.md`. One command, `anomaly roadmap check`, reads it: it reports problems and warnings and lists the rows that can start, or with `--graph` prints a diagram of the linked open rows. One skill, `roadmap`, works with the file. There is no parent link, no tree, no `frontier` or `set` command and no row as an owner.

Why: a hand-kept roadmap had no command that read it. On 2026-12-22 its hand-kept "can start now" list was right on 24 of 24 rows, but 10 finished units were missing from the file. So the need is to catch drift between the file and the work, not to compute an order.

Revisit: when a roadmap passes about 10,000 rows; when stored statuses drift from the units often enough that the owner wants them derived; for the parts left out, 2027-03-01 (roadmap row P3-21); or 2027-03-19.

## Context

A work unit is one feature in one folder with one integration branch and one merge request (ADR-0011). Its tickets carry a `Blocked by:` line, and the CLI computes cycles, waves and a frontier for them. Above the units there was only a markdown table kept by hand, with a `Depends on` column that no code read.

Three designs were compared: units that hold child units to any depth; flat rows with links, where a row can point to a unit; and an external tracker behind the `tracker` port.

## Decision

- **Storage.** One table file per repo. Columns are found by header name: `ID`, `Status` and `Depends on` are required, `Unit`, `Title`, `Evidence` and `Parent` are optional, other columns are ignored. Other text is ignored, as are tables in fenced code and in HTML comments; rows cut off from their table are a problem. `Parent` is read and nothing uses it.
- **Identity.** An ID is a free token. IDs are never renumbered or reused.
- **Dependencies.** Any row may depend on any row. An ID with no row, a duplicate ID, an empty ID and a cycle are problems.
- **Status.** Stored in the row and set by the owner; a finished unit never sets it. The values are `STATUSES` in [`roadmap.py`](../../plugins/anomaly/anomaly_loop/roadmap.py).
- **Start list.** A row can start when it is `idea` or `planned` and each row it depends on is `done` or `dropped`. The list is printed only when there is no problem, because a list from a broken table can name a row that cannot start.
- **Warnings.** A warning names a finished unit that no `Unit` cell of the file names, an `in-unit` row whose units are all finished, or a unit whose `mr.md` cannot be read. It never changes the exit code, because it can be right for weeks, as for a merged row that waits for its measure.
- **Graph.** It shows only open rows that have a link to another open row, because all open rows in one picture are hard to read. It prints no warning line, which would break the diagram text. Its node IDs are generated, because a row ID can hold characters that Mermaid reads as syntax.
- **Writes.** The command only reads the file.

## Why

- The file is git-excluded, so the merge conflicts that shared plan files cause in other tools do not apply, and the owner already edits one file.
- The proof of a row is its "done when" text, which only the owner can judge; a merged unit can still wait for a measure.
- Checking the rows is fixed work, which is the job of a command.

## Left out

The hand-kept start list was already right, and none of these catches the drift that was found between the file and the units.

- **A parent link** between rows, with a status derived from the children.
- **A tree view**, which needs the parent link.
- **`roadmap frontier`** as its own command: the start list is one line of `roadmap check`.
- **`roadmap set`**: the owner edits the file, or the `roadmap` skill does after the owner's yes.
- **A roadmap row as an owner**: a left-out item that names a roadmap row as its owner. It does not catch drift between the file and the units.

## Alternatives rejected

- **Nested unit folders.** Every function that finds a unit by its folder would change, and a parent unit would have no branch and no merge request.
- **One file per row.** A folder under `.anomaly/` is listed as a unit today, and the owner would open many files to see the whole.
- **An external tracker.** The `tracker` port is a free-text value with no adapter code, and the source of truth would leave the repo.
- **A cache or index file.** A second copy that can go stale, for a read that takes milliseconds: a full parse of 3,000 small files took 34 ms in a measurement.

## Consequences

- The CLI gets its first markdown table reader.
- A critical path, stage writes to the roadmap and a third route in `interview` are left out and carry an owner line in the unit's stories.
