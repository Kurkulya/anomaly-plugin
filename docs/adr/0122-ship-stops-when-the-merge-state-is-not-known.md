# ADR-0122: Ship offers the ready step only when the merge state is known and has no conflict

Status: Accepted · Date: 2026-12-27 (decided 2026-12-02) · Owner: VK

Decision: before it asks the user to approve the ready step, ship fetches and reads the `mergeable:` line of `mr show` (not on the light path, nor with no MR tool or no `origin`). It goes on only on `mergeable`. It stops on `conflicting` and on `unknown`. Only a merge conflict gives `conflicting`; a draft or a failed CI check does not.
Why: the base branch moves during a long run. Without the check, the user approves a ready step for a pull request that cannot merge.
Revisit: when a host reports a conflict as `mergeable`, or when `unknown` stops a ready step in more than one unit of five.

## Context

Written after the fact, from commits `8d40fdc3`, `15bcc3b1`, `78ed18cf`, `6558d278`, `a78fbed5` and `59bb5c02` (2026-12-02), which recorded no ADR. An older GitLab server sends no `detailed_merge_status`. The first version read that as unknown. `6558d278` then read it as mergeable, so ship could offer a step on a state it never saw, until `a78fbed5` made it unknown again the same day.

## Alternatives rejected

- Check only after the user's yes: the user approves a step that is then refused.
- Read a missing status as mergeable: hides a real conflict.
- Block on every state except a clean one: a draft would always block, because ship reads the state while the pull request is still a draft.

## Accepted risks

- [ ] On an older GitLab server the user must check the state and mark the merge request ready by hand. Owner: VK.

## Sources

Commits `8d40fdc3`, `15bcc3b1`, `78ed18cf`, `6558d278`, `a78fbed5`, `59bb5c02`.
