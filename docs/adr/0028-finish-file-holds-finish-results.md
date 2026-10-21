# ADR-0028: A finish file holds the finish results for the MR body

Status: Proposed; extends the files of a work unit folder (ADR-0011), as ADR-0017 does · Date: 2026-10-21 · Owner: VK · Revisit-by: 2027-01-21

Decision: a work unit folder may hold `finish.md`, written only by `mr finish <work unit folder> --open '<item>' --breaking '<item>'`, one `Open: <item>` or `Breaking: <item>` line per item, appended, with no line written twice. `mr body` lists its `Open:` lines in Still open as `- <item> (finish)` and its `Breaking:` lines in Breaking changes. How to review lists the subjects of the first-parent merge commits on `<base>..HEAD` instead of the merged tickets.
Why: the finish fix branch has no ticket file, and `mr body` read items only from done tickets, so in 3 runs the ready MR body missed what the finish left open, a break the user approved during the finish, and the finish and main merges, and was fixed by hand. One file with one CLI writer is the ADR-0017 pattern; the merge list comes from git because a merge of main is done by hand and no record would hold it.
Revisit: when the finish needs to close or edit a line it wrote, when a second writer of `finish.md` is proposed, or 2027-01-21.

## Context

ADR-0011 lists the files of a work unit folder; ADR-0017 adds the files the MR uses: `mr-body.md`, written only by `mr body`, and `mr.md`, written only by `mr put`, `mr reviewed` and `mr verified`. `mr body` builds Still open from the `Open:` text of done tickets' `Result:` lines and How to review from the done tickets' names. Conduct's Finish runs one finish fix branch off the integration tip, merges it with `--no-ff`, and runs `ticket open` on each ticket whose items it fixed, so closed items already leave the body. Items the finish fix branch leaves open, breaks the user approves during the finish, the finish merge itself and any merge of main had no file the body reads. Conduct never merges main itself.

## Decision

- File: `<work unit folder>/finish.md`, lines `Open: <item>` and `Breaking: <item>`, in call order.
- Writer: `mr finish` only, the way `log add` is the one writer of `log.md`: each item one line, a privacy check per item, a symbolic or hard link refused, by `mr finish` and `mr body`, a line already present not written again, the path printed. A call with no item, an ad-hoc ticket or a missing folder is an error.
- Reader: `mr body` adds the `Open:` lines after the ticket items in Still open, with ` (finish)`, and the `Breaking:` lines after the `decisions.md` items, cleaned of commit ids as every fact is.
- How to review: the line `Review the merge commits one at a time, in order:` and one `- <subject>` line per first-parent merge on `<base>..HEAD` of `--repo`, oldest first; `<base>` is `origin/<repo base>` when the local ref `refs/remotes/origin/<repo base>` exists, else the repo base; with no merge the section is left out.
- Conduct step 18 names the finish merge subject `chore(<scope>): merge <key>-fixes` and runs `mr finish` for each such item and for each finding its delta round leaves open; no item, no call.

## Why

The body must be true at the ready gate without a hand edit. A file that the CLI alone writes keeps the shape exact and the privacy check in one place, as `log.md` and `mr.md` do. Merges are already facts in git: reading their subjects needs no record and catches a merge of main that no skill step performs.

## Alternatives rejected

- A finish ticket file in `tickets/`: `frontier` and `check slice` would see a ticket that slice never planned, after the unit is finished.
- `log.md` lines: `log.md` holds events, and an open item is a state, not an event.
- Merge lines recorded in `finish.md`: a merge of main done by hand would be missed again.
- One How to review sentence with the subjects joined: subjects carry colons and commas and do not read as one sentence.

## Accepted risks

- [ ] A finish item cannot be removed or edited once written; a wrong line is fixed by hand in `finish.md`. Owner: VK · Revisit: 2027-01-21.
- [ ] How to review is right only when `--repo` is at the integration tip, which ship and conduct state but `mr body` does not check. Owner: VK · Revisit: 2027-01-21.
- [ ] A merge subject with a privacy problem makes `mr body` refuse the whole body, and a subject already pushed can only be fixed by rewriting history. Owner: VK · Revisit: 2027-01-21.

## Sources

- `51f93bd` (main at the time of writing).
- `5dd07d9` (`ticket open` keeps a done ticket's open items current).
