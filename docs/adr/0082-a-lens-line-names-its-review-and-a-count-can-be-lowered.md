# ADR-0082: A lens tally line names its review, and a lens count can be lowered

Status: Proposed; partly supersedes ADR-0021 (the rule that a smaller value is always refused, and the sentence "a tally is never rewritten, so a session's sums only grow") · Date: 2026-12-08 · Owner: VK · Revisit-by: 2027-03-08

Decision: `review close` and `build close` mark on each lens tally line the review it belongs to, and `lens tally sum` takes the last line of each review and adds across reviews. `observe apply --lower` accepts a smaller lens count; without `--lower` a smaller count is refused as before.
Why: the sum added every line, and a line did not say which review it came from, so a second close of one review counted its lens twice. A count could never go down, so a finding judged wrong after its count was passed needed hand edits of two record files.
Revisit: when lens lines get severity and round fields and the mark can be folded into them; when `--lower` shows up in a session with no correction behind it; or 2027-03-08.

## Context

ADR-0021 keeps one line per session and lens in home and replaces it only by larger totals, because the tally only grows. The review skill passes each agent's counts "over all its rounds" at the agent's last round. When an agent got one more round after that, the text did not say what to pass, the counts over all rounds were stored again, and the sum added both lines. A tally line held the session, the lens and the counts, and no ticket, mode or round.

## Decision

- **The mark.** A tally line that `review close` writes names its review: the feature with the ticket number when the close has `--ticket`, else the feature with the mode. A `--mode delta` close with an `--item` and no `--ticket` names its review with `--of <spec|tickets|cumulative|combined>` and is refused without it. `build close` marks its `model_pick` lines with the feature and the ticket. A line that `backfill` rebuilds from such a call carries the same mark.
- **The sum.** Per lens, `lens tally sum` takes the last line of each review and adds across reviews. A line with no mark is added as before.
- **Lowering.** A review's counts are stored again, lower; the sum takes that last line. `observe apply --file <path> --lower` then accepts a record in which at least one count is smaller (the others may be larger), replaces the session's line in place and prints `lens: <name> lowered to <counts>`. The review skill says when `--lower` is used.
- **Without `--lower`** nothing changes: smaller is refused, equal is skipped, larger replaces.

## Why

- One review is one ticket's review with its delta rounds, or one plan or whole-branch review with its delta rounds. The spec and the tickets review share the lens `plan` and can run in one window, so the mark needs the mode where there is no ticket, and a delta close of such a review has to say whose delta it is.
- Taking the last line per review makes a second close harmless without a rule the model must remember.
- The guard against a stale batch stays on the normal path; a correction is one deliberate word.

## Alternatives rejected

- A text rule only ("after an agent's counts were passed, a later close passes only the new rounds"): it depends on the model following it.
- Always accept a smaller count: a stale batch could overwrite a newer line.
- A command that writes the home line directly: one more command, and the sum file is skipped.

## Open

- [ ] The review skill must say when `--lower` is used, or the model may add it by habit. Owner: VK · revisit 2027-03-08.
- [x] Severity and round on a lens line are planned separately and touch the same writer. Owner: VK · revisit 2027-03-08. Closed by ADR-0087.
