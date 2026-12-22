# Planning formats

The shapes the planning skills share. A skill links this file and does not repeat a shape. The CLI
reads the line names, so keep them exact.

## stories.md

One file per work unit, at `.anomaly/<work-unit>/stories.md`. Warn at 6 KB and hint at a split.

```
# <title>
Sources: <where the stories came from> · Gathered: <date>
Why: <what the work is for>
Rules for all stories: <rules that hold for every story>

## 1. As a <who>, I want <what>, so that <why>.
- AC-1: <criterion>
- AC-2: <criterion> (verbatim <source>)
Amended <date>: <what changed> — <why>

## Out of scope
- <item> — owner: <unit, ticket or ADR>
```

- A source criterion is kept word for word and tagged `(verbatim <source>)`.
- A scenario is added only when an AC is unclear.
- UI copy is in bold, endpoints in backticks; a scenario's steps follow `**Scenario N — <name>:**`.
- Each AC id is unique and is never renumbered. A withdrawn AC stays in place with an
  `Amended <date>:` line.
- An AC line may carry one proof-kind tag between the id and the colon:
  `- AC-1 [behaviour|look|measure|docs]: <criterion>`. The tag says what proves the AC: `behaviour` (an
  automated test), `look` (a screenshot check), `measure` (a measured number) or `docs` (a review of a doc
  that is the deliverable); app output text is `behaviour`. An untagged AC counts as `behaviour`.
  `check stories` refuses any other word in the brackets, case included, and any other text before the
  colon; the line still counts as that AC (ADR-0029). With `explore.md` or `references.md`, a `look` AC names its reference file, the `explore/<file>` or `reference/<file>` of a `Reference:` line, in the criterion, after the colon.
- An Out of scope line needs the marker `— owner:`. Only the first `— owner:` starts the owner. It is a unit, ticket or ADR that holds the item, never a `D-n`; a `D-n` in brackets after it, such as `(D-3)`, is a citation and is allowed. A plain `owner:` elsewhere is ignored. The owner must exist in the checkout (a unit folder under `.anomaly/` other than this unit, written with or without backticks, bare or as a path; a ticket file of this unit as `ticket NN`, or of another unit as ``ticket NN of `<unit>` `` (the ticket is in that unit's `tickets/`; "in `<unit>`" names no ticket), or the path of a ticket or ADR file; an ADR file as `ADR-NNNN`, found in the folder the `adr_folder` port names (core `docs/adr/`) or in the `adr/` of a unit folder) or carry `TODO(<owner>, revisit YYYY-MM-DD)` with a real date. A unit is never the owner of its own item. A person or a skill needs the key; a placeholder is never an owner. `check stories` finds the owners from the folder `<root>/.anomaly/<unit>`; a work unit anywhere else gets one layout error.

## decisions.md

One line per entry, written after each round, settled items only. Numbers are never reused.

- `- D-n: <decision>. Why: <one line>. Source: <where>`, where `<where>` is a file:line, a commit, an ADR
  or the text "user, <date>".
- Add the tag ` ADR?` when the decision may need an ADR.
- Prefixes: `Test seam:`, `Open:`, `Risk:`, `Breaking:` (a change that breaks a caller; `mr body` lists these in the MR body), `Edge:` (it answers one row of plan-spec check 10 for one AC: `- D-n: Edge: AC-n, <trigger> → <outcome>`). A prefix may follow the D-n id: `- D-n: Breaking: …`.
- A changed line gets a second line `Amended <date>: <what changed>`.
- `- T-n: **<term>** — <meaning>. Avoid: <words>.` is one settled term, waiting to be written into
  the glossary.
- A decision that leaves an item out of scope ends its text with `— owner: <unit, ticket or ADR>`. Only the first `— owner:`
  counts, up to the first `. Why:` or `. Source:`. The owner is never a `D-n` (a bracketed `(D-n)` is allowed), and
  follows the same existence rule as an Out of scope owner.

## finish.md

Written only by `mr finish`, in the unit folder, one line per item, no line twice: `Open: <item>` (the item holds ` — accepted: ` or ` — later: ` and the answer, else `mr finish --open` refuses it)
or `Breaking: <item>` (approved at the finish). `mr body` lists an `Open:` line with an answer under Accepted by owner, and a `Breaking:` line under Breaking changes.

## held.md

Written only by `held add` and `held close` (`plugins/anomaly/anomaly_loop/held.py`: `LINE` is the shape, `ENDING` the endings), in the unit folder, one line per held finding, no line twice:
`- <ticket> · <severity> · <lens> · <fix|ask> · <path>:<line> — <problem> — fix: <fix>`, an `ask` line plus ` — ask: <reason>`; ticket is two digits or `finish`, severity `Low` or `Nit` (`Medium` with `ask`).
The finish ends each line with one of ` · fixed <sha>`, ` · dropped: <reason>`, ` · accepted: <reason>` or ` · later: <ticket or owner, date> <what>`.
`mr body` lists a line that ends `accepted:` or `later:` under Accepted by owner, and a line with no ending or an old `open:` ending under Still open; a line of another shape is listed as `- <line body> (held)`. `mr ready` refuses a unit with an unended line or an old `open:` ending.

## findings.md

Written only by `finding add` (`plugins/anomaly/anomaly_loop/finding.py`), in the unit folder, one line per finding fixed at a ticket, no line twice:
`- <ticket> · <severity> · <lens> · <path>:<line> — <problem>`; ticket is two digits, severity `Medium`, `Low` or `Nit`. The finish writes no line.
`finding list --limit <n>` prints at most n lines for a brief: the Medium lines first, then the Low and Nit lines, newest first in each group; a line of another shape is skipped ([ADR-0098](../../../docs/adr/0098-fixed-findings-are-recorded-in-findings-md-for-later-briefs.md)).

## explore.md

Written by `explore` only when the user says "settled", in the unit folder; its decisions go to `decisions.md`
as `D-n` lines, never here. The reference files are under `explore/` beside it, git-excluded with `.anomaly/`.

```
Branch: explore/<work unit>
Tip: <sha>
Reference: explore/<file> — <what it shows>
```

One `Reference:` line per file: a screenshot or a probe output. This line shape is the one rule for `explore.md` and `references.md`.

## Ticket

One file per ticket, `tickets/NN-slug.md`. `slice` writes these lines:

```
# NN: <title>
Status: ready-for-agent | ready-for-human (<why>)
Blocked by: none | 01 (<reason>), 03 (<reason>)
Covers: AC-2, AC-5 | none
Tests: <levels>
Key: <key> | no-ticket
Model: implement | implement_wide
Size: ~<n> lines | ~<n> lines — <reason>
Gate: <date or outside step>

What to build: <behaviour, 1-3 sentences>
Touches: <paths and symbols, new ones marked, no line numbers>
Restates: <files that repeat a changed rule>
Reuse: <path> (<symbol>)
Out of scope: <one line, when a sibling ticket owns it>

- [ ] AC-2: <verbatim>
Decisions:
- D-3: <verbatim from decisions.md>
```

- An AC is copied with its proof-kind tag, if it has one: `- [ ] AC-2 [look]: <verbatim>`. The light-path draft check, the ticking of `ticket result` and `ticket amend --after` read both shapes.
- The key line is the line the `key_line` port names (core `Key:`, shown above). It holds a tracker key or `no-ticket`.
- `Gate:` only when the ticket was gated. `Restates:` only on a ticket that changes a rule.
- `Reuse:` only when slice's grep found an existing helper, constant, query or test setup; entries are comma-separated.
- `Model:` is the implementer's model role; a ticket without it runs on `implement`.
- `Size:` is slice's guess of the ticket's changed lines; the reason after the dash is for a ticket outside the band. The band and the count are in [ADR-0092](../../../docs/adr/0092-slice-aims-a-ticket-at-100-to-400-changed-lines.md).
- `conduct next` reads the file paths of `Touches:` to pick what starts (`touched_paths` in `anomaly_loop/ticket.py`); a bracketed note is never read for paths, so write each path outside brackets.
- `Result:`, `Metrics:`, `Built:`, `Reviewed:`, `Verified:`, `Green:`, `Red:`, `Red-changed:` and `Proof:` are written later by the
  CLI (`Proof:` stands in for `Red:` when no AC is `behaviour`, and a `look` or `measure` AC needs its `Proof:` line on any ticket); a later stage writes `Amended` through `ticket amend` (`--after AC-n | D-n | T-n` for stories.md and decisions.md; `--after AC-n` also finds a ticket's `- [ ] AC-n:` or `- [x] AC-n:` line, tagged or not). `slice` writes none of them.
- A light-path ticket from `diagnose` has `Blocked by: none` (`ticket show` warns without a `Blocked by:` line), `Covers: AC-1`, `Status: ready-for-agent`,
  the `Tests:` line, then `Repro: <command>` (runnable as written, red at hand-over). AC-1 is the exact symptom gone with the repro
  green. The body holds Symptom, Root cause, Fix, Risk, and the seam or a no-correct-seam finding, and a
  `## Hypotheses` section: 3 to 5 numbered lines, each `1. <hypothesis>: confirmed | refuted, probe <output>`.
  The section ends at the first non-blank line that is not a numbered item. `ticket adhoc --from` refuses a draft without it.

## log.md

Events only. Each line is `<YYYY-MM-DD HH:MM> <stage>: <text>`, written only by `log add`.

The `specify` line starts its text with `ACs: AC-1, AC-2, …;`: every AC id of `stories.md` at that
run, then the claim-check result. `check stories` reads those ids.

A choice made at a user stop without asking writes the text `auto: <stop> → <choice>`; the next stop
report lists those lines (the stop names: User stops in the reference). Each observe candidate of a build runner's close summary or branch tip is a line with the text `candidate: <line>`, which observe's auto mode reads. Conduct's `conduct: fresh session` line, written before its question, is read by `conduct next` when it is the newest line. It also counts `conduct`'s `conflict <NN-slug>` lines ([reference](../../../docs/reference.md)).

## Triage words

The `Status:` of a ticket:

- `ready-for-agent`: `build` can take it.
- `ready-for-human (<why>)`: a person does it; the reason is in the brackets.
- `needs-info`: waits for an answer.
- `wontfix`: closed without work.

`in-progress` and `done` are run states. The CLI sets them; a skill never writes them.

## Next-step offer

End a stage with one line naming the next skill: `/anomaly:<name> <work unit>`. Use a widget only when
the client has one; otherwise this plain line is the offer.

## ADR front block

An ADR starts with a block of about 1.5 KB, on top, before the long text:

- Decision: what was decided, in a sentence or two.
- Why: the reason, with the evidence.
- Revisit: the event or date that reopens it.

## Raised label files

Two files in the project's `.anomaly/raised/` folder, both written by the `raised` commands (`plugins/anomaly/anomaly_loop/raised.py`; [ADR-0100](../../../docs/adr/0100-a-raised-finding-gets-one-cause-and-one-origin-label-from-closed-lists.md)):

- `pending-labels.jsonl`: the label rows of `raised label` and `raised hand-apply` written while home was read-only. One JSON object per line: the fields of `LABEL_FIELDS` (`raised.py`) and a value from `RAISED_CAUSES` or `RAISED_ORIGINS` (`constants.py`). `raised report` reads it; `raised collect` moves each valid line of a stored finding to home (one whose label home holds is dropped), the rest stay. `pending.lock` guards it.
- `hand-labels.md`: the owner's sample of stored findings. `raised hand-sample` writes it (it never overwrites a file): a header that lists the values of each label kind, then a block per finding, `## <id>`, the lines `lens: … · severity: … · round: …`, `at:`, `ticket:` and `problem:`, and the empty lines `cause:` and `origin:`. `raised hand-apply` stores a filled block as up to two hand labels, one per kind with none yet, skips a block with an empty field or an unstored id, and refuses the whole file when a block names a field twice.

## references.md

Written in the unit folder; the files are under `reference/` beside it, git-excluded with `.anomaly/`. Its `Reference:` line follows the `explore.md` rule.

```
Origin: <source> · version <id> · saved <date>
Reference: reference/<file> — <what it shows>
```

One `Origin:` line per source, with its `Reference:` lines under it; the version is `no version` when the source has none.

Only a file an AC can name gets a `Reference:` line. A picture's line may name the file with its exact values after `values:`, as in `Reference: reference/night.png — request diagram, night; values: reference/canvas/Night.dc.html`.

A unit with no reference has the file with the one line `References: none`.
