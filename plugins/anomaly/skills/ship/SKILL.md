---
name: ship
description: Takes one MR from a clean tree to ready: docs gate, body, push, CI, tracker re-check. Model-invocable; acts only on an explicit request from the user or conduct (draft and ready).
allowed-tools: Bash(anomaly *)
---

# ship

Explicit request only (user or `conduct`), draft or ready. `<target>`: a work unit folder or a light-path ticket.

## The CLI calls

One plain command each, in this exact form: no chains, inline code, or redirection. Omit `--session` when the host env sets it; otherwise pass the token from `SessionStart` or `worklog start`'s `session:` line. `<checkout>`: the integration branch's (light path: the start branch's). `<main>`: the first path of `git -C <checkout> worktree list`.

```
anomaly worklog start <key> ship
anomaly ports --repo <checkout>
anomaly check pre-push <target> --repo <checkout>
anomaly mr reviewed <work unit folder> <head> --repo <checkout>
anomaly mr verified <work unit folder> <head> --repo <checkout>
anomaly ticket reviewed <ticket> <head> --repo <checkout>
anomaly ticket verified <ticket> <head> --repo <checkout>
anomaly docs scan <base>...<head> --repo <checkout>
anomaly mr body <target> --draft --repo <checkout>
anomaly mr body <target> --docs-gate '<result>' --repo <checkout>
anomaly mr put <target> --repo <checkout>
anomaly mr put <target> --confirmed --repo <checkout>
anomaly ticket amend <ticket> '<waiver>'
anomaly ci watch <head> --repo <checkout>
anomaly mr ready <target> --repo <checkout>
anomaly mr ready <target> --confirmed --repo <checkout>
anomaly mr show <target> --repo <checkout>
anomaly mr cleanup <target> --repo <main>
anomaly worklog add --feature <key> --stage ship --session <session-id> --docs <work unit folder>
```

## Steps

1. Run `worklog start` (key: the unit folder name, or the ticket file name without `.md`) and `ports`. `<base>` is `origin/<repo base>` when a remote exists, else `<repo base>`. If `git -C <checkout> status --short` is not empty, stop with no question.
2. Run `check pre-push` before every push. Exit 0 goes on. Exit 2 with no `mr.md` at a draft's first push goes on; any other exit 2 stops. Exit 1 with `no Reviewed: line` or `no Verified: line` stops with no question. Exit 1 with `is not the head being pushed` runs `anomaly:review` delta since the last reviewed sha and one verify (`command verify`); with no open Blocker or High and a green verify, record `<head>` (unit: `mr reviewed`, `mr verified`; light path: `ticket reviewed`, `ticket verified`) and check again, else stop. Any other exit 1 stops.
   On the light path, build's `--no-ff` merge makes the head a merge commit, so the first run exits 1 with both stale. Do the same, using delta `<ticket tip>...<head>`.
3. For a draft MR, run `mr body <target> --draft`. For the ready gate, follow [DOCS-GATE.md](DOCS-GATE.md) to get `<result>`, then run `mr body <target> --docs-gate '<result>'` (light path: no `--docs-gate`). (pending verdict, short-mr-body-written-once) Never edit the body file.
4. Before the first push of a unit (no `push` line in `log.md` yet, light path: it pushes twice, draft then ready, and only the first push stops), with `outward_confirm` at `ask`, show the branch name and the commit subjects and wait for a yes, and at `auto` skip the stop. A later push of the same unit does not stop. Push with a plain `git -C <checkout> push -u origin <branch>`, never the base or default branch and never forced. Print a refused push and do not retry. With no `origin`, skip the push.
5. With `outward_confirm` at `ask`, before `mr put` and before `mr ready` show the exact MR title and body and wait for a yes, and at `auto` skip the stops. After the yes, add `--confirmed` to that `mr put` or `mr ready` call, and at `auto` add none. Run `mr put <target>` with the integration branch checked out to open a draft MR or replace only the body. For `mr ready`, run `git -C <checkout> fetch` and `mr show <target>` and read its `mergeable:` line before the `outward_confirm` stop, so the user never approves a ready step that the check then refuses (no MR tool or `origin`: skip `mr show`, light path: skip the fetch and `mr show`); a held-line refusal of `mr ready` sends the unit back to conduct's finish questions. When the line says `conflicting`, the MR is not mergeable: say, naming the conflict, that the MR has a merge conflict with its base, and do not go on to `mr ready`. When the line says `unknown (no detailed_merge_status)`, tell the user to check the MR in GitLab and mark it ready by hand, and stop the same way. When the line says any other `unknown`, say that the state is not known yet and stop before the `outward_confirm` stop and `mr ready`, and never run `mr show` again. On exit 6 of `mr put`, `mr ready` or `mr show`, show its `run in your own terminal:` line unchanged and wait for the user; never run that command again, nor `glab` yourself. Then check: a `put` with no `MR:` line before the call left one in the MR file (`mr.md`; light path: `<ticket name without .md>.mr.md`); a `put` that replaces a body passes when the user says it is done; `ready` of a work unit passes when the `Ready:` line names the current head; `ready` on the light path passes when the user says it is done; for `show`, the user pastes the output and you read its `mergeable:` line as above. When the check fails, show the line again, wait and do not go on.
6. For a draft MR, run `worklog add` (light path: no `--docs`) and stop.
7. For a ready MR, after `mr put`, run the CI wait and then the tracker re-check, both in the file of step 3.
8. Run `mr ready`, right after its `outward_confirm` stop from step 5, and `mr show` (with no MR tool or `origin`, skip `mr show`; on the light path, skip both); exit 6: step 5, but after this `mr show` show the line and go on. The MR is the user's merge. After `mr ready` succeeds (or passes the step 5 check) and any `mr show`, only when `<checkout>` is a linked worktree, run `git -C <main> worktree remove <checkout>`; the main checkout is never removed. With `writable: worktrees — no` (conduct's preflight card), no remove: say the worktree is left to the harness sweep. A refused remove (changed or untracked files) keeps the worktree and prints git's reason; never pass `--force`. When the user says the MR is merged, run `mr cleanup <target>`. Before you call a branch merged or unmerged, run `git -C <checkout> fetch` and compare it with `origin/<base>`.
9. Offer `/anomaly:observe` and then `/clear`, one line each, unless `conduct` called you and `observe_offer` is `auto` (conduct offers `/clear`). Run `worklog add`.

`mr body` owns the body shape. A unit's:

```
Title: feat(no-ticket): Let customers repeat a bakery order

## Why

Customers retype the same bread order each week and want one tap to repeat it.

## What changed

- a Reorder button on each order history row

## Acceptance criteria

2 of 3 covered; missing: AC-3

## Accepted by owner

- the cart total is not updated — accepted: next release (ticket 01)

## Tested

- Over the merged tickets: full suites 0, type-checks 1, reviewer passes 2, High 0
- Full verify at the finish: passed on <sha>
- Docs gate: clean
- no CI ran

## How to review

Review the commits one at a time, in order:
- chore(no-ticket): merge 01-reorder-button
```
