# build: merge and close

Read at Merge and Close; its CLI calls use the form of [SKILL.md](SKILL.md).

```
anomaly seams prune <seams.md> --merge <merge sha> --repo <checkout>
anomaly seams add <seams.md> --name '<seam>' --owner '<owner>' --replaces '<old way>' --ticket <NN>
anomaly build close <unit folder>/NN --feature <work-unit key> --session <session-id> --branch <ticket branch> --merge <merge sha> --open '<items>' --suites <n> --type-checks <n> --reviewer-passes <n> --high <n> --fix-rounds <n> --model-pick-accepted <n> --model-pick-rejected <n> --model-pick-wide-accepted <n> --model-pick-wide-rejected <n> --docs <work-unit folder> --ticket <NN> --repo <checkout>
anomaly lens tally sum --session <session-id>
anomaly observe apply --file <printed path>
```

**Merge**, on the integration branch:
Step 3 (a conflict, or a merge turn that misses the tip) is in [SKILL.md](SKILL.md).
1. Run `check pre-merge`. A failed line or exit 2 blocks the merge.
2. Run `git merge --no-ff -F <msg file> <ticket branch>`, subject `chore(<scope>): merge <NN-slug>`.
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
