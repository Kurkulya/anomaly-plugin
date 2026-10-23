# Look waves

Read for a parallel wave with `look` tickets (PARALLEL.md) and at the finish of a unit with `look` ACs. CLI calls here use build's form. `<n>`: the number of the wave's `wave <n>` line in `log.md`. A wave ticket is one that holds `Proof: look wave <n>`. [AC-24, AC-25, AC-33, AC-34, D-22, D-30]

1. Deferred proof: in PARALLEL.md step 4, each `par` ticket with a `look` AC gets `ticket proof <ticket> look --wave <n>`, which writes `Proof: look wave <n>`; `check pre-merge` accepts it. Build runs no `ui_check` of its own for that ticket (build's ROUTES.md).
2. Wave check: after the wave's merges, the `ui_check` port runs once per wave on the integration tip in `<wt>`, over every `look` AC of the wave tickets. Its dispatch is as in build's Verify step 4: the `browse` model role and effort, the `app` lines of `ports`, build's UI-CHECK.md as the core default brief. Pass it the absolute report path `<unit>/proof/wave-<n>-look.md` and the absolute path of `<unit>/explore.md` when it exists. Start the dev server in `<wt>` before it and stop it after the report. The agent writes the report and copies its screenshots beside it (the exception in build's ROUTES.md).
3. Met: only when the report has every `look` AC met, write its path on each ticket that holds `Proof: look wave <n>`: `ticket proof <ticket> look <unit>/proof/wave-<n>-look.md`, which replaces that line.
4. A report with a `look` AC not met leaves the wave proof open on each wave ticket. Each failure starts one fix round on a branch off that tip (`branch` port, slug `<key>-wave-<n>-fix-<m>`, m counts the rounds): the `implementer` port fixes it, and the branch merges `--no-ff` into the integration branch with its message via a scratchpad file and `-F`. After each fix round's merge: `anomaly:review` delta on `<pre-merge tip>..<merge>` in `<wt>`, warm, then one `command verify`, then a new `ui_check` check on the new tip, so each failure is checked again (step 3 or 4).
5. Conduct starts no next wave while a wave proof is open: before step 14 of SKILL.md goes on, it reads each wave ticket's `Proof: look wave <n>` line from `ticket show` and stops, naming the ticket. `mr verified` refuses too while one is open, naming the ticket.

## Finish

6. Step 19's `ui_check` runs on the final tip over every `look` AC of the unit, since a later wave may have changed an earlier screen. Pass it the absolute report path `<unit>/proof/finish-look.md` and the explore.md path as in step 2; its screenshots are copied beside the report.
7. Show the user the final screenshot set once, before `anomaly:ship`: the screenshots of `<unit>/proof/finish-look.md`, each labelled by its `look` AC id. [AC-24, D-5]
