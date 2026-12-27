# ADR-0094: A held finding has a kind, and the owner answers every `ask` item before the MR is ready

Status: Accepted; partly supersedes ADR-0091 (a Low or Nit that needs a decision is no longer asked at the ticket; a held line no longer ends `open:`; a held finding may be a Medium, a flake or a look difference; `finish_cap` at `auto` no longer writes straight to the open list); adds a ninth user stop to ADR-0035's list · Date: 2026-12-12 · Owner: VK

Decision: under conduct, every open item of a ticket is a held finding of one of two kinds. `fix` means the finish fixer can do it alone. `ask` means anything else: a choice, a file only the owner may write, a fact outside the repo, a flake. No ticket stops for one. At the finish, before the first fix round, conduct asks the owner one batch question over the `ask` items; the answer for each is fix, accept, later or drop. A held line ends `fixed`, `dropped:`, `accepted:` or `later:`. `mr ready` refuses while a held line has no ending. The user stop `open_items` (default `ask`) guards the question; at `auto` each unasked item is written `accepted: auto, not asked`.
Why: in one unit of 10 tickets, 21 of 65 held lines were closed `open:` with a free-text reason and no question, and 29 items reached the MR body unasked (2026-12-12). All 21 were items the fixer could never close alone, held under a rule that asked the runner to judge "needs no decision" with no test. The owner then answered 8 of them in one minute. A runner question ends the runner's run, so asking at the ticket is the slow path.
Revisit: when the batch question holds more than 20 items in a unit; or when an answer of "fix" or "drop" on an early item forces rework in more than one unit of five.

## Context

ADR-0091 moved Lows and Nits that need no decision to `held.md`, to be fixed once at the finish. A Low or Nit that needs a decision was still asked at the ticket. A runner has no question tool: where build would ask, its run ends with a stop line and conduct asks. In practice the runners held such items anyway, and the finish closed them with `held close --open '<reason>'`, which takes any text. Other open items took three more paths with no question: a ticket's free-text `Open:` line (two security Mediums went there), `mr finish --open` for a finding a delta round leaves open or for a flake, and a note in `log.md` that no step reads. No `mr` command checked any of them. These claims hold on `main` at `0c0991eb`: `plugins/anomaly/anomaly_loop/held.py`, `plugins/anomaly/anomaly_loop/mr.py`, `plugins/anomaly/anomaly_loop/log.py`, `plugins/anomaly/agents/runner.md`, `plugins/anomaly/skills/build/SKILL.md` and `plugins/anomaly/skills/conduct/FINISH.md`.

## Decision

- With `lows: at finish`, build records each Low or Nit with `held add --kind fix|ask`. A Medium whose fix needs a decision is recorded as `ask`; `held add` takes a Medium only with that kind. A flake is an `ask` item of lens `verify`. The ticket's `Open:` stays `none`.
- An `ask` line carries its reason after ` — ask: `. The reason is free text; the CLI knows only the two kinds.
- Conduct records each difference of a met `look` AC as a held Low of kind `fix`, lens `look`, and records its own notes for the finish with `held add`, never in `log.md`.
- The finish checks each unverified held finding against source with a read-only lookup, then asks one batch question: a numbered list, each item with conduct's pick and one reason. Items answered fix join the first fix round. An item that appears later gets a second question of the same shape before `mr finish`. A difference found by the finish look check is fixed at once first and asked only when it is still there.
- An item for the owner that is not yet a held line (a cumulative-review finding whose fix needs a decision, a finding the last delta round leaves open, a remaining Medium of `finish_cap`) is first recorded with `held add --ticket finish --kind ask`; a Blocker or High still open after `finish_cap` is not held, step 19's stop-and-report rule takes it. Under conduct no item goes to `mr finish --open`.
- A held finding of kind `fix` that the cumulative review raises again at Medium or higher is fixed as that finding. A raised finding of kind `ask` stays in the batch question at Medium; raised to High it is fixed as a finding or stops the run.
- `held close` ends a line with `fixed <sha>`, `dropped: <reason>`, `accepted: <reason>` or `later: <ticket or owner, date> <what>`. The `open:` ending is gone; an old one counts as no ending and may be replaced once.
- `mr ready` refuses while a held line has no ending. `mr put` does not. `mr finish --open` refuses an item with no `accepted:` or `later:` answer.
- The MR body lists answered lines under "Accepted by owner", each with the answer. A line with no answer stays under "Still open".
- `open_items` is a user stop, default `ask`. At `auto` conduct picks fix only for an item the fixer can do with no owner edit and no outside fact, else accept, and it writes `accepted: auto, not asked` with a log line. `finish_cap` at `auto` sends its remaining Medium findings to this stop.

## Why

- One yes-or-no test, "can the finish fixer do this alone?", replaces a judgement with no stated criteria. The failure was that judgement, made wrongly 21 times.
- A question at the finish costs the owner about a minute for a unit. A question at a ticket stops a runner and waits.
- A rule the CLI checks does not depend on what the agent remembers. The ready step is the ship moment, so the check sits there and a draft MR can still open early.
- A deferral needs an owner and a date, so "later" is its own ending and not a kind of "accepted".

## Alternatives rejected

- Four kinds (fix, decision, owner file, external): the CLI could group the batch, and the runner would have four choices to get wrong within a byte budget that has no room.
- A port that lists the files only the owner may write: kind `ask` with its reason covers the case in every repo.
- A token printed by `mr body` that `mr put --confirmed` needs: it proves the command ran, not that the owner saw the body.
- One question at the very end of the finish: each "fix" answer would cost a second fix round and a second full verify.
- No `auto` setting for the question: a run with no person would stop at the finish forever.

## Accepted risks

- [ ] A choice the owner rejects at the finish may cost rework in later tickets, also for a Medium. Owner: VK.
- [ ] The CLI cannot prove the owner gave an answer; an agent could write one. The answer text is in the MR body. Owner: VK.
- [ ] No code reads the owner or the date of a `later:` ending. Owner: VK.
- [ ] With `open_items = auto`, items ship unasked, marked `auto, not asked`. Owner: VK.
- [ ] The grouping of a long batch question depends on the agent, not on the CLI. Owner: VK.

## Revisit

When the batch question holds more than 20 items in a unit; or when an answer of "fix" or "drop" on an early item forces rework in more than one unit of five. The change is judged on 2 units in a row: `mr ready` passes with no unanswered item, and the owner sends no "what is still open" prompt.

## Sources

ADR-0091, ADR-0066, ADR-0035, ADR-0028, ADR-0050, ADR-0056, ADR-0083. User decisions, 2026-12-12. Implementing commits: to be added at this unit's merge.

Amended 2026-12-27: `held close --fixed` may replace an `accepted:` or `later:` ending, because a later fix of an accepted item left the MR body wrong. A `fixed` or `dropped:` ending stays final.
