# Routes

Loaded only for a ticket that covers a `look`, `measure`, or `docs` AC. An AC copy's tag is its kind (`- [ ] AC-n [look]:`); an untagged AC is `behaviour`. CLI calls here use the form of SKILL.md's CLI calls.

- A `behaviour` AC runs Red first, as in SKILL.md.
- With no `behaviour` AC, skip the red step: no test-writer dispatch, no red commit, and no `Red:` line.
- `look` and `measure` ACs are proven with `ticket proof`, before `check pre-merge`:
  - `look`: with "stop before Merge", its `ui_check` runs at its merge turn, on its branch, after the tip merge and before its own merge; without it, in Verify. Run Verify step 4; its report is `.anomaly/<unit>/proof/<NN>-look.md`. Pass the agent that absolute report path and the absolute paths of `.anomaly/<unit>/explore.md` and `.anomaly/<unit>/references.md` when they exist, all in the main checkout. Only when that report has every `look` AC met, run `ticket proof <ticket> look .anomaly/<unit>/proof/<NN>-look.md`. `anomaly:ui-check` writes that report with Write and copies its screenshots (UI-CHECK.md), an exception to SKILL.md's `.anomaly` rule.
  - `measure`: in Verify, take the measurement the AC names on the ticket tip. Only when the value meets the AC, run `ticket proof <ticket> measure '<command>' '<value>'`.
  - A `look` or `measure` AC not met is a real failure: the ticket's first implementer fixes it, as in SKILL.md's Verify, then run a delta round and verify again (with `full verify: at finish`, the touched tests, not `command verify`). For `look`: one failed try; before the delta round, `ticket red --changed` with the reason when a test file of the `Red:` line differs from the one at the `Red:` commit, whoever changed it; the finish checks every `look` AC again.
  - After a conflict merge (Merge step 3), take the `look` and `measure` proofs again on the new ticket tip, `look` at its turn.
- A `docs` AC needs no `Proof:` line; the review checks the doc it names.
- Review mode and the security reviewer follow [review's Modes](../review/SKILL.md).
