# ADR-0117: An actor's list holds only the files it loads

Status: Proposed; extends ADR-0050; an exception to ADR-0047 for this change only · Date: 2026-12-27 · Owner: VK · Revisit-by: 2027-03-27

Decision: apart from the files ADR-0050 and ADR-0101 leave out, an actor's own agent or skill file is on its budget list; any other file is on it when that actor's own steps tell it to read the file, or when the file's text is passed to it in its brief. A file it opens only to pass on after another agent's read failed is not on its list. The merge and close steps of the build skill move to a side file that the main window loads and a ticket runner does not. The change merges on a byte count and one replayed ticket, without the quality comparison ADR-0047 asks for.
Why: on 2026-12-27 the runner and main budgets had 0 bytes free, so each new rule stopped a build for a raise or forced a cut, and such cuts had dropped rules. Every runner that conduct starts stops before the merge, so it loaded about 2,900 bytes it never used.
Revisit: when a ticket is closed with a missing step because the side file was not read; when either budget is raised again; or 2027-03-27.

## Context

ADR-0050 gives each actor one byte budget over the files it loads, and its accepted risk says the lists are made by hand and can be wrong. Its text also says the main window lists the pipeline skills "and their docs". Two of those docs, the rules-mode and tickets-mode files of the review skill, are read by the reviewer agents themselves. The main window opens them only to send them on when an agent's read failed. An on-demand file still counts for each actor that loads it, so moving text to a side file helps only an actor that never loads that file.

## Decision

- The files ADR-0050 and ADR-0101 leave out stay off every list: the loop skills, the reference folders of the architecture, tests and interview skills, and the brief template of the research skill.
- For the other files, the list rule above covers every actor, and for the main window it replaces "and their docs" of ADR-0050. The two review files stay on the reviewer list.
- The build skill keeps the conflict step of the merge, because a runner runs it. The other merge steps, the close steps and their CLI lines live in `MERGE-CLOSE.md`.
- Both budget numbers stay. The freed bytes are room for later rules.
- A test fails when a side file of a pipeline skill is on no list and is not a named exception.
- Before the merge: the byte count of both lists, and one saved ticket replayed through conduct with this version. After the merge: calibrate declares an experiment on active minutes per merged ticket with the guard late-catch sightings.

## Why

- Text leaves the actor that never needs it, and no rule is cut.
- A budget that counts files an actor does not load asks for raises that buy nothing.
- The saving is far below the 15% time gain an A/B replay needs, and the main risk, a link that is not followed, shows in one run.

## Alternatives rejected

- Raise the budgets again: the goal of this change is room without a raise, and the runner budget has passed the three raises at which ADR-0050 asks for a revisit.
- Shorten sentences in the runner's files: earlier cuts dropped rules that reviews had to restore.
- Move text to an on-demand file and leave that file off every list: the bytes would be loaded and not counted.
- A full A/B replay: about 12 ticket builds and 4 reviews for an effect it cannot see.

## Accepted risks

- [ ] The main window can skip the link and close a ticket wrongly. Owner: VK · revisit 2027-03-27.
- [ ] One replayed ticket does not prove that hidden tests and Blocker plus High findings are not worse, as ADR-0047 asks, and cannot show a rare miss. Owner: VK · revisit 2027-03-27.
- [ ] Taking the two review files off the main list makes room and saves no tokens. Owner: VK · revisit 2027-03-27.
- [ ] The new test proves that a side file is on some list, not on the right one. Owner: VK · revisit 2027-03-27.

## Revisit

When a ticket is closed with a missing step because the side file was not read; when either budget is raised again; or 2027-03-27.

## Sources

ADR-0047, ADR-0050, ADR-0101. User decisions, 2026-12-27. Implementing commits: to be added at this unit's merge.
