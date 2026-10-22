# Routes

Loaded only for a ticket that covers a `look`, `measure` or `docs` AC. A route is the steps a ticket goes through in `build`, chosen by the proof kinds of the ACs it covers. An AC copy's tag is its kind (`- [ ] AC-n [look]:`); an untagged AC is `behaviour`. CLI calls here use the form of SKILL.md's CLI calls.

- A `behaviour` AC: Red first, as in SKILL.md.
- No `behaviour` AC: no red step, so no test-writer dispatch, no red commit and no `Red:` line. [AC-15]
- `look` and `measure` ACs are proven with `ticket proof`, in Verify, before `check pre-merge`:
  - `look`: Verify step 4 runs (the `ui_check` port), then `ticket proof <ticket> look <report path>` with its report.
  - `measure`: take the measurement the AC names on the ticket tip, then `ticket proof <ticket> measure '<command>' '<value>'`.
- A `docs` AC needs no `Proof:` line; the review checks the doc it names.
- Review: combined mode when every AC is `look` or `docs`; ticket mode with a `behaviour` AC; `risk` adds security in both, as review's Modes say. [AC-19]
