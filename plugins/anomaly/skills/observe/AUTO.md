**Auto mode.** `conduct` runs it at its Finish, after ship; `build` runs it after a last-ticket
close only when the user called build directly. It runs only when the `user_stop observe_offer`
line of the caller's `ports` output says `auto`; at `ask` it does nothing (where ship runs, its step 9
offers `/anomaly:observe`). Run for a work unit, it first runs
`log add <unit folder> --stage observe 'auto: observe_offer → auto mode'`. Steps 1 to 8 of SKILL.md's Capture, with these
changes:

- Step 2: this window, never a digest. Under `conduct`, the `candidate:` lines of the unit's
  `log.md` (conduct writes there each observe candidate a runner hands back) are
  candidates too, each with its evidence.
- Instead of step 9, decide each candidate yourself, with no question. Record every candidate that
  matches an existing signature (step 8's match), and every new one backed by a user action (an
  interrupt, a reject, a correction, praise) or a recorded count. A runner's candidate is backed
  when it rests on a recorded count: fix rounds, Highs, a failed verify, a stop. Drop a new
  candidate that rests only on your impression (step 6).
- Write the batch with the recorded anomalies and the lens stats as Lens stats says, and run
  `apply`, with no table and no question.
- A text `apply` refuses (an `anomaly:` line for a sighting's `text`, `summary`, `fix`, `target` or
  `scope`: `privacy.check_text` in `anomaly_loop/privacy.py`, called by `parse_sighting` in
  `anomaly_loop/observe.py`): never reword it; the reword rule of the writing rules does not apply
  here. Drop that item, keep the refusal for the report, and run `apply` again without it. Any
  other `anomaly:` line: as the `apply` rules of SKILL.md's The commands.
- One question, only for memory rows (the "both" and memory-only rows of step 7): show them, one
  line each, and ask once which to write; write the chosen ones as step 10 says. No memory row: no
  question.
- The report is step 11's, then one `written:` line that lists each text it wrote (each sighting's
  `text`, each memory entry), or `written: none`, and one `dropped:` line that lists each dropped candidate (impression
  only) and each refused item with its `anomaly:` line, or `dropped: none`.
