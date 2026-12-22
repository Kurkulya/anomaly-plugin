# ADR-0062: Under a sandbox, conduct builds in harness worktrees

Status: Proposed; narrows the worktree place that decision D-63 of the sandbox-fence-design unit set (conduct's worktrees under `<main>/.worktrees/`, recorded in no ADR) to machines where `preflight` does not print `writable: worktrees — no`; partly superseded by [ADR-0109](0109-conduct-starts-a-ticket-when-its-blockers-are-merged.md) (the wave and prep-branch parts) · Date: 2026-12-05 · Owner: VK · Revisit-by: 2027-03-04

Decision: when `preflight` prints `writable: worktrees — no`, `conduct` dispatches each runner with the Agent tool's `isolation: "worktree"`, the runner first switches its harness worktree to the ticket branch from the integration tip, and conduct merges in an integration worktree it enters with `EnterWorktree`; everywhere else conduct keeps `git worktree add` under `<main>/.worktrees/`.
Why: since Claude Code 2.1.323 the macOS and Linux sandbox makes worktree git writes fail, except in a worktree the session was started in or given; harness worktrees are the given kind and need no settings.
Revisit: when Claude Code documents a way to allow `git worktree` under the sandbox, when the harness worktree base or path changes, or 2027-03-04.

## Context

Conduct is one session. It makes an integration worktree and one worktree per parallel ticket with `git -C <main> worktree add <main>/.worktrees/<name>`, works in them with `git -C <wt>`, and sends runner subagents into them.

The Claude Code changelog for 2.1.323 says: "Changed the sandbox on macOS and Linux: `git worktree add`, `move` and `remove` now fail read-only, as do commits in a worktree the session wasn't started in or given, even one inside the project". On Linux the sandbox does this with a read-only bind mount over `<repo>/.git/worktrees` (with `.git/hooks`, `.git/config` and a few other git paths); the sandboxing docs list only `hooks` and `config`. Native Windows runs commands unsandboxed, so worktrees work there. An organisation that forces the sandbox on (with unsandboxed commands off) leaves the user no way out.

Probes on WSL2 with the sandbox forced on (Claude Code 2.1.336 and 2.1.337, 2026-12-05):
- `git worktree add` from the main session, and `git -C <wt> add` or `commit` in a worktree made outside the sandbox: `Read-only file system` under `.git/worktrees`.
- A subagent dispatched with `isolation: "worktree"` gets `.claude/worktrees/agent-<id>`, can `git switch -c` a new branch and commit; a nested subagent and a warm resume through SendMessage stay in that worktree; two such subagents run at once and both commit.
- The base of a harness worktree is origin's default branch, not HEAD.
- The main session can `EnterWorktree` and merge a ticket branch there; a subagent cannot call `EnterWorktree`.
- A session isolated in one worktree is refused `git -C` into another.

## Decision

- **Which route:** `conduct` reads the `preflight` it already runs. `writable: worktrees — no` picks harness worktrees for the whole unit; `writable: worktrees — yes`, `not checked: worktrees` (outside git) or `sandbox: none` (native Windows) keeps `git worktree add` under `<main>/.worktrees/`.
- **Runners:** each runner is dispatched with `isolation: "worktree"`. Its first step is `git switch -c <ticket branch> <integration tip>`; it builds, verifies and commits there, and hands back the branch tip as today.
- **Merges:** conduct enters an integration worktree with `EnterWorktree`, switches it to the integration branch and merges each ticket branch there, then leaves it with `ExitWorktree` (action `keep`) before any `<unit>` or home write, since after `EnterWorktree` the unit folder is read-only; each next merge enters it again with `EnterWorktree` by the same name, which resumes it with its commits. Push and diff run as `git -C <wt>` from the main checkout. The main checkout stays on the base branch.
- **Fixes:** the main session cannot write git state in a ticket's harness worktree, so a fix round goes to the runner that owns it, through SendMessage.
- **Clean-up:** `git worktree remove` fails under the sandbox; harness worktrees are left to the harness sweep, and conduct names any it leaves.
- **Finish and inline fallback:** a commit in a worktree made outside the sandbox fails, so the finish's docs pass and fix branch use the same isolated dispatch as a runner; the inline fallback does not exist and a prep branch of a parallel wave stops and asks.

## Why

It is the route the sandbox allows by design ("given"), so it needs no settings and no action from the user. Conduct keeps its worktree model, parallel waves and warm runner rounds. Machines where worktrees work keep today's behaviour.

## Alternatives rejected

- **Clones under `<main>/.clones/`:** proven under the sandbox (`git clone --shared`, a subagent commit, push back to main), but a second model with full checkouts; kept as the fallback if harness worktrees break.
- **Clones on every machine:** changes behaviour for every user to serve the sandbox case.
- **Tickets one by one on branches in the main checkout:** works, but loses parallel waves.
- **One session per ticket, each started in its own worktree by a pilot:** works per session, but needs the desktop pilot and is the largest change.
- **Settings:** `sandbox.excludedCommands` for `git worktree *` makes `add` work but commits in the new worktree still fail; `filesystem.allowWrite` on `.git/worktrees` has no effect; `permissions.additionalDirectories` works only for worktree paths known before the session starts.

## Accepted risks

- [ ] Conduct depends on harness behaviour it does not control: the worktree path, its branch name and its base. Owner: VK · Revisit: 2027-03-04.
- [ ] A reported issue says sandboxed Bash can stop working after `EnterWorktree`; it was not seen in the probes. Owner: VK · Revisit: 2027-03-04.
- [ ] A fix round after a fresh conduct session has no live runner, and push and diff by `git -C <wt>` from the main checkout were not probed. Owner: VK · Revisit: 2027-03-04.
- [ ] Harness worktrees stay on disk until the harness sweep. Owner: VK · Revisit: 2027-03-04.
- [ ] macOS is covered by the changelog line but not probed. Owner: VK · Revisit: 2027-03-04.
- [ ] Linters, file watchers and Node's package lookup do not read `.git/info/exclude`, so they see `<main>/.worktrees/` where that route is used. Owner: VK · Revisit: 2027-03-04.

## Revisit

When Claude Code documents a way to allow `git worktree` under the sandbox (drop the second route), when the harness worktree path, branch or base changes, after a macOS probe, or 2027-03-04.

## Sources

Main at 0012fd61; the PR branch `feat/no-ticket/sandbox-fence-design` at da0d8d7b; Claude Code CHANGELOG, section 2.1.323.
