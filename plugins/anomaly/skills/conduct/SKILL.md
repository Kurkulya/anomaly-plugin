---
name: conduct
description: Drives every ticket of one work unit through anomaly:build on one integration branch, then to the ready gate. Model-invocable; acts only on an explicit request from the user.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" *)
---

# conduct

Explicit request only. [AC-15] One work unit = one branch = one MR. [O2] State lives in ticket files and git: resume from them. [O1] The tracker is read-only. [O46] A user change to a ticket that is not done is a `ticket amend`; a changed AC or decision: `ticket amend` with `--after` on `<unit>/stories.md` or `<unit>/decisions.md`, no hand edit. [O51, N5]

`<unit>`: the unit folder by absolute path in the main checkout (`.anomaly/<unit>/`); it is not in the worktree. `<main>`: the main checkout. `<wt>`: the integration worktree.

## The CLI calls

One plain command each, exactly this form: no chains, inline code, heredoc or redirection. Free text in single quotes; write a ' as ’. No `python`: try `python3`. Leave `--home` as written; unfilled, it falls back to the default home. [N12]

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" worklog start <key> conduct --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ports --home '${user_config.home}' --repo <main>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" frontier <unit>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ticket show <unit>/NN --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ticket gate <unit>/NN
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ticket amend <unit>/NN '<claim and what is true now>'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ticket amend <file> --after <AC-n/D-n/T-n> '<text>'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ticket open <unit>/NN '<still open, or none>'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" log add <unit> --stage conduct '<event>' '<next event>'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ci watch <tip> --max-min 30 --home '${user_config.home}' --repo <wt>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" worklog add --feature <key> --stage conduct --session ${CLAUDE_SESSION_ID} --docs <unit> --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" measure --quiet --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" conduct next <unit> --json --context <estimate> --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" mr reviewed <unit> <tip> --repo <wt>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" mr verified <unit> <tip> --repo <wt>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" mr finish <unit> --open '<item>' --breaking '<item>'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" mr cleanup --repo <main> --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" preflight --home '${user_config.home}' --repo <main>
```

## Start

1. `worklog start` (key: the unit folder name). `ports`: `repo base` is the base; `<base>` is `origin/<repo base>` when `repo name` has source `origin` (a remote exists), else `<repo base>`. No remote: no push, MR or CI step, no override question; `ports` alone decides. [N4, N6, AC-24] Then `mr cleanup` with no target: show its lines, and its exit code never stops the start. [AC-28, D-31] Then `preflight` once: its card text goes into each runner brief, never saved to a file. [AC-22, D-18]
2. `frontier`: show its `warning:` and `error:` lines. [O3] Exit 1: name the blockers, stop. [O48, AC-14] Exit 2: print the `anomaly:` line, stop. A finished line, or only "waits for a person" or "is not ready-for-agent" lines: name those, step 3, then Finish. An in-progress ticket: ask the user to confirm no other session runs it, then resume it. [O4, O12, AC-12]
3. Integration branch: the first ticket's `Base:` (`ticket show`), else the `branch` port with the unit key as slug. A key placeholder in the port value is the `<ticket key>` from the key line of `ticket show`; stop if it is missing or a placeholder. Make sure `.worktrees/` is in `.git/info/exclude`, once, before the first `git worktree add`. Once: `git -C <main> worktree add <wt> -b <branch> <start>`; `<wt>` is `<main>/.worktrees/<repo name>-<key>/`, never beside `<main>`; `<start>` is `<base>` after `git fetch` (no remote: the local base). Existing: reuse the worktree that `git -C <main> worktree list` shows for `<branch>`, wherever it sits, and that path is `<wt>`; branch exists, no worktree: `git -C <main> worktree add <wt> <branch>`. `<main>` stays on the base branch. With `writable: worktrees — no` from `preflight`, `<wt>` is the integration worktree you enter with `EnterWorktree` (name `<repo name>-<key>`, `<key>` the unit key), not one you add with `git worktree add`, and run `git switch <branch>` in it (`git switch -c <branch> <start>` when the branch is new), then leave it with `ExitWorktree` (`keep`) after `command install`. With `writable: worktrees — yes`, `not checked: worktrees` or `sandbox: none`, `git worktree add` under `<main>/.worktrees/` stays. Then `command install` from `ports`, once, in `<wt>`. [O5, O6, O7, AC-13, D-11]

## Plan, before each wave

4. The wave is the startable tickets in frontier order. `ticket gate` each: exit 0 runs; 1 waits, never built ahead; 2 prints the `anomaly:` or `error:` line, stop. A held ticket becomes a `-2` part (its `Base:`) only on the user's word, as a `ticket amend` line. [AC-26, D-20, O33]
5. `anomaly:facts` (`explore` role: model, effort if set) checks the wave's code claims and returns only the claims that are false or moved, one line each. [O14, L3, AC-16] A long check: say it takes minutes first; a stated tool limit cites its source and a workaround. [N7]
6. Each such claim: `ticket amend`, no `--after`. A claim whose fix changes the scope goes to the user; the wave waits. [O14, AC-17]
7. Research the wave needs: an agent (`deep_analysis` role, effort) writes `<unit>/research/NN-slug.md`; `ticket amend <ticket> 'research notes: <path>'` puts the path, not the text, on the ticket build reads. [O13, D-6, AC-20]
8. Show the plan: one line per ticket, `<NN-slug> | touches: <paths of its Touches: line>`. [N7, AC-18] `conduct next` (step 14's, or run it): `wave` runs its `tickets` (`parallel`: PARALLEL.md); `ask_user` asks its `stop`, but `in_progress` resumes (step 2 confirmed it); `frontier`: step 2; `parallel_pick`: show `tickets`, run the pick; `context_stop`: here (first) or step 16, here reruns it without `--context`; `finish`: Finish; `done`: stop; `fresh_session`: step 15. [O44, AC-19, N1]

## Run

9. One chapter per wave (`mark_chapter`, if the tool exists). [O18] `log add` `wave <n>: <tickets>`, n = the `wave` lines of `log.md` plus 1. [O16] `anomaly:runner` per ticket in frontier order (`orchestrate` role, effort): the ticket's absolute path, `<wt>` as the checkout, "last review: no" (a one-ticket unit: "yes"), the fence card text. With `writable: worktrees — no`, dispatch each runner with the Agent tool's `isolation: "worktree"`, "stop before Merge", the ticket branch and the integration tip, and its own harness worktree as the checkout. That runner's first command is `git switch -c <ticket branch> <integration tip>`. A fix round goes to the owning runner by SendMessage, since the main session cannot write git state in its worktree, a merge conflict too: send it the conflicted files. A leftover worktree is named and left to the harness sweep. With `writable: worktrees — no`, after a runner's Branch tip run `anomaly:build` with the ticket, `<wt>`, "last review: no", "enter at Merge: branch <ticket branch>" and the hand-back's counts and lines. With `writable: worktrees — no`, enter `<wt>` with `EnterWorktree` by the same name for each merge, before build's Merge step 1, and leave it with `ExitWorktree` (action `keep`) after Merge step 5, before build's Close and any `<unit>` or home write (Merge step 3 conflict: `ExitWorktree` after `git merge --abort`, enter again before step 1); push and diff stay `git -C <wt>`. The runner's hand-backs and the inline fallback: RUNNER.md. A stop of build stops the wave. A parallel wave with `look` tickets: WAVES.md. [AC-21, C1, Amended 2026-10-09]
10. With a remote, before the first push of a unit (no `push` line in `log.md` yet), with `outward_confirm` at `ask`, show the branch name and the commit subjects and wait for a yes, and at `auto` skip the stop. A later push of the same unit does not stop. With a remote, after each merge: a plain `git -C <wt> push -u origin <branch>`, never the base or the default branch, never forced; a refused push is printed, not retried. Then `log add` `push <sha>`. `check pre-push` is skipped: step 19 writes the gate lines. [O19, AC-23, Amended 2026-10-09] With no `push` line before this one in `log.md`: `anomaly:ship` for the draft MR, with `<wt>` as the checkout and the integration branch checked out, and the preflight card text. [O22, AC-25]
11. `ci` port off its core default: after each push, `ci watch <tip> --max-min 30` in the background. Never hold the report for it; its result is a later event. Exit 3: run it again; 5: once more, still 5: say so, go on; 1, 2 or 4: a red tip; on 1 read the failure lines it prints, no `ci log` after it. [O20, O28, AC-23]

## Report

12. One `log add` with several texts: `merge <NN-slug>` and `stop <why>`, one text each; no cost numbers. [AC-28]
13. `measure --quiet`, once; print nothing about it; a nonzero exit neither stops the run nor prints a line. Then `conduct next`: print the five lines of its `report` field; on `report_error` only: `worklog add`, then `conduct next` again. [N6, AC-32] With an MR, one more line: `MR size: <n> changed lines`, plus `, over budget` when n passes the `budget mr_lines` line of `ports`, n = insertions + deletions of `git -C <wt> diff --shortstat <base>...HEAD`, never a question; without one, nothing about size. [N2, N3, AC-29, AC-49]

## Go on or stop

14. No open decision, tip not red: the result of step 13's `conduct next`, no second call (`fresh_session` step 15, `finish` Finish), then step 4; step 8 acts on it. Stop for a scope change, a red tip, the ready gate, the `outward_confirm` stop of step 10. Held `decision` Amended lines (close summary, Branch tip, inline build): one yes at the next real stop (one asking the user), then `ticket amend` each; a no writes none; one for a ticket of the next wave makes that wave's start a real stop. Unasked: `log add` `auto: <stop> → <choice>` (`parallel_pick → parallel`, `context_stop → fresh_session`); the next stop report lists the `auto:` lines. At a stop, offer the next steps as buttons if a question tool exists, else text. [C2, Amended 2026-10-09] While the user decides, prepare the next claim check. [N1, O44, O43, AC-30] Every stop of a run (a blocker, an `anomaly:` line, a red tip, a scope change, a failed verify) first writes `worklog add` if this run wrote none. [AC-32]
15. `<estimate>` in `conduct next`: context tokens. `fresh_session`: after any report, held `decision` lines in one yes, then `log add` `fresh session`, before step 16's fresh-session card; none held: line and card at once, no question. [N13, L4, AC-31]

## Chip mode

16. Fill KICKOFF.md (unit folder, branch, `<wt>`, base, last wave, open wave proofs, next tickets, open decisions). Desktop app: a chip (`spawn_task`) with the text; plain CLI, or the argument `pilot`: print it as plain text, no chip. Never `/clear`. [O11, K1, AC-31, AC-60]

## Finish: `frontier` says the unit is finished

Steps 17-20, the finish: read [FINISH.md](FINISH.md) when `conduct next` says `finish`, or step 2 sends you here.
