# Routes

Loaded only for a ticket that covers a `look`, `measure` or `docs` AC. A route is the steps a ticket goes through in `build`, chosen by the proof kinds of the ACs it covers. An AC copy's tag is its kind (`- [ ] AC-n [look]:`); an untagged AC is `behaviour`. CLI calls here use the form of SKILL.md's CLI calls.

- A `behaviour` AC: Red first, as in SKILL.md.
- No `behaviour` AC: no red step, so no test-writer dispatch, no red commit and no `Red:` line. [AC-15]
- `look` and `measure` ACs are proven with `ticket proof`, in Verify, before `check pre-merge`:
  - `look`: Verify step 4 runs (the `ui_check` port on `anomaly:ui-check`); its report is `.anomaly/<unit>/proof/<NN>-look.md`. Pass the agent that report path and the path of `.anomaly/<unit>/explore.md` when it exists, both absolute in the main checkout. Only when that report has every `look` AC met, `ticket proof <ticket> look .anomaly/<unit>/proof/<NN>-look.md`. The `ui_check` agent writes its report with the Write tool and copies the report's screenshots with `cp` into `proof/<report stem>/` beside it (here or in conduct's wave and finish checks): an exception to SKILL.md's rule that every `.anomaly` edit goes through the CLI.
  - `look` on a ticket of a parallel wave (`ticket show` has `Proof: look wave <n>`, which conduct writes with `ticket proof <ticket> look --wave <n>`): no `ui_check` of its own and no new proof, after a conflict merge too; conduct's one wave check writes the report path (conduct's WAVES.md).
  - `measure`: take the measurement the AC names on the ticket tip. Only when the value meets the AC, `ticket proof <ticket> measure '<command>' '<value>'`.
  - A `look` or `measure` AC not met is a real failure: the ticket's first implementer fixes it, as in SKILL.md's Verify, a delta round, verify again.
  - After a conflict merge (Merge step 3), take the `look` and `measure` proofs again on the new ticket tip.
- A `docs` AC needs no `Proof:` line; the review checks the doc it names.
- Review: the mode and the security reviewer follow [review's Modes](../review/SKILL.md). [AC-19]
