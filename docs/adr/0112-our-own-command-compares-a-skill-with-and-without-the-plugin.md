# ADR-0112: Our own command compares a skill with and without the plugin

Status: Proposed; adds to ADR-0085, whose headless runner it reuses · Date: 2026-12-23 · Owner: VK · Revisit-by: 2027-03-23

Decision: `anomaly bench skill` runs one prompt with the plugin and once more without it, scores both runs with text checks on facts planted in a scratch repository, and prints the difference (the plugin delta). It does not use `claude plugin eval`. No judge model scores a run.
Why: `claude plugin eval` (CLI 2.1.355) refused a run with shell access on native Windows on 2026-12-23, because it finds no sandbox there, and the skills need the shell for the `anomaly` command. The headless start, the time limit and the isolated home already exist for `bench replay` and `bench run`.
Revisit: when `claude plugin eval` can run shell tools on native Windows; when a judge model is calibrated (roadmap row P2-07); or 2027-03-23.

## Context

`bench run` scores reviewer agents against planted defects. Nothing tells whether a skill gives a better result than Claude without the plugin.

## Decision

- Both runs get the same prompt, model, time limit and scratch repository. The prompt never names a skill, the plugin or the command.
- Both runs load project settings only (`--setting-sources project`), so the personal `CLAUDE.md` and the installed plugin stay out. The plugin comes in through `--plugin-dir`. An organization policy file, when there is one, still loads in both runs.
- One dollar limit covers the whole call. The command counts the cost of each finished run, the larger of its transcript cost and the total in claude's answer, and stops when a cost is unknown.
- Whether the skill started is printed and never scored.
- The score of an arm is the mean of its runs.

## Why

- A delta needs checks that both runs can pass, so a skill start cannot count.
- The personal `CLAUDE.md` describes the pipeline and would help the run without the plugin.
- With 2 checks a run scores 0, 50 or 100, and a median of 3 runs hides one bad run.

## Alternatives rejected

- `claude plugin eval` on native Windows: it refuses the shell.
- The same tool on a hosted Linux runner: it needs a stored login secret and is harder to debug.
- A script beside the cases: later eval rows would each need their own.
- A judge model: nobody has checked one against hand labels yet.

## Accepted risks

- [ ] The runs have no sandbox and work with the rights of the user; only cases of this repository run. Owner: VK · revisit 2027-03-23.
- [ ] Only project settings load, so the personal deny rules and guard hooks of the user are most likely off (not tested). Owner: VK · revisit 2027-03-23.
- [ ] A text check can miss a correct answer in unusual words. Owner: VK · revisit 2027-03-23.
- [ ] The dollar flag may not limit a subscription login (ADR-0085); the paid runs of 2026-12-24 never reached a limit, so this is still not proven. Owner: VK · revisit 2027-03-23.
- [ ] The claude.ai connectors of the account load in both runs (seen 2026-12-24), so a run can reach them. Owner: VK · revisit 2027-03-23.

## Sources

- Main at `e09cde41`: `plugins/anomaly/anomaly_loop/hosts/claude/replay.py`, `plugins/anomaly/anomaly_loop/bench_run.py`.
- Probes of 2026-12-23: one `claude plugin eval` run with a shell grant; three `claude -p` runs that compared the setting sources.
- https://code.claude.com/docs/en/plugin-evals
- Owner, 2026-12-23: the re-interview of unit `p2-06-plugin-eval`.
