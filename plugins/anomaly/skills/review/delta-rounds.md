# Delta rounds

For the main window, in a delta or conflict-merge round only.

On the caller's request, run after every fix round, docs-only included (delta row). After only Medium, Low, or Nit fixes, the main window keeps only Blocker and High, plus a new Medium in lines that fix round wrote (it gets one more fix round, once). Any other new Low or Nit that needs no decision is fixed, touched tests run, no further delta round, but with build's input `lows: at finish` it is recorded as a held finding and not fixed; only a decision, an item kept open on purpose or any other new Medium is `Open:`. A clean agent is done. The fix loop belongs to `build`, which picks who fixes (its Review step). On a rule trace ticket, the delta round also reruns the rules pass on the fixed SKILL.md (rules mode has no diff range) while it has an open High. For spec and tickets, the same `anomaly:plan` agent (or a fresh agent when `host subagent_resume = false`) re-checks the lines of `stories.md`, `decisions.md`, or the tickets that changed since its report; the caller passes the work-unit folder, not a range. Only a Blocker opens it.

For a conflict-merge round (the caller merged the integration tip into the ticket branch), run `anomaly:code` warm via follow-up when `host subagent_resume = true` (from `ports`), or as a fresh agent when `host subagent_resume = false`, on `<old tip>..<new tip>`, naming the conflicted files whose merge resolution it reviews; the tip-merge rule does not apply.

Every delta and conflict-merge round runs `review start` with no `--range` (no `risk`) before its dispatch and `review close --mode delta` (with `--of` for a plan, whole-branch or light-path review) after. A finding it first raises counts as round `fix` (conflict-merge included).
