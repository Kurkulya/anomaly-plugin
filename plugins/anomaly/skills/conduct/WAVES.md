# Look waves

Read for a parallel wave with `look` tickets (PARALLEL.md) and at the finish of a unit with `look` ACs. CLI calls here use build's form. `<n>`: the number of the wave's `wave <n>` line in `log.md`. [AC-24, AC-25, AC-33, AC-34, D-22, D-30]

1. Deferred proof: in PARALLEL.md step 4, each `par` ticket with a `look` AC gets `ticket proof <ticket> look --wave <n>`, which writes `Proof: look wave <n>`; `check pre-merge` accepts it. Build runs no `ui_check` of its own for that ticket (build's ROUTES.md).
2. Wave check: after the wave's merges, the `ui_check` port runs once per wave on the integration tip in `<wt>`, over every `look` AC of the wave's tickets. Its dispatch is as in build's Verify step 4: the `browse` model role and effort, the `app` lines of `ports`, build's UI-CHECK.md as the core default brief. Start the dev server in `<wt>` before it and stop it after the report. The report path is `<unit>/proof/wave-<n>-look.md`, written by the `ui_check` agent with the Write tool (the exception in build's ROUTES.md).
3. Met: only when the report has every `look` AC met, write its path on each ticket of the wave: `ticket proof <ticket> look <unit>/proof/wave-<n>-look.md`, which replaces that ticket's `Proof: look wave <n>` line.
4. A report with a `look` AC not met leaves the wave proof open on every ticket of the wave. Each failure starts one fix round on a branch off that tip (`branch` port, slug `<key>-wave-<n>-fix-<m>`, m counts the rounds): the `implementer` port fixes it, the branch merges `--no-ff` into the integration branch with its message via a scratchpad file and `-F`, and a new `ui_check` check runs on the new tip, then step 3 or 4 again.
5. Conduct starts no next wave while a wave proof is open: before step 14 of SKILL.md goes on, it reads each wave ticket's `Proof: look wave <n>` line from `ticket show` and stops, naming the ticket. `mr verified` refuses too while one is open, naming the ticket.

## Finish

6. Show the user the final screenshot set once, before `anomaly:ship`: for each `look` AC of the unit, the screenshots of its last met report in `<unit>/proof/`, each labelled by its `look` AC id. [AC-24, D-5]
