# Routes

Loaded only for a ticket that covers a `look`, `measure`, or `docs` AC. A route is the set of steps a ticket goes through in `build`, chosen by the proof kinds of the ACs it covers. An AC copy's tag is its kind (`- [ ] AC-n [look]:`); an untagged AC is `behaviour`. CLI calls here use the form of SKILL.md's CLI calls.

- A `behaviour` AC runs Red first, as in SKILL.md.
- With no `behaviour` AC, skip the red step: no test-writer dispatch, no red commit, and no `Red:` line.
- `look` and `measure` ACs are proven with `ticket proof`, in Verify, before `check pre-merge`:
  - `look`: run Verify step 4 (the `ui_check` port on `anomaly:ui-check`); its report is `.anomaly/<unit>/proof/<NN>-look.md`. Pass the agent that absolute report path and the absolute paths of `.anomaly/<unit>/explore.md` and `.anomaly/<unit>/references.md` when they exist, both in the main checkout. Only when that report has every `look` AC met, run `ticket proof <ticket> look .anomaly/<unit>/proof/<NN>-look.md`. `anomaly:ui-check` writes the report with the Write tool and copies its screenshots beside it (UI-CHECK.md), which is an exception to SKILL.md's rule that every `.anomaly` edit goes through the CLI.
  - `look` on a ticket of a parallel wave (`ticket show` has `Proof: look wave <n>`, which conduct writes with `ticket proof <ticket> look --wave <n>`): skip its own `ui_check` and write no new proof, even after a conflict merge; conduct's one wave check writes the report path (conduct's WAVES.md).
  - `measure`: take the measurement the AC names on the ticket tip. Only when the value meets the AC, run `ticket proof <ticket> measure '<command>' '<value>'`.
  - A `look` or `measure` AC not met is a real failure: the ticket's first implementer fixes it, as in SKILL.md's Verify, then run a delta round and verify again (with `full verify: at finish`, the touched tests, not `command verify`).
  - After a conflict merge (Merge step 3), take the `look` and `measure` proofs again on the new ticket tip.
- A `docs` AC needs no `Proof:` line; the review checks the doc it names.
- Review mode and the security reviewer follow [review's Modes](../review/SKILL.md).
