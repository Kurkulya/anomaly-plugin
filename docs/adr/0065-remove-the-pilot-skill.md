# ADR-0065: Remove the `anomaly:pilot` skill

Status: Accepted · Date: 2026-12-06 · Owner: VK · Revisit-by: 2027-06-06

Decision: the plugin no longer ships `anomaly:pilot`; this supersedes ADR-0036 (the pilot session) and ADR-0037 (the pilot skill names the local settings file). The Claude host declares no `extra_skills_dirs`, and the unattended shell recipe in the reference stays as the way to run a unit with no one watching.
Why: Claude Code loads plugin skills only from `skills/`, and the branch had moved the pilot to `plugins/anomaly/hosts/claude/skills/pilot/`, where a marketplace install never loads it; v0.2.0 would have lost the skill with no error.
Revisit: when Claude Code loads plugin skills from a path the manifest declares and a Claude-only skill is wanted again, or 2027-06-06.

## Context

- ADR-0055 keeps `plugins/anomaly/skills/` neutral for every host, so the pilot, which drives the Claude desktop app, moved to the Claude host tier at `plugins/anomaly/hosts/claude/skills/pilot/`, reached through `extra_skills_dirs` of the Claude `PackagingSpec`.
- Claude Code loads a plugin's skills only from its `skills/` folder, and `plugin.json` declares no other skills path. `anomaly host install claude` copies the host folder, but a marketplace install does not run it.
- The upgrade check of unit `p1-02-merge-core` showed `anomaly:pilot` in the skill list of a `v0.1.0` session and not at the branch tip.
- Options on the table: declare a skills path in the manifest, move the skill back to `skills/`, or remove it. The user chose removal on 2026-12-06.

## Decision

- Delete `plugins/anomaly/hosts/claude/skills/pilot/`.
- Set `extra_skills_dirs` of the Claude host to an empty tuple. The field and its handling in `host install`, `flags` and `addenda` stay for other hosts.
- Remove the pilot from the README, the reference, the glossary and the `pilot` argument of conduct's step 16 (conduct prints the kickoff text on plain CLI as before).
- Keep a test that the Claude host declares no `extra_skills_dirs`, so a host-only skill folder cannot come back without a loader.
- The changelog of v0.2.0 lists the removal.

## Why

- A skill that a marketplace install silently drops is worse than no skill: users of `v0.1.0` would lose it on update with no message.
- Removal costs the least: a manifest path or a move back to `skills/` both add a Claude-only skill to the neutral tier or a new loading rule that Claude Code does not document.
- The unattended shell recipe already covers running a unit with no one watching.

## Consequences

- Users of `anomaly:pilot` lose it at v0.2.0 and drive conduct sessions by hand or with the shell recipe.
- ADR-0036 and ADR-0037 stay as written; this ADR supersedes them. `conduct next` still prints the `clear_rule` field; no code reads it as a pilot input any more.
- A future Claude-only skill needs a loading path that Claude Code supports first.
