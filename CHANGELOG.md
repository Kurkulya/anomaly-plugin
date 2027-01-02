# Changelog

Each release is a signed git tag `vX.Y.Z`, and the same number is the `version` in
`plugins/anomaly/.claude-plugin/plugin.json` and in the root `pyproject.toml`. The numbers follow
semantic versioning: while the first number is 0, a minor step (0.1 → 0.2) may change commands,
file formats or skills in a way that needs action from you. The README says how to pin a release
and how to roll back to one.

A release starts with a pull request that sets the new number in both files and adds its
`## vX.Y.Z` section here, at the top. When it merges to `main`, CI signs the tag with a
release-only key, whose public half is in `.github/allowed_signers`, and publishes a GitHub
Release with that section as its notes (ADR-0068).

## v0.24.0 — 2027-01-02

Added:

- The digest shows two new lines under "Per merged ticket": the review
  dollars per ticket, and the median changed lines. The size stands beside
  the cost, because a bigger ticket also costs more to review. The plan
  reviewer does not count, because it reads specs and tickets, not diffs.

Fixed:

- When the plugin refuses a shell command of a subagent because it writes a
  file, the message now says how to go on: run the command again without the
  write. Before, the subagent could stop and wait for you. The plugin still
  refuses the same commands.

## v0.23.0 — 2027-01-01

Changed:

- The build skill gives a stricter brief for a fix round after a review. It
  asks for the smallest change that fixes the finding, for a check of each
  case before a word such as "only" or "always", for stricter tests, and for
  one read of the whole diff before the commit. The aim is fewer repeat fix
  rounds.

Fixed:

- The test suite passes on native Windows, and CI runs it there too. This
  matters only to people who work on the plugin itself.

## v0.22.0 — 2026-12-31

Added:

- `anomaly trace <unit>` writes the timeline of one work unit: its tickets,
  stages, subagents and fix rounds, with their tokens and list-price
  dollars. `--calls` adds each model and tool call. The file holds no
  prompts, commands or file paths. See
  [ADR-0123](docs/adr/0123-a-unit-trace-is-built-after-the-work.md).
- `anomaly trace <unit> --send` sends the timeline to a trace viewer, such
  as Jaeger, on this computer only. See
  [ADR-0124](docs/adr/0124-a-unit-trace-is-sent-only-to-this-computer.md).
- The reference has a guide to open a trace in Jaeger, and one for the live
  export of Claude Code.

Changed:

- The build skill keeps its merge and close steps in a file of their own,
  `MERGE-CLOSE.md`. A ticket runner no longer loads them. The steps are the
  same. See
  [ADR-0117](docs/adr/0117-an-actors-list-holds-only-the-files-it-loads.md).
- The code of the CLI is split into smaller modules, and tests keep it free
  of import circles. The commands work as before, with one exception: when
  the package is installed without its plugin folder, `anomaly bench run`
  records no plugin version. See
  [ADR-0125](docs/adr/0125-each-module-has-a-domain-with-allowed-imports.md)
  and
  [ADR-0126](docs/adr/0126-modules-have-no-import-circle-a-length-limit-and-listed-direct-calls.md).

Fixed:

- `anomaly backfill` shows the `commit: failed` line again when it cannot
  commit the review counts it rebuilt.

## v0.21.0 — 2026-12-28

Breaking changes (action needed):

- `anomaly bench run`, `anomaly bench skill` and `anomaly bench replay`
  refuse to start when the eval spend of the month reaches 75 dollars at
  list price, also when you never set a cap. To go on, set a higher
  `eval_month_usd` in your profile, or add `--over-cap` to one call. See
  [ADR-0085](docs/adr/0085-bench-run-headless-history-and-caps.md).

Added:

- The digest shows the eval spend of this month against the cap, split per
  bench command, and the spend of last month.
- `anomaly bench skill` keeps a history of its runs and prints a `vs last`
  line per case: the checks lost and gained since the last call.
- The reference has a Model upgrade check: what to run before you switch to
  a new model.
- `anomaly mr body --title '<text>'` sets the title of the pull request. A
  note tells you when a long title was cut.
- `anomaly worklog start`, `anomaly build start` and `anomaly review start`
  accept `--session <id>`.
- `anomaly review close --feature <unit> --reviewed` accepts a bare ticket
  number, such as `02`.

Changed:

- `anomaly mr put` sends the title together with the body, so it replaces a
  title that you changed on the host. On GitLab it keeps the draft state.
- `anomaly held close --fixed` can replace an `accepted:` or `later:`
  ending, when a finding is fixed after all.
- The compare lines of `bench run` and `bench skill` name the exact model
  of the older call when it differs.
- Every ADR on `main` is `Accepted` or `Superseded`, and has a revisit date
  only when the date itself is the reason to look again. See
  [ADR-0118](docs/adr/0118-accepted-means-merged-and-a-date-is-a-trigger.md).

Fixed:

- The pull request text no longer says `no CI ran`, which could be false.
- How to review shows equal commits in a row as one line with a count.

## v0.20.0 — 2026-12-26

Added:

- A bench report of several runs shows the lowest and the highest run
  beside false High, recall and precision. Two new lines count the planted
  defects: `pass@k` for those found in at least one run, `pass^k` for those
  found in every run. `anomaly bench facts` shows the same for its expected
  facts. See
  [ADR-0077](docs/adr/0077-bench-score-prints-recall-and-precision-at-the-medium-floor.md).

Changed:

- `anomaly bench run` does 3 runs by default, up from 1, so a call without
  `--runs` costs about three times more. Pass `--runs 1` for one run.
  `anomaly bench skill` still does 1.

Fixed:

- The plan reviewer no longer numbers two files as one text, which gave
  findings with a line number that does not exist.
- The bench gives a test set the same fingerprint on Windows, Linux and
  Mac. On Linux and Mac, the first run of most sets after the update is not
  compared with your older runs, and `--before` can ask for a new run of
  the old version.
- The `plan-tickets` set accepts one more correct line for a planted
  defect. Its first run after the update is not compared with your older
  runs.

## v0.19.0 — 2026-12-26

Breaking changes (action needed):

- A new problem needs an `effort`: `S` (an hour or less), `M` (a session)
  or `L` (more). `anomaly observe apply` refuses a new problem without it
  and refuses `effort` on a win. `anomaly assess record --verdict adopt`
  refuses a new anomaly without `--impact` and `--effort`. The skills of
  this version send these values. Add them to your own batches and
  scripts. Your stored records stay valid.

Added:

- The backlog has a limit of 150 open problems. Above it, `anomaly
  calibrate plan` offers to close the quiet problems with the lowest
  score, and the weekly message names the excess. Nothing is refused, and
  nothing closes without your yes. See
  [ADR-0116](docs/adr/0116-the-backlog-has-a-limit-that-offers-closings.md).
- `anomaly calibrate plan` shows how many problems of the last 30 days
  have an effort.
- `anomaly bench run --holdout` runs two new test sets, `holdout-code` and
  `holdout-security`. They only judge a change to a reviewer and are never
  used to improve it, so they print totals and never the name of a planted
  defect. Each run costs money, as every `bench run` does. See
  [ADR-0115](docs/adr/0115-a-holdout-set-judges-a-reviewer-change-and-is-never-tuned-on.md).
- `anomaly bench run --before <dir>` compares a holdout run with the last
  run of the reviewer file in an older plugin folder.

Changed:

- A problem seen 2 or more times is now offered as `stale` after more than
  60 quiet days. Before, only a problem seen once was offered.
- `/anomaly:observe` shows the effort of each problem in its table.
- `/anomaly:calibrate` has a new rule: before you merge a change to the
  code or security reviewer, run its holdout set. More than 1 lost defect
  blocks the merge.
- The `feature`, `feature-rules`, `feature-cumulative` and `docs` sets of
  `anomaly bench` are rewritten to match what these reviewers check today.
  Their first run after the update is not compared with your older runs.

## v0.18.0 — 2026-12-25

Changed:

- The ticket review at the end of `/anomaly:slice` now stops a ticket that
  leaves out a result its test must check: an exact text, a name, a value
  or a displayed line. It is a Blocker only when the review names one
  concrete case with no stated result. Expect a few more questions before
  build starts. A light-path task has no ticket review, so nothing changes
  there.
- The `plan-tickets` set of `anomaly bench` has one more planted defect
  and one more decoy. Its first run after the update is not compared with
  your older runs.

## v0.17.0 — 2026-12-25

Added:

- `fix rounds per ticket` is a new metric for an experiment: how many
  times review findings had to be fixed on a merged ticket. `anomaly
  calibrate declare` accepts it, and `calibrate verify` compares the
  tickets before and after the fix. It needs 20 tickets from 5 work units
  on each side. The experiment is due after 40 tickets from 5 work units,
  or at its check date. See
  [ADR-0114](docs/adr/0114-an-experiment-can-be-judged-on-fix-rounds-per-ticket.md).
- `anomaly build close` stores the fix rounds and the changed lines of
  each ticket in `work-units.jsonl`. Tickets closed before this version
  have no count there. They are left out and never read as 0, so the first
  results say "cannot tell" until enough new tickets are closed.
- `anomaly build close` warns when `--fix-rounds` is lower than the number
  of repeat reviews in the log. It still saves the ticket.
- `anomaly digest` shows the fix rounds per merged ticket and the share of
  tickets with 2 or more, the last 14 days against the 14 before.

Changed:

- `/anomaly:calibrate` has a new rule: before you merge a change to a
  reviewer or to the review skill, run the reviewer benchmark. A set that
  loses more than 1 planted defect blocks the merge.
- With an open experiment on the new metric, the weekly reminder stops
  with an error, once a week, when `work-units.jsonl` cannot be read.

## v0.16.0 — 2026-12-25

Added:

- `anomaly digest` shows what a merged ticket costs you, not only the
  machine: your minutes, your prompts and your approvals per merged
  ticket, the last 14 days against the 14 before. They are estimates to
  look at and never decide an experiment. See
  [ADR-0113](docs/adr/0113-the-users-cost-is-reply-minutes-prompts-and-approvals.md).
- `anomaly measure` stores two new numbers for each Claude session:
  `reply_min`, the minutes you spent replying, and `approvals`, the
  dialogs and permission prompts you answered with a click. Older rows
  lack them. Run `anomaly measure --full` once to fill them for
  transcripts that are still on disk.

Fixed:

- One broken session log no longer stops `anomaly measure` for all
  sessions. A session that cannot be read keeps its older row, is named in
  a new `not readable:` line and is read again on the next run.
- A tool call or a denial with a broken id, name or kind in the log is
  still counted. Tool calls with no id now count one by one; before, all
  of them in one log counted as one.

## v0.15.0 — 2026-12-24

Added:

- `anomaly bench skill` runs a prompt with and without the plugin, scores
  both answers with text checks and prints the difference. Three cases
  come with it: `diagnose`, `interview` and `specify`. It starts paid
  `claude` runs with no sandbox, so it needs `--max-total-usd`, a dollar
  limit for the whole call. See
  [ADR-0112](docs/adr/0112-our-own-command-compares-a-skill-with-and-without-the-plugin.md).

Changed:

- The first reply of `/anomaly:interview` now holds the first round of
  questions. The work unit name is a default that you can reject, and the
  question about a reference is one of the numbered questions. "All
  picks" does not answer that one, so it is asked again.
- When an idea conflicts with an ADR, `/anomaly:interview` says that only
  you can reopen it.
- `anomaly ci log` and `anomaly ci watch` exit 6, not 2, when a sandbox
  blocks `glab`. Build and conduct then say that CI is not checked and go
  on. Ship still stops and asks you to check the pipeline.
- When a sandbox blocks `glab`, `anomaly mr put`, `mr ready` and
  `mr show` print one line to run in your own terminal and exit 6. On
  native Windows they keep the error and exit 2.

## v0.14.0 — 2026-12-23

Added:

- `anomaly roadmap check` reads the tables of `.anomaly/roadmap.md`. It
  reports broken links, cycles, bad rows and rows cut off from their
  table, warns about finished units that the roadmap misses, and lists the
  rows that can start. With `--graph` it prints the open rows as a Mermaid
  diagram. A repo with no roadmap file needs no change. See
  [ADR-0103](docs/adr/0103-the-roadmap-is-flat-rows-in-one-table-file.md).
- The new skill `/anomaly:roadmap` shows the roadmap, draws it, proposes
  updates and adds ideas as rows. It writes to the file only after your
  yes.

## v0.13.1 — 2026-12-23

Fixed:

- Every command that reads session transcripts now uses the active Claude
  profile. When `CLAUDE_CONFIG_DIR` is set, the default folder is
  `$CLAUDE_CONFIG_DIR/projects`; before, it was always
  `~/.claude/projects`. `--projects` and `ANOMALY_PROJECTS` still win.
  Rows that are already in `metrics.jsonl` stay as they are.
- Calls on Opus 5.6, Sonnet 5.6 and Fable 5.2 get their list price.
  Before, they added no dollars.
- Each `bench run` row stores the exact model ids of its run in the new
  key `model_ids`, so a change of the model behind a word like `opus` is
  visible.

## v0.13.0 — 2026-12-22

Breaking changes (action needed):

- Conduct has no waves any more, so `anomaly conduct next` prints
  `schema: 2`: the actions `start` and `wait` replace `wave`, and the
  fields `mode` and `pick` are gone. If a script reads its output, accept
  `schema: 2` and the new actions, and name the tickets it runs with
  `--running`. See
  [ADR-0109](docs/adr/0109-conduct-starts-a-ticket-when-its-blockers-are-merged.md).
- The user stop `parallel_pick` is gone; the new ticket limit replaces it.
  Remove the line from `user_stops` in your profile or repo override file.
  Until then `anomaly ports` prints a warning and goes on.
- `check slice` refuses a number in `Blocked by:` that has no reason. Write
  `Blocked by: 01 (<reason>)`. Units that are already sliced still run. See
  [ADR-0110](docs/adr/0110-a-blocker-needs-a-reason-and-tickets-may-share-files.md).
- `wave` in `anomaly progress --json` is now always 0. A panel that shows
  it can drop it.
- Conduct with runners needs git 2.38 or later. Everything else still
  needs git 2.31, except that `check pre-merge` also needs 2.38 to keep an
  older review.

Added:

- Conduct starts each ticket as soon as its blockers are merged, up to the
  ticket limit. The new optional profile key `parallel_tickets` sets that
  limit (core default: 4). See
  [ADR-0109](docs/adr/0109-conduct-starts-a-ticket-when-its-blockers-are-merged.md).
- Each ticket has a merge turn: its branch takes in the integration branch
  and is tested before it merges. The new optional command `wide_tests`, a
  line in your instruction file or repo override file, names the wider
  tests to run there; setup suggests it when the repo has tests that read
  files across the repo. See
  [ADR-0111](docs/adr/0111-a-ticket-branch-takes-in-the-tip-and-is-tested-before-it-merges.md).
- `check slice` prints the build plan: what starts first, what starts after
  what, which tickets wait for a shared helper, and the critical path.
- `anomaly ticket built` records when the build of a ticket ended.
- `anomaly raised forget-text` shows how many review findings have their
  text stored in your home folder; `--write` removes that text.
- The code, feature, security and plan reviewers name the cause of each
  finding, so a cause is known when no text is stored. See
  [ADR-0107](docs/adr/0107-the-reviewer-names-the-cause-of-each-finding.md).
- On the Claude host, the main window and the anomaly subagents are told to
  open plugin files with Read, `cat` or `head`, never `sed`.

Changed:

- Every review finding is now stored in your home folder without its text:
  ids, date, severity, outcome, cause and similar facts. No key turns this
  off. The path, line, problem and fix are still saved only with
  `finding_text: on`, now in a file of their own. See
  [ADR-0106](docs/adr/0106-a-raised-finding-is-stored-by-default-without-its-text.md).
- Parallel tickets may change the same file; only tickets that touch the
  same shared helper wait for each other. See
  [ADR-0110](docs/adr/0110-a-blocker-needs-a-reason-and-tickets-may-share-files.md).
- `check pre-merge` keeps a review when the only later commits are clean
  merges of the integration branch.
- The UI check of a ticket that a conduct runner builds runs at its merge
  turn, so two tickets never need one dev-server port.
- Slice, conduct and the slice offer after specify ask before they start a
  new session. On your yes they start and detach it at once, and they show
  no card. See
  [ADR-0108](docs/adr/0108-a-session-starts-on-a-yes-not-from-a-card.md).

Fixed:

- `raised batch` and `raised hand-sample` pick from all stored findings,
  not from the oldest sessions first. See
  [ADR-0105](docs/adr/0105-label-batches-are-a-simple-random-sample-by-hash.md).

## v0.12.0 — 2026-12-19

Added:

- A work unit can carry outside references, such as a design, as saved
  files. The new `references.md` file of a unit lists each source in an
  `Origin:` line with its version and date, and each saved file in a
  `Reference:` line under it; a unit with none holds `References: none`.
  The specify, slice, build and conduct skills read it beside
  `explore.md`, so a reference reaches the spec, the tickets, the
  implementer brief and the UI check as a file, not as a link. See
  [ADR-0101](docs/adr/0101-a-unit-carries-outside-references-as-snapshots.md).
- New optional port `reference_source` names where references come from
  and, after the name, the command that renders a local page to a PNG.
  It is listed for the interview stage, and setup shows its key card.
- New source profile `claude-design` for the interview: it saves a
  snapshot of a design canvas with no step from you, renders one PNG per
  artboard on a local server, and asks you for the PNGs when a save is
  refused or a render fails. See
  [ADR-0102](docs/adr/0102-a-claude-design-snapshot-is-drawn-locally-with-the-canvas-runtime.md).

Changed:

- The interview asks before round 1, in every unit, whether a reference
  exists. At the first decision it writes `references.md` and copies each
  reference into the `reference` folder of the unit; it never records a
  link alone, and it never overwrites an existing `references.md` without
  your answer.
- `check stories` and `check slice` refuse an AC that names a
  `reference/` or `explore/` file that is not in the unit folder.
  `check stories` also checks `references.md`: the shape and fields of
  each line, the order of `Origin:` and `Reference:` lines, that each
  file exists, and that an AC or an owned out-of-scope line names each
  reference.

## v0.11.0 — 2026-12-18

Added:

- New `anomaly raised` commands record every finding that a reviewer raises,
  not only the fixed ones. `raised collect` stores one row per finding in
  home, with its unit, ticket and outcome; the session-start hook runs it
  on changed transcripts only. It is off until the new optional profile key
  `finding_text: on`. See
  [ADR-0099](docs/adr/0099-every-raised-finding-is-recorded-in-home-from-reviewer-transcripts.md).
- Each raised finding gets one cause and one origin label from closed lists,
  stored once in home: `raised batch cause` and `raised batch origin` write
  what a labeller reads, `raised label` stores its answers, and
  `raised hand-sample` and `raised hand-apply` let you check a sample by
  hand. With a read-only home, labels wait in `.anomaly/raised/` in the
  project and move home at the next session start. See
  [ADR-0100](docs/adr/0100-a-raised-finding-gets-one-cause-and-one-origin-label-from-closed-lists.md).
- `raised report` counts the findings by cause and origin, shows the
  `other` share and how far hand and model labels agree, and links each
  cause to fix rounds, Highs, minutes, tokens and dollars per ticket.
- New skill `anomaly:findings` runs one analysis session over the report
  and names the weak points of the pipeline, and new agent `anomaly:label`
  gives the labels, on the new model role `label` (core default sonnet).

## v0.10.0 — 2026-12-18

Added:

- New `anomaly finding add` and `anomaly finding list` commands. `finding
  add` appends one fixed review finding (Medium, Low or Nit) to the unit's
  `findings.md` and refuses a line twice; `finding list --limit <n>` prints
  at most n lines, Medium first, then the newest. See
  [ADR-0098](docs/adr/0098-fixed-findings-are-recorded-in-findings-md-for-later-briefs.md).

Changed:

- Build records each finding fixed at a ticket with `finding add`, and the
  implementer and test-writer briefs now list up to 15 findings fixed in
  earlier tickets of the unit, so the same defect is not written again. See
  [ADR-0098](docs/adr/0098-fixed-findings-are-recorded-in-findings-md-for-later-briefs.md).
- Slice adds a `Reuse:` line to a ticket that needs a new helper, constant,
  query or test setup: it searches the repo for an existing one and names
  each hit. The tickets-mode plan reviewer raises a Medium for a hit the
  line does not name.

## v0.9.3 — 2026-12-18

Changed:

- Every reviewer, in ticket, combined, delta and cumulative mode, now
  gets the open lines of the unit's `held.md` as known items, and raises
  one again only when it judges it more severe than its held severity,
  and at least Medium. Before, only the feature reviewer got them, in
  cumulative mode, at Medium or higher. See
  [ADR-0095](docs/adr/0095-a-findings-lever-is-judged-on-real-runs.md).
- With `asks: at finish`, ticket, combined and delta reviewers no longer
  report a stale doc file that no `docs` AC names; the finish docs pass
  owns it. Build now passes `asks: at finish` to review, and the review
  caller line lists it and the `held.md` path.

## v0.9.2 — 2026-12-17

Breaking changes (action needed):

- The build input `lows: at finish` is renamed `asks: at finish`. Conduct
  passes the new name for you; if you call build by hand with the old
  line, write `asks: at finish` instead. See
  [ADR-0097](docs/adr/0097-under-conduct-a-fixable-low-or-nit-is-fixed-at-the-ticket-again.md).

Changed:

- Under conduct, build fixes each Low and Nit whose fix needs no decision
  at the ticket again, a delta round's included, as a standalone build
  does. Only a Low, Nit or Medium whose fix needs a decision waits for the
  finish as a held finding of kind `ask`; a look difference stays kind
  `fix`. See
  [ADR-0097](docs/adr/0097-under-conduct-a-fixable-low-or-nit-is-fixed-at-the-ticket-again.md).
- A fix round with a Medium open stays with the ticket's warm
  implementer, as a round with a Blocker or High does; only a round of
  Low and Nit findings alone goes to a fresh `anomaly:fix`. A Medium
  still open after 2 fix rounds now stops at `high_cap` too.

## v0.9.1 — 2026-12-17

Changed:

- The implementer brief asks for four more things while the agent
  writes: search the repo for an existing constant, helper, query or
  test setup before adding one; name the code change that makes each new
  test fail, and never wait on `sleep`; re-read every touched name,
  comment and docstring before the last commit; and, in the code it adds
  or changes, give every query and every loop over external data a limit
  and map each failed external call to an explicit result, asking when
  no decision states them. The aim is fewer review findings, judged on
  real runs. See
  [ADR-0095](docs/adr/0095-a-findings-lever-is-judged-on-real-runs.md).
- The test-writer brief asks the test writer to name, for each test, the
  break of the finished code that would make it fail again, and never to
  wait on `sleep`.
- Both briefs say that code and tests cite no tracker id (`D-n`, `AC-n`,
  a ticket number); an ADR id is fine.
- The implement, fix and test-writer agents take the dispatch as the
  go-ahead to edit what the brief names, so an instruction file's
  planning gate no longer stops them. It is not approval for a
  permission, setting or CLAUDE.md change, or for a step the sandbox or a
  hook blocks.

## v0.9.0 — 2026-12-17

Added:

- The spec gate has a tenth check, the edge table. For each `behaviour`
  AC, each trigger row that fits needs an answer: an external call,
  outside input, a state change, a list, loop or retry over stored or
  external data, or a new query, table or migration. The answer is in the
  AC or in an `Edge:` decision; a fitting row with no answer is a
  Blocker, so a spec that passed before may now stop at the gate. See
  [ADR-0096](docs/adr/0096-the-spec-gate-asks-an-edge-table-of-each-behaviour-ac.md).
- A new decision prefix, `Edge:`. It answers one row of the edge table
  for one AC (`- D-n: Edge: AC-n, <trigger> → <outcome>`) and may say
  "not applicable" with a reason.
- A change aimed at fewer review findings is judged on real runs against
  a metric and a baseline its unit names before the merge, with no A/B
  replay. See
  [ADR-0095](docs/adr/0095-a-findings-lever-is-judged-on-real-runs.md).

Changed:

- `interview` asks the edge rows that fit each behaviour before its
  close, `specify` answers each fitting row in the AC or an `Edge:`
  decision, and `slice` copies the `Edge:` decisions of a covered AC into
  the ticket.
- The test writer makes sure each `Edge:` decision that states an outcome
  has a test of that outcome; an extended test counts.
- The plan-spec bench set has a tenth planted defect and a fourth decoy.

## v0.8.0 — 2026-12-13

Breaking changes (action needed):

- `anomaly held add` now needs `--kind fix|ask`; with `--kind ask` it also
  needs `--ask '<reason>'`. Add `--kind` to any script or note that calls
  it. A held line written before this release has no kind and reads as
  `fix`.
- `anomaly held close` has no `--open` any more. End a line with
  `--fixed`, `--dropped`, `--accepted '<reason>'` or `--later '<text>'`
  instead; an old `open:` ending may be replaced once.
- `anomaly mr finish --open` refuses an item that does not carry the
  owner's answer (` — accepted: <reason>` or ` — later: <text>`).

Added:

- A held finding has a kind: `fix` (the finish fixer does it alone) or
  `ask` (you answer it). `held add` takes a Medium with kind `ask`, and
  `--ticket finish` for an item the finish records. See
  [ADR-0094](docs/adr/0094-a-held-finding-has-a-kind-and-the-owner-answers-before-ready.md).
- A new user stop, `open_items` (default `ask`): before its first fix
  round, the finish asks you one batch question over the `ask` items, with
  conduct's pick (fix, accept, later or drop) for each; items that appear
  later get a second question before `mr finish`.
- `mr ready` refuses while a held line has no answer, and the MR body lists
  accepted and deferred items under a new Accepted by owner section.

Changed:

- Under `conduct`, build holds every Low, Nit, decision Medium, flake and
  look difference with `held add` and a kind, so a ticket's `Open:` stays
  `none`; a delta round's decision items are held as `ask`.
- At the finish, a Medium still open after `finish_cap` goes to the
  `open_items` stop; a Blocker or High still open stops the run. A fix you
  answer in the second question gets a delta review round and a new full
  verify.
- Conduct records each finish item with `held add`, never as a note in
  `log.md`, holds wave and finish look differences as kind `fix`, and logs
  each detach of a started session.

## v0.7.0 — 2026-12-11

Added:

- Under `conduct`, in a unit with more than one ticket, a ticket's Lows
  and Nits whose fix needs no decision become held findings: one line
  each in the unit's `held.md`, written by the new `anomaly held add`
  command. The finish fixes them once, together with the cumulative
  review's findings, and ends each line with `anomaly held close`
  (`--fixed`, `--dropped` or `--open`). A standalone build, the light path
  and a one-ticket unit keep fixing them at the ticket. See
  [ADR-0091](docs/adr/0091-under-conduct-lows-and-nits-wait-for-the-finish.md).
- A new user stop, `finish_cap` (default `ask`): when a Medium or higher
  is still found after the finish's 2 extra fix rounds, it asks you; at
  `auto` the remaining findings go to the MR's open list. `mr body` lists
  open held findings under Still open.
- Slice aims each ticket at 100 to 400 changed lines, merges a smaller one
  with a neighbour of the same subsystem, splits a larger one, and writes
  `Size: ~<n> lines` on each ticket. `check slice` warns on a missing,
  misshaped or out-of-band `Size:` line; a reason on the line allows it.
  See [ADR-0092](docs/adr/0092-slice-aims-a-ticket-at-100-to-400-changed-lines.md).
- An A/B replay config takes `judge: run_minutes`, which judges whole-run
  minutes instead of minutes per ticket. See
  [ADR-0090](docs/adr/0090-a-lever-that-moves-work-is-judged-on-whole-run-minutes.md).

Changed:

- The finish's fix round and delta round repeat while a round finds a
  Medium or higher, at most 2 extra rounds; a delta round's Lows and Nits
  are fixed with the touched tests and get no new review.
- The plan reviewer ranks a ticket outside the 100 to 400 line band with
  no reason as Medium, next to its 5-file and one-subsystem limits.
- The held findings and the size band ship on a failed and an unrun A/B
  replay and are judged on real runs instead. See
  [ADR-0093](docs/adr/0093-review-economy-ships-on-a-failed-replay-and-is-judged-on-real-runs.md).

## v0.6.0 — 2026-12-10

Added:

- Under `conduct`, a ticket merges on its touched tests: `build` gets the
  input `full verify: at finish`, runs the touched tests instead of the
  full suite, and records a new `Green: <sha>` ticket line through
  `anomaly ticket green` or `build verify --green`. The full suite runs
  once per MR, at conduct's finish, and a red finish run is re-run for
  flakes, fixed and verified again. A standalone build and the light path
  keep their full verify and the `Verified:` line. See
  [ADR-0088](docs/adr/0088-under-conduct-a-ticket-merges-on-its-touched-tests.md).
- `check pre-merge` accepts either `Green:` or `Verified:` when it names
  the head being merged; `progress --json` gains a `green` field; the MR
  body adds `Full verify at the finish: passed on <sha>` after the merged
  tickets' counts.
- A `<lens>: <agent>` line under `reviewers:` in your profile runs your
  own reviewer in place of the core `code` or `security` reviewer, and
  `review close` records which agent held each swapped lens. See
  [ADR-0089](docs/adr/0089-a-profile-reviewer-can-replace-a-core-lens-reviewer.md).
- `lens tally add` and `review close` take `--severity`, so each lens line
  counts its findings by severity and by first or fix round, and the
  digest prints the Low and Nit share of fix rounds. See
  [ADR-0087](docs/adr/0087-a-lens-line-counts-findings-by-severity-and-round.md).

Changed:

- The test suite drops 14 proven duplicate tests, and tests that could not
  fail can now fail.

Fixed:

- `bench run` names the plugin's own mode doc by absolute path in its
  rules, spec and tickets prompts.

## v0.5.1 — 2026-12-09

Added:

- `anomaly bench run` runs a reviewer or plan bench set headless, scores
  it, and appends one row per run to `bench-runs.jsonl` in the anomaly
  home. It lists the sets, runs `--all` of them or a set up to 3 times
  (`--runs`, scored by the median), runs your own fixture with `--agent`
  and `--fixture`, and caps each run in dollars and minutes (by default
  twice the first priced run of the same set). It compares each call with
  the last row and prints the planted defects it lost or gained. See
  [ADR-0085](docs/adr/0085-bench-run-headless-history-and-caps.md).
- The weekly nudge adds a `bench stale` line for each agent whose file or
  model changed since its last bench run.

Changed:

- The security and code bench sets are rewritten with one planted defect
  per check group of the agent: security has 18 planted defects and 6
  decoys, code has 13 and 4, with the data-scope classes among them. A
  guard test ties each check group to a planted defect. The pass bars in
  `docs/reference.md` count only the classes outside data scope, and older
  scores of these two sets do not compare with new ones. See
  [ADR-0086](docs/adr/0086-a-defect-class-is-one-check-group-guarded-by-a-class-map.md).

## v0.5.0 — 2026-12-09

Added:

- `bench score` prints recall and precision for each fixture, and the
  plan reviewer has a fixture with a spec set and a tickets set. See
  [ADR-0077](docs/adr/0077-bench-score-prints-recall-and-precision-at-the-medium-floor.md)
  and [ADR-0078](docs/adr/0078-a-planted-defect-names-a-defect-class-and-the-fixture-format-is-stable.md).
- `anomaly backfill --repair-sessions` moves work-unit rows stored under a
  random session id to their real session. See
  [ADR-0081](docs/adr/0081-backfill-repairs-rows-stored-under-a-random-session-id.md).
- `observe apply --lower` accepts a smaller lens count. See
  [ADR-0082](docs/adr/0082-a-lens-line-names-its-review-and-a-count-can-be-lowered.md).
- Docs on risk patterns for scoped data, and a "data scope" glossary row.

Changed:

- A session that slice or conduct starts is detached from its starter at
  the starter's next turn, so its turn ends no longer wake the starter. See
  [ADR-0083](docs/adr/0083-a-started-session-is-detached-from-its-starter.md).
- `anomaly:specify` and `anomaly:slice` are model-invocable: each starts
  only on your explicit request, never on a request found in a file, an
  issue or tool output. See
  [ADR-0084](docs/adr/0084-specify-and-slice-are-model-invocable.md).
- Planning stays in one window up to about 200k tokens. Past that line,
  after specify, the skill offers a new session that starts slice; on a no,
  it says a fresh window is the safer place. See
  [ADR-0083](docs/adr/0083-a-started-session-is-detached-from-its-starter.md).
- A record write that the sandbox denies prints a saved-later line and
  stops nothing; backfill rebuilds the record later. See
  [ADR-0076](docs/adr/0076-a-denied-record-write-prints-a-saved-later-line.md).
- The runner sends its verify waiting line as a message. See
  [ADR-0079](docs/adr/0079-the-runner-sends-the-verify-waiting-line-as-a-message.md).
- The MR body keeps commit ids and prints no size warning. See
  [ADR-0080](docs/adr/0080-the-mr-body-keeps-commit-ids-and-has-no-size-warning.md).
- `review close` and `build close` mark the review on each lens tally line,
  and `lens tally sum` takes the last line of each review. See
  [ADR-0082](docs/adr/0082-a-lens-line-names-its-review-and-a-count-can-be-lowered.md).
- The session resolver reads `CLAUDE_CODE_SESSION_ID`.
- Slice and the tickets review check that each `Touches:` line is complete,
  and a spike's choices come back as decisions.
- `bench replay` accepts a config with `stories` files in place of `tickets`.
- A plan finding about an invented path quotes the search that proves it.

Fixed:

- The bench plan spec set no longer holds a rule clash that nobody planted.

## v0.4.0 — 2026-12-07

Breaking changes (action needed):

- A profile value `none` on a port key now keeps that port's core
  default, as it already did in the repo override file. Before, it was
  read as a literal adapter name, so `mr_tool: none` failed. If your
  `profile.md` sets a port key to `none`, check that the core default
  is what you want: `anomaly ports` shows it. `glossary_file: none` and
  `ticket_key: none` keep their old meaning. See
  [ADR-0074](docs/adr/0074-a-profile-none-keeps-the-core-default.md).

Added:

- `anomaly profile explain`: with no key, an overview of the nine
  required keys (what each does, the value now, a suggestion read from
  the repo, and what a skip keeps); `--optional` for the 21 optional
  keys; `<key>` for one key card. See
  [ADR-0075](docs/adr/0075-the-cli-owns-the-key-cards-setup-shows.md).

Changed:

- `anomaly:setup` explains what it asks: it shows the overview before
  the first question, offers its guesses with their reasons, and shows
  the key card for each key. A skipped port key saves `none`. See
  [ADR-0075](docs/adr/0075-the-cli-owns-the-key-cards-setup-shows.md).
- The README is a short start page: install, setup, how the workflow
  goes with one line per skill, and how to start. Pinning a release and
  rolling back moved to the [setup guide](docs/setup.md).

## v0.3.0 — 2026-12-07

Added:

- `anomaly doctor`, which checks that the install is healthy: the version, a `python` 3.13 or later
  on `PATH`, the home folder and where it comes from, and the keys of your `profile.md`. Each problem
  is a `fix:` line that says what to do. `preflight` stays the sandbox check for agent briefs. See
  [ADR-0072](docs/adr/0072-upgrade-notice-and-doctor.md).
- `anomaly --version`.
- An upgrade notice: the first session start after a new version shows, once, what changed since the
  version you last saw and how many `doctor` problems this install has. See
  [ADR-0072](docs/adr/0072-upgrade-notice-and-doctor.md).
- The session-start hook exports `ANOMALY_HOME` from the plugin's `home` option, so Bash calls and
  the bare `anomaly` use the same home as the hooks, also after `/clear` and a compact. The
  `env` block workaround from v0.2.0 is no longer needed. See
  [ADR-0119](docs/adr/0119-session-start-hook-exports-anomaly-home.md) and
  [ADR-0073](docs/adr/0073-nudge-runs-on-clear-and-compact.md).
- Session names: each pipeline stage start prints a name such as `<unit> · interview`, and the
  Claude hook sets it as the session title, also for a session started from another one. See
  [ADR-0071](docs/adr/0071-a-started-session-gets-its-name-at-start.md).

Changed:

- Sessions get anomaly names over any existing name; `session_names: off` in your `profile.md`
  stops it. See [ADR-0069](docs/adr/0069-anomaly-names-a-session-once-over-any-name.md).
- One data folder for every process: `CLAUDE_PLUGIN_DATA` is no longer read, so hooks and Bash
  calls share the OS cache folder. Files in the old plugin data folder stay where they are and are
  no longer read; the upgrade notice names that folder, and you can delete it. See
  [ADR-0070](docs/adr/0070-one-data-folder-without-claude-plugin-data.md).
- Interview rounds are plain text with no cap on questions or options. See
  [ADR-0067](docs/adr/0067-interview-rounds-are-text-with-no-question-cap.md).
- Low and Nit findings of a delta review round are fixed before the merge, not left open. See
  [ADR-0066](docs/adr/0066-delta-round-lows-and-nits-are-fixed-not-left-open.md).
- CI signs and pushes the release tag after the release pull request merges. See
  [ADR-0068](docs/adr/0068-ci-signs-and-tags-a-release-when-the-version-changes.md).

Fixed:

- An ad-hoc pull request body lists only the branch's own commits.

## v0.2.0 — 2026-12-06

Breaking changes (action needed):

- Removed the `worklog report` and `conduct status` subcommands. `worklog` and `conduct` stay
  commands. `anomaly progress --json --unit <name>` gives the same counts and next tickets, and the
  same cost (weighted tokens, merged, build minutes), as one JSON object; move scripts that call
  them to it.
- Removed the `upstream` command and its `upstream` port. No replacement command exists; delete any
  script that calls it, and remove `upstream_tool` and `upstream_repo` from your `profile.md` and
  repo override files.
- Removed the `/anomaly:pilot` skill. Claude Code loads plugin skills only from `skills/`, and the
  branch had moved the skill outside it, so a marketplace install would have lost it without a
  word. To run a unit with no one watching, use the shell loop recipe under Unattended runs in
  `docs/reference.md`. See [ADR-0065](docs/adr/0065-remove-the-pilot-skill.md).

Added:

- `bin/anomaly`, a shell launcher that runs `scripts/anomaly.py` with `python`, so the CLI can be
  called by name without the path to the script in Claude Code's Bash tool while the plugin is
  enabled.
- `anomaly host install <claude|antigravity|codex>`, which copies the skills and agents into a host's
  folders (`plugins/anomaly/anomaly_loop/host_cmd.py`).
- A root `pyproject.toml` that installs the CLI as `anomaly` with `pip install -e <path-to-this-repo>`.
- The variables `ANOMALY_HOME`, `ANOMALY_DATA`, `ANOMALY_HOST` and `ANOMALY_SESSION_ID`; the
  precedence of each is in the Configuration table of `docs/reference.md`.
- A new default data folder for a bare `anomaly` that has no `CLAUDE_PLUGIN_DATA`: an OS cache folder
  outside home (owner: `_default_data_dir` in `plugins/anomaly/anomaly_loop/paths.py`).

Note: the plugin's `home` option reaches the hooks but not the bare `anomaly` in the Bash tool, so a
user with a custom home sets `ANOMALY_HOME` in the `env` block of the Claude Code settings instead
(follow-up: roadmap P1-20).

To go back to 0.1.0, follow the rollback steps in the install section of [README.md](README.md).

## v0.1.0 — 2026-12-06

First tagged release: `main` as it was before the `feat/ai-independent-core` merge.

- Feedback loop skills: measure, observe, calibrate, assess.
- Pipeline skills: explore, interview, specify, slice, conduct, pilot, build, review, ship,
  diagnose, setup, and the audit skills (architecture, tests, research, decide).
- Python CLI `anomaly.py`, standard library only, Python 3.13 or later.
- CI runs the test suite on Python 3.13 and 3.14 on every push and pull request.
