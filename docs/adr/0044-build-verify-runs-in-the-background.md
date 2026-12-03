# ADR-0044: Build's full verify runs in the background

Status: Proposed; extends ADR-0040, replaces nothing · Date: 2026-10-26 · Owner: VK · Revisit-by: 2027-01-24

Decision: build starts its full verify (`command verify`) with `run_in_background` and waits for its completion notice, with the ticket tip unchanged, before `ticket verified`. A runner that starts it hands back `waiting: <command id> verify` and ends its run; conduct reads a command id in `waiting:` as no news. This is not a lever under ADR-0040.
Why: the full suite takes 290 s to 836 s, so a foreground run often passes the 600 s limit, the harness moves it to the background mid-run and its output can be lost; starting it in the background keeps one path.
Revisit: the suite drops well under 600 s; a background notice stops reaching a subagent whose turn ended; the user drops the global rule that a command expected past about 2 minutes starts in the background. Or 2027-01-24.

## Context

In one unit the full suite took 290 s and 836 s. The 836 s run passed the 600 s foreground limit and the harness moved it to the background mid-run. Build's Verify step 2 said "in the foreground", so every run near the limit took a path the skill text did not describe, and the user's global rule says a command expected past about 2 minutes starts with `run_in_background` because a moved command's output can be lost. A runner started every command it needs in the foreground, and conduct's `RUNNER.md` step 4 said `waiting:` names agent IDs only.

## Decision

- Build's Verify step 2 starts `command verify` with `run_in_background` and waits for its notice before `ticket verified`. The ticket tip does not move while it runs. A behaviour ticket with UI ACs still runs `ui_check` at the same time and writes `ticket verified` only after both pass.
- A runner that starts the full verify hands back `waiting: <command id> verify` right after the start and ends its run. The runner's rule that starts every other agent or command in the foreground, several in one message, stays, with build's full verify as its one exception.
- Conduct's `RUNNER.md` step 4: a command id in `waiting:` has no hand-back to relay; the line is no news, and conduct waits for that runner's close summary or `stop:`.
- This is not a lever under ADR-0040 (and ADR-0043): its goal is a verify whose output is not lost, not a faster or cheaper build (user, 2026-10-26). It merges on its skill-text checks with no A/B replay.
- Out of scope: the implementer brief's foreground gates (`plugins/anomaly/skills/build/BRIEFS.md`) and conduct's finish verify (`plugins/anomaly/skills/conduct/SKILL.md`); a later choice (owner VK, revisit 2027-01-24).

## Why

`ticket verified` writes only `Verified: <sha>`, so it does not need the verify to run in the foreground. Two runner transcripts show a task notification for the verify command reaching a runner whose turn had ended, so a runner can wait on it. One path for every run, long or short, is easier to state and to check than two.

## Alternatives rejected

- Option B, foreground first, background only past the 600 s limit: the harness moves the run at 600 s. At 290 s to 836 s the over-limit path is common, so B keeps two paths alive and still has a run whose output can be lost.
- Leave the text as it is: the 836 s run shows the foreground rule describes a path the harness does not keep.

## Accepted risks

- [ ] The wake-up of a runner whose turn ended rests on 2 runs in one app version. A runner that forgets the `waiting:` line after a background start stops the wave (`RUNNER.md` step 5), and a new runner runs the suite again. Owner: VK · revisit 2027-01-24.

## Revisit

The decision flips if the suite drops well under 600 s, if a background notice stops reaching a subagent whose turn ended, or if the user drops the global "about 2 minutes, start in the background" rule. Or 2027-01-24.

## Sources

ADR-0040; ADR-0043. Red tests in 87b8469. Changed files: `plugins/anomaly/skills/build/SKILL.md` (Verify step 2), `plugins/anomaly/agents/runner.md`, `plugins/anomaly/skills/conduct/RUNNER.md` (step 4), `docs/reference.md`. Implementing commits: to be added at this unit's merge.
