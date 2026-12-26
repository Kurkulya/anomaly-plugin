# ADR-0115: A holdout set judges a reviewer change and is never tuned on

Status: Proposed; extends ADR-0078 (one optional field), ADR-0085 (two flags, one row key) and ADR-0086 (a second set of plants) · Date: 2026-12-25 · Owner: VK · Revisit-by: 2027-03-25

Decision: the code and security reviewers each get a holdout set beside their dev set. `bench run --all` never runs it; `bench run --holdout` runs it once, just before the merge of a reviewer change. A set is a holdout set when its `defects.json` has `"holdout": true`; `bench score` and `bench run` then print totals only. `--before <dir>` compares the run with an earlier run of the agent file from before the change, not with the latest run. After a failed holdout the change does not merge and the plants stay closed.
Why: every bench set can be read while a prompt is tuned, so a higher score can mean that the prompt learned the test. A set that is never used for tuning shows whether the reviewer got better.
Revisit: when a holdout set has 10 looks; when a reviewer lens other than code and security needs a holdout set; when a session is seen tuning on a holdout plant; or 2027-03-25.

## Context

ADR-0086 plants one defect per check group and hands the other kinds of a group to a holdout set. At `ded472a9`, `bench run` printed the id of each missed plant, and it compared a run with the latest run of the same set. Both were right for tuning. Both were wrong for a set that must stay unseen: an id led to the plant, and after a failed change the retry was compared with the failed run and showed no loss.

## Decision

- The holdout plants are new. Each is a kind that its check names and that the dev set does not plant. No dev plant moves.
- `--all` stays the command for tuning and runs dev sets only. The named holdout sets need `--holdout`. A folder of your own that is marked holdout runs with `--fixture` and no flag; the two flags together are refused.
- The mark is an optional field in the set's own file, so it also covers `--fixture`, `bench score` and a user's own sets.
- A holdout run prints counts, no plant id, no decoy id and no place. It also prints how many calls of the set on this fixture have at least one scored row. A capped call, or one whose runs were all refused, prints no such line.
- The base of the compare is found by the hash of the agent file in the folder `--before` names. With no such run the command stops before it starts anything.
- A holdout row does not count for the `bench stale` line.
- More than 1 lost defect blocks the merge, as for a dev set. The work then goes back to the dev set.
- Only the owner may open a plant. An opened plant moves to the dev set and is replaced before the next holdout run.
- Dev and holdout scores are never compared with each other.

## Why

- The safe way is the default way: tuning commands cannot start a holdout set by accident.
- Totals are enough for a yes or no before a merge.
- A gate that a second try can pass is not a gate.

## Alternatives rejected

- Move some dev plants to the holdout. Those plants were already visible during tuning.
- The holdout inside `--all`. It would be used during tuning.
- The set name as the mark. `--fixture` and `bench score` would still print the ids.
- Keep the latest run as the base and warn in the rule. With hidden ids nobody can see the mistake.
- The plants in the private home. No CI check, and other users could not run them.

## Accepted risks

- This is a rule with tool support, not a lock. The plants, the saved answers and the `found_ids` of each row can be read.
- The repository is public, so a later model may have seen the plants in training.
- The sets are small: one miss moves recall by about 17 points (code) or 10 points (security).
- `--before` compares only the agent file, not the text of the `review` skill.
- The feature, docs and plan reviewers have no holdout set.

## Sources

- `plugins/anomaly/anomaly_loop/bench_run.py` at `ded472a9` (`SETS`, `compare_with_last`, `last_rows`) and `plugins/anomaly/anomaly_loop/bench.py` at `ded472a9` (`load_fixture`, `render`).
- `plugins/anomaly/skills/calibrate/PLUGIN-FIX.md` at `ded472a9` (the check before a merge).
- ADR-0078; ADR-0085; ADR-0086.
