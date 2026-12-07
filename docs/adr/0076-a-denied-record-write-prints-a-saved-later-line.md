# ADR-0076: A record write the sandbox denies prints a saved-later line and exits 0

Status: Proposed; partly supersedes ADR-0061 (what counts as a denied call, and the rule that a close bundle stopped by a denied write is no stop) · Date: 2026-12-07 · Owner: VK · Revisit-by: 2027-03-07

Decision: under a Bash sandbox, `worklog add`, `lens tally add`, `lens tally sum` and `observe apply` answer a denied write (errno 1, 13 or 30, never on native Windows) with one line `saved later: <kind> <record>` and exit 0. `backfill` rebuilds a record from that line, whatever the `is_error` flag of the result, when the same Bash command holds the matching `anomaly` call. The old `anomaly: [Errno N]` match stays beside it. The start message says once how many records were saved. Home stays out of the sandbox `allowWrite` list.
Why: the `anomaly: [Errno 30]` line with exit 2 stopped every close bundle and is the sign on which Claude Code reruns a command outside the sandbox, for a log line. A run on 2026-12-07 at `33b69ef0` printed `anomaly: [Errno 30] Read-only file system: '<home>/work-units.jsonl'` with exit 2 for `worklog add`. Backfill matched only failed results, so a calm exit 0 needs a new match rule in the same change.
Revisit: when Claude Code documents a plugin folder writable inside the sandbox (ADR-0061's revisit); when no transcript older than this change is left to rebuild (drop the `[Errno N]` rule); or 2027-03-07.

## Context

ADR-0061 made the `backfill` hook rebuild denied records from session transcripts. It found a denied call by a failed tool result whose last `anomaly:` line is `anomaly: [Errno N]`, and rebuilt the row from the options of the shell command. A close bundle stopped at the first denied step, so the build and review skills carried a rule "print `record deferred to backfill` and go on". ADR-0061 lists as an open risk that a denied call whose Bash call exits 0 is not rebuilt. `lens tally sum` writes its batch file to the data folder, which the sandbox also denies (ADR-0070), and `measure` writes home.

## Decision

- **The line.** `saved later: work unit <record JSON>` (`worklog add`, with `doc_bytes` when `--docs` is given), `saved later: lens tally <line JSON>` (one per lens), `saved later: lens sum <session>`, `saved later: observe batch <file path>`. The record is the one the command built and checked; nothing of it is written. `observe apply` probes its targets before its first write, so a denied home gets no half batch. `lens tally sum` probes the data folder before its empty check, since under the sandbox the session's tally lines exist only as saved-later lines; after its line the skills run no `observe apply`, and backfill sums the session.
- **Bundles.** A `build close` or `review close` whose only denied writes are these runs every step and exits 0. The "record deferred to backfill" rule leaves the skills; they say instead that a `saved later:` line is no failure and that the command is never run again outside the sandbox.
- **The match rule.** `backfill` reads the saved-later lines of a Bash result with `is_error` true or false, and rebuilds one only when the Bash command of that result holds the matching `anomaly` call. Each rebuilt record carries a `call` id, as before, so a rerun adds nothing twice. A line that does not parse or fails the record checks counts as a failed record.
- **The old rule stays.** A failed result whose last `anomaly:` line is `anomaly: [Errno N]` is rebuilt as ADR-0061 says, for sessions that ran before this change.
- **The start message.** `anomaly: backfill saved <n> records from sandboxed sessions`, once per new batch, through one new field of the backfill status; with failed records the text is `anomaly: backfill saved <n> records from sandboxed sessions; <m> failed records it could not rebuild — run backfill --status`. The count holds work-unit rows and observe batches, not tally lines.
- **`measure`** in a denied home prints `measure: skipped, home is read-only; the session-start hook measures` and exits 0.
- **Native Windows** is unchanged: a denied write keeps `anomaly: <message>` and exit 2 (ADR-0061).

## Why

- The command already built and validated the record, so the line is the record. Backfill no longer guesses it from shell text, and `doc_bytes` is kept.
- Exit 0 with no `[Errno` text removes the sign that makes the harness leave the sandbox, and a bundle needs no special stop rule.
- The matching-call condition keeps a `cat` of an old log from adding a row.
- Home stays out of `allowWrite` because it holds the profile and the addenda that skills load; a sandboxed command that could write there could change what every later session is told.

## Alternatives rejected

- **Add home to the sandbox `allowWrite` list:** see the last Why item.
- **A short marker line, with the row still parsed from the command:** keeps the shell parser and the stop-step rules, and loses `doc_bytes`.
- **Drop the `[Errno N]` rule now:** denied calls of older sessions not yet rebuilt would be lost.
- **Show the saved count at every start:** the same total would repeat.

## Accepted risks

- [ ] The saved count shows one session start late, since `backfill` runs in the background beside the nudge. Owner: VK · Revisit: 2027-03-07.
- [ ] A saved-later line is trusted from the session's own tool result, as the `[Errno N]` line was (ADR-0061); the record checks and the checks of ADR-0003 stay the boundary. Owner: VK · Revisit: 2027-03-07.
- [ ] Two match rules live side by side until the old one is dropped. Owner: VK · Revisit: 2027-03-07.

## Sources

Main at `33b69ef0`.
