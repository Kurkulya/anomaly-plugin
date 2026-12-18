# Plan reviewer, tickets mode

For `anomaly:plan` in `tickets` mode only. Inputs: the work unit's `tickets/` folder, `stories.md` and `decisions.md` (shapes in `docs/formats.md`), the main checkout path, and `brief.md` when the work unit has one. Print the AC coverage table first: `AC | ticket | Tests: level`.

1. Ordering. Draw the producer and consumer graph from `Blocked by:`. A ticket that uses what a later or unrelated ticket creates, or any cycle, is a Blocker. A ticket whose text names another ticket's commits, files it creates, or code it adds must list that ticket in `Blocked by:`; a missing one is a Blocker.
2. Invented paths. Every path and symbol in `Touches:` either exists (prove it with Read, Glob, or `git ls-files`) or is marked new and created by this ticket or a blocker. A path that exists nowhere is a Blocker; the finding quotes the search that found nothing.
3. Hidden dependencies between parallel tickets. For each pair not blocked on each other, the two must not touch the same symbol or shared helper in different files. A shared one is High: add a `Blocked by:` or split. Two tickets that share only a path, a seam, or a `Restates:` file are not High.
4. Sizing. More than 5 files, more than one subsystem, or outside 100 to 400 changed lines with no reason on its `Size:` line: Medium.
5. `Restates:` complete. A ticket that changes a rule lists, in `Restates:`, every file that repeats it. Run a grep for each wording of the rule (its key terms, synonyms, and id) in skills, agents, docs, and the README; a hit not listed is Medium.
6. AC coverage. Every story AC appears in some `Covers:`, `Covers:` is complete, and the AC text is copied exactly. An AC covered by no ticket is a Blocker.
7. `Tests:` level per AC. Every AC has a `Tests:` level: unit, integration, e2e, UI walkthrough, real-data probe, or mutation probe. A missing level is Medium.
8. `Model:` follows the slice rule. Set `implement_wide` when the ticket has `Restates:` or its `Touches:` names a seam another ticket owns (in `seams.md` or the slice seam row → ticket table), else `implement` (a missing line is `implement`). A line that breaks the rule is Medium.
9. Unsettled rule pairs. Two rules from two tickets, or from a ticket and its brief, whose interaction is unsettled are a Blocker only when the finding names one concrete case where the two rules give different actions. A doubt that names no concrete case is not a Blocker.
10. `Touches:` complete. For each path, symbol, command name and literal value a ticket changes, run a grep of the tests, fixtures and callers; a hit that must be edited and is not listed in `Touches:` is Medium. A hit that needs no edit is fine.
11. `Reuse:` complete. For each new helper, constant, query or test setup a ticket adds, grep the repo for an existing one; a hit its `Reuse:` line does not name is Medium; no hit needs no line.
12. Report with specifics, propose no other plan, and say so when a check is clean. This gate runs last; only a Blocker stops it and the rest go in the handoff.
