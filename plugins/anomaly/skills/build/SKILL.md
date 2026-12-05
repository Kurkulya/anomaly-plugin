---
name: build
description: Takes one ticket from a red acceptance test to a reviewed, verified --no-ff merge into the integration branch. Model-invocable; acts only on an explicit request from the user or conduct.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" *)
---

# build

Explicit request only (user or `conduct`). [I35] Read only the ticket and `seams.md`, never the spec or stories. [AC-86] `look`, `measure` or `docs` AC: [ROUTES.md](ROUTES.md).

## The CLI calls

One plain command each, exactly in this form: no chains, inline code, pipe into an interpreter, heredoc or redirection. Free text goes in single quotes; write a ' as ’. No `python`: try `python3`. Leave `--home` as written; unfilled, it falls back to the default home. `<checkout>` is the integration branch's checkout. Every `.anomaly` edit goes through the CLI, never Write, Edit or the shell, except the `<key>-repro` script `diagnose` writes. [N12, I39]

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" build start <unit folder>/NN --feature <work-unit key> --ticket <NN> --home '${user_config.home}' --repo <a repo checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ports --home '${user_config.home}' --repo <a repo checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" preflight --home '${user_config.home}' --repo <a repo checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ticket adhoc '<task>' --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" frontier <work-unit folder>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ticket set-status <unit folder>/NN in-progress
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ticket red <unit folder>/NN <sha> <test paths> --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" build verify <unit folder>/NN <tip sha> --integration <integration tip> --home '${user_config.home}' --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ci log <integration tip> --home '${user_config.home}' --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" check pre-merge <unit folder>/NN --head <ticket tip> --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" seams prune <seams.md> --merge <merge sha> --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" seams add <seams.md> --name '<seam>' --owner '<owner>' --replaces '<old way>' --ticket <NN>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" build close <unit folder>/NN --feature <work-unit key> --session ${CLAUDE_SESSION_ID} --branch <ticket branch> --merge <merge sha> --open '<items>' --suites <n> --type-checks <n> --reviewer-passes <n> --high <n> --fix-rounds <n> --model-pick-accepted <n> --model-pick-rejected <n> --model-pick-wide-accepted <n> --model-pick-wide-rejected <n> --docs <work-unit folder> --ticket <NN> --home '${user_config.home}' --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" log add <work-unit folder> --stage build '<event>'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" lens tally sum --session ${CLAUDE_SESSION_ID} --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" observe apply --home '${user_config.home}' --file <name of the printed file>
```

## Start

1. Pass "build 01" as `<unit folder>/NN` (`.anomaly/<work unit>/01`), or a path. Work-unit key = that folder's name. `build start`: `worklog start` to `ticket gate`. [I1]
2. Its `ports`. If its `commit` or `branch` value holds `<key>`, use the ticket key (key line of `ticket show`); no key line: the port's no-ticket fallback, else stop and ask; a placeholder: stop. [I2] Unresolved `command verify`: stop here and ask the user for the command, naming the `repo override` path and its `verify:` key; never guess. A standalone `build` (no `conduct` runner above it) runs `preflight` at its start and puts the card text into its briefs. Under a runner the card is the text of the runner brief, passed as text into the `implement`, `fix`, `test-writer` and `ui-check` briefs. [AC-22, D-18] A standalone `build` stops on a `blocked:` reply from an agent: show its command and both routes (your own terminal, or ask your admins), and never re-dispatch the agent or do its work. [AC-16, D-5]
3. `ticket gate`: exit 1 blocked, 2 error: stop (on the changed-main-line `error:` also ask the user). Run each `fix:` command it prints, then gate again, with no stop. Already `Status: done`: stop. Resume: `git log --first-parent --format=%H%x20%s <integration>` (step 6) lists `merge <NN-slug>`: skip to the Close with that sha, after Merge step 5 if the branch exists. Skip a step whose ticket line exists (`Red:`; `Reviewed:`, `Verified:` only if it names the current ticket tip). [I5, I6]
4. Under-specified ticket: stop and ask; never widen scope. [I37] Stack and size come from the ticket, else ask. [K2]
5. `ticket set-status in-progress`. [I7]
6. Integration branch = `Base:` from `ticket show`, else the `branch` pattern with the work-unit key as slug. Create it once: fetch, then branch from `origin/<repo base>` (no origin: the local base). [I3, I4]
7. Ticket branch = the `branch` pattern with the ticket's slug, from the integration tip; if it exists, `git switch` to it. [I6] Never commit on the base or the integration branch. [I8]

## Light path: a free-text task [N8, N9, AC-39]

Read [LIGHT-PATH.md](LIGHT-PATH.md) for a free-text task.

## Red first, for `behaviour` ACs [N7, AC-32]

1. Dispatch the `test_writer` port for the stack, `implement` role, effort; core default brief: [TEST-WRITER.md](TEST-WRITER.md).
2. Run it; confirm red for the right reason (a missing feature).
3. Commit it alone; `ticket red <sha> <paths>`.

Untagged docs-only: no red step; `ticket red --changed '<why>'`. A later test-file change: `ticket red --changed '<reason>'` first.

## Implement [I10-I14]

Dispatch the `implementer` port for the stack with [BRIEFS.md](BRIEFS.md) filled, `implement_wide` role if `Model:` says so, else `implement`, and effort. In a worktree, follow and pass on [WORKTREE.md](WORKTREE.md). Follow-ups and resumes at once: SendMessage to the same agent. A later build of a ticket's open findings in the same session, after its close, resumes the same test writer, implementer and reviewer by SendMessage with a full new brief, not fresh dispatches; the test writer still never implements. An "interim" notice: check the branch now. [N3]

## Shared close

Review → verify → CI check → merge → close. "Stop before Merge" (a runner of `conduct`'s parallel wave): Start through verify and the CI check, then hand back the ticket branch tip without merging. `conduct` enters at Merge with it: no Start (no second `worklog start`, no `git switch` of `<wt>`), no Implement; key, `ports` and branches as Start says; first the CI check on the current integration tip; the Close takes the runner's counts. [P7, D-49]

**Review** [I20, I21]. `anomaly:review` in ticket mode (combined: docs-only, small diff, ROUTES.md) on `<integration>...<ticket tip>`, with its inputs, the open tickets calling this code, and "last review: no". A fix round with a Blocker or High open stays with the same warm implementer until none open or `high_cap` stops; a fix round of only Medium, Low or Nit findings goes to a fresh `anomaly:fix` on the `implement` role and effort, with [BRIEFS.md](BRIEFS.md) filled, its fix-round line included, for the ticket, the findings and the diff; any fix round gets a delta round. Before the merge, fix each cheap Low and Nit finding on the ticket branch, except one that [delta-rounds.md](../review/delta-rounds.md) sends to `Open:`, and ask only about items that need a decision. A Blocker or High open after 2 fix rounds: `high_cap` (`ports` line) asks: one more round, or a simpler design (the ticket stops)? `auto`: once per ticket, `log add` `auto: high_cap → one more round`; still open: ask.

**Verify**, after the last review fix (pending verdict, I15). Each step that applies:
1. The agent's touched tests.
2. One full verify: `command verify` with `run_in_background`, no changed-only selection, even after agent green, and wait for its notice before `ticket verified`; the ticket tip does not move while it runs; behaviour ticket with UI ACs: step 4's `ui_check` runs at the same time, `ticket verified` after both pass; `look` ACs: ROUTES.md (wave check only in a wave). [I16, I18]
3. `Tests:` says e2e: `command e2e` on the area specs plus `--only-changed`; full e2e only in CI. [I17]
4. `Tests:` says UI: the `ui_check` port, `anomaly:ui-check` on the `browse` model role and effort; core default brief: [UI-CHECK.md](UI-CHECK.md), loaded only then. Pass it the `app` lines of `ports` and the fence card text. Behaviour ticket with UI ACs: with step 2. [N16, I27]
5. The ticket asks: one real-data probe on a copy. [N2]

No `Tests:` line: 1-2, 3 if the area has e2e specs, 4 for a UI ticket. [N10] Failure only in untouched files: re-run them alone once; green = a flake for `--open`, red = real (pending verdict, I19). A real failure: the ticket's first implementer fixes it, a delta round, verify again. Then `build verify`.

**CI check** [I29, O20, O21]. `ci log` (in `build verify`, or alone) on the integration tip. Exit 0: merge (say "no CI gate" if printed); 1: stop; 3 running or 5 no pipeline: merge, say so (`build verify`'s stop line is expected); 2 or 4: stop, report, never green.

**Merge** [I30, P8, P9, I31], on the integration branch:
1. `check pre-merge`. A failed line or exit 2: no merge.
2. `git merge --no-ff -F <msg file> <ticket branch>`, subject `chore(<scope>): merge <NN-slug>`.
3. Conflict: `git merge --abort`; the ticket's first implementer merges the integration tip into its branch; then verify, the review's conflict-merge round (name the conflicted files) and `build verify` on the new tip; back to 1.
4. Lockfile changed: name each new dependency to the user, then `command install`. Codegen inputs changed: `command codegen` (pending verdict, I38).
5. `git branch -d <ticket branch>`. Never push.

**Close** [I32-I34, N9], seams pending verdict (I34):
1. `seams prune`. An `ambiguous:` line: ask the user.
2. `seams add` per new single-owner seam, after a grep for a second owner; owner as `` `<path>` (`name`, …) ``.
3. `ticket result`: `--branch` and every count, 0 included (resuming: only the counts you know); `--open` lists flakes and kept findings, if any.
4. `lens tally add --lens model_pick` for an `implement` ticket (`implement_wide` adds no `model_pick` line; no `Model:` line counts as `implement`): its `fix rounds` (`--fix-rounds` passed) 2 or more: `--model-pick-rejected 1`, else `--model-pick-accepted 1`, the other 0. `implement_wide`: `model_pick_wide` alike, 2 or more `--model-pick-wide-rejected 1`, else `--model-pick-wide-accepted 1`. Resuming (count unknown): add no line.
5. `build close` runs steps 3, 4 (no line: no `--model-pick-*`), then `worklog add`. Stopped only by a denied write (a line `anomaly: [Errno 1|13|30]`) at `lens tally add` or `worklog add`, a `build close` is no stop: print once `record deferred to backfill: <bundle>` and go on. A `build close` that stopped after a step that writes is never run again: after any other close failure (a denied write at `ticket result` too), stop and ask.
6. After the close, if your caller said "last review: yes" (the user, or `conduct` with one ticket), or the user said nothing on it and, asked "last ticket of the session?", says yes (`last_ticket` `auto`: yes if `frontier` lists no startable ticket, exit 1 too; `log add` `auto: last_ticket → <yes|no>`): `lens tally sum`, then `observe apply --file <name of the printed file>`, and, only if the user called you directly (not `conduct`), `anomaly:observe` auto mode.

Only these ticket lines and `seams.md` change. [O47]

## Commits [I28, P14, P16, O24]

Commits: the Commits rule of [BRIEFS.md](BRIEFS.md), merge messages included; light path: the adhoc stem for `<NN>`.
