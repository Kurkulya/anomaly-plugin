# ADR-0040: A pipeline lever passes an A/B replay before it lands

Status: Proposed; extends ADR-0002 and ADR-0018 (bench first), replaces neither; extended by ADR-0090 (the minutes a replay judges on); one exception in ADR-0093 (the review-economy levers, judged on real runs); one exception in ADR-0107 (the reviewer cause, judged on the review benchmarks) · Date: 2026-10-24 · Owner: VK · Revisit-by: 2027-01-24

Decision: a pipeline lever (a change meant to make builds faster or cheaper) merges only after it passes an A/B replay: the same frozen tickets built headless by plugin snapshot A (today) and B (with the lever), 2 runs each, judged by a rule written before the runs. The calendar experiment of ADR-0002 still runs after the merge, and its `revert` still reverts.
Why: ADR-0009's own power table gives a real -30% cut `keep` only 22% of the time at 20 sessions, and the 43 experiment records in home on 2026-10-24 hold 0 `keep` (21 `unproven`, 18 not yet judged, 3 `inconclusive`, 1 `revert`); on frozen tickets the work is the same in both arms, so the noise of different work is gone.
Revisit: after the first three A/B results, or 2027-01-24.

## Context

ADR-0002 judges each fix by the 28 days before against the days after; ADR-0009 made that a permutation test due after 20 sessions. A session's tokens and minutes vary far more than the 2-30% most roadmap levers promise. ADR-0018 already asks a cheaper reviewer or facts model to pass a bench before its experiment. The plugin has `bench score` and `bench facts` (`register` in `plugins/anomaly/anomaly_loop/bench.py`), which score files; nothing replays a ticket.

## Decision

- `bench replay` builds a scratch repository from one `git archive` commit (no history to read the answer from), copies the frozen tickets in as `ready-for-agent`, and runs `claude -p` with a `--plugin-dir` snapshot, `--permission-mode auto`, its own home, every user stop on `auto` and a cap.
- Snapshot A runs one cumulative review of every run's result, so a lever that weakens reviewers cannot grade itself.
- `pass` needs: each B run's elapsed minutes per merged ticket at least 15% below the mean of the A runs; mean B list-price dollars at most 1.2x mean A; hidden tests passed not fewer, and Blocker plus High not more, than A (sums over runs). A B run, or its review, that hits its cap fails a condition; an A run, or its review, that hits its cap makes the result `void`, and so does an unknown value the rule needs: no A run with elapsed minutes per merged ticket, no run of an arm with list-price dollars, or an A run with no hidden-test passed count. The config, the caps and the result lines are in `docs/reference.md` (Replay bench).
- A spike replays one ticket first; the A/B part is built only if it ends unattended, under its cap, with its hidden-test counts recorded.

## Why

Same tickets, same start commit, two snapshots: what differs is the lever. The hidden tests and the fixed review guard quality, which the calendar guards (sightings from review) cannot do when the lever cuts reviews.

## Alternatives rejected

- Replacing the calendar verdict with the replay: ADR-0002 and ADR-0009 own the verdict; only the user reopens them.
- Evidence only, no gate: the calendar verdict then decides, and it reads `inconclusive` for most levers.
- Each arm reviews its own result: a weaker reviewer finds fewer defects and the guard looks better.

## Accepted risks

- [ ] The replay and the calendar can disagree; 2 runs per arm cannot see effects under about 15%. Owner: VK · revisit 2027-01-24.
- [ ] Whether `--max-budget-usd` limits a subscription login is still unchecked: the spike's run (10.09 list-price dollars, 31 minutes) never reached its cap, so an A/B config says the flag does not limit the login and each run also gets the wall-time limit of 2x the spike's minutes (62). Owner: VK · revisit 2026-11-30.
- [ ] One comparison costs about 12 ticket builds plus 4 reviews. Owner: VK · revisit 2027-01-24.
- [ ] The auto-mode run gets the operator's full environment; an allowlist of variables may break the claude login on Windows, so none is used. Owner: VK · revisit 2026-11-30.
- [ ] `CAPPED_SUBTYPE` (`error_max_budget_usd`) is an assumed result subtype the spike could not confirm, since its run never reached the cap; a different subtype would leave a capped run unmarked. Owner: VK · revisit 2026-11-30.

## Revisit

After the first three A/B results, or 2027-01-24.

## Sources

ADR-0002, ADR-0009, ADR-0018. Implementing commits: the ticket merges 4659ebe (one ticket set replayed headless in a scratch repository), daeb4c0 (the spike: a copy keeps only the blockers among the copied tickets) and 039fba1 (the A/B arms and the result); within them d660b66 (the spike fixes: the scratch repository on `main`, an empty `seams.md`); e9919ee, 9051248, 065975f and 9f89465 (the result, the arms, the caps and the review, then the process-tree kill, the result branch and the kept review answer, then the result branch that contains the other ahead tips and the tree-kill guards). Finish fixes, merged in ba94d40 (judge-replay-fixes): 8c2848c (void on an unknown dollars mean or A passed count), c1bc168 (minutes of the config's unit only), c1b452f (one owner of the subagent transcript layout), e095bf2 (no user git hook on the scratch commit), b0888c3 (vitest colour codes), d8391cd and 0812031 (tree-kill guards), 5a4edaf (a test command path under the test folder), ec332ec (the review and hidden tests under the run's limits), 61f87d6 (hidden tests before the review), 1f9c9c2 (only the scratch or result folder takes the hidden tests), 54ef765 (result branches at one tip), 547f42f (the one-run path on the result branch). Finish delta fixes (judge-replay-fixes-2): 31c4245 (a capped review voids an A run and fails a B run), 6e9bc80 (an empty input for the test command), 1678a7b (a linked result folder refused, hidden test writes kept inside the folder). Open items (judge-replay-open-items): 1e048e0 (docstring re-wrap), 9b62b61 (a test of the outside-path refusal), 27776a5 (a 60-minute test limit on the one-run path), 682b6ab (a fresh empty hooks folder for the scratch commit), fe52627 (a link at the result folder named in the error).
