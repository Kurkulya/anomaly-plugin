---
name: conduct
description: Drives every ticket of one work unit through anomaly:build on one integration branch, then to the ready gate. Model-invocable; acts only on an explicit request from the user.
allowed-tools: Bash(anomaly *)
---

# conduct

Explicit request only. One work unit = one branch = one MR. State lives in ticket files and git, so resume from them. The tracker is read-only. A user change to a ticket that is not done goes through `ticket amend`; a changed AC or decision uses `ticket amend` with `--after` on `<unit>/stories.md` or `<unit>/decisions.md`, with no hand edit.

`<unit>`: the unit folder by absolute path in the main checkout (`.anomaly/<unit>/`); it is not in the worktree. `<main>`: the main checkout. `<wt>`: the integration worktree.

## The CLI calls

One plain command each, in this exact form: no chains, inline code, heredocs, or redirection. Free text goes in single quotes; write `'` as `’`. Omit `--session` when the host env sets it; otherwise pass the token from `SessionStart` or `worklog start`'s `session:` line. In `conduct next`, pass `--running`, `--stopped`, `--red`, `--inline` and `--merged` only when they apply.

```
anomaly worklog start <key> conduct
anomaly worklog name <key> conduct --ticket <NN>
anomaly ports --repo <main>
anomaly frontier <unit>
anomaly ticket show <unit>/NN
anomaly ticket gate <unit>/NN
anomaly ticket built <unit>/NN
anomaly ticket amend <unit>/NN '<claim and what is true now>'
anomaly ticket amend <file> --after <AC-n/D-n/T-n> '<text>'
anomaly ticket open <unit>/NN '<still open, or none>'
anomaly log add <unit> --stage conduct '<event>' '<next event>'
anomaly ci watch <tip> --max-min 30 --repo <wt>
anomaly worklog add --feature <key> --stage conduct --session <session-id> --docs <unit>
anomaly measure --quiet
anomaly conduct next <unit> --json --context <estimate> --running <NN,NN> --stopped <NN,NN> --red --inline --merged <NN>
anomaly mr reviewed <unit> <tip> --repo <wt>
anomaly mr verified <unit> <tip> --repo <wt>
anomaly mr finish <unit> --breaking '<item>'
anomaly held close <unit> <n> --fixed <sha>
anomaly held close <unit> <n> --dropped '<reason>'
anomaly held close <unit> <n> --accepted '<reason>'
anomaly held close <unit> <n> --later '<text>'
anomaly held add <unit> --ticket finish --severity <severity> --lens <lens> --at <path:line> --problem '<problem>' --fix '<fix>' --kind ask --ask '<reason>'
anomaly mr cleanup --repo <main>
anomaly preflight --repo <main>
```

## Start

1. Run `worklog start` (key: the unit folder name), then `ports`. `repo base` is the base; `<base>` is `origin/<repo base>` when `repo name` has source `origin` (a remote exists), else `<repo base>`. With no remote, skip push, MR, and CI steps with no override question; `ports` alone decides. Then run `mr cleanup` with no target, show its lines, and its exit code never stops the start. Then run `preflight` once: its card text goes into each runner brief, never saved to a file.
2. Run `frontier` and show its `warning:` and `error:` lines. Exit 1 names the blockers and stops. Exit 2 prints the `anomaly:` line and stops. Before Finish or any start, after step 3, check old proofs (LOOK.md item 5). On a finished line, or only "waits for a person" or "is not ready-for-agent" lines, name those, run step 3, then go to Finish. For an in-progress ticket, ask the user to confirm no other session runs it, then resume it.
3. Determine the integration branch: the first ticket's `Base:` (`ticket show`), else the `branch` port with the unit key as slug. Replace a key placeholder in the port value with `<ticket key>` from the key line of `ticket show`; stop if it is missing or a placeholder. Make sure `.worktrees/` is in `.git/info/exclude`, once, before the first `git worktree add`. Once, run `git -C <main> worktree add <wt> -b <branch> <start>`, with `<wt>` as `<main>/.worktrees/<repo name>-<key>/`, never beside `<main>`, and `<start>` set to `<base>` after `git fetch` (or the local base with no remote). Reuse the worktree that `git -C <main> worktree list` shows for `<branch>`, wherever it sits, and that path is `<wt>`; if the branch exists with no worktree, run `git -C <main> worktree add <wt> <branch>`. `<main>` stays on the base branch. With `writable: worktrees — no` from `preflight`, `<wt>` is the integration worktree you enter with the host's enter-worktree tool (name `<repo name>-<key>`, `<key>` the unit key), not one you add with `git worktree add`, and run `git switch <branch>` in it (`git switch -c <branch> <start>` when the branch is new), then leave it with the host's exit-worktree tool (`keep`) after `command install`. With `writable: worktrees — yes`, `not checked: worktrees` or `sandbox: none`, `git worktree add` under `<main>/.worktrees/` stays. Then run `command install` from `ports`, once, in `<wt>`.

## Plan, before each start

4. Steps 4 to 7 (gate, claim check, research) run for each ticket of a `start`, just before it starts. Run `ticket gate`: exit 0 runs, exit 1 does not start it (never built ahead): name the printed reason and ask the user at once, as a stopped ticket (RUNS.md item 4); exit 2 prints the `anomaly:` or `error:` line and stops. A held ticket becomes a `-2` part (its `Base:`) only on the user's word, as a `ticket amend` line.
5. Dispatch `anomaly:facts` (`explore` role: model, effort if set) to check the ticket's code claims and return only the claims that are false or moved, one line each. For a long check, say it takes minutes first; a stated tool limit cites its source and a workaround.
6. Record each such claim with `ticket amend` (no `--after`). A claim whose fix changes scope goes to the user, and that ticket is stopped (RUNS.md item 4). When a shared format must change mid-build, `ticket amend` it in `<unit>/decisions.md` (`--after <D-n>`) and in every ticket that copies it, and tell each running agent of those tickets, with no question; when one of those tickets is merged, ask the user first.
7. Research the ticket needs: dispatch an agent (`deep_analysis` role, effort) to write `<unit>/research/NN-slug.md`, then run `ticket amend <ticket> 'research notes: <path>'` so the ticket carries the path, not the text.
8. Run `conduct next` first, and again after each merge (step 13's call), hand-back and user answer, with `--running` naming every ticket started and not merged (a handed-back one too), `--stopped` those waiting for an answer, and `--red` while the integration tip is red. Start the tickets it returns, showing one line each: `<NN-slug> | touches: <paths of its Touches: line>`. Its action: `start` starts its `tickets`; `wait` starts nothing and goes on waiting for the running tickets; `ask_user` asks its `stop`, except `in_progress` resumes (confirmed in step 2), `frontier` returns to step 2 and `context_stop` runs here (first) or step 16 (here reruns without `--context`); `fresh_session` goes to step 15; `finish` goes to Finish; `done` stops.

## Run

9. Per ticket that starts: one chapter (`mark_chapter`, if the tool exists) and `log add` with `start <NN-slug>`. Once per session, right after the first start, run `worklog name <key> conduct --ticket <NN>`, with `<NN>` the two-digit prefix of the first ticket. Unless it builds inline (RUNNER.md), make its worktree (RUNS.md) and dispatch its `anomaly:runner` (`orchestrate` role, effort) with the ticket's absolute path, that worktree as the checkout, "stop before Merge", "last review: no" ("yes" for a one-ticket unit), "full verify: at finish", "asks: at finish" (for a unit with more than one ticket, never for a one-ticket unit), and the fence card text. With `writable: worktrees — no`, dispatch each runner with the Agent tool's `isolation: "worktree"`, the ticket branch and the integration tip, and its own harness worktree as the checkout. That runner's first command is `git switch -c <ticket branch> <integration tip>` (`git switch --ignore-other-worktrees <ticket branch>` when the branch exists). A fix round goes to the owning runner by agent ID (the host's message tool), since the main session cannot write git state in its worktree, a merge conflict too: send it the conflicted files. A leftover worktree, and a branch it still holds, is named and left to the harness sweep. With `writable: worktrees — no`, enter `<wt>` with the host's enter-worktree tool by the same name for each merge, before build's Merge step 1, and leave it with the host's exit-worktree tool (action `keep`) after Merge step 5, before build's Close and any `<unit>` or home write; push and diff stay `git -C <wt>`. Follow RUNNER.md for its hand-backs and the inline fallback. `look` tickets: LOOK.md.
10. With a remote, before the first push of a unit (no `push` line in `log.md` yet), with `outward_confirm` at `ask`, show the branch name and the commit subjects and wait for a yes, and at `auto` skip the stop. A later push of the same unit does not stop. With a remote, after each merge, run a plain `git -C <wt> push -u origin <branch>`, never the base or default branch and never forced; print a refused push and do not retry. Then run `log add` with `push <sha>`. Skip `check pre-push` here because step 19 writes the gate lines. When `log.md` has no earlier `push` line, run `anomaly:ship` for the draft MR with `<wt>` as the checkout and the integration branch checked out, and the preflight card text.
11. When the `ci` port is off its core default, run `ci watch <tip> --max-min 30` in the background after each push. Never hold the report for it; treat its result as a later event. Exit 3 runs it again; exit 5 runs once more (if still 5, say so and go on); exit 6 (CI tool denied) is no red tip: say CI not checked and go on; exit 1, 2, or 4 is a red tip; on 1, read the failure lines it prints, with no `ci log` after it. On a red tip, pass `--red` and ask the user at once. Until the fix is green, no ticket starts or merges, and running agents go on to their hand-back.

## Report

12. Run one `log add` with several texts for `merge <NN-slug>` and `stop <why>`, one text each, with no cost numbers.
13. Run `measure --quiet` once and print nothing about it; a nonzero exit neither stops the run nor prints a line. Then run `conduct next`, after a merge with `--merged <NN>`; print `merged_line` after each merge and the `report` lines at each stop; on `report_error` only, run `worklog add`, then `conduct next` again. With an MR, add one more line: `MR size: <n> changed lines` (plus `, over budget` when n passes the `budget mr_lines` line of `ports`), where n is insertions plus deletions from `git -C <wt> diff --shortstat <base>...HEAD`, never a question; without an MR, print nothing about size.

## Go on or stop

14. Stop for a scope change (except a shared format change, step 6), a red tip, the ready gate, or the `outward_confirm` stop of step 10. Ask held `decision` Amended lines (from a close summary, Branch tip, or inline build) in one yes at the next real stop (one asking the user), then `ticket amend` each (a no writes none); one for a ticket about to start makes its start a real stop. For unasked auto choices, run `log add` with `auto: <stop> → <choice>` (`context_stop → fresh_session`), and list the `auto:` lines in the next stop report. At a stop, offer next steps as buttons if a question tool exists, else text. Every stop of a run (a blocker, an `anomaly:` line, a red tip, a scope change, or a failed verify) first writes `worklog add` if this run wrote none.
15. Pass context tokens as `<estimate>` in `conduct next`. On `fresh_session`, after any report, ask held `decision` lines in one yes, then run `log add` with `fresh session` before step 16's question; with none held, write the line and go to step 16 at once.

## Fresh session

16. Fill KICKOFF.md (unit folder, branch, `<wt>`, base, next tickets, stopped tickets with their questions, open wave proofs, and open decisions). In the desktop app, run `worklog name <key> conduct` (`--ticket` the first entry of the `tickets` of `conduct next`; none when the action carries none, as `fresh_session` and `finish`), show the text and ask whether to start a new session with it, and start it only on the user's yes, as boundaries.md says (a fresh session the user just picked at `context_stop` is that yes, never an `auto:` choice), with the name (the text after `session name: `) as its title; a no starts nothing; on plain CLI, only show the text. Detach the started session as boundaries.md says. After the detach, `log add` writes `detached <session id>`, or `detach refused: <reason>` when the host refuses it. Never run `/clear`.

## Finish: `frontier` says the unit is finished

Steps 17-20, the finish: read [FINISH.md](FINISH.md) when `conduct next` says `finish`, or step 2 sends you here. An item meant for the finish is recorded with `held add`, never as a note in `log.md`.
