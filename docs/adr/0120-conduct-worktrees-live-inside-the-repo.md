# ADR-0120: Conduct makes its worktrees inside the repo, under `.worktrees/`

Status: Accepted; narrowed by ADR-0062 (where the sandbox blocks worktree writes, conduct uses harness worktrees) · Date: 2026-12-27 (decided 2026-12-04) · Owner: VK

Decision: conduct makes its worktrees under `<main>/.worktrees/`, never beside the main checkout; it reuses a worktree that already holds the branch, wherever it sits. It adds `.worktrees/` to `.git/info/exclude` once, before the first `git worktree add`.
Why: a sandbox lets commands write only inside the project folder, so a worktree beside the checkout cannot be written.
Revisit: when a sandbox allows writes beside the project folder by default, or when a tool that reads files inside `.worktrees/` causes a wrong result.

## Context

Written after the fact. Commit `2ed18da1` (2026-12-04) made the change and recorded no ADR; ADR-0062 says so. Before it, the integration and parallel worktrees stood beside the main checkout. In a probe on a macOS machine with a sandbox, a sandboxed commit worked in a worktree under `.worktrees/`; the `git worktree add` itself ran outside the sandbox. A later host version blocked this on macOS and Linux, and ADR-0062 handles that case.

## Alternatives rejected

- Worktrees beside the main checkout: not writable under a sandbox.
- An entry in the tracked `.gitignore`: changes the user's repo for a local need.

## Accepted risks

- [ ] Linters and file watchers do not read `.git/info/exclude`, so they can see these folders. Owner: VK.

## Sources

ADR-0062. Commit `2ed18da1`.
