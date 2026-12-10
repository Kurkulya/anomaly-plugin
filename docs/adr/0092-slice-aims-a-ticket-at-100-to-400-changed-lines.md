# ADR-0092: Slice aims a ticket at 100 to 400 changed lines and writes its guess on the ticket

Status: Proposed · Date: 2026-12-10 · Owner: VK · Revisit-by: 2027-03-10

Decision: slice aims each ticket at 100 to 400 changed lines, counted as added plus deleted lines of every file. It merges a smaller ticket with a neighbour of the same subsystem, splits a larger one, and writes `Size: ~<n> lines` on each ticket. `check slice` warns on a ticket outside the band; a reason on the line allows it, and nothing is refused.
Why: the fixed cost of a build cycle falls on few lines in a small ticket: 30.8 build minutes per 100 changed lines up to 40 lines, against 5.9 at 175 to 400 (144 tickets of the owner's records).
Revisit: when the size guesses miss the real count by more than half in a third of tickets; when tickets of 175 to 400 lines keep 2 or more fix rounds in over half of cases after ADR-0091; or 2027-03-10.

## Context

A ticket carried no size line. Slice warned on a ticket over 5 KB of text and compared the unit's estimated changed lines with the `budget mr_lines` line. The plan reviewer called a ticket of more than 5 files or more than one subsystem too big, and one of a few lines too small. An earlier analysis saw 2 or more fix rounds double above about 174 changed lines, and the roadmap planned an upper limit there. The same records show the cost per line falling with size, and ADR-0091 makes a fix round cheaper.

## Decision

- The band is 100 to 400 changed lines, the count a ticket's `Metrics:` line records.
- Slice merges a ticket under 100 lines with a neighbour of the same subsystem; with no such neighbour it stays, with its reason on the line. Slice splits a ticket over 400 lines.
- Each ticket gets `Size: ~<n> lines`, with ` — <reason>` when it stays outside the band.
- `check slice` warns on a number outside the band with no reason, on a missing line, and on a line in another shape. It gives no size warning for a `ready-for-human` ticket or a ticket whose criteria are all `docs` or `look`.
- The plan reviewer reports a ticket outside the band with no reason as Medium; its limits of 5 files and one subsystem stay.

## Why

- A warning fits a number that is a guess. The line lets the guess be compared with the real count later.
- One count for the guess and the result: the count the records already hold.

## Alternatives rejected

- A band of 100 to 174 lines: it keeps the earlier limit and gives up most of the saving per line.
- A rule in skill text with no ticket line: nothing to check and nothing to measure.
- `check slice` refuses a ticket outside the band: a wrong guess would stop slice.
- Counting source lines only: no code counts lines by file kind, and the data behind the band counted every file.

## Accepted risks

- [ ] Size and difficulty are mixed in the data, and large tickets often hold bulk docs or fixture lines; 59% of tickets of 175 to 400 lines took 2 or more fix rounds. Owner: VK · revisit 2027-03-10.
- [ ] The model may write a number that passes the check. Owner: VK · revisit 2027-03-10.
- [ ] A ticket line that names its size is a revisit trigger of ADR-0019. Owner: VK · revisit 2027-03-10.

## Revisit

When the size guesses miss the real count by more than half in a third of tickets; when tickets of 175 to 400 lines keep 2 or more fix rounds in over half of cases after ADR-0091; or 2027-03-10.

## Sources

ADR-0019, ADR-0040, ADR-0090, ADR-0091. User decisions, 2026-12-10. Implementing commits: to be added at this unit's merge.
