---
name: build
description: Takes one ticket from a red acceptance test to a reviewed, verified --no-ff merge into the integration branch. Model-invocable; acts only on an explicit request from the user or conduct.
allowed-tools: Bash(anomaly *)
---

# build

Explicit request only (user or `conduct`). Read only the ticket and `seams.md`, never the spec or stories. For a `look`, `measure`, or `docs` AC, load [ROUTES.md](ROUTES.md).

## The CLI calls

One plain command each, in this exact form: no chains, inline code, pipes into an interpreter, heredocs, or redirection. Free text goes in single quotes; write `'` as `’`. Omit `--session` when the host env sets it; otherwise pass the token from `SessionStart` or `build start`'s `session:` line. `<checkout>` is the integration branch's checkout. Every `.anomaly` edit goes through the CLI, never Write, Edit, or the shell, except the `<key>-repro` script `diagnose` writes.

```
anomaly build start <unit folder>/NN --feature <work-unit key> --ticket <NN> --repo <a repo checkout>
anomaly ports --repo <a repo checkout>
anomaly preflight --repo <a repo checkout>
anomaly ticket adhoc '<task>' --repo <checkout>
anomaly frontier <work-unit folder>
anomaly ticket set-status <unit folder>/NN in-progress
anomaly ticket red <unit folder>/NN <sha> <test paths> --repo <checkout>
anomaly build verify <unit folder>/NN <tip sha> --integration <integration tip> --repo <checkout>
anomaly build verify <unit folder>/NN <tip sha> --integration <integration tip> --repo <checkout> --green
anomaly ci log <integration tip> --repo <checkout>
anomaly check pre-merge <unit folder>/NN --head <ticket tip> --onto <integration branch> --repo <checkout>
anomaly seams prune <seams.md> --merge <merge sha> --repo <checkout>
anomaly seams add <seams.md> --name '<seam>' --owner '<owner>' --replaces '<old way>' --ticket <NN>
anomaly build close <unit folder>/NN --feature <work-unit key> --session <session-id> --branch <ticket branch> --merge <merge sha> --open '<items>' --suites <n> --type-checks <n> --reviewer-passes <n> --high <n> --fix-rounds <n> --model-pick-accepted <n> --model-pick-rejected <n> --model-pick-wide-accepted <n> --model-pick-wide-rejected <n> --docs <work-unit folder> --ticket <NN> --repo <checkout>
anomaly held add <work-unit folder> --ticket <NN> --severity <Low-Nit-or-Medium> --lens <lens> --at <path:line> --problem '<problem>' --fix '<fix>' --kind <fix-or-ask> --ask '<reason, kind ask only>'
anomaly finding add <work-unit folder> --ticket <NN> --severity <Medium-Low-or-Nit> --lens <lens> --at <path:line> --problem '<problem>'
anomaly log add <work-unit folder> --stage build '<event>'
anomaly lens tally sum --session <session-id>
anomaly observe apply --file <printed path>
```

## Start

1. Pass "build 01" as `<unit folder>/NN` (`.anomaly/<work unit>/01`), or a path. The work-unit key is that folder's name. Run `build start`, which runs `worklog start` through `ticket gate`.
2. Read its `ports` output. If its `commit` or `branch` value holds `<key>`, use the ticket key (the key line of `ticket show`). With no key line, use the port's no-ticket fallback, else stop and ask; stop on a placeholder. If `command verify` is unresolved, stop here and ask the user for the command, naming the `repo override` path and its `verify:` key; never guess. A standalone `build` (no `conduct` runner above it) runs `preflight` at its start and puts the card text into its briefs. Under a runner the card is the text of the runner brief, passed as text into the `implement`, `fix`, `test-writer` and `ui-check` briefs. A standalone `build` stops on a `blocked:` reply from an agent: show its command and both routes (your own terminal, or ask your admins), and never re-dispatch the agent or do its work.
3. Check `ticket gate`: exit 1 means blocked and exit 2 means error, so stop (on the changed-main-line `error:`, also ask the user). Run each `fix:` command it prints, then gate again with no stop. Stop if already `Status: done`. On resume, if `git log --first-parent --format=%H%x20%s <integration>` (step 6) lists `merge <NN-slug>`, skip to Close with that sha (after Merge step 5 if the branch exists). Skip any step whose ticket line exists (`Red:`; `Verified:` or `Green:` only if it names the current ticket tip). An inline resume of a behaviour UI ticket still runs Verify step 4's `ui_check`. On resume, skip the review only when `check pre-merge --head <ticket tip> --onto <integration branch>` accepts the `Reviewed:` commit, also an older one (exit 0 or 1, and it prints no `Reviewed:` line).
4. On an under-specified ticket, stop and ask; never widen scope. Take stack and size from the ticket, else ask.
5. Run `ticket set-status` with `in-progress`.
6. The integration branch is `Base:` from `ticket show`, else the `branch` pattern with the work-unit key as slug. Create it once: fetch, then branch from `origin/<repo base>` (or the local base with no origin).
7. The ticket branch is the `branch` pattern with the ticket's slug, branched from the integration tip; if it exists, `git switch` to it. Never commit on the base or integration branch.

## Light path: a free-text task

Read [LIGHT-PATH.md](LIGHT-PATH.md) for a free-text task.

## Red first, for `behaviour` ACs

1. Dispatch the `test_writer` port for the stack on the `implement` role and effort; the core default brief is [TEST-WRITER.md](TEST-WRITER.md).
2. Run the test and confirm it is red for the right reason (a missing feature).
3. Commit it alone, then run `ticket red <sha> <paths>`.

For an untagged docs-only ticket, skip the red step and run `ticket red --changed '<why>'`. Before any later test-file change, run `ticket red --changed '<reason>'` first.

## Implement

Dispatch the `implementer` port for the stack with [BRIEFS.md](BRIEFS.md) filled, on the `implement_wide` role if `Model:` says so, else `implement`, and effort. In a worktree, follow and pass on [WORKTREE.md](WORKTREE.md). When `host subagent_resume = true` (from `ports`), send follow-ups and resumes at once to the same agent; when `host subagent_resume = false`, dispatch a fresh agent instead. A later build of a ticket's open findings in the same session, after its close, resumes the same test writer, implementer and reviewer by agent ID with a full new brief, not fresh dispatches (when `host subagent_resume = true`; fresh dispatches when `false`); the test writer still never implements. On an "interim" notice, check the branch now.

## Shared close

Review → verify → CI check → merge → close. For "stop before Merge" (a runner of `conduct`), run Start through verify and the CI check (here a CI check that would stop is reported with the tip and does not stop the hand-back), then hand back the ticket branch tip without merging. `conduct` then enters at Merge with it: no Start (no second `worklog start`, no `git switch` of `<wt>`), no Implement; take key, `ports`, and branches as Start says; run the CI check on the current integration tip first; Close takes the runner's counts.

**Review**. Run `anomaly:review` in ticket mode (or combined mode for docs-only, small-diff, or ROUTES.md cases) on `<integration>...<ticket tip>`, with its inputs, the open tickets calling this code, "asks: at finish" when build has it, and "last review: no". A fix round with a Blocker, High or Medium open stays with the same warm implementer (or a fresh implementer when `host subagent_resume = false`) until none are open or `high_cap` stops. A fix round of only Low or Nit findings goes to a fresh `anomaly:fix` on the `implement` role and effort, with [BRIEFS.md](BRIEFS.md) filled and its fix-round line included for the ticket, the findings, and the diff. After any fix round, run a delta round, except after the fix of a delta round's Lows and Nits by a fresh `anomaly:fix` (Lows that ride along with a Medium's fix get its delta round): run the touched tests, then `ticket reviewed` on the new head; no delta round follows. After each fix round at a ticket, a delta round's fix included, run `finding add` once for each Medium, Low or Nit finding the round fixed; skip a line it refuses as already in `findings.md`, and on any other refusal stop and ask the user (a `stop:` question in a runner). Without `asks: at finish`, before the merge, fix each cheap Low and Nit finding on the ticket branch, a delta round's included ([delta-rounds.md](../review/delta-rounds.md)), and ask only about items that need a decision. With `asks: at finish`, a Low, Nit or Medium whose fix needs a decision is recorded with `held add`, kind `ask`, and none is asked at the ticket; every other Low and Nit is fixed at the ticket, a delta round's included. With it, the `unverified` mark stays in `--problem`. If a Blocker, High or Medium stays open after 2 fix rounds, `high_cap` (`ports` line) asks: one more round, or a simpler design (stopping the ticket)? At `auto`, run one more round once per ticket and run `log add` with `auto: high_cap → one more round`; if still open, ask.

**Verify**, after the last review fix (pending verdict). Run each step that applies:
1. Run the agent's touched tests.
2. Run one full verify: start `command verify` with `run_in_background` (no changed-only selection, even after agent green) and wait for its notice before `ticket verified`. The ticket tip does not move while it runs. Without "stop before Merge", step 4's behaviour `ui_check` runs at the same time and `ticket verified` runs after both pass. For `look` ACs, follow ROUTES.md.
3. If `Tests:` says e2e, run `command e2e` on the area specs plus `--only-changed`; full e2e runs only in CI.
4. If `Tests:` says UI, run the `ui_check` port (`anomaly:ui-check` on the `browse` model role and effort); the core default brief is [UI-CHECK.md](UI-CHECK.md), loaded only then. Pass it the `app` lines of `ports` and the fence card text. Without "stop before Merge", on a behaviour ticket with UI ACs, run it with step 2. `look` ACs: ROUTES.md. With "stop before Merge", that behaviour UI check does not run in Verify: it runs at the merge turn, after any tip merge and before its merge; not met is one failed try: fix, delta round, touched tests, `build verify --green` on new tip, new check. It writes no `ticket proof` line. After any UI fix, `ticket red --changed` if a `Red:` test changed, before the delta round. With `asks: at finish`, `held add` each look report difference: kind `fix`, lens `look`, severity Low.
5. If the ticket asks for one, run one real-data probe on a copy.

With no `Tests:` line, run steps 1-2, step 3 if the area has e2e specs, and step 4 for a UI ticket. On a failure only in untouched files, re-run them alone once: green means a flake (`asks: at finish`: `held add`, kind `ask`, lens `verify`, severity Low; else `--open`), red is real (pending verdict). On a real failure, the ticket's first implementer fixes it, then run a delta round and verify again. Then run `build verify`. With the input line `full verify: at finish`, run the touched tests (step 1) and, when it applies, step 4's `ui_check` with them, start no `command verify`, and run `build verify --green` instead. With `full verify: at finish`, each verify again is the touched tests, not `command verify`.

When a step names `command wide_tests`: unset runs the touched tests only; a command that cannot start, or runs longer than 10 minutes, counts as red.

**CI check**. Run `ci log` (in `build verify`, or alone) on the integration tip. Exit 0 merges (say "no CI gate" if printed). Exit 1 stops. Exit 3 (running), 5 (no pipeline) or 6 (CI not checked) merges and says so (`build verify`'s stop line is expected). At 6 with a unit folder, `log add` one `ci not checked <NN-slug>`. Exit 2 or 4 stops and reports, never green.

**Merge**, on the integration branch:
1. Run `check pre-merge`. A failed line or exit 2 blocks the merge.
2. Run `git merge --no-ff -F <msg file> <ticket branch>`, subject `chore(<scope>): merge <NN-slug>`.
3. On a conflict (after `git merge --abort`, if one ran) or at a merge turn that misses the tip, the ticket's first implementer merges the integration tip into its branch; run the touched tests and `command wide_tests`. After a conflict or red test, `ticket red --changed` first when a `Red:` test file changed, then the review's conflict-merge round (naming the conflicted files or the fix). Run `command verify`, then `build verify` on the new tip (with `full verify: at finish`, the touched tests, not `command verify`, and `build verify --green`); return to step 1, or with "stop before Merge" hand back the new tip.
4. If a lockfile changed, name each new dependency to the user, then run `command install`. If codegen inputs changed, run `command codegen` (pending verdict).
5. Run `git branch -d <ticket branch>`. Never push.

**Close** (seams pending verdict):
1. Run `seams prune`. Ask the user on an `ambiguous:` line.
2. Run `seams add` per new single-owner seam after grepping for a second owner, with owner as `` `<path>` (`name`, …) ``.
3. Run `ticket result` with `--branch` and every count, 0 included (on resume, only the counts you know); `--open` lists flakes and kept findings, if any; with `asks: at finish` it is `none`. With `full verify: at finish`, pass `--suites 0`.
4. Add `lens tally add --lens model_pick` for an `implement` ticket (`implement_wide` adds no `model_pick` line; no `Model:` line counts as `implement`): at 2 or more fix rounds (`--fix-rounds`), pass `--model-pick-rejected 1`, else `--model-pick-accepted 1` (the other 0). For an `implement_wide` ticket, add `model_pick_wide` alike: at 2 or more fix rounds pass `--model-pick-wide-rejected 1`, else `--model-pick-wide-accepted 1`. On resume (count unknown), add no line.
5. Run `build close`, which runs steps 3 and 4 (with no line, omit `--model-pick-*`) and then `worklog add`. A `saved later:` line is no failure, and the command is never run again outside the sandbox. A `build close` that stopped after a step that writes is never run again: after any other close failure (a denied write at `ticket result` too), stop and ask.
6. After the close, if your caller said "last review: yes" (the user, or `conduct` with one ticket), or the user said nothing on it and, asked "last ticket of the session?", says yes (at `last_ticket` `auto`, answer yes if `frontier` lists no startable ticket, exit 1 included, and run `log add` with `auto: last_ticket → <yes|no>`), run `lens tally sum` and then `observe apply --file <printed path>` (`observe apply` is not run after a `saved later: lens sum` line), and, only if the user called you directly (not `conduct`), run `anomaly:observe` in auto mode.

Only these ticket lines and `seams.md` change.

## Commits

Follow the Commits rule of [BRIEFS.md](BRIEFS.md), including merge messages; on the light path, use the adhoc stem for `<NN>`.
