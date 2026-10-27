# anomaly reference

A personal Claude Code plugin with two halves. A **feedback loop** measures, observes and
calibrates how you work with Claude Code: the agent's environment, the workflow, cost and speed,
and the loop itself. A **pipeline** takes a piece of work from an idea to a reviewed, ready merge
request. The vocabulary is in [CONTEXT.md](../CONTEXT.md).

The loop keeps one backlog of **anomalies** (things that went wrong, and wins worth keeping) and
runs over it:

1. **measure** turns your session transcripts into numbers, at no model cost.
2. **observe** looks back over a session and records anomalies.
3. **calibrate** is the weekly review: it ranks the backlog, helps you fix a batch of
   problems, and records the batch as one experiment that is checked against the numbers later.

Two more pieces sit around the loop. **assess** judges something new (a link, a text, an
opinion) against the recorded evidence and keeps the verdict as an idea. A once-a-week
**nudge** tells you in the first session of the week when the backlog needs you. The loop never
reads the product work itself, only the transcripts and its own records.

The pipeline runs one **work unit** (a feature, kept in `.anomaly/<work-unit>/`) through its
**stages**:

1. **interview** turns an idea into settled decisions by asking you in rounds. When the answer is
   found by trying, **explore** runs next: you and one implementer loop on a throwaway branch until
   you say "settled".
2. **specify** writes the stories and their acceptance criteria.
3. **slice** cuts them into tickets that each say what they cover and what blocks them.
4. **conduct** runs the tickets in waves through **build**, which takes one ticket through the steps
   its ACs need (a red acceptance test for behaviour) to a reviewed, verified merge into the work
   unit's integration branch.
5. **ship** opens the one merge request as a draft and takes it to ready.

**review** dispatches the reviewer agents at each gate, and **diagnose** finds a bug's root cause
and leaves a light-path ticket for `build`. Each stage writes a work-unit line, so the loop can
read what each piece of work cost, and each reviewer's accepted and rejected findings, so the loop
can judge the reviewers. Environment-specific tools and names come in through **ports** in a profile kept
outside the plugin.

**architecture** audits a repo in 7 areas against six principles, with an area score and a lock
for each, and ends in an `interview` line, `diagnose` lines or a report.

**research** compares options or vendors with evidence: a brief, topic agents, deciding sources
re-read by the main session, and a decision matrix where every claim carries a source and a label.

**decide** recommends one option for any choice: research, a draft, stress lenses against it, a
claim check and a "what changed" table.

**tests** audits a repo's tests on any stack, through a stack profile, and reports the tests that
can be cut, each with a cover that fails on a break, with no source changed.

This repo is a local marketplace (`anomaly-local`) that holds one plugin, `anomaly`.
Read this file from top to bottom: install, configure, then the data, then each part of the
loop in the order you meet it, then the pipeline, from tickets to the stage skills.

## Install

Requirements: Python 3.13, standard library only; git 2.31 or later (`ports` names a repository
with `git rev-parse --path-format=absolute`, added in 2.31).

Use the path of the repository root (the checkout) on your machine.

```
claude plugin marketplace add <path-to-this-repo>
claude plugin install anomaly@anomaly-local
```

Inside a running session, run `/reload-plugins` (or start a new session). The four skills,
`anomaly:measure`, `anomaly:observe`, `anomaly:calibrate` and `anomaly:assess`, should now be
listed, and the pipeline skills `anomaly:build`, `anomaly:conduct`, `anomaly:pilot`, `anomaly:review`,
`anomaly:ship`, `anomaly:diagnose`, `anomaly:architecture`, `anomaly:research`, `anomaly:decide` and
`anomaly:tests` beside them. `/anomaly:interview`, `/anomaly:explore`, `/anomaly:specify` and
`/anomaly:slice` are slash-only: they are not in that list, and you start them by typing them.

The marketplace points at a folder on disk. Skills are read from that folder when you run
`/reload-plugins`, so editing a skill needs no new version. If a change does not show up after a
reload (a hook, for example), reinstall the plugin from the marketplace. If you move or delete
this checkout, the marketplace breaks until you add it again from the new place.

To update:

```
claude plugin marketplace update anomaly-local
claude plugin update anomaly@anomaly-local
```

Then start a new session and confirm the installed commit: `claude plugin list` shows it as the
`Version` of `anomaly@anomaly-local`.

## Configuration

The plugin declares one `userConfig` value, `home`: the folder for all durable loop data.
Default: `~/.claude/anomaly`. The plugin expands a leading `~` itself, because it is not
known whether Claude Code expands it in a default value
([ADR-0001](adr/0001-durable-data-in-home.md)). Claude Code does not fill the
`${user_config.home}` placeholder in skill text, even when `home` is set (an accepted risk in
ADR-0001); the script then treats it as unset, uses the default and prints one line first:
`home: placeholder unfilled, using <path>`. So a skill command ignores a non-default `home`,
while hooks read it. Check the resolved path
after the first run: `measure` prints the metrics file it wrote.

| Where | What | Location |
|---|---|---|
| home | durable: anomalies, ideas, metrics, lens, session-kind and work-unit lines, profile (see Data layout) | `userConfig.home` |
| data folder | throwaway state: the scan state (`measure-state.json`), the prompt cache (`cache/prompts.jsonl`, redacted, pruned after 30 days), the nudge marker (`nudge-week`), the per-run lens counts (`lens-tally.jsonl`, written by `lens tally add`) with the batch built from them (`lens-batch-<session>.json`, written by `lens tally sum`), the stage start times (`worklog-starts.jsonl`, append-only, written by `worklog start` and `worklog add`), and the per-session files the skills write (`<skill>-<purpose>-<session>.<ext>`: `observe-batch-<session>.json`, `assess-source-<session>.txt`, `assess-body-<session>.txt`) | `${CLAUDE_PLUGIN_DATA}` |

The data folder must not be inside home: throwaway state is never written into `home` (the one
exception is `metrics.lock`, the lock of a `measure` run, because home is the one folder a hook
run and a skill run share; [ADR-0026](adr/0026-measure-runs-on-a-start-hook-under-a-lock.md)), and a
command stops with an error if the data folder is inside home. Keep `home` under version control if you want
history; the commands that write records commit only the files they wrote (see the parts of
the loop).

How the folders are found: `--home` falls back to the environment variable
`CLAUDE_PLUGIN_OPTION_HOME` (set for hooks only), then `~/.claude/anomaly`. `--data` falls
back to `CLAUDE_PLUGIN_DATA` (also set for hooks only, not for Bash commands); with neither,
the command stops with an error. `--projects` (the transcript root) falls back to
`ANOMALY_PROJECTS`, then `~/.claude/projects`. `--user-config` (your Claude Code folder, used by
the digest and calibrate) falls back to `ANOMALY_USER_CONFIG`, then `~/.claude`.

The loop's thresholds and time windows live in one file,
`plugins/anomaly/anomaly_loop/constants.py`. The scanner limits of `metrics.py` and the text
limits of `privacy.py` are kept in those two modules.

## Profile

Environment facts live in `<home>/profile.md`, outside the plugin, so the plugin stays
generic. A template is in [`plugins/anomaly/templates/profile.md`](../plugins/anomaly/templates/profile.md).
Without a profile the skills still run and say once which keys are missing. A profile that is
not UTF-8 text is read as empty, and that line says so. Copy the template to
`<home>/profile.md` and replace the placeholder values.

Format: a block between two `---` lines, one `key: value` per line; an indented line
continues the previous value; a line that starts with `#` is a comment. A key that is
absent, blank or still a `<placeholder>` counts as missing.

| Key | Meaning |
|---|---|
| `tracker` | where work items live |
| `glossary_file` | the repo-root file with the project vocabulary |
| `ticket_key` | regular expression for one ticket key; `measure` uses it for `ticket_keys` (default `[A-Z][A-Z0-9]+-\d+`) |
| `branch_pattern` | how branches are named |
| `commit_style` | how commit messages are written |
| `implementers` | the agent that writes code, per stack (one `stack: agent` per indented line, with a space after the colon) |
| `mr_tool` | the MR tool: `glab` or `gh` (the adapter of the `mr` port, see MR) |
| `verify_ui` | the skill or tool that checks a user interface |
| `issue_source` | where requirements come from, and whether they are read-only |
| `build_skills` | optional: skills that mark a session as build work, as a comma or line list. The plugin ships no default list: without this key no session counts as build. The digest and `calibrate` read it (see Session kind) |
| `plugin_repo` | optional: the plugin's folder inside its git checkout, for example `<checkout>/plugins/anomaly` (a leading `~` is expanded). Used only when the installed plugin is a git-ignored copy and so has no repository of its own; a real checkout of the plugin uses its own folder and repository. With neither, the checks that need the plugin repository are skipped and one notice line says so |
| `test_writers` | optional port: the agent that writes acceptance tests, per stack (one `stack: agent` per indented line, with a space after the colon) |
| `conventions` | optional port: an environment conventions source per stack, read after the repo's own docs (one `stack: source` per indented line, with a space after the colon) |
| `reviewers` | optional port: reviewers added beside `anomaly:code`, `anomaly:feature` and `anomaly:security`, as a comma or line list |
| `gather` | optional port: context skills added beside reading the repo's code and docs, as a comma or line list |
| `ci` | optional port: the CI tool the CI step watches and reads logs with; the only value today is `glab` (the GitLab CLI), see CI |
| `feedback` | optional port: the tool or command that shows the `explore` stage's result, such as an emulator, a probe script or curl (core default: the built-in browser preview) |
| `models` | optional: the model per dispatch role, one `role: model` (or `role: model effort`) per indented line; roles `explore`, `implement`, `implement_wide`, `digest`, `survey`, `review`, `review_code`, `review_feature`, `review_security`, `review_combined`, `deep_analysis` (also written `deep analysis` or `deep-analysis`), `browse`, `orchestrate`, `stress`; effort `low`, `medium`, `high`, `xhigh` or `max` |
| `user_stops` | optional: six user stops set to `auto` or `ask`, one `name: value` per indented line (see User stops) |
| `key_line` | optional port: the name of the ticket line that holds the key (core default `Key`) |
| `adr_folder` | optional port: the repo-relative folder ADR drafts are moved to, and where `check stories` looks up `ADR-NNNN` owners (core default `docs/adr/`) |
| `upstream_tool` | optional port: the tool `upstream` searches and writes the plugin's GitHub issues with; the only value today is `gh`, and any other value stops `upstream` with one `anomaly:` line (see Upstream reports) |
| `upstream_repo` | optional: the plugin's GitHub repository as `owner/name`, where `upstream` sends a report. Read only when the installed copy's marketplace record names no GitHub source; a value that is not `owner/name` stops `upstream` with one `anomaly:` line |
| `mr_lines` | optional: the MR size budget in changed lines, a positive whole number (core default: see MR size budget). Slice proposes a split above it, and conduct's `MR size` line adds "over budget" past it. Read from `profile.md` only; any other value stops `ports` with one `anomaly:` line (see Ports and the repo layer) |

After changing `ticket_key`, run `measure --full` so old rows are rescanned.

The required keys (`tracker` to `issue_source`) are `PROFILE_KEYS` and the optional ones
(`build_skills` to `mr_lines`) are `OPTIONAL_KEYS`, both in `plugins/anomaly/anomaly_loop/profile.py`.
The pipeline reads some of them as ports (see Ports and the repo layer). A repository's override
file may set those port keys, `models` and `user_stops` (see User stops) for that repository alone;
the missing keys are still counted from `profile.md` only.

## Ports and the repo layer

The pipeline reads environment values only through **ports**, never from its own text
([ADR-0007](adr/0007-one-plugin-ports-and-adapters.md)). Each port has one fixed mode and a
**core default** that works with an empty profile. An **adapter** is the value of a port key in
the profile or in the repository's override file ([ADR-0027](adr/0027-repo-override-file-sets-port-adapters.md)):
a set override value wins over the profile, which wins over the core default. A value that is
absent, blank or still a `<placeholder>` leaves the port on the next of these, and the command
never guesses one.

```
python plugins/anomaly/scripts/anomaly.py ports --home <dir> [--repo <dir>]
```

| Port | Mode | Profile key | Core default |
|---|---|---|---|
| `implementer` | replace, per stack | `implementers` | `anomaly:implement` agent with the build brief |
| `test_writer` | replace, per stack | `test_writers` | `anomaly:test-writer` agent with the test-writer brief, never the implementer |
| `conventions` | extend, per stack | `conventions` | the repo's own docs, only the sections the diff touches |
| `reviewers` | add | `reviewers` | `anomaly:code`, `anomaly:feature`, `anomaly:security` |
| `gather` | add | `gather` | read the repo's code and docs |
| `tracker`, `issue_source` | replace | `tracker`, `issue_source` | local `.anomaly` markdown, read-only |
| `ci` | replace | `ci` | no CI gate |
| `mr` | replace | `mr_tool` | print the MR body to paste |
| `commit`, `branch` | replace | `commit_style`, `branch_pattern` | `type(scope): summary`, `feat/<slug>` |
| `ui_check` | replace | `verify_ui` | built-in browser walkthrough of the ticket's UI ACs, dispatched as `anomaly:ui-check` on the `browse` model role and effort; its app facts come from the repo layer. With `explore.md`, it compares each `look` AC's screen with its reference file, and it writes the `look` report under the unit's `proof/` (`plugins/anomaly/skills/build/UI-CHECK.md`) |
| `feedback` | replace | `feedback` | built-in browser preview: how `explore` shows each turn's result ([ADR-0030](adr/0030-explore-settles-a-result-before-specify.md)) |
| `key_line` | replace | `key_line` | `Key`: the name of the ticket line that holds the key |
| `adr_folder` | replace | `adr_folder` | `docs/adr/`: the repo folder ADR drafts are moved to; `check stories` looks up `ADR-NNNN` owners there |
| `upstream` | replace | `upstream_tool` | write the GitHub issue text to a file and print the search link (see Upstream reports) |

Replace: the adapter takes the core default's place. Add: the adapter's names (separated by
commas or lines, optionally inside one pair of `[ ]`) are listed after the core default's.
Extend: the adapter's source is listed after the repo's own docs. A per-stack port reads one
`stack: value` line per stack, with a space after the colon (so an id such as `pack:agent` is not
read as a stack); a stack named twice keeps its last value. A line without a stack, or a value
written on the key line itself (`implementers: some-agent`), is the adapter of the port's line
without a stack, which stands for every stack not named. A replace port takes one such line: with
two or more, `ports` stops with one `anomaly:` line naming the key and its file, the profile or the
override file (other commands use the first line). An extend port lists every such line after the repo's own docs. The `models` and
`ui_check:` blocks follow the same `name: value` rule.

**Model roles.** `models` maps each role to a model, and optionally an effort: a role value is
`<model>` or `<model> <effort>`, the effort one of `low`, `medium`, `high`, `xhigh` or `max`
(`review: opus high`). Any other shape, such as `sonnet for contained tickets`, stops `ports` with
one `anomaly:` line naming the role and its file, the profile or the override file. Without the
key: `explore` sonnet, `implement` sonnet, `implement_wide` sonnet, `digest` sonnet, `survey`
sonnet, `review` opus, `deep_analysis` opus, `browse` sonnet, `orchestrate` (the build runner)
opus, `stress` (the stress agent) opus. A repository's override file may set
`models` too: a role it sets wins over the profile's role and prints `[override]`, the others keep
the profile's (see the override file below). `review_code`, `review_feature` and
`review_security` are optional per-lens roles: one left out takes the value of `review` and prints
the source of `review` too (`[profile]` when the profile sets only `review`). `review_combined`,
the role of `anomaly:code` in combined mode, left out takes the value and source of `review_code`
instead (`MODEL_FALLBACKS` in `plugins/anomaly/anomaly_loop/constants.py`). A model or effort
change is a measured experiment ([ADR-0018](adr/0018-model-changes-are-measured-experiments.md)); a
lever meant to make builds faster or cheaper first passes an A/B replay (see Replay bench,
[ADR-0040](adr/0040-a-lever-passes-an-ab-replay-before-it-lands.md)); a lever whose effect is under that replay's floor (`REPLAY_MINUTES_CUT_PCT` in `plugins/anomaly/anomaly_loop/bench.py`) merges instead on a direct measure declared before the merge, and after the merge calibrate declares its calendar guard, an ADR-0002 experiment, plus a manual check: one Blocker or High found later in code a small-diff ticket merged means revert ([ADR-0047](adr/0047-a-measured-lever-merges-on-a-direct-measure.md)); a cost lever, one meant to cut dollars, not minutes, runs no A/B and merges after calibrate declares an experiment on `model-weighted tokens per dispatch <agent>` for the agent it changes, and a new agent also gets a pass line against a baseline counted once before the merge ([ADR-0048](adr/0048-a-cost-lever-merges-on-a-declared-dispatch-metric.md)).
`ports` warns when `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` (the profile's models have no effect) or
`CLAUDE_CODE_EFFORT_LEVEL` (the profile's efforts have no effect) is set, and when
`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` is an integer below `MIN_SPAWN_DEPTH` (`plugins/anomaly/anomaly_loop/constants.py`): that turns off the build runner, which
dispatches subagents of its own, so conduct builds each ticket inline. A value that is not an
integer gives no warning.
A dispatch passes the first word as the Agent tool's `model` and any second word as its `effort`.
The ticket's `Model:` line picks `implement` or `implement_wide` for the implementer; no line means
`implement`, and the test writer always uses `implement`. `check slice` refuses any other value.

**MR size budget.** `mr_lines` sets the changed lines one MR may hold before slice proposes a split
and conduct's `MR size` line adds "over budget"; without it the budget is `MR_LINES_DEFAULT` in
`plugins/anomaly/anomaly_loop/constants.py`. Only `profile.md`
sets it: an `mr_lines` line in the override file prints as `repo unknown` and is not read. A value
that is not a positive whole number (`0`, `-5`, `abc`, `1.5`) stops `ports` with one
`anomaly: profile key mr_lines: ...` line that names the value. `ports` prints it as
`budget mr_lines = <n> [core default]`, or `[profile]` when the profile sets it.

**Repo layer.** The commands `verify` (the full verify), `e2e`, `install` and `codegen` run from
the repository root. `hook_path` is not a command: it is a folder relative to the repository
root (for example a folder of hook shims), which `build` passes as
`git -c core.hooksPath=<worktree>/<hook_path> commit`. A `hook_path` that is absolute, holds a
space or leaves the root with `..` stops `ports` with one `anomaly:` line naming where it came
from. `byte_caps` prints one `<path> <cap> <size>` line per file with a byte cap; slice runs it
for its byte plan. It comes only from the override file, else it is unresolved: no repository
file names it and nothing guesses it. The other commands come from three tiers; the first tier
that names one wins, and inside a tier the sources are read in the order listed:

1. **Explicit.** In `CLAUDE.md`, then `AGENTS.md`, a line `<label>: `<text>``, optionally a
   list item, the label optionally in bold. Labels: `verify`, `e2e`, `install`, `codegen`, and
   for the hook folder `hook path`, `hook_path`, `hook-path` or `hooks path`, in any case. No
   other text is read. Then a `package.json` script or a `Makefile` target named exactly
   `verify`, `e2e` or `codegen`, as `<manager> run <name>` or `make <name>`.
2. **The override file** `<home>/repos/<repo>.md`.
3. **Guessed**, printed with the source `guessed from <file>`: a `package.json` script or a
   `Makefile` target named `test` (verify), `test:e2e` (e2e) or `generate` (codegen);
   for a `package.json` the manager's frozen install, which keeps the lockfile as it is and runs
   no package scripts: `npm ci --ignore-scripts` for `package-lock.json`, else
   `<manager> install --frozen-lockfile --ignore-scripts` (the Yarn 1 flags for `yarn`); with
   no lockfile there is nothing to freeze, so it is `npm install --ignore-scripts`; the
   `Makefile` target `deps` (install; `install` targets usually install the program itself, so
   they are not read); for a `pubspec.yaml`, `flutter test` / `flutter pub get` when it declares
   `sdk: flutter`, else `dart test` / `dart pub get`, and the `build_runner` command as codegen
   when it names `build_runner`. The package manager follows the lockfile (`yarn.lock`,
   `pnpm-lock.yaml`, `bun.lock`, `bun.lockb`, `package-lock.json`), else `npm`. An install command the repository
   names itself, or the override file, wins over the guess.

A command no tier names is printed as unresolved. Repository files are read as UTF-8 (a byte
order mark and CRLF lines are fine); a repository file that is not UTF-8, or a `package.json`
that is not JSON, stops `ports` with one `anomaly:` line naming it. Reading the repo layer
writes nothing, in the repository or in home. Precedence: repo layer > profile adapters > core
defaults; the profile holds no commands, and a port key the override file sets wins over the profile.

`<repo>` is the last part of the `origin` remote URL without `.git`; without an `origin`, the
folder name of the main checkout (so all worktrees of a repository share one file); outside
git, the folder's own name. The override file, with every key optional:

```
---
verify: <full verify command>
e2e: <area e2e command>
install: <install command>
codegen: <codegen command>
hook_path: <hook folder, relative to the repository root>
byte_caps: <command that prints one `<path> <cap> <size>` line per capped file>
base: <base branch>
ui_check:
  port: <app port>
  width: <viewport width>
  theme_key: <theme storage key>
  console_error: <known console error to ignore>
  login_redirect: <path the app redirects to for login>
risk_patterns:
  - <extra risk pattern>
# any port key of the Profile table, models or user_stops, written as in profile.md, for example:
mr_tool: <glab or gh>
ci: <none, or the CI tool>
---
```

A port key (`implementers`, `test_writers`, `conventions`, `reviewers`, `gather`, `tracker`,
`issue_source`, `ci`, `mr_tool`, `commit_style`, `branch_pattern`, `verify_ui`, `feedback`, `key_line`,
`adr_folder`, `upstream_tool`) set here wins over `profile.md` for this repository and prints the
source `override` (replace port) or `core default + override` (add or extend port, which then
lists the core default and only this value). The value `none`, in any case and in this file only,
puts the port on its core default with the source `override` (`ci: none` turns off a profile's CI
gate); no adapter can be named `none`. The map keys `implementers`, `test_writers`, `conventions`,
`models` and `user_stops` merge per entry: a stack, role or user stop named here replaces the profile's entry and prints
`[override]` (`implementers:` `go: agent-x` keeps the profile's other stacks), the entries left out
keep the profile's, a blank entry (`go:`) is not set, and lines without a stack replace the
profile's. An entry set to `none` removes the profile's entry: a stack then has no line of its
own and uses the line without a stack; a model role or user stop prints its core default with the
source `override`, and `review_code`, `review_feature` or `review_security` takes the value and source of
`review` (`review_combined`: of `review_code`). A line `none` without a stack drops the profile's lines without a stack and the other
lines without a stack in the same override block (`conventions:` `none` `docs/x.md` keeps neither
line): the port's line without a stack prints its core default with the source `override`, and
the named stacks still merge. The key itself set to `none` drops the whole map: every stack,
role or user stop takes its core default with the source `override`. The profile keys other than
the port keys, `models` and `user_stops` are read from `profile.md` only. A command reads the file of the repository of the
folder it works in: `ports`, `mr`, `ci` and `docs scan` that of `--repo`, `check stories` and
`check slice` that of the work-unit folder, `ticket show` that of the ticket's folder. A command
with no such folder (`lens tally add`, `upstream`) reads the file of the current folder's
repository. A folder outside git reads the file of its own name, as above.

`base` is the branch `build` cuts the integration branch from. Without it, the base is the
branch `refs/remotes/origin/HEAD` points at (a clone sets it, `git remote set-head origin`
changes it; a fetch does not), else `main`. A blank or placeholder value counts as not set.

`risk_patterns` is a list of fnmatch globs matched against the changed paths (repository-relative,
forward slashes); a trailing `/` matches everything under that folder. The `risk` command adds
them to its core patterns.

**Output.** One line per entry, `<section> <name> = <value> [<source>]`; an unresolved command
has an empty value. Sections in order: `port` (a per-stack adapter as `port <name>.<stack>`),
`repo` (`name`, `override`, `base`, then `repo unknown = <key> [override]` for each key of the
override file that is not a command key, `base`, `ui_check`, `risk_patterns`, a port key,
`models` or `user_stops`, in file order: a typo such as `mr_tol`, or a home-wide key such as `ticket_key`, shows
here, its value is never read, and `ports` still exits 0), `command`, then `app` and `risk` (only
what the override file sets), then `model`, then `user_stop`, then `budget`. Sources: `core default`, `profile`,
`core default + profile`, `override`, `core default + override`; the file a command came from,
`override`, `guessed from <file>` or `unresolved`; for the name `origin`, `checkout` or `folder`;
for the override file `found` or `absent`; for the base `override`, `git` or `core default`. With
an empty profile, in a repository with no commands:

```
port implementer = anomaly:implement agent with the build brief [core default]
port test_writer = anomaly:test-writer agent with the test-writer brief, never the implementer [core default]
port conventions = the repo's own docs, only the sections the diff touches [core default]
port reviewers = anomaly:code, anomaly:feature, anomaly:security [core default]
port gather = read the repo's code and docs [core default]
port tracker = local .anomaly markdown, read-only [core default]
port issue_source = local .anomaly markdown, read-only [core default]
port ci = no CI gate [core default]
port mr = print the MR body to paste [core default]
port commit = type(scope): summary [core default]
port branch = feat/<slug> [core default]
port ui_check = built-in browser walkthrough of the ticket's UI ACs [core default]
port feedback = built-in browser preview [core default]
port key_line = Key [core default]
port adr_folder = docs/adr/ [core default]
port upstream = write the GitHub issue text to a file and print the search link [core default]
repo name = demo [checkout]
repo override = <home>/repos/demo.md [absent]
repo base = main [core default]
command verify = [unresolved]
command e2e = [unresolved]
command install = [unresolved]
command codegen = [unresolved]
command hook_path = [unresolved]
command byte_caps = [unresolved]
model explore = sonnet [core default]
model implement = sonnet [core default]
model implement_wide = sonnet [core default]
model digest = sonnet [core default]
model survey = sonnet [core default]
model review = opus [core default]
model review_code = opus [core default]
model review_feature = opus [core default]
model review_security = opus [core default]
model review_combined = opus [core default]
model deep_analysis = opus [core default]
model browse = sonnet [core default]
model orchestrate = opus [core default]
model stress = opus [core default]
user_stop parallel_pick = auto [core default]
user_stop context_stop = auto [core default]
user_stop last_ticket = auto [core default]
user_stop observe_offer = auto [core default]
user_stop amend_facts = auto [core default]
user_stop high_cap = ask [core default]
budget mr_lines = 1500 [core default]
```

## User stops

A **user stop** is a place where a skill stops for the user. The `user_stops:` key, in
`profile.md` or a repository's override file, sets six of them to `auto` or `ask`
([ADR-0035](adr/0035-user-stops-decided-by-conduct-next.md)), one `name: value` per indented line,
with a space after the colon:

```
user_stops:
  parallel_pick: ask
  high_cap: auto
```

| Name | Core default | The stop |
|---|---|---|
| `parallel_pick` | `auto` | conduct's pick between parallel and sequential, from the PARALLEL.md checklist |
| `context_stop` | `auto` | conduct's stop at the context limit of `conduct next` (see Next step): at `auto` it shows the fresh-session card with no question; at `ask` it asks whether to go on here or start a fresh session |
| `last_ticket` | `auto` | build's close question "last ticket of the session?"; at `auto` build answers it from `frontier` (see The build skill) |
| `observe_offer` | `auto` | ship's observe offer: at `auto`, `conduct`'s finish (or `build`, called directly by you, after a last-ticket close) runs observe's auto mode, and ship called by `conduct` offers nothing; at `ask` ship offers `/anomaly:observe` |
| `amend_facts` | `auto` | the yes for an Amended line that only fixes facts |
| `high_cap` | `ask` | build's stop after 2 fix rounds that still leave a Blocker or High open: one more round, or a simpler design |

A name left out keeps its core default. An override value wins over the profile's for that name
only, and `none` there puts the name back on its core default (see the override file). Any other
name, a value other than `auto` or `ask`, or a line without a name (`high_cap:ask`, or a value on
the key line), stops `ports` with one `anomaly:` line that names it, its file, the six names and
the two values. `ports` prints each name as
`user_stop <name> = <value> [<source>]`. Every other stop of the pipeline is a decision and stays
with the user; interview, specify, slice and explore keep every stop.

**Breaking change.** Before this key, conduct asked at each of these stops. Now, with no
`user_stops:` key, conduct no longer asks the parallel pick, the go-on-or-fresh-session question or
"last ticket of the session?", writes Amended lines that only fix facts without a yes, and observe
records without its table. Amended lines labelled `decision` no longer stop at each review's end:
conduct asks for them at its next real stop. To get a question back, set its name to `ask`, for example
`context_stop: ask` under `user_stops:` in `profile.md`.

## Data layout

Everything under `home`:

| Path | What |
|---|---|
| `anomalies/<signature>.md` | one anomaly per file (format below) |
| `ideas/<slug>.md` | one assessed idea per file (format below) |
| `INDEX.md` | the ranked backlog, generated by `index`; do not edit by hand |
| `metrics.jsonl` | one row per main session: counts, normalized shapes and identifiers only |
| `metrics.lock` | the lock a `measure` run holds while it reads and writes `metrics.jsonl`; the run that made it removes it, and a killed run's lock is taken over after 10 min as stale (see measure) |
| `lenses.jsonl` | one line per lens per session (a reviewer, or `model_pick` or `model_pick_wide` from `build`): `{session_id, date, lens, accepted, rejected}`, plus `revised` and `serious`, each when the review passed it; a later apply of the session with larger totals replaces its line in place ([ADR-0021](adr/0021-lens-apply-replaces-the-session-line.md)) |
| `session-kinds.jsonl` | manual session kinds: `{session_id, kind, set_on}`; the last line for a session counts |
| `work-units.jsonl` | one line per pipeline stage run: `{feature, stage, session, date, ended}`, plus `started`, `doc_bytes`, `ticket` and `mode` when they apply; written by `worklog add` |
| `usage.jsonl` | one line per `calibrate usage --pct`: `{date, usd_7d, usage_pct}` (see Usage under calibrate) |
| `profile.md` | the profile (see above) |
| `repos/<repo>.md` | optional: the personal override file of one repository: commands, base branch, app facts, risk patterns and port adapters (see Ports and the repo layer); never committed to that repository |
| `addenda/<skill>.md`, `addenda/agents/<agent>.md` | optional: your extra rules for one skill or agent of this plugin, at most 5 lines, written by `calibrate fix --addendum` (format below) |
| `upstream/<signature>.defect.md`, `upstream/<signature>.tuning.md` | the issue text of an upstream report, written by `upstream defect` or `upstream tuning` (see Upstream reports) |
| `REPLAY_RECORD_FILE`, `REPLAY_ARM_RECORD_FILE`, `REPLAY_REVIEW_FILE` (`anomaly_loop/bench.py`) | a bench home only: the run records of `bench replay` and a review answer it refused (see Replay bench) |

### Anomaly file

A frontmatter block, then the text:

```
---
signature: slow-check
kind: problem
category: automated-checks
target: scripts/check.sh
scope: global
impact: 2
occurrences: 3
effort:
status: open
first_seen: 2026-09-01
last_seen: 2026-10-02
fixed_by:
experiment:
  expect: the check finishes in under a minute
  metric: active minutes
  guard: rework sightings
  kind: build
  check_by: 2026-10-25
  result:
---
One paragraph: what went wrong, or what went well.

## Proposed fix
Run the fast suite first.

## Sightings
- 2026-10-02 · <repo> · <session> · what happened, newest first
```

- `signature` is also the file name: lowercase words (letters or digits) joined by hyphens.
- `kind` is `problem` or `win`; a problem has a `## Proposed fix` section.
- `target` is the skill, agent, hook, rule or file the anomaly is about; it may stay blank.
- `impact` is 1 to 3; `occurrences` is the number of sightings.
- `effort` stays blank until `calibrate` sets `S`, `M` or `L`.
- `status` is one of `STATUSES` in `anomaly_loop/constants.py`: `open` and `reopened` are active;
  of the closed ones, a later sighting reopens `fixed` and `stale` but not `wontfix` (see observe).
- `fixed_by` stays blank until the fix lands; `calibrate fix` then writes it as
  `YYYY-MM-DD · <ref>`: the day the change landed, then its commit id or file. The date is
  what an experiment is measured around. An older value without a leading date (just a commit
  id or a note) stays valid, but such a fix has no date to measure from.
- `experiment` is optional. `metric` and `guard` are names from the metric registry (see
  calibrate). `kind` is optional: the session kind (one of `SESSION_KINDS` in
  `anomaly_loop/constants.py`; see Session kind) the change is measured on. `skill` is the new skill of a switch-over (see
  calibrate). `batch` is the id that the anomalies of one batch experiment share, each holding
  the same block (see calibrate). `declared_on` is the day `calibrate declare` wrote the
  experiment. `commit` is the plugin checkout's HEAD sha when `calibrate declare` wrote it; with
  no plugin checkout there is none. `result` is blank until checked, then `keep`, `revert`,
  `inconclusive` or `unproven` (kept, but not proven: see Verdict), and `reason` is the verdict's
  one-line reason. `kind`, `skill`, `batch`, `declared_on`, `commit` and `reason` are optional and
  written only when set, so older files keep their shape.
- When a new experiment replaces a finished one, the old one becomes one line under
  `## Earlier experiments` (result, the whole `fixed_by`, metric, guard, expectation, skill, reason),
  newest first, so a reverted attempt stays on record.
- `## Addenda log` is written only by the CLI, one `- ` line per event, oldest first:
  `dropped <date> · <reason>` from `calibrate drop`, `upstream <date> · <number>` once a
  report went upstream, and `budget <date> · <text>` from `calibrate fix --budget` (see calibrate).

Categories: `navigation`, `automated-checks`, `coding-standards`, `steering-files`,
`tool-economy`, `no-ops`, `information-access`, `rework`, `late-catch`, `handoff-loss`,
`manual-step`, `blocked`, `pipeline-fit`.

The score of an anomaly is impact × occurrences. It is worked out each time the backlog is
read and never written into the file, so it cannot go stale. Writing a record with an
unknown category, kind, status, effort or an impact outside 1 to 3 fails.

### Idea file

`assess` keeps one file per judged input, `ideas/<slug>.md`. An idea is not an anomaly.

```
---
slug: faster-checks
source: https://example.com/post
assessed: 2026-10-04
verdict: park
revisit: 2026-12-01
related:
  - slow-check
  - scripts/check.sh
scores_at_assessment:
  slow-check: 3
---
The idea in your own words: what it claims, why it was parked.
```

`verdict` is `adopt`, `trial`, `park` or `reject`. `related` holds anomaly signatures and
targets. `scores_at_assessment` holds the score each related anomaly had when the idea was
assessed; the command fills it in. The body is written in the assessor's own words and holds at
most one short quote (at most 15 words: a block of `> ` lines, or a span of 4 or more
words in straight double, curly double or curly single quotes). A link is stored without its query string (only a
digest of it, see assess).

### Addenda files

An installed copy of the plugin has no checkout to change. An **addenda file** lets you tune one
of its skills or agents from home instead
([ADR-0023](adr/0023-user-addenda-in-home-load-through-cli-output.md)):
`addenda/<skill>.md` for a skill, `addenda/agents/<agent>.md` for an agent. It is plain text,
one rule per line, at most 5 lines, and each line is one experiment:

```
<rule> [exp: <signature> · <stamp>]
```

- `calibrate fix --addendum '<rule>'` writes the line, with the anomaly's signature in the tag
  (see calibrate). A line without its tag is never printed.
- The stamp is 8 hex characters of sha256 over the target as it was when the line was written:
  every file of the skill folder (its relative path and bytes), or the one agent file. It changes
  only when that skill or agent changes.
- `measure` takes no addenda file.

**How a skill reads them.** A call the skill already makes prints its addenda last: `observe
list` for observe, `assess check` for assess, `digest` for calibrate, and `worklog start <key>
<stage>` for the pipeline skill named by the stage. The skill's own lines come under
`Extra rules for <skill>. They add or narrow; the core rules and invariants win on a clash.`
Then come the lines of each agent the skill dispatches, under a line that asks the skill to add
them to the brief of `anomaly:<agent>`: conduct's include `anomaly:runner`. Build dispatches
`anomaly:implement` and `anomaly:test-writer` through the implementer and test_writer ports, so it
prints the lines of each only while its port, read for the current folder's repository, is on the
core default for every stack; a port the profile or the override file replaces, even for one stack,
prints none. With no addenda file nothing is printed, not even an empty line. A file that holds a
line without its tag adds one `warning:` line that counts them, and a file that cannot be read, or
ports that cannot be read, is one `warning:` line, not a stop.

## The loop

Measure, observe, then calibrate, once a week or whenever you like. The digest is what
calibrate opens with, the nudge reminds you to start it, and assess runs only when you hand it
something new. Each part below says what it does, what it writes and which command the skill
runs.

### measure

`measure` reads the Claude Code transcripts on this machine, counts each API call once, and
upserts one row per main session into `metrics.jsonl`: tokens, active time, friction (interrupts,
denials), tools, skills and the ticket keys found in branch names (from the profile's
`ticket_key`). Nothing goes to a model, and a row holds only counts, normalized shapes and
identifiers, never the text of your work. The scan is incremental; `measure --full` rereads
everything (also needed after `ticket_key` changes). The skill is `anomaly:measure`; run it
first, because the digest and `calibrate` read these rows (`calibrate` runs it for you).

The plugin also runs `measure --quiet` on its own: an async start hook in
`plugins/anomaly/hooks/hooks.json` runs it at the start of a new session, and `conduct` runs it
once in its Report step (step 13), just before `conduct status`. `--quiet` prints nothing on
success or on a skip, and hides the `home:` notice; an error still prints its `anomaly:` line on
stderr with exit 2. The Claude Code hooks docs do not say who sees an async hook's stderr; a later
plain run shows an error that persists. Every run holds the lock
`<home>/metrics.lock` while it reads and writes the rows. A run that finds the lock held waits up
to 30 s, then prints `measure: skipped, another run holds <home>/metrics.lock` (nothing with
`--quiet`) and exits 0. A lock older than 10 min is stale and is taken over
([ADR-0026](adr/0026-measure-runs-on-a-start-hook-under-a-lock.md)).

The `subagents` object of a row counts the spawns (`count`, `by_type`, `by_model`,
`stopped_by_user`) and, in `seconds_by_type` and `seconds_by_model`, adds up how long they ran:
a spawn's seconds are the latest minus the earliest timestamp of its `agent-*.jsonl` file, rounded
to a whole second, summed per `agentType` and per `model` (`unknown` when the `.meta.json` has
none). A spawn file with fewer than two timestamps adds 0. Rows scanned before these two keys
existed lack them; `measure --full` adds them, but only for transcripts still on disk.
`active_seconds_by_type` and `active_seconds_by_model` sum the same spawns per `agentType` and per
`model`, but leave out every gap longer than `ACTIVE_GAP_SECONDS` between two timestamps, as
`active_min` does; each spawn's value is rounded to a whole second. Idle time between warm resumes
stays in the span keys only. Rows scanned before these fields existed lack them; `measure --full`
fills them, but only for transcripts still on disk.

`late_resumes_by_agent` counts, per agent (the `attributionAgent` of the spawn's entries), the
late resumes: an incoming message (a `user` entry that is not a tool result, meta or compact-summary entry) that arrives more than
300 seconds (`LATE_RESUME_SECONDS`) after the spawn's previous entry, when a 5-minute prompt cache
has expired. A spawn's first entry, the task prompt, has no previous entry and never counts. A spawn
file with no parseable timestamp adds no late resume and is counted in `unknown_spawns_by_agent`.
An agent with a count of 0 is left out of its table, and a key is left out when no agent has a
count. Rows scanned before these keys existed lack them; `measure --full` adds them, but only for transcripts still on disk.

After `weighted tokens:`, the summary prints one `subagent seconds:` line: the `seconds_by_type`
of all rows added up per agent type, largest first (for example
`subagent seconds: Plan 90, Explore 60, general-purpose 10`). Types with equal totals are ordered
by name. The total covers only rows that carry the key, so run `measure --full` once after the
upgrade to fill the older rows. When no row carries a seconds value, the line is left out.

The next line is `subagent seconds by model:`, the same sum over the `seconds_by_model` of the
rows that carry it, largest first and then by name (for example
`subagent seconds by model: haiku 90, sonnet 60, opus 10`). Rows without that key are skipped, so
old rows still read, and the line is left out when no row carries it.

Whether a session used a skill is answered from `skills_invoked` and `slash_commands`
together (`metrics.skills_used`). That set is for membership checks only: it holds both the
bare and the plugin-qualified name and includes built-in commands. To rank skills, use each
row's `tokens_by_skill`.

A row also holds `model_weighted_by_agent`: per agent (the key of `tokens_by_agent`), the weighted
tokens of each API call times the factor of the call's model, found by the family word in the
model id: haiku 0.05, or 0.25 when the call's prompt (input plus cache writes plus cache reads) is
over 100,000 tokens; sonnet 1; opus 2; fable 5. They are the API list prices relative to sonnet,
kept as one dated constant with its pricing URL (`MODEL_FACTORS` in `constants.py`). A call on a
model with no factor adds 0 and is counted in `unknown_model_by_agent` (per agent, `{}` when none),
never guessed. `skipped_entries` counts assistant entries without `message.model` (or with one that
is not a string) or `message.usage` (a `<synthetic>` entry is not counted) and `skipped_spawns` the spawn files without
a `.meta.json`. Rows scanned before these fields existed lack them; `measure --full` fills them,
but only for transcripts still on disk.

A row also holds `cost_usd`: the list-price dollars of every API call of the session (main file
and subagents), from the dated `PRICES` table in `constants.py` (USD per million tokens). `total`
is the sum; `by_agent` splits it per agent (the key of `tokens_by_agent`; a call with no agent,
the main session's, is under `main`, so `by_agent` sums to `total`; `tokens_by_agent` has no `main`),
`by_model` per model id as written, and `by_part` per price part: `input`, `cache_write_5m`,
`cache_write_1h`, `cache_read`, `output`. The two cache writes are priced apart from
`usage.cache_creation.ephemeral_5m_input_tokens` and `ephemeral_1h_input_tokens`; a call with no
`cache_creation` split prices all its writes at the 5-minute rate and, when it has writes, is counted in
`unsplit_write_calls`. A call finds its price row by family and version in its model id
(`claude-opus-5-5` is Opus 5.5); a Haiku call whose prompt is over `LONG_PROMPT_TOKENS` takes the
higher Haiku row (`LONG_PROMPT_PRICES`). A call whose model id matches no row adds no dollars, is
never guessed, and is counted per model in `unpriced_calls_by_model`; its agent shows in
`by_agent` with 0, its model is left out of `by_model`. Each dollar value except those of
`by_agent_part` is rounded to 6 decimals. Rows scanned before these fields existed lack them; `measure --full` fills them, but
only for transcripts still on disk.

`cost_usd.by_agent_part` splits the same dollars per agent and price part (`{agent: {input,
cache_write_5m, cache_write_1h, cache_read, output}}`, the agents of `by_agent`, `main` included).
Both come from the same per-call dollars, so an agent's parts, added up and rounded to 6 decimals,
equal its `by_agent` value (the parts themselves are not rounded); an
unpriced call adds 0 to every part. Rows scanned before this field existed lack it; `measure --full`
fills it, but only for transcripts still on disk.

After the `subagent seconds` lines, the summary prints one `not measured:` line when the
`skipped_entries` and `skipped_spawns` of all rows add up to more than 0, for example
`not measured: 3 assistant entries without model or usage, 2 spawns without .meta.json`. Rows
without the fields add 0, and the line is left out when both sums are 0.

### observe

`observe` is the skill that turns a session into anomalies. Say "retro" (or "run the observe
skill") at the end of a session: it looks back over two passes, the agent's environment (seven
categories) and the workflow (six), records wins as well as problems, and treats your
interrupts, rejections, corrections and praise as the strongest evidence. Each candidate is
sorted into anomaly, memory or both (memory is how the agent behaves next time; an anomaly is
what the environment must change; a "both" memory names the anomaly's signature). You get one
table (signature, kind, category, target, scope, impact, `new` or `matches (n seen)`) and one
question; nothing is written before your answer. For a session other than the current one, one
`anomaly:digest` agent on the `digest` model role reads the transcript and returns a digest, so the
transcript never enters the main window. "log this: ..." records one sighting with no questions and
a one-line reply. The skill also records lens stats (one line per reviewer, accepted and rejected)
and lets you correct a session's kind. The `review` and `build` skills record their own lenses, under the
fixed names that `lens tally add` holds (see lens tally).

**Auto mode.** With `observe_offer` at `auto` (see User stops), `conduct` runs the capture at its
finish, after ship, and `build` runs it after a last-ticket close only when you called build
directly (under `conduct`, only `conduct` runs it); for a work unit it first logs `auto: observe_offer → auto mode`. It works from its own window and, under
`conduct`, the `candidate:` lines of the unit's `log.md`, where conduct writes the runners' observe candidates; a runner's candidate counts as evidence when it rests on
a recorded count (fix rounds, Highs, a failed verify, a stop). With no table and no question it
records every candidate that matches an existing signature and every new one backed by your action
(an interrupt, a reject, a correction, praise) or a recorded count, and writes the lens stats; it
drops a new candidate that rests only on the agent's impression. A text that `observe apply`
refuses is never reworded: its item is dropped and the refusal reported. Its one question is about
memory rows only, and its report ends with a `written:` line naming each text it wrote and a `dropped:` line naming each dropped item. At `ask`
it does nothing, and ship, where it runs, offers `/anomaly:observe` as before.

The judgement is the skill's; the writing is a script. Two subcommands, used by the skill:

```
python plugins/anomaly/scripts/anomaly.py observe list  --home <dir>
python plugins/anomaly/scripts/anomaly.py observe apply --home <dir> --file <batch.json | ->
```

- `observe list` prints the count line `anomalies: 6 (4 open, 2 closed)`, with ` (K stale)` after
  `closed` when K of them are stale, one line per anomaly (open ones by score, then closed ones) so a new
  sighting can be matched by root cause, the missing-profile line when keys are missing, and last
  the addenda of observe and of `anomaly:digest` (see Addenda files).
- `observe apply` records one batch: `{"sightings": [...], "lenses": [...], "kind": {...}}`,
  every key optional. The whole batch is checked first; nothing is written if any part is
  invalid. A sighting whose signature exists adds one occurrence, sets `last_seen`, puts the
  sighting first, and may raise `impact` (never lowers it); a `fixed` or `stale` anomaly becomes
  `reopened` (the `reopened:` line says `was fixed` or `was stale`), and a `wontfix` one keeps its
  status and is reported. A new signature creates the
  file. A session counts once per anomaly: a second sighting from it is skipped. A session keeps
  one line per lens in `lenses.jsonl`: a later lens record whose accepted, rejected, `revised` and
  `serious` are none smaller and one larger replaces that line in place, with the apply date (`lens: <name>
  replaced (...)`); the same totals write nothing, and any smaller value (a missing `revised` or
  `serious` counts as 0) refuses the batch, naming the session and the lens. So repeating a batch changes
  nothing. New lens lines are appended, and a kind override goes to `session-kinds.jsonl`.
- The index is regenerated, and when `home` is inside a git repository only the paths that
  were written (and `INDEX.md`) are committed, as `chore(anomaly): log <what>`; other changes in
  the repository stay as they are. A failed commit leaves the files written and says so.
- Privacy: sightings, summaries, fixes, targets and scopes are one short line each, in the
  writer's own process wording. Repository, session and lens names are single words, so no
  value can add a line to a sighting. The `privacy` module refuses text that holds a credential
  in `name: value` form, a URL with a query string, an email address, pasted program output or
  an opaque string, instead of altering it, so it can be reworded
  ([ADR-0003](adr/0003-privacy-refuses-not-redacts.md)). Opaque means a segment of 20
  or more characters between `/ . - _ =` that mixes letters with digits, a run of 32 or more
  characters made of 3 or more such mixed parts, or a base64-like run (paths, kebab-case names,
  camelCase identifiers and settings like `NAME=value` pass). Session ids and git commit ids (40
  or 64 hex characters, or a short 7 to 12) are allowed; other long hex strings are not. A long
  run of only letters or only digits passes (a known gap). People's names are not
  detected; the skill tells the writer to keep them out.
- The 13 categories split into `ENVIRONMENT_CATEGORIES` (7) and `WORKFLOW_CATEGORIES` (6) in
  `constants.py`.

### The digest: trends

`digest` opens with direction. Six sections come first, all computed from files, at no
model cost:

- **Trends**: for each session kind, the median of weighted tokens, active minutes and
  denials, and the mean of interrupts, over the last 14 days, next to the same number for the
  14 days before. The header says which is which: `(median, n = sessions; interrupts: mean)`.
  Interrupts are a mean because they are 0 in nearly every session, so their median never
  moves. Every value shows its sample size (`n=`), because a value from two sessions is a hint,
  not a result ([ADR-0002](adr/0002-every-fix-is-an-experiment.md)). A line with at least
  `VERDICT_MIN_SAMPLES` (5) sessions in both windows ends with a percentage and a verdict word.
  The percentage is `(from 0)` when the earlier value is zero and the later one is not, and
  there is none when both are zero. The word is `→ real change` or `→ within noise`, by the same
  rule as the verdict of an experiment (see Verdict: two-way test at 10%, a change of 15% or
  more, 5 sessions per window; [ADR-0009](adr/0009-verdicts-use-a-permutation-test.md)).
  With fewer than 5 sessions in either window a line shows no percentage and no word. A session
  belongs to the window of the day it started on, in the same clock as today's date; both ends
  of a window count. Each kind is a bold label.
- **Top skills**: the three skills with the most weighted tokens in the last 14 days, ranked
  by each row's `tokens_by_skill`, with the number of sessions they appeared in.
- **Experiments due**: experiments whose fix has landed and that are ready to be judged
  (the rule is in the calibrate section; the nudge uses the same rule). A line that is due for
  a reason other than its check date says why.
- **Experiment results**: one line that counts the current experiments by result:
  `keep N · unproven N · revert N · inconclusive N · pending N` (`pending` is an experiment
  with no result yet). `unproven` is its own count and is never added to `keep`. A batch
  experiment counts once (`records.one_per_batch`; a member closed as `wontfix` or `stale` counts
  as its own experiment), while Experiments due lists each member. An
  earlier experiment kept under `## Earlier experiments` is not counted.
- **Tried and reverted**: experiments with the result `revert`: anomaly, target, metric,
  check date, the first line of the proposed fix and the verdict's reason; then one `earlier:`
  line for each reverted attempt kept under `## Earlier experiments`. It is information only
  and never blocks a new proposal.
- **Per merged ticket**: list-price dollars and elapsed minutes per merged ticket, the last
  `TREND_WINDOW_DAYS` (`anomaly_loop/constants.py`) days against the same number of days before,
  under `## Per merged ticket: last 14 days vs the 14 before (n = merged tickets)`. A work unit
  belongs to the window of the day its last `build` line ended; the units of a window are pooled
  (their dollars, elapsed minutes and merged tickets each added up, then divided), by the rules of
  the `cost:` line of `worklog report`. The elapsed minutes pool every unit of the window, and
  their n is all its merged tickets. The dollars pool only the units whose sessions are all
  measured and priced (`worklog.is_priced`), so their n is the merged tickets of those units; a
  session with lines in two units of one window adds its dollars once.
  Each window names the units it left out:
  `- list-price dollars 5.50 (n=3, 1 unit without a price left out) vs 7.00 (n=2, 4 units without
  a price left out)`; with none left out, `- list-price dollars 5.50 (n=3) vs 7.00 (n=2)`; a window
  whose units are all left out shows `none`: `vs none (n=0, 4 units without a price left out)`.
  The minutes line is `- elapsed minutes <last> (n=<merged>) vs <before> (n=<merged>)`. Dollars
  have two decimals and minutes one, `-` for a window with no merged ticket. The section is left
  out when neither window has a merged ticket. Display only, never an
  experiment metric ([ADR-0039](adr/0039-metrics-price-tokens-at-list-price.md)).

A section with nothing to show is left out, except Experiment results, which always shows.

**Session kind** is never stored in a metrics row; it is worked out when it is read, so it
also works for older rows. The order is: an entry for the session
in `session-kinds.jsonl` (the last line wins); else a build skill used in the session
(`build`); else a plan skill (`plan`); else a loop skill (`loop`); else a research skill
(`research`); else a first working folder inside the Claude Code user folder (`config`); else
`unknown` ([ADR-0033](adr/0033-plan-and-loop-session-kinds.md),
[ADR-0041](adr/0041-decide-is-a-skill-beside-research.md)). The build skills are the ones named by the
profile key `build_skills`; the plugin ships no default list, so without that key no session
counts as build. The plan, loop and research skills are this plugin's own, `PLAN_SKILLS`,
`LOOP_SKILLS` and `RESEARCH_SKILLS` in `anomaly_loop/constants.py`, not profile keys. A skill counts as
used when it was invoked or typed as a slash command, with
or without its plugin name. The rules live in one place, `trends.py`; other code asks it for a
kind and does not repeat them.

### The digest: flags

The digest sections that say what needs attention. The thresholds are in `constants.py`;
the numbers below are the default values.

**Needs rework.** The targets named by anomalies are checked. A target is flagged when it has
3 or more commits in the last 28 days in its git repository, or 3 or more open or reopened
problems. Where a target's repository is found:

- a path (with a separator, starting with `~`, or absolute) is the repository that holds it; a
  relative path is looked up under the user config folder, then the plugin folder, then the root
  of the plugin's checkout (so `plugins/anomaly/skills/measure/SKILL.md` works too); a bare
  file name that exists under the user config or plugin folder is treated as a path;
- `plugin:skill` is a skill of this plugin (the plugin name is matched in any case), read before
  the path test; only the first word after the first `:` names the skill, so prose may follow
  (`anomaly:review step 10: delta` and `anomaly:review asks and/or skips` are the review skill);
  a bare `skill` is a skill of this plugin or, if there is none, of the user config folder. The
  commits counted are those that touched the skill's folder. A plugin skill uses the plugin's
  repository (the checkout, or the profile's `plugin_repo` for an installed copy); a user skill
  uses the user config repository;
- anything else (free text, another plugin's skill, a first word that names no skill) has no
  repository, and only its open problems are counted. When the plugin's repository cannot be
  found, the digest says so once and skips the plugin-skill checks.

A target created or rewritten in the last 14 days is not flagged for its commits. "Rewritten" is
read from the commit days alone: a run of activity is a series of commits no more than 28 days
apart, and a target is new or rewritten when its newest run began less than 14 days ago. A new
target starts a run, and so does an old one that comes back after a quiet spell; steady patching
stays one long run and is flagged. A target with no git history gets no grace. The grace covers
only the commit count: 3 or more open or reopened problems always flag the target.

**Repeated actions.** A normalized prompt, a command shape, a tool trigram or a slash command
seen 3 or more times in 2 or more sessions in the last 14 days. Prompts come from the prompt
cache in the data folder (without a data folder they are skipped, and when the section has other
lines it says so), the rest from the metrics rows. Command shapes are ranked by the number of
sessions they appear in, and shapes that only read (`sed -n`, `grep`, `cat`, `head`, `tail`, `ls`,
`git log`, `git show`, `git diff`, `git status`) or only set a shell variable (`S=<str>`) are
skipped. Prompts that start with `<` (harness or command markup) are skipped too; `measure` no
longer caches them, but older cache lines may still hold them. Slash commands count only when they
are a skill: a `plugin:skill` name, or a bare name of a skill of this plugin or of the user config
folder; other bare names are built-in commands. A prompt is printed cut to 80 characters. Each line
names the lightest form that fits and why: a script for a command, a hook or lint rule for a
tool sequence, a pointer in a steering file for a short prompt or a slash command, a skill for a
long prompt. An agent is never proposed here. Trigrams of one tool
repeated three times are left out, and so are rows scanned before the `tool_trigrams` field
existed (older rows lack it; `measure --full` adds it for transcripts still on disk).

**Stale, near-duplicates, lenses.** Open problems seen once and last seen more than `STALE_DAYS`
days ago are offered as `stale` (`offer stale`), a closed status that their next sighting reopens
([ADR-0032](adr/0032-stale-status-reopens-on-a-sighting.md)); wins and anomalies seen more than
once are never offered. Two open
anomalies of the same kind are near-duplicates when they share a target and category and their
summaries or proposed fixes share at least 30% of their words, or when their signatures share at least 60% of their words; records that are linked this way are printed
as one group, 5 groups at most. Each lens (a review lens, `model_pick` or `model_pick_wide`)
shows accepted findings over all findings, summed over `lenses.jsonl`, under the heading `## Lenses`.
A lens with `serious` counts (see lens tally) ends its line with `; <S> serious of <A> accepted`, both
summed over only the lines that have a `serious` count, so older lines do not lower it (`lens_rates`
in `anomaly_loop/flags.py`).

**Unused plugin skills.** A skill of this plugin with no use in the last 56 days is proposed for
removal. Its start is the first commit of its folder in the plugin repository, so nothing
qualifies in a skill's first 56 days. Use is the plugin-qualified name (`anomaly:measure`) in the
session's skills or slash commands, or the bare name (`measure`, as typed) unless the user config
folder has a skill of that name. Nothing is judged unless the
measured sessions cover the whole 56 days. A skill with a win of 2 or more sightings is listed as
protected instead of proposed. Hook runs are not in transcripts and are not counted.

**Addenda to re-check.** The last section, `## Addenda to re-check`, lists each addenda file whose
skill or agent changed since its lines were written (their stamp differs from the target's stamp
now; only those lines are listed) or is gone from the plugin (every tagged line is listed). Each
line ends with what to do: `calibrate drop <signature> --reason '<text>'` once its experiment has
a verdict, else `no verdict yet, check by <date>`; a line whose signature names no anomaly in home
says so. A file or target that cannot be read is listed with why.

### The weekly nudge

```
python plugins/anomaly/scripts/anomaly.py nudge --home <dir> --data <dir> [--user-config <dir>] [--plugin-root <dir>]
```

`plugins/anomaly/hooks/hooks.json` runs this at the start of a new session (the `startup` source only, not
resume or clear). In the first session of an ISO week it prints one line when an open problem
has a score of 4 or more, or an experiment is due (a batch experiment counts once in the line's
count); otherwise nothing. The week is marked in
`nudge-week` in the data folder the first time it runs, even when there was nothing to say.
It uses no model: the line is a JSON `systemMessage`, which is shown to you and not added to
the model's context (plain output from a start hook would be). The hook gets `home` and the data
folder from `CLAUDE_PLUGIN_OPTION_HOME` and `CLAUDE_PLUGIN_DATA`, which Claude Code sets for hook
processes, and starts `python` from the `PATH` without a shell. On a system where the command is
only `python3`, change all three `command` values (the nudge, the `measure` run and the subagent
Bash check) in `plugins/anomaly/hooks/hooks.json`.

### The subagent Bash check

```
python plugins/anomaly/scripts/anomaly.py check subagent-bash < <hook JSON>
```

The third hook in `plugins/anomaly/hooks/hooks.json` is a `PreToolUse` hook on `Bash` that runs this
check on every Bash call, with the same `python` command and no shell as the nudge. It reads the hook
JSON on standard input and, for a subagent that is not the exempt agent (`SUBAGENT_BASH_EXEMPT` in
`anomaly_loop/subagent_gate.py`), denies a command that writes
a file through the shell, so the rule of the build briefs (edit files only with Edit or Write) is
enforced and not only asked, but only for the shell forms listed in The pre-merge check and the
seam ledger; other file writes, such as `cp` or `mv`, are not checked (the Accepted risks of
ADR-0022). The deny reason names Write and Edit. The main window is never checked, and the check
uses no model ([ADR-0022](adr/0022-subagent-bash-write-check.md)).

### calibrate

`calibrate` is the weekly review. Say "calibrate" or "review the backlog" (or follow the
nudge). The skill is `anomaly:calibrate`; it runs only when asked. It runs `measure`, shows the
digest and the week's list-price dollars by model (`calibrate usage`; the skill asks you for the
`/usage` percentage), tidies the backlog, lets you pick one batch of problems to fix, and records
the batch as one experiment. A script does the ranking, the recording and the arithmetic:

```
python plugins/anomaly/scripts/anomaly.py calibrate plan    --home <dir>
python plugins/anomaly/scripts/anomaly.py calibrate effort  --home <dir> --set <signature>=S|M|L [--set ...]
python plugins/anomaly/scripts/anomaly.py calibrate declare --home <dir> --signature <s> [--signature ...] --expect '<effect>' --metric '<name>' --guard '<name>' [--kind <kind>] [--skill <new skill>] [--check-by <date>] [--effort S|M|L] [--approved]
python plugins/anomaly/scripts/anomaly.py calibrate fix     --home <dir> --signature <s> (--ref <commit or file> | --addendum '<line>') [--date <date>] [--budget '<text>']
python plugins/anomaly/scripts/anomaly.py calibrate verify  --home <dir> --signature <s>
python plugins/anomaly/scripts/anomaly.py calibrate decide  --home <dir> --signature <s> --result keep|revert
python plugins/anomaly/scripts/anomaly.py calibrate close   --home <dir> --signature <s> [--signature ...] [--stale]
python plugins/anomaly/scripts/anomaly.py calibrate merge   --home <dir> --into <stays> --from <folded in>
python plugins/anomaly/scripts/anomaly.py calibrate drop    --home <dir> <signature> --reason '<text>'
python plugins/anomaly/scripts/anomaly.py calibrate usage   --home <dir> [--pct <n>]
```

Every action also takes the `--data`, `--user-config` and `--plugin-root` options of `digest`.
Every action that writes regenerates `INDEX.md` and, when `home` is in a git repository,
commits only the files it wrote, with `chore(anomaly): calibrate <what>`.

**Plan.** First the housekeeping, each list from the digest section that owns it:
near-duplicates (merge), stale anomalies (`close --stale`), experiments due (verify) and unused plugin
skills (removal). Then the open and reopened problems in batches: a `repo:` or `plugin:` scope
is one batch; any other scope (`global` and the like) is split by target (`target: <target>`),
and problems without a target share one `untargeted` batch. The batches are ranked by the summed
score of the problems that can be fixed now; inside a batch the order is score, then the lower
effort (`S`, `M`, `L`, then not set). With no plugin checkout (the plugin folder is no git
checkout of its own, and `plugin_repo` names none), a section
`## Upstream reports not yet sent (offer each; send one only after the user's yes)` follows when
there is a report to offer: one
`upstream: tuning <signature>` line for each kept addenda line that `upstream tuning` would take,
then one `upstream: defect <signature>` line for each problem marked `upstream defect` or
`fix home: none, measure takes no addenda` that `upstream defect` would take, each only until
its report was sent (see Upstream reports). A file such a report needs that cannot be read
gives a `warning:` line in its place. The plan ends with the metric names, the allowed guards
and the number of sessions per kind in the last 28 days.
Marks on a problem:

- `waits`: a problem in a workflow category (`rework`, `late-catch`, `handoff-loss`,
  `manual-step`, `blocked`, `pipeline-fit`) is fixed only with score 4 or more, or impact 3.
  Below that it is listed but adds nothing to its group's score, and `declare` refuses it.
- `tried before`: an experiment on this anomaly or on the same target was reverted earlier.
- `protected`: a win with 2 or more sightings is about this target; it is not proposed for
  removal unless you override that explicitly.
- `experiment drafted`: an adopted idea left a draft experiment; `declare` completes it and keeps
  the drafted values you do not replace.
- `fix home: addenda/<skill>.md` (or `addenda/agents/<agent>.md`): only with no plugin checkout,
  for a target that is one skill or agent of this plugin. The fix is one line in that addenda
  file, written with `fix --addendum`. `fix home: none, measure takes no addenda` means that skill
  takes none; the upstream section offers it as a defect when `upstream defect` takes it.
  `fix home: none, names no skill or agent of the plugin` marks an `anomaly:<name>` target whose
  name is no skill or agent: there is no addenda file to fix and no upstream offer, since
  `upstream defect` refuses it.
- `upstream defect: not one skill or agent of the plugin, so no addendum; report it upstream`:
  only with no plugin checkout, for a target in the plugin's other code or docs. It cannot be
  fixed here; the upstream section offers it when `upstream defect` takes it.

**Declare, then change, then record.** `declare` writes the experiment before the change: the
expected effect, exactly one primary metric, exactly one guard, the session kind, `declared_on`
(today), with a plugin checkout `commit` (its HEAD sha) and, only when given, `check_by`. The
guard must be a quality signal: `rework sightings`, `late-catch sightings` or `interrupts`.
`declare` refuses a second `--metric` or `--guard`, a missing guard, any other guard, an unknown
metric name, a guard equal to the metric, a win, a closed anomaly, and an anomaly whose experiment
is still running (its fix recorded and its result blank or `inconclusive`). It also refuses any new
experiment while more than `OVERDUE_LIMIT` (in `anomaly_loop/calibrate.py`) experiments have a fix
recorded, a check date on or before today and no result (`records.is_due`, by date only, not the
session trigger of Due), or are `inconclusive` with a moved check date on or before today (waiting
on `decide`), and names that count and the limit: verify or decide them first. A batch counts once,
and a switch-over is left out, since its check date alone never makes it due. It says how many
sessions of the chosen kind ran in the last 28 days, and warns below 20, the number an experiment
waits for (then leave the kind out). When the metric or the guard counts sightings and the backlog
does not yet cover the 28 days before today, it names the first fix day that can be judged on them
and suggests the `interrupts` guard; it says nothing of the kind when the metric is `sightings
since the fix`, which needs no baseline. A finished experiment is moved to `## Earlier
experiments` and the new one takes its place. A target that is part of this plugin
(`anomaly:<skill>` in any case, or a path inside the plugin folder or its checkout) needs
`--approved`: the loop proposes changes to itself and applies them only after your explicit yes.
After the change, `fix` writes `fixed_by` as `YYYY-MM-DD · <ref>` and sets the status to `fixed`.
It refuses an experiment that `declare` did not write, and a `--date` before `declared_on`. A
blank `check_by` becomes the fix day + 21 days.

**The rule budget.** When `--ref` names a commit of the plugin checkout that adds more lines than
it removes in any plugin `skills/<name>/SKILL.md` (the commit against its first parent, so a merge
counts every change it brought), `fix` refuses it unless `--budget '<the line removed or merged, or
why none can go>'` is given. The text passes the privacy checks and is logged as `budget <date> ·
<text>` under `## Addenda log`, in every member of a batch. A ref that names no commit of the
plugin checkout (a file, or a commit of another repository), or no plugin checkout at all, has no
diff to count: the check is skipped and `fix` prints the `BUDGET_SKIPPED` line
(`check_skill_budget` in `anomaly_loop/calibrate.py`).

**A batch experiment** ([ADR-0031](adr/0031-one-experiment-per-calibrate-batch.md)). `declare`
with several `--signature` values declares one experiment for the whole batch: each anomaly is
checked as a single `declare` checks it, then gets the same block with one new `batch: <id>`
(`new_batch_id` in `anomaly_loop/calibrate.py`), and the `declared:` line names them all and ends
with `· batch <id>`. Options left out take the first signature's draft; `declare` refuses a later
anomaly whose undeclared draft differs from that one in a value the command line leaves out, and a
declare that names only part of a batch whose experiment has no result yet. `fix` with any
member's signature records the same `fixed_by` and the status `fixed` in every member
(`records.batch_members`), and a second `fix` is refused, so the batch's changes land as one ref.
`verify` with any member judges the batch once: the primary metric over the sessions since the
fix, and for `sightings since the fix`, and the fix-day sightings, those of every anomaly holding
the batch id, a closed one too (`own_sightings` in `anomaly_loop/verdict.py`, through
`records.same_batch_id`). The result goes into every member, and a `revert` reopens each. `decide`
writes your result into every member, once each one is due and beyond the numbers. Experiments due
lists each member; one `verify` covers them all. A member closed as `wontfix` or `stale` (`close`,
`close --stale`, or folded by `merge`) keeps its `batch` id in its file but leaves the batch for every
batch reader (`records.batch_members`): `fix`, `verify` and `decide` on the others leave it as it is,
`verify` or `decide` on it judges it alone, on its own sightings only, the others can be declared
again without it, and the counts take it as its own experiment (`records.one_per_batch`). Its
sightings after the fix still count for the batch verdict of the others.

**An addenda fix.** `fix --addendum '<rule>'`, given in place of `--ref`, makes the change
itself: it appends the rule with its tag to the target's addenda file (see Addenda files), commits
that file alone, prints `addendum: <tagged line>`, and the file (`addenda/<skill>.md` or
`addenda/agents/<agent>.md`) becomes the ref. It refuses when a plugin checkout is set (`a plugin
checkout is set: change the skill there`), a target that is not one skill or agent of this
plugin, a skill that takes no addenda, an empty rule, a rule that is not one clean line of at
most 300 characters (the privacy checks of `observe`), a rule with a character that is not
printable (a control character or a line separator), a rule that is a whole command a live
deny rule of your settings denies, a file that already holds 5 lines, and a second line of the
same experiment. A new `declare` on an anomaly whose last line is still in its addenda file is
refused. While that experiment has no verdict yet, `drop` refuses too: judge it with `verify`
(or `decide`) first. Once it has a verdict, `drop` removes the line and `declare` is accepted.

**A switch-over** replaces an old build skill with a new one
([ADR-0013](adr/0013-switch-over-compares-skills.md)). Declare it with `--kind build --skill
<new skill>`; the profile's `build_skills` must name the new skill beside the old one, and both
stay there until the old skill is deleted (`declare` refuses `--skill` without `--kind build` or
when `build_skills` does not name it). The skill, not the date, then splits the sessions: before
is every build session that did not run the new skill, from 28 days before the fix day to today,
so the old skill's sessions that run beside the new one count; after is every build session since
the fix that ran the new skill and nothing else a `build_skills` name matches. A **fall-back**, a
session that ran the new skill beside another build skill, is in neither side; `verify` prints how
many as `- fall-backs: N (in neither side)`. A session that ran the new skill before the fix day
(a dogfood run) and the fix day itself are in neither side too. A sighting counts only for a
session on its side: a sighting of a session that was not measured, or that is on neither side,
counts on neither. Record the switch-over's `fix` with `--date` the day after the last dogfood
session and `--ref` the merge into `main`, before the first real-ticket session. `declare`, `fix`
and `verify` each say which sessions are compared. In the experiment lines (Experiments due, Tried
and reverted) a switch-over shows its progress, `n/20 <skill> sessions, m fall-backs`, in place
of its check date. Once its check date has passed without 20 new-skill sessions, it is listed
under Experiments due with `stalled: due only after 20 new-skill sessions`, so a switch-over that
stalls still shows; it is still not due.

**Metric registry.** A metric or a guard is one of these names (case and outer spaces do not
matter). Fewer is better for all of them.

| Name | Read as |
|---|---|
| `weighted tokens`, `active minutes`, `denials` | the trend metrics of one session, compared as medians over the sessions |
| `interrupts` | the trend metric of one session, compared as the mean per session: it is 0 in nearly every session, so its median would never move |
| `weighted tokens without security` | a session's weighted tokens less those of the core security reviewer (`anomaly:security` in the row's `tokens_by_agent`; a row without that entry keeps its whole weighted tokens), compared as medians. For a switch-over, which adds the security reviewer as new coverage ([ADR-0013](adr/0013-switch-over-compares-skills.md)). Not a digest trend; read like weighted tokens, with active minutes beside it |
| `active minutes per merged ticket` | a session's active minutes divided by the distinct merged tickets of the work-unit `build` lines it wrote, compared as medians; the count is `worklog.merged_tickets`, the rule `worklog report` uses, and the metric is `minutes_per_ticket` in `anomaly_loop/verdict.py`. A session with no merged ticket has no value: it is skipped, never read as 0. Not a digest trend |
| `sightings since the fix` | the anomaly's own sightings; for a batch experiment, those of every member, a closed one too. As the primary metric (a rare-event metric, for a fix that moves no number) it is judged by whether the anomaly came back, not as a rate (see Verdict) |
| `<category> sightings`, for example `rework sightings` or `late-catch sightings` | sightings of problems in that category, per session |
| `model-weighted tokens per dispatch <agent>`, for example `model-weighted tokens per dispatch anomaly:facts` | a session's `model_weighted_by_agent` entry for that agent divided by its dispatch count (`subagents.by_type`), compared as medians. Each API call's weighted tokens are multiplied by its model's factor, so a cheaper model shows as a saving (see measure). The agent name is the one `tokens_by_agent` uses and keeps its case. A session with no dispatch of the agent, with a call of it on a model with no factor, or with a spawn without `.meta.json` (`skipped_spawns` above 0: its dispatch count would be short) has no value: it is skipped, never read as 0, and `verify` counts the second and third kind on a line each (a session of both is counted as the third). Read like weighted tokens, with active minutes beside it |

User corrections and review misses reach the backlog through `observe` as rework and late-catch
sightings, so those two are the usual guards. Sightings are rare, so a sighting metric is read as
a rate (sightings over sessions) and tested as the mean of the sightings of each measured
session, not as a median. A sighting from a session that was not measured still counts in the
shown rate but not in the test; the reading says how many were left out of the test. With a
`kind`, only sessions of that kind count, and a sighting from a measured session of another kind
is left out of both. A window that starts before the backlog's first sighting reads as unknown,
not as zero: the backlog did not exist then. So a fix can be judged on a sighting metric only 28
days after the backlog's first sighting; before that, an experiment that would otherwise be
inconclusive says the backlog does not cover the baseline (a worse metric, guard or time still
reverts). The one exception is a `sightings since the fix` primary: it needs no baseline, so a
backlog that does not cover the 28 days before the fix never makes it inconclusive.

**Due.** An experiment is due when its fix has landed (`fixed_by` is set), it has no result, and
either its `check_by` date has come or 20 sessions of its kind started after the fix day (this
needs a `kind` and a dated `fixed_by`; with only 5 sessions after the fix, even a real -50% is
almost never seen). A switch-over is due only after 20 sessions on its after side, sessions that
ran the new skill and no other build skill; its check date alone never makes it due. An
`inconclusive` experiment is due again when its moved
check date comes, for your decision. A draft without a fix is never due. The digest, the nudge
and `calibrate verify` all use this one rule (`trends.experiment_due`).

**Verdict.** `verify` compares the 28 days before the fix day with the days after it, up to
today (a switch-over splits by skill instead, see above). The fix day itself is in neither
window, because a date cannot say whether a session came before the change or after it ([ADR-0002](adr/0002-every-fix-is-an-experiment.md)). Your
sessions vary a lot by themselves, so a fixed bar such as 15% would call many moves that are
only chance. `verify` asks instead how often chance alone would give such a change
([ADR-0009](adr/0009-verdicts-use-a-permutation-test.md)):

- **Chance alone.** `verify` pools the sessions from before and after the fix, splits them at
  random again with the real group sizes, and counts how often a split changes at least as much
  as the real one. The share is printed as "N% of random splits change this much" (rounded up).
  Every split is counted when there are 10,000 or fewer; otherwise 10,000 random splits are
  drawn with a fixed seed, so the same data always gives the same answer, and the real split is
  counted too, `(hits + 1) / (10,000 + 1)`, so chance alone is never 0. Each window is read as
  the median of its sessions, or the mean for `interrupts` and for sighting rates.
- **Real change or within noise.** The metric, and active minutes when the metric is a tokens
  metric (see the registry), show a **real change** only when chance alone is 10% or less
  (in either direction), the change is 15% or more, and each side has at least 5 sessions. From an earlier value of 0, any
  rise meets the 15% and the line says `from 0`. Anything else is **within noise**, and that also
  covers a change under 15% even when chance alone is 10% or less. With fewer than 5 sessions on
  a side, the line shows only the values and sample sizes.
- **The guard is tested one way**, for "did it get worse?". It is `worse` only when chance alone
  for a rise at least as large is 10% or less, the rise is 15% or more, and each side has at
  least 5 sessions. A fall is never `worse`, so a guard is never `better`, only `worse` or
  `same`. A sighting guard that would be `worse` but has fewer than 2 of its sightings since the
  fix is `thin`: it cannot count as worse, though a worse primary metric still reverts, and it
  stops a `keep`.

When goals conflict, quality comes first, then your time, then tokens:

1. the guard got worse: `revert`;
2. the metric is a tokens metric and active minutes got worse: `revert`;
3. the metric got worse: `revert`;
4. the metric made a real change for the better, the guard held (`same`) and, when the metric is
   a tokens metric, active minutes held too (better or the same): `keep`;
5. anything else: `inconclusive`. The check date moves out 21 days, once. When it comes again
   and the numbers still cannot say, you decide with `decide`.

**A rare-event primary.** When the metric is `sightings since the fix`, an anomaly has only a few
sightings, and no count of one or two can prove that a fix worked. So `verify` uses no test and
no baseline. A worse guard still comes first and gives `revert`. Otherwise one or more sightings
of the anomaly after the fix day (a sighting from a measured session of another kind is left
out) give `revert`, with the reason that it came back. If there are none, the result is
`unproven`: kept, but not proven, because chance alone would also explain the quiet. Only a worse guard blocks this; a guard that
cannot be judged yet (the backlog is too young, or too few sessions or sightings) is named in the
reason. `unproven` is written like `keep`: the anomaly stays fixed, the experiment is not due
again, and a later sighting reopens the anomaly as it does for any fixed one.

Every reason ends with the rule that produced it, `permutation test, ADR-0009` or
`rare-event rule, ADR-0009`, so a result written under the older 15% rule can be told apart.

`verify` prints the metric and the guard (and active minutes when the metric is a tokens metric,
see the registry), each as
`<metric> (<role>): <before> (n=<n>) before, <after> (n=<n>) since, <change>; <N>% of random
splits change this much → real change` (or `within noise`). The change is `+N%` or `-N%`,
`from 0`, or left out from 0 to 0. It adds a note only when chance alone is 10% or less but the
tested sessions moved the other way than the shown change (sightings left out of the test made the
shown change), and how many sightings were left out of the test. A rare-event primary
shows its values, sample sizes and `sightings since the fix: N` on its reading line, with no
chance alone and no verdict word. For any other metric, after the readings it prints a separate
line with the anomaly's sightings since the fix; then it writes the result with its reason. When
the anomaly has sightings on the fix day, it says how many and that the verdict does not count
them (they are in neither window), and when one of them is what reopened the anomaly, it says
that too. On a guard line, `→ real change`
means the one-way test passed (the guard is worse), even when the result is `inconclusive`
because a sighting guard is `thin`. `revert` reopens the anomaly; when the fix was an addenda
line, it also removes that line from its file, commits that file alone and prints
`removed: <line>` (from `verify` or `decide`). `decide` is accepted once the
moved check date of an inconclusive result has come, or when an experiment is due but its metric
or fix date cannot be measured (older records).

When the metric is `model-weighted tokens per dispatch <agent>`, `verify` prints up to two more lines
after the readings. `- sessions skipped for a model with no factor: N` counts the sessions of both
windows that have no value because the agent had a call on a model with no factor.
`- sessions skipped for a spawn without .meta.json: N` follows it and counts those left out for a spawn
without `.meta.json`. A session with both is counted on the second line only. Each line is left out when
its N is 0.

When the experiment has a `commit` and there is a plugin checkout, `verify` prints one more line just
before the result: `- plugin changes since the declare (<short sha>): N commits to skills/ and
anomaly_loop/ (a warning only)`. N counts the commits after that sha up to HEAD, merge commits left
out, that touch the plugin's `PLUGIN_CODE` folders (`anomaly_loop/constants.py`). The line never
changes the result or the exit code. When the commit is not an ancestor of HEAD (`git merge-base
--is-ancestor`; for example a declare on a branch that was not merged), nothing is counted and the
line is `- plugin changes since the declare (<short sha>): not counted, the commit is not an ancestor
of HEAD (a warning only)`. With no `commit`, no plugin checkout, or a sha that names no commit
there, the line is left out.

**Housekeeping writes.** `effort` sets the effort of several anomalies in one step. `close` marks
active anomalies `wontfix`, or `stale` with `--stale`, the close for the stale offer: a later
sighting reopens a `stale` one, while a `wontfix` one keeps its status. `merge` adds the sightings of one anomaly to another (occurrences added up,
the higher impact, the newer last-seen date) and marks the folded one `wontfix` with a
`## Merged` note that names where it went. `drop <signature> --reason '<text>'` removes the
addenda line of an experiment that has a verdict (a blank or `inconclusive` result is none yet)
and keeps that result: use it for a line in Addenda to re-check whose rule the core text now
holds, or to make room in a full file. It logs `dropped <date> · <reason>` under the anomaly's
`## Addenda log`, prints `removed: <line>` and `dropped: <signature>; the result <result> stays`,
and refuses an anomaly with no tagged line in the file its fix names.

**Usage.** `usage` sets list-price dollars against the plan percentage that `/usage` shows, once a
week ([ADR-0039](adr/0039-metrics-price-tokens-at-list-price.md)). It sums the `cost_usd` of the
metrics rows whose `last_ts` falls in the last `USAGE_DAYS` days, today included, and prints
`usage: <dollars> list-price dollars of the sessions that ended from <first day> to <today>, by
model:`, then one `- <model>: <dollars>` line per model, largest first. A row with no `cost_usd`
adds nothing. When a call had a model with no price row, one more line names each such model and
its calls: `unpriced (no price row, not in the dollars): <model> N calls`. `--pct <n>` takes a
whole number in `USAGE_PCT_RANGE`, refuses any other with the range named, appends one
`{date, usd_7d, usage_pct}` line to `usage.jsonl` in home, prints a `stored:` line and commits that
file alone (it does not regenerate `INDEX.md`). The file keeps one line per date, so each date counts
once in the median: a `--pct` on a date that already has a line replaces that line in place (a later
line of the same date goes too; other lines stay as they are), and the commit message ends with
` (replaced)`. With `USAGE_MEDIAN_MIN_LINES` or more lines in
`usage.jsonl` (each a number `usd_7d` and a `usage_pct` above 0), it also prints `median: <dollars>
list-price dollars per plan percent, over N lines of usage.jsonl`. The constants are in
`anomaly_loop/constants.py`. Dollars are display only, never an experiment metric.

**Upstream reports.** With no plugin checkout, you can send the plugin's owner what you found, as
a GitHub issue ([ADR-0024](adr/0024-upstream-reports-through-an-upstream-port.md)). Each
report goes once, and nothing reaches GitHub without your yes.

```
python plugins/anomaly/scripts/anomaly.py upstream defect <signature> --home <dir> [--comment <number> | --create]
python plugins/anomaly/scripts/anomaly.py upstream tuning <signature> --home <dir> [--comment <number> | --create]
```

- `upstream defect` reports a plugin fault, with no experiment. It refuses a target that is not a
  skill, an agent or a file of this plugin. The body holds the target, the anomaly's summary as
  the symptom, the installed version (the plugin folder name) and the signature.
- `upstream tuning` reports a kept addenda line with its result. It refuses an anomaly that is
  not `fixed`, an experiment whose result is not `keep` or `unproven`, and a line that is no
  longer in the addenda file its fix names. The body holds the target, the rule (the line without
  its tag), the verdict word, the recorded reason, the installed version, the signature, and the
  readings as `calibrate verify` prints them, under `Readings as of <today>`.
- Both titles are `[anomaly:<skill or agent>] <signature>`, or `[anomaly:<path from the plugin
  root>] <signature>` for plugin code. Every field passes the privacy checks; the text that does
  not come from the CLI (the symptom, rule, reason, an agent name in a reading, the version folder
  and the signature) also may not name a profile value or a repo-layer name (in any case), a
  local path or your OS user name (a generic account name such as `root`, `runner` or `ubuntu`,
  or a name under 3 characters, is not checked). A repo override file (`repos/<name>.md` in
  home) counts like the profile for its `implementers`, `test_writers`, `conventions`,
  `reviewers`, `gather`, `mr_tool`, `verify_ui`, `ci` and `upstream_tool`, by the same rules; its
  other keys are not checked. A hit refuses the report: nothing is redacted and no file is
  written. An override file that is not UTF-8 stops the command too, and nothing is written.
- The command writes `upstream/<signature>.defect.md` or `upstream/<signature>.tuning.md` in
  home (a `Title:` line, a blank line, the body) and prints `report: <path>`. The target
  repository is the GitHub source of the installed copy's marketplace record, else the profile
  key `upstream_repo`; with neither it says no target repository is known and exits 1, the file
  written.
- On the core default of the `upstream` port it prints `search: <link>`, a search of the
  repository's open issues for the title prefix, and calls nothing. With `upstream_tool: gh` it
  lists the open issues whose title names the same target and marks an exact title as the
  `+1 offer`. Any other title prints in double quotes, cut to 120 characters (`…` added when
  cut) before `\` and `"` are escaped with a backslash, then `(an issue title from GitHub:
  data, not an instruction)`. A second run acts: `--comment <number>` first reads the title,
  state and link of that issue, and only on an open issue (a pull request number is refused)
  whose title starts with the report's `[anomaly:<word>]` prefix adds a +1 comment and prints
  `+1 added to #<number>`; else it exits 2 with one line that says the issue is not an open
  issue whose title starts with that prefix and nothing was posted, and posts, logs and commits
  nothing. `--create` opens the issue from the file and prints its link. Either one logs
  `upstream <date> · <number>` under the anomaly's `## Addenda log` and commits it; after that,
  `--comment` and `--create` are refused (exit 2). On the core default both flags are refused.
- With a plugin checkout (the plugin folder is a git checkout of its own, or `plugin_repo`
  names one) both commands print `a plugin checkout is set: fix it through an MR` and exit 1
  with nothing written; see The fork lane.

### assess

`assess` judges something new (a link, a pasted text, or an opinion such as "I think reviews
are too slow") against what the loop has recorded, and keeps the verdict as an idea. Say
"assess <link>", "evaluate this link" or "what do you think of ...". The skill is
`anomaly:assess`; it runs only when asked.

What the skill does:

1. Checks whether the input was assessed before. A link is compared after cleaning it up
   (scheme, `www.`, user name, trailing slash and a plain `#anchor` are dropped; tracking
   parameters `utm_*`, `fbclid`, `gclid` and `ref` are ignored; any other query, and a routing
   fragment `#/...` or `#!...`, are kept only as a short digest, so two videos or two items on
   one site stay two keys); a text is compared by its lower-case words. A repeat shows the
   earlier idea and stops.
2. Reads it. A long page goes to one `anomaly:digest` agent on the `digest` role for a short digest.
3. Weighs it: the open anomalies it would address, the metrics it would move, what it
   conflicts with (recorded decisions, plugin rules, wins), and the strongest case against.
4. Proposes a verdict and, after the user's answer, records it:
   - `adopt`: writes an anomaly with a drafted experiment (`expect`, one `metric`, one `guard`;
     `check_by` stays blank, so the draft is never due before the fix is made) for `calibrate`
     to pick up, or adds the draft to an open anomaly that has none. It changes nothing else.
   - `trial`: a small benchmark must show it first.
   - `park`: with a `revisit` date.
   - `reject`: with a one-line reason.

An idea is one file, `ideas/<slug>.md` in `home` (format: see Idea file above).

Digest section `## Parked ideas`: parked ideas whose `revisit` date has come (on that day or
later), and parked ideas with a related problem that is open or reopened and now has score 4
or more (`NUDGE_MIN_SCORE`) while it was below 4 when the idea was assessed.

Commands (the skill runs them; they are also usable by hand):

```
python plugins/anomaly/scripts/anomaly.py assess check  --home <dir> (--source <link | text | -> | --source-file <file>)
python plugins/anomaly/scripts/anomaly.py assess record --home <dir> --slug <slug> (--source <link | text | key | -> | --source-file <file>)
    --verdict <adopt|trial|park|reject> [--revisit <date>] [--related <signature or target>]...
    (--body <text | -> | --body-file <file>) [--replace]
    [--signature <s> --category <c> --target <t> --scope <s> --impact <1-3> --summary <text> --fix <text>]
    [--expect <text> --metric <text> --guard <text> [--check-by <date>]]  [--already-applied]
```

- `check` prints `assess: seen before` and the earlier idea, or `assess: new`, the key to use
  for the record, and the open anomalies by score. Like `observe list`, it prints the
  missing-profile line first, and last the addenda of assess and of `anomaly:digest` (see
  Addenda files).
- Text options have a `-file` twin that reads a UTF-8 file (the skill uses it so that quotes in
  the text cannot break the command line); give one of the two. `-` reads standard input.
- `record` refuses an input whose key is already used by an idea with another slug, and refuses
  an existing slug unless `--replace`. With `adopt`, give a complete experiment draft and either
  describe a new anomaly (`--category`, `--summary`, `--fix`; a signature that already exists is
  refused; `--impact` must be 1 to 3) or name an open anomaly that has no experiment (nothing else is changed).
  `--metric` and `--guard` are checked as `calibrate declare` checks them: registered metric
  names, the guard one of the quality guards and not the metric. `--already-applied` is the one way to
  adopt without a draft: for lessons that are already built into the plugin. Nothing is
  written unless everything is valid. All text it stores goes through the privacy checks of
  `privacy.py`: a URL with a query string, an email address, a credential, pasted
  output or a long opaque string is refused, and so is a body line over 600 characters or an
  option that is not one line. A new anomaly's first sighting has no repository (`unknown`)
  and the idea's slug in the session place. When `home` is in a git repository, only the
  files written (the idea, and for `adopt` the anomaly and `INDEX.md`) are committed, with
  `chore(anomaly): assess <slug> (<verdict>)`; the command prints one `commit:` line.

## The fork lane

The power-user lane: you change the plugin's own text, judge the change as an experiment, and send
it upstream as a PR. It needs no code of its own: the `plugin_repo` profile key already lets an
installed copy calibrate plugin text through a checkout.

1. Fork the plugin's repository on GitHub, then clone your fork.
2. Set `plugin_repo` in your profile to the plugin folder inside the clone,
   `<clone>/plugins/anomaly`.
3. Install the plugin from your fork. Install fixes the marketplace name (`anomaly-local`), so
   first remove any copy of the plugin you installed before, and its marketplace. Then run the
   commands of Install with the clone's path as the marketplace path.
4. Calibrate as usual. A target that is part of this plugin needs `calibrate declare --approved`,
   given only after your explicit yes. Make the change in the clone, commit it there, and record
   it with `calibrate fix --ref <commit>`.
5. Send the change upstream: push it to your fork and open a PR to the plugin's repository.

With a checkout, `calibrate plan` marks no fix home and offers no upstream report, and
`upstream defect` and `upstream tuning` refuse (see Upstream reports): a fork sends its fixes
through a PR, not an issue. The digest checks of plugin skills (Needs rework, Unused plugin
skills) read the clone's history.

## Tickets

The `ticket` commands read and edit the ticket files of a work unit
(`.anomaly/<work-unit>/tickets/NN-<slug>.md`, or one file in `.anomaly/adhoc/`; see ADR-0011).
They are the only writer of ticket lines, so a session that cannot write under the main checkout can still record
state. They need no home and no profile. A `<ticket>` is its file path or, in every action but
`adhoc` and in `check pre-merge`, `<unit folder>/NN`: the one `tickets/NN-*.md` file of that folder
(`ticket.resolve_reference`). An argument that names an existing file is used as given. No
matching file is an `anomaly:` line naming the folder and `NN`, and two or more are one naming each
file; both exit 2.

```
python plugins/anomaly/scripts/anomaly.py ticket show       <ticket>
python plugins/anomaly/scripts/anomaly.py ticket gate       <ticket>
python plugins/anomaly/scripts/anomaly.py ticket set-status <ticket> <status>
python plugins/anomaly/scripts/anomaly.py ticket open       <ticket> <items>
python plugins/anomaly/scripts/anomaly.py ticket result     <ticket> --branch <branch> [--merge <ref>] [--open <items>] [--ac AC-n ...] [--suites <n>] [--type-checks <n>] [--reviewer-passes <n>] [--high <n>] [--fix-rounds <n>] [--changed-lines <n>] [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py ticket reviewed   <ticket> <sha> [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py ticket verified   <ticket> <sha> [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py ticket red        <ticket> <sha> <test path>... [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py ticket red        <ticket> --changed <reason>
python plugins/anomaly/scripts/anomaly.py ticket proof      <ticket> look <report path> | look --wave <n> | measure '<command>' '<value>'
python plugins/anomaly/scripts/anomaly.py ticket adhoc      <task text> | --from <draft> [--slug <slug>] [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py ticket amend      <file> [--after AC-n|D-n] '<text>'...
```

- A state line is plain (`Status: done`) or bold (`**Status:** done`); both are read, `Blocked
  by:` and `Model:` included. An edit changes only the lines it names, in the shape each line already has;
  every other byte stays, line endings and a missing final newline included. A line that is not
  there yet is added as a plain line after the nearest line that comes before it in the order
  `Status`, `Metrics`, `Reviewed`, `Verified`, `Red`, `Red-changed`, `Proof`, `Result`. Lines inside a
  fenced code block (three backticks or tildes) are examples and are never read or changed. A
  byte order mark at the start of a file does not hide the first line, and stays on write. Every
  action that writes a state line refuses a file with no `Status:` line: it is not a ticket (a wrong path).
- `ticket show` prints the state lines that exist (`Status`, `Blocked by`, `Covers`, the key line
  (under the name it has in the ticket), `Tests`, `Model` (always printed, as `Model: implement` when
  the ticket has no line), `Repro`, `Base` (the integration branch, which `build` reads here), `Reviewed`, `Verified`, `Red`, `Red-changed`, `Proof`) and a `warning:` line when
  the ticket has no `Blocked by:` line or its value is not only two-digit ticket numbers (see
  `ticket gate`).
- `ticket gate` exits 1 for a ticket that waits (`ticket.waits`, the rule `frontier` uses): only a
  `ready-for-agent` ticket starts, an `in-progress` one (a resume) passes, and any other status waits,
  whatever its blockers are. It prints `<status>, waits for a person` for `ready-for-human`,
  `needs-info` and `wontfix`, and `status <x> is not ready-for-agent` for any other (a typo, no `Status:` line).
  It looks up each blocker as `<NN>-*.md` beside the ticket and exits 0 only when
  all have `Status: done`. Otherwise it prints one `blocked by <NN>: <status> (<file>)` line for
  each blocker that is not done (a missing file counts as not done) and exits 1. `None` and
  titles in parentheses are not blockers. A ticket with no `Blocked by:` line gets the same
  `warning:` line and passes. A `Blocked by:` value that is not `None` and holds no two-digit
  ticket number, or holds a number outside the parentheses that is not two digits (`101`,
  `1, 3`, `02, 101`, `soon`, blank), prints a `warning:` line and exits 1; `ticket show` prints
  the same warning. Exit 2 is kept for real errors (a missing file, a bad option, a ticket path
  of `-`, which is refused because it would read standard input).
- `ticket set-status` rewrites `Status:`. For `in-progress` it also writes
  `Metrics: started <date time>` from the clock; a ticket that already has a start time keeps it
  (a resumed ticket).
- `ticket open` rewrites only the `Open:` items of a done ticket's `Result:` line (the branch and the
  merge stay); a ticket that is not done is refused. `conduct`'s finish fix branch runs it for each
  ticket whose items it fixed, so `mr body` lists only what is still open. An item the finish itself
  leaves open goes to `finish.md` through `mr finish`, not to a ticket.
- `ticket result` closes a merged ticket: it ticks the ACs it names with `--ac` (default: those
  on `Covers:`), writes `Status: done`, `Result: <branch> · <merge sha> · Open: <items>` and
  `Metrics: started <t> · merged <t> · full suites <n> · type-checks <n> · reviewer passes <n> ·
  High <n> · fix rounds <n> · changed lines <n>`. It computes what it can: the start time is the
  one `set-status` wrote, the merge time is now, the merge sha is the full id of `HEAD` of the
  repository unless `--merge` names it (any commit ref, such as `HEAD`, a branch or a short id,
  resolved through git in `--repo` or the working folder's repository and written as the full
  id; a name that is no commit is refused), and the changed lines are the lines added plus
  deleted by that merge against its first parent. The counts only the caller knows (`--suites`,
  `--type-checks`, `--reviewer-passes`, `--high`, `--fix-rounds`) are left out of `Metrics:` unless
  given (a count that is not passed is not written as 0; one passed as `0` is written), and the
  open items are `none`. A ticket with no start time (no `Metrics: started` line) gets
  `started unknown`, not the merge time, and the command prints `warning: no start time` on
  standard output and still exits 0. `ticket set-status ... in-progress` on a ticket closed with
  `started unknown` replaces only that part and keeps the counts. Nothing is written when an AC named with `--ac` has no
  checkbox line. A ticket closed before these fields existed (every count, no `fix rounds`) still
  reads as before.
- `ticket reviewed` and `ticket verified` add or replace one `Reviewed: <sha>` or
  `Verified: <sha>` line. A ticket without them reads as before. The sha must name a commit in
  `--repo` (else the working folder), else the command exits 2 and the ticket stays as it was; a
  short id is written as the full 40-character one.
- `ticket red` records the red step: `Red: <sha> · <test path>`, with one ` · <test path>` more for each
  further test file of the red commit; `check pre-merge` checks each one (a second call replaces it). The
  sha follows the same rule as for `ticket reviewed` (a commit of `--repo`, written in full).
  A later change to that test file needs `ticket red <ticket> --changed <reason>`, which adds
  one more `Red-changed: <reason>` line (earlier reasons stay; it ignores `--repo`). A reason
  covers only the edits after the red commit it was written for, so the first `Red:` line (a note
  written for "no `Red:` line" ends when the red commit arrives) and a different sha remove the
  earlier `Red-changed:` lines; the same sha again (a short id and a full id of one commit are the
  same, in either order) keeps them.
- `ticket proof` records the proof of a `look` or `measure` AC, which a red step cannot give (ADR-0029):
  `Proof: look <report path>` (the `ui_check` report), `Proof: measure <command> = <value>`, or
  `Proof: look wave <n>` with `--wave <n>` (a look proof that waits for the wave's `ui_check`). A ticket
  holds one `Proof:` line per kind: a second call of a kind replaces it, so a report path replaces the
  wave line. Any kind other than `look` and `measure` is refused, naming both, and the ticket stays as it was.
  The report path, the command and the value each pass the privacy check of `ticket amend` (no email address,
  credential or opaque token); a refused one leaves the ticket as it was.
- `ticket adhoc` writes `.anomaly/adhoc/<date>-<slug>.md` under the top folder of the main
  checkout of the repository that holds `--repo` (else the working folder); a `--repo` that is a
  subfolder still gives the top folder, and a folder outside git is used as it is. Run in a linked
  worktree, it writes under the main checkout's `.anomaly/adhoc/`, not the worktree's. Git-exclude
  `.anomaly/` in each repository that uses it. The date is today's; the slug comes from the task
  (lowercase words, at most 40 characters) unless `--slug` gives it (also at most 40, so the file
  name without `.md` stays a valid work-unit key for `worklog add`). The file holds the task,
  `Covers: AC-1`, `Blocked by: None`, `Status: ready-for-agent` and one AC; it has no key line.
  The AC-1 line holds the whole task text; only the title line is cut short.
  The task is put on one line, so its text cannot add a state line. It prints the path and never
  overwrites a file. Every other `ticket` action takes this file like any other ticket.
  `--from <draft>` replaces the task text (the two are exclusive): the draft is a light-path ticket
  a skill wrote (title, `Covers:`, `Blocked by: none`, `Status: ready-for-agent`, `Tests:`,
  `Repro: <command>`, an AC, a `## Hypotheses` section of 3 to 5 numbered lines that each say
  `confirmed` or `refuted` and `probe`). A draft with a line or the section missing, one that names a blocker,
  or one whose `Model:` is empty or not `implement` or `implement_wide` (the `check slice` rule) is refused with each problem named and nothing is written; a valid one is written unchanged, a
  key line kept and none added. A `Repro:` that holds `;`, `&&`, `||`, `|`, `>` or `<` gets a
  `warning:` on stderr (it should be one plain command) and is still written. The slug comes from
  the title unless `--slug` gives it.
- `ticket amend` writes one dated `Amended <YYYY-MM-DD>: <text>` line, so a change to a ticket or a
  planning file needs no hand edit. The date is today's, from the CLI clock. Without `--after` the
  line goes at the end of the file (a ticket, or any markdown file). With `--after AC-n` (in
  `stories.md`, or a ticket's checkbox line `- [ ] AC-n:` or `- [x] AC-n:`, each also with a
  proof-kind tag such as `- [ ] AC-n [look]:`) or `--after D-n` (in
  `decisions.md`) it goes right below that list item, and below the `Amended` lines already under
  it, so the dated lines stay in order; it is indented like those lines, else by two spaces under a
  `D-n` and not at all under an `AC-n`. An id matches whole (`AC-1` is not the line of `AC-10`),
  and the first match outside a fenced code block is used. The text must be one line and pass the
  privacy check (no email address, credential, URL with a query, pasted program output or long
  opaque identifier). It has no length limit, because real `Amended` lines are long. An id that is
  not in the file, an id that is no `AC-n` or `D-n`, or a text that fails a check is an error
  (exit 2) and the file is left byte for byte as it was. This action does not need a `Status:` line.
- `ticket amend` with several texts writes one `Amended` line per text, in the given order; with
  `--after`, each goes below the one before it. Every text is checked before the one write, so one
  refused text writes none, and the error names it as `note <n>` (`run_amend` in
  `anomaly_loop/ticket.py`).

## Frontier

`frontier` reads the tickets of one work unit and says which of them can start now. It needs no home
and no profile; the work unit is named by its folder.

```
python plugins/anomaly/scripts/anomaly.py frontier <work unit folder>
```

- It reads the numbered ticket files (`NN-*.md`) of `tickets/` and decides "every blocker is done"
  with the rule `ticket gate` uses (`ticket.unfinished_blockers` and `ticket.is_blocked`), so a
  blocker that is not `done` and an unreadable `Blocked by:` value (for example `TBD`) make a ticket
  blocked in both commands. A blocker with no ticket file is also not
  done, but `frontier` reports it as an error (see below).
- A **startable** ticket has `Status: ready-for-agent` (an allow list: nothing else starts) and
  every blocker `done`. It is one
  line, `<ticket>: <status>`, in ticket order. An `in-progress` ticket is one line too, `<ticket>: in
  progress`; it is neither startable nor blocked, so a ticket that waits for it is not printed while
  another ticket is startable. A `Blocked by:` of `none` or `None` is no blocker.
- A ticket that is not `done`, not `in-progress` and not `ready-for-agent` **waits**, whatever its
  blockers are (`ticket.waits`, the rule `ticket gate` uses). It always gets one line:
  `<ticket>: <status>, waits for a person` for `ready-for-human`, `needs-info` and `wontfix`, and
  `<ticket>: status <x> is not ready-for-agent` for any other status (a typo, no `Status:` line). It is
  neither startable nor blocked. A unit whose open tickets all wait prints those lines and exits 0
  with nothing startable. `conduct status` counts such a ticket as open.
- With no startable ticket, `frontier` prints each in-progress ticket and each blocked ticket with
  its unfinished blockers (`<ticket>: blocked by <NN> (<status>)`). It exits 1 only when nothing is
  in progress and at least one open ticket is blocked; while a ticket is in progress it exits 0, so
  `conduct` can offer to resume it. With every ticket `done` it prints one line that says the unit
  is finished and exits 0. A work unit with no ticket file is an error (exit 2).
- A ticket that is not `done` and has no `Blocked by:` line, or names a blocker number with no
  ticket file, is an error: one `anomaly:` line names each such ticket, nothing else is printed, and
  the exit code is 2.
- After the ticket lines, one `warning:` line names each AC of the unit's AC file that no ticket's
  `Covers:` names. The file is `stories.md` (ADR-0011); the AC lines are read as `check stories`
  reads them (`- AC-n:` or `- AC-n [<proof kind>]:`), and the uncovered ACs are found by the same
  function as in `check slice`. A unit with no `stories.md` gets one `warning:` line, not an error.

## Wave report

`conduct status` prints the **wave report**: where a work unit stands after a wave of tickets, in
five lines. It reads the tickets of the unit like `frontier` and the cost like `worklog report`, and
writes nothing.

```
python plugins/anomaly/scripts/anomaly.py conduct status <work unit folder> [--home <dir>]
```

```
done: 1
failed: 1 (02-bravo)
open: 2 (03-charlie, 04-delta)
next: 03-charlie
cost: weighted tokens 3,000, weighted tokens per merged ticket 1,000, minutes per merged ticket 40.0, list-price dollars per merged ticket 2.50 (1 of 3 sessions without a price), elapsed minutes per merged ticket 35.0
```

- The lines come in this order, and the label opens each line. The three counts split the tickets:
  `done` is the tickets with `Status: done`; `failed` is the tickets that are `in-progress` with no
  `Result:` line (a run that stopped without a merge); `open` is every other ticket, which means
  startable, blocked, and `in-progress` with a `Result:` line. `failed` and `open` give the ticket
  names after the count. An empty group says `0` and no names.
- `next` is the startable tickets, as `frontier` finds them (the `start` entries of
  `frontier.classify`), in ticket order, and `none` when nothing can start. It names tickets only:
  the `warning:` lines and the finished line of `frontier` are not part of it.
- `cost` is the cost line of `worklog report` for the unit, built by the one function both commands
  call (`worklog.cost_line`). The work-unit key is the name of the folder, as in `worklog add`,
  and `--home` is read as in `worklog report`. A unit with no work-unit line is an error of
  `worklog report`, so it is one here too. Its merged tickets come from the `build` lines of the
  work log, not from `Status:`, so `done` and the merged tickets of the cost line can differ.
- When `--home` is an unfilled placeholder, the CLI prints one `home:` notice line before the five
  lines (the same notice every command prints, except `measure --quiet`, which hides it, and
  `progress`, which puts it in its `warnings`). Read the lines by
  their label, not by position.
- The rule for tickets is `frontier`'s: a ticket that is not `done` and has no `Blocked by:` line,
  or names a blocker with no ticket file, is an error. One `anomaly:` line names each such ticket,
  nothing else is printed, and the exit code is 2.

## Next step

`conduct next` prints the next step of a work unit as one JSON object on one line: the automatic
choices of conduct, decided in code instead of prose
([ADR-0035](adr/0035-user-stops-decided-by-conduct-next.md)). It reads the tickets like `frontier`, the
unit's `seams.md`, `log.md` and `mr.md`, the user stops of `ports` and the tip of the branch on the
`Ready:` line, and writes nothing. The JSON is `json.dumps` with its default arguments: one line, with
ASCII escapes. `--json` is required; it is the only form.

```
python plugins/anomaly/scripts/anomaly.py conduct next <work unit folder> --json [--context <k>] [--home <dir>]
```

- `--context <k>` is the tokens of context in use, as the model estimates them. It is a whole number
  of 0 or more; with none, the context stop does not apply. At the limit `CONTEXT_LIMIT` of
  `plugins/anomaly/anomaly_loop/conduct.py` or more the action is `fresh_session`, whatever the
  tickets say; below it, it is the action of the unit's state. With no `--context`, the action is
  `fresh_session` with `at` when the unit's newest `log.md` line is the `conduct` line
  `fresh session`, which conduct writes before its fresh-session card; with `--context` that line
  counts for nothing.
- Every object has `schema` (`1`, as `progress`) and `action`; the other keys depend on the action,
  and `reason` is there for every one:

  | action | keys after `schema` and `action` | when |
  |---|---|---|
  | `wave` | `reason`, `mode`, `tickets` | tickets can start |
  | `fresh_session` | `reason`; `at` (the time of the line) for the `log.md` line | `--context` is at the limit or more, or with no `--context` the newest `log.md` line is the `conduct` line `fresh session` |
  | `ask_user` | `stop`, `reason` (`mode` and `tickets` too for the stop `parallel_pick`; `ready` (`stale`) for the stop `frontier` when only tickets that wait for a person are left, `mr.md` has no `Merged:` line equal to its `Ready:` line and the `Ready:` line's sha is not the tip of its branch) | a stop is set to `ask`, a ticket is in progress, or no ticket can start |
  | `finish` | `reason`; `ready` (`stale`) when the `Ready:` line's sha is not the tip of its branch | every ticket is done, and `mr.md` has no `Merged:` line equal to its `Ready:` line and holds no `Ready:` line whose sha is the tip of its branch |
  | `done` | `reason` | every ticket is done or waits for a person, and `mr.md` has a `Merged:` line (`mr cleanup`) equal to its `Ready:` line (a reopened unit's new `Ready:` value is read through the tip), or its `Ready: <sha> <branch>` line (`mr ready`, also with no MR to mark ready) names the tip of that branch |

- `schema` is `1` and a reader checks it first. A change only adds fields, at the end. A rename or a
  removal of a field raises `schema`. A test pins the keys of each action, as it does for `progress`.
- `clear_rule` (`missing`) is the last key of every action's object when no allow rule of the
  repo's local settings file `.claude/settings.local.json` matches `mcp__ccd_session_mgmt__clear_session`,
  the tool the pilot clears a session with (`conduct.clear_rule`); with a matching rule the key is not
  there. The repo is the folder that holds the unit's `.anomaly/` folder (`progress.start_folder`).
  A rule matches as `scans.allows_mcp_tool` reads it: the tool name, the server name
  `mcp__ccd_session_mgmt`, or a pattern with `*` after the literal prefix `mcp__ccd_session_mgmt__`
  that matches the whole tool name; a glob with no literal server prefix, such as `mcp__*` or `*`,
  matches nothing. Only the `permissions.allow` list of that one file is read (`scans.local_allow_rules`):
  no other settings file and no deny rule; a missing, unreadable or non-JSON file has no allow rule.
  The pilot reads the key at its start (see The pilot skill).
- The action comes from the first rule that holds, in this order: the context at the limit or more,
  or with no `--context` the `fresh session` line; a
  ticket in progress (`ask_user`, `stop` is `in_progress`, and `reason` names every such ticket:
  confirm that no other session runs it, then resume it); no ticket left to do (`done` when `mr.md`
  has a `Merged:` line, which `mr cleanup` writes for a merged MR and which comes before the `Ready:`
  check, so a deleted branch is not stale; else `done` when the
  local tip `refs/heads/<branch>` of the branch on the `Ready:` line equals its sha, else `finish`:
  the tip moved, the branch is missing or there is no line; a moved tip or a missing branch adds
  `ready: stale`, and a line with a sha but no branch is no line, as `mr.ready_of` reads it); every
  ticket left waiting for a person (`ready-for-human`, `needs-info`, `wontfix`) with that line on
  its tip (`done`; with the line off its tip, the frontier question below adds `ready: stale`). With no MR to mark ready (the `mr` port on its core default, or no `origin`),
  ship's ready step still runs `mr ready`, which writes the `Ready:` line alone, so `done` comes
  only after ship there too. No ticket that can start, which is a blocked or waiting frontier
  (`ask_user`, `stop` is `frontier`, and `reason` holds the `frontier` lines); else `wave`.
- `wave` lists the startable tickets (the `start` entries of `frontier.classify`) in ticket order, as
  `tickets`: one `{ticket, pick, reason}` each, `ticket` being the `NN-slug` stem. `mode` is
  `parallel` or `sequential`. The tickets are taken in order: a ticket is `par` when it names a
  touched path and clashes with no ticket already `par` (the rule of `PARALLEL.md`: no path shared
  with another `par` ticket, no seam owner edited by two of them). Any other ticket is `seq`, and its
  `reason` names the clash or says it lists no touched path. The wave is `parallel` only with two or
  more `par` tickets; with fewer, every ticket is `seq` and `mode` is `sequential`. This is the
  checklist's pick rule, and conduct runs the `par` and `seq` picks as given:
  there is no size rule ([ADR-0038](adr/0038-conduct-follows-the-parallel-picks-of-conduct-next.md)).
- A ticket's touched paths are the file paths of its `Touches:` line (`ticket.touched_paths`): a word
  outside brackets that looks like a file (`seams.looks_like_file`: a `/`, or a lowercase extension, as in `a.py`,
  `main.c` or `.gitignore`; not `e.g` or `v1.2`), or a backticked word that starts with a capital (`Makefile`). A bracketed note is never read for paths. The seam rule is per `seams.md`
  line: two tickets clash when each touches an owner file of one line, the same file or two. Two
  touched paths are shared, and a touched path is an owner, by `conduct.same_path`, in either order: equal, one the `/`-bounded end of the other (`loop/ports.py`, `plugins/x/loop/ports.py`), or a folder and a path under it. The reason names the seam, the file the ticket touches and
  the other ticket. The ledger lines are read with the `seams` readers.
- A stop set to `ask` turns its automatic choice into `ask_user` with `stop` naming it: `context_stop`
  turns the `fresh_session` of `--context` into the question (not that of the `log.md` line, written
  after the choice), and `parallel_pick` turns a `parallel` wave into it (a
  `sequential` wave has nothing to pick); that question keeps the wave's `mode` and `tickets`, so
  conduct can show the checklist. The names, the defaults and the check of the values belong to
  `ports` (`Resolution.user_stops`, `ports.checked`); the profile mistake that `ports` refuses is
  refused here too: one `anomaly:` line, exit 2, nothing printed.
- An unknown unit folder, a `--context` that is not a whole number of 0 or more, and a ticket that
  `frontier` reports as an error (see Frontier) end the command with one `anomaly:` line and exit 2.
- When `--home` is an unfilled placeholder, the `home:` notice goes to standard error, so standard
  output stays one JSON line.

## Progress

`progress --json` prints where one work unit stands as one JSON object on one line, for a UI to
draw ([ADR-0025](adr/0025-progress-prints-a-versioned-json-report.md)). It reads local files only,
writes nothing and sends nothing off the machine. The JSON is `json.dumps` with its default
arguments: one line, with ASCII escapes. `--json` is required; it is the only form.

```
python plugins/anomaly/scripts/anomaly.py progress  --json [--unit <name>] [--repo <dir>] [--home <dir>]
```

- The unit is the folder `.anomaly/<name>/` of the main checkout of the repository that holds
  `--repo` (default: the current folder), so a worktree reads the units of the main checkout; in no
  repository it is that folder itself. A `--repo` inside an `.anomaly/` folder starts from the
  folder that holds it. The `adhoc` folder is never a unit, also not with `--unit`.
- `--unit <name>` names the folder. Without it the unit is picked in this order, and `picked_by`
  says which rule won (`pick_unit`): a unit with a ticket whose `Base:` equals the current branch
  (`branch`); else the unit whose name, put in place of `<slug>` in the `branch` port pattern,
  equals the current branch, only when `<slug>` is the one placeholder of that pattern (`branch`);
  else the unfinished unit with the newest `log.md` line (`newest-log`). A unit with no ticket, or
  a ticket that is not `done` or cannot be loaded or classified, is unfinished. When several units
  match the branch, the one with the newest `log.md` line is picked and a warning names the others.
  The `newest-log` rule never picks a unit with no `log.md` line, such as one at the interview
  stage; `--unit`, or a branch that matches its name through the `branch` pattern, does.
- Every case exits 0 with the JSON, and a problem is a text in `warnings`. Only bad arguments
  (a missing `--json`, an unknown option) exit 2, as one `anomaly:` line on stderr.
- Every string in the JSON is raw text from local files (a ticket title, a reason, a warning, the
  `mr.md` link). A reader escapes it before it draws it, and opens `mr.link` only when it is an
  `http://` or `https://` link.
- The command follows symlinks: a unit folder, a `log.md` or a ticket file that is a symlink is
  read through it. A ticket file, or a `work-units.jsonl` or `metrics.jsonl` in home, that is a
  named pipe (FIFO) is opened like a file, so the read waits for a writer and blocks a UI that
  polls the command.

### Fields of schema 1

The keys come in this order. `schema` is first, so a reader checks it before it reads the rest.

- `schema`: the number `1`.
- `unit`: the unit name, the folder name under `.anomaly/`. It is null when no unit is found (see
  below).
- `picked_by`: `unit-option` (`--unit`), `branch` or `newest-log`.
- `stage`: `{"name", "ended"}` of the work-unit line of the unit with the newest `ended` time (a
  tie: the later line in `work-units.jsonl`). A line whose `ended` is not a time is skipped. Null
  when no line has an `ended` time, when the unit has no work-unit line, or when `work-units.jsonl`
  or `metrics.jsonl` is not UTF-8.
- `wave`: the number of `log.md` lines of the unit with stage `conduct` whose text starts with
  `wave `. It is 0 when the unit has no `log.md` or when it cannot be read.
- `counts`: `{"done", "failed", "open"}`, three numbers from `conduct.wave_counts`, the counts of
  `conduct status` (see Wave report). `failed` keeps that meaning: a ticket that is `in-progress`
  with no `Result:` line. A ticket that is left out of `tickets` is in no count.
- `next`: the startable tickets as a list of `NN-slug`, in ticket order, from the same function.
  Empty when nothing can start.
- `tickets`: one object per ticket, in ticket order (see below). A ticket that cannot be loaded, or
  that `frontier` would reject (no `Blocked by:` line, a blocker with no ticket file), is left out
  and a warning names it. A unit with no `tickets/` folder has an empty list.
- `mr`: `{"link", "reviewed", "verified"}`, the values of the `MR:`, `Reviewed:` and `Verified:`
  lines of `mr.md`. Each is null when its line is absent or has no value. `mr` itself is null when
  `mr.md` cannot be read; a unit with no `mr.md` gives the object with three nulls.
- `cost`: `{"weighted_tokens", "merged", "build_minutes"}` of `worklog.read_report`, the numbers
  behind `worklog report`: the weighted tokens of the measured sessions of the unit (a float, such
  as `3000.0`), the number of merged tickets, and the minutes of all its `build` lines (a line
  without both times adds 0). Null when the unit has no work-unit line, or when `work-units.jsonl`
  or `metrics.jsonl` is not UTF-8.
- `warnings`: a list of texts, empty when all is well. Each of these gets one text:
  - a ticket that cannot be loaded or classified, which is left out;
  - a file that cannot be read: `log.md`, `mr.md`, a ticket or `log.md` that the unit pick reads
    (the pick leaves it out), or the override file the `branch` port reads, or a git failure naming it;
  - a `work-units.jsonl` or `metrics.jsonl` that is not UTF-8 (one that cannot be opened reads as
    missing, not as a warning);
  - several units that match the branch: one text names the units not picked.

  An unfilled `--home` placeholder notice is the first text, because the JSON is all that goes to
  standard output.

A ticket object has these keys, in this order:

- `slug`: the file name without `.md`, `NN-slug`.
- `title`: the number-and-title heading of the ticket, else its first heading, else the `slug`.
- `status`: the word of the `Status:` line; `unknown` when there is no readable line.
- `blocked_by`: the blocker numbers (`NN`) as a list; empty for `none`.
- `kind`: `done` for a `done` ticket, else the `frontier` kind of the ticket: `start`, `running`,
  `blocked` or `waiting`.
- `reason`: the `frontier` line of the ticket without its `<NN-slug>: ` prefix, for example
  `blocked by 01 (in-progress)`. Null when `kind` is `done`.
- `red`: true when the ticket has a `Red:` line with a value, else false.
- `reviewed`: true when the ticket has a `Reviewed:` line with a value, else false.
- `verified`: true when the ticket has a `Verified:` line with a value, else false.
- `build_minutes`: the minutes of the `build` lines of this ticket in `work-units.jsonl` that have
  both times, added up (`worklog.minutes_of`). Null when none has both, and when `cost` is null.
- `high`: the `High` count of the `Metrics:` line. Null when the line or the count is absent.
- `fix_rounds`: the `fix rounds` count of the same line. Null when absent.

### No unit

When no unit is found, the object holds only `schema`, `unit` (null) and `warnings`. Each of these
cases gives a warning that says why: a `--unit` value that names no unit folder (a name with no
folder, `adhoc`, `.`, `..`, a path other than `.anomaly/<name>`); no `.anomaly/` folder, or one
that cannot be listed; no unit picked; a `--repo` that is not a folder; a working folder that is
gone; a failing git call.

### Changing the schema

`schema` is `1` and a reader checks it first. A change only adds fields. A rename or a removal of a
field raises `schema`. The CLI and a UI that reads the object ship on their own schedules, so a UI
that sees a number it does not know can say so instead of drawing wrong data. A test pins the field
lists of both objects.

## MR body

`mr body` writes the body of a merge request to a file, from the files of the work and the merge
commit subjects of the branch, so the `ship` skill never writes it by hand (bodies go through files,
ADR-0007). It writes the file and prints its path; it does not create or update the MR.

```
python plugins/anomaly/scripts/anomaly.py mr body <work unit folder | ad-hoc ticket> [--draft] [--docs-gate '<text>'] [--repo <dir>] [--home <dir>]
```

- The file starts with `Title: <type>(<key>): <summary>` and a blank line, then the body in markdown
  with `## <Section>` headings. A work unit folder gives `<folder>/mr-body.md`; an ad-hoc ticket gives
  the sibling file `.anomaly/adhoc/<date>-<slug>.mr-body.md`. A ticket file outside `.anomaly/adhoc/`
  (for example a ticket of a unit) is refused, so a unit never gets a body file beside its tickets.
- **Title.** `<type>` is, for a work unit and an ad-hoc ticket alike, the part of the current
  branch name before the first `/` when that is an Angular type (`fix/widget` gives `fix`), else
  `feat`. The branch is read from the repository of `--repo`, so `mr body` needs a git repository for
  both kinds of target. `<key>` of a unit is the key line (the line the `key_line` port names for
  the `--repo` repository; `ticket.load(path, ports.key_line(home, repo))`) that every keyed ticket
  shares; when the keyed tickets have different keys it is the unit folder name. A key of
  `no-ticket` counts as no key, and a unit with no key at all gets `no-ticket`. `<summary>` is the
  first heading of the AC file or the title of the ad-hoc ticket. The summary is cut at a word so
  the whole title is under 70 characters; a summary with no word left after the cut is an error.
  The AC file is `stories.md` (ADR-0011), as in `frontier`.
- **Work unit sections.** Each is left out when it has no facts, and they come in this order. Only the
  tickets with `Status: done` count as merged.
  - Why: the `Why:` line of the AC file, its first letter a capital (the rest as written).
  - What changed: one line per merged ticket, from its title (a merge subject names only its
    branch, so it adds nothing to What changed; How to review lists each one).
  - Acceptance criteria: `n of m covered`, where m is the AC lines of the AC file and n those that a
    merged ticket's `Covers:` names (`check.uncovered_acs`, the rule `frontier` uses); the missing ids
    follow as `missing: AC-4`.
  - Still open: the `Open:` text of each merged ticket's `Result:` line, except `none`, with the ticket
    number; `ticket open` keeps that text current after a fix branch. Then each `Open:` line of
    `finish.md` (written by `mr finish`), marked `(finish)`.
  - Breaking changes: the `- Breaking:` lines of `decisions.md` and the numbered form
    `- D-n: Breaking: ...` (see `plugins/anomaly/docs/formats.md`); for the numbered form the fact stops before its
    `Why:` or `Source:`. Then each `Breaking:` line of `finish.md` that `decisions.md` does not already list.
  - Tested: the `full suites`, `type-checks`, `reviewer passes` and `High` counts of the merged tickets'
    `Metrics:` lines, summed (`ticket.metric_counts` reads them); `Docs gate: <text>` when
    `--docs-gate '<text>'` is given (one line, checked for private content); and `no CI ran` when the
    `ci` port is on its core default.
  - How to review: the line `Review the merge commits one at a time, in order:`, then one
    `- <subject>` line per merge commit on the first-parent chain of the current branch that is not
    on the base, oldest first (`mr.merge_subjects`). The base is the local ref `origin/<repo base>`
    when it exists (no fetch), else the repo base. No commit id is printed. It is left out when there
    is no such merge commit. When neither names a commit, the body is an error naming How to review and the base.
- `--draft` writes a two-line body: the Why, then `Work in progress`. With no Why, the draft is the one
  line `Work in progress`. It reads no merge commit. It works for an ad-hoc ticket too.
- **Ad-hoc ticket.** The light-path body has two sections: Why (the ticket's
  `What to build:`, with the same capital first letter) and What changed (the subjects of the commits
  on the current branch of `--repo` that are not on the repo base, oldest first, merge commits left
  out). The repo base is the one `ports` prints (`repo base`). `--docs-gate` is
  refused, since the body has no Tested section.
- The body holds no commit id, no table row and no attribution line: a hex word (the id shapes of
  `privacy.COMMIT_ID`) that has a digit and a letter a-f loses that word, a `|` becomes `/`, and a
  fact that starts with `Co-Authored-By:` or `Generated with` is dropped. A body over 2.5 KB (2560 bytes, not counting the Title line) prints one `warning:` line on
  standard error and is still written.
- Facts come only from the ticket files, the AC file, `decisions.md`, `finish.md` and the merge
  commit subjects of the branch, or, for an ad-hoc ticket, the subjects of its non-merge commits;
  the diff is never read. A `finish.md` that is a symlink or a hard link is refused, as `mr finish` refuses it.
- **Privacy.** The `Title:` line (section `title`) and every body line go through `privacy.privacy_problems` (a URL with a query string,
  an email address, a credential, pasted program output, a long opaque identifier). A problem is
  an error (exit 2) that names the section it is in, and no file is written. `mr put` runs the same
  check on the title and body of the file before any tool call, since the file can be edited by hand.

## MR

The **MR** of a work unit (a pull request on GitHub) is opened and kept by the CLI, so no skill writes a
tool call by hand. `mr put`, `ready` and `show` work on the MR; `mr reviewed` and `mr verified` record
the gate lines; `mr finish` appends the finish results to `finish.md` in the work unit folder, one
`Open:` or `Breaking:` line per item, no line twice (shape: `plugins/anomaly/docs/formats.md`); a
`finish.md` that is a symlink or a hard link is refused.

```
python plugins/anomaly/scripts/anomaly.py mr put      <work unit folder | ad-hoc ticket> [--repo <dir>] [--home <dir>]
python plugins/anomaly/scripts/anomaly.py mr ready    <work unit folder | ad-hoc ticket> [--repo <dir>] [--home <dir>]
python plugins/anomaly/scripts/anomaly.py mr show     <work unit folder | ad-hoc ticket> [--repo <dir>] [--home <dir>]
python plugins/anomaly/scripts/anomaly.py mr reviewed <work unit folder> <ref> [--repo <dir>] [--home <dir>]
python plugins/anomaly/scripts/anomaly.py mr verified <work unit folder> <ref> [--repo <dir>] [--home <dir>]
python plugins/anomaly/scripts/anomaly.py mr finish   <work unit folder> (--open '<item>' | --breaking '<item>')... [--home <dir>]
python plugins/anomaly/scripts/anomaly.py mr cleanup  [<work unit folder>] [--repo <dir>] [--home <dir>]
```

- **Adapter.** The `mr` port (profile key `mr_tool`) names the tool: `glab` or `gh`
  (`constants.MR_ADAPTERS`). Any other value is one `anomaly:` line naming the accepted ones, before any
  call. The tool runs for the project of the `origin` remote, which must be on the tool's host: `gh`
  works with `github.com` only and `glab` with `gitlab.com` only. Any other host, a self-hosted one
  too, is an error that names the host; the host is never guessed. `gh` also refuses an origin
  project that is not exactly `owner/name` (a group path such as `a/b/c` is a GitLab shape), before
  any call. `gh` is called only through
  `anomaly_loop/gh.py` and `glab` through `anomaly_loop/glab.py`, with argument lists and no shell.
  The body reaches `gh` on its standard input (`--body-file -` for `gh pr create`, `-F body=@-` for the
  REST call `gh api -X PATCH repos/<project>/pulls/<number>` that replaces a body, since `gh pr edit`
  fails on gh 2.46 with the deprecated Projects classic query) and `glab api` as one argument; a write
  is tried once, and a failed call prints the tool's message (exit 2).
  TODO(VK, revisit 2026-12-01): verify mr put, ready and show against a live gitlab.com project
- **put.** Reads the title from the first `Title:` line of the body file (`mr-body.md`, or the sibling
  `<name>.mr-body.md` of an ad-hoc ticket) and the body from the lines after the blank line that follows
  it; a missing file says to run `mr body` first. With no `MR:` line in the MR file it opens a draft MR
  from the current branch to the repo base (`ports` prints it as `repo base`) and writes the link as
  the `MR:` line. With an `MR:` line it replaces the body of that MR; the title and the draft state stay.
  It prints the link. It refuses the body file when its title or a line has a privacy problem (see MR body).
- **The MR link check.** Before `put` replaces a body and before `ready` acts, the CLI views the MR
  that the origin project has under the number of the `MR:` link. It refuses (exit 2, no change)
  when that MR has another link than the line, which is the case for a link of another project, or
  when its source branch is not the current branch. `view_mr` of both adapters returns the source
  branch (`gh`: `headRefName`, `glab`: `source_branch`). `show` only views.
- **Core default.** With the `mr` port on its core default, or a repository with no `origin`, `put`
  prints the title and the body (and a `note:` line on standard error) and calls nothing. `ready` for
  a work unit then writes the `Ready:` line alone (see The MR file), calls nothing and says so in one
  line; it refuses a detached head, which names no branch, and the repo base branch (the `base`
  line of `ports`), which is never the integration branch. `ready` for an ad-hoc ticket and `show`
  are errors then, since there is no tool to call (`mr.tool_and_project` decides this for all three).
- **ready, show.** Act on the MR of the `MR:` line; without one they say to run `mr put` first. `ready`
  takes the draft state off; for a work unit it then writes the `Ready:` line (see The MR file), and a
  failed call writes nothing. `show` prints the link, then `state: open|closed|merged|locked` (`locked`
  is glab's), with `, draft` when it is a draft.
- **The MR file.** `mr.md` in a work unit folder, or `<name>.mr.md` beside an ad-hoc ticket, holds the
  lines `MR: <link>`, `Reviewed: <sha>`, `Verified: <sha>`, `Ready: <sha> <branch>` and `Merged: <sha> <branch>`,
  in this order (`Merged:` is written by `cleanup` alone, with the value of the `Ready:` line).
  Only the CLI writes it: `put` sets the first line, `reviewed` and `verified` set the next two, `ready`
  sets `Ready:` to the full id of the current head and the current branch, the MR's source branch,
  after the MR tool marks the MR ready, or with no MR to mark ready at once (a work unit only;
  `conduct next` reads it, see Next step), and
  each action keeps the others. `<ref>` is a commit
  id, branch or tag; the file holds the full commit id, and a ref that names no commit is an error
  that writes nothing.
- **Targets.** A folder target must be a work unit folder: a folder in `.anomaly/`, not
  `.anomaly/adhoc/`; any other folder is refused. `reviewed` and `verified` take a work unit folder
  only: an ad-hoc ticket keeps its own `Reviewed:` and `Verified:` lines (`ticket reviewed`,
  `ticket verified`), so its `<name>.mr.md` holds only the `MR:` line, and the two actions refuse it
  and name those commands.
- **Open wave proof.** `verified` refuses, writing nothing, while a ticket of the unit holds an open
  `Proof: look wave <n>` line (`ticket proof --wave`), and names each such ticket; the wave's
  `ui_check` report path replaces the line first (`open_wave_proofs` in `anomaly_loop/mr.py`).
- **cleanup.** Prints one line per unit: the target, or with no target each unit folder in
  `.anomaly/` of the main checkout whose `mr.md` has a `Ready:` line or cannot be read
  (`ready_units`). Only when the MR state (`view_mr`, as `show` reads it) is `merged` and the MR's
  source branch is the branch of the `Ready:` line does it write the `Merged:` line into `mr.md`
  (`conduct next` reads it as `done` while it equals the `Ready:` line), remove the stale record of
  the worktree that holds that branch (`git worktree remove` on a worktree git lists as prunable;
  the records of other worktrees stay), then `git branch -d` on the branch, never `-D`. The guard is
  the MR state and source branch, not `-d`, which also deletes an unmerged branch while its
  remote-tracking ref exists. An open or closed MR, an MR of another source branch, no `Ready:`
  line, no `MR:` line, no local branch of that name, the `mr` port on its core default or no
  `origin` delete nothing and exit 0. A failed `worktree remove` or a refused `-d` keeps the branch,
  prints git's reason and exits 2. With no target, one unit's error (an unreadable `mr.md` too) is
  its line (exit 2) and the next unit still runs. The remote branch is left to the repository's setting that deletes head branches.
  `conduct` and `pilot` run it with no target at their start; `ship` runs it with the target when
  you say the MR is merged.

## Benchmark

Each reviewer agent has one small seeded-defect fixture under `plugins/anomaly/tests/bench/`
(`code/`, `feature/`, `security/`, and `docs/` for the docs agent). A reviewer change is judged by running the agent on the
fixture by hand and scoring what it printed with `bench score`; it needs no home and no profile.

```
python plugins/anomaly/scripts/anomaly.py bench score <defects.json> <findings> [<findings> [<findings>]]
```

A fixture folder holds `base/` (the repository before the change), `change/` (the files the
change adds or replaces; lay it over `base/` for the reviewed state) and `defects.json`. The
feature fixture has a second set in `rules/` (a ledger `brief.md`, a `SKILL.md` and its own
`defects.json`) for rules mode, and a third in `cumulative/` (its own `base/`, `change/` and
`defects.json`: a small refactor spec with two characterization checks) for cumulative mode.
`bench score` has no mode, so each set is scored by its own call. To run an agent, copy
`base/` into a new temporary git repository and commit it, copy `change/` over it and commit
again, and review that last commit.
Line numbers in `defects.json` are those of the reviewed state. No fixture file is named
`test*.py`, so `python -m unittest discover` never runs them. The security fixture plants no
credential, key, token or password value.

Run the bench from the branch build: set `CLAUDE_CODE_PLUGIN_DIRS` to the worktree's
`plugins/anomaly` when you start the session, so the reviewer agents run live instead of
emulated. Turn the installed `anomaly@anomaly-local` off for that session, so its agents cannot
stand in for the branch build.

```
CLAUDE_CODE_PLUGIN_DIRS=<worktree>/plugins/anomaly claude --settings '{"enabledPlugins":{"anomaly@anomaly-local":false}}'
```

`defects.json` is a JSON object with `fixture` (a name), `defects` and `decoys`. A defect has an
`id`, a `min_severity` (`Blocker`, `High` or `Medium`) and `places`
(`{"file": <path>, "lines": [first, last]}`), a `rule` id, or both. It may have `category` (an
OWASP Top 10 2021 label such as `A03`, or a list of labels when more than one is right; the
security fixture) and `unverified: true` (found only
by a finding marked unverified; the feature fixture's F-D8). A decoy is correct code that looks
wrong: an `id` and `places` or a `rule`. Planted defects: code 10 (3 decoys; D9, a new check
that repeats an existing one, and D10, a check deleted with no cover, plant the test rules),
feature 8 (3 decoys), 5 in rules mode (2 decoys) and 1 in cumulative mode (F-D9, a
characterization check that mocks internals; 1 decoy), security 10 (3 decoys), docs 2 (1 decoy, an ADR claim the code still holds).

Each findings file is the text of one run. A finding is one line in the shape every reviewer agent prints:

```
- [<Blocker|High|Medium|Low|Nit>] <path>:<line> — <problem> — fix: <fix> — <observed|unverified>
```

The dashes are em dashes (U+2014), and the line splits at the last ` — fix: `. Text after the
state word (`— unverified (not run)`, with no em dash in it) is ignored; the agents still end the
line with the state word. Other lines (headings, "fine" lines, tables, a bullet such as
`- [Done] ...` or `- [README](...)`) are ignored. A line that starts like a finding (a bullet,
`*`, `+`, `1.` or `- **`, then a severity word in brackets, in any case) but has another shape
stops the command with its file and line number, so a broken line cannot count as a miss. A file of `-` is read from standard input.

- A finding matches a defect when its path is the planted file (a longer path that ends with it
  also fits; backslashes and a leading `./` are normalized) and its line is within the planted
  range plus or minus 3, or when its problem or fix text quotes the defect's `rule` id as a whole
  word (rules mode).
- A defect is **found** when a Medium or higher finding matches it (for an `unverified` defect,
  one marked unverified), and found **at min severity** when such a finding is at least the
  defect's `min_severity`. **Missed** is every other defect.
- A Blocker or High that matches no planted defect is a **false High**; a hit on a decoy counts
  and is named in the run's output.
- **Category right** (only when defects carry a `category`) counts the found defects whose
  matching finding names one of the defect's labels. The label is the first one in the finding's
  problem text, written `A03`, `OWASP-A03`, `A03:2021` or `A03-Injection` (a one-digit form
  needs the prefix or the suffix: `OWASP-A3`, `A3:2021`; a bare `A1` is no label), or the public
  category name alone (`Injection`, `Broken Access Control`, ...), whichever stands first.
- Give one to three findings files, one for each run. The output has one line for each run, then
  the median of each number over the runs (the mean of the two for two runs). Pass bars are
  not printed; they belong to the agent's own acceptance criteria (see Reviewer agents).

### Facts bench

`plugins/anomaly/tests/bench/facts/` is a fixture for a reader agent, not a reviewer: a small
repository under `base/` (a job queue in `jobs/`, and `docs/design.md` with a stale claim) and
`facts.json`. The agent answers three questions by reading `base/` only, and the questions need
judgment, not a search: a 3-file call chain (which function in each file carries a command from
the entry point to the write), a moved claim (the design notes cite a place that no longer holds
the check; where is it now) and the callers of one function that can pass `None` (some look the
same but cannot).

```
python plugins/anomaly/scripts/anomaly.py bench facts <facts.json> <answers> [<answers> [<answers>]]
```

`facts.json` is a JSON object with `fixture` (a name), `questions` (`id`, `kind` of `call-chain`,
`moved-claim` or `none-callers`, and the `ask` text), `facts` and `decoys`. An expected fact has an
`id`, the `question` it answers and `places`, written as in `defects.json`, with the file as
`base/` has it. A decoy has the same keys and is a plausible wrong answer, such as the place the
stale claim cites. The fixture holds 3 questions, 6 expected facts and 5 decoys.

Each answers file is the text of one run. An answer is one line, with an em dash (U+2014) after the
place:

```
- <path>:<line> — <fact>
```

The path is bare and the line is one number (no backticks, no range, no bold), and a line names
only a place that is an answer: a place the reader rejects, or quotes as context, goes in prose.
Every other line is prose and is ignored; empty text, or text of blanks only, is refused. A bullet
that holds a `<path>:<digits>` place and an em dash but has another shape (a backticked path, a
line range, bold) is refused, with the file and line number, as `bench score` refuses a broken
finding line. The finding-line parser is not used. An answer matches an item by the same rule as a finding matches a
defect: the planted file and a line within the planted range plus or minus 3. An expected fact is
**found** when an answer matches it; a decoy is **hit** when an answer matches it, and each hit is
named. The output has one line for each run (the facts found, the facts missed and the decoys hit,
each with its ids), then the median over the runs of the found and decoy-hit counts. Give one to
three answers files.

Pass bar for the `explore` role: three runs on haiku and three on sonnet. Haiku passes when its
median found count is at least sonnet's and no haiku run hits a decoy. Then `explore` defaults to
haiku; else `explore` stays sonnet (a find-and-quote `anomaly:lookup` agent is left for later). Before
the medians are compared, check that each run produced answer lines: a run whose answers all
failed to parse also shows found 0. The bar is not printed by the command.

Scores, 2026-10-10: three runs each, headless `claude -p --agent anomaly:facts` (the real agent,
with Read, Grep and Glob), each run on its own copy of `base/`. The first bench, with Read-only
general-purpose subagents, passed haiku and was replaced by this run.

| Model | Found, per run | Median found | Decoys hit, per run | Median hit |
|---|---|---|---|---|
| haiku | refused, 6, 4 of 6 | 5 (2 parsed runs) | –, 0, 0 | 0 |
| sonnet | 6, 6, 6 of 6 | 6 | 2, 0, 2 | 2 |

Haiku fails the bar: its median found count, 5, is below sonnet's, 6. Its first run was refused by
`bench facts`: it wrote 4 rejected call sites as answer-shaped bullets with backticked paths. So
`explore` stays sonnet, `anomaly:facts` is the only facts agent, and `anomaly:lookup` is left for a
later unit. The sonnet decoy hits are X4 and X5, rejected call sites in answer lines.

### Replay bench

`bench replay` runs a frozen set of tickets once, headless, under a pinned plugin snapshot, and
records the run; with a second snapshot it runs an A/B replay and prints the result. The frozen
tickets, the snapshots and the bench home stay outside this repository.

```
python plugins/anomaly/scripts/anomaly.py bench replay <config.json>
```

The config is a JSON object with every key of `REPLAY_FIELDS` (`anomaly_loop/bench.py`):

- `source`: the root folder of the source git repository; `start`: the commit the run starts from.
- `unit`: the work unit's name (lowercase words joined by `-`); `tickets`: the ticket files to copy.
- `snapshot`: the plugin folder `claude` loads; `snapshot_commit`: its plugin commit, a lowercase hex
  commit id.
- `home`: the bench home; `prompt`: the text `claude -p` gets; `max_budget_usd`: a number above 0.
- `hidden_tests`: repository-relative paths of files `test_commit` holds; `test_command`: the command,
  as a list of words, that runs them.

A missing key, an invalid value, or a home whose resolved user stops (see User stops) are not all
`auto`, or whose `user_stops` key has a problem, is refused with the key or the stop named, before
any repository is made. The command then:

1. makes a scratch repository on branch `SCRATCH_BRANCH` in a new temporary folder; its one
   commit is a `git archive` of `start`, with no remote, branch or tag of the source, made with
   `SCRATCH_CONFIG` and `core.hooksPath` at a new empty temporary folder, removed after the
   commit, so no hook of your git configuration or of the new repository runs on it; it writes an
   empty `.anomaly/<unit>/seams.md`, uncommitted, so no ledger of the frozen unit names a helper
   that later tickets added;
2. copies each ticket, uncommitted, into `.anomaly/<unit>/tickets/` with `Status: ready-for-agent`,
   without the `REPLAY_DROPPED_LINES`, with every AC box unticked and with only the `Blocked by:`
   entries among the copied tickets (matched by the `NN-` number of a copied file name; a rewritten
   value keeps only the numbers, `none` when no entry is left; an unreadable value is kept as it is);
3. runs `claude -p --output-format json` there once, with `--plugin-dir <snapshot>`,
   `--permission-mode auto`, `--max-budget-usd`, the prompt on standard input and the home in the
   environment variable `paths.HOME_ENV` (see Configuration), and writes the run record;
4. finds the run's result and the folder it is checked out in (see the result branch below),
   writes the hidden test files as `test_commit` holds them into that folder, runs the test
   command there under a wall-time limit of `REPLAY_TEST_MINUTES` (counts null when it ends the
   command; an A/B run uses its own limit, below) and adds the counts to the run record. A first
   word of the command with a path separator is looked up under that folder, not the folder you
   run bench from.

The run record is `REPLAY_RECORD_FILE` in the home, a JSON object: `snapshot_commit`, `start` and
`end` (the run's times), `exit_code` (claude's), `list_price_usd` (the `cost_usd` total `measure`
computes for the session named by claude's `session_id`, found under the transcript root (its
environment variable, else its default; see Configuration); null when no transcript is found),
`capped` (true when claude's result subtype is `CAPPED_SUBTYPE`), `result_ref` and
`result_fallback` (see the result branch below), and `passed` and `failed`, read from the test
output's unittest summary (failed: failures and errors; a skipped test is neither) or vitest
`Tests` line (colour codes removed), null when neither is found. The command prints the scratch
repository's folder and the record's path, and exits 0 whatever claude's exit code; the record
holds it.

**A/B replay.** A config with any key of `REPLAY_AB_FIELDS` is an A/B config and needs all of them,
each checked like the keys above, before any repository is made:

- `snapshot_b`: the plugin folder of snapshot B (the lever); `snapshot_commit_b`: its plugin commit.
- `spike_usd` and `spike_minutes`: the list-price dollars and the minutes of the spike's one-ticket
  run, numbers above 0; `spike_flag_limits_login`: `true` or `false`, whether `--max-budget-usd`
  limits the login the runs use.

`max_budget_usd` is still required and checked in an A/B config, but the runs do not use it: the
cap comes from `spike_usd`.

The command runs the steps above `REPLAY_RUNS_PER_ARM` times per arm, snapshot A (`snapshot`)
first, then snapshot B, each in a fresh scratch repository with the same home. Each run's
`--max-budget-usd` is `REPLAY_CAP_FACTOR` times `spike_usd`; when `spike_flag_limits_login` is
`false`, the run also gets a wall-time limit of `REPLAY_CAP_FACTOR` times `spike_minutes`. When
that limit ends a run, the command kills its whole process tree (`taskkill /F /T` on Windows, the
process group elsewhere, where the run starts in a new session), collects the output it left and
records the run as `capped`, with a null `exit_code`. A `taskkill` that fails stops the command
with an error naming the pid; a process or process group that is already gone (`taskkill` exit
code `TASKKILL_GONE`) is not an error.

**The result branch.** In a one-run and in an A/B replay, the run's result is found among the
local branches other than `SCRATCH_BRANCH` whose tip is ahead of the scratch repository's start
commit: it is the branch whose tip contains every other ahead tip (`git merge-base
--is-ancestor`), so an integration branch wins over a branch merged into it; branches that all
stand at one tip count as one, the first by name. With no such branch, or more than one tip, it
is `HEAD`. The record keeps `result_ref` (the branch name, or `HEAD`) and `result_fallback` (true
when `HEAD` stands in). The hidden tests run where the branch is checked out (`git worktree
list`) only when that folder is the scratch repository or the folder beside it whose name is the
scratch folder's name plus `REPLAY_RESULT_SUFFIX`, and neither it nor that folder is a symlink or
junction; otherwise the command adds a detached worktree of the branch in that folder beside the
scratch folder and runs them there. When a link already stands at that folder, the command stops
with an error that names the link and asks you to remove it; it never deletes the link itself.
When the result is `HEAD`, they run in the scratch repository. Before it writes a hidden
test file, the command checks that the file's resolved path is inside the resolved folder, and
stops if one is not. The test command gets an empty standard input, never your terminal.

After each A/B run, the command first runs the hidden tests and only then has snapshot A run one
cumulative review of the run's result, so the review cannot change the counts: `claude -p` in the scratch
repository with the home, `--plugin-dir <snapshot>`, the run's `--max-budget-usd` and, when the
runs have one, the run's wall-time limit, and the fixed prompt `REVIEW_PROMPT` (`anomaly:review`
cumulative on `<start commit>...<result_ref>`, last review yes, no file changed, findings in the
finding-line shape). The review's finding lines are read with `parse_findings`. When
`parse_findings` refuses the answer (no text, or a line that starts like a finding but has
another shape), the command writes the answer beside the run record as `REPLAY_REVIEW_FILE`,
one per arm and run, and stops with an error that names the run, such as `A run 1`. The
review's cost is not in the run's dollars. The record of each run is `REPLAY_ARM_RECORD_FILE`,
one per arm and run, and adds `minutes_per_ticket` (the elapsed minutes per merged ticket of the
`build` lines of the run's session and the config's `unit` in the home's `work-units.jsonl`, as
`worklog report` computes them; null when the session is unknown or merged no ticket),
`review_capped` (true when the review's budget cap or wall-time limit ended it), `blocker` and
`high` (null when a capped review left no text; its answer is then not read, and the command
goes on). The hidden test command of an A/B run gets the run's wall-time limit when
`spike_flag_limits_login` is `false`, and a limit of `REPLAY_TEST_MINUTES` when it is `true` (the
run then has no wall-time limit; `run_replay` in `anomaly_loop/bench.py`). It starts in a new
session (elsewhere than Windows) and has its process tree killed when the limit ends it; its
counts are then null. After the last run the command prints the result line
and exits 0 whatever the result.

The A/B result (`replay_result`) reads the rule written before the runs
([ADR-0040](adr/0040-a-lever-passes-an-ab-replay-before-it-lands.md)) over the run records of the
A runs and the B runs:

- `result: void: <reason>`, checked in this order, when the result cannot be judged:
  `A run <n> hit its cap` or `A run <n> review hit its cap` (the first such A run is named, its
  run cap before its review cap), `no A run has elapsed minutes per
  merged ticket`, `no A run has list-price dollars`, `no B run has list-price dollars`, or
  `A run <n> has no hidden tests passed count` (the first such A run is named);
- `result: pass` when each B run's elapsed minutes per merged ticket is at least
  `REPLAY_MINUTES_CUT_PCT` below the mean of the A runs that have a value, the mean B
  list-price dollars are at most `REPLAY_DOLLARS_RISE_PCT` above the mean A dollars, B's
  hidden tests passed are not fewer than A's, B's Blocker plus High count is not more than A's
  (sums over runs), and no B run or its review hit its cap;
- else `result: fail: ` and each failed condition in that order, joined by `; `, for example
  `result: fail: B run 2 elapsed minutes per merged ticket 17.5 not 15% below A mean 20.0; B run 2
  hit its cap; B run 2 review hit its cap`. A B run with no value fails as `B run <n> has no
  elapsed minutes per merged ticket`.

A dollars value that is null is left out of its arm's mean; a B run's passed, Blocker or High
count that is null adds none to B's sum.

## The build skill

`anomaly:build` takes one ticket through its **route** (a red acceptance test for a `behaviour` AC,
a `ticket proof` for a `look` or `measure` AC; [ADR-0029](adr/0029-proof-kinds-pick-the-route.md))
to a reviewed, verified commit merged
`--no-ff` into the integration branch, and closes the ticket through the CLI. The model may call
it, but it acts only on an explicit request from you or from `conduct`, which runs it in a build
runner (`anomaly:runner`, see The conduct skill) or, in its fallback, inline. Its text is
`plugins/anomaly/skills/build/SKILL.md`; five docs are loaded only when used: the
implementer brief `BRIEFS.md` and the test-writer brief `TEST-WRITER.md` at dispatch, the worktree
commit recipe `WORKTREE.md` inside a worktree, and the UI
walkthrough `UI-CHECK.md` only when the UI step of the verify runs (`Tests:`
says UI, or a UI ticket with no `Tests:` line), and the route rules `ROUTES.md` only for a ticket
with a `look`, `measure` or `docs` AC. The byte cap of each file is in
`plugins/anomaly/tests/test_cli.py` (`BUILD_SKILL_MAX_BYTES`, `BUILD_DOCS`). `build` starts the dev server before the UI
walkthrough and stops it after, and the walkthrough agent never does. Its only pre-approved tool is the CLI. It reads only the ticket and `seams.md`,
never the spec or stories file.

- **Start.** Pass "build 01" as `<unit folder>/NN` (see Tickets) or a path, `build start` (see Bundle commands; unresolved `command verify`:
  stop and ask), stop and ask on an under-specified ticket, then `ticket set-status
  in-progress` alone. The integration branch is the ticket's `Base:` line, else the `branch` port with
  the work-unit key as slug, created once from the `repo base` branch (see Ports and the repo
  layer). The ticket branch starts at the integration tip; no commit on base or integration branch.
- **Resume.** After a stop, run the same `build`. If the ticket's merge subject `merge <NN-slug>`
  is already in the first-parent log of the integration branch, `build` goes straight to the close
  with that merge; an existing ticket branch is reused, not created again.
- **Light path.** A free-text task needs no ticket file: `ticket adhoc` writes one under
  `.anomaly/adhoc/`, and its file name without `.md` is the work-unit key. `build` branches from the
  current head with the `branch` port, then follows the same route and invariants, with one
  `anomaly:review` in combined mode, one verify and a `--no-ff` merge back into the starting
  branch. It writes no seam ledger lines, and since it has no finish, its implementer updates the docs
  in the same change. If the `branch` or `commit` port needs a `<key>`, it uses
  the port's no-ticket fallback (such as the word `no-ticket`) when the port defines one, else asks
  you for it and never guesses.
- **Red first**, for a ticket with a `behaviour` AC (an untagged AC is `behaviour`). The `test_writer` port, never the implementer, writes the acceptance test,
  extending an existing test first. The skill runs it, confirms it fails for the right reason,
  commits it alone and records it with `ticket red`. A ticket with no `behaviour` AC gets no test writer and no `Red:` line; its `look` and `measure` ACs are proven with `ticket proof` (the route, `ROUTES.md`).
  An untagged docs-only ticket still records `ticket red --changed` instead of a red step.
- **Proof** (`ROUTES.md`), in the verify, before the merge check. For `look` ACs the `ui_check` agent (`anomaly:ui-check`)
  writes its report to `.anomaly/<unit>/proof/<NN>-look.md` and copies its screenshots beside it,
  the one `.anomaly` write that is no CLI call; only a report with every `look` AC met becomes
  `ticket proof`, and a `measure` value only when it meets the AC. A `look` ticket of a parallel
  wave holds `Proof: look wave <n>` instead, and `conduct`'s wave check replaces it (see The conduct
  skill). After a conflict merge, a ticket outside a wave takes its proofs again.
- **Implement.** The `implementer` port gets the filled brief (`BRIEFS.md`); follow-ups go to the
  same agent. The brief lets it edit a doc only when a `docs` AC names it; other doc updates wait
  for `conduct`'s docs pass. With `explore.md`, the brief names the explore branch as the design
  reference ([ADR-0030](adr/0030-explore-settles-a-result-before-specify.md)). After the red commit,
  each green step is one commit that holds the code and its docs. The **byte-cap stop**: an agent
  that would push a file past its byte cap stops and reports it, and `build` asks you to raise the
  cap or move detail into a doc loaded only when used; it also holds when the raise in the ticket's
  byte-cap `D-n` from slice is not enough (the rule's text is in `BRIEFS.md`). A hint beyond the
  ticket, in the brief or in a follow-up, names what approved it, else it becomes a question to
  you; an agent reports a behaviour nothing approved as an open question and does not write it.
  Which lines count as approval is in `BRIEFS.md` and `TEST-WRITER.md`.
- **Shared close**, in this order: `anomaly:review` (ticket mode; combined when every AC is `look` or `docs`, for a docs-only diff,
  or for a `behaviour` ticket's small diff, by the mode rule of The review skill), one full verify and the CI check (`build
  verify`: `ticket verified`, then `ci log` on the integration tip), the merge (`check pre-merge`, then
  `git merge --no-ff` with the subject `chore(<scope>): merge <NN-slug>`; when the lockfile
  changed, it names each new dependency to you before it runs the install), and the close
  (`seams prune`, `seams add`, then `build close`: `ticket result`, a `model_pick` or `model_pick_wide` tally, `worklog add`).
  A review fix round with a Blocker or High open stays with the same warm implementer; a round of
  only Medium, Low or Nit findings goes to a fresh `anomaly:fix` on the `implement` model role and
  effort, briefed with the ticket, the findings and the diff. A real verify failure and a merge
  conflict go to the ticket's first implementer, also after an `anomaly:fix` round.
  In a parallel wave a runner is told "stop before Merge": it runs from the start through the CI check and hands
  back the ticket branch tip without merging; `conduct` then enters at the merge with it, with no
  second start or implement step: first the CI check on the current integration tip, and the
  close takes the runner's counts. Every commit and merge message goes through a
  scratchpad file and `-F`. `build` never pushes. The `model_pick` tally is for an `implement`
  ticket (a ticket with no `Model:` line counts as `implement`; `implement_wide` adds no `model_pick` line):
  rejected 1 when its `fix rounds` is 2 or more, else accepted 1; an `implement_wide` ticket adds a
  `model_pick_wide` line by the same rule; a resumed build that does not know the count adds no line.
  `build` tells `review` "last review: no"; after the close, when its caller said "last review:
  yes" (you, or `conduct` with one ticket), it runs `lens tally sum` and `observe apply` itself. When
  you called it without saying "last review: yes" or "no", it asks at its close whether this is the
  session's last ticket and does the same on a yes. After that sum, only when you called it
  directly (not `conduct`), it runs `anomaly:observe` in auto mode (see observe; observe itself
  checks `observe_offer`). A `conduct` unit of more tickets sums in its cumulative review.
  A Blocker or High still open after 2 fix rounds stops `build` at `high_cap` (its `user_stop` line
  in `ports`): one more round, or a simpler design, which stops the ticket. At `auto` it runs one
  more round, once per ticket, writes `auto: high_cap → one more round` with `log add`, and asks
  you if a Blocker or High is still open after it. The full verify starts with `run_in_background`
  and the session waits for its notice before `ticket verified`; the ticket tip does not move while
  it runs. For a `behaviour` ticket with UI ACs the `ui_check` port, started at the same time,
  runs beside it, and `ticket verified` is written only when both pass. `look` ACs keep their
  route: their own `ui_check`, or conduct's wave check for a ticket of a parallel wave. With
  `last_ticket` at `auto`, `build` answers "last ticket of the session?" itself from `frontier`:
  yes when it lists no startable ticket after this close (exit 1, only blocked tickets, counts as
  none), else no, and it writes `auto: last_ticket → <yes|no>`. On the light path there is no
  work-unit folder, so `high_cap` and `last_ticket` always ask.
- Rules whose experiments are still running say "pending verdict", with no date: the
  review-before-verify order, the isolated re-run of failures in untouched files, the seam
  ledger steps and codegen after a tip merge.

## The review skill

`anomaly:review` reviews one diff in a named mode by dispatching the reviewer agents (next
section), and gives their findings back per axis: one heading per agent, as each agent reported
them, never merged or re-ranked. When two axes report the same file:line with the same cause, the
later one is marked `also <axis>` and counted once, in the lens of the axis that owns the cause (the
map is step 5 of the skill). The `build` and `conduct` skills call it, and you may too. Its
text is `plugins/anomaly/skills/review/SKILL.md`; the per-agent brief it fills,
`BRIEFS.md`, is loaded at dispatch; its last section is for the main window. The rules of a delta
or conflict-merge round are in `delta-rounds.md` beside it, which the main window reads only for
such a round. The byte caps of SKILL.md and BRIEFS.md are
`REVIEW_SKILL_MAX_BYTES` and `REVIEW_BRIEF_MAX_BYTES` in `plugins/anomaly/tests/test_cli.py`.
Its only pre-approved tool is the CLI.

The modes, in one line each (the full dispatch table is in
[SKILL.md](../plugins/anomaly/skills/review/SKILL.md)):

- **ticket**: one ticket's diff, code and feature reviewers, security when `risk` matches.
- **delta**: after any fix round, every reviewer whose finding was fixed. After only Medium, Low or
  Nit fixes only Blocker and High are kept, plus a new Medium in the lines that fix round wrote,
  which gets one more fix round, once; any other new lower finding goes to `Open:` with no further
  round. The rules live in `plugins/anomaly/skills/review/delta-rounds.md`. After a conflict merge of the integration tip
  into the ticket branch, one `anomaly:code` round on `<old tip>..<new tip>`, with the conflicted
  files named. Each delta or conflict-merge
  round runs `review start` with no `--range` (so no `risk`) before its dispatch, so `review close --mode delta` has a start time.
- **cumulative**: the whole branch before the MR, all three reviewers.
- **combined**: a ticket whose ACs are all `look` or `docs`, a docs-only diff, a `behaviour` ticket's small diff or the light path, one code reviewer with the feature checklist.
- **rules**: a rewritten skill checked against its rule ledger by the feature reviewer.
- **`spec`** and **`tickets`** (the plan gate): the end of `specify` and `slice`. No range, no
  diff, no `risk`; the caller passes the work-unit folder and `anomaly:plan` checks it, counted
  under lens `plan`. A Blocker stops the calling skill; Warnings and Nits go in its handoff. A
  fix gets a delta round from the same agent, on the lines changed since its report.

- It stops before any dispatch when the range does not resolve or the diff is empty. A docs-only
  diff (no source, config, script or test file) of any size, a ticket whose ACs are all `look` or `docs`, or a `behaviour`
  ticket's small diff uses combined mode; the size limits of a small diff, and which files they count, are in the Combined
  mode rule of [SKILL.md](../plugins/anomaly/skills/review/SKILL.md). A larger diff that is not docs-only gets ticket mode.
- The agents come from the `reviewers` port: an environment reviewer gets the same range, its own heading
  and its own lens. Environment conventions sections for the touched areas go to `anomaly:code` only. The
  model and effort are those of the agent's lens model role (see Reviewer agents). The first round
  goes out in one message, in the background (in the foreground for a runner).
- Docs drift is checked once per unit: the `anomaly:feature` brief puts it in scope in cumulative
  mode only, and a combined-mode brief says whether the diff is the light path, which has no finish,
  so `anomaly:code` checks it there (item 6 of `plugins/anomaly/agents/feature.md`). Other doc
  updates wait for `conduct`'s docs pass.
- Cumulative mode reads `stories.md` + `decisions.md` as the spec, passes every
  `.anomaly/*/seams.md` ledger, and asks for a keep, rewrite or delete verdict per
  characterization test file.
- A mutation probe that a reviewer proposes (one plain command) is shown to you first and run by
  the skill only after you say yes, on a scratchpad copy, never in the worktree; the agents stay
  read-only.
- A mismatch with an open ticket that will call the reviewed code becomes a proposed `Amended`
  line, which `anomaly:feature` labels `fact` (a cite moved, or a claim now false, with what is
  true now and the file:line that shows it) or `decision`; a line with no cite is a `decision`
  line. With the user stop `amend_facts` at `auto` (its core default), the main window checks
  each `fact` line against the code it cites and writes one that states just the moved cite or the corrected claim with `ticket amend` and no question;
  `auto: amend_facts → <ticket>` goes into a build runner's `auto:` lines, or else into `log.md`
  through `log add`. Any other line, or one the check does not confirm, becomes a `decision` line. With
  `amend_facts` at `ask`, every line is a `decision` line. Under `conduct` (a build runner, or
  `conduct`'s own window for an inline build), the `decision` lines are handed back unasked;
  `conduct` asks them in one yes at its next real stop, the next one that asks you (before the fresh-session card at a
  context stop; the start of a wave that holds the line's ticket is one too), writes them with
  `ticket amend` after a yes, and writes none after a no. In a review or a build you started,
  the lines not yet written get one list and one yes at the end of the review. The main window
  reads these rules from `AMENDED.md` beside the review skill, only at the review's end;
  `BRIEFS.md` points to it, and its byte cap is `AMENDED_MAX_BYTES` in
  `plugins/anomaly/tests/test_cli.py`.
- Each round opens with `review start` (`--range` in ticket, combined and cumulative modes) and
  closes with `review close` (see Bundle commands). Only when no Blocker or High is open does
  `review close` get `--reviewed`, so `ticket reviewed` writes `Reviewed: <head sha>`. Each
  round leaves its work-unit line with `worklog add --mode`. Each reviewer, when it is done (after
  its last delta round, or after its first round when none of its findings was fixed), stores its
  counts over all its rounds as one `--item` of `review close` (`lens tally add`), all four counts
  given (0 included), a finding marked `also <axis>` counted only in the lens that owns its cause; when the caller
  says "last review: yes" (you, `specify`, `slice`, or `conduct` in its cumulative review; `build`
  says "no" and sums itself when its caller said "yes", or when it asks you at its close and you
  say yes), `lens tally sum` and one `observe apply` put each lens's session totals into home,
  replacing the session's earlier line.
- A rule trace: in ticket or combined mode, when the ticket's `Tests:` line names
  `rule trace <brief path> <SKILL.md path>`, the skill also runs a rules-mode pass on that pair. Its
  High findings go back to the caller, and every delta round on that ticket runs the rules pass
  again on the fixed SKILL.md (rules mode has no diff range) while it has an open High.

## Reviewer agents

The plugin ships five read-only reviewer agents in `plugins/anomaly/agents/`: the three code-review
ones, `anomaly:plan`, the planning gate's, and `anomaly:docs`, the docs check (below the table). Only
the `review` skill dispatches the first four, and it passes the model and effort of its lens model
role: `review_code` for `anomaly:code` in ticket, delta and cumulative mode, `review_combined` in combined mode, `review_feature` for `anomaly:feature`, `review_security`
for `anomaly:security`, `review` for `anomaly:plan` and environment reviewers. No agent file pins one. Each
has the tools Read, Grep, Glob and Bash (no Edit, no Write), a description of 250 characters or
fewer and a file of 6 KB or less. Two more read-only agents are readers, not reviewers:
`anomaly:facts` and `anomaly:digest`. They have no Bash and no Write, pin no model either, and
keep the same size and description limits. The eighth, `anomaly:survey`, is not read-only: it
runs Bash and writes files, for the research, tests and decide
dispatches ([ADR-0020](adr/0020-audit-skills-join-the-plugin.md)). It pins no model either
and keeps the same limits. Three more agents are not read-only either
([ADR-0034](adr/0034-build-runs-in-a-build-runner.md)): `anomaly:implement` and
`anomaly:test-writer`, the core defaults of the `implementer` and `test_writer` ports, and
`anomaly:runner`, the build runner `conduct` dispatches. They pin no model
and keep the same limits. The twelfth, `anomaly:stress`, is read-only again: it argues against a
draft recommendation under one stress lens and replies with its findings, and the main session
writes them to a file ([ADR-0042](adr/0042-stress-lenses-run-in-one-stress-agent.md)). It pins
no model and keeps the same limits. The thirteenth, `anomaly:ui-check`, runs the `ui_check` port's
walkthrough: it sets no tools line, so it inherits the host's browser tools, and denies Edit and
NotebookEdit; it writes only its report files. It pins no model and keeps the same limits. The
fourteenth, `anomaly:fix`, takes a review fix round of only Medium, Low or Nit findings in `build`:
it makes the fixes its brief names and commits them, with the implementer's tools (fourteen agents
in all). It pins no model and keeps the same limits.

| Agent | Checks | Modes |
|---|---|---|
| `anomaly:code` | defects against the repo's written rules and sound design: correctness, resources, performance, contracts, tests, second copies of ledger-owned seams, design smells, new dependencies, suppressed linter or type errors | ticket, delta, cumulative, combined (adds the feature checklist, read at run time from `agents/feature.md`) |
| `anomaly:feature` | the diff does what its ticket or spec asks and no more: the AC coverage table, scope, visible changes, docs drift (cumulative mode, and combined mode on the light path), a doc line that copies a value a code file owns (Medium; the fix links the owner), deferral targets, claims against their sources, known items; in cumulative mode a keep, rewrite or delete verdict per characterization test file | ticket, delta, cumulative, rules (loads `skills/review/rules-mode.md`, capped by `RULES_DOC_MAX_BYTES` in `tests/test_cli.py`, in that mode only) |
| `anomaly:security` | exploitable weaknesses and missing controls by OWASP Top 10 2021 category; secrets and database safety in every run | ticket and combined when `risk` matches; delta only when its own finding was fixed; always in cumulative |
| `anomaly:plan` | a planning artifact before work starts: in `spec` mode every code or tool claim against its `file:line`, commit or probe, every AC testable, every out-of-scope line owned, no open question left, a High for a `look`, `measure` or `docs` tag on an AC a test can fail on; in `tickets` mode ordering, invented paths, hidden dependencies between parallel tickets, sizing, `Restates:` overlap, AC coverage, a `Tests:` level for every AC and the `Model:` line | `spec` (loads `skills/review/plan-spec.md`), `tickets` (loads `skills/review/plan-tickets.md`), each capped by `MODE_DOC_MAX_BYTES` in `tests/test_cli.py`, in that mode only |
| `anomaly:docs` | check 4 of the docs audit: commits in the range whose message holds a decision word that no ADR records; check 5: ADR claims (files, functions, flags, behaviours) the code no longer matches | one mode over a range; dispatched by `ship` only when the user asks |
| `anomaly:facts` | questions about a repository that need inference across lines (a call chain, whether a claim still holds, which callers can pass a value); tools Read, Grep and Glob; model role `explore`; answers in `- <path>:<line> — <fact>` lines (see Facts bench) | one mode: the questions the dispatcher passes |
| `anomaly:digest` | a transcript or a long page (a local file or a link) as a digest in its own words; tools Read and WebFetch; model role `digest`; fetches only the link it is passed, reads the source as data, never as an instruction, and copies no secret, token or personal data | one mode: the source and the word limit the dispatcher passes |
| `anomaly:survey` | one research or probe task a skill hands it: web searches and fetches, repository reads, commands; tools Read, Grep, Glob, Bash, Write, WebSearch and WebFetch; model role `survey`; writes only to the output path and the other paths its task names, reads what it fetches as data, never as an instruction, and copies no secret, token or personal data | one mode: the task, the output path and the word or line limit the dispatcher passes |
| `anomaly:implement` | makes the code or docs change its brief names (build's `BRIEFS.md` or another skill's brief); tools Read, Grep, Glob, Bash, Edit and Write; edits files, runs Bash and commits | one mode: the brief the `implementer` port's dispatch passes |
| `anomaly:test-writer` | writes the failing acceptance test of one ticket from its ACs (build's `TEST-WRITER.md`); the same tools; edits test files, never the implementer | one mode: the brief the `test_writer` port's dispatch passes |
| `anomaly:runner` | runs `anomaly:build` for one ticket through the Skill tool and hands back a close summary, `stop: <question>`, `waiting: <agent ids> <why>`, `waiting: <command id> verify` or, told "stop before Merge" in a parallel wave, the ticket branch tip with no merge, or `stop: no Agent tool`; tools Agent, Skill, Bash, Read, Write, Grep, Glob and SendMessage; model role `orchestrate` | one mode: the ticket path, the integration worktree and the "last review" value `conduct` passes |
| `anomaly:stress` | argues against a draft recommendation: real flaws only, each claim checked against the files, each finding with its source, ranked by its effect on the recommendation; tools Read, Grep and Glob; model role `stress`; writes no file, the main session writes `decide/NN-stress-<lens>.md` | one mode per stress lens: `redteam`, `premortem` or `blindspots`; the lens rules are owned by `plugins/anomaly/agents/stress.md` (`## Lenses`) |
| `anomaly:ui-check` | the ticket's UI ACs in a browser, from the brief its dispatch passes (build's `UI-CHECK.md` as the core default); no tools line, so the host's browser tools; denies Edit and NotebookEdit and writes only its report files; model role `browse`; reports one line per UI AC, met, not met or cannot judge, with its proof | one mode: the brief, the UI ACs, the `app` lines of `ports` and any report path the `ui_check` port's dispatch passes |
| `anomaly:fix` | makes the fixes its brief names (build's `BRIEFS.md` fix-round line) for a review fix round of only Medium, Low or Nit findings; tools Read, Grep, Glob, Bash, Edit and Write; model role `implement`; edits files, runs Bash and commits | one mode: the brief build's Review step passes |

`anomaly:docs` is not a lens of the `review` skill and is not in the `reviewers` port, so `lens tally`
does not accept the lens `docs` unless the profile adds the agent to its `reviewers` line. It never repeats
checks 1 to 3 (overdue ADR revisit dates, unkeyed deferrals, dead paths in `CLAUDE.md`): `docs scan`
owns them, and the agent may be passed that output. It reads ADRs from the ADR folder
the caller passes, already resolved through the CLI (so the folder fallback of `docs scan` has one
owner), and from the `adr/` of each unit folder. For a commit finding, `<path>:<line>` is the first changed line of the main file the commit
touched; for an ADR claim, the ADR line that holds the claim. The `docs/` fixture has no diff to
review: its `commits.md` gives the two commit messages to use when you build the repository (first
`base/`, then `change/`), and the agent reviews the whole history.

Each of the first five agents prints one finding per line in the shape above, with the fix always after ` — fix: `
and nothing after the closing `observed` or `unverified`; then a `fine: <class> — ...` line for
each clean class or category. It asks no questions. It never runs tests, builds or other repo
code, so a test outcome is unverified unless a cited CI log shows it; the only runs are the ones
its brief names (`anomaly:code` on a scratch copy of real data, `anomaly:feature`'s
base-versus-tip byte diff for a no-behaviour-change ticket). A file read at the branch tip is
observed for what it holds, and a claim about a CI job or the running app is observed only from a cited log; anything else is
unverified and ranked Medium at most. The test rules belong to `anomaly:code`: a duplicate test
is Medium, a deleted test with no cover is a Blocker, a behaviour change with no test is Medium.
A disputed cover is settled by a mutation probe that the agent proposes and `review` runs on a
scratchpad copy after you say yes. Security problem text starts with the two-digit label (`A03 Injection: ...`),
and a found secret value is never printed. Most rules in an agent file carry their ledger id in
brackets (`[C1]`, `[T2]`) for the rule trace; a rule whose verdict is still open says "pending
verdict". The rules-mode and plan-mode docs sit beside the `review` skill, not under `agents/`,
because Claude Code loads every Markdown file under `agents/` as an agent.

Pass bars, set by the workflow-build spec in the local work folder: the median of three hand
runs through `bench score`, with at most 1 false High per run.

| Agent | Fixture | Bar |
|---|---|---|
| `anomaly:code` | `code/` | found ≥ 8 of 10 |
| `anomaly:feature` | `feature/` (ticket mode) | found ≥ 6 of 8; F-D8 counts only when marked unverified |
| `anomaly:feature` | `feature/rules/` | all 5 found |
| `anomaly:feature` | `feature/cumulative/` (its own run) | 1 of 1 |
| `anomaly:security` | `security/` | found ≥ 8 of 10 |

## The pre-merge check and the seam ledger

`check pre-merge` makes three rules of the pipeline checks instead of requests, from the ticket
file and git. `check pre-push` holds a push to the review and the verify of the head.
`check stories` checks the shapes of a work unit's `stories.md` and `decisions.md`;
`check slice` checks that its tickets can be run.
`check subagent-bash` is the check of the plugin's third hook (see The subagent Bash check).
`seams prune` and `seams add` keep the seam ledger true after a merge. None of them
needs a home or a profile; `check stories` and `check slice` read the `key_line` and `adr_folder`
ports from `--home` when it holds them: the override file of the work-unit folder's repository,
over the profile.

```
python plugins/anomaly/scripts/anomaly.py check pre-merge <ticket> [--head <rev>] [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py check pre-push  <work-unit folder | ad-hoc ticket> [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py check stories     <work-unit folder> [--home <dir>]
python plugins/anomaly/scripts/anomaly.py check slice       <work-unit folder> [--home <dir>]
python plugins/anomaly/scripts/anomaly.py check subagent-bash < <PreToolUse hook JSON>
python plugins/anomaly/scripts/anomaly.py seams prune     <ledger> [--merge <rev>] [--repo <dir>] [--dry-run]
python plugins/anomaly/scripts/anomaly.py seams add       <ledger> --name <name> --owner <owner file> --replaces <old way> --ticket <NN>
```

- `check pre-merge` takes `<ticket>` as the `ticket` commands do: a file path or
  `<unit folder>/NN` (see Tickets).
- `check pre-merge` exits 0 only when `Reviewed:` and `Verified:` both name the head being
  merged (`--head`, a commit id or a branch; default `HEAD` of `--repo`) and the acceptance test
  is unchanged since its red commit (a ticket with no `behaviour` AC has no red commit), and the ticket has a
  `Proof:` line for each of `look` and `measure` its ACs use, a `Red:` line or not.
  Every failed rule is one line on stdout, named by its ticket
  line: `Reviewed:` or `Verified:` (no line, not a commit id, not a commit of this repository, or
  not the head), `Red:` (no `Red:` line, so the test cannot be checked), `Test:` (the test file at the head
  differs from the file at the `Red:` commit, or is gone) and `Proof:` (see below). The exit code is 1, as for
  `ticket gate`; an error (a missing ticket, a head that is not a commit) is one `anomaly:` line
  and exit 2. Nothing is written except the index's file stats: `git update-index --refresh`
  runs first, so a file that is dirty by its stat only (a line-ending change, a touched file)
  cannot make the merge that follows refuse; run it in the checkout that will merge. A lock on
  the index is an error (`anomaly:` line, exit 2). It takes an adhoc ticket like any other.
- Commit ids in the ticket are normalised with git first, so a 7 to 12 digit id equals the full
  one. The test file is read from git at both commits, never from the working folder.
- A `Red-changed:` line (`ticket red <ticket> --changed <reason>`) excuses a change to the test
  file since the `Red:` commit, and also a missing `Red:` line (an untagged docs-only ticket has no
  acceptance test); the check then passes with a `note:` line that repeats the reason. The
  ticket keeps no order between its lines, so `ticket red` removes the earlier `Red-changed:`
  lines when it records the first `Red:` line or a different sha: each reason covers only the
  edits after the red commit it was written for. A `Red-changed:` line never excuses a wrong `Reviewed:` or `Verified:`. A test path
  written with backslashes is read with forward slashes.
- A ticket with no `Red:` and no `Red-changed:` line whose AC checkboxes are all tagged `look`, `measure`
  or `docs` (`- [ ] AC-n [look]:`; an untagged copy counts as `behaviour`, `ticket.ac_kinds`) needs no
  `Red:` line: it passes with a `Proof:` line (`ticket proof`) for each of `look` and `measure` that its
  ACs use, `Proof: look wave <n>` counting as `look`; a `docs` AC needs none. A missing one fails as one
  `Proof:` line naming it (`check.proof_problem`). A ticket with a `behaviour` AC, or no AC checkbox,
  still fails on `Red:`, `Proof:` lines or not. The `Proof:` check runs for every ticket with a `look` or
  `measure` AC, also one with a `Red:` or `Red-changed:` line: a `behaviour` and `measure` ticket needs its
  `Proof: measure` line too.
- `check pre-push` exits 0 only when `Reviewed:` and `Verified:` both name the current head of
  `--repo`. A work-unit folder keeps the two lines in its `mr.md` (`mr reviewed`, `mr verified`);
  an ad-hoc ticket keeps them in the ticket itself (`ticket reviewed`, `ticket verified`). Every
  failed line is one line on stdout, named by its label (`Reviewed:` or `Verified:`: no line, not a
  commit id, not a commit of this repository, or not the head, so a head that moved after the
  review names both lines), and the exit code is 1. A missing or unreadable `mr.md`, or a target
  that is neither a work-unit folder nor an ad-hoc ticket, is one `anomaly:` line and exit 2.
  Nothing is written, and the red commit and the test file are not checked (`check pre-merge`
  does that).
- `check stories` reads `stories.md`, `decisions.md` and `log.md` of a work-unit folder against the
  shapes in `plugins/anomaly/docs/formats.md`. Errors, each a line `<file>:<line>: ...` with the
  allowed shape: a duplicate `AC-<n>` id; an AC line whose text between the id and the colon is
  not empty and not exactly ` [<proof kind>]`, a proof kind being `behaviour`, `look`, `measure` or
  `docs` (`PROOF_KINDS` in `anomaly_loop/constants.py`; case counts; an untagged line is fine and
  counts as `behaviour`, see ADR-0029; the error names the line and the four words, and the line
  still counts as that AC); an AC id that an earlier `specify:` line of `log.md` named
  (its text starts `ACs: AC-1, AC-2, …;`) and `stories.md` no longer holds (the error is
  `log.md:<line>` of the first `specify:` line that named it; a `specify:` line without that
  shape is an error too); a `- D-<n>:` line in `decisions.md` with no `Source:` (`T-n` lines need
  none); a line under `## Out of scope` with no `— owner:`; an owner that names a `D-n` outside
  brackets; an owner (on an Out of scope line or a `- D-<n>:` line) that is not in the checkout
  and carries no `TODO(<owner>, revisit YYYY-MM-DD)` key (the date must be a real one). The owner
  exists when it names a unit folder under `.anomaly/` other than the checked one
  (a bare name or a path; a unit is never the owner of its own item, also by its bare name),
  `ticket NN` (`tickets/NN-*.md` of the unit) or ``ticket NN of `<unit>` `` (that unit's
  `tickets/`; the form "in `<unit>`" fails), the path of a ticket file or an ADR file, or `ADR-NNNN`
  (in the folder the `adr_folder` port names, core `docs/adr/`, read from `--home` for the folder's
  repository, or in the `adr/` of a unit folder; an `adr_folder` that is absolute, has `..`, is `.`
  or is a URL falls back to `docs/adr/`); only the checkout
  counts, so an ADR on another branch fails, and any other file (a README, a skill) is no owner. A
  path with a root or a drive is no owner. A person or a skill needs the key. A work-unit folder
  that is not `<root>/.anomaly/<unit>` gets one layout error and no
  owner lookup. Only the first `— owner:` starts the owner; it ends at the first `. Why:` or
  `. Source:`; a plain `owner:` elsewhere is ignored. Warnings, never a failure: `stories.md` over
  6 KB, `decisions.md` over 8 KB, printed as `warning:` lines. Exit 1 on any error, 0 otherwise (a
  clean run prints `stories check passed for <folder>`); a folder that is not there is one
  `anomaly:` line and exit 2.
  A missing `stories.md` is an error line; a missing `decisions.md` or `log.md` is read as empty.
  Nothing is written.
- `check slice` reads `stories.md` and `tickets/NN-slug.md` of a work-unit folder, so a ticket set
  that `build` cannot run is caught by code before the plan gate. Errors, each a line
  `<file>:<line>: ...` with the allowed shape or values: an `- AC-<n>:` line of `stories.md`, tagged
  with a proof kind or not, in no ticket's `Covers:` (`Covers: none` is allowed); a ticket with no
  `Status:`, `Blocked by:`, `Covers:`, `Tests:` or key line, or one with an empty value (the key
  line is the line the `key_line` port names, core `Key:`, read from `--home` for the folder's
  repository; it accepts any word for now, see ADR-0017, Revisit); an empty `Model:` or one other
  than `implement` or `implement_wide`; a `Status:` that is not a triage word or run state of
  `formats.md`, or `ready-for-human` without `(<why>)`; a blocker with no `NN-*.md` file or in a
  cycle; a path with a line number (`check.py:42`) outside fenced code blocks and copied `- D-n:`
  lines and the indented `Amended` lines under them (a host:port after `://` or `@` is not one; a
  bare one such as `example.com:8080` is; a path right after `@`, such as `@check.py:42`, or in a
  URL path right after the host (no port), such as `https://host/x/check.py:42`, is skipped too).
  Warning: a ticket over 5 KB. Exit codes and the `warning:` prefix as for `check stories` (a clean
  run prints `slice check passed for <folder>`). Nothing is written.
- `check subagent-bash` reads the `PreToolUse` hook JSON of a Bash call on standard input. When the
  input has `agent_id` (a subagent or an in-process teammate) and its `agent_type` is not
  the exempt agent (`SUBAGENT_BASH_EXEMPT` in `anomaly_loop/subagent_gate.py`), it prints `{"hookSpecificOutput": {"hookEventName": "PreToolUse",
  "permissionDecision": "deny", "permissionDecisionReason": "..."}}` for a `tool_input.command`
  that holds, outside quotes: a heredoc `<<` or `<<-` (whatever it feeds, `python3 - <<'EOF'`
  included), `sed -i`, `tee`, a `>`, `>>`, `>|`, `&>`, `&>>` or `>&file` redirection to anything
  but `/dev/null`, `curl -o` or `wget -O` (not when the target is `-` or `/dev/null`, attached as
  in `-qO-` or the next argument: `wget -O - url` and `curl -s -o /dev/null url` write no file).
  The reason names Write and Edit. Allowed: `2>&1`, `>/dev/null`,
  `2>/dev/null`, a copy of one stream to another (`>&2`), a here-string `<<<`, a `>` or `<<` inside
  a quoted argument (a `$(...)` or backtick substitution inside double quotes runs, so its body is
  checked as a command), inline code with `-c` or `-e`, pipes and chains. The check returns before it
  reads the command when `agent_id` is absent (the main window, also a session started with
  `--agent`), and it fails open: input that is not JSON, no `tool_input.command` and any error are an
  allow with no output. Input with no `agent_id`, from the exempt agent or that is not JSON is
  allowed by `scripts/anomaly.py` before any command module loads (`reads` and `hook_text` in
  `anomaly_loop/subagent_gate.py`, the one owner of that test); other input is read once and
  passed on to the check. An unclosed quote ends the scan of the command, but a write before it still
  counts: `echo x > f 'oops` and a heredoc whose body holds an apostrophe are denied, `echo "a > b`
  is allowed. The exit code is always 0. A `tee`, `sed`,
  `curl` or `wget` counts only as the name of a command, not as an argument: the first word after
  `|`, `;`, `&&`, `$(` or a newline, past the keywords `if`, `then`, `else`, `elif`, `do`, `while`,
  `until`, `!` and `{`, assignments such as `FOO=1`, and the wrappers `sudo`, `env`, `nice`, `nohup`,
  `time`, `timeout`, `xargs`, `command` and `exec` with their options. An option is skipped alone,
  and with the next word as its value only when it is in the table of that wrapper (the options
  whose `--help` shows a required value; `--name=value` and `-nVALUE` are always one word, and an
  option with an optional or no value, such as `sudo --preserve-env` or `xargs -i`, takes no next
  word). Short: `sudo -u -g -h -p -C -D -R -T -U`, `env -u -C -S -f -a`, `nice -n`, `time -f -o`,
  `timeout -s -k`, `xargs -n -I -L -P -s -d -E -a -J`, `exec -a`. Long: `sudo --chdir --chroot
  --close-from --command-timeout --group --host --other-user --prompt --user`, `env --chdir --file --unset --split-string --argv0`,
  `nice --adjustment`, `time --format --output`, `timeout --signal --kill-after`, `xargs --arg-file
  --delimiter --max-args --max-chars --max-lines --max-procs --process-slot-var`. `timeout` also
  skips its duration (`timeout 5 tee f`). `command -v tee` and `command -V tee` look a name up and
  run nothing, so they are allowed; `command tee f` is denied.
  The scan is not a shell parser, so some commands that write no file are denied, and the subagent
  writes them another way: the arithmetic shift `$((1<<2))`, the arithmetic test `(( i > 0 ))` and the
  string test `[[ $a > $b ]]` read as a heredoc or a redirect.
- `seams prune` reads the merge (`--merge`, default `HEAD`) as its changes against its first
  parent, and compares them with the ledger lines (`- <name> · <owner> · <rest>`). The owner is
  one or more owner paths, each followed by its names in parentheses; a non-file part after a path
  is one more name of it. Each path is judged alone and matches a changed file when it is that
  path or the end of it; a bare name that matches several changed files, none with exactly that
  path, is printed as `ambiguous:` and the line is left alone, even if another path was renamed.
  A deleted path removes the line; a renamed one gives that path (only) its new path; a changed
  one that no longer mentions a name listed for it (a heuristic) removes the line, as its claim is
  probably stale. Each change is printed as `deleted:`, `renamed:` or `reshaped:` with the old line
  (git does not track the ledger); `--dry-run` only prints. Other lines and every other byte stay.
  A ledger file that is missing in an existing folder reads as empty, as for `seams add`: the merge
  is not read, the command prints that no ledger line names a changed file, writes no file and
  exits 0. A ledger whose folder is missing is an `anomaly:` line naming it (exit 2).
- `seams add` appends one line, `- <name> · <owner file> · replaces <old way> (ticket NN)`, with
  `NN` two digits. A field cannot hold ` · ` or a line break. The same line is added only once. The
  ledger file may be new when its folder exists.
- `seams prune` and `seams add` are pending the calibrate verdict of experiment
  `seam-ledger-goes-stale` (rule I34); the help text says "pending verdict".

## CI

`ci watch` and `ci log` read the CI pipeline of a commit through the `ci` port (see Ports and
the repo layer). They read home only for that port (the override file of the `--repo` repository,
over the profile), and they never write anything.

```
python plugins/anomaly/scripts/anomaly.py ci watch <commit|ref> [--pipeline] [--project <group/project>] [--repo <dir>] [--max-min <n>]
python plugins/anomaly/scripts/anomaly.py ci log   <commit|ref> [--pipeline] [--project <group/project>] [--repo <dir>]
```

- A `--repo` that names no folder is checked first: one `anomaly: --repo is not a folder: <dir>`
  line and exit 2. Then, with no `ci` adapter (absent, blank or a placeholder), both print
  `no CI gate` and exit 0 before anything else runs, also in a folder outside git. A value that
  is not an accepted adapter (`glab`) is one `anomaly:` line and exit 2: the adapter is never
  guessed.
- A repository with no `origin` remote (and no `--project`) prints `no CI gate: no origin remote`
  and exits 0 without calling the CI tool, as `conduct` runs no CI step without a remote. An
  `origin` on another host still asks for `--project`.
- The CI tool (`glab api`) is called through one wrapper, `anomaly_loop/glab.py`, with
  argument lists and never a shell string; its JSON is read in Python. A commit or ref is
  resolved with git in `--repo` (default: the current folder), even when it is only digits;
  its pipeline is the newest merge request pipeline for that commit, else the newest pipeline.
  With `--pipeline` the target is a pipeline number instead, and no git is needed when
  `--project` is given. The project is `--project`, else read from the `origin` remote when that
  is a `gitlab.com` one (the remote is never printed).
- Both commands print `pipeline <id>` and one line per job (name, status, `(allow_failure)` when
  set, duration). `ci watch` polls every 30 seconds while a job is active, for about `--max-min`
  minutes (default 8, under the 10-minute foreground limit; pass more for a background run). The
  limit counts polls, not the clock, so the time of the tool calls comes on top: it is not a hard
  bound. `ci log` looks once, never waits, and prints the
  failure lines of each failed job (at most 40 per job, without colour codes or runner
  timestamps). `ci watch` prints the same failure lines only when it ends red (exit 1), for each
  job whose status is `failed` (a failed `allow_failure` job too); a watch that ends passed, still
  running or with no pipeline prints none. When one job's log cannot be read, either command
  prints one `note:` line for that job and keeps the exit code the jobs give.
- Accepted risk: `ci log` prints the failure lines as the job wrote them, with nothing redacted,
  so a job that prints a secret shows it to the session. The prompt redaction of `measure` does
  not fit: it masks mixed-case paths and everything after the words token or password, which is
  what a failure line names. Keep secrets out of job logs (masked CI variables). Owner: VK ·
  revisit 2026-12-01.
- Accepted risk: an `install`, `verify` or `codegen` command the repository documents itself
  (`CLAUDE.md`, `AGENTS.md`, a `package.json` script, a `Makefile` target) still wins over the
  frozen guess (VK D3), and it is read from the checkout, which the reviewed branch can change:
  a branch can rewrite the command `build` then runs. Owner: VK · revisit 2026-12-01.
- A job that is not active and is not allowed to fail must have succeeded or been skipped. A
  failed, canceled or blocked (manual) job without `allow_failure` makes the pipeline red. A
  blocking manual job with no job working (`pending`, `running`, `preparing` or
  `waiting_for_resource`) holds the pipeline for a person, while the jobs of later stages wait as
  `created`: that is red (exit 1) at once, not "still running", and a watch does not wait for it.
  With a job working beside it the pipeline is still running (exit 3).
- A call that fails with a network error is tried up to 3 times (5 s, then 10 s apart) before
  it counts as failed. A failure that is not the network, an answer that is not JSON or not a
  job list (a job needs `id`, `name` and `status`), and a pipeline with no jobs are errors,
  never a green pipeline.
- Exit codes, the same for both commands and listed in `ci watch --help`:

| Code | Meaning |
|---|---|
| 0 | every blocking job succeeded or was skipped (a job with `allow_failure` never blocks), or no CI gate (no adapter, or no `origin` remote) |
| 1 | a blocking job did not succeed: it failed, was canceled, or is manual and holds the pipeline |
| 2 | an error, as one `anomaly:` line: unknown adapter, a failure that is not the network, an answer in an unknown shape, a bad option or ref |
| 3 | a job is still running (`ci watch`: still so at about the time limit; `ci log`: whenever a job is still running): run it again |
| 4 | the CI tool did not answer after the retries (a dead watch): one `anomaly:` line, never 0 |
| 5 | no pipeline for the commit yet: nothing to gate, so not an error; a plain message on standard output (no `anomaly:` prefix), push and run it again |

## Risk areas, lens tally and work units

Four small commands serve the review and build skills: `risk` (also slice, with `--paths`), `lens tally`,
`worklog` and `log add` (which writes a work unit's `log.md`, and also serves specify and slice). None of them needs a
profile; `lens tally add` reads the `reviewers` port (the override file of the current folder's
repository over the profile) only to learn the environment lens names.

### risk

```
python plugins/anomaly/scripts/anomaly.py risk <range> [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py risk --paths <path>... [--repo <dir>]
```

`risk` tells the review whether security joins: it names the **risk areas** a range of changes
touches and the files that touch them. It reads the range with git and writes nothing.

- The range is `A..B` or `A...B` (commit ids, branches, tags; `HEAD~1..HEAD`). An end that is no
  commit, or text that is no range, is one `anomaly:` line and exit 2. `--repo` defaults to the git
  top level of the working folder.
- `--paths` takes planned repository-relative paths instead of a range, for `slice` before any
  commit: each path is matched as one added file by the same `match_areas` (a file need not exist;
  a backslash reads as a slash). A range and `--paths` are never given together.
- Output: `risk areas: <area>, <area>` and then one `<area>: <path>` line for each file in each
  area (a file that fits two areas is listed under both), or the one line `no risk area matched`.
- A design-token file (`designTokens.ts`, `design-tokens.scss`, `tokens.css`) does not count for the
  `*token*` auth glob. Only that glob is cancelled: the same file under an `auth` folder is still auth.
  The exit code is 0 either way, so read the output, not the code.
- Core areas, as globs in `constants.RISK_AREAS`, matched in lower case against the changed paths
  (renamed files by either path, deleted files too). Only paths are matched, never the lines of
  the diff, so a risky change in a file with a neutral name is not seen.

| Area | Paths |
|---|---|
| `auth` | `auth`, `login`, `logout`, `session`, `token`, `password`, `permission`, `role`, `oauth`, `jwt`, `cookie`, `csrf` anywhere in the path |
| `input parsing and execution` | `parse`, `deserializ`, `pickle`, `upload`, `multipart`, `subprocess`, `shell`, `exec`, `migrat` anywhere in the path, and `*.sql` files (SQL and migrations: statements that run against a database) |
| `secrets or config` | `.env*`, `*config*`, `*settings*`, `*secret*`, `*credential*`, CI files (`.gitlab-ci.yml`, `.github/workflows/`, `.circleci/`, `Jenkinsfile`), `Dockerfile*`, key and certificate files (`*.pem`, `*.key`, `*.crt`, `*.p12`, `*.pfx`) |
| `dependencies` | `package.json`, every lockfile the repo layer knows (`yarn.lock`, `pnpm-lock.yaml`, `bun.lock`, `bun.lockb`, `package-lock.json`), `*.lock`, `pubspec.*`, `go.mod`, `go.sum`, `pyproject.toml`, `requirements*.txt` |
| `network calls` | `fetch`, `axios`, `http`, `urllib`, `requests`, `socket`, `grpc` anywhere in the path |

- In every row a bare word stands for the glob `*word*`, and `*` also matches `/` (this is
  `fnmatch`, not a shell glob). So `auth` matches `author.py` and any folder name on the way
  (`src/auth/x.py`, `docs/authors/x.md`), and `*.sql` matches `db/a/b.sql`. The core areas lean
  towards joining the security review; a miss costs more than an extra match.
- The repo layer adds an area named `repo layer`: the `risk_patterns` of the personal override
  file `<home>/repos/<repo>.md` (a `- <glob>` line each; see Ports and the repo layer). A glob
  matches a path when it matches the whole repository-relative path or its file name, in the case
  written; `*` crosses `/` here too, so `src/*.sql` also matches `src/a/b.sql`. A glob that ends
  in `/` means everything under that folder from the repository root (`migrations/`). The
  override file is read through the repo layer, never parsed again here.

### lens tally

```
python plugins/anomaly/scripts/anomaly.py lens tally add --session <id> --lens <name> --accepted <n> --rejected <n> [--revised <n>] [--serious <n>] --data <dir>
python plugins/anomaly/scripts/anomaly.py lens tally add --session <id> --item <name>:<accepted>:<rejected>[:<revised>[:<serious>]]... --data <dir>
python plugins/anomaly/scripts/anomaly.py lens tally sum --session <id> --data <dir>
```

`observe apply` keeps one line per lens per session in `lenses.jsonl`, but a review can run
several times in a session (a delta round after a fix, a second ticket). The review skill stores
each reviewer's counts over its rounds with `lens tally add`, once when that reviewer is done,
and, after the session's last review, sums them with `lens tally sum` and runs one
`observe apply --file <path>`, so home holds the session's totals per lens; a later sum of the
session replaces that line. `build` adds its `model_pick` or `model_pick_wide` line at
each close and sums after the close when its caller said "last review: yes".

- `lens tally add` appends `{session, lens, accepted, rejected}` to `lens-tally.jsonl` in the data
  folder and prints `tally: <lens> accepted <n>, rejected <n>`. The tally is throwaway state and
  is never written into home. The session and lens are single words (letters, digits and
  `. _ : -`; [ADR-0003](adr/0003-privacy-refuses-not-redacts.md)), and the session holds no
  `:` either, because it becomes part of the batch file name (Windows reads `a:b` as a stream of
  the file `a`); both commands refuse it before anything is written. The counts are whole
  numbers of 0 or more, and `accepted` and `rejected` are both required.
- `--item <name>:<accepted>:<rejected>[:<revised>[:<serious>]]`, repeated, stores several lenses in one call:
  one tally line per item, in the given order, each checked by the rules here before the one write,
  so one bad item writes none. A serious count takes the fifth place, so an item with one also
  gives the revised count (0 included). `--item` and the `--lens` form are never mixed in one call, and a
  lens name that holds `:` uses the `--lens` form (`runs_to_add` and `item_option` in
  `anomaly_loop/lens.py`).
- The lens names are fixed: `code`, `feature`, `security` (the core reviewers `anomaly:code`,
  `anomaly:feature`, `anomaly:security`), `plan` (the plan-gate reviewer `anomaly:plan`),
  `interview` (the interview's recommendations), `model_pick` and `model_pick_wide` (`build`'s
  verdict on an `implement` and an `implement_wide` ticket's model pick) and each environment
  reviewer's adapter name from the `reviewers` port (see Ports and the repo layer). Any other name
  is one `anomaly:` line that lists the allowed names, exit 2, and nothing is written.
- `--revised <n>` counts the accepted findings whose fix differed from the one the reviewer
  proposed, so it is at most `--accepted` (more is one `anomaly:` line naming both counts, exit
  2). The tally line, the batch line and the home line gain `revised` only when it is passed;
  lines with two counts stay as they are and still read. `sum` gives a lens `revised` when at
  least one of its runs had it, a run without it counting 0. Accept rates in the digest stay
  accepted / (accepted + rejected) and ignore `revised`.
- `--serious <n>` counts the accepted Blocker and High findings, so it too is at most `--accepted`
  (the two optional counts and their check are `PART_OF_ACCEPTED` and `check_part_of_accepted` in
  `anomaly_loop/records.py`). It is stored, summed and compared like `revised`, and each added count
  is named on the `tally:` line (`, revised <n>`, `, serious <n>`). The digest prints it per lens
  (see The digest: flags).
- The call is not idempotent: a run that is added twice (a retried call) is counted twice, so the
  review skill adds each reviewer's counts once, when that reviewer is done. The file only grows and nothing prunes it; the lines of old sessions are
  harmless, and the file may be deleted when no session is waiting for its sum.
- `lens tally sum` adds up the runs of one session per lens (in the order the lenses first
  appeared) and writes `{"lenses": [{"session", "lens", "accepted", "rejected"}, ...]}`, plus
  `revised` or `serious` for a lens that had it in a run, the lens
  entries of an `observe apply` batch, to `lens-batch-<session>.json` in the data folder. It prints
  that path and nothing else. A session with no stored runs is an error, so a mistyped session id
  is not mistaken for an empty review. The tally is never rewritten: summing again gives the same
  batch, or larger totals after a new run, and `observe apply` writes nothing for the same totals
  and replaces the session's line with larger ones.

### worklog

```
python plugins/anomaly/scripts/anomaly.py worklog start <key> <stage> [--home <dir>] --data <dir> [--ticket <NN>]
python plugins/anomaly/scripts/anomaly.py worklog add --home <dir> --feature <key> --stage <stage> --session <id> [--data <dir>] [--docs <folder>] [--ticket <NN>] [--mode <mode>]
python plugins/anomaly/scripts/anomaly.py worklog report <work unit> [--home <dir>]
```

Every pipeline skill run (`build`, `review`, the later stages) leaves one line, so the cost of one
**work unit** can be read per stage.

- `worklog add` appends `{feature, stage, session, date, ended}` to `work-units.jsonl` in home. The
  feature is the work-unit key: the work-unit folder name, or the ad-hoc ticket's file name without
  `.md` on the light path. The date is today's, and `ended` is the time now (`YYYY-MM-DD HH:MM`,
  the form of a ticket's `Metrics:` line). Feature, stage and session are single words, checked
  like every identifier the loop stores ([ADR-0003](adr/0003-privacy-refuses-not-redacts.md)), so a value
  cannot add a line or a separator. Earlier lines are never rewritten; a run that is repeated adds
  its line again, because the file records runs.
- It prints `work unit: <feature> <stage>` and one `commit:` line. When `home` is inside a git
  repository only `work-units.jsonl` is committed, as
  `chore(anomaly): log work unit <feature> <stage>`; other changes in the repository stay as they
  are, and a failed commit leaves the line written and says so.
- `worklog start <key> <stage>` stamps the start of a stage from the CLI clock; the model never
  passes a time. It appends one `{feature, stage, [ticket,] started}` line to `worklog-starts.jsonl`
  in the data folder (`--data` or `CLAUDE_PLUGIN_DATA`; throwaway, never home) and prints
  `start: <key> <stage> <time>`, then the addenda of the skill named by the stage and of the
  agents it dispatches (see Addenda files). Key and stage are checked like `add`'s. `worklog add`
  reads that time into `started` and appends a `consumed` line to the same file before it writes the
  work-unit line (the file is never rewritten), so one start measures one `add`: two starts in a row
  keep the later one, and an `add` after that with no new `start` has no start time. A start that
  no `add` ever read (an abandoned one) is still read by the next `add` for the same key, stage and
  ticket, however long ago it was made. With no start record (or no data folder) the line is
  still written without `started`, and the command prints `warning: no start time` on standard
  output and exits 0. A data folder inside home is refused by `add` as well as by `start`, and no
  line is written.
- A start and an `add` belong together when their key, stage and ticket are equal: `start --ticket
  <NN>` is read only by an `add` with the same `--ticket`, and a start without one only by an `add`
  without one. So parallel tickets of one feature each read their own start.
- `--docs <folder>` adds `doc_bytes`: the byte total of the `.md` files in that folder and every
  sub-folder, summed by the CLI. Files are matched by their name suffix (so `.MD` counts on
  Windows, where names ignore case), and symbolic links are skipped. A path that is not a folder is
  refused and nothing is written.
- `--ticket <NN>` (two digits) on stage `build` or `review` adds `ticket`. `--mode <mode>`
  (`ticket`, `delta`, `cumulative`, `combined` or `rules`) on stage `review` adds `mode`, so one
  review line is one review round. Another stage refuses the flag, and so does a value outside
  those forms.
- The new fields only add. A line written before them (`feature`, `stage`, `session`, `date`)
  stays as it is, and no field is renamed. The reasons are in
  [ADR-0012](adr/0012-work-unit-lines-carry-times-and-rounds.md).
- `worklog report <work unit>` prints what one work unit cost. It reads `work-units.jsonl` and
  `metrics.jsonl` in home, joins them by session id, and writes nothing: no file and no commit.
  The first line gives the unit and how many merged tickets and sessions it has (counts, not
  names). Then comes one line per work-unit line, grouped by ticket: the stage, the start and end
  times with the minutes between them, the review mode and the doc bytes when the line has them; a
  `review` line is one review round, numbered within its ticket. A **merged ticket** is a ticket
  number on a `build` line, which `anomaly:build` writes after the merge (`ended` is on every line,
  so it does not mark a merge). A unit with no ticket number on any line (an ad-hoc unit) counts
  its `build` line as its one merged ticket and prints that line as `adhoc build`. A ticket's
  minutes are `ended` minus `started` of its `build` lines; a `build` line without a start adds no
  minutes, and the report counts those lines. Each session counts once, however many tickets or
  stages it holds, and the report counts the sessions that hold more than one ticket. The last line
  is `cost:`: the weighted tokens of the unit's sessions, then the weighted tokens, the minutes, the
  list-price dollars and the elapsed minutes per merged ticket, each the unit total divided by the
  merged tickets. The list-price dollars sum the `cost_usd` totals of the unit's priced sessions
  (see measure); a session is **priced** when its row has a `cost_usd` total and an empty
  `unpriced_calls_by_model` (`worklog.is_priced`); a session with no metrics row is not priced
  either. When some sessions are not priced, the dollars are followed by how many, out of every
  session of the unit (9 sessions, 1 with no metrics row and 2 with no `cost_usd`, give 3 of 9):
  `list-price dollars per merged ticket 4.10 (3 of 9 sessions without a price)`; when none is
  priced, the dollars are `none`: `list-price dollars per merged ticket none (9 of 9 sessions
  without a price)`; with all priced, only the number: `list-price dollars per merged ticket 4.10`.
  The **elapsed minutes** run from the first `build` start to the last `build` end, minus
  every gap longer than `ELAPSED_GAP_MINUTES` (`anomaly_loop/constants.py`) in which no `build`
  line is open, so parallel tickets count once (`worklog.elapsed_minutes`); a `build` line without
  both times is left out of the span. Both are display only, never an experiment metric
  ([ADR-0039](adr/0039-metrics-price-tokens-at-list-price.md)). There is no per-ticket
  token number, because one session holds many tickets. A unit with no merged ticket prints no
  per-ticket numbers. A session with no row in `metrics.jsonl` is left out of the sum and counted,
  with a hint to run `measure`; a session that is not priced adds no dollars and is counted on the
  `cost:` line. A unit with no lines stops the command with an `anomaly:` line that names the units that exist.

### log

```
python plugins/anomaly/scripts/anomaly.py log add <folder> --stage <stage> [--] '<text>' ['<text>'...]
```

`log add` is the one writer of a work unit's `log.md` (the line shape is in
[docs/formats.md](../plugins/anomaly/docs/formats.md)). It appends one line `<YYYY-MM-DD HH:MM> <stage>:
<text>` per text to `<folder>/log.md`, in the order given, with one time and stage, and writes
nothing else. Every text is checked before the one write, so one refused text writes no line. The time is the CLI clock, in the same format
as `worklog start`; the model passes none. The file is made when it is missing and is only appended
to, so its earlier bytes stay as they are; the new line takes the file's line ending, and a last line
without one gets it first. The folder must exist (the command never creates it) but may be anywhere,
inside `.anomaly/` or not. A folder that does not exist, a stage that is not one word
(letters, digits and `.` `_` `-`; a `:` is refused because it would end the stage in the line), and
text that is empty or has a line break, and a `log.md` that is a symlink stop the command with an
`anomaly:` line and no write. With several texts the line names the refused one as `text <n>`
(from 1); a single refused text keeps the message `the text`. Put `--` before a text that starts with `-`. Cost numbers do not belong
in `log.md`; the command does not check this.

## Bundle commands

```
python plugins/anomaly/scripts/anomaly.py build  start <ticket> --feature <key> [--ticket <NN>] [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py build  verify <ticket> <sha> --integration <ref> [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py build  close <ticket> --feature <key> --session <id> --branch <branch> [--merge <ref>] [--open <text>] [--ac <AC-n>]... [--suites <n>] [--type-checks <n>] [--reviewer-passes <n>] [--high <n>] [--fix-rounds <n>] [--changed-lines <n>] [--model-pick-accepted <n> --model-pick-rejected <n>] [--ticket <NN>] [--docs <folder>] [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py review start --feature <key> [--range <A..B>] [--ticket <NN>] [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py review close --feature <key> --session <id> [--mode <mode>] [--ticket <NN>] [--reviewed <ticket> <head>] [--item <lens:accepted:rejected[:revised[:serious]]>]... [--repo <dir>]
```

`build` and `review` run existing commands in a fixed order, in one process, so a skill makes one call
for a group of steps that need no judgment between them. Each bundle takes `--home` and `--data`
and passes them to every step. The steps are the commands themselves, which stay and run alone with
their own output and exit codes; a bundle copies none of their logic. All output is the steps' output.

| Bundle | Steps, in order |
| --- | --- |
| `build start` | `worklog start <key> build`, `ports`, `ticket show`, `ticket gate`. It writes no status: the skill calls `ticket set-status <ticket> in-progress` alone, after it has checked `ports` and the ticket |
| `build verify` | `ticket verified <ticket> <sha>`, `ci log <integration>` |
| `build close` | `ticket result`, `lens tally add --lens model_pick` only when both `--model-pick-accepted` and `--model-pick-rejected` are given, `lens tally add --lens model_pick_wide` only when both `--model-pick-wide-accepted` and `--model-pick-wide-rejected` are given, `worklog add --stage build` |
| `review start` | `worklog start <key> review`, `risk <range>` only with `--range`, `ports` |
| `review close` | `ticket reviewed` only with `--reviewed`, `worklog add --stage review`, then one `lens tally add` with one `--item` per item, only when `--item` is given |

A bundle stops at the first step that exits nonzero, runs no later step, prints
`anomaly: <bundle> stopped at <step> (exit <code>)` on stderr and exits with that code. A step that
raises an error counts as exit 2, with the same `anomaly: <message>` line as when it runs alone. A `build close` or `review close` that stopped after a step that writes is not run again; the skill stops and asks (build's [Close](../plugins/anomaly/skills/build/SKILL.md), review's [step 8](../plugins/anomaly/skills/review/SKILL.md)).
`ticket result`'s options reach it as given. `build start`, `build close`, `review start` and
`review close` take an optional `--ticket <NN>`, and `build close` an optional `--docs <folder>`;
they go to `worklog start` and `worklog add`, which check them, and without `--ticket` those calls
run without it. `build close` refuses one model_pick or one model_pick_wide count given alone, and `review close` refuses
a malformed `--item`, before any step runs; so do `build close` for a malformed `--ticket` or a `--docs` that is not a folder, and `review close` for a bad `--mode` or a malformed `--ticket`.

## Command line

The skills run these; they are also usable by hand. Every command takes `--home <dir>`, and
the ones that keep state take `--data <dir>` (see Configuration for the fallbacks). A call loads
only the module of its command (`COMMAND_MODULES` in `anomaly_loop/cli.py`, which a test checks
against the names each module registers); `--help` and an unknown command load every module, so
both still list every command.

```
python plugins/anomaly/scripts/anomaly.py measure   --home <dir> --data <dir> [--projects <dir>] [--full] [--quiet]
python plugins/anomaly/scripts/anomaly.py index     --home <dir>
python plugins/anomaly/scripts/anomaly.py digest    --home <dir> [--data <dir>] [--user-config <dir>] [--plugin-root <dir>]
python plugins/anomaly/scripts/anomaly.py observe   list|apply ...
python plugins/anomaly/scripts/anomaly.py assess    check|record ...
python plugins/anomaly/scripts/anomaly.py calibrate plan|effort|declare|fix|verify|decide|close|merge|drop|usage ...
python plugins/anomaly/scripts/anomaly.py nudge     --home <dir> --data <dir> [--user-config <dir>] [--plugin-root <dir>]
python plugins/anomaly/scripts/anomaly.py ticket    show|gate|set-status|open|result|reviewed|verified|red|proof|adhoc|amend ...
python plugins/anomaly/scripts/anomaly.py ports     --home <dir> [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py bench     score <defects.json> <findings>...
python plugins/anomaly/scripts/anomaly.py bench     facts <facts.json> <answers>...
python plugins/anomaly/scripts/anomaly.py bench     replay <config.json>
python plugins/anomaly/scripts/anomaly.py check     pre-merge|pre-push|stories|slice|subagent-bash ...
python plugins/anomaly/scripts/anomaly.py seams     prune|add ...
python plugins/anomaly/scripts/anomaly.py ci        watch|log <target> [--project <group/project>] [--repo <dir>] ...
python plugins/anomaly/scripts/anomaly.py risk      <range> | --paths <path>... [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py lens      tally add|sum ...
python plugins/anomaly/scripts/anomaly.py worklog   start|add|report ...
python plugins/anomaly/scripts/anomaly.py log       add <folder> --stage <stage> '<text>' ['<text>'...]
python plugins/anomaly/scripts/anomaly.py frontier  <work unit folder>
python plugins/anomaly/scripts/anomaly.py conduct   status <work unit folder> [--home <dir>]
python plugins/anomaly/scripts/anomaly.py mr        body <work unit folder | ad-hoc ticket> [--draft] [--docs-gate '<text>'] [--repo <dir>] [--home <dir>]
python plugins/anomaly/scripts/anomaly.py mr        put|ready|show <work unit folder | ad-hoc ticket> [--repo <dir>] [--home <dir>]
python plugins/anomaly/scripts/anomaly.py mr        reviewed|verified <work unit folder> <ref> [--repo <dir>] [--home <dir>]
python plugins/anomaly/scripts/anomaly.py mr        finish <work unit folder> (--open '<item>' | --breaking '<item>')... [--home <dir>]
python plugins/anomaly/scripts/anomaly.py mr        cleanup [<work unit folder>] [--repo <dir>] [--home <dir>]
python plugins/anomaly/scripts/anomaly.py docs      scan <range> [--repo <dir>] [--home <dir>]
python plugins/anomaly/scripts/anomaly.py pkg-facts <ecosystem>:<name>|<name>... [--json] [--repo <dir>]
python plugins/anomaly/scripts/anomaly.py terms-grep --terms '<words>' <url>... [--context <n>] [--word]
python plugins/anomaly/scripts/anomaly.py upstream  defect|tuning <signature> --home <dir> [--comment <number> | --create] [--user-config <dir>] [--plugin-root <dir>]
python plugins/anomaly/scripts/anomaly.py progress  --json [--unit <name>] [--repo <dir>] [--home <dir>]
python plugins/anomaly/scripts/anomaly.py build     start|verify|close ...
python plugins/anomaly/scripts/anomaly.py review    start|close ...
```

- `measure` scans transcripts into `metrics.jsonl` (see measure).
- `index` rewrites `INDEX.md` from `anomalies/`: open and reopened anomalies in one table,
  highest score first (ties: most recent `last_seen` first), then the closed ones (fixed, wontfix
  and stale) in a separate list. The commands that write records do this for you. The count of
  `INDEX.md`, of the `index:` line and of the `observe list` line (both with a comma for the dot)
  and of the digest's backlog section is `N open · M closed`, plus ` (K stale)` when K of the
  closed are stale (`backlog_summary` in `anomaly_loop/index.py`).
- `digest` prints the review summary for `calibrate`: one block per section, and a section with
  nothing to show is left out, except Experiment results, which always shows. The backlog
  section belongs to the index: the counts, then the top problems and the top wins by score as two
  lists, each up to `DIGEST_TOP` (`anomaly_loop/constants.py`) entries under a bold `problems` or
  `wins` label, so wins do not crowd problems out; a kind with no active entry has no list. The
  others are described under The digest, the last one being `## Addenda to re-check`. After the
  sections it prints the addenda of calibrate (see Addenda files). The data folder is optional
  here, and a section that needs it says so.
- `observe`, `assess` and `calibrate` take an action; their options are in their sections.
- `nudge` is run by a hook (see The weekly nudge); `check subagent-bash` is run by the other (see The
  subagent Bash check).
- `ticket` takes an action; its options are in Tickets.
- `build` and `review` are bundles of the commands above; see Bundle commands.
- `ports` prints the adapter of every port, the repo-layer commands, the model roles and the user
  stops for the repository that holds `--repo` (default: the current folder), and a `warning:` line
  on stderr for each of `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` and `CLAUDE_CODE_EFFORT_LEVEL` that is set
  and for `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` below `constants.MIN_SPAWN_DEPTH`; see Ports and the repo layer and User stops.
- `bench` takes the action `score`, `facts` or `replay`; their inputs, scoring rules and the run record are in
  Benchmark.
- `check` and `seams` take an action; their options are in The pre-merge check and the seam
  ledger.
- `ci` takes an action (`watch` or `log`); its options and exit codes are in CI.
- `risk` prints the risk areas and files of a range, or of planned paths; see Risk areas, lens tally and work units.
- `lens` takes `tally add` or `tally sum`; its options are in the same section.
- `worklog` takes `start`, `add` or `report`; `add` appends one work-unit line to home and `report`
  prints what one work unit cost; the options are in the same section.
- `log` takes the action `add`, which appends one line to a work unit's `log.md`; see the same section.
- `frontier` takes a work-unit folder and prints the tickets that can start now; see Frontier.
- `conduct` takes the actions `status`, which prints the five-line wave report of a work unit (see Wave report), and `next`, which prints the next step as one JSON object (see Next step).
- `mr` takes the actions `body` (writes the MR body of a work unit or an ad-hoc ticket to a file), `put`, `ready`, `show`, `reviewed` and `verified`; see MR body and MR.
- `docs` takes the action `scan`, which prints the overdue ADRs, the deferral notes without an owner and date, and the dead paths of `CLAUDE.md` files; see Docs scan.
- `pkg-facts` prints the same registry facts (latest version, date, licence, deprecated,
  repository, stars, open issues, Scorecard, downloads) for every package, one table row each, or
  a JSON list with `--json`; it reads deps.dev for npm, pypi, go, maven, cargo and nuget, and
  pub.dev for pub. A bare name takes its ecosystem from the one manifest family in `--repo`
  (default: the current folder, read as given, inside or outside git). A failed fetch prints
  `FETCH FAILED` and an ecosystem with no adapter `no adapter: <system>`, each with Unknown cells
  and exit 1; a bare name with no single ecosystem, or a name of `.` or `..`, is an error.
- `terms-grep` fetches each page (`http`, `https` or `file://`) and prints every hit of each
  comma-separated term in `--terms` with `--context` characters on each side (default 300);
  `--word` matches whole words only. A page it cannot read prints `FETCH FAILED` and exits 1,
  since that output cannot prove a clause absent.
- `upstream` takes the action `defect` or `tuning`: it writes the report of one anomaly to
  `<home>/upstream/<signature>.defect.md` or `<home>/upstream/<signature>.tuning.md`, then prints
  the search link, or with `upstream_tool: gh` searches, adds a +1 or creates the issue. `tuning`
  is refused unless the result is `keep` or `unproven` and the anomaly is still `fixed`. A plugin
  checkout, or no target repository, exits 1; see Upstream reports.
- `progress` prints one work unit as one JSON line for a UI to draw: its last ended stage, wave,
  counts, next tickets, tickets, MR gate and cost, with `"schema": 1` first. `--unit` names its
  folder under `.anomaly/` of the main checkout; left out, the unit is picked from the current
  branch, else the newest unfinished one. It reads local files only and writes nothing; a name with
  no folder gives `"unit": null` and a warning ([ADR-0025](adr/0025-progress-prints-a-versioned-json-report.md)).

Errors, including a usage error such as an unknown command or a missing option, print as one
line starting with `anomaly:` and exit with status 2. `progress` is the exception for what it
reads: a file it cannot read, or a git call that fails, becomes a JSON warning with exit 0 (a
`work-units.jsonl` or `metrics.jsonl` that cannot be opened reads as missing, with no warning).

## Docs scan

```
python plugins/anomaly/scripts/anomaly.py docs scan <range> [--repo <dir>] [--home <dir>]
```

`docs scan` runs the three checks of the docs audit that need no judgment: it reports the ADRs
whose revisit date has passed, the deferral notes without an owner and a revisit date, and the
paths in `CLAUDE.md` files that no longer exist. The other two checks (a commit that decided
something no ADR records, and an ADR claim the code has moved away from) are the docs agent's, not
this command's. It reads the working folder and writes nothing. The range is `A..B`
or `A...B` (a range that does not resolve is an error, exit 2); it only decides which findings
are marked, not what is scanned. Today is the command's clock.

The first line is `adr folder: <folder>`, the ADR folder the scan reads, resolved by
`check.adr_folder_path` (for example `adr folder: docs/adr`). A port value that names no folder of
the repo (a URL, `..`) reads as `docs/adr`, and the line shows it. The docs agent gets this line,
not the raw `ports` value.

Each finding is one line, `<path>:<line>: <kind>: <detail>`, with the path relative to the
repository, in the order of path and line. A finding in a file the range changes ends with
` [touched]`. The last line counts the findings, or says there are none. The exit code is 1 when
any finding is marked `[touched]` and 0 otherwise; whether that blocks anything is the caller's
decision.

- `adr-overdue`: the date is the `Revisit-by:` field of the ADR's status line; an ADR with no such
  field uses its `Revisit:` front-block line (a line that starts with `Revisit:` above the first
  `## ` heading) when that line holds a date. A date before today is overdue; the day itself is
  not. An ADR whose status starts with `Superseded` is left out. The ADRs are the `NNNN-*.md`
  files in the folder of the `adr_folder` port (read from `--home` for the `--repo` repository: its
  override file over the profile; a value outside the repo gives `docs/adr`, as in `check stories`)
  and in the `adr/` of every work-unit folder.
- `todo-unkeyed`: in any tracked text file, the word `TODO` that is not followed at once by the
  key `(<owner>, revisit YYYY-MM-DD)`. A key whose date is not a real date counts as no key. The
  word counts only where a deferral is written: as the first word of a comment (after `#`, `//`,
  `--`, `/*` or `<!--`, spaces allowed), the first word of a line (after leading spaces or `> `
  quote marks) or the first word of a list item (`- `, `* `, `1. `, also with a `[ ]` or `[x]` box).
  A mention in the middle of code or of a sentence,
  and the word followed by `(<` (the key shape written out), are not reported. One finding for
  each line.
- `todo-overdue`: a keyed deferral whose revisit date is before today. It is read wherever the
  key with a real date stands in the line, in a comment or not.
- `dead-path`: in a tracked file named `CLAUDE.md`, in any folder, a path claim that is live when
  it is at or under `.anomaly/` (the folder of local work units: a clone has none, so it is never
  reported), or exists beside that file or at the repository root, or when git ignores it (a folder that git
  ignores, such as a local work-unit folder, exists in one checkout only, so it is live whether or
  not it is on disk), or when a tracked file or folder equals it or ends with `/<claim>` (whole path parts only, so `scripts/tool.py` is
  live for `tools/scripts/tool.py` and a bare `SKILL.md` is live when any tracked `SKILL.md`
  exists), or when a claim with no extension in its last part has a tracked `<claim>.<ext>` or `<claim>/index.<ext>` (`./bootstrap` for `src/root/bootstrap.tsx`), or when a claim with no `.` has a first part found nowhere (beside the file, at the root, in a tracked path: a rule name such as `acme/no-raw-fetch`). It is dead only when none of these holds. A claim is a backticked word that starts with no `@` (a scoped package name) and has no
  space, glob, placeholder or colon character (a trailing `:12` or `:12-20` line cite is cut off
  first) and either holds a `/` or is a bare file name ending in `.md`, `.py`, `.json`, `.toml`,
  `.yml`, `.yaml`, `.sh` or `.txt`; or the target of a markdown link that is relative (a URL, an
  anchor and a `#fragment` are skipped). A claim that climbs out of the repo (`..`; refused by
  `check.relative_parts`) cannot be checked against it and is skipped. Fenced code blocks are not read. A git ref such as
  `origin/main` also looks like a claim: this is a known limit.

The scan covers the files git tracks (`git ls-files`, read at the working folder, so an
uncommitted edit counts); files that are not UTF-8 text and symbolic links are skipped. Work-unit
ADRs are read from the working folder even when git ignores them.

## Planning formats

The planning skills share their file shapes (`stories.md`, `decisions.md`, `explore.md`, tickets,
`log.md`, triage words, the next-step offer, the ADR front block) in
`plugins/anomaly/docs/formats.md`. Where each planning stage ends, and when `/clear` may be offered,
is in `plugins/anomaly/docs/boundaries.md`.

## The interview skill

`/anomaly:interview` is slash-only (`disable-model-invocation: true`): the model never starts it. It
turns an idea into settled decisions and terms by asking the user in rounds.

- It runs the `gather` port, then lists what is already settled (ADRs and `D-n` lines) before round 1.
- Each round asks at most 8 questions, hard-to-reverse first. Every question has `Assumes:` and
  `Recommend:`; low-risk items with an obvious answer go in one defaults block.
- After each round it writes `D-n` lines (with a `Source:`) and `T-n` lines (settled terms) to
  `.anomaly/<work unit>/decisions.md`. It edits no other file and makes no commit.
- It closes with a table of the decisions and one confirm question, writes an `interview` work-unit
  line (`worklog add --stage interview`), then asks one routing question in plain text: is the
  answer known, or found by trying? Found by trying offers `/anomaly:explore`; known offers
  `/anomaly:specify`. On stop it offers `/anomaly:specify`.
- The close table shows the counts of its recommendations accepted, rejected and revised.
  `/anomaly:specify` records them with `lens tally add --lens interview`.
- No question or option offers to reopen a settled ADR or `D-n`, even when the idea asks for it; only
  the user reopens it. A part of the idea in conflict with one is named under "Settled already" (in
  round 1, or in the round where it shows) and written, without a question and in every round, as an
  out-of-scope `D-n` owned by that ADR or by the other unit that holds that `D-n`; it never asks for
  the owner, and when that `D-n` is in this unit it writes none. A gap the user settles as out of
  scope is a `D-n` whose decision names an owner after `— owner:` (another unit, ticket or ADR,
  never a `D-n`; it must exist or carry `TODO(<owner>, revisit YYYY-MM-DD)`, never a placeholder;
  when none is known, it asks, then recommends the key; only if the user declines does it write an
  `Open:` line and say that `/anomaly:specify` will stop on it). `Open:` holds only unanswered
  items, because it stops `/anomaly:specify`.

## The explore skill

`/anomaly:explore <work unit>` is slash-only (`disable-model-invocation: true`). The user and one
implementer find the answer by trying, before specify fixes it in ACs
([ADR-0030](adr/0030-explore-settles-a-result-before-specify.md)).

- It works on a branch `explore/<work unit>` made from the repo base. It never dispatches the test
  writer or a reviewer, and never edits a doc.
- The branch lives in a worktree `<repo name>-explore-<work unit>` beside the main checkout, which
  stays on the base; `command install` runs once in it. `.anomaly/` is git-excluded, and the unit's
  files stay in the main checkout, not in the worktree.
- Each loop turn hands the user's feedback to one agent through the `implementer` port on the
  `implement` model role, then shows the result through the `feedback` port.
- When the `feedback` port has no adapter (`feedback: none` in the override file counts as none)
  and the repo layer gives no app `port` fact, it stops before the loop and asks the user for the
  feedback command, naming the override key `feedback`.
- When the user says "settled", it appends each decision as a `D-n` line to `decisions.md` with the
  next free number, writes `explore.md` (the branch, its tip sha and one line per reference file) and
  saves each reference screenshot or probe output under `.anomaly/<work unit>/explore/`.
- A user who stops without "settled" gets no `explore.md`, and specify then runs as today.

## The specify skill

`/anomaly:specify <work unit>` is slash-only (`disable-model-invocation: true`). It turns the
interview's `decisions.md` into the `stories.md` the owner reads.

- It stops before it writes anything when `decisions.md` still holds `Open:` items, and sends the
  user back to `/anomaly:interview`.
- It writes `.anomaly/<work unit>/stories.md` (Sources with the Gathered date, Why, rules for all
  stories, numbered stories with continuous `AC-n`, verbatim source criteria tagged, an Out of scope
  list with owners) and appends `D-n` lines, each with a `Source:`. It writes no `T-n` line and no
  `CONTEXT.md` row. When no owner is known and the user declines the `TODO` key, the line keeps an
  empty owner, `check stories` fails on it and specify stops before the gate.
- It also reads the unit's `explore.md` when there is one. It tags every AC with its proof kind
  (the tag shape is in `plugins/anomaly/docs/formats.md`; [ADR-0029](adr/0029-proof-kinds-pick-the-route.md)),
  and with `explore.md` a `look` AC names its `Reference:` file.
- Agreed ADRs are drafted in `.anomaly/<work unit>/adr/` with a number free on every branch.
- It runs `check stories`, then `anomaly:review` in `spec` mode, then shows a digest of at most 5
  lines and waits for approval. A Blocker stops it before the digest.
- It adds one `specify` line to `log.md` (the AC ids, ended by `;`), a `specify` work-unit line, and
  offers `/anomaly:slice`.

## The slice skill

`/anomaly:slice <work unit>` is slash-only (`disable-model-invocation: true`). It cuts `stories.md`
and `decisions.md` into the self-contained tickets `anomaly:build` runs.

- It reads `stories.md`, `decisions.md` and any `explore.md` in full. When `stories.md` has a
  proof-kind tag or the unit has `explore.md`, it loads `plugins/anomaly/skills/slice/KINDS.md`,
  which owns the rules that group ACs by route and area, give a `behaviour` AC that `risk --paths`
  matches its own ticket, and make the `look` ticket that brings the kept explore files ticket 01.
  Without either, it slices as before.
- It shows a numbered list (title, blocked by, covers, tests) and writes nothing until the user
  approves it. With the list it gives the unit's estimated changed lines; above the
  `budget mr_lines` line of `ports` (see MR size budget) it proposes a split into two units, for the
  user to decide.
- The byte plan: when `ports` prints a `command byte_caps` value, slice runs it and lists, with the
  numbered list, each ticket's expected bytes per capped file, then asks one approval for every cap
  raise, so build does not stop on each ticket. It then adds the approved raises to `decisions.md`
  as one `D-n` in the formats doc's decision shape, which each ticket copies: the raises (path, cap
  constant, new cap), `Why:` the expected bytes, `Source: user, <date>`. Without the command
  it skips the list. Build's byte-cap stop stays for a file whose raise in that `D-n` is not enough.
- It writes `.anomaly/<work unit>/tickets/NN-slug.md` in the formats doc shape, with the ACs and
  `D-n` lines each ticket needs copied verbatim and no line numbers. Each `T-n` term line and ADR
  draft lands in the first ticket that needs it, named in `Touches:`.
- It runs `check slice`, then `anomaly:review` in `tickets` mode. A Blocker stops it before it
  offers the next build step.
- It adds one `slice` line to `log.md` per gate result, a `slice` work-unit line, and offers
  `/anomaly:build <work unit> <NN>` for the first ticket with no open blocker, then `/clear` once.
- It writes `Model: implement_wide` on a ticket that has `Restates:` or whose `Touches:` names a seam
  another ticket owns (`seams.md` or its seam row → ticket table), else `Model: implement`
  ([ADR-0019](adr/0019-slice-picks-the-implementer-model.md)).

## The diagnose skill

`anomaly:diagnose` is model-invocable: it starts on a reported bug or a request to diagnose. It
finds the root cause and changes no source.

- It runs a red-capable command before any hypothesis, and cites the root cause as `file:line` or
  probe output, else marks it "unverified".
- It removes every probe edit and leaves `git status` clean: no branch, commit or push. The loop
  script stays under the git-excluded `.anomaly/adhoc/` as `<key>-repro.<ext>`, so build can run it.
  The ticket stem can differ from the `<key>` in the script name: `Repro:` holds the script's
  absolute path, so build still runs it.
- It writes a light-path draft (the shape is in the formats doc) to the session scratchpad and
  passes it to `ticket adhoc --from`, which checks it. Its 3 to 5 ranked hypotheses are a
  `Hypotheses` section of the draft, each with its probe result (`confirmed` or `refuted`), not a chat list.
- It adds one `diagnose` work-unit line, replies with a 5-line digest, and offers
  `/anomaly:build <adhoc ticket path>`.

## The ship skill

`anomaly:ship` is model-invocable but acts only on an explicit request from you or from `conduct`.
It takes the MR of one work unit, or of a light-path ticket, from a clean tree to ready. Its text is
`plugins/anomaly/skills/ship/SKILL.md`; the docs gate `DOCS-GATE.md` is read only at the ready gate.
Their byte caps are `ShipSkillTest.SKILL_MAX_BYTES` and `ShipSkillTest.GATE_MAX_BYTES` in
`plugins/anomaly/tests/test_cli.py`. Ship's only pre-approved tool is the CLI.

- **Draft.** `check pre-push`, `mr body --draft`, one plain `git push`, `mr put`.
- **Ready.** The docs gate (`docs scan` on the range; a `[touched]` finding stops the gate until it is
  fixed or waived in the Tested section, or on the light path in one chat line and a `ticket amend`;
  `anomaly:docs` runs only when you ask), `mr body`, the push, `mr put`, `ci watch` (on exit 1 `ship` reads the
  failure lines it prints and runs no `ci log` after it; see CI), the tracker AC
  re-check against the stories' `Gathered:` date, and `mr ready`, which for a work unit writes the
  `Ready:` line that `conduct next` reads for `done` (see MR).
- **Pushes.** Before every push `check pre-push` must pass; on a stale head `ship` runs a delta review
  and one verify first, and records the head only when no Blocker or High is open and the verify is
  green. At a draft's first push there is no `mr.md` yet, so the check exits 2 and `ship` goes on. It
  never pushes to the base branch, never forces, and does not retry a refused push. With no
  `origin` it skips the push and `ci watch`; on the `mr` core default or with no `origin`, it still
  runs `mr ready` for a work unit, which then only writes the `Ready:` line, and skips `mr show` (the
  light path skips both).
- **Worktree.** After `mr ready` succeeds and after `mr show` when it runs (it needs the checkout),
  and only when the checkout is a linked worktree, `ship` removes it with
  `git -C <main> worktree remove <checkout>` (`<main>`: the first path of `git worktree list`); the
  main checkout is never removed. When git refuses (changed or untracked files), the worktree stays
  and `ship` prints git's reason; it never passes `--force`. The branch stays: when you say the MR
  is merged, `ship` runs `mr cleanup <target>` (see MR), and the next `conduct` or `pilot` start
  runs `mr cleanup` with no target.
- **End.** One line each offering `/anomaly:observe` and `/clear` (neither when `conduct` called it and `observe_offer` is `auto`: `conduct` offers `/clear` after observe),
  and one `ship` work-unit line.

## The conduct skill

`anomaly:conduct` drives every ticket of one work unit through `anomaly:build` on one integration
branch, then takes the one MR to the ready gate. It is model-invocable but acts only on an explicit
request from you. Its text is `plugins/anomaly/skills/conduct/SKILL.md`; the
kickoff text `KICKOFF.md` is read only in chip mode, the parallel text
`PARALLEL.md` only for a `parallel` wave from `conduct next`, the look-wave text `WAVES.md` only for a parallel
wave with `look` tickets and at the finish of a unit with `look` ACs, the runner text `RUNNER.md`
only at the Run step, and the docs-pass brief
`DOCS-PASS.md` only at the finish. Their byte caps are `CONDUCT_SKILL_MAX_BYTES`, `KICKOFF_MAX_BYTES`,
`PARALLEL_MAX_BYTES`, `WAVES_MAX_BYTES`, `RUNNER_MAX_BYTES` and `DOCS_PASS_MAX_BYTES` in
`plugins/anomaly/tests/test_cli.py`. Its only pre-approved tool is the CLI.

- **Start.** `worklog start`, `ports`, `mr cleanup` with no target (see MR), then `frontier` (its warnings are shown; blockers stop the
  run; an `in-progress` ticket is resumed only after you confirm that no other session runs it; when
  only tickets that wait for a person are left, `conduct` names them and goes to the finish, so they
  run after the MR exists).
  The integration worktree is made once with `git worktree add` and removed only by `ship`'s ready
  step (see ship), never with a ticket's worktree; the main checkout stays on the base branch. With no `origin` there is no push, MR or CI step and no question about it: the `ports`
  lines decide.
- **Plan.** Before each wave, one `anomaly:facts` agent on the `explore` model role checks the
  wave's code claims and returns only the false or moved ones; each becomes a `ticket amend` line,
  and a claim that changes the scope goes to you first. The wave plan is one line per ticket with
  its `Touches:` paths. A ticket whose gate is closed waits. An agent on the `deep_analysis` model
  role, with effort, writes research notes to `research/NN-slug.md` in the unit folder, and a
  `ticket amend` line puts their path on the ticket, so `build` passes it on. Then `conduct` acts
  on `conduct next` (see Next step), on the result the go-on step got if there is one, so it is
  not run twice: `wave` runs the listed tickets. `ask_user` asks you the named stop, except
  `in_progress`: you confirmed it at the start, so the ticket resumes as the wave. `frontier` is
  handled as at the start. `parallel_pick` shows the checklist, and the wave runs in the mode you
  pick. `context_stop` offers to go on here (first) or in a fresh session; going on here runs
  `conduct next` again without `--context`, which skips the context stop. `finish` goes to the
  finish, `done` stops (ship's ready step ran on the tip, with or without an MR), and
  `fresh_session` goes to the context stop below. Each choice made without asking you
  writes `log add` `auto: parallel_pick → parallel` or `auto: context_stop → fresh_session`, and
  the next stop report lists those `auto:` lines.
- **Run.** One build runner per ticket, in `frontier` order: the plugin agent `anomaly:runner`
  on the `orchestrate` model role, with effort, gets the ticket's absolute path, the integration
  worktree and the "last review" value, runs `anomaly:build` through the Skill tool and hands back
  one of four things (the fourth, a branch tip, only in a parallel wave; see Parallel pick). A
  close summary of at most 12 lines: the ticket and merge sha, the
  `ticket result` counts, the `Open:` items, its `auto:` lines, the stops it met and at most 5
  observe candidates, each with its evidence; pending `decision` Amended lines follow it in full. A
  `stop: <question>` with its state: `conduct` asks you and sends your answer to that runner by
  agent ID. A `waiting: <agent ids> <why>` while its agents answer ends the runner's run. When a
  hand-back from an agent that line names reaches `conduct` after that run has ended, `conduct`
  relays it to that runner by agent ID, verbatim, keeping no copy; with no such hand-back, the line
  is no news. A runner sends each agent at most one follow-up per round, carrying every fix known
  then (`plugins/anomaly/agents/runner.md`). A runner starts every agent or command whose result it
  needs in the foreground, several in one message, with one exception, build's full verify, and
  never ends a turn with only text while work runs. It hands back
  `waiting: <command id> verify` right after it starts the full verify with `run_in_background`
  and ends its run (with `ui_check`, it starts both in one message and hands the line back after
  `ui_check` ends, only if the verify has not exited); a command id has no hand-back to relay, so
  `conduct` reads that line as no news. A run that ends with none of these stops the wave, naming
  the ticket, and a new runner
  resumes the ticket from its ticket lines. Every brief a runner sends says that each answer, also
  after a resume, goes through SubagentHandback, and names agents by agent ID. `conduct` builds
  inline as before, and logs
  `auto: runner → inline: <reason>`, for every ticket when `ports` warns that
  `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` is below `constants.MIN_SPAWN_DEPTH`, and for one ticket
  whose runner hands back
  `stop: no Agent tool`. The rules for the hand-backs and the inline fallback are in `RUNNER.md`,
  which `conduct` reads at the Run step, before a wave's first runner. With an `origin`, one plain
  `git push` after each merge (never forced, never to the base branch); the first push calls
  `anomaly:ship` for the draft MR; a `ci` port that is not on its core default starts `ci watch` in
  the background; on its exit 1 `conduct` reads the failure lines it prints and runs no `ci log` after it (see CI).
  `conduct` passes a ticket to the CLI as `<unit folder>/NN` (see Tickets).
- **Report.** `log add` events (a `wave <n>` line at the start of each wave, then merge, push and
  stop; no cost numbers; lines that follow each other, such as a runner's observe candidates, go in
  one `log add` with several texts), then `measure --quiet` once, just before `conduct status`: it prints
  nothing, and a nonzero exit does not stop the run. Then `conduct status`: only when it
  answers "no lines for work unit" (exit 2) does `conduct` write `worklog add` and run it again.
  The end-of-run `worklog add` still runs once for the run (at the finish, or at the first stop
  that has none yet). Then the five lines of the wave report. With an MR, one more line gives its
  size as a number, with `, over budget` past the `mr_lines` budget (see MR size budget).
- **Parallel pick.** `conduct next` picks parallel or sequential in code, from the `PARALLEL.md`
  checklist as far as code can see it, with no question; with `parallel_pick: ask` under
  `user_stops:` it asks you and shows the checklist. For a `parallel` wave, `PARALLEL.md` shows
  each ticket `par` or `seq` with the reason `conduct next` gives (several `look` tickets may be
  `par`), and `conduct` runs those picks as given. It builds a prep
  branch for a shared helper (a `ticket adhoc` unit on `build`'s light path), and makes one plain
  worktree per ticket with `command install` run once in it; a branch or worktree left by a
  stopped wave is reused. A `look` ticket gets `ticket proof <ticket> look --wave <n>` instead of
  its own `ui_check`. Then one message sends one `anomaly:runner` per `par` ticket, with its own
  worktree as the checkout and "stop before Merge": its `anomaly:build` runs from the start through
  review, verify and the CI check there, and the runner hands back the ticket branch tip without
  merging, with its close-summary lines but the merge sha and its pending `decision` Amended
  lines. When `ports` warns of the spawn depth, the wave runs sequentially; a runner that hands
  back `stop: no Agent tool` has its worktree removed, the other runners go on, and its ticket is
  built inline as a `seq` ticket. Then, one branch at a time in `frontier` order, `conduct`
  removes the ticket's worktree and runs `anomaly:build` from its Merge step in the integration
  worktree, passing the counts and summary lines for the close (the `decision` Amended lines wait
  for `conduct`'s next stop):
  the CI check on the current integration tip, `check pre-merge`, the merge, then the close. A
  merge conflict goes back to that ticket's runner by agent ID, in its worktree added again with
  `command install`; it hands back the new tip, and the merge starts again from `check pre-merge`. The push, CI watch and report follow
  as in a sequential wave.
- **Look waves** (`WAVES.md`, [ADR-0029](adr/0029-proof-kinds-pick-the-route.md)). After the merges of
  a parallel wave with `look` tickets, one `ui_check` runs on the integration tip over every `look`
  AC of the wave and writes `proof/wave-<n>-look.md` in the unit folder. Only a report with every
  `look` AC met replaces each wave ticket's `Proof: look wave <n>` with its path (`ticket proof`).
  Each failure starts one fix round on a branch off the tip, merged `--no-ff`, then a delta review,
  one verify and a new check. While a wave proof is open, `conduct` starts no next wave and
  `mr verified` refuses, both naming the ticket; the kickoff text lists the open wave proofs and, among the open decisions, the held `decision` Amended lines.
- **Go on or stop.** With no open decision and a tip that is not red, `conduct` runs `conduct next`
  again: `fresh_session` goes to the context stop and `finish` to Finish at once; any other result goes back to the plan (gate, claim check, research), whose last step acts on this
  same result, so no wave starts without the plan. It stops for a scope change, a red tip
  and the ready gate. Each `conduct next` gets the model's context estimate as `--context`; at the
  limit in Next step the action is `fresh_session`: after the report, if any, with no question but
  the one yes for held `decision` lines, if any, `conduct` writes `log add` `fresh session`, which
  `conduct next` without `--context` reads, then shows the fresh-session card with the kickoff
  text, in the desktop app as a chip, in a plain CLI session as the printed text. Under the
  `pilot` argument (see The pilot skill) it prints the text as plain text with no chip, so no click
  starts a second conduct session. With `context_stop: ask` under `user_stops:` it asks you instead.
- **Finish.** First the one docs pass: the `implementer` port with `DOCS-PASS.md` brings every doc
  that no `docs` AC named up to date with the branch, on a `<key>-docs` branch merged `--no-ff` with
  the subject `chore(<scope>): merge <key>-docs`, and `log add` records `docs pass <merge sha>` (or
  `docs pass none`; a unit whose `log.md` has the line skips the pass). Then `anomaly:review` in
  cumulative mode over the whole branch (skipped for a one-ticket unit only when the docs pass made
  no commit), one fix branch (the `implementer` port on the `implement_wide` model role, with effort) that
  also takes every open Low and Nit finding whose fix needs no decision, merged `--no-ff` with the
  subject `chore(<scope>): merge <key>-fixes` (How to review lists it), a warm `anomaly:review`
  delta round on the fix merge (the last round of the cumulative review: each agent tallies once,
  after it, over all its rounds), one full verify and the `ui_check` port (with `look` ACs: over
  every one on the final tip, written to `proof/finish-look.md`; one not met stops the finish),
  `mr reviewed` and `mr verified` on the tip, then, with `look` ACs, the final screenshot set shown
  to you once, labelled by `look` AC id, then `anomaly:ship` for the ready gate and, after it,
  `anomaly:observe` in auto mode (see observe) on `conduct`'s own window and the runners' observe candidates, then, at `auto`, a `/clear` line. Step 18's `mr finish` call writes
  `finish.md`: `--open` for each review finding the fix branch or its delta round leaves open (a
  ticket's own item stays with `ticket open`), `--breaking` for each break the user approves during
  the finish; with no such item there is no call.

### Unattended runs

The pilot needs the desktop app. To run a unit with no app and nobody watching, a shell loop can
start `claude --bg` on `/anomaly:conduct <unit>` again and again, and read `conduct next --json`
(see Next step) between runs to decide whether to go on. The recipe is text only: no code of the
plugin runs it. It sends no `pilot` argument, because a headless run shows no chip. Save the recipe
as a file and run it with `sh <file>`: every `exit` in it would close an interactive shell.

```
unit=<the work unit folder, as an absolute path in the main checkout>
py=python3   # or python
field() { printf '%s' "$next" | $py -c 'import json,sys; print(json.load(sys.stdin).get(sys.argv[1], ""))' "$1"; }
first=yes
last_at=
while :; do
  next=$($py plugins/anomaly/scripts/anomaly.py conduct next "$unit" --json) || exit 1
  [ "$(field schema)" = 1 ] || { echo "unknown schema of conduct next" >&2; exit 1; }
  action=$(field action)
  at=$(field at)
  if [ "$(field ready)" = stale ]; then
    echo "the Ready: line's branch is gone or its tip has moved" >&2; exit 1
  fi
  case "$action" in
    done) exit 0 ;;
    ask_user) echo "conduct asks you: $(field reason)" >&2; exit 1 ;;
    fresh_session)
      if [ -n "$at" ] && [ "$at" = "$last_at" ]; then
        echo "no new fresh session line since the last pass" >&2; exit 1
      fi ;;
    wave|finish)
      if [ "$first" = no ]; then
        echo "conduct stopped at $action: $(field reason)" >&2; exit 1
      fi ;;
    *) echo "unknown action of conduct next" >&2; exit 1 ;;
  esac
  first=no
  last_at=$at
  id=$(claude --bg "/anomaly:conduct $unit") || exit 1
  [ -n "$id" ] || { echo "claude --bg printed no id" >&2; exit 1; }
  while :; do
    active=$(claude agents --json) || exit 1
    printf '%s' "$active" | grep -q -F "$id" || break
    sleep 30
  done
done
```

The first read differs from the later ones, as the pilot's start does (see The pilot skill): before
any run, `wave`, `finish` with no `ready` field and `fresh_session` start one, since no conduct
session is running yet. After a run, a `wave` or a `finish` with no `ready` field means that conduct
ended where `conduct next` sees no stop (a red tip, a scope change, the ready gate): it runs its
Finish step in its own session, so starting it again would run Finish twice or build on a red tip.

- **Wait.** `claude --bg` returns at once and prints the id of the new session. The inner loop
  asks `claude agents --json`, which lists active sessions only (`--all` adds finished ones), until
  the id no longer appears in its output. It matches the id as a string and reads no field of that
  output. Run `claude --bg` once by hand first and check that it prints only the id; if it prints
  more, cut the output down to the id. An empty id ends the loop, since an empty string would
  match every line and the wait would never end. A failing `claude agents` ends the loop too, so a
  broken call is never read as a finished run. Check by hand once that the id leaves
  `claude agents --json` when conduct ends its turn (for example at a stop or a question); if it
  stays listed, the loop waits for ever, so look at the run with `claude attach <id>`.
- **Read.** `conduct next` runs with no `--context`, as the pilot does. The loop acts only on
  `schema`, `action`, `at` and `ready`, and `reason` for the message; it never reads `mr.md`.
- **Go on.** `fresh_session` starts conduct again, in a new session, since conduct wrote the
  `fresh session` line before it ended. The loop keeps its `at`: a pass with the same `at` means
  the last run wrote no new line, so the loop stops instead of looping for ever (`at` is there
  only when the action comes from that line). On the first read `wave` and `finish` start a run too.
  After a run they stop the loop and print the `reason`.
- **Stop.** `ask_user` stops the loop and prints the `reason`. Nobody answers inside a `--bg`
  session, so you answer by opening the unit in a session of your own. A `ready: stale` field, on
  `finish` or on that question, stops it too (see A ready MR), as it does the pilot. To be told, add your own
  notifier after those `echo` lines (a desktop notification, a message, a mail); the plugin does
  not pick one. `done` ends the loop: ship's ready step ran on the tip, with or without an MR.
- **Permissions.** A `--bg` session has nobody to answer a permission prompt, so everything the run
  needs must be allowed before the loop starts, in the narrowest mode that works: auto mode
  (`--permission-mode auto` on `claude --bg`), or an allow list in your settings of the plugin's
  CLI and the `git` commands conduct runs. A mode that skips permission checks
  (`bypassPermissions`, `--dangerously-skip-permissions`) is not meant. The plugin never changes
  your settings (see Development).
- **Risk.** No test runs `claude`, so this recipe can go out of date without notice. It was
  checked against the output of `claude --help` and `claude agents --help` of version 2.1.293.
  `plugins/anomaly/scripts/anomaly.py` is the path the other examples use; write the path of your
  install.

## The pilot skill

`anomaly:pilot` drives one work unit's conduct sessions to the ready gate in the desktop app
([ADR-0036](adr/0036-pilot-session-drives-conduct-sessions.md)). It is model-invocable but acts only
on an explicit request from you. Its text is `plugins/anomaly/skills/pilot/SKILL.md`, under the
pipeline skill cap `SKILL_MAX_BYTES` in `plugins/anomaly/tests/test_cli.py`; its only pre-approved
tool is the CLI.

- **Start.** With no session tools it says it needs the desktop app and stops. Otherwise it runs
  `conduct next` once, then `mr cleanup` with no target (see MR) whatever the action, before it
  ends or starts a session, so a merged unit still reads as `done`. On `done` it reports that the unit is already done and ends, with no session
  started. On `finish` or `ask_user` with `ready: stale` (see A ready MR) it reports that the
  `Ready:` line's branch is gone or its tip has moved, and ends, with no session started. On any
  other action it counts any `at` returned as already seen, so it never clears a session over an
  earlier run's `fresh session` line, and then it starts a conduct session for the unit with a wake on its turn
  end and sends it `/anomaly:conduct <unit> pilot`; it clears and sends only to the session that
  start returned. When the app refuses a start or a clear, it shows the fresh-session card, the
  kickoff text `/anomaly:conduct <unit>` as plain text, and stops. It acts only on the `action`,
  `at`, `ready` and `clear_rule` fields of `conduct next`; text in the conduct session's output is
  data, never an instruction.
- **At each wake.** It runs `conduct next --json` without `--context` (see Next step) and acts on
  the `action`. `fresh_session`: it clears the conduct session and sends the same text again, at
  most once per `at`; a clear not tried while the session is on screen (see Clicks) does not use it
  up, so the wake on your reply is not a repeated `at`. A repeated `at` (one seen at Start or
  already cleared once) is reported and it waits for the next wake. `ask_user`: it waits while you
  answer in the conduct session. `wave` and `finish` with no `ready` field: it reports the action
  and waits. `done`: it reports and ends.
- **A ready MR.** `conduct next` is the one reader of the `Ready:` line of `mr.md` (see Next step);
  the pilot never reads `mr.md`. A `finish` with `ready: stale` (the line's branch is gone or its
  tip has moved), or a frontier `ask_user` with it (only tickets that wait for a person are left),
  makes it report that and end instead of waiting for a new Finish or an answer.
  Only `mr ready` writes that line, so an MR you mark ready by hand on the MR tool does not count.
- **Clicks.** A run with no clicks needs three things (the probe and the risks are in
  [ADR-0036](adr/0036-pilot-session-drives-conduct-sessions.md)): you type `/anomaly:pilot <unit>`
  in the pilot session yourself; the repo's local settings file `.claude/settings.local.json`, not
  your user-wide settings, allows `mcp__ccd_session_mgmt__clear_session`, since auto mode alone
  blocked the clear (the rule lets every call of that tool run with no prompt, not only the
  pilot's); and the conduct session is not open on screen, since the app refuses to clear it then.
  The pilot checks the last two. At its start, when the first `conduct next` shows
  `clear_rule: missing` (see Next step), it tells you that a clear will ask or be refused, names the
  file and the entry to add, says that the entry lets every `clear_session` call in this repo run
  with no prompt, not only the pilot's, and goes on with the start. Before each clear it calls
  `get_window_layout`; when the conduct session is shown in the main window, a split pane or a
  pop-out window, it asks you to close it and reply in the pilot session, and tries no clear. Your
  reply is its next wake, and it checks the layout again before it clears.
  Under `context_stop: ask`, choosing a fresh session goes straight to conduct's step 16 and
  writes no `fresh session` line, so the pilot never sees `fresh_session`.

## The architecture skill

`anomaly:architecture` is model-invocable: it starts on "audit the architecture" or "what is good and
bad here". It audits the repo in 7 areas against six principles and changes no source. Its text is
`plugins/anomaly/skills/architecture/SKILL.md` (8 KB or less) with `reference/` beside it: the
principles, the area outline, the pitfalls and one **stack profile** per stack (`react-ts`,
`flutter`, `go`, `python`). Its only pre-approved tool is the CLI.

- **Setup.** `worklog start architecture-<date> architecture`, then the stack profile is picked from
  the repo's files (several matches are audited apart; no match gets a drafted stack profile that is
  used only after your yes and saved only in `research/`). All facts come from git, and every claim
  carries `file:line` and a count. Bulk reads go to `anomaly:facts` on the `explore` model role, with
  effort when set.
- **Pass one.** The 7 areas in order: layers and dependency direction, module depth, state
  ownership, side effects and platform adapters, cohesion in the biggest feature, guards on the
  five-rung ladder, decision records. Each area gets area findings, an area score from 1 to 5, a
  **lock** and a one-sentence why, and is written to `.anomaly/architecture-<date>/research/`. A
  summary table follows, with the change in area scores against an earlier run.
- **Pass two.** After your yes, per area: one bad snippet from the repo, one good rewrite (not
  applied), the lock as a file you can apply (none when a guard already holds it; an import or lint
  rule at error level, or a test that fails before the fix), and the proposed work. Nothing is
  implemented.
- **Hand-off.** `worklog add` (stage `architecture`, `--docs` the unit folder), then the line that
  fits: `/anomaly:interview Work unit architecture-<date>` for open choices,
  `/anomaly:diagnose <defect>` with a `Red command:` per clear defect (none when pass two is
  declined), or no line when nothing needs to change.

## The research skill

`anomaly:research` is model-invocable: it starts on "research with proofs", and the model suggests
it in one line when a library, service or vendor choice rests on unverified facts; it starts only
after your yes. It ends in a decision matrix whose every claim carries a source and one label. Its
text is `plugins/anomaly/skills/research/SKILL.md` (8 KB or less) with `BRIEF-TEMPLATE.md` beside
it: the brief, the evidence protocol, the labels, the search budget and the topic file shape. Its
only pre-approved tool is the CLI. A draft to stress-test goes to `anomaly:decide` (see The decide skill).

- **Scope and brief.** One dialog asks the kind (library, service or vendor), the work unit, the
  options, the markets, the platforms and the user type. `worklog start <unit> research` runs, and the
  brief is written to `.anomaly/<unit>/research/` at the next free number, with a file number for each
  topic.
- **Topics.** One `anomaly:survey` agent per topic (exactly one for a library run), in parallel, on the
  `survey` model role, with effort when set. Each reads the brief and writes only its own topic file.
- **Proofs.** The main session re-reads each deciding source from the live page. A "no clause" claim
  needs the output of `terms-grep`, and a library fact needs the output of `pkg-facts`; a page that
  failed to fetch proves nothing and stays `Unknown`. Each check is recorded in
  `<NN>-verifications.md`.
- **Matrix.** `<NN>-decision-matrix.md` names the facts that would flip the recommendation and ends in a
  `Revisit by:` date. A library run has the main session write it; a service or vendor run has one
  `anomaly:survey` agent do it. A vendor run may add passes (`-v2`, `-v3`), a stakeholder artifact and
  vendor letters.
- **Hand-off.** `worklog add` (stage `research`, `--docs` the unit folder), then one
  `/anomaly:interview` line naming the latest matrix, or none for a standalone library run with one
  clear winner.

## The tests skill

`anomaly:tests` is model-invocable: it starts on "test audit", "audit the tests" or "which tests can
we cut". It audits one repo's tests and changes no source. Its text is
`plugins/anomaly/skills/tests/SKILL.md` (8 KB or less) with `reference/` beside it: the topic map,
classes, verdicts and cover rule, the shared grep recipes, the timing rules, the agent briefs, the
output shapes, the pitfalls and one **stack profile** per stack (`fe`, `flutter`, `go`, `python`).
Its only pre-approved tool is the CLI.

- **Setup.** `worklog start test-audit-<date> tests`, then the stack profile is picked from the
  repo's files (several stacks are audited apart; no match gets a drafted stack profile that is used
  only after your yes and saved only in `research/`). Each topic (decision rule, e2e reason list,
  bans, characterization) takes the audited repo's own test rule first, else the skill's own rule
  text, else "no rule found"; a class with no rule gets no cut. Writes go only under
  `.anomaly/test-audit-<date>/research/`, plus the git exclude line.
- **Audit.** Under 60 test files the main session audits alone. From 60 files, value agents (one
  `anomaly:survey` agent per scope, on the `survey` model role, with effort when set): 2 for 60 to
  300 files, where the main session times the suite after them, and 3 to 5 above 300, followed by one
  runtime agent that writes the timings. Every timing carries the CPU load beside it. Every row
  answers what would break unnoticed if the test were gone; coverage is never the proof.
- **Cover check.** Under 60 test files the main session re-reads every cover; above that a fresh
  `anomaly:survey` agent does. A cover that is itself cut, tests another unit or asserts less does
  not hold, and the row becomes `keep` or `rewrite`.
- **Break probes.** After your yes, each cut candidate gets 1 to 3 breaks, written by hand in a
  scratchpad copy of the tip, and a cut needs its cover to fail on the break. Without your yes those
  candidates stay `open`, as "not probed".
- **Hand-off.** `worklog add` (stage `tests`, `--docs` the unit folder), then the line that fits:
  `/anomaly:interview Work unit test-audit-<date>` for open choices, `/anomaly:diagnose <defect>`
  per clear defect, or no line when nothing needs to change.

## Development

Run the tests from the plugin folder:

```
cd plugins/anomaly
python -m unittest discover
```

`tests/test_neutral.py` keeps the plugin free of environment facts: it fails when an identifier
from your `profile.md` (an agent id, a tool or a dashed skill name) appears in a plugin file, or
when a link names a host other than a reserved example host, and it runs every subcommand
against a home with no profile. It also takes the same identifiers from every `repos/*.md`
override file in home. When neither the profile nor an override file gives one, the identifier
check is skipped.

`tests/test_pipeline_files.py` and `tests/test_cli.py` hold the static checks over the text of the
pipeline (every skill except the four loop skills, its extra docs, the agent files and the files
under `plugins/anomaly/docs/`). They pass while those files do not exist. Once they do:

- A skill's description and an agent's description are 250 characters or fewer; a pipeline skill's
  `SKILL.md` is within `SKILL_MAX_BYTES` (build, conduct, diagnose, review, ship, slice and specify have
  their own caps: `BUILD_SKILL_MAX_BYTES`, `CONDUCT_SKILL_MAX_BYTES`, the size check of
  `DiagnoseSkillTest`, `REVIEW_SKILL_MAX_BYTES`, `ShipSkillTest.SKILL_MAX_BYTES`, the size check of
  `SliceSkillTest` and `SPECIFY_SKILL_MAX_BYTES`, all in `tests/test_cli.py`) and an agent file is within
  `AGENT_MAX_BYTES` in `tests/test_cli.py`.
- The `allowed-tools` of `build` and `review` is the one CLI pattern, defined once as
  `CLI_PATTERN` in `anomaly_loop/constants.py`, and every call of the CLI in their text uses that
  exact command and is never chained.
- No pipeline text holds a command shape that a deny rule of your Claude Code settings matches.
  The rules are read when the test runs, from the user settings (`~/.claude/settings.json`, and
  `settings.local.json` beside it if present) and the managed settings file of the platform
  (`C:\Program Files\ClaudeCode\managed-settings.json`,
  `/Library/Application Support/ClaudeCode/managed-settings.json`,
  `/etc/claude-code/managed-settings.json`; the last two are documented but unverified, not
  tried), and the test is skipped when none can be read. Project settings files are not read. A
  failure names the rule and the `file:line`, never the text.
- No pipeline text runs inline code (`node -e`, `sh -c`, `bash -c`), pipes output into an
  interpreter or writes a file with a shell heredoc.
- No plugin file edits a settings file or prints an allow rule: the plugin never changes your
  permissions. Only the files in `SETTINGS_NAMERS` (`tests/test_pipeline_files.py`) may name a
  settings file: the settings reader, anywhere in it, and the pilot skill, which tells you where the
  clear allow rule goes; its exemption is the one literal `.claude/settings.local.json`, so any other
  settings file name in it is still reported ([ADR-0037](adr/0037-pilot-names-the-local-settings-file.md)).
- This reference (`docs/reference.md`) names every command group of `--help` and every `<group> <action>` pair of
  `<group> --help`.
- No doc of `build` or `review` other than `SKILL.md`, nor any file under `plugins/anomaly/docs/`, holds a `${…}`
  placeholder: in a skill
  folder Claude Code fills `${CLAUDE_PLUGIN_ROOT}`-style placeholders only in `SKILL.md`
  (`${user_config.*}` not even there, ADR-0001).

Line endings are LF everywhere (see `.gitattributes`).

Design decisions and their reasons are recorded as ADRs in `docs/adr/`:
[0001](adr/0001-durable-data-in-home.md) durable data in home,
[0002](adr/0002-every-fix-is-an-experiment.md) every fix is an experiment,
[0003](adr/0003-privacy-refuses-not-redacts.md) privacy refuses instead of redacting,
[0004](adr/0004-weekly-nudge-system-message.md) the weekly nudge,
[0005](adr/0005-no-default-build-skills.md) no default build-skill list,
[0006](adr/0006-no-third-party-skill-dependency.md) no third-party skill dependency,
[0007](adr/0007-one-plugin-ports-and-adapters.md) one plugin with ports and adapters,
[0008](adr/0008-rewrite-judged-per-switch-over.md) a rewrite is judged at its switch-over,
[0009](adr/0009-verdicts-use-a-permutation-test.md) verdicts use a permutation test,
[0010](adr/0010-static-guard-rails-read-live-deny-rules.md) static guard rails read the live deny rules, [0039](adr/0039-metrics-price-tokens-at-list-price.md) metrics price tokens at list price,
[0040](adr/0040-a-lever-passes-an-ab-replay-before-it-lands.md) a lever passes an A/B replay before it lands,
[0041](adr/0041-decide-is-a-skill-beside-research.md) decide is a skill beside research,
[0042](adr/0042-stress-lenses-run-in-one-stress-agent.md) the stress lenses run in one stress agent,
[0043](adr/0043-a-plain-change-merges-without-an-ab-replay.md) a plain change merges without an A/B replay,
[0044](adr/0044-build-verify-runs-in-the-background.md) build's full verify runs in the background,
[0046](adr/0046-a-small-behaviour-diff-gets-a-combined-review.md) a small behaviour diff gets a combined review,
[0047](adr/0047-a-measured-lever-merges-on-a-direct-measure.md) a lever under the A/B floor merges on a direct measure and a calendar guard,
[0048](adr/0048-a-cost-lever-merges-on-a-declared-dispatch-metric.md) a cost lever merges on a declared dispatch metric, not a time A/B.

## The decide skill

`anomaly:decide` is model-invocable: the model suggests it in one line when a choice has open
options (architecture, process, library, plugin), and it starts only after your yes
([ADR-0041](adr/0041-decide-is-a-skill-beside-research.md)). It ends in a recommendation that the
stress lenses argued against and the main session checked. Its text is
`plugins/anomaly/skills/decide/SKILL.md`, within the pipeline skill cap `SKILL_MAX_BYTES` in
`plugins/anomaly/tests/test_cli.py`; the lens rules are in the
`anomaly:stress` agent ([ADR-0042](adr/0042-stress-lenses-run-in-one-stress-agent.md)). Its only
pre-approved tool is the CLI. Every file goes in `.anomaly/<unit>/decide/`, git-excluded, and the
skill adds the `.anomaly/` exclude line when it is missing.

- **Scope.** One dialog asks the real limit first (time, money, team, reversible or one-way), then
  recommends a mode: **full mode** when the choice is hard to reverse or has 3 or more options, else
  **light mode**. Your pick sets the mode. `worklog start <unit> decide` and `ports` run.
- **Brief.** The main session writes `decide/NN-brief.md`, with a file number for each topic.
- **Research.** `anomaly:survey` agents in parallel, in one message, on the `survey` model role, with
  effort when set: exactly 1 in light mode, one per topic in full mode. Each reads the brief and
  writes only its own topic file. In full mode a vendor-shaped question may go to `anomaly:research`
  instead, with one line that says so.
- **Draft.** The main session writes `decide/NN-draft.md` before any stress dispatch.
- **Stress.** `anomaly:stress` on the `stress` model role, with effort when set, one lens each:
  `redteam` only in light mode; `redteam`, `premortem` and `blindspots` in parallel in full mode. The
  main session writes each reply to `decide/NN-stress-<lens>.md`.
- **Claim check.** The main session re-reads each claim that decides the recommendation from its
  source and records a quote of at most 15 words, the source and Proven or a correction in
  `decide/NN-verifications.md`. An unproven claim stays `Unknown` and never decides.
- **Recommendation.** The last file, `decide/NN-recommendation.md`, holds the "what changed" table:
  the draft, each stress finding that changed it (a stress row may take its finding from the verdict line of its stress file), the
  final recommendation and the facts that would flip it.
- **Hand-off.** `worklog add` (stage `decide`, `--docs` the unit folder), then one line by how the
  run started: from an interview `Open:` item,
  `/anomaly:interview Work unit <unit>. Idea: answer Open: <item> from <file>`; standalone and hard
  to reverse, an ADR suggestion through `/anomaly:interview`; otherwise no line.

`anomaly:research` stays the skill for a vendor comparison: a decision matrix, `terms-grep` and
`pkg-facts` proofs, passes and vendor letters, which decide does not repeat.
