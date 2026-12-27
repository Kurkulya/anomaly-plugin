# ADR-0041: decide is a new skill beside research, not a mode of it

Status: Accepted · Date: 2026-10-25 · Owner: VK · Revisit-by: 2027-01-25

Decision: a new pipeline skill `anomaly:decide` takes any choice the user is about to make (architecture, library, process, product, plugin change): the real limit first, research, a draft, stress lenses against it, a claim check, a "what changed" table, a recommendation. `anomaly:research` stays as it is; a full-mode decide run may hand a vendor-shaped question to it. Each skill's description names what the other does not do.
Why: research ends in a decision matrix of options and sourced facts; decide covers choices that have no vendor matrix (process, architecture, plugin changes), and its stress and "what changed" steps do not fit that matrix. Two descriptions that each name the other's job keep the suggestion text clear.
Revisit: when two decide runs in a row hand their question to research, or 2027-01-25.

## Context

Roadmap unit U5 asks for a general decide flow shipped in the plugin, with its own stress agents (ADR-0006: no third-party skill dependency), and leaves open whether it is a new skill or a mode of `research`. `research` (ADR-0020) has three kinds, library, service and vendor, all sized by the options and topics of a market comparison, and step 5 writes a decision matrix. Nothing in it argues against its own recommendation.

## Decision

- `anomaly:decide` is a pipeline skill: its `allowed-tools` is the CLI only, it sits in `ALLOWED_TOOLS_SKILLS`, its SKILL.md stays within `SKILL_MAX_BYTES` (tests/test_cli.py), and its worklog stage is `decide`.
- Its description says it is suggested when a choice has open options and starts only on a yes.
- A run has a light mode (1 research agent, the `redteam` lens) and a full mode (one research agent per topic, all 3 lenses); the scope dialog recommends one and the user picks.
- A run writes only under `.anomaly/<unit>/decide/`, git-excluded, as research writes under `research/`.
- A session that used `decide` or `research` has the session kind `research`.

## Why

A mode of research would add a fourth kind whose steps differ from step 2 onward: a separate brief shape, the stress step, the "what changed" table. One SKILL.md holding both flows would pass the 8 KB cap (research is 7,634 bytes at 7622834). A separate skill also gets its own worklog stage, so its cost is measured apart.

## Alternatives rejected

- A `decide` kind inside research: the file would pass its size cap, and the matrix step would need a branch on every later step.
- Replacing research with decide: a vendor comparison still needs `terms-grep`, `pkg-facts`, vendor letters and versioned matrices, which decide does not repeat.

## Accepted risks

- [ ] The two descriptions may both match one request, and the model may suggest the wrong one. Owner: VK · revisit 2027-01-25.
- [ ] Both descriptions must fit the 250-character cap; research's is at 248 characters at 7622834, so its text gets reworded. Owner: VK · revisit 2026-12-15.
- [ ] decide adds a second entry point for anomaly:survey agents that read untrusted web pages with Bash and Write; ADR-0022 exempts survey from the subagent write check, so the "write only your topic file" rule is prompt-only (the same exposure research has). Owner: VK · revisit 2027-01-25.

## Revisit

When two decide runs in a row hand their question to research, or 2027-01-25.

## Sources

ADR-0006, ADR-0018, ADR-0020. The research skill at main 7622834. Implementing commits: ticket 02 of work unit `decide` (the skill); ticket 03 (the session kind) follows.

Amended 2026-12-27: there is no `SKILL_MAX_BYTES` cap now: decide's SKILL.md counts in the `main` budget of `ACTOR_BUDGETS` (`plugins/anomaly/tests/test_cli.py`). `anomaly:survey` has only the tools Read, Grep, Glob, WebSearch and WebFetch (`plugins/anomaly/agents/survey.md`), so it has no Bash or Write, and the subagent write check exempts no agent.
