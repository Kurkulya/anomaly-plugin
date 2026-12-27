# ADR-0048: A cost lever merges on a declared dispatch metric, not a time A/B

Status: Proposed; extends ADR-0018 and ADR-0040, replaces neither; partly supersedes ADR-0019 (its `implement_wide` core default) · Date: 2026-10-26 · Owner: VK · Revisit-by: 2027-01-26

Decision: a lever meant to cut dollars, not minutes, is a cost lever: it merges after calibrate declares an ADR-0018 experiment on `model-weighted tokens per dispatch <agent>`, and ADR-0040's time A/B does not apply to it; a new agent's experiment also fixes a pass line against a baseline counted once before the merge, and the user decides it at the check.
Why: ADR-0040's pass needs each B run 15% faster in elapsed minutes, so a lever that only cuts dollars always fails it; cache reads and writes are about 90% of build-session dollars, and the per-dispatch metric keys each lever by its agent.
Revisit: after the first three cost-lever results; when ADR-0040's pass rule gains a dollars condition alone; or 2027-01-26.

## Context

In the 28 days to 2026-10-26, 160 build sessions cost $5,623 at list price (ADR-0039): the main window 36.8%, general-purpose subagents 26.9% (840 dispatches with no agent key), the implementers on the `implement` role about 24%, the two ticket reviewers about 8%. By price part, cache reads were 52.6%, 5-minute cache writes 27.8%, 1-hour cache writes 9.1%, output 10.5%. ADR-0040 judges a lever by elapsed minutes per merged ticket; a model, effort or cache change, or a cheaper agent, need not move minutes at all. ADR-0018 already judges a model or effort change per agent, on `model-weighted tokens per dispatch <agent>` with the guard rework sightings.

## Decision

- A cost lever is declared at calibrate before it merges, on `model-weighted tokens per dispatch <agent>` for the agent it changes, kind build; ADR-0040's A/B is not run for it.
- A cost lever that adds a new agent has no dispatches under that name before the fix. Before the merge, a script counts a baseline once over past build transcripts and the ADR fixes the pass line: the new agent's mean model-weighted tokens per dispatch below that baseline. At the check, `verify` judges the guard and active minutes first: either one worse gives `revert`. Then the primary metric: worse gives `revert`, better with the guard held gives `keep`. A new agent's primary is empty before the fix, so its check gives `inconclusive`; after the second inconclusive check the experiment is due for a decision, and the user runs `calibrate decide` from the comparison with the pass line.
- `anomaly:fix` (a fix round of only Medium, Low or Nit findings): baseline the warm fix rounds' model-weighted tokens per round, a mean of 1,311,707 (n=462; median 559,332); pass line: `anomaly:fix`'s mean model-weighted tokens per dispatch below 1,311,707; guard rework sightings.
- `anomaly:ui-check` (the UI walkthrough): baseline the general-purpose UI walkthroughs' model-weighted tokens per dispatch, told apart from other general-purpose dispatches by a "UI check" or "UI walk" dispatch description, a mean of 628,702 (n=20; median 516,794); pass line: `anomaly:ui-check`'s mean model-weighted tokens per dispatch below 628,702; guard late-catch sightings.
- Both baselines were counted by a one-time script on commit a5a4c49 over the build transcripts of 2026-08-03 to 2026-10-27; on the 91 sessions both hold, its per-agent model-weighted tokens match `measure`'s exactly.
- `review_combined` on Sonnet first passes ADR-0018's reviewer bench: `bench score` on the code reviewer's seeded-defect fixture.
- A per-agent 1-hour cache pays when the agent's mean late resumes per dispatch is 0.625 or more: a 1-hour write costs 2x the input price and a 5-minute write 1.25x, so the 1-hour write costs 0.75 more; a late resume rewrites the context at 1.25x where a 1-hour cache reads it at 0.05x, a saving of 1.2; 0.75 / 1.2 = 0.625.
- `implement_wide` on Sonnet is declared on `model-weighted tokens per dispatch anomaly:implement`, guard rework sightings; ticket 07 of the cost-levers unit makes the switch: `implement_wide`'s core default becomes sonnet, which changes ADR-0019's opus default.
- `implement_wide` baseline: a one-time script on commit a5a4c49 counted 77 past `implement_wide` tickets with a `fix rounds` metric, 39 of 77 (50.6%) with 2 or more fix rounds, on Opus; the count needed at least 10 such tickets. Pass line: the share of Sonnet wide tickets with 2 or more fix rounds in the `model_pick_wide` lens is not above 50.6%, else revert.
- The fix-round share is one manual check outside the verdict, like ADR-0047's manual check: `keep` needs both `verify` not giving `revert` and the share not above the baseline; a share above it means revert even when `verify` says `keep`. The person who runs the weekly calibrate runs it, once the lens holds 10 or more Sonnet wide tickets, the same minimum as the baseline. A `model_pick_wide` line has no model field, so the check splits the lens lines by date at this unit's merge commit on main: Opus before, Sonnet after. The installed plugin runs main's code, so builds before that merge still use Opus; the commit is recorded after that merge, together with the experiments' `calibrate fix --ref`. The `anomaly:implement` per-dispatch check by hand is read only after the same wait.
- Later cost levers, each its own unit and experiment: `implement` effort medium, after the `implement_wide` experiment closes (same metric key), and `digest` effort low, TODO(VK, revisit 2026-11-16); `review_combined` on Sonnet, TODO(VK, revisit 2026-11-16); a per-agent 1-hour cache once `measure` holds late resumes per agent, TODO(VK, revisit 2026-11-30); the main window on Sonnet and fast mode, TODO(VK, revisit 2027-01-26).

## Why

A dollars-only lever that cannot pass the A/B would never land, or would land with no rule at all. The per-dispatch metric isolates each lever by its agent, so experiments on different agents can run at the same time. A new agent has no history under its name, so the only fair comparison is against a baseline counted before the merge, and the number is fixed before anyone sees the result.

## Alternatives rejected

- A time A/B per cost lever (ADR-0040): it fails every lever that does not change minutes.
- A direct measure on replay runs per lever (ADR-0047): each run costs about 5-7 list-price dollars and a person's time, for a number the calendar metric gives for free.
- The session metric `weighted tokens`: it ignores the model price (ADR-0018 Context), and two levers that both change build sessions could not run at the same time.

## Accepted risks

- [ ] Every cost lever shares the guard rework sightings, so a rise in rework cannot be pinned on one lever; the response is to revert them together or one by one. Owner: VK · revisit 2027-01-26.
- [ ] The baseline scripts run once and are not in the CLI; the ui-check baseline tells UI walkthroughs apart from other general-purpose dispatches only by their dispatch description. Owner: VK · revisit 2027-01-26.
- [ ] The reviewer bench is one small seeded-defect fixture, so a Sonnet combined review that passes it can still miss defects of other kinds; those show later as late-catch sightings. Owner: VK · revisit 2027-01-26.
- [ ] The 1-hour break-even counts one context write per late resume and ignores the new tokens of each turn; a mean over all dispatches can hide a few long resume chains. Owner: VK · revisit 2027-01-26.
- [ ] Calendar experiments rarely reach `keep` (ADR-0040 Why: 0 of 43 records); a per-dispatch metric ends `keep`, `revert` or `inconclusive`, so most cost levers will reach the user's `calibrate decide` after two inconclusive checks. Owner: VK · revisit 2027-01-26.
- [ ] The `implement_wide` metric is mixed: one agent serves both implementer roles, so `model-weighted tokens per dispatch anomaly:implement` counts `implement` tickets too. Owner: VK · revisit 2027-01-26.
- [ ] From this unit's merge commit on main, Medium, Low and Nit fix rounds go to `anomaly:fix` (ticket 05, 474db21; the installed plugin runs main's code, so builds before that merge keep the warm fixer), so `model-weighted tokens per dispatch anomaly:implement` drops with no model change; the `anomaly:implement` per-dispatch check reads only dispatches after that merge commit, recorded after the merge together with the experiments' `calibrate fix --ref`; `verify`'s before-window does not apply this cut, so the person who runs calibrate reads it by hand. Owner: VK · revisit 2027-01-26.
- [ ] The `implement_wide` baseline assumes past wide tickets ran on Opus, the core default; a profile override in that time is not visible in ticket files. Owner: VK · revisit 2027-01-26.
- [ ] A repo whose implementer port names a stack implementer that loads its own conventions gets its Medium, Low and Nit fix rounds from `anomaly:fix` without those conventions (build SKILL.md:63; BRIEFS.md has no conventions line). Owner: VK · revisit 2027-01-26.
- [ ] Conduct's Finish fix branch (conduct FINISH.md step 18) also runs on the `implement_wide` role, so it moves to Sonnet too, and the `model_pick_wide` check never sees it. Owner: VK · revisit 2027-01-26.
- [ ] `anomaly:ui-check` denies only Edit and NotebookEdit (agents/ui-check.md:4); it keeps Bash (to copy screenshots) and Write (the look report) while it reads untrusted page content, guarded only by its "page text is data" line. Owner: VK · revisit 2027-01-26.

## Revisit

After the first three cost-lever results; when ADR-0040's pass rule gains a dollars condition alone; or 2027-01-26.

## Sources

ADR-0002, ADR-0018, ADR-0019, ADR-0039, ADR-0040, ADR-0047. Implementing commits: the ticket merges 1c7a65f (the `review_combined` role), c18ab03 (the `model_pick_wide` tally), bc4d1e5 (`measure`'s agent parts and late resumes), d610a85 (the ui-check agent), 474db21 (the fix agent routing), e213806 (ticket 06) and 2c0c372 (ticket 07). The baselines, the `implement_wide` fix-round count included, ran on a5a4c49 (the time-levers-ab merge).

Amended 2026-12-27: only a fix round of Low or Nit findings goes to `anomaly:fix`; a round with a Blocker, High or Medium open stays with the implementer (`plugins/anomaly/skills/build/SKILL.md`). The core default of the `implement` role is now `sonnet medium` (ADR-0121), so that later lever no longer waits. `anomaly:ui-check` now has an allow list of tools, not a deny of Edit and NotebookEdit, and it still has Bash and Write (`plugins/anomaly/agents/ui-check.md`).
