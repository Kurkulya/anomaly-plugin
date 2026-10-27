# Delta rounds [R8, R9]

For the main window, in a delta or conflict-merge round only.

On the caller's request, after every fix round, docs-only included (delta row). After only Medium, Low or Nit fixes the main window keeps only Blocker and High, plus a new Medium in lines that fix round wrote: it gets one more fix round, once. Any other new lower finding is `Open:`, no further round. A clean agent is done. The fix loop belongs to `build`, which picks who fixes (its Review step). On a rule trace ticket, the delta round also reruns the rules pass on the fixed SKILL.md (rules mode has no diff range) while it has an open High. Spec and tickets: the same `anomaly:plan` agent re-checks the lines of `stories.md`, `decisions.md` or the tickets that changed since its report; the caller passes the work-unit folder, not a range. Only a Blocker opens it.

A conflict-merge round (the caller merged the integration tip into the ticket branch): `anomaly:code` warm by SendMessage on `<old tip>..<new tip>`, naming the conflicted files, whose merge resolution it reviews; the tip-merge rule does not apply.

Every delta and conflict-merge round: `review start` with no `--range` (no `risk`) before its dispatch, `review close --mode delta` after. [N18]
