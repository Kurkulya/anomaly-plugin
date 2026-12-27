# ADR-0085: Bench run starts the agent headless, keeps its history in the home and caps every run

Status: Accepted · Date: 2026-12-09 · Owner: VK · Revisit-by: 2027-03-09

Decision: `bench run` starts the agent headless through the runner `bench replay` uses, with `--agent` and the installed plugin off; it runs the plugin folder the CLI runs from (`--plugin <dir>` overrides); it appends one row per run to `bench-runs.jsonl` in the anomaly home; and every run has a dollar cap and a wall-time limit. Its default model, and the weekly bench stale check, read the `models` value from the home profile alone, never from a repo override file. This is the one exception to [ADR-0027](0027-repo-override-file-sets-port-adapters.md).
Why: one tested place starts runs, and the agent gets its real tools. A run scores one plugin copy, and the row says which. The home outlives the data folder. A run that never ends or costs too much is stopped. A row must not depend on the folder the run starts from.
Revisit: when a second host gets a headless runner, when the history must be shared between machines, when the caps stop real runs of a changed agent, or 2027-03-09.

## Context

`bench run` scores an agent on a fixture set and compares the result with the last run of that set. It needs a way to start the agent, a plugin folder to run, a place to keep results, a limit on cost, and a model to run with. In-session subagents had only the Read tool on 2026-10-10, so they could not run an agent with its real tools.

## Decision

- Headless start: the run uses the runner in `plugins/anomaly/anomaly_loop/hosts/claude/replay.py`, the one `bench replay` already uses. The runner gains `--agent <name>` and a setting that turns the installed plugin off, so the run uses only the plugin folder it was given. Only the `claude` host has a runner; another host prints that it has no headless runner.
- Plugin folder: the run uses the folder the CLI itself runs from. `--plugin <dir>` overrides it, and a user's own agent is run this way. Each row records which copy ran: the plugin version, the git sha (or none) and a flag for uncommitted changes.
- History: one row per run, in `bench-runs.jsonl` in the anomaly home (`BENCH_RUNS_FILE` in `plugins/anomaly/anomaly_loop/constants.py`). The row keys are listed in the Bench run section of [docs/reference.md](../reference.md); this ADR does not copy them. A capped run has null scores.
- Caps: every run has a dollar cap and a wall-time limit, and both can be overridden. The defaults come from the first uncapped row with a price of the same set, agent and model in the history (`job_plan` in `plugins/anomaly/anomaly_loop/bench_run.py`), times `REPLAY_CAP_FACTOR` (`plugins/anomaly/anomaly_loop/bench.py`), as the A/B replay does. A run that either limit ends is recorded as capped. A first run of a set, agent and model has no such row, so it needs both flags.
- Model source: the default model of a run is the agent's role value from the `models` port. It is read with `ports.profile_models` (`plugins/anomaly/anomaly_loop/ports.py`), which reads the home profile and no repo layer. The weekly stale check reads it the same way. `--model` still overrides it.

## Exception to ADR-0027

[ADR-0027](0027-repo-override-file-sets-port-adapters.md) lets a repo override file set `models`, and every command resolves the ports through the folder it runs in. That still holds everywhere else. Bench run and the stale check are the exception, for two reasons:

- A row says "this model scored this much". If the model came from the folder the run started in, two runs of one set could use two models by accident, and the compare would mix them.
- The stale check compares the current model with the last row's model. If it read a repo override, it would print a false "model changed" line whenever the folder differs from the one that made the row.

ADR-0027 is not edited. A reader of the `models` key in ADR-0027 should read this ADR for these two callers.

## Consequences

- One tested runner starts every headless run, and the host split of [ADR-0055](0055-ai-independent-core-and-hosts.md) stays.
- The same command works on both machines: a checkout where the CLI runs from a checkout, the installed copy where it does not.
- The history is durable, because it lives in the home and not in the data folder, which is a cache ([ADR-0070](0070-one-data-folder-without-claude-plugin-data.md)). `fixture_sha` in the row stops a compare between two versions of one fixture.
- Cost: the history is per machine. Rows from another machine are not seen, and a compare uses only the rows of the home it runs in.
- Cost: the cap defaults come from one measured run per set, so a larger change to an agent can hit a cap and read as a failure (D-18 of the bench run decisions). The user can override both limits.
- Cost: a first run of a set, agent and model needs both flags, which is one manual step.
- Cost: a repo that sets a model in its override file does not change the bench run model. The user passes `--model` for that.
- The dollar flag may not limit a subscription login (comment in `bench.py`), so the wall-time limit is what stops those runs.

## Alternatives rejected

- Run the agent as an in-session subagent: it had only Read on 2026-10-10, so it could not use its real tools.
- Read the model through the repo override layer, as ADR-0027 does elsewhere: a row would depend on the folder the run starts from, and the stale check would report false "model changed" lines.

## Accepted risks

- [ ] Home-only history is per machine; a second machine starts with no rows. Owner: VK · Revisit: 2027-03-09.
- [ ] Caps from one measured run can end a run of a bigger agent change and read as a failure. Owner: VK · Revisit: 2027-03-09.

Amended 2026-12-27: a monthly eval cap also refuses `bench run`, `bench skill` and `bench replay`. It is on by default, also for a user who never set one, and `--over-cap` runs a call anyway. It refuses and does not only report, because a cap that stops nothing is only a report. The spend is summed from the metrics rows and not from the bench histories, which miss `bench replay` and some paid runs. The key and the lines are in the Eval cap part of [docs/reference.md](../reference.md).
