# ADR-0059: ui-check lists its tools and keeps Bash and Write

Status: Proposed; partly supersedes ADR-0055 (the ui-check half of its line "Separate untrusted web/page reads from `Bash` and `Write`") · Date: 2026-12-01 · Owner: VK · Revisit-by: 2027-03-01

Decision: `agents/ui-check.md` gets an explicit `tools:` allowlist: `Read, Write, Bash, Skill, mcp__Claude_Browser__*, mcp__playwright__*, mcp__claude-in-chrome__*`. Every other tool and MCP server (chat, tracker, email connectors) is left out. Bash and Write stay, because the brief needs them.
Why: today ui-check sets only `disallowedTools: Edit, NotebookEdit`, so it "Inherits every tool available to subagents" (code.claude.com/docs/en/sub-agents.md), including every connector, while it reads untrusted pages. The connectors are the real reach of a hostile page. Removing Bash and Write instead would break the brief, which copies screenshots with `cp` and writes report files.
Revisit: when the ui_check brief no longer needs `cp`, when a host offers a sandboxed file-write tool, or 2027-03-01.

## Context

At commit `52982409`, `plugins/anomaly/agents/ui-check.md:4` has only `disallowedTools: Edit, NotebookEdit`, and its body says it uses the host's browser tools, Read, Write for report files and Bash for `cp`. The core brief needs Bash `cp` (`plugins/anomaly/skills/build/UI-CHECK.md:12`) and Write for the report (`:15`). An external security review of that commit (R6) named the inherited connectors. ADR-0055 (Accepted, untracked) decides to separate page reads from Bash and Write in ui-check; its branch `feat/ai-independent-core` puts Bash and Write in `disallowedTools`. The host docs say `tools` "also take entries for a whole MCP server", for example `mcp__github__*`; they do not document single MCP tool names in `tools`.

## Decision

- `tools: Read, Write, Bash, Skill, mcp__Claude_Browser__*, mcp__playwright__*, mcp__claude-in-chrome__*`; the `disallowedTools` line goes.
- The three server entries are the browser MCP servers a Claude Code desktop session exposes, as seen in a session tool list on 2026-12-01 (probe): `mcp__Claude_Browser__*` (the built-in browser pane), `mcp__playwright__*` (Playwright MCP) and `mcp__claude-in-chrome__*` (Claude in Chrome).
- `Skill` stays because a `ui_check` adapter may be a skill rather than the core brief (`plugins/anomaly/skills/build/UI-CHECK.md` is only the core default of that port); without it such an adapter cannot run inside the agent.
- The body names the same tools.

## Why

An allowlist closes the connector reach that a page could use, which is the hole the review found. Keeping Bash and Write keeps the brief working with no new main-window step.

## Alternatives rejected

- Follow ADR-0055 (no Bash or Write): the main window must copy screenshots and write the report after the agent, a new step in every UI check.
- Leave ui-check out of this unit (owner ADR-0055): on `main` the agent keeps every connector until ADR-0055 merges.

## Accepted risks

- [ ] A page the agent reads can still steer Bash and Write, as ADR-0048 accepted — owner: VK, revisit 2027-03-01
- [ ] A user whose browser runs under another MCP server name gets no browser tools until the list or a host mapping adds it — owner: VK, revisit 2027-03-01
- [x] Checked 2026-12-02 at commit `4151a757`: a headless dispatch of the agent with the explicit `tools:` list still had the hand-back tool; its tools were Read, Write, Bash, Skill, playwright and SubagentHandback, with no connectors — owner: VK
- [ ] The merge with `feat/ai-independent-core` conflicts on this file and must keep this list — owner: VK, revisit 2027-03-01

## Revisit

When the brief drops `cp`, when ADR-0055's host install maps agent tools per host, or 2027-03-01.

## Sources

Commit `52982409` (code facts); `.anomaly/plugin-hardening/decisions.md` D-21, D-40, D-52; host docs code.claude.com/docs/en/sub-agents.md.
