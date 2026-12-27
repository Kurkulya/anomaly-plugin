# ADR-0042: The stress lenses run in one read-only stress agent on one stress model role

Status: Accepted; follows ADR-0018 (one agent and one role per dispatch kind) · Date: 2026-10-25 · Owner: VK · Revisit-by: 2027-01-25

Decision: one new agent `anomaly:stress` argues against a draft recommendation under one lens argument, `redteam`, `premortem` or `blindspots`, on one new model role `stress` with core default opus. It is read-only (Read, Grep, Glob): it replies with its findings and the main session writes `decide/NN-stress-<lens>.md`.
Why: the three lenses are one kind of work, each about 1 KB of instructions, so ADR-0018 asks for one agent and one role, not three. With no Write tool the agent needs no write check, and the main session owns the file numbers.
Revisit: when the metrics show one lens with a clearly different cost or failure kind from the other two, or 2027-01-25.

## Context

Roadmap unit U5 asks for stress agents (redteam, premortem, blindspots) as the plugin's own agents (ADR-0006), not as the user-level skills of the same names. ADR-0018 gives each kind of dispatch its own agent and model role, so its cost and model can be measured and changed by one calibrate experiment. The plugin's agents each carry a fixed tool list that `tests/test_cli.py` checks.

## Decision

- `anomaly:stress` holds the 3 lenses in one file within `AGENT_MAX_BYTES` (tests/test_cli.py), with no `model` key.
- The model role `stress` is listed in `MODEL_ROLES` and in every role list that repeats it (test, reference, profile template).
- Light mode dispatches the `redteam` lens only; full mode dispatches the 3 lenses in parallel in one message.
- `SKILL_AGENTS` maps `decide` to `survey` and `stress`.

## Why

One role means one metric, `model-weighted tokens per dispatch stress`, and one experiment to try a cheaper model. Three agents would split already thin per-dispatch data three ways. Opus is the default because the work is judgement against a draft, like review, whose roles also default to opus.

## Alternatives rejected

- Three agents, one per lens: three files and three roles for one kind of work; each lens's data would be too thin for a verdict (ADR-0009).
- Running the lenses in the main session: their cost would hide in the main session's tokens, and full mode could not run them in parallel.
- A stress agent with Write: it would need the subagent write check (ADR-0022) and could clash on file numbers.

## Accepted risks

- [ ] Opus for every lens may cost more than the lens is worth in light mode; a cheaper model must first pass a calibrate experiment (ADR-0018). Owner: VK · revisit 2027-01-25.
- [ ] Stress findings are not counted as a lens tally, so how often they change a recommendation is seen only in the "what changed" tables. Owner: VK · revisit 2026-12-15.

## Revisit

When the metrics show one lens with a clearly different cost or failure kind from the other two, or 2027-01-25.

## Sources

ADR-0006, ADR-0009, ADR-0018, ADR-0022. `MODEL_ROLES` and `SKILL_AGENTS` at main 7622834. Implementing commits: ticket 01 of work unit `decide` (the agent and the role); ticket 02 (the decide skill) follows.

Amended 2026-12-27: there is no `AGENT_MAX_BYTES` cap now: `stress.md` shares the `helpers` budget of `ACTOR_BUDGETS` with the facts, digest, survey and label agents (`plugins/anomaly/tests/test_cli.py`).
