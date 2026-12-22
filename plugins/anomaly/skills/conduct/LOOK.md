# Look checks

CLI calls use build's form.

1. A `look` ticket gets its `ui_check` at its merge turn, on its branch, after the tip merge and before its own merge, also with the tip already in the branch. Its agent runs it: `anomaly:ui-check`, `browse` model role and effort, the `app` lines of `ports`, build's UI-CHECK.md as default brief. Pass it the absolute report path `<unit>/proof/<NN>-look.md` and those of `<unit>/explore.md` and `<unit>/references.md` when they exist. Start the dev server in that checkout before it and stop it after the report. Screenshots go into `<unit>/proof/<NN>-look/`.
2. Only when the report has every `look` AC met, run `ticket proof <ticket> look .anomaly/<key>/proof/<NN>-look.md` (relative). The ticket's agent (conduct in item 5) holds each difference line once: `held add` on that ticket, kind `fix`, lens `look`, severity Low.
3. A `look` check not met is one failed try: the same agent fixes it, with a delta round and the touched tests, then a new check.
4. A `look` check that cannot judge or does not finish stops the ticket with a question, and the next ready ticket gets the merge turn.
5. A done ticket whose `ticket show` prints `Proof: look wave <n>` gets its UI check before any new ticket starts, on the integration tip in `<wt>`, as in items 1 and 2; the met report path replaces the line. Not met: one fix round per failure on a branch off that tip (`branch` port, slug `<key>-<NN>-look-fix-<m>`, m per round), by the `implementer` port, merged `--no-ff`, message by scratchpad file and `-F`. Then `anomaly:review` delta on `<pre-merge tip>..<merge>` in `<wt>` by that ticket's reviewers, warm (fresh when none are left or `host subagent_resume = false`), one `command verify` and a new check on the new tip. A not-done ticket's merge turn replaces its line.

## Finish

6. Step 19's `ui_check` runs on the final tip over every `look` AC; pass it the absolute report path `<unit>/proof/finish-look.md` and the `explore.md` and `references.md` paths as in item 1. Screenshots go into `<unit>/proof/finish-look/`. A `look` AC not met in the finish report stops and reports as a red verify does, once FINISH.md step 19's flake re-run, fix and verify-again are spent, with no `mr reviewed` or `mr verified`. Record each finish-report difference line with `held add` (`--ticket` the highest-numbered done ticket that lists that `look` AC, kind `fix`, lens `look`, severity Low); FINISH.md step 19 has the fix, re-check and `ask` hold. After the fixer's merge, `held close` ends each such line `--fixed <sha>`, or `--dropped`, reason: held as `ask`, when the re-check still finds it.
7. Show the user the final screenshot set once, before `anomaly:ship`: the screenshots `<unit>/proof/finish-look.md` names, each labelled by its `look` AC id.
