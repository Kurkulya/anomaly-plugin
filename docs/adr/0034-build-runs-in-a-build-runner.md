# ADR-0034: Build runs in a build runner, and the default agents get short tool lists

Status: Proposed · Date: 2026-10-23 · Owner: VK · Revisit-by: 2027-01-23

Decision: conduct dispatches one build runner per ticket, the plugin agent `anomaly:runner` on a new model role `orchestrate` (core default opus), which runs `anomaly:build` through the Skill tool and hands back a close summary of at most 12 lines, a `stop: <question>` or a `waiting: <agent ids> <why>`. The core defaults of the `implementer` and `test_writer` ports become the plugin agents `anomaly:implement` and `anomaly:test-writer`. All three agent files list only the tools their steps need.
Why: one ticket's build, run in the conduct window, filled about 200k of context, so conduct handed off after one or two tickets (35 sightings across three anomalies). A `general-purpose` subagent starts at 64k to 69k tokens of context; an agent with three tools starts at about 16k.
Revisit: when a build runner fills its own window on a single ticket, when Claude Code changes subagent nesting or hand-back rules, or 2027-01-23.

## Context

Build was a skill run in the conduct main window, so every agent report, review round and fix round of every ticket stayed there. Claude Code 2.1.219 and later let a subagent spawn subagents up to three levels down. A probe on 2.1.293 showed that a subagent started from the main window has the Agent and Skill tools, and that its child's answer returns in the same turn. A resumed child's follow-up answer reaches the parent only if the child answers through SubagentHandback; a resumed child that answered in plain text lost its reply. A `waiting:` hand-back ends the runner's run. A child resumed by SendMessage runs in the background and, when it finishes after the runner's run has ended, reports to the main session (the sub-agents docs: a background nested subagent "reports to your main conversation if it outlasts the spawning subagent"). The 2026-10-23 probe child answered within 1 s, before the runner closed, so the probe did not show this; on 2026-10-24 both fix-round hand-backs of one ticket reached the main session. Subagents have no AskUserQuestion. The desktop Agent tool has no `name` parameter, so agents are addressed by agent ID. The subagent shell-write hook (ADR-0022) allows every command build's own text writes; it denies `tee` and file redirects in any subagent but `anomaly:survey`, so a repository's `command verify` that holds one would be denied inside a runner.

## Decision

- Conduct dispatches `anomaly:runner` per ticket with the ticket path, the integration worktree and the "last review" value.
- A runner that must ask hands back `stop: <question>`; conduct asks the user and sends the answer to the same runner by agent ID. A runner that sends a follow-up to one of its agents hands back `waiting:`, naming every agent it has a follow-up out to, and is woken when the reply arrives. A reply from one of those agents that reaches conduct after the runner's run has ended is sent to that runner by agent ID, verbatim, and conduct keeps no copy; a `waiting:` with no such reply is no news.
- Every brief says that each answer, also after a resume, goes through SubagentHandback.
- In a parallel wave, runners stop before Merge; conduct merges the branches one at a time.
- Fallback: with no Agent tool in the runner (it hands back `stop: no Agent tool`, since conduct cannot see a runner's tools before it dispatches it), or `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` below 2 (decided before dispatch from the `ports` warning), conduct builds the ticket inline as before and logs `auto: runner → inline: <reason>`; `ports` warns when the variable is below 2. Nested subagents defaulted to 5 levels up to v2.1.216, to 1 in v2.1.217 and 2.1.218, and to 3 from v2.1.219.
- Agent tool lists: `anomaly:runner` Agent, Skill, Bash, Read, Write, Grep, Glob, SendMessage; `anomaly:implement` and `anomaly:test-writer` Read, Grep, Glob, Bash, Edit, Write. An adapter in the profile or the repo override file still replaces a core default.

## Why

Conduct then holds one short summary per ticket, plus any late hand-back it relays to a runner. The token figures come from the first API call of each subagent in one session: `general-purpose` 64,842 to 69,410, `anomaly:facts` 15,603 to 15,921. The difference is mostly tool definitions.

## Alternatives rejected

- One headless `claude -p` session per ticket: no conversation with the user, and permissions must be allowed in advance.
- Build inline with shorter reports: the window still grows with every fix round.
- Splitting one ticket's implementation across agents by AC: slicing's job, and hidden coupling inside one ticket.

## Accepted risks

- [ ] A heavy ticket can fill a runner's own window; build's resume rules let a new runner continue. Owner: VK · Revisit: 2027-01-23.
- [ ] A tool missing from an agent's list blocks a step; a live probe of each agent file runs before the MR is ready. Owner: VK · Revisit: 2027-01-23.
- [ ] A repository whose `command verify` holds `tee` or a file redirect cannot verify inside a runner; the hook's deny reason names the cause. Owner: VK · Revisit: 2027-01-23.

## Sources

- `plugins/anomaly/skills/conduct/SKILL.md:52` and `plugins/anomaly/skills/build/SKILL.md` at 6a95e19.
- `plugins/anomaly/anomaly_loop/check.py:864-916` at 6a95e19 (the shapes the hook denies).
- code.claude.com/docs/en/sub-agents (nesting depth, tools withheld from subagents; a background nested subagent "reports to your main conversation if it outlasts the spawning subagent").
- The 2026-10-24 conduct run of a two-fix-round ticket: both implementer hand-backs reached the main session after the runner's run had ended; the delta-round reviewers, which finished while the runner still ran, reached the runner.

Amended 2026-12-27: the subagent shell-write check exempts no agent, `anomaly:survey` included, and survey has no Bash (`plugins/anomaly/anomaly_loop/shell.py`, `plugins/anomaly/agents/survey.md`). There are no waves: every runner that conduct dispatches stops before Merge (`plugins/anomaly/skills/conduct/SKILL.md`). The inline fallback also applies on `host nested_subagents = false`, and with `writable: worktrees — no` there is no inline fallback: conduct stops and asks (`plugins/anomaly/skills/conduct/RUNNER.md`).
