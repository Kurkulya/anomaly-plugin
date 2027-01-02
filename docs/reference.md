# anomaly reference

An AI-independent feedback loop and development pipeline CLI (`anomaly`) with thin **host** integrations (`claude`, `antigravity`, `codex`, `generic`) under `plugins/anomaly/anomaly_loop/hosts/<host>/` (`cursor` falls back to `generic`). A **host** is the AI runtime that loads skills and runs commands, distinct from an **adapter** (a `ports.py` environment tool value injected through `profile.md` or a repo override). A **feedback loop** measures (on hosts with a transcript importer), observes and calibrates how you work: the agent's environment, the workflow, cost and speed, and the loop itself. A **pipeline** takes a piece of work from an idea to a reviewed, ready merge request. The vocabulary is in [CONTEXT.md](../CONTEXT.md).

The loop keeps one backlog of **anomalies** (things that went wrong, and wins worth keeping) and runs over it:

1. **measure** turns session transcripts into numbers on hosts with a `TranscriptImporter` (`claude`), at no model cost.
2. **observe** looks back over a session and records anomalies (works on every host).
3. **calibrate** is the weekly review: it ranks the backlog, helps you fix a batch of problems, and records the batch as one experiment that is checked against the numbers later.

Two more pieces sit around the loop. **assess** judges something new (a link, a text, an opinion) against the recorded evidence and keeps the verdict as an idea. A once-a-week **nudge** tells you in the first session of the week when the backlog needs you. The loop never reads the product work itself, only session transcripts/CLI records and its own files.

The pipeline runs one **work unit** (a feature, kept in `.anomaly/<work-unit>/`) through its **stages**:

1. **interview** turns an idea into settled decisions by asking you in rounds. When the answer is found by trying, **explore** runs next: you and one implementer loop on a throwaway branch until you say "settled".
2. **specify** writes the stories and their acceptance criteria.
3. **slice** cuts them into tickets that each say what they cover and what blocks them.
4. **conduct** starts each ticket once its blockers are done and runs it through **build**, which takes one ticket through the steps its ACs need (a red acceptance test for behaviour) to a reviewed, verified merge into the work unit's integration branch.
5. **ship** opens the one merge request as a draft and takes it to ready.

**review** dispatches the reviewer agents at each gate, and **diagnose** finds a bug's root cause and leaves a light-path ticket for `build`. Each stage writes a work-unit line, so the loop can read what each piece of work cost, and each reviewer's accepted and rejected findings, so the loop can judge the reviewers. Environment-specific tools and names come in through **ports** in a profile kept outside the plugin.

**architecture** audits a repo in 7 areas against six principles, with an area score and a lock for each, and ends in an `interview` line, `diagnose` lines or a report.

**research** compares options or vendors with evidence: a brief, topic agents, deciding sources re-read by the main session, and a decision matrix where every claim carries a source and a label.

**decide** recommends one option for any choice: research, a draft, stress lenses against it, a claim check and a "what changed" table.

**tests** audits a repo's tests on any stack, through a stack profile, and reports the tests that can be cut, each with a cover that fails on a break, with no source changed.

This repo provides the standalone `anomaly` CLI (`pyproject.toml` → `plugins/anomaly/anomaly_loop/cli.py`) and is also a local Claude Code marketplace (`anomaly-local`) holding the `anomaly` plugin.
Read this file from top to bottom: install, configure, then the data, then each part of the loop in the order you meet it, then the pipeline, from tickets to the stage skills.

## Install

Requirements: Python 3.13, standard library only; git 2.31 or later (`ports` names a repository with `git rev-parse --path-format=absolute`, added in 2.31). Conduct with runners, and keeping an older review in `check pre-merge`, need git 2.38.

### Standalone `anomaly` CLI and multi-host skill install

Install the standalone `anomaly` package from the repository root (`pyproject.toml` exposes `anomaly = "anomaly_loop.cli:main"` with `package-dir = {"": "plugins/anomaly"}` and `data/*.json` package data):

```
pip install -e <path-to-this-repo>
anomaly host install <claude|antigravity|codex> [--target <dir>] [--plugin-root <dir>]
```

Without installing the package, `python plugins/anomaly/scripts/anomaly.py <command> ...` runs the same CLI directly.

`anomaly host install <host> [--target <dir>] [--plugin-root <dir>]` (`plugins/anomaly/anomaly_loop/host_cmd.py`) installs host-ready skills and agents from the single canonical Markdown tree (`plugins/anomaly/{skills,agents}/`) into `<target>/<skills_dir>` and `<target>/<agents_dir>` (defaulting `--target` to your home directory `~` and `--plugin-root` to `CLAUDE_PLUGIN_ROOT` or the package root), following each host's `PackagingSpec` in `plugins/anomaly/anomaly_loop/hosts/<host>/__init__.py`:

- **`claude`** (`hosts/claude/__init__.py`): installs into `.claude/skills/` and `.claude/agents/` and preserves all frontmatter keys. It declares no `extra_skills_dirs`: Claude Code loads plugin skills only from `skills/` ([ADR-0065](adr/0065-remove-the-pilot-skill.md)).
- **`antigravity`** (`hosts/antigravity/__init__.py`) and **`codex`** (`hosts/codex/__init__.py`): install core skills and agents into `.agents/skills/` and `.agents/agents/`, and strip Claude-only keys named in `strip_frontmatter_keys`. Because non-Claude hosts strip Claude frontmatter tool lists (`allowed-tools`, `tools`, `disallowedTools`), untrusted-read agents (`survey`, `ui-check`) rely on host tool sandboxing.

Unknown hosts or hosts without packaging directories (`generic`) exit 2 with an `anomaly:` error line.

### Claude Code local marketplace

Use the path of the repository root (the checkout) on your machine.

```
claude plugin marketplace add <path-to-this-repo>
claude plugin install anomaly@anomaly-local
```

Inside a running session, run `/reload-plugins` (or start a new session). The five loop skills,
`anomaly:measure`, `anomaly:observe`, `anomaly:calibrate`, `anomaly:assess` and `anomaly:findings`,
should now be listed, and the pipeline skills `anomaly:build`, `anomaly:conduct`, `anomaly:review`,
`anomaly:ship`, `anomaly:diagnose`, `anomaly:architecture`, `anomaly:research`, `anomaly:decide`,
`anomaly:tests` and `anomaly:roadmap` beside them, and `anomaly:interview`, `anomaly:setup`, `anomaly:specify` and `anomaly:slice` too.
Only `/anomaly:explore` is slash-only: it is not in that list, and you start it by typing it.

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
`Version` of `anomaly@anomaly-local`. To install a signed release tag instead of the latest commit,
see Install in the [README](../README.md). A guide for a new user, from install to the first run,
is [setup.md](setup.md).

## Configuration

Runtime paths, host selection, and session identity are resolved in `plugins/anomaly/anomaly_loop/paths.py`. Core skills and agents invoke `anomaly <cmd>` without `--home` or `--data`, relying on environment variables and OS defaults ([ADR-0055](adr/0055-ai-independent-core-and-hosts.md)). When `--home` is explicitly passed an unfilled `${...}` placeholder, `cli.main` prints `home: placeholder unfilled, using <path>` once first.

| Where / Flag | Precedence | Default |
|---|---|---|
| `home` (`--home`) | `--home` → `ANOMALY_HOME` → `CLAUDE_PLUGIN_OPTION_HOME`; Claude gives the plugin option to hooks only, so the `nudge` hook exports it as `ANOMALY_HOME` for Bash calls ([ADR-0119](adr/0119-session-start-hook-exports-anomaly-home.md)) | [`paths.DEFAULT_HOME`](../plugins/anomaly/anomaly_loop/paths.py#L30) |
| `data` (`--data`) | `--data` → `ANOMALY_DATA` | OS cache outside `home` ([`paths._default_data_dir`](../plugins/anomaly/anomaly_loop/paths.py#L105)) |
| `temp` (`scratch`) | `anomaly scratch <name>` (per-session skill input/batch files; never under plugins folder) | `<temp>/anomaly` |
| `host` (`--host`) | `--host` → `ANOMALY_HOST` → live AI env vars (`ANTIGRAVITY_AGENT`, `CLAUDECODE`, `CLAUDE_PLUGIN_ROOT`, `CODEX_SANDBOX`, `CODEX_CI`, `CURSOR_TRACE_ID`) → `profile.md` `default_host:` | `claude` |
| `session` (`--session`) | `--session` → `ANOMALY_SESSION_ID` → `ANTIGRAVITY_CONVERSATION_ID` → `CLAUDE_SESSION_ID` → `CLAUDE_CODE_SESSION_ID` | `None` (`worklog start` / `build start` / `review start` mint `session: <uuid>`; with `--session` given they mint none, see [worklog](#worklog)) |
| `projects` (`--projects`) | `--projects` → `ANOMALY_PROJECTS` → `$CLAUDE_CONFIG_DIR/projects` (when `CLAUDE_CONFIG_DIR` is set) | `~/.claude/projects` |
| `user_config` (`--user-config`) | `--user-config` → `ANOMALY_USER_CONFIG` | `~/.claude` |
| `plugin_root` | option → `CLAUDE_PLUGIN_ROOT` | package root (`plugins/anomaly`) |

The `data` folder holds throwaway state: the scan state (`measure-state.json`), the prompt cache (`cache/prompts.jsonl`, filled only with `prompt_excerpts: on` in the profile, redacted, pruned after 30 days), the nudge marker (`nudge-week`), the `bench stale` marker (`BENCH_STALE_MARKER_FILE` in `plugins/anomaly/anomaly_loop/constants.py`; see [The weekly nudge](#the-weekly-nudge)), the raw answer of each `bench run` run (the `bench-run/` folder, named by [`RAW_FOLDER`](../plugins/anomaly/anomaly_loop/bench_run.py#L62)), the result file of each `bench skill` call (the `bench-skill/` folder; see [Skill bench](#skill-bench); each run is also a row of `bench-skill-runs.jsonl` in home), the last seen version (`last-seen-version`), the per-run lens counts (`lens-tally.jsonl`, written by `lens tally add`) with the batch built from them (`lens-batch-<session>.json`, written by `lens tally sum`), and the stage start times (`worklog-starts.jsonl`, append-only, written by `worklog start` and `worklog add`). The `traces/` folder holds one trace file for each work unit, written by `trace` and replaced by each run (see [The trace command](#the-trace-command)). Per-session skill files (`observe-batch-<session>.json`, `assess-source-<session>.txt`, `assess-body-<session>.txt`) are written to `<temp>/anomaly` via `anomaly scratch <name>`.

The data folder must not be inside `home`: throwaway state is never written into `home` (the one
exception is `metrics.lock`, the lock of a `measure` run or an Eval cap refresh, as `home` is the one folder a hook
run and a skill run share; [ADR-0026](adr/0026-measure-runs-on-a-start-hook-under-a-lock.md)), and a
command stops with an error (`PathError`) if the data folder resolves inside `home`; `bench replay` is the exception (see Eval cap under [Ports and the repo layer](#ports-and-the-repo-layer)). `resolve_data` falls back to the OS cache outside `home` when unset. Keep `home` under version control if you want history; the commands that write records commit only the files they wrote (see the parts of the loop).

**5-plug `Host` contract (`plugins/anomaly/anomaly_loop/hosts/base.py`).** Every AI runtime integration in `anomaly_loop/hosts/<host>/` exports a pure-data `HOST` satisfying `hosts.base.Host` (zero `print()` or `sys.exit()` calls) across five plugs:

1. **Packaging (`packaging: PackagingSpec`):** `skills_dir`, `agents_dir`, `strip_frontmatter_keys`, `map_frontmatter_keys`, and `extra_skills_dirs` used by `anomaly host install`.
2. **Hooks (`hooks: HooksSpec | None`):** optional hook formatters, `start_notes(stage)`, `session_env(environ)` (on `claude`, the `ANOMALY_HOME` export, ADR-0119), and `hook_only_findings(environ, home, home_source, home_exported, data)` (the upgrade notice's hook-only sentences) (populated on `claude` in `hosts/claude/hooks.py`).
3. **Transcript (`transcript: TranscriptImporter | None`):** optional session reader for `measure`, `raised collect` and `trace` (populated on `claude` in `hosts/claude/transcript.py`); on a host without one, `trace` shows no agent runs or calls.
4. **Models and capabilities (`capabilities: HostCapabilities`, `role_defaults`, `model_hint`, `valid_model()`, `env_warnings()`):** declares `subagent_resume` and `nested_subagents`, per-role default models, model validation, and host env warnings.
5. **Replay (`replay: ReplayRunner | None`):** optional headless driver for `bench replay`, `bench run` and `bench skill` (populated on `claude` in `hosts/claude/replay.py`).

The loop's thresholds and time windows live in one file,
`plugins/anomaly/anomaly_loop/constants.py`, with list prices and model factors loaded from `plugins/anomaly/anomaly_loop/data/prices.json`. The scanner limits of `hosts/claude/transcript.py` and `hosts/claude/transcript_text.py` and the text
limits of `privacy.py` are kept in those modules.

## Profile

Environment facts live in `<home>/profile.md`, outside the plugin, so the plugin stays
generic. A template is in [`plugins/anomaly/templates/profile.md`](../plugins/anomaly/templates/profile.md).
Without a profile the skills still run and say once which keys are missing. A profile that is
not UTF-8 text is read as empty, and that line says so. Copy the template to
`<home>/profile.md` and replace the placeholder values, or let `anomaly:setup` fill it (see The
setup skill). `profile set <key> '<value>'` writes one key, made from the template on first use; it
prints nothing on success and refuses a bad key or value with exit 2; a write the sandbox denies prints the `run in your own terminal:` line instead (see Denied writes). The checks are `check_setting`
in `plugins/anomaly/anomaly_loop/profile.py` and `refuse_ports_problems` in
`plugins/anomaly/anomaly_loop/profile_set.py`.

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
| `reviewers` | optional port: reviewers added beside `anomaly:code`, `anomaly:feature` and `anomaly:security`, as a comma or line list; a `<lens>: <agent>` line (the lens is `code` or `security`, `NAMEABLE_LENSES` in `plugins/anomaly/anomaly_loop/constants.py`) names the agent that runs in place of that lens's core reviewer (see Ports and the repo layer) |
| `gather` | optional port: context skills added beside reading the repo's code and docs, as a comma or line list |
| `ci` | optional port: the CI tool the CI step watches and reads logs with; the only value today is `glab` (the GitLab CLI), see CI |
| `feedback` | optional port: the tool or command that shows the `explore` stage's result, such as an emulator, a probe script or curl (core default: the built-in browser preview) |
| `default_host` | optional: default AI runtime host when no `--host`, `ANOMALY_HOST`, or live AI env var is set (`claude`, `antigravity`, `codex`, `cursor`, `generic`; core default `claude`) |
| `models` / `models.<host>:` | optional: the model per dispatch role, one `role: model` (or `role: model effort`) per indented line; bare `models:` aliases `models.claude:`, while other hosts read `models.<host>:` (`models.antigravity:`, `models.codex:`, `models.cursor:`, `models.generic:`; fallback hosts merge `models.<host>:` over `models.generic:`). Roles and efforts are owned by `MODEL_ROLES` (`deep_analysis` may also be written `deep analysis` or `deep-analysis`) and `MODEL_EFFORTS` in `plugins/anomaly/anomaly_loop/constants.py`, validated by each host's `valid_model()` in `plugins/anomaly/anomaly_loop/hosts/<host>/__init__.py` |
| `user_stops` | optional: eight user stops set to `auto` or `ask`, one `name: value` per indented line (see User stops) |
| `key_line` | optional port: the name of the ticket line that holds the key (core default `Key`) |
| `adr_folder` | optional port: the repo-relative folder ADR drafts are moved to, and where `check stories` looks up `ADR-NNNN` owners (core default `docs/adr/`) |
| `reference_source` | optional port: where the interview fetches the files of an outside reference, such as `claude-design` (core default: the user names or saves the files); the value may end with the command that renders a local page to a PNG, which the CLI stores as text and does not check. The steps of one source are in its file under `plugins/anomaly/skills/interview/reference/sources/` |
| `mr_lines` | optional: the MR size budget in changed lines, a positive whole number (core default: see MR size budget). Slice proposes a split above it, and conduct's `MR size` line adds "over budget" past it. Read from `profile.md` only; any other value stops `ports` with one `anomaly:` line (see Ports and the repo layer) |
| `parallel_tickets` | optional: the ticket limit, the most tickets of one work unit that run at the same time, a positive whole number (core default: see Ticket limit). `conduct next` uses it; `ports` prints it. Read from `profile.md` only; any other value stops `ports` with one `anomaly:` line |
| `prompt_excerpts` | optional: `on` lets `measure` keep a short redacted excerpt of each typed prompt in the prompt cache, which the digest's repeated-prompts section reads. Unset or `off` (the core default): no excerpt is kept; any other value counts as `off` |
| `session_names` | optional: `off` stops the stage starts and `worklog name` from printing the `session name:` line (see `worklog`). Unset or `on` (the core default): the line is printed. `profile set` accepts only `on` or `off`; the rule is `session_names` in `plugins/anomaly/anomaly_loop/profile.py` |
| `finding_text` | optional: whether the text of review findings is saved. For every user, `raised collect` saves a row without text in `raised-findings.jsonl` for each new finding, and no key turns that off (its fields: `collect_rows` and `neutral_row` in `plugins/anomaly/anomaly_loop/raised_rows.py`). `on` also saves the path, line, problem and fix in `raised-text.jsonl`, unless the privacy check refuses the line. Text is saved only for findings collected after the key is turned on: a transcript read while the key is not `on` is marked as read, and its findings are stored without text and get none later. Unset or `off` (the core default): no new text is saved; any other value counts as `off`. Only `raised batch` and `raised hand-sample` need `on` (else they print the `raised: off` line); `raised forget-text` removes stored text and is refused while the key is `on`. `profile set` accepts only `on` or `off`; the rule is `finding_text` in `plugins/anomaly/anomaly_loop/profile.py` ([ADR-0106](adr/0106-a-raised-finding-is-stored-by-default-without-its-text.md)) |
| `eval_month_usd` | optional: the eval cap, a positive whole number of dollars (core default: see Eval cap). The digest shows the eval spend against it; `ports` prints it; the bench commands stop at it. Read from `profile.md` only; any other value stops `ports` with one `anomaly:` line |

After changing `ticket_key`, run `measure --full` so old rows are rescanned.

The required keys (`tracker` to `issue_source`) are `PROFILE_KEYS` and the optional ones
(`build_skills` to `eval_month_usd`, including `default_host` and `models.<host>`) are `OPTIONAL_KEYS`, both in `plugins/anomaly/anomaly_loop/profile.py`.
The pipeline reads some of them as ports (see Ports and the repo layer). A repository's override
file may set those port keys, `models` / `models.<host>:`, and `user_stops` (see User stops) for that repository alone;
the missing keys are still counted from `profile.md` only.

In `profile.md`, the value `none` (any case) on a port key keeps that port's core default, as on an
empty profile, and the key counts as set, so the missing-keys line does not name it. In a map key
(`implementers`, `test_writers`, `conventions`), a `none` line without a stack keeps the core default
for that line, and the stack lines still apply ([ADR-0074](adr/0074-a-profile-none-keeps-the-core-default.md)).

### `profile explain`

`profile explain` prints the profile as text and changes nothing. It is read-only and writes no file.

- `profile explain`: the **profile overview** of the nine required keys.
- `profile explain <key>`: the **key card** of one key.
- `profile explain --optional`: the overview of the optional keys.
- `--repo <dir>`: the folder the suggestions read. Without it, the working folder is used. The
  repository that holds the folder is read; outside git, the folder is read as it is. A `--repo` that
  is not a folder exits 2 with one `anomaly:` line and prints nothing.

The overview starts with `profile: <path>`. The path is followed by `(not found: the first save makes it
from the template)` when the file is absent, or `(cannot be read: <why>; read as empty)` for a file that
is not UTF-8. A row of column names follows, then one aligned row per key. The columns are `key`,
`meaning`, `now`, `suggestion` and `skip keeps`; with `--optional` they are `key`, `meaning`, `now` and
`default` (no `suggestion` column). `now` is the saved value (several lines are joined with `; `; a port key set to `none` shows
`none (keeps the core default)`), `—`, or `— (template placeholder)`. A key with no suggestion shows `—` in `suggestion`; `glossary_file` and
`mr_tool` show `<value> (<reason>)`, or `— (<reason>)` when there is none.

The key card is labelled lines: `<key> (required|optional) — <meaning>`, `What:`, `Used by:`, then
`Skip keeps:` (required key) or `Default:` (optional key), `Values:` and/or `Format:` when the key has
them, and `Now:`. `Now:` shows the value (a value of several lines shows `Now:` and one indented line
each), `not set`, or `not set (still the template placeholder <…>)`;
for a port key set to `none` it shows `none (keeps the core default)`. `glossary_file` and `mr_tool`
add a `Suggestion:` line.

An unknown key exits 2 with `anomaly: profile explain: unknown key <key>; the keys are …`. A key given
with `--optional` exits 2 with `anomaly: profile explain: --optional prints the overview; give no key`.
Both print nothing else. The code is `plugins/anomaly/anomaly_loop/profile_set.py`.

## Ports and the repo layer

The pipeline reads environment values only through **ports**, never from its own text
([ADR-0007](adr/0007-one-plugin-ports-and-adapters.md)). Each port has one fixed mode and a
**core default** that works with an empty profile;
`reviewers` also takes lens lines
([ADR-0089](adr/0089-a-profile-reviewer-can-replace-a-core-lens-reviewer.md)). An **adapter** is
the value of a port key in
the profile or in the repository's override file ([ADR-0027](adr/0027-repo-override-file-sets-port-adapters.md)):
a set override value wins over the profile, which wins over the core default. A value that is
absent, blank or still a `<placeholder>` leaves the port on the next of these, and the command
never guesses one.

```
anomaly ports [--home <dir>] [--repo <dir>] [--host <host>] [--for <stage>]
```

| Port | Mode | Profile key | Core default |
|---|---|---|---|
| `implementer` | replace, per stack | `implementers` | `anomaly:implement` agent with the build brief |
| `test_writer` | replace, per stack | `test_writers` | `anomaly:test-writer` agent with the test-writer brief, never the implementer |
| `conventions` | extend, per stack | `conventions` | the repo's own docs, only the sections the diff touches |
| `reviewers` | add, plus lens lines | `reviewers` | `anomaly:code`, `anomaly:feature`, `anomaly:security` |
| `gather` | add | `gather` | read the repo's code and docs |
| `tracker`, `issue_source` | replace | `tracker`, `issue_source` | local `.anomaly` markdown, read-only |
| `ci` | replace | `ci` | no CI gate |
| `mr` | replace | `mr_tool` | print the MR body to paste |
| `commit`, `branch` | replace | `commit_style`, `branch_pattern` | `type(scope): summary`, `feat/<slug>` |
| `ui_check` | replace | `verify_ui` | built-in browser walkthrough of the ticket's UI ACs, dispatched as `anomaly:ui-check` on the `browse` model role and effort; explicit `tools:` allowlist (`Read`, `Write` for reports, `Bash` for `cp`, `Skill`, and browser MCP servers; no `Edit`, no inherited connectors; [ADR-0059](adr/0059-ui-check-lists-its-tools-and-keeps-bash-and-write.md)), uses `app` facts from the repo layer, compares each `look` AC against the picture it names from `explore.md` or `references.md` when given, and writes the `look` report and copies screenshots under `.anomaly/<unit>/proof/` (`plugins/anomaly/skills/build/UI-CHECK.md`) |
| `feedback` | replace | `feedback` | built-in browser preview: how `explore` shows each turn's result ([ADR-0030](adr/0030-explore-settles-a-result-before-specify.md)) |
| `key_line` | replace | `key_line` | `Key`: the name of the ticket line that holds the key |
| `adr_folder` | replace | `adr_folder` | `docs/adr/`: the repo folder ADR drafts are moved to; `check stories` looks up `ADR-NNNN` owners there |
| `reference_source` | replace | `reference_source` | the user names or saves the files: how the interview fetches the files of an outside reference, listed for the `interview` stage only |

Replace: the adapter takes the core default's place. Add: the adapter's names (separated by
commas or lines, optionally inside one pair of `[ ]`) are listed after the core default's.
Extend: the adapter's source is listed after the repo's own docs. In `reviewers`, a `<lens>: <agent>`
line, the lens being `code` or `security`, prints as its own line `port reviewers.<lens> = <agent> [profile]`
(`[override]` from the override file), the shape a per-stack port prints, and that lens's core reviewer
leaves the base line `port reviewers = …`, which keeps the core reviewers no lens line replaces, then the
entries with no lens name. The agent runs in place of its lens's core reviewer in ticket, delta and
cumulative mode; in combined mode the code lens is always the core `anomaly:code`, never a code lens
adapter; a security lens adapter still joins on a `risk` match. A lens adapter is counted under its lens
name in `lens tally` (see lens tally). A wrong lens line (bulleted, a lens other than `code` or
`security`, two agents, a lens named twice, or a lens line inside a list) stops `ports` with one
`anomaly:` line naming the key and its file (`reviewer_lines` in
`plugins/anomaly/anomaly_loop/ports.py`). The review skill (`plugins/anomaly/skills/review/SKILL.md`)
owns the dispatch rules and its `BRIEFS.md` the brief a lens adapter gets. A per-stack port reads one
`stack: value` line per stack, with a space after the colon (so an id such as `pack:agent` is not
read as a stack); a stack named twice keeps its last value. A line without a stack, or a value
written on the key line itself (`implementers: some-agent`), is the adapter of the port's line
without a stack, which stands for every stack not named. A replace port takes one such line: with
two or more, `ports` stops with one `anomaly:` line naming the key and its file, the profile or the
override file (other commands use the first line). An extend port lists every such line after the repo's own docs. The `models` and
`ui_check:` blocks follow the same `name: value` rule.

**Model roles and host capabilities.** `models.<host>:` (with bare `models:` aliasing `models.claude:`, and fallback hosts merging `models.<host>:` over `models.generic:`) maps each role to a host-valid model string. On `claude`, `codex`, and `generic`, a role value is `<model>` or `<model> <effort>` (`MODEL_EFFORTS` in `plugins/anomaly/anomaly_loop/constants.py`, e.g. `review: opus high`); on `antigravity`, valid values are `VALID_MODELS` in `plugins/anomaly/anomaly_loop/hosts/antigravity/__init__.py`. Any value rejected by `host.valid_model()` stops `ports` with one `anomaly:` line naming the file, key, role, and hint. Without the key, defaults come from each host's `ROLE_DEFAULTS` in `plugins/anomaly/anomaly_loop/hosts/<host>/__init__.py` (Claude derives them from `MODEL_ROLES` in `plugins/anomaly/anomaly_loop/constants.py`; Antigravity uses its tier names; Codex and Generic default to `default`). A repository's override file may set `models` or `models.<host>:` too: a role it sets wins over the profile's role and prints `[override]`, the others keep the profile's (see the override file below). `review_code`, `review_feature` and `review_security` are optional per-lens roles: one left out takes the value of `review` and prints the source of `review` too (`[profile]` when the profile sets only `review`). `review_combined`, the role of `anomaly:code` in combined mode, left out takes the value and source of `review_code` instead (`MODEL_FALLBACKS` in `plugins/anomaly/anomaly_loop/constants.py`). A model or effort change is a measured experiment ([ADR-0018](adr/0018-model-changes-are-measured-experiments.md)); a lever meant to make builds faster or cheaper first passes an A/B replay (see Replay bench, [ADR-0040](adr/0040-a-lever-passes-an-ab-replay-before-it-lands.md)); a lever whose effect is under that replay's floor (`REPLAY_MINUTES_CUT_PCT` in `plugins/anomaly/anomaly_loop/bench_replay.py`) merges instead on a direct measure declared before the merge, and after the merge calibrate declares its calendar guard, an ADR-0002 experiment, plus a manual check: one Blocker or High found later in code a small-diff ticket merged means revert ([ADR-0047](adr/0047-a-measured-lever-merges-on-a-direct-measure.md)); a cost lever, one meant to cut dollars, not minutes, runs no A/B and merges after calibrate declares an experiment on `model-weighted tokens per dispatch <agent>` for the agent it changes, and a new agent also gets a pass line against a baseline counted once before the merge ([ADR-0048](adr/0048-a-cost-lever-merges-on-a-declared-dispatch-metric.md)).
On `claude`, `ports` warns (`host.env_warnings`) when `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` (the profile's models have no effect) or `CLAUDE_CODE_EFFORT_LEVEL` (the profile's efforts have no effect) is set, and when `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` is an integer below `MIN_SPAWN_DEPTH` (`plugins/anomaly/anomaly_loop/constants.py`): that turns off the build runner, which dispatches subagents of its own, so conduct builds each ticket inline (non-Claude hosts emit no Claude env warnings).
`ports` also prints two host capability lines (`host subagent_resume = true|false [<host>]` and `host nested_subagents = true|false [<host>]`), which orchestration skills (`build`, `review`, `conduct`) read to gate warm subagent resume and `runner` dispatch.
A dispatch passes the model string (or `<model>` + `<effort>`) to the active host's subagent API.
The ticket's `Model:` line picks `implement` or `implement_wide` for the implementer; no line means
`implement`, and the test writer always uses `implement`. `check slice` refuses any other value.

**MR size budget.** `mr_lines` sets the changed lines one MR may hold before slice proposes a split
and conduct's `MR size` line adds "over budget"; without it the budget is `MR_LINES_DEFAULT` in
`plugins/anomaly/anomaly_loop/constants.py`. Only `profile.md`
sets it: an `mr_lines` line in the override file prints as `repo unknown` and is not read. A value
that is not a positive whole number (`0`, `-5`, `abc`, `1.5`) stops `ports` with one
`anomaly: profile key mr_lines: ...` line that names the value. `ports` prints it as
`budget mr_lines = <n> [core default]`, or `[profile]` when the profile sets it.

**Ticket limit.** `parallel_tickets` sets the most tickets of one work unit that run at the same
time; without it the limit is `PARALLEL_TICKETS_DEFAULT` in
`plugins/anomaly/anomaly_loop/constants.py`. `conduct next` uses it (see Next step). It is read from
`profile.md` only and takes the values `mr_lines` takes; any other value stops `ports` with one
`anomaly: profile key parallel_tickets: ...` line that names the value. `ports` prints it as
`budget parallel_tickets = <n> [core default]`, or `[profile]`, before the `budget mr_lines` line.

**Eval cap.** `eval_month_usd` sets the cap for the list-price dollars of the paid bench sessions of
one calendar month (see The digest: trends); without it the cap is `EVAL_MONTH_DEFAULT` in
`plugins/anomaly/anomaly_loop/constants.py`. It is read from `profile.md` only and takes the values
`mr_lines` takes; any other value stops `ports` with one `anomaly: profile key eval_month_usd: ...`
line that names the value, and the digest then uses the core default. `ports` prints it as
`budget eval_month_usd = <n> [core default]`, or `[profile]`, after the `budget mr_lines` line.

`bench run`, `bench skill` and `bench replay` check the cap once per call, after the other checks of
the call and before its first run; a call that only lists sets or cases does not. A call that starts
below the cap does all its runs, also when they take the spend past it. The cap and the eval spend
are those of your own home, for `bench replay` too, not of the `home` of its config. The check first
refreshes the metrics of that home from the transcripts of the host that runs the call, as
[measure](#measure) does, then sums the eval spend of this month (see
[The digest: trends](#the-digest-trends)). When that sum, rounded to two decimals, is at the cap or
above it, no run starts and the command exits 2, naming itself:

```
anomaly: bench run: the eval cap of December 2026 is used up ($82.40 of $75.00); add --over-cap to run anyway
```

When a session has no full price, the amounts read `(at least $82.40 of $75.00)`. When the refresh
fails, standard error gets `eval spend: not refreshed (<reason>); using the last known numbers` and
the check goes on with the rows it has. The reason is `another run holds the metrics lock`,
`the home is read-only`, `the transcript folder is missing`, or else the text of the error. A
`metrics.jsonl` that is not UTF-8 text stops the call with exit 2. `--over-cap` skips the refresh and
the check, but a refused `eval_month_usd` value still stops the call. The dollars are list prices and
not a bill, and two calls started at the same time can both pass the check.

When a call goes on after the check, and the refresh could not read a session, or an eval session of
this month has no full price, standard error gets one line with one of these three shapes:

```
eval spend: 2 sessions not readable; the amount can be too low
eval spend: 2 runs without a price; the amount can be too low
eval spend: 2 sessions not readable, 1 run without a price; the amount can be too low
```

**Repo layer.** The commands `verify` (the full verify), `e2e`, `install` and `codegen` run from
the repository root. `hook_path` is not a command: it is a folder relative to the repository
root (for example a folder of hook shims), which `build` passes as
`git -c core.hooksPath=<worktree>/<hook_path> commit`. A `hook_path` that is absolute, holds a
space or leaves the root with `..` stops `ports` with one `anomaly:` line naming where it came
from. When no source below sets `hook_path`, the git setting `core.hooksPath` of the repository
root is the fallback (source `git config core.hooksPath`); it counts only when it is a folder
inside the root, else `hook_path` stays unresolved. `byte_caps` prints one `<path> <cap> <size>` line per file with a byte cap, derived from the actor budgets (ADR-0050); slice runs it
for its byte plan. It comes only from the override file, else it is unresolved: no repository
file names it and nothing guesses it. `wide_tests` runs tests wider than a ticket's touched ones;
build's skill text holds what an unset or failing one means. It comes only from an instruction-file
line or the override file, else it is unresolved: no script or target names it and nothing guesses
it. The other commands come from three tiers; the first tier
that names one wins, and inside a tier the sources are read in the order listed:

1. **Explicit.** In `CLAUDE.md`, then `AGENTS.md`, a line `<label>: `<text>``, optionally a
   list item, the label optionally in bold. Labels: `verify`, `e2e`, `install`, `codegen`,
   `wide_tests`, and for the hook folder `hook path`, `hook_path`, `hook-path` or `hooks path`, in any case. No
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
wide_tests: <command that runs the wider tests>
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
`adr_folder`, `reference_source`) set here wins over `profile.md` for this repository and prints the
source `override` (replace port) or `core default + override` (add or extend port, which then
lists the core default and only this value; in `reviewers` with a lens line, the base line drops the
replaced core reviewer, a value of only lens lines keeps the base line's `core default` source, and each lens
line prints `[override]`). The value `none`, in any case, here and in `profile.md` (see Profile),
puts the port on its core default; in this file the source is `override` (`ci: none` turns off a profile's CI
gate); no adapter can be named `none`. The map keys `implementers`, `test_writers`, `conventions`,
`models` (`models.<host>:`) and `user_stops` merge per entry: a stack, role or user stop named here replaces the profile's entry and prints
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
the port keys, `models` / `models.<host>:`, and `user_stops` are read from `profile.md` only. A command reads the file of the repository of the
folder it works in: `ports`, `mr`, `ci` and `docs scan` that of `--repo`, `check stories` and
`check slice` that of the work-unit folder, `ticket show` that of the ticket's folder. A command
with no such folder (`lens tally add`) reads the file of the current folder's
repository. A folder outside git reads the file of its own name, as above.

`base` is the branch `build` cuts the integration branch from. Without it, the base is the
branch `refs/remotes/origin/HEAD` points at (a clone sets it, `git remote set-head origin`
changes it; a fetch does not), else `main`. A blank or placeholder value counts as not set.

`risk_patterns` is a list of fnmatch globs matched against the changed paths (repository-relative,
forward slashes); a trailing `/` matches everything under that folder. The `risk` command adds
them to its core patterns. The core patterns have no data-access area (SQL and migration files
already match the `input parsing and execution` area,
`plugins/anomaly/anomaly_loop/constants.py:368`); a repo with scoped data
adds its own data-access globs through `risk_patterns`. `cumulative` mode runs the security
lens whether or not `risk` matches (`plugins/anomaly/skills/review/SKILL.md:31`).

**Output.** One line per entry, `<section> <name> = <value> [<source>]`; an unresolved command
has an empty value. Sections in order: `port` (a per-stack adapter as `port <name>.<stack>`, a lens adapter as
`port reviewers.<lens>`),
`repo` (`name`, `override`, `base`, then `repo unknown = <key> [override]` for each key of the
override file that is not a command key, `base`, `ui_check`, `risk_patterns`, a port key,
`models` or `user_stops`, in file order: a typo such as `mr_tol`, or a home-wide key such as `ticket_key`, shows
here, its value is never read, and `ports` still exits 0), `command`, then `app` and `risk` (only
what the override file sets), then `model`, then `user_stop`, then `host`, then `budget`. Sources: `core default`, `profile`,
`core default + profile`, `override`, `core default + override`; the file a command came from,
`override`, `guessed from <file>` or `unresolved`; for the name `origin`, `checkout` or `folder`;
for the override file `found` or `absent`; for the base `override`, `git` or `core default`; for `host`
capabilities `[<host>]`. With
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
port reference_source = the user names or saves the files [core default]
repo name = demo [checkout]
repo override = <home>/repos/demo.md [absent]
repo base = main [core default]
command verify = [unresolved]
command e2e = [unresolved]
command install = [unresolved]
command codegen = [unresolved]
command hook_path = [unresolved]
command byte_caps = [unresolved]
command wide_tests = [unresolved]
model explore = sonnet [core default]
model implement = sonnet medium [core default]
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
model label = sonnet [core default]
user_stop context_stop = auto [core default]
user_stop last_ticket = auto [core default]
user_stop observe_offer = auto [core default]
user_stop amend_facts = auto [core default]
user_stop high_cap = ask [core default]
user_stop outward_confirm = ask [core default]
user_stop finish_cap = ask [core default]
user_stop open_items = ask [core default]
host subagent_resume = true [claude]
host nested_subagents = true [claude]
budget parallel_tickets = 4 [core default]
budget mr_lines = 1500 [core default]
budget eval_month_usd = 75 [core default]
```

`ports --for <stage>` prints only the `port` and `model` lines the stage uses, in the same shape, from
`STAGE_PORTS` in [`plugins/anomaly/anomaly_loop/ports_cli.py`](../plugins/anomaly/anomaly_loop/ports_cli.py). It omits `host` capability lines, so skills that gate on `host subagent_resume` or `host nested_subagents` (`build`, `review`, `conduct`) run plain `anomaly ports` instead. An
unknown stage exits 2 with one `anomaly:` line that names the known stages. A test checks each
stage's entry against the backticked port and role names in the top-level `*.md` files of the
stage's skill folder, side files included (`plugins/anomaly/tests/test_ports.py`, `NOT_MENTIONS` for
the tokens that name something else).

## User stops

A **user stop** is a place where a skill stops for the user. The `user_stops:` key, in
`profile.md` or a repository's override file, sets eight of them to `auto` or `ask`
([ADR-0035](adr/0035-user-stops-decided-by-conduct-next.md)), one `name: value` per indented line,
with a space after the colon:

```
user_stops:
  context_stop: ask
  high_cap: auto
  finish_cap: auto
```

| Name | Core default | The stop |
|---|---|---|
| `context_stop` | `auto` | conduct's stop at the context limit of `conduct next`, once no running ticket goes on (until then it says `wait`; see Next step): at `auto` it only asks whether to start the fresh session (a session starts only on your yes); at `ask` it asks whether to go on here or start a fresh session |
| `last_ticket` | `auto` | build's close question "last ticket of the session?"; at `auto` build answers it from `frontier` (see The build skill) |
| `observe_offer` | `auto` | ship's observe offer: at `auto`, `conduct`'s finish (or `build`, called directly by you, after a last-ticket close) runs observe's auto mode, and ship called by `conduct` offers nothing; at `ask` ship offers `/anomaly:observe` |
| `amend_facts` | `auto` | the yes for an Amended line that only fixes facts |
| `high_cap` | `ask` | build's stop after 2 fix rounds that still leave a Blocker, High or Medium open: one more round, or a simpler design |
| `outward_confirm` | `ask` | the stop before an outward step ([ADR-0056](adr/0056-outward-steps-stop-for-the-user-by-default.md)): before the first push of a unit, conduct and ship show the branch and the commit subjects and wait for a yes (later pushes of the unit do not stop; the light path pushes twice, draft then ready, and only the first push stops, see [ship's SKILL.md](../plugins/anomaly/skills/ship/SKILL.md)); before `mr put` and before `mr ready`, ship shows the exact MR title and body and waits for a yes; at `auto` none of these stops happens |
| `finish_cap` | `ask` | the cap of the finish loop; at `auto` the remaining Medium findings go to the `open_items` stop and the log line is `auto: finish_cap → open_items`; a remaining Blocker or High stops the run (rules: [FINISH.md](../plugins/anomaly/skills/conduct/FINISH.md) step 18) |
| `open_items` | `ask` | the owner's answer for each held line of kind `ask` at the finish: one batch question (fix, accept, later or drop, with conduct's pick); at `auto` no question is asked, conduct takes its own pick for each item and closes an item it does not fix with `accepted: auto, not asked` (rules: [FINISH.md](../plugins/anomaly/skills/conduct/FINISH.md) step 18) |

A name left out keeps its core default. An override value wins over the profile's for that name
only, and `none` there puts the name back on its core default (see the override file). Any other
name, a value other than `auto` or `ask`, or a line without a name (`high_cap:ask`, or a value on
the key line), stops `ports` with one `anomaly:` line that names it, its file, the eight names and
the two values. `ports` prints each name as
`user_stop <name> = <value> [<source>]`. Every other stop of the pipeline is a decision and stays
with the user; interview, specify, slice and explore keep every stop.

**Breaking change.** Before this key, conduct asked at each of these stops. Now, with no
`user_stops:` key, conduct no longer asks the go-on-or-fresh-session question or
"last ticket of the session?", writes Amended lines that only fix facts without a yes, and observe
records without its table. Amended lines labelled `decision` no longer stop at each review's end:
conduct asks for them at its next real stop. To get a question back, set its name to `ask`, for example
`context_stop: ask` under `user_stops:` in `profile.md`.

`parallel_pick` is no user stop any more: the ticket limit, `parallel_tickets` (see Ticket limit),
replaces it ([ADR-0109](adr/0109-conduct-starts-a-ticket-when-its-blockers-are-merged.md)). For an old
`parallel_pick` line, in the profile or the override file, `ports` prints one `warning:` line that names the
file and goes on.

## Data layout

Everything under `home`:

| Path | What |
|---|---|
| `anomalies/<signature>.md` | one anomaly per file (format below) |
| `ideas/<slug>.md` | one assessed idea per file (format below) |
| `INDEX.md` | the ranked backlog, written by `observe` and rewritten by `assess record`; do not edit by hand |
| `metrics.jsonl` | one row per session, upserted by `(host, session_id)` (legacy rows without `host` read as `claude`); 6 mandatory core fields (`host`, `session_id`, `first_ts`, `last_ts`, `wall_min`, `active_min`), with unobserved host capabilities written as `None` |
| `metrics.lock` | the lock a `measure` run, or the refresh before the check of the Eval cap, holds while it reads and writes `metrics.jsonl`; the run that made it removes it, and a killed run's lock is taken over after 10 min as stale (see measure) |
| `backfill.lock`, `backfill-status.json` | the lock a `backfill` run holds, and the status it keeps for the nudge (`LOCK_FILE` in `plugins/anomaly/anomaly_loop/hosts/claude/backfill.py`, `BACKFILL_STATUS_FILE` in `plugins/anomaly/anomaly_loop/constants.py`; see backfill) |
| `lenses.jsonl` | one line per lens per session (a reviewer, or `model_pick` or `model_pick_wide` from `build`): `{session_id, date, lens, accepted, rejected}`, plus `revised`, `serious` and `severity` (`{"first": [B, H, M, L, N], "fix": [B, H, M, L, N]}`, the findings by severity and round), each when the review passed it (`lens tally sum` keeps `severity` only when every kept tally line of the lens has a well-formed key, a keyless line with no findings counting as zeros: `sum_runs` in `lens.py`); a later apply of the session with larger totals replaces its line in place, and with `--lower` one with a smaller count does ([ADR-0021](adr/0021-lens-apply-replaces-the-session-line.md)) |
| `session-kinds.jsonl` | manual session kinds: `{session_id, kind, set_on}`; the last line for a session counts |
| `work-units.jsonl` | one line per pipeline stage run: `{feature, stage, session, date, ended}`, plus `started`, `doc_bytes`, `ticket`, `mode`, `lenses`, `fix_rounds`, `changed_lines` and `call` (on rows `backfill` rebuilt) when they apply; written by `worklog add` or `backfill` |
| `usage.jsonl` | one line per `calibrate usage --pct`: `{date, usd_7d, usage_pct}` (see Usage under calibrate) |
| `profile.md` | the profile (see above) |
| `repos/<repo>.md` | optional: the personal override file of one repository: commands, base branch, app facts, risk patterns and port adapters (see Ports and the repo layer); never committed to that repository |
| `addenda/<skill>.md`, `addenda/agents/<agent>.md` | optional: your extra rules for one skill or agent of this plugin, at most 5 lines, written by `calibrate fix --addendum` (format below) |
| `bench-runs.jsonl` | the bench history: one row per run of one set, written by `bench run` (`BENCH_RUNS_FILE` in `plugins/anomaly/anomaly_loop/constants.py`; row keys under [Bench run](#bench-run)) |
| `bench-skill-runs.jsonl` | the history of the eval cases: one row per run of `bench skill` (`BENCH_SKILL_RUNS_FILE` in `plugins/anomaly/anomaly_loop/constants.py`; row keys under [Skill bench](#skill-bench)) |
| `REPLAY_RECORD_FILE`, `REPLAY_ARM_RECORD_FILE`, `REPLAY_REVIEW_FILE` (`anomaly_loop/bench_replay.py`) | a bench home only: the run records of `bench replay` and a review answer it refused (see Replay bench) |
| `raised-findings.jsonl` | one row without text per finding line of the reviewer reports, written by `raised collect` for every user; a repeated finding gives no row (`RAISED_FINDINGS_FILE` in `plugins/anomaly/anomaly_loop/constants.py`; see raised, [ADR-0099](adr/0099-every-raised-finding-is-recorded-in-home-from-reviewer-transcripts.md), [ADR-0106](adr/0106-a-raised-finding-is-stored-by-default-without-its-text.md)) |
| `raised-text.jsonl` | the path, line, problem and fix of a stored finding, by its id. `raised collect` writes it for new findings only with `finding_text: on`; with any value it moves the text of rows an older version stored into it. `raised forget-text --write` removes it (`RAISED_TEXT_FILE`; [ADR-0106](adr/0106-a-raised-finding-is-stored-by-default-without-its-text.md)) |
| `finding-labels.jsonl` | one row per label of a raised finding, a `cause` or an `origin` from a model or from a hand; a row is only appended, and only `raised label --relabel-other` drops a model `other` cause (`RAISED_LABELS_FILE`; [ADR-0100](adr/0100-a-raised-finding-gets-one-cause-and-one-origin-label-from-closed-lists.md)) |
| `raised-scan.json` | the stamps of the transcripts the last `raised collect` read, so a run reads only the changed ones; its keys are the full transcript paths, so it holds the OS user name and project folder names, for every user (`RAISED_SCAN_FILE`) |
| `raised.lock` | the lock a `raised collect` run holds from reading the stored rows to the end of its writes, with the wait and stale times of `metrics.lock`; `raised label` and `raised hand-apply` hold it while home takes their label rows, and `raised forget-text --write` while it removes the text (`RAISED_LOCK_FILE`) |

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
- `effort` is `S`, `M`, `L` or blank ([calibrate](../plugins/anomaly/skills/calibrate/SKILL.md) says how big each one is). `observe apply` and `assess record` require it for a new problem; an older record, or one that `backfill` rebuilt, may be blank. A later sighting fills a blank one and never changes a stored one; `calibrate effort` and `calibrate declare --effort` set or change it.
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
  `dropped <date> · <reason>` from `calibrate drop`, and `budget <date> · <text>` from
  `calibrate fix --budget` (see calibrate).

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
  (see calibrate). A line without its tag is never printed. A tagged line is printed only when its
  signature matches an anomaly with a recorded experiment, and at most 5 lines of a file are
  printed (`split_tagged` in `plugins/anomaly/anomaly_loop/addenda.py`).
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
prints none. Review prints no security addenda when a `reviewers.security` line names an agent, and prints the line `note: the security addendum is not printed: reviewers.security names <agent>` instead; the code addenda always print, and with ports that cannot be read review prints every addendum and says nothing. With no addenda file nothing is printed, not even an empty line. A file that holds a
line without its tag adds one `warning:` line that counts them, and a file that cannot be read, or
ports that cannot be read (for a skill with port agents, build), is one `warning:` line, not a stop. So are anomaly records that cannot
be read: then no tagged line is printed.

## The loop

Measure, observe, then calibrate, once a week or whenever you like. The digest is what
calibrate opens with, the nudge reminds you to start it, and assess runs only when you hand it
something new. Each part below says what it does, what it writes and which command the skill
runs.

### measure

`measure` dispatches to the active host's plug-3 `TranscriptImporter` (`hosts.get_host(...).transcript`),
counts each API call once, and upserts one row per session into `metrics.jsonl` keyed by
`(host, session_id)`: tokens, active time, friction (interrupts, denials), tools, skills and the
ticket keys found in branch names (from the profile's `ticket_key`). Legacy rows without `host`
read as `claude`. Every row must carry the 6 mandatory core fields (`host`, `session_id`, `first_ts`,
`last_ts`, `wall_min`, `active_min`); malformed rows missing any core field are dropped on scan,
and unobserved host capabilities are written as `None` (never `0` or `{}`). Nothing goes to a
model, and a row holds only counts, normalized shapes and identifiers, never the text of your work.
On a host without a transcript importer (`antigravity`, `codex`, `generic`), `measure` skips cleanly and reports that the host lacks a transcript importer (silent with `--quiet`; [`metrics.py:272`](../plugins/anomaly/anomaly_loop/metrics.py#L272), inside `run_measure`, [`metrics.py:264`](../plugins/anomaly/anomaly_loop/metrics.py#L264)).
Under a denied home it skips too and prints `measure: skipped, home is read-only; the session-start hook measures` (nothing with `--quiet`; [`metrics.py:282`](../plugins/anomaly/anomaly_loop/metrics.py#L282)); the skill reports it as no failure.
The scan is incremental; `measure --full` rereads everything (also needed after `ticket_key`
changes). The skill is `anomaly:measure`; run it first on hosts with an importer, because the
digest and `calibrate` read these rows (`calibrate` runs it for you).

On Claude Code, the plugin also runs `measure --quiet` on its own: an async `SessionStart` (`startup|resume`) hook in
`plugins/anomaly/hooks/hooks.json` runs it at session start and resume, together with `backfill` and `raised collect --quiet` (none waits for the others), and `conduct` runs it
once in its Report step (step 13), just before step 13 runs `conduct next`, whose `merged_line` and
`report` field it prints. `--quiet`
prints nothing on success or on a skip, and hides the `home:` notice; an error still prints its
`anomaly:` line on stderr with exit 2. The Claude Code hooks docs do not say who sees an async
hook's stderr; a later plain run shows an error that persists. Every run holds the lock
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
model id (and the long-prompt tier when input plus cache writes plus cache reads exceeds
`LONG_PROMPT_TOKENS`). The factors and threshold live in
`plugins/anomaly/anomaly_loop/data/prices.json` (API list prices relative to sonnet, loaded as
`MODEL_FACTORS`, `LONG_PROMPT_TOKENS`, and `LONG_PROMPT_FACTORS` in `anomaly_loop/constants.py`). A call on a
model with no factor adds 0 and is counted in `unknown_model_by_agent` (per agent, `{}` when none),
never guessed. `skipped_entries` counts assistant entries without `message.model` (or with one that
is not a string) or `message.usage` (a `<synthetic>` entry is not counted) and `skipped_spawns` the spawn files without
a `.meta.json`. Rows scanned before these fields existed lack them; `measure --full` fills them,
but only for transcripts still on disk.

A row also holds `cost_usd`: the list-price dollars of every API call of the session (main file
and subagents), from `plugins/anomaly/anomaly_loop/data/prices.json` (USD per million tokens, loaded
as `PRICES` and `LONG_PROMPT_PRICES` in `anomaly_loop/constants.py`). `total`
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

Two fields estimate the user's own cost of a session
([ADR-0113](adr/0113-the-users-cost-is-reply-minutes-prompts-and-approvals.md)). `reply_min` is the
minutes, with one decimal, that the user spent replying, read from the main file only (`read_waits`
and `add_wait` in `plugins/anomaly/anomaly_loop/hosts/claude/transcript.py`). A wait runs from a
stop (the last assistant, tool-result or interrupt entry) to the first typed message after it, and an
answered question dialog adds the wait from its tool call to its result. Each wait counts at most
`REPLY_WAIT_SECONDS` (`anomaly_loop/constants.py`). `approvals` counts, over the main file and its
subagents, the tool calls whose result records a click of the user in `permissionDecision`, each once
per session (`read_approvals` and `CLICK_SOURCES` in the same `transcript.py`). A match of a saved
rule is not a click, and a question dialog counts only when answered. `approvals` is null when it is
not measured: the session has tool results and none records a decision. Both fields are filled for
Claude sessions only. Rows scanned before these fields existed lack them; `measure --full` fills
them, but only for transcripts still on disk.

After the `subagent seconds` lines, the summary prints one `not measured:` line when the
`skipped_entries` and `skipped_spawns` of all rows add up to more than 0, for example
`not measured: 3 assistant entries without model or usage, 2 spawns without .meta.json`. Rows
without the fields add 0, and the line is left out when both sums are 0.

A session is unreadable when reading its transcript raises an error other than a file error, or
when its row or one of its prompts cannot be written as UTF-8 text (a lone surrogate, such as half
of an emoji). It does not stop the scan of the other sessions. A row it already has stays as it
was, and every later run reads the session again, also when its files did not change. Right after
the `metrics:` line the summary then prints one line with each session id and the type of its
error, never the error message, for example
`not readable: 1 session, any older row stays: <id> (TypeError)`. At most
`MEASURE_UNREADABLE_SHOWN` (`anomaly_loop/constants.py`) sessions are named, and the line ends with
`and N more` for the rest. With `--quiet` nothing is printed, and the exit code stays 0 in both
cases.

File errors are handled apart. A transcript file that cannot be opened is left out without a line,
and its session still counts as processed. One that breaks partway counts what was read up to there,
but not that file's token use, tool trigrams or late resumes. Only a file error outside those reads,
such as a projects folder that cannot be listed, stops `measure`.

### backfill

```
python plugins/anomaly/scripts/anomaly.py backfill [--home <dir>] [--projects <dir>] [--quiet] [--status] [--repair-sessions [--write]]
```

Under a Bash sandbox, home or the data folder is read-only, so a `worklog add`, `build close`, `review close`, `lens tally add`, `lens tally sum` or
`observe apply` call cannot write its record: it prints a `saved later:` line and exits 0 (see Denied writes), or, in a session from before that, fails with `anomaly: [Errno N]`. `backfill` rebuilds those records from the
session transcripts, outside the sandbox: one `work-units.jsonl` row per denied call (with its
`call` id) and each denied observe batch. A rebuilt batch may hold a new problem without `effort`, which is saved with a blank one. It matches a call by two rules: the old one, the
last `anomaly:` line of a failed result is `anomaly: [Errno N]` (it stays for older sessions, and it completes an
`observe apply` batch whose write was denied after the probe); the new one, a `saved later:` line, which counts only when the
same Bash command holds the matching call (`worklog add`, `build close` or `review close` for `work unit`; `lens tally add` or a close bundle for
`lens tally`; `lens tally sum` for `lens sum`; `observe apply` for `observe batch`). A call both rules match is rebuilt once. A saved line is checked against its call: a `work unit` row must have the feature, stage, ticket and session of the call, an `observe batch` path must be the call's own `--file` (a bare file name also takes its path in the data folder), and a `lens sum` session must pass the name check and have tally runs; a line that fails is a failed record, and a result that shows the written row (`work unit:`) is not read for `work unit` lines. A batch with no earlier Write is rebuilt from the session's tally lines when its path is the lens batch file of the data folder (the one `lens tally sum` wrote); any other path with no Write is a failed record. Two known limits of the new rule: the saved `work unit` lines are numbered in line order, not matched to their calls, and all the `lens tally` lines of one Bash command go to its first tally call. The plugin runs it with `measure` at session start and
resume, neither waiting for the other (see The weekly nudge for the hook groups). What counts as a denied call, which fields a row gets and the dedupe of the rows are in the docstring of
[`backfill_rows.py`](../plugins/anomaly/anomaly_loop/hosts/claude/backfill_rows.py); the lock, the commit and the skip of transcripts unchanged since the last good run (their sizes and mtimes are kept in the data folder, never committed) are in the docstring of
[`backfill.py`](../plugins/anomaly/anomaly_loop/hosts/claude/backfill.py). `backfill.py` holds the Claude logic (the run; transcript reading and row rebuild are in `backfill_rows.py` beside it) and returns its lines as data; the command module `plugins/anomaly/anomaly_loop/backfill.py` keeps the arguments and all the printing. The reasons are in
[ADR-0061](adr/0061-sandboxed-records-backfill-from-transcripts.md). `--projects` sets the
transcript root, as for `measure`. `--quiet` prints nothing on success. `--status` prints the
last runs' counts and marks the failed records as seen (it prints the lines before it takes the lock; while a run holds the lock it adds `backfill: a backfill is running` and marks nothing); its output and the nudge line that reads
the same status are under The weekly nudge. The lens tally of a denied close is rebuilt too,
in the data folder (from its `--item` and `--severity` or model-pick arguments, each `call` id once; a `severity` key that is malformed or fails the sum check is dropped and the counts are rebuilt without it, [`backfill.py` docstring](../plugins/anomaly/anomaly_loop/hosts/claude/backfill.py)) and summed into home's lens file. The first run stores its time as `since` in the status file, and no run rebuilds a denied call whose transcript entry is older than it (rows lost or written by hand before the update cannot be told apart); the status also keeps the call ids of the observe batches applied, and a run skips a known id. The status also keeps `unshown` (`BACKFILL_STATUS_FILE` in `constants.py`): the count of records rebuilt that the start message has not shown yet. A run adds the rows it appended and the batches it applied to it ([`backfill.py:514`](../plugins/anomaly/anomaly_loop/hosts/claude/backfill.py#L514)); the nudge shows it as the saved count (see The weekly nudge). Rows appended before a run fails are not added: the run keeps its failure ([`keep_failure`](../plugins/anomaly/anomaly_loop/hosts/claude/backfill.py#L517)) and shows the failed line, so those rows are never shown as saved.

`backfill --repair-sessions` moves the `work-units.jsonl` rows stored under a random session id to the
session whose transcript holds the call with that `--session`. It is a dry run unless `--write` is given;
`--write` without `--repair-sessions` is a usage error (exit 2). It prints one line, on standard output (when the commit of the rewritten file fails, it also prints the line `commit: failed (<error>); the files are written` from `observe.commit_home` on standard error):

- the dry run: `repair: <N> work-unit rows under unknown session ids; <M> can be mapped, <K> cannot be mapped (dry run, nothing written)`;
- with `--write`: `repair: <M> work-unit rows moved to their session (delete the backup once the repair looks right); backup: <path>`;
- when no row can be mapped, in either mode: `repair: nothing to repair`.

When `work-units.jsonl` changes between the last read and the write of `--write` (`worklog add` takes no lock),
the repair removes its backup, writes nothing and stops with exit 2:
`anomaly: backfill: work-units.jsonl changed while the repair ran; nothing was written, run it again`.

A row counts in `<K>` (cannot be mapped) when no transcript holds a call with its `--session`, when
more than one session's transcripts hold one, or when the one that does has a transcript file stem
that is not a valid session id (`privacy.is_identifier`,
[ADR-0003](adr/0003-privacy-refuses-not-redacts.md)); the repair never writes such a stem as a session.

`--write` takes the backfill lock (a held lock prints `backfill: skipped, another run holds <lock>` and
exits 0), writes a backup copy of `work-units.jsonl` next to it, rewrites only the `session` of the
mapped rows, and commits the file in one commit; the backup is not committed. The name of the backup
is owned by `repair_backup_path` in
[`backfill_repair.py`](../plugins/anomaly/anomaly_loop/hosts/claude/backfill_repair.py), the repair by `repair_plan` and
`write_repair` there. It is the one case where `work-units.jsonl` rows are rewritten
([`worklog.py`](../plugins/anomaly/anomaly_loop/worklog.py) states the exception).

### observe

`observe` is the skill that turns a session into anomalies. Say "retro" (or "run the observe
skill") at the end of a session: it looks back over two passes, the agent's environment (seven
categories) and the workflow (six), records wins as well as problems, and treats your
interrupts, rejections, corrections and praise as the strongest evidence. Each candidate is
sorted into anomaly, memory or both (memory is how the agent behaves next time; an anomaly is
what the environment must change; a "both" memory names the anomaly's signature). You get one
table (signature, kind, category, target, scope, impact, effort, `new` or `matches (n seen)`; a
win shows `-` as its effort) and one question; nothing is written before your answer. For a session other than the current one, one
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
it does nothing, and ship, where it runs, offers `/anomaly:observe` as before. The steps of auto mode
are in the side file [AUTO.md](../plugins/anomaly/skills/observe/AUTO.md) and those of Note mode in
[NOTE.md](../plugins/anomaly/skills/observe/NOTE.md), both beside the skill's `SKILL.md`; the skill
reads each only when it runs that mode.

The judgement is the skill's; the writing is a script. Two subcommands, used by the skill:

```
anomaly observe list  [--home <dir>]
anomaly observe apply [--home <dir>] --file <batch.json | -> [--lower]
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
  file; a new problem without `effort` (`S`, `M` or `L`) is refused, and so is `effort` on a win.
  On a sighting of an existing problem, `effort` fills a blank stored one and never changes a
  stored one. A session counts once per anomaly: a second sighting from it is skipped. A session keeps
  one line per lens in `lenses.jsonl`: a later lens record whose accepted, rejected, `revised` and
  `serious` (and its ten `severity` counts, when its `severity` key is well formed) are none smaller and one larger replaces that line in place, with the apply date (`lens: <name>
  replaced (...)`); the same totals write nothing (`skipped: lens <name> already logged for this session`),
  and any smaller value (a missing `revised`, `serious` or `severity` counts as 0) refuses the batch, naming the
  session and the lens, exit 2. So repeating a batch changes nothing. With `--lower`, a record in which
  at least one count is smaller (the others may be larger) replaces the line in place and prints
  `lens: <name> lowered to <counts>`; the other three outcomes stay as above. The review skill says when
  `--lower` is used (see the [review skill](../plugins/anomaly/skills/review/SKILL.md)). With `--lower` a home that is not
  writable is not a `saved later:` case: the command exits 2 with an `anomaly:` line and saves nothing
  for later, so it is run again by hand and `backfill` never replays a lowering. New lens lines are
  appended, and a kind override goes to `session-kinds.jsonl`.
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

`digest` opens with direction, filtered to the active `context.host` so sessions from different AI
runtimes are never pooled together (`trends.py` and `verdict_metrics.py`, and `alarm.py` through both, read `context.metrics_rows`,
which filters by `context.host`; `records_lines.row_host` normalizes legacy rows without `host` as `claude`,
and unobserved `None` capability fields are skipped). The ticket sides of `fix rounds per ticket`
and the digest's `- fix rounds` line read `work-units.jsonl` with no host filter; Eval spend reads
the rows of every host. Eight sections
come first (the quality alarm is the second, after Trends; it is described below the list), all
computed from files, at no model cost:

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
- **Per merged ticket**: list-price dollars, review dollars, median changed lines, elapsed minutes,
  the user's minutes, prompts and approvals, and fix rounds, the last `TREND_WINDOW_DAYS`
  (`anomaly_loop/constants.py`) days against the same number of days before, under `## Per merged ticket: last 14 days vs the 14
  before (n = merged tickets)`. A work unit belongs to the window of the day its last `build` line
  ended; the units of a window are pooled (their dollars, elapsed minutes and merged tickets each
  added up, then divided), by the rules of `unit_report.cost_line` (`unit_report.read_report`). The elapsed
  minutes pool every unit of the window, and their n is all its merged tickets. The dollars pool
  only the units whose sessions are all measured and priced (`unit_report.is_priced`), so their n is the
  merged tickets of those units; a session with lines in two units of one window adds its dollars
  once.
  Each window names the units it left out:
  `- list-price dollars 5.50 (n=3, 1 unit without a price left out) vs 7.00 (n=2, 4 units without
  a price left out)`; with none left out, `- list-price dollars 5.50 (n=3) vs 7.00 (n=2)`; a window
  whose units are all left out shows `none`: `vs none (n=0, 4 units without a price left out)`.
  The minutes line is `- elapsed minutes <last> (n=<merged>) vs <before> (n=<merged>)`. Dollars
  have two decimals and minutes one, `-` for a window with no merged ticket. The section is left
  out when neither window has a merged ticket. Display only, never an
  experiment metric ([ADR-0039](adr/0039-metrics-price-tokens-at-list-price.md)).
  Two lines stand right below the list-price dollars line, before the minutes line, in this order.
  The first is `- review dollars <last> vs <before>`: the sum of `cost_usd.by_agent` over the reviewers
  `anomaly:code`, `anomaly:feature` and `anomaly:security`, plus each reviewer the `reviewers` port names,
  a `<lens>: <agent>` line or an added one. A replaced core reviewer still counts; the plan reviewer
  never does. When the ports cannot be read, only the three core reviewers count. It pools the same
  units, windows and sessions as the list-price dollars, with the same shapes and two decimals:
  `- review dollars 2.60 (n=84, 7 units without a price left out) vs 1.78 (n=61)`. A unit with a session
  that is not priced or whose `cost_usd` has no `by_agent` split is left out and counted in the same
  `without a price` text; a priced session with no reviewer in the split counts as 0.
  The second is `- median changed lines <last> vs <before>`, a whole number over the merged tickets of
  the window that have a count, from the same `build` line as the fix rounds below:
  `- median changed lines 313 (n=123) vs 96 (n=122)`. A ticket without a count is left out and counted:
  `313 (n=122, 1 ticket without a count left out)`; a window where no ticket has a count shows
  `none (n=0, 3 tickets without a count left out)`, and one with no merged ticket `- (n=0)`. Both lines
  are for display only, never an experiment metric.
  Four more lines follow the minutes line. The first three, in this order: `- your minutes`, `- your prompts` and
  `- your approvals`, each `<last> (n=<merged>) vs <before> (n=<merged>)`, from the row fields
  `reply_min`, `human_prompts` and `approvals` (see `measure`;
  [ADR-0113](adr/0113-the-users-cost-is-reply-minutes-prompts-and-approvals.md)). Each is the pooled
  total divided by the merged tickets, with one decimal, and a session adds its number once per
  window. Each line has its own n and its own left-out count: a unit with a session that has no
  metrics row or lacks that number (a null counts as lacking, 0 is a number) is left out of that line
  only, as in `- your minutes 12.0 (n=3, 1 unit not measured left out) vs 9.0 (n=1)`. A window with
  units left out and no merged ticket measured shows `none` and their count; one with no merged
  ticket and no unit left out shows `- (n=0)`. All three are estimates for display only, never an
  experiment metric.
  The fourth line is `- fix rounds <last> vs <before>`, from the `fix_rounds` of each merged
  ticket's `build` line with the latest `ended` (one with no readable `ended` ranks before every other; of equal ones the later in the file counts). A window shows the mean, the tickets with a count as `n` and the share
  of them with 2 or more:
  `- fix rounds 1.1 (n=39; 2+ rounds 18%) vs 1.5 (n=112; 2+ rounds 40%)`. A ticket with no count is
  left out, never read as 0: `1.1 (n=39; 2+ rounds 18%; 3 tickets without a count left out)`. A
  window where no ticket has a count shows `none (n=0; 5 tickets without a count left out)`, and
  one with no merged ticket shows `-`. The line is a display; the experiment metric `fix rounds per
  ticket` picks its tickets by its own rule (see Verdict).
- **Eval spend**: the list-price dollars of the eval sessions (the paid sessions of `bench run`,
  `bench skill` and `bench replay`) of this calendar month against the eval cap (see Eval cap),
  under `## Eval spend: December 2026` (`anomaly_loop/eval_spend.py`). A session is an eval session
  when a part of its first folder (`cwd_first`) is a prefix of `EVAL_SCRATCH_PREFIXES`
  (`anomaly_loop/constants.py`) and the random characters that `SCRATCH_PARTS` in
  `anomaly_loop/eval_spend.py` matches. It counts for the month
  it started in, in the same clock as today's date; one without a usable start time counts for no
  month. That clock has the UTC offset of the day of the call, as the trends do, so after a clock
  change (summer or winter time) a session within one hour of midnight at a month edge can count for
  the neighbour month.
  `- $82.40 of $75.00 (110%), over the cap · bench run 61.11 · bench skill 9.77 · bench replay
  11.52`: `over the cap` shows when the amount, rounded to two decimals, is equal to the cap or above
  it, and a command with no session this month is left out of the split. When a session has no
  dollars or a call without a price, the amount starts with `at least`, the line ends with
  ` · 2 runs without a price`, and the known dollars count. A second line gives the month before:
  `- last month: $74.15`, with `at least` in the same case, or `- last month: none` when it has no
  eval session. With no eval session in any month the section is left out.

A section with nothing to show is left out, except Experiment results, which always shows.

**The quality alarm** ([ADR-0054](adr/0054-a-sighting-guard-is-a-weekly-alarm-in-the-digest.md)) is
a section right after Trends, headed `## Quality alarms: last 7 days vs the 28 before (sightings
per session, a rise only)` (`anomaly_loop/alarm.py`). The 7 is `ALARM_DAYS` and the 28 is
`BASELINE_DAYS`. It is left out when no experiment landed in
the last 14 days (`ALARM_CANDIDATE_DAYS`). Its candidates are the experiments, one per batch, with a fix day in those 14
days, leaving out those whose result is already `revert`. For each watched guard (`rework sightings`, `late-catch sightings`) and each session kind a
candidate declares, it reads the sighting rate per session of the last 7 days against the 28 days
before, with the one-way guard test of ADR-0009 (see Verdict). A line is `alarm` on a real rise
with at least 2 sightings (`GUARD_MIN_SIGHTINGS`) in the last 7 days, `thin` on a real rise with fewer, `quiet`, or
`unknown`. An `alarm` or `thin` line shows the two rates with `n=`, the change and chance alone. A
`thin` line then says it rose by fewer than 2 sightings; an `alarm` line adds the sightings, the
number of experiments it names (landed in the last 14 days) and the first 3 (`ALARM_NAMES`) of them by signature (then
`+N`), and ends with `(calibrate: pick which to revert)`. When the line hides names behind `+N`, the
next line, `  all named: <every name, comma-separated, same order>`, gives the full list. The
experiments an `alarm` line names are those of its kind or of no kind whose result is not already
`revert`, the ones guarded by that category first, then the earliest fix day. Quiet lines are folded into one `- quiet:` line; unknown ones into one
`- cannot judge, <reason>:` line each; kinds that have sessions but no candidate are listed on a
`- not tested` line. The alarm never writes and never reverts by itself: you pick which
experiment to revert, none included, with `calibrate decide --alarm`.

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
lines it says so), the rest from the metrics rows. The prompt cache stays empty unless the profile
sets `prompt_excerpts: on`, and `measure` empties it when the key is off
([ADR-0057](adr/0057-prompt-excerpts-are-opt-in.md); see the `prompt_excerpts` row of the profile
keys). Command shapes are ranked by the number of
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

**Stale, near-duplicates, lenses.** Open and reopened problems are offered as `stale`
(`offer stale`), a closed status that their next sighting reopens, when they were seen once and
last seen more than `STALE_DAYS` days ago, or seen 2 or more times and last seen more than
`STALE_REPEATED_DAYS` days ago (both in `plugins/anomaly/anomaly_loop/constants.py`;
[ADR-0032](adr/0032-stale-status-reopens-on-a-sighting.md),
[ADR-0116](adr/0116-the-backlog-has-a-limit-that-offers-closings.md)). Never offered: a win, a
problem with an experiment that has no verdict yet (a blank or `inconclusive` result), a problem
whose `last_seen` is not a date, a record whose file name is not its signature, and a record that
validation refuses (`validate_anomaly` in `anomaly_loop/records.py`). Two open
anomalies of the same kind are near-duplicates when they share a target and category and their
summaries or proposed fixes share at least 30% of their words, or when their signatures share at least 60% of their words; records that are linked this way are printed
as one group, 5 groups at most. Each lens (a review lens, `model_pick` or `model_pick_wide`)
shows accepted findings over all findings, summed over `lenses.jsonl`, under the heading `## Lenses`.
A lens with `serious` counts (see lens tally) ends its line with `; <S> serious of <A> accepted`, both
summed over only the lines that have a `serious` count, so older lines do not lower it (`lens_rates`
in `anomaly_loop/flags.py`). A lens with lines that have a well-formed `severity` key adds
`; fix rounds: <L> of <T> Low/Nit (<P>%) in <n> sessions` (the fix-round findings of Low or Nit
severity over all fix-round findings, summed over only those lines), or `; fix rounds: 0 findings in
<n> sessions` when the fix rounds held none; `sessions` reads `session` when n is 1.

**Unused plugin skills.** A skill of this plugin with no use in the last 56 days is proposed for
removal (`flags.unused_skills` reads `context.all_metrics_rows` across all hosts, skipping rows
where both `skills_invoked` and `slash_commands` are `None`, so a skill used on one host counts
across hosts). Its start is the first commit of its folder in the plugin repository, so nothing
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
says so. After them, each line that a skill's print hides (see Addenda files) is listed under its
file, with why, unless it is already listed above as stale: a line both stale and hidden is listed once, under stale.
A file or target that cannot be read is listed with why.

**Backlog.** The digest's backlog section belongs to the index: the counts (`N open · M closed`, plus ` (K stale)` when K of the
closed are stale, `backlog_summary` in `anomaly_loop/index.py`; `observe list` prints the same
count with a comma for the dot, and `observe apply` prints it as the `index:` line), then the top problems and the top wins by score as two
lists, each up to `DIGEST_TOP` (`anomaly_loop/constants.py`) entries under a bold `problems` or
`wins` label, so wins do not crowd problems out; a kind with no active entry has no list.

### The weekly nudge

```
anomaly nudge [--home <dir>] [--data <dir>] [--user-config <dir>] [--plugin-root <dir>]
```

On Claude Code, `plugins/anomaly/hooks/hooks.json` runs this on `SessionStart` (`"matcher": "startup|resume|clear|compact"`), in
its own group ([ADR-0073](adr/0073-nudge-runs-on-clear-and-compact.md)); `measure`, `backfill` and `raised collect --quiet` run in a second `startup|resume` group and start together, none waiting for the others.
In the first session of an ISO week it prints one line when an open problem
has a score of 4 or more, an experiment is due (a batch experiment counts once in the line's
count), or the open and reopened problems are over the backlog limit (`BACKLOG_LIMIT`, see
calibrate); otherwise nothing. Over the limit the line begins with the count, and the other parts
follow after `; `; with no other part it reads
`anomaly: 163 open problems, 13 over the limit of 150. Say "calibrate" to review.` At or under
the limit the line has no such part. The week is marked in
`nudge-week` in the data folder the first time it runs, even when there was nothing to say.
After the weekly line it adds `bench stale: <agent> (agent file changed|model changed|agent file and model changed) since <date>; run anomaly bench run`, one line per agent of the plugin folder (`--plugin-root`), sorted by agent name,
when the hash of the agent file differs from the `agent_sha` of the agent's last row in the bench history in home (the file `BENCH_RUNS_FILE` in `plugins/anomaly/anomaly_loop/constants.py`), or the agent's `models` role value differs from that row's `model` word or `effort` word (null when none).
The check reads only the rows whose `host` is the nudge's host (a row of another host does not count) and takes the `models` value from the home profile alone, with no repo override layer. The last row of an agent is the row of its latest call (by call time, across all sets) that has no capped or crashed row of the same set and agent (a capped set does not hide the clean rows of another agent of that call); `<date>` is that call's day. A row of a holdout run is skipped, so a holdout run never clears a stale line. A row with no `agent_sha`, no call time with a timezone or an agent that is not a plain name (word characters and dashes only), an agent with no row and an agent with no file in the plugin folder give no line. Rows carry no plugin path, so the rows of a `bench run --plugin <dir>` run, or of another copy of the plugin, count too and can show a stale line. These lines show outside the score gate and
at most once per ISO week, and claim their own week marker (the file `BENCH_STALE_MARKER_FILE` in `constants.py`) in the data folder, only when they print a line, so a quiet start does not hide an agent change made later in the week; a start in a week already marked reads no history. A history file that cannot be read gives no line.
At every start, whatever the week (except a `clear` or `compact` start, which leaves the backfill line out), it first adds a backfill line from the status `backfill` keeps in home
(the file `BACKFILL_STATUS_FILE` in `plugins/anomaly/anomaly_loop/constants.py`): `anomaly: backfill failed: <reason>` after a failed run or commit; else, while there are any, `anomaly: backfill saved <n> records from sandboxed sessions` (`<n>` is `unshown` in the status: the records rebuilt that no start has shown yet), `anomaly: backfill found <m> failed
records it could not rebuild — run backfill --status` (`<m>` counts only the failed records not yet marked as seen by `backfill --status`), or both in one line, `anomaly: backfill saved <n> records from sandboxed sessions; <m> failed records it could not rebuild — run backfill --status`
([`nudge_text`](../plugins/anomaly/anomaly_loop/hosts/claude/backfill.py#L274));
nothing when no record is unshown or failed. A start that prints a saved line then marks it shown with
[`mark_shown`](../plugins/anomaly/anomaly_loop/hosts/claude/backfill.py#L292), which the nudge calls in its own `try` ([`nudge.py:213`](../plugins/anomaly/anomaly_loop/nudge.py#L213)):
it takes the backfill lock with no wait, lowers `unshown` by the shown count, and writes and commits the status in home. While another run holds the lock it writes nothing, and the same line shows again at the next start; where the write is denied the line is still printed. After a failed run `mark_shown` does nothing. `backfill --status` prints `backfilled: <n> rows from sandboxed sessions` and
`backfill: <m> failed records not rebuilt` (only the failure line, `backfill: last run failed: <reason>`, after a
failed run); where its write of the seen mark is denied it then prints the `run in your own terminal:` line and exits 0.
On a host with hooks it then adds the upgrade notice, once per new version: it reads the last seen version in
`last-seen-version` in the data folder and saves `VERSION` there. With an older last seen version the line is
`anomaly: updated to <VERSION>. Changes since <last seen>: <changes>.` (the version table entries newer than the last
seen version, oldest first, joined by `; `), then `<n> problems on this install: run "anomaly doctor".` (`1 problem` for one;
the `fix:` lines of `doctor`, counted, not printed) or `No problems found on this install.`; with no `fix:` line and at
least one hook-only sentence the tail is dropped. After the tail come the hook-only sentences, one per finding, each
present one space apart: the plugin home option split from the home the skills use, an old data folder that still holds
files, and a default home that also holds records. Only the hook process sees the plugin variables, so `doctor` never
prints them; their conditions and exact texts are in `hook_only_findings` in
[`hooks.py`](../plugins/anomaly/anomaly_loop/hosts/claude/hooks.py), and a check that cannot read the disk gives no
sentence. A marker that is missing,
cannot be read or is not a version counts as absent: with a `profile.md` in home the notice says `Changes since 0.1.0:`, without one
nothing prints. The same or a newer last seen version prints nothing, and a newer one is replaced by `VERSION`. A marker
that cannot be written still prints the notice. A host with no hooks prints no notice and saves no marker.
It uses no model: `nudge` delegates formatting to `host.hooks.session_start(line, stdin_text)` when
the active host defines `hooks` (`hosts/claude/hooks.py`). On `claude`, it emits a single JSON object
combining `systemMessage` (the backfill line, the upgrade notice, the weekly line, then the `bench stale` lines, each present one space apart; shown to you and not added to the model's
context) and `hookSpecificOutput` (`additionalContext: "anomaly session: <session_id>"` when hook
JSON on stdin holds a valid `session_id`, then on a second line the plugin read rule, `READ_RULE` in
[`hooks.py`](../plugins/anomaly/anomaly_loop/hosts/claude/hooks.py)); hosts without `hooks` emit `{"systemMessage": line}` when
a line exists. The hook gets `home` and `data` from `ANOMALY_HOME` / `CLAUDE_PLUGIN_OPTION_HOME` and
`ANOMALY_DATA` (or OS defaults). On `claude`, when `CLAUDE_PLUGIN_OPTION_HOME` is set and not an unfilled `${...}` placeholder, `ANOMALY_HOME` is not and `CLAUDE_ENV_FILE` is set, it appends `export ANOMALY_HOME=<shell-quoted option home>` to that file (the hook appends it again on `clear` and `compact`; a probe showed that a `clear` starts a new env file), so later Bash calls resolve the same `home` ([ADR-0119](adr/0119-session-start-hook-exports-anomaly-home.md)); a failed write changes neither the output nor the exit code 0. It starts `python` from the `PATH` without a
shell. On a system where the command is only `python3`, change all seven `command` values (the nudge,
the `measure`, `backfill` and `raised collect` runs, the subagent Bash check, the session-name hook and the subagent-note hook) in `plugins/anomaly/hooks/hooks.json`.

### The subagent Bash check

```
anomaly check subagent-bash < <hook JSON>
```

The third hook in `plugins/anomaly/hooks/hooks.json` is a `PreToolUse` hook on `Bash` that runs this
check on every Bash call, with the same `python` command and no shell as the nudge. It reads the hook
JSON on standard input and, for any subagent (the input has `agent_id`), denies a command that writes
a file through the shell, so the rule of the build briefs (edit files only with Edit or Write) is
enforced and not only asked, but only for the shell forms listed in The pre-merge check and the
seam ledger; other file writes, such as `cp` or `mv`, are not checked (the Accepted risks of
ADR-0022). The deny reason names Write and Edit. It also says to run the command again without the
write to read its output, and that the refusal is not a `blocked:` stop. The main window is never
checked, and the check uses no model ([ADR-0022](adr/0022-subagent-bash-write-check.md)).

### The subagent-note hook

```
anomaly subagent-note
```

The `SubagentStart` hook in `plugins/anomaly/hooks/hooks.json` runs this, with the same `python`
command and no shell as the others, only for agents whose type its `matcher` accepts: the plugin's
own agents. On `claude` it prints one JSON object whose `hookSpecificOutput` holds the plugin read
rule as `additionalContext` (`READ_RULE` in
[`hooks.py`](../plugins/anomaly/anomaly_loop/hosts/claude/hooks.py)); on a host without `hooks` it
prints nothing. It exits 0 in both cases.

### The session-name hook

```
anomaly session-name < <hook JSON>
```

The fifth hook in `plugins/anomaly/hooks/hooks.json` is a `UserPromptSubmit` hook (no matcher) with the
same `python` command and no shell as the others. It reads the hook JSON on standard input and prints a
`sessionTitle` (`hookSpecificOutput`), or nothing. It uses no model and reads only the transcript file
named by `transcript_path` (`plugins/anomaly/anomaly_loop/hosts/claude/session_name.py`).

- **Names it reads.** The whole `session name:` lines in the results of the Bash calls that ran
  `worklog start`, `worklog name`, `build start` or `review start` (`NAMING_CALLS`), in file order.
  With none, it prints nothing.
- **The rule.** The first name is the base. A later name of the form `<first name> · from <NN>` (the
  one from `worklog name`) replaces it as the wanted title; the earliest such name wins. It prints the
  title only when it is not the current `session_title`, and only when no title of the transcript
  (`custom-title` records) is the first name or a ticket-form name, or the current title still is the
  first name. So a title you set by hand after anomaly's name stays; a title set before the first
  name line is replaced.
- **Resume.** On `SessionStart` with source `resume`, the same rule runs and the title is added to the
  `hookSpecificOutput` of the `nudge` hook as `sessionTitle`; a failure there leaves the rest of that
  output as it is.
- **A started session keeps its title.** A session started with a title (`start_session`)
  keeps it: the desktop app takes a title change from the CLI only for a session whose
  title it set itself, so the hook cannot rename a started one (ADR-0071). The starters run
  `worklog name` and pass the name as the title of the new session. The starting session detaches
  the started session in the same turn and never offers it as a card (ADR-0108); the detach bullet of
  [boundaries.md](../plugins/anomaly/docs/boundaries.md) owns that rule (ADR-0083), and the same file
  owns the context line past which specify offers a session for slice.
- **Failure.** A transcript that cannot be read or parsed prints nothing and never blocks the prompt.
- **Off switch.** With the profile key `session_names` set to `off`, no `session name:` line is
  printed, so the hook finds no name (see Profile).

### calibrate

`calibrate` is the weekly review. Say "calibrate" or "review the backlog" (or follow the
nudge). The skill is `anomaly:calibrate`; it runs only when asked. It runs `measure`, shows the
digest and the week's list-price dollars by model (`calibrate usage`; the skill asks you for the
`/usage` percentage), tidies the backlog, lets you pick one batch of problems to fix, and records
the batch as one experiment. A fix whose target is the plugin has its steps in the side file
[PLUGIN-FIX.md](../plugins/anomaly/skills/calibrate/PLUGIN-FIX.md). A script does the ranking, the
recording and the arithmetic:

```
anomaly calibrate plan    [--home <dir>]
anomaly calibrate effort  [--home <dir>] --set <signature>=S|M|L [--set ...]
anomaly calibrate declare [--home <dir>] --signature <s> [--signature ...] --expect '<effect>' --metric '<name>' --guard '<name>' [--kind <kind>] [--skill <new skill>] [--check-by <date>] [--effort S|M|L] [--approved]
anomaly calibrate fix     [--home <dir>] --signature <s> (--ref <commit or file> | --addendum '<line>') [--date <date>] [--budget '<text>']
anomaly calibrate verify  [--home <dir>] --signature <s> [--again]
anomaly calibrate decide  [--home <dir>] --signature <s> --result keep|revert [--alarm rework|late-catch]
anomaly calibrate close   [--home <dir>] --signature <s> [--signature ...] [--stale]
anomaly calibrate merge   [--home <dir>] --into <stays> --from <folded in>
anomaly calibrate drop    [--home <dir>] <signature> --reason '<text>'
anomaly calibrate usage   [--home <dir>] [--pct <n>]
```

Every action also takes the `--data`, `--host`, `--user-config` and `--plugin-root` options of `digest`.
Every action that writes regenerates `INDEX.md` and, when `home` is in a git repository,
commits only the files it wrote, with `chore(anomaly): calibrate <what>`. Every action but
`plan`, which only reads, answers a write the sandbox denies with the `run in your own terminal:`
line (see Denied writes).

**Plan.** First the housekeeping, each list from the digest section that owns it:
near-duplicates (merge), stale anomalies (`close --stale`), experiments due (verify) and unused plugin
skills (removal). Then the `## Backlog` section (below), and the open and reopened problems in batches: a `repo:` or `plugin:` scope
is one batch; any other scope (`global` and the like) is split by target (`target: <target>`),
and problems without a target share one `untargeted` batch. The batches are ranked by the summed
score of the problems that can be fixed now; inside a batch the order is score, then the lower
effort (`S`, `M`, `L`, then not set). The plan ends with the metric names, the allowed guards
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
  takes none. `fix home: none, not one skill or agent of the plugin` (`calibrate_common.NO_PART` in
  `anomaly_loop/calibrate_common.py`) marks a plugin target that is not a single skill or agent of this
  plugin (plugin code/docs, or an `anomaly:<name>` target whose name is no skill or agent): there
  is no addenda file to fix.

**Backlog limit.** The `## Backlog` section of `calibrate plan` stands between the housekeeping
and the batches. The digest does not print it; the digest's own backlog section is a different
one. Its limits are in `plugins/anomaly/anomaly_loop/constants.py`. Its first line is the effort
line: of the problems of any status first seen in the last `EFFORT_WINDOW_DAYS` days, today
included, how many have an effort.

```
effort: 9 of 12 problems first seen in the last 30 days
effort: 1 of 1 problem first seen in the last 30 days
effort: no problems first seen in the last 30 days
```

Its second line, the backlog line, counts the open and reopened problems (never wins) against
`BACKLOG_LIMIT`. At or under the limit it reads:

```
backlog: 124 open problems, limit 150
backlog: 1 open problem, limit 150
```

Over the limit it names the excess, how many problems the stale section offers (when it offers
any), and how many problems the list below offers:

```
backlog: 163 open problems, limit 150: 13 over; offer to close the 13 below as stale
backlog: 163 open problems, limit 150: 13 over; only 8 can be offered; offer to close the 8 below as stale
backlog: 163 open problems, limit 150: 13 over; none can be offered yet
backlog: 163 open problems, limit 150: 13 over; 2 are offered as stale above; offer to close the 11 below as stale
backlog: 163 open problems, limit 150: 13 over; 1 is offered as stale above; offer to close the 12 below as stale
backlog: 163 open problems, limit 150: 13 over; 2 are offered as stale above; only 8 more can be offered; offer to close the 8 below as stale
backlog: 163 open problems, limit 150: 13 over; 1 is offered as stale above; only 8 more can be offered; offer to close the 8 below as stale
backlog: 163 open problems, limit 150: 13 over; 2 are offered as stale above; no other can be offered yet
backlog: 163 open problems, limit 150: 13 over; 1 is offered as stale above; no other can be offered yet
backlog: 163 open problems, limit 150: 13 over; the 13 offered as stale above are enough
backlog: 151 open problems, limit 150: 1 over; the 1 offered as stale above is enough
```

The list holds the problems that may be offered as `stale` (see Stale above; a record that
`validate_anomaly` refuses, or whose file name is not its signature, is never offered), are not in the
stale section, and were last seen more than `BACKLOG_QUIET_DAYS` days ago. It is ordered by
lowest score, then longest quiet, then signature, and is no longer than the excess less the
number in the stale section. Each line reads
`- <signature>: score <score>, last on <date> (<n> days ago); offer stale`. Nothing is refused
and nothing closes by itself: after your yes, `calibrate close --stale` closes the chosen ones
([ADR-0116](adr/0116-the-backlog-has-a-limit-that-offers-closings.md)).

**Declare, then change, then record.** `declare` writes the experiment before the change: the
expected effect, exactly one primary metric, exactly one guard, the session kind, `declared_on`
(today), with a plugin checkout `commit` (its HEAD sha) and, only when given, `check_by`. The
guard must be a quality signal: `rework sightings`, `late-catch sightings` or `interrupts`.
`declare` refuses a second `--metric` or `--guard`, a missing guard, any other guard, an unknown
metric name, a guard equal to the metric, a win, a closed anomaly, and an anomaly whose experiment
is still running (its fix recorded and its result blank or `inconclusive`). It also refuses any new
experiment while more than `OVERDUE_LIMIT` (in `anomaly_loop/calibrate_declare.py`) experiments have a fix
recorded, a check date on or before today and no result (`records.is_due`, by date only, not the
session trigger of Due), or are `inconclusive` with a moved check date on or before today (waiting
on `decide`), and names that count and the limit: verify or decide them first. A batch counts once,
and a switch-over is left out, since its check date alone never makes it due. It refuses `fix
rounds per ticket` with a skill, given or drafted: `anomaly: experiment for <signatures>: the metric
fix rounds per ticket takes no skill, got <skill> (clear a drafted one with --skill ''): a
switch-over compares sessions, not tickets`. It says how many
sessions of the chosen kind ran in the last 28 days, and warns below 20, the number a session
metric's experiment waits for (then leave the kind out). It prints the same line for `fix rounds
per ticket`, where the kind filters only the guard (see Verdict). When the metric counts sightings
and the backlog does not yet cover the 28 days before today, it names the first fix day that can be
judged on them and suggests the `interrupts` guard; it says nothing of the kind when the metric is `sightings since the fix`, which needs no baseline.
A guard the quality alarm watches (`rework sightings`, `late-catch sightings`) gets a `guard:` line
saying it is watched by the alarm of the digest and not judged per experiment (ADR-0054). A finished experiment is moved to `## Earlier
experiments` and the new one takes its place. A target that is part of this plugin
(`anomaly:<skill>` in any case, or a path inside the plugin folder or its checkout) needs
`--approved`: the loop proposes changes to itself and applies them only after your explicit yes.
After the change, `fix` writes `fixed_by` as `YYYY-MM-DD · <ref>` and sets the status to `fixed`.
It refuses an experiment that `declare` did not write, and a `--date` before `declared_on`. A
blank `check_by` becomes the fix day + 21 days. For `fix rounds per ticket`, its line is `fixed:
<signatures> · fixed_by <fixed_by> · check by <date> or after 40 counted tickets of 5 or more
units`.

**The rule budget.** When `--ref` names a commit of the plugin checkout that adds more lines than
it removes in any plugin `skills/<name>/SKILL.md` (the commit against its first parent, so a merge
counts every change it brought), `fix` refuses it unless `--budget '<the line removed or merged, or
why none can go>'` is given. The text passes the privacy checks and is logged as `budget <date> ·
<text>` under `## Addenda log`, in every member of a batch. A ref that names no commit of the
plugin checkout (a file, or a commit of another repository), or no plugin checkout at all, has no
diff to count: the check is skipped and `fix` prints the `BUDGET_SKIPPED` line
(`check_skill_budget` in `anomaly_loop/calibrate_declare.py`).

**A batch experiment** ([ADR-0031](adr/0031-one-experiment-per-calibrate-batch.md)). `declare`
with several `--signature` values declares one experiment for the whole batch: each anomaly is
checked as a single `declare` checks it, then gets the same block with one new `batch: <id>`
(`new_batch_id` in `anomaly_loop/calibrate_declare.py`), and the `declared:` line names them all and ends
with `· batch <id>`. Options left out take the first signature's draft; `declare` refuses a later
anomaly whose undeclared draft differs from that one in a value the command line leaves out, and a
declare that names only part of a batch whose experiment has no result yet. `fix` with any
member's signature records the same `fixed_by` and the status `fixed` in every member
(`records.batch_members`), and a second `fix` is refused, so the batch's changes land as one ref.
`verify` with any member judges the batch once: the primary metric over the sessions since the
fix (`fix rounds per ticket` over tickets, see Verdict), and for `sightings since the fix`, and the
fix-day sightings, those of every anomaly holding the batch id, a closed one too (`own_sightings` in `anomaly_loop/verdict_metrics.py`, through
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
| `weighted tokens without security` | a session's weighted tokens less those of `anomaly:security` and of the agent that holds the security lens (the agent of a `reviewers.security` line), both when they differ, in the row's `tokens_by_agent`; a row without those entries keeps its whole weighted tokens, and ports that cannot be read stop the metric, compared as medians. For a switch-over, which adds the security reviewer as new coverage ([ADR-0013](adr/0013-switch-over-compares-skills.md)). Not a digest trend; read like weighted tokens, with active minutes beside it |
| `active minutes per merged ticket` | a session's active minutes divided by the distinct merged tickets of the work-unit `build` lines it wrote, compared as medians; the count is `unit_report.merged_tickets`, and the metric is `minutes_per_ticket` in `anomaly_loop/verdict_metrics.py`. A session with no merged ticket has no value: it is skipped, never read as 0. Not a digest trend |
| `fix rounds per ticket` | the mean number of passes of fixing review findings per merged ticket: the `fix_rounds` of the ticket's `build` line with the latest `ended` (`unit_report.merged_counts`). Its sides hold tickets, not sessions, with their own limits (see Verdict) and their own due rule (see Due). A ticket with no count is left out and counted, never read as 0. It takes no skill. Not a digest trend |
| `sightings since the fix` | the anomaly's own sightings; for a batch experiment, those of every member, a closed one too. As the primary metric (a rare-event metric, for a fix that moves no number) it is judged by whether the anomaly came back, not as a rate (see Verdict) |
| `<category> sightings`, for example `rework sightings` or `late-catch sightings` | sightings of problems in that category, per session. As a guard, `rework sightings` and `late-catch sightings` are watched by the quality alarm, not judged by `verify` |
| `model-weighted tokens per dispatch <agent>`, for example `model-weighted tokens per dispatch anomaly:facts` | a session's `model_weighted_by_agent` entry for that agent divided by its dispatch count (`subagents.by_type`), compared as medians. Each API call's weighted tokens are multiplied by its model's factor, so a cheaper model shows as a saving (see measure). The agent name is the one `tokens_by_agent` uses and keeps its case. A session with no dispatch of the agent, with a call of it on a model with no factor, or with a spawn without `.meta.json` (`skipped_spawns` above 0: its dispatch count would be short) has no value: it is skipped, never read as 0, and `verify` counts the second and third kind on a line each (a session of both is counted as the third). Read like weighted tokens, with active minutes beside it |

User corrections and review misses reach the backlog through `observe` as rework and late-catch
sightings, so those two are the usual guards; both are watched by the quality alarm (ADR-0054), not
judged per experiment. Sightings are rare, so a sighting metric is read as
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
almost never seen). For `fix rounds per ticket`, tickets take the place of the sessions: it is due
at `EXPERIMENT_CHECK_TICKETS` (40) counted tickets of `VERDICT_MIN_UNITS` (5) or more units on its
after side (see Verdict) or at its `check_by` date, whichever is first. The ticket count needs no
`kind`, but it needs a dated `fixed_by`. Experiments due then says `<n> counted tickets since
the fix`. A switch-over is due only after 20 sessions on its after side, sessions that
ran the new skill and no other build skill; its check date alone never makes it due. An
`inconclusive` experiment is due again when its moved
check date comes, for your decision. A draft without a fix is never due. The digest, the nudge
and `calibrate verify` all use this one rule (`due.experiment_due`).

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
- **A ticket metric** (`fix rounds per ticket`) has sides of merged tickets, not of sessions.
  Before: the tickets merged in the 28 days before the fix day. After: the tickets merged after the
  fix day, of a unit whose work-log lines all have a readable date after the fix day. Every other
  ticket, and one with no readable date, is on neither side. No skill goes with this metric, and
  the kind filters only the guard, never the tickets. The value of a side is the mean over its
  counted tickets (those with a fix-round count), and chance alone shuffles whole work units
  between the sides. A verdict needs `VERDICT_MIN_TICKETS` (20) counted tickets and
  `VERDICT_MIN_UNITS` (5) units that hold them on each side. With fewer, the metric cannot be judged
  yet, so without a worse guard the result is `inconclusive`. The 10% level and the 15% change
  are the same as above.
- **The guard is tested one way**, for "did it get worse?" (a watched guard is read but not
  judged, see below). It is `worse` only when chance alone
  for a rise at least as large is 10% or less, the rise is 15% or more, and each side has at
  least 5 sessions. A fall is never `worse`, so a guard is never `better`, only `worse` or
  `same`. A sighting guard that would be `worse` but has fewer than 2 of its sightings since the
  fix is `thin`: it cannot count as worse. `verify` does not meet this state, since every
  sighting guard is watched; only the quality alarm uses `thin`.

When goals conflict, quality comes first, then your time, then tokens:

1. the guard got worse: `revert` (a watched guard skips this step and the guard condition of step 4);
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
`unproven`: kept, but not proven, because chance alone would also explain the quiet. Only a worse guard blocks this; an `interrupts`
guard that cannot be judged yet (too few sessions) is named in the reason; a watched guard is named
by the watched note. `unproven` is written like `keep`: the anomaly stays fixed, the experiment is not due
again, and a later sighting reopens the anomaly as it does for any fixed one.

**A shared guard rise** ([ADR-0053](adr/0053-a-shared-guard-rise-goes-to-the-user.md)). Since
ADR-0054 it applies to the `interrupts` guard only; the sighting guards are watched (see below).
Experiments that landed in the same days share the rise of a guard. When the guard is worse, `verify` looks for **peers**: other
experiments outside this batch whose fix day is from this fix day to today, of the same kind or
with no kind. With none, step 1 above reverts as before. With one or more, the guard alone does
not revert: a rare-event primary whose anomaly came back still gives `revert`, and so do worse
active minutes or a worse metric; otherwise the result is `inconclusive`, the reason names the
first 2 peers and counts the rest, and the check date is set to today, so you decide with
`decide` at once. More time would not tell experiments that share a window apart.

`verify --again` judges once more a result that `verify` wrote (its reason ends with one of the
rules below), under the rules of today. It refuses a result the user decided, and a `revert` of a
fix that was an addenda line (the revert removed that line). When the new result is not `revert`,
an anomaly reopened by the old one goes back to `fixed`, unless it has a sighting after the fix day.

Every reason ends with the rule that produced it, `permutation test, ADR-0009`,
`rare-event rule, ADR-0009` or `shared-guard rule, ADR-0053`, so a result written under the older
15% rule can be told apart. With a watched guard the reason adds the watched note before the rule.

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
because the guard is shared. A watched guard has the role `guard, watched by the quality alarm`
and is shown the same way, but its line sets no result. `revert` reopens the anomaly; when the fix was an addenda
line, it also removes that line from its file, commits that file alone and prints
`removed: <line>` (from `verify` or `decide`). `decide` is accepted once the
moved check date of an inconclusive result has come, or when an experiment is due but its metric
or fix date cannot be measured (older records).

For `fix rounds per ticket`, the values on the metric's line have one decimal and `n` counts
counted tickets. Under its limits the line ends `; fewer than 20 tickets or 5 units on a side`,
with no change and no verdict word. The next line is `- tickets: 2+ fix rounds <p>% before, <p>%
since; median changed lines <n> before, <n> since`, with `-` for a value that no ticket gives. It
ends `; left out, no fix-round count: <n>` when a ticket of either side has no count.

**A watched guard and the quality alarm** ([ADR-0054](adr/0054-a-sighting-guard-is-a-weekly-alarm-in-the-digest.md)).
`rework sightings` and `late-catch sightings` (`ALARM_GUARDS` in `anomaly_loop/constants.py`) stay
allowed guards, but `verify` does not judge them. It reads and shows the guard, and it never sets
the result: no `revert`, no shared `inconclusive`, no `thin`, and a `keep` does not need the guard
to hold. Every reason of an experiment with such a guard adds `the guard <name> is watched by the
quality alarm, ADR-0054` before its rule, and `declare` says the same on a `guard:` line. A primary
metric that counts sightings of a category keeps its per-experiment verdict. `interrupts` stays a
judged guard (steps 1 to 5 above and ADR-0053). The digest reads the watched guards instead (see
**The quality alarm** under The digest: trends), and `decide --alarm` writes the revert.

`calibrate decide --signature <s> --alarm <category> --result revert` (`rework` or `late-catch`,
or the full guard name) reverts an experiment that a firing alarm line names, whatever its result
and whether or not it is due. It is refused for a category that is not a watched guard, for any
`--result` but `revert`, and when no firing line of that guard names the experiment or a member of
its batch (`firing_alarm` in `anomaly_loop/calibrate_verdict.py`). The revert goes into every member of a
batch, and the reason is `reverted by the user on the <guard> alarm (<kind>); it was <old result>; ADR-0054`, with
`pending` as the old result when it has none.

When the metric is `model-weighted tokens per dispatch <agent>`, `verify` prints up to two more lines
after the readings. `- sessions skipped for a model with no factor: N` counts the sessions of both
windows that have no value because the agent had a call on a model with no factor.
`- sessions skipped for a spawn without .meta.json: N` follows it and counts those left out for a spawn
without `.meta.json`. A session with both is counted on the second line only. Each line is left out when
its N is 0.

When the experiment has a `commit` and there is a plugin checkout, `verify` prints one more line just
before the result: `- plugin changes since the declare (<short sha>): N commits to skills/ and
hosts/ and anomaly_loop/ (a warning only)`. N counts the commits after that sha up to HEAD, merge commits left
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
anomaly assess check  [--home <dir>] (--source <link | text | -> | --source-file <file>)
anomaly assess record [--home <dir>] --slug <slug> (--source <link | text | key | -> | --source-file <file>)
    --verdict <adopt|trial|park|reject> [--revisit <date>] [--related <signature or target>]...
    (--body <text | -> | --body-file <file>) [--replace]
    [--signature <s> --category <c> --target <t> --scope <s> --impact <1-3> --effort <S|M|L> --summary <text> --fix <text>]
    [--expect <text> --metric <text> --guard <text> [--check-by <date>]]  [--already-applied]
```

- `check` prints `assess: seen before` and the earlier idea, or `assess: new`, the key to use
  for the record, and the open anomalies by score. Like `observe list`, it prints the
  missing-profile line first, and last the addenda of assess and of `anomaly:digest` (see
  Addenda files).
- `record` answers a write the sandbox denies with the `run in your own terminal:` line (see
  Denied writes).
- Text options have a `-file` twin that reads a UTF-8 file (the skill uses it so that quotes in
  the text cannot break the command line); give one of the two. `-` reads standard input.
- `record` refuses an input whose key is already used by an idea with another slug, and refuses
  an existing slug unless `--replace`. With `adopt`, give a complete experiment draft and either
  describe a new anomaly (`--category`, `--summary`, `--fix`, `--impact` and `--effort` are
  required; `--impact` is 1 to 3 and `--effort` is `S`, `M` or `L`; a signature that already exists is
  refused) or name an open anomaly that has no experiment (nothing else is changed).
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

### raised

`raised` (shared parts in `plugins/anomaly/anomaly_loop/raised.py`; parser in `raised_cli.py`, `collect` in `raised_rows.py`, `label`, `batch`, `hand-sample` and `hand-apply` in `raised_label.py`, `report` and `forget-text` in `raised_report.py`) records every finding a reviewer raised and the labels of those findings. Each finding is stored for every user without its text; the text is saved only with `finding_text: on` (see Profile, [ADR-0106](adr/0106-a-raised-finding-is-stored-by-default-without-its-text.md)). `raised batch` and `raised hand-sample` need the text, so with the key not on they print `raised: off (set finding_text: on in the profile)` and stop; `raised forget-text` is refused while the key is `on`; the other actions run with any value. A reviewer can name the cause at the end of its finding line (which agents do: see [Benchmark](#benchmark), [ADR-0107](adr/0107-the-reviewer-names-the-cause-of-each-finding.md)). A **cause** and an **origin** label each take one value of a closed list, `RAISED_CAUSES` and `RAISED_ORIGINS` in `plugins/anomaly/anomaly_loop/constants.py` ([ADR-0100](adr/0100-a-raised-finding-gets-one-cause-and-one-origin-label-from-closed-lists.md)). The files are in Data layout; the two project files are in [formats.md](../plugins/anomaly/docs/formats.md).

- `raised collect [--projects <dir>] [--quiet]`: reads the changed reviewer transcripts through the host's transcript importer and adds one row without text per new finding line to `raised-findings.jsonl` (a repeated finding gives none), with the reviewer's cause when the line names one of `RAISED_CAUSES`. With `finding_text: on` it also adds the text to `raised-text.jsonl`, except for a line the privacy check refuses. A stored row of an older version that holds its text is first split over the two files, with the key off too; no row is deleted. A line of `raised-findings.jsonl` that is no JSON object is dropped when collect writes that file again, which it does to add rows, update an outcome or split such a stored row. It also moves the valid lines of the pending label files of the projects it knows to `finding-labels.jsonl`. It holds `raised.lock`, prints counts only, and skips (with one line, nothing under `--quiet`) when home is read-only or another run holds the lock. On Claude Code an async `SessionStart` (`startup|resume`) hook in `plugins/anomaly/hooks/hooks.json` runs it with `--quiet`. `--projects` is the transcript root (default: `ANOMALY_PROJECTS`, then the projects default of `paths.py`); a missing transcript root exits 2 with `transcript folder not found`, except under `--quiet`, which reads no transcript and still moves the pending lines. It moves only the pending lines whose finding is stored; the rest stay in the file.
- `raised label --file <file> --model <name> [--relabel-other]`: stores the label lines of a file (`-` is standard input), as the labeller prints them, as model rows. A line is skipped when it is no label line, its finding is unknown, or the finding already has a model label of that kind. `--relabel-other` lets a cause label replace a stored model cause of `other`. With a read-only home the rows go to the project's `.anomaly/raised/pending-labels.jsonl`; when the current folder has no `.anomaly` folder, the command is refused (exit 2) and writes nothing.
- `raised batch <cause|origin> --out <path> [--limit <n>]`: writes the stored findings that have their text and no model label of that kind, for a labeller: one file for a cause, a new or empty folder of ticket packets and the origin rules for an origin. A cause batch leaves out a finding with a reviewer cause unless it has a hand label of the cause. It needs `finding_text: on`. Findings (for an origin, tickets) with a hand label of that kind come first; the rest are drawn from the whole file in a fixed mixed order (`raised_label.sample_order`), not oldest first, and a ticket's count of findings does not move it ([ADR-0105](adr/0105-label-batches-are-a-simple-random-sample-by-hash.md)). It prints the count. `--limit` defaults to `RAISED_CAUSE_BATCH_LIMIT` or `RAISED_ORIGIN_BATCH_LIMIT` in `constants.py`.
- `raised hand-sample`: writes `.anomaly/raised/hand-labels.md` with a sample of stored findings that have their text, a ticket file and no hand label, for the owner to fill in; findings with a reviewer cause come first, each group in the same mixed order, and the file does not show that cause. It refuses to replace a file that exists. It needs `finding_text: on`.
- `raised hand-apply`: stores the filled `hand-labels.md` as hand rows; a block counts only with both `cause:` and `origin:` filled and an id that is a stored finding (else it is skipped); a block that names a field twice refuses the whole file. For a cause, a hand label wins over the reviewer's cause, which wins over a label of the label agent; for an origin, a hand label wins over a model label.
- `raised report`: prints counts only: the rows by lens, severity, round and outcome, the labels by cause and origin, the share of `other`, how many causes the reviewer, the label agent and the owner's hand gave, the agreement of the hand labels with the reviewer's causes and with the label agent's (two lines), and the agreement of hand and model origin labels. A `labels unchecked` line stays until the hand check of `CHECKED_ROWS` and `CHECKED_PERCENT` in `raised_report.py` is met: one for the origin, and for the cause one each for the reviewer and the label agent when that one gave a cause. It also prints the tickets of each cause and origin with their cost, marked as a link and not a proof, and the subagent seconds. While `finding_text` is not `on` and home holds finding text, it ends with a reminder line that starts `text stored:` and names `raised forget-text`; when that text cannot be read, the line is `text stored: unknown, it could not be read: <error>` and the counts are still printed. With no stored rows it prints `raised report: no rows`, and that reminder line when it applies. The cause and origin counts cover findings that have a label or a reviewer cause only, and labels stored before the mixed order of `raised batch` (v0.12.0 and older) lean to the oldest sessions.
- `raised forget-text [--write]`: prints how many findings have their text in home and how many of those have no cause from any giver. With `--write` it removes the text: it removes `raised-text.jsonl` and the temporary files a stopped write leaves, and rewrites without text any row that still holds it. A line of `raised-findings.jsonl` that is no JSON object can hold text, so it counts as stored text (0 in the count) and `--write` deletes it for good. The rows without text and the labels stay. It is refused (exit 2) while `finding_text` is `on`, and with `--write` also when `raised.lock` is still held after the wait or home cannot be written; it prints `forget-text: no text stored` when home holds none. A project's `.anomaly/raised/hand-labels.md` also holds problem text, and `forget-text` does not touch it. The files `raised batch --out` writes also hold problem text, and `forget-text` does not touch them.

## The fork lane

The power-user lane: you change the plugin's own text, judge the change as an experiment, and send
your contribution as a PR. It needs no code of its own: the `plugin_repo` profile key already lets an
installed copy calibrate plugin text through a checkout.

1. Fork the plugin's repository on GitHub, then clone your fork.
2. Set `plugin_repo` in your profile to the plugin folder inside the clone,
   `<clone>/plugins/anomaly`.
3. Install the plugin from your fork (`anomaly host install` or Claude marketplace from the clone's path; for Claude marketplace, first remove any earlier copy and marketplace).
4. Calibrate as usual. A target that is part of this plugin needs `calibrate declare --approved`,
   given only after your explicit yes. Make the change in the clone, commit it there, and record
   it with `calibrate fix --ref <commit>`.
5. Send the change as a PR: push it to your fork and open a PR to the plugin's repository.

With a checkout, `calibrate plan` marks no fix home (ADR-0055 dropped the legacy issue-filing CLI).
The digest checks of plugin skills (Needs rework, Unused plugin skills) read the clone's history.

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
anomaly ticket show       <ticket>
anomaly ticket gate       <ticket>
anomaly ticket set-status <ticket> <status>
anomaly ticket built      <ticket>
anomaly ticket open       <ticket> <items>
anomaly ticket result     <ticket> --branch <branch> [--merge <ref>] [--open <items>] [--ac AC-n ...] [--suites <n>] [--type-checks <n>] [--reviewer-passes <n>] [--high <n>] [--fix-rounds <n>] [--changed-lines <n>] [--repo <dir>]
anomaly ticket reviewed   <ticket> <sha> [--repo <dir>]
anomaly ticket verified   <ticket> <sha> [--repo <dir>]
anomaly ticket green      <ticket> <sha> [--repo <dir>]
anomaly ticket red        <ticket> <sha> <test path>... [--repo <dir>]
anomaly ticket red        <ticket> --changed <reason>
anomaly ticket proof      <ticket> look <report path> | measure '<command>' '<value>'
anomaly ticket adhoc      <task text> | --from <draft> [--slug <slug>] [--repo <dir>]
anomaly ticket amend      <file> [--after AC-n|D-n|T-n] '<text>'...
```

- A state line is plain (`Status: done`) or bold (`**Status:** done`); both are read, `Blocked
  by:` and `Model:` included. An edit changes only the lines it names, in the shape each line already has;
  every other byte stays, line endings and a missing final newline included. A line that is not
  there yet is added as a plain line after the nearest line that comes before it in the order
  `Status`, `Metrics`, `Built`, `Reviewed`, `Verified`, `Green`, `Red`, `Red-changed`, `Proof`, `Result`. Lines inside a
  fenced code block (three backticks or tildes) are examples and are never read or changed. A
  byte order mark at the start of a file does not hide the first line, and stays on write. Every
  action that writes a state line refuses a file with no `Status:` line: it is not a ticket (a wrong path).
- `ticket show` prints the state lines that exist (`Status`, `Blocked by`, `Covers`, the key line
  (under the name it has in the ticket), `Tests`, `Model` (always printed, as `Model: implement` when
  the ticket has no line), `Repro`, `Base` (the integration branch, which `build` reads here), `Built`, `Reviewed`, `Verified`, `Green`, `Red`, `Red-changed`, `Proof`) and a `warning:` line when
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
- `ticket gate` also runs the **copy check** (ADR-0051) when it would exit 0, on a `ready-for-agent`
  ticket outside the ad-hoc folder (`ticket.startable_copy_check`; a blocked, waiting, in-progress or
  done ticket is not checked). It compares each copied `D-n` and `T-n` block with `decisions.md` and
  each copied `AC-n` line with `stories.md` of the ticket's work unit. A copy that misses a source
  `Amended` line prints one `warning:` line with a `fix:` command (`ticket amend <ticket> --after
  <id> '<note>'...`); an id with no source line prints a `warning:` line; a main line that differs
  from its source prints an `error:` line and the gate exits 2. Only the note after `Amended <date>:`
  is compared, never the date. A missing source file is skipped (`ticket.copy_check`).
- `ticket set-status` rewrites `Status:`. For `in-progress` it also writes
  `Metrics: started <date time>` from the clock; a ticket that already has a start time keeps it
  (a resumed ticket).
- `ticket built` writes `Built: <date time>` from the clock: when the ticket's build ended, apart from
  the merge time of `Metrics:`, which holds the wait for its turn to merge. A second call keeps the first
  time, writes nothing, prints a line that says so and exits 0. A ticket that is not `in-progress` is
  refused. `conduct` runs it at the branch hand-back.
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
- `ticket green` adds or replaces one `Green: <sha>` line, by the same rule as `ticket verified`. It
  records that the touched tests passed at that commit, for a ticket that `build` runs under
  `conduct`; `Verified:` keeps its meaning of a full `command verify` run
  ([ADR-0088](adr/0088-under-conduct-a-ticket-merges-on-its-touched-tests.md)). `build verify --green`
  runs it in place of `ticket verified`; see [the pre-merge check](#the-pre-merge-check-and-the-seam-ledger).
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
  `Proof: look <report path>` (the `ui_check` report) or `Proof: measure <command> = <value>`. A ticket
  holds one `Proof:` line per kind: a second call of a kind replaces it. An old `Proof: look wave <n>`
  line is still read, a report path replaces it, and `--wave` is refused, naming the report-path call.
  Any kind other than `look` and `measure` is refused, naming both, and the ticket stays as it was.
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
  proof-kind tag such as `- [ ] AC-n [look]:`), `--after D-n` or `--after T-n` (in
  `decisions.md`) it goes right below that list item, and below the `Amended` lines already under
  it, so the dated lines stay in order. Under an `AC-n` it is indented like those lines (not at all
  when it has none); under a `D-n` or `T-n` it is always indented by two spaces and goes below the
  indented `Amended` lines only: a flat `Amended` line ends the block, so the new line goes above
  it (the block is what `ticket_lines.copied_blocks` copies). An id matches whole (`AC-1` is not the line of `AC-10`),
  and the first match outside a fenced code block is used. The text must be one line and pass the
  privacy check (no email address, credential, URL with a query, pasted program output or long
  opaque identifier). It has no length limit, because real `Amended` lines are long. An id that is
  not in the file, an id that is no `AC-n`, `D-n` or `T-n`, or a text that fails a check is an error
  (exit 2) and the file is left byte for byte as it was. This action does not need a `Status:` line.
- `ticket amend` with several texts writes one `Amended` line per text, in the given order; with
  `--after`, each goes below the one before it. Every text is checked before the one write, so one
  refused text writes none, and the error names it as `note <n>` (`run_amend` in
  `anomaly_loop/ticket_cli.py`).

## Frontier

`frontier` reads the tickets of one work unit and says which of them can start now. It needs no home
and no profile; the work unit is named by its folder.

```
anomaly frontier <work unit folder>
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
  with nothing startable. The stop report of `conduct next` counts such a ticket as open, unless `--stopped`
  names it.
- With no startable ticket, `frontier` prints each in-progress ticket and each blocked ticket with
  its unfinished blockers (`<ticket>: blocked by <NN> (<status>)`). It exits 1 only when nothing is
  in progress and at least one open ticket is blocked; while a ticket is in progress it exits 0, so
  `conduct` can offer to resume it. With every ticket `done` it prints one line that says the unit
  is finished and exits 0. A work unit with no ticket file is an error (exit 2).
- A ticket that is not `done` and has no `Blocked by:` line, or names a blocker number with no
  ticket file, is an error: one `anomaly:` line names each such ticket, nothing else is printed, and
  the exit code is 2.
- After the ticket lines, the copy-check lines of each startable ticket follow (the `warning:` and
  `error:` lines of `ticket gate`, see Tickets; `frontier` applies the same filter as the gate,
  `ticket.startable_copy_check`). They never change the exit code: only the gate stops a build.
- Then one `warning:` line names each AC of the unit's AC file that no ticket's
  `Covers:` names. The file is `stories.md` (ADR-0011); the AC lines are read as `check stories`
  reads them (`- AC-n:` or `- AC-n [<proof kind>]:`), and the uncovered ACs are found by the same
  function as in `check slice`. A unit with no `stories.md` gets one `warning:` line, not an error.

## Stop report

`conduct.wave_lines` builds the **stop report**: where a work unit stands,
in six lines, reading the unit's tickets like `frontier`, the conflict lines from `log.md` and the
cost from `unit_report.cost_line` (`unit_report.read_report`), writing nothing. Conduct step 13 prints those
lines from the `report` field of `conduct next` at each stop, and on `report_error` runs
`worklog add`, then `conduct next` again.

```
done: 1
failed: 1 (02-bravo)
open: 2 (03-charlie, 04-delta)
next: 03-charlie
cost: weighted tokens 3,000, weighted tokens per merged ticket 1,000, minutes per merged ticket 40.0, list-price dollars per merged ticket 2.50 (1 of 3 sessions without a price), elapsed minutes per merged ticket 35.0
conflict fixes: 0 of 1 merged tickets
```

- The lines come in this order, and the label opens each line. The three counts split the tickets:
  `done` is the tickets with `Status: done`; `failed` is the tickets that are `in-progress` with no
  `Result:` line (a run that stopped without a merge); `open` is every other ticket, which means
  startable, blocked, waiting for a person, and `in-progress` with a `Result:` line. `failed` and
  `open` give the ticket names after the count. An empty group says `0` and no names.
- In `conduct next`, a ticket that `--stopped` names and is not `done` counts under `failed`, and one
  that only `--running` names counts under `open`, whatever their status or `Result:` line.
- `next` is the startable tickets, as `frontier` finds them (the `start` entries of
  `frontier.classify`), that `--running` does not name, in ticket order, and `none` when nothing can
  start. It names tickets only: the `warning:` lines and the finished line of `frontier` are not part
  of it.
- `conflict fixes`: `<m>` is the `done` tickets and `<n>` those of them that `log.md` names in a line
  of stage `conduct` whose text is exactly `conflict <NN-slug>`; each ticket counts once.
- `cost` is `unit_report.cost_line(unit_report.read_report(home, unit))` for the unit. The work-unit key is
  the name of the folder, as in `worklog add`. A unit with no work-unit line returns `"report": null`
  and `"report_error"` set to `conduct.NO_LINES_ERROR` in `conduct next`. Its merged tickets come from the
  `build` lines of the work log, not from `Status:`, so `done` and the merged tickets of the cost
  line can differ.
- Read the lines by their label, not by position (unfilled `--home` notices go to stderr on `conduct next`).
- The rule for tickets is `frontier`'s: a ticket that is not `done` and has no `Blocked by:` line,
  or names a blocker with no ticket file, is an error. One `anomaly:` line names each such ticket,
  nothing else is printed, and the exit code is 2.

## Next step

`conduct next` prints the next step of a work unit as one JSON object on one line: the automatic
choices of conduct, decided in code instead of prose
([ADR-0035](adr/0035-user-stops-decided-by-conduct-next.md)). A ticket starts when its own blockers are
done and a place is free, with no waves
([ADR-0109](adr/0109-conduct-starts-a-ticket-when-its-blockers-are-merged.md)). It reads the tickets like
`frontier`, the unit's `seams.md`, `log.md` and `mr.md`, the user stops and the ticket limit of `ports` and the
tip of the branch on the `Ready:` line, and writes nothing. The JSON is `json.dumps` with its default arguments: one line, with
ASCII escapes. `--json` is required; it is the only form.

```
anomaly conduct next <work unit folder> --json [--context <k>] [--running <NN,NN>] [--stopped <NN,NN>]
                     [--red] [--inline] [--merged <NN>] [--home <dir>] [--host <host>]
```

- `--running <NN,NN>` names the tickets this conduct runs, by the numbers of the ticket files, with
  commas between them. Each named ticket that is not `done` is running, whatever its status: it takes a
  place and is not started again. A `done` one is ignored, and a number given twice counts once.
- `--stopped <NN,NN>` names those of the `--running` tickets that wait for an answer of the user. A
  stopped ticket (named and not `done`) keeps its place, and no ticket starts: the action is `wait`
  while another running ticket goes on, else `ask_user` with the stop `stopped`.
- `--red` says the integration tip is red: the action is `ask_user` with the stop `red_tip`, before
  every other rule, since no ticket starts or merges on a red tip.
- `--inline` says the tickets build in the main window: the ticket limit is 1, whatever
  `parallel_tickets` says. It is 1 on a host with no nested agents too.
- `--merged <NN>` names the ticket just merged, one number of a ticket file whose ticket is `done`. It
  adds the key `merged_line`, after `report` (and `report_error`) and before `clear_rule`; with no
  `--merged` there is no such key. The text is
  `merged <NN-slug> · <done>/<all> done · running <NN, NN> · started <NN, NN>`, with
  ` (conflict fixed)` after the slug when `log.md` has the `conduct` line `conflict <NN-slug>`.
  `running` is the `--running` tickets that are not `done`, a stopped one too, in ticket order;
  `started` is the tickets of the action `start`, in its order. An empty part is left out.
- `--context <k>` is the tokens of context in use, as the model estimates them. It is a whole number
  of 0 or more; with none, the context stop does not apply. At the limit `CONTEXT_LIMIT` of
  `plugins/anomaly/anomaly_loop/conduct.py` or more the action is `wait` while a `--running` ticket is
  neither `done` nor stopped, else `fresh_session` (or the `context_stop` question), also with a ticket
  in progress that is not named; below it, it is the action of the unit's state. With no `--context`, the action is
  `fresh_session` with `at` when the unit's newest `log.md` line is the `conduct` line
  `fresh session`, which conduct writes before it asks to start the session; with `--context` that line
  counts for nothing.
- Every object has `schema` (`2`; `progress` has its own) and `action`; the other keys depend on the action,
  and `reason` is there for every one:

  | action | keys after `schema` and `action` | when |
  |---|---|---|
  | `start` | `reason`, `tickets` | tickets can start |
  | `wait` | `reason` | a ticket of `--running` runs and none can start beside it, one of them is stopped and another goes on, or `--context` is at the limit while one goes on |
  | `fresh_session` | `reason`; `at` (the time of the line) for the `log.md` line | `--context` is at the limit or more and no running ticket goes on, or with no `--context` the newest `log.md` line is the `conduct` line `fresh session` |
  | `ask_user` | `stop`, `reason` (`ready` (`stale`) for the stop `frontier` when only tickets that wait for a person are left, `mr.md` has no `Merged:` line equal to its `Ready:` line and the `Ready:` line's sha is not the tip of its branch) | a stop is set to `ask`, `--red` is given, a ticket that `--running` does not name is in progress, every running ticket is stopped, or no ticket can start |
  | `finish` | `reason`; `ready` (`stale`) when the `Ready:` line's sha is not the tip of its branch | every ticket is done, and `mr.md` has no `Merged:` line equal to its `Ready:` line and holds no `Ready:` line whose sha is the tip of its branch |
  | `done` | `reason` | every ticket is done or waits for a person, and `mr.md` has a `Merged:` line (`mr cleanup`) equal to its `Ready:` line (a reopened unit's new `Ready:` value is read through the tip), or its `Ready: <sha> <branch>` line (`mr ready`, also with no MR to mark ready) names the tip of that branch |

- `schema` is `2` and a reader checks it first. A change only adds fields after the existing ones, with
  `clear_rule` always last. A rename or a removal of a field raises `schema`. A test pins the keys of
  each action, as it does for `progress`.
- `report` is a key of every action's object, before `clear_rule`: the six lines of the stop report
  (done, failed, open, next, cost, conflict fixes) as a list of strings, built by `conduct.wave_lines`. When the worklog has no line for the unit,
  the step is still printed, with `"report": null` and `"report_error": "no lines for work unit"`
  (`conduct.NO_LINES_ERROR`) after it; a report that cannot be read (a home file or `log.md` that is not UTF-8) gives `"report": null` and
  `"report_error"` with the error text, which names the file. With `--merged`, or with no
  `--context` and no `--red`, a `log.md` that is not UTF-8 ends the command instead: `merged_line` or
  the step reads it too.
- `clear_rule` (`missing`) is the last key of every action's object on `claude` when no allow rule of the
  repo's local settings file `.claude/settings.local.json` matches `mcp__ccd_session_mgmt__clear_session`,
  the tool a Claude session is cleared with (`conduct.clear_rule` delegating via `scans.clear_rule` to `hosts/claude/settings_scan.py`); with a matching rule, or on any non-Claude host (`getattr(active_host, 'settings_scan', None) is None`), `clear_rule` is omitted (`{}`). The repo is the folder that holds the unit's `.anomaly/` folder (`units.start_folder`).
  On `claude`, a rule matches as `hosts/claude/settings_scan.py:allows_mcp_tool` reads it: the tool name, the server name
  `mcp__ccd_session_mgmt`, or a pattern with `*` after the literal prefix `mcp__ccd_session_mgmt__`
  that matches the whole tool name; a glob with no literal server prefix, such as `mcp__*` or `*`,
  matches nothing. Only the `permissions.allow` list of that one file is read (`local_allow_rules`):
  no other settings file and no deny rule; a missing, unreadable or non-JSON file has no allow rule.
- The action comes from the first rule that holds, in this order: `--red` (`ask_user`, `stop` is
  `red_tip`); the context at the limit or more (`wait` while a running ticket is not stopped),
  or with no `--context` the `fresh session` line; a
  ticket in progress that `--running` does not name (`ask_user`, `stop` is `in_progress`, and `reason`
  names every such ticket: confirm that no other session runs it, then resume it); a stopped ticket
  (`wait` while another running ticket goes on, else `ask_user`, `stop` is `stopped`, and `reason`
  names the stopped tickets); with no named ticket
  running, no ticket left to do (`done` when `mr.md`
  has a `Merged:` line, which `mr cleanup` writes for a merged MR and which comes before the `Ready:`
  check, so a deleted branch is not stale; else `done` when the
  local tip `refs/heads/<branch>` of the branch on the `Ready:` line equals its sha, else `finish`:
  the tip moved, the branch is missing or there is no line; a moved tip or a missing branch adds
  `ready: stale`, and a line with a sha but no branch is no line, as `mr_state.ready_of` reads it); again with
  none running, every ticket left waiting for a person (`ready-for-human`, `needs-info`, `wontfix`) with that line on
  its tip (`done`; with the line off its tip, the frontier question below adds `ready: stale`). With no MR to mark ready (the `mr` port on its core default, or no `origin`),
  ship's ready step still runs `mr ready`, which writes the `Ready:` line alone, so `done` comes
  only after ship there too. Then tickets that can start give `start`. With none that can, a ticket of
  `--running` gives `wait`; with none running it is a blocked or waiting frontier
  (`ask_user`, `stop` is `frontier`, and `reason` holds the `frontier` lines).
- `start` lists the tickets to start now, as `tickets`: one `{ticket, reason}` each, `ticket` being the
  `NN-slug` stem. The places are the ticket limit (see Ticket limit; 1 with `--inline` or on a host with
  no nested agents) minus the running tickets. The
  startable tickets (the `start` entries of `frontier.classify`) that `--running` does not name are taken
  while a place is free, the one with the longest chain of unfinished tickets behind it first
  (`graph.chain_lengths`: the length of the chain, not the number of tickets that wait), and on a tie the
  lower number. One that shares a helper with a running or already chosen
  ticket is left out. One with no touched path is chosen only when nothing runs and nothing is chosen
  yet, and then nothing else is; while a running ticket has no touched path, nothing starts.
- At the context limit the `reason` of `wait` names the limit and the running tickets that go on. Else
  it holds every cause that applies, joined with `; `: the stopped tickets; `no free place` (the running
  tickets fill the limit); each blocked ticket with its `frontier` line; each startable ticket that
  shares a helper, with the seam and the other ticket; each startable or running ticket with no path in
  `Touches:`; each waiting ticket with its `frontier` line; `no ticket left to start` when every ticket
  is done or running.
- A ticket's touched paths are the file paths of its `Touches:` line (`ticket.touched_paths`): a word
  outside brackets that looks like a file (`ticket.looks_like_file`: a `/`, or a lowercase extension, as in `a.py`,
  `main.c` or `.gitignore`; not `e.g` or `v1.2`), or a backticked word that starts with a capital (`Makefile`). A bracketed note is never read for paths. The helper rule is per `seams.md`
  line (`seams.shared_helpers`): two tickets share a helper when each touches an owner file of one line,
  the same file or two; a shared file that is no owner file does not count. A touched path is an owner by
  `seams.same_path`, in either order: equal, one the `/`-bounded end of the other (`loop/ports.py`, `plugins/x/loop/ports.py`), or a folder and a path under it. The ledger lines are read with the `seams` readers.
- A stop set to `ask` turns its automatic choice into `ask_user` with `stop` naming it: `context_stop`
  turns the `fresh_session` of `--context` into the question (not that of the `log.md` line, written
  after the choice). The names, the defaults and the check of the values belong to
  `ports` (`Resolution.user_stops`, `ports.checked`); the profile mistake that `ports` refuses is
  refused here too: one `anomaly:` line, exit 2, nothing printed.
- An unknown unit folder, a `--context` that is not a whole number of 0 or more, a `--running` value
  that is not `<NN,NN>` or names a number with no ticket file, a `--stopped` value that is not `<NN,NN>`
  or names a number that `--running` does not, a `--merged` value that is not one `<NN>` or is not
  the number of a `done` ticket (also with `--red`), and a ticket that
  `frontier` reports as an error (see Frontier) end the command with one `anomaly:` line and exit 2.
- When `--home` is an unfilled placeholder, the `home:` notice goes to standard error, so standard
  output stays one JSON line.

### Unattended runs

To run a unit with no app and nobody watching, a shell loop can
start `claude --bg` on `/anomaly:conduct <unit>` again and again, and read `conduct next --json`
(see Next step) between runs to decide whether to go on. The recipe is text only: no code of the
plugin runs it. A headless run has no one to ask, so conduct prints its kickoff text. Save the recipe
as a file and run it with `sh <file>`: every `exit` in it would close an interactive shell.

```
unit=<the work unit folder, as an absolute path in the main checkout>
py=python3   # or python
field() { printf '%s' "$next" | $py -c 'import json,sys; print(json.load(sys.stdin).get(sys.argv[1], ""))' "$1"; }
first=yes
last_at=
while :; do
  next=$(anomaly conduct next "$unit" --json) || exit 1
  [ "$(field schema)" = 2 ] || { echo "unknown schema of conduct next" >&2; exit 1; }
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
    start|finish)
      if [ "$first" = no ]; then
        echo "conduct stopped at $action: $(field reason)" >&2; exit 1
      fi ;;
    *) echo "unknown action of conduct next" >&2; exit 1 ;;
  esac
  first=no
  last_at=$at
  num=$(printf '%s' "$next" | $py -c 'import json,sys; t=json.load(sys.stdin).get("tickets") or []; print(t[0]["ticket"][:2] if t else "")')
  name="$(basename "$unit") · conduct${num:+ · from $num}"
  id=$(claude --bg -n "$name" "/anomaly:conduct $unit") || exit 1
  [ -n "$id" ] || { echo "claude --bg printed no id" >&2; exit 1; }
  while :; do
    active=$(claude agents --json) || exit 1
    printf '%s' "$active" | grep -q -F "$id" || break
    sleep 30
  done
done
```

The first read differs from the later ones: before
any run, `start`, `finish` with no `ready` field and `fresh_session` start one, since no conduct
session is running yet. After a run, a `start` or a `finish` with no `ready` field means that conduct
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
- **Name.** `claude --bg -n "$name"` names the session. A `start` run gets the name a hooked
  session gets from `worklog name` (see The session-name hook): the unit folder name, ` · conduct`,
  and ` · from <NN>`, with `<NN>` the first two digits of the first stem (`NN-slug`) of the
  `tickets` list of the `start` action (`conduct.py`, `start_picks`). A `fresh_session` or `finish`
  run has no `tickets` list and gets the `worklog start` form `<unit> · conduct`, with no
  ` · from <NN>` part. A `--bg` run gets one prompt, so the session-name
  hook never fires there; `-n` is the only way the name reaches it. A person ran the call once
  on 2026-12-07 and saw the name in the session list.
- **Read.** `conduct next` runs with no `--context`. The loop acts only on
  `schema`, `action`, `at` and `ready`, `reason` for the message, and the first entry of `tickets`
  (its `ticket`) for the name; it never reads `mr.md`.
- **Go on.** `fresh_session` starts conduct again, in a new session, since conduct wrote the
  `fresh session` line before it ended. The loop keeps its `at`: a pass with the same `at` means
  the last run wrote no new line, so the loop stops instead of looping for ever (`at` is there
  only when the action comes from that line). On the first read `start` and `finish` start a run too.
  After a run they stop the loop and print the `reason`.
- **Stop.** `ask_user` stops the loop and prints the `reason`. Nobody answers inside a `--bg`
  session, so you answer by opening the unit in a session of your own. A `ready: stale` field, on
  `finish` or on that question, stops it too (see Next step). To be told, add your own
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
  Install the standalone `anomaly` CLI (`pip install -e .`), or call `python <repo>/plugins/anomaly/scripts/anomaly.py`
  directly without an install.

## Progress

`progress --json` prints where one work unit stands as one JSON object on one line, for a UI to
draw ([ADR-0025](adr/0025-progress-prints-a-versioned-json-report.md)). It reads local files only,
writes nothing and sends nothing off the machine. The JSON is `json.dumps` with its default
arguments: one line, with ASCII escapes. `--json` is required; it is the only form.

```
anomaly progress --json [--unit <name>] [--repo <dir>] [--home <dir>]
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
- `wave`: always 0, since conduct starts tickets without waves. The key stays so that an older reader
  still works.
- `counts`: `{"done", "failed", "open"}`, three numbers from `conduct.wave_counts` (see Stop report). `progress` does not know
  `--running`, so `failed` is each ticket that is `in-progress` with no `Result:` line, also one that
  runs now. A ticket that is left out of `tickets` is in no count.
- `next`: the startable tickets as a list of `NN-slug`, in ticket order, from the same function.
  Empty when nothing can start.
- `tickets`: one object per ticket, in ticket order (see below). A ticket that cannot be loaded, or
  that `frontier` would reject (no `Blocked by:` line, a blocker with no ticket file), is left out
  and a warning names it. A unit with no `tickets/` folder has an empty list.
- `mr`: `{"link", "reviewed", "verified"}`, the values of the `MR:`, `Reviewed:` and `Verified:`
  lines of `mr.md`. Each is null when its line is absent or has no value. `mr` itself is null when
  `mr.md` cannot be read; a unit with no `mr.md` gives the object with three nulls.
- `cost`: `{"weighted_tokens", "merged", "build_minutes"}` of `unit_report.read_report`, the numbers
  behind the stop report's `cost:` line: the weighted tokens of the measured sessions of the unit (a float, such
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
- `green`: true when the ticket has a `Green:` line with a value, else false.
- `build_minutes`: the minutes of the `build` lines of this ticket in `work-units.jsonl` that have
  both times, added up (`unit_report.minutes_of`). Null when none has both, and when `cost` is null.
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
anomaly mr body <work unit folder | ad-hoc ticket> [--draft] [--title '<text>'] [--docs-gate '<text>'] [--repo <dir>] [--home <dir>]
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
  the whole title is under `TITLE_MAX_CHARS` characters (a first word that does not fit is cut inside); a title with
  no summary left is an error.
  The AC file is `stories.md` (ADR-0011), as in `frontier`. `--title '<text>'` (one line) is the
  summary in place of that heading or title, for this call only: it is not stored, so the next
  `mr body` call needs it again. When the cut removes text of the summary, a `--title` one too, not
  only spaces or marks at its end (`TITLE_END_MARKS`), the file is written and one `note:` line on
  standard error says so (`CUT_NOTE`; all three names are in [`mr_body.py`](../plugins/anomaly/anomaly_loop/mr_body.py)).
- **Work unit sections.** Each is left out when it has no facts, and they come in this order. Only the
  tickets with `Status: done` count as merged.
  - Why: the `Why:` line of the AC file, its first letter a capital (the rest as written).
  - What changed: one line per merged ticket, from its title (a merge subject names only its
    branch, so it adds nothing to What changed; How to review lists each one).
  - Acceptance criteria: `n of m covered`, where m is the AC lines of the AC file and n those that a
    merged ticket's `Covers:` names (`check_stories.uncovered_acs`, the rule `frontier` uses); the missing ids
    follow as `missing: AC-4`. An AC that only `wontfix` tickets cover is withdrawn: it is left out of
    `n of m` and named as `withdrawn with wontfix tickets: AC-5`. An AC that only `ready-for-human` tickets with a `Proof:` line cover counts as covered and is named `by manual proof: AC-23`, before the missing ids.
  - Accepted by owner: each line of `held.md` (written by `held add` and `held close`) that ends
    ` · accepted: <reason>` or ` · later: <ticket or owner, date> <what>`, as
    `- <problem> — <answer> (ticket <NN>)`, or `(finish)` for ticket `finish`, `(held)` for a line of another shape. Then each `Open:` line of `finish.md` (written by `mr finish`)
    that holds ` — accepted: ` or ` — later: `, marked `(finish)`. A unit with no such line prints no section.
  - Still open: what has no answer. The `Open:` text of each merged ticket's `Result:` line, except `none`, with the ticket
    number; `ticket open` keeps that text current after a fix branch. Then each other `Open:` line of
    `finish.md`, marked `(finish)`. Then each line of `held.md` with no ending or an old `open:` ending, as
    `- <problem> (held, ticket <NN>)`; a line of another shape is listed as `- <line body> (held)`; a line that ends `fixed`, `dropped`, `accepted` or `later` is not listed.
  - Breaking changes: the `- Breaking:` lines of `decisions.md` and the numbered form
    `- D-n: Breaking: ...` (see `plugins/anomaly/docs/formats.md`); for the numbered form the fact stops before its
    `Why:` or `Source:`. Then each `Breaking:` line of `finish.md` that `decisions.md` does not already list.
  - Tested: the `full suites`, `type-checks`, `reviewer passes` and `High` counts of the merged tickets'
    `Metrics:` lines, summed (`ticket_write.metric_counts` reads them; a ticket built under `conduct`
    records `full suites 0`); then `- Full verify at the finish: passed on <sha>`, the `Verified:` value
    of `mr.md`, left out when `mr.md` has no such value (`mr_body.tested_lines`); and `Docs gate: <text>` when
    `--docs-gate '<text>'` is given (one line, checked for private content).
  - How to review: the line `Review the commits one at a time, in order:`, then one
    `- <subject>` line per commit (merge or not) on the first-parent chain of the current branch that
    is not on the base, oldest first (`mr_body.review_subjects`). Equal lines in a row are one line that ends
    ` (<n> merges)` when every commit of the row is a merge, else ` (<n> commits)`; equal lines with
    another line between them stay apart, and a subject the body drops is not counted and does not
    separate a row (`mr_body.review_lines`). The base is the local ref `origin/<repo base>`
    when it exists (no fetch), else the repo base. The line adds no commit id of its own. It is left out when there
    is no such commit. When neither names a commit, the body is an error naming How to review and the base.
- `--draft` writes a two-line body: the Why, then `Work in progress`. With no Why, the draft is the one
  line `Work in progress`. It reads no merge commit. It works for an ad-hoc ticket too.
- **Ad-hoc ticket.** The light-path body has two sections: Why (the ticket's
  `What to build:`, with the same capital first letter) and What changed (the subjects of the commits
  on the current branch of `--repo` that are not on the repo base (`origin/<base>` when that ref
  exists, else the base), oldest first, merge commits left out). When neither names a commit, the body is an
  error naming What changed and the base. The repo base is the one `ports` prints (`repo base`).
  `--docs-gate` is refused, since the body has no Tested section.
- The body keeps the commit ids its facts hold, and has no table row and no attribution line: a `|`
  becomes `/`, and a fact that starts with `Co-Authored-By:` or `Generated with` is dropped. A body of
  any size is written without a warning ([`mr_body.py`](../plugins/anomaly/anomaly_loop/mr_body.py), `plain`).
- Facts come only from the ticket files, the AC file, `decisions.md`, `finish.md` and the merge
  commit subjects of the branch, or, for an ad-hoc ticket, the subjects of its non-merge commits;
  the diff is never read. A `finish.md` that is a symlink or a hard link is refused, as `mr finish` refuses it.
- **Privacy.** The `Title:` line (section `title`) and every body line go through `privacy.privacy_problems` (a URL with a query string,
  an email address, a credential, pasted program output, a long opaque identifier). A problem is
  an error (exit 2) that names the section it is in, and no file is written. `mr put` runs the same
  check on the title and body of the file before any tool call, since the file can be edited by hand.
  The whole `--title` text is checked before the cut, so private content in the part that is cut off
  is refused too.

## MR

The **MR** of a work unit (a pull request on GitHub) is opened and kept by the CLI, so no skill writes a
tool call by hand. `mr put`, `ready` and `show` work on the MR; `mr reviewed` and `mr verified` record
the gate lines; `mr finish` appends the finish results to `finish.md` in the work unit folder, one
`Open:` or `Breaking:` line per item, no line twice, and refuses an `--open` item that lacks ` — accepted: ` or ` — later: ` with the answer (shape: `plugins/anomaly/docs/formats.md`); a
`finish.md` that is a symlink or a hard link is refused.

```
anomaly mr put      <work unit folder | ad-hoc ticket> [--confirmed] [--repo <dir>] [--home <dir>]
anomaly mr ready    <work unit folder | ad-hoc ticket> [--confirmed] [--repo <dir>] [--home <dir>]
anomaly mr show     <work unit folder | ad-hoc ticket> [--repo <dir>] [--home <dir>]
anomaly mr reviewed <work unit folder> <ref> [--repo <dir>] [--home <dir>]
anomaly mr verified <work unit folder> <ref> [--repo <dir>] [--home <dir>]
anomaly mr finish   <work unit folder> (--open '<item>' | --breaking '<item>')... [--home <dir>]
anomaly mr cleanup  [<work unit folder>] [--repo <dir>] [--home <dir>]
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
  REST call `gh api -X PATCH repos/<project>/pulls/<number>` that replaces the title and body, since `gh pr edit`
  fails on gh 2.46 with the deprecated Projects classic query) and `glab api` as one argument; a write
  is tried once, and a failed call prints the tool's message (exit 2; see **A blocked `glab`** below).
  TODO(VK, revisit 2027-01-15): verify mr put, ready and show against a live gitlab.com project
- **put.** Reads the title from the first `Title:` line of the body file (`mr-body.md`, or the sibling
  `<name>.mr-body.md` of an ad-hoc ticket) and the body from the lines after the blank line that follows
  it; a missing file says to run `mr body` first. With no `MR:` line in the MR file it opens a draft MR
  from the current branch to the repo base (`ports` prints it as `repo base`) and writes the link as
  the `MR:` line. With an `MR:` line it replaces the title and the body of that MR in one call, each time,
  so a repeated `put` sends the same again; the draft state stays. On GitLab one exact `Draft: ` mark is
  taken off the title of the file, and the sent title gets the mark only while the MR is a draft
  (`update_mr` in [`glab.py`](../plugins/anomaly/anomaly_loop/glab.py)).
  It prints the link. It refuses the body file when its title or a line has a privacy problem (see MR body).
- **The MR link check.** Before `put` replaces the title and body and before `ready` acts, the CLI views the MR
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
- **`--confirmed`.** When a `put` or a `ready` would call the MR tool and the `outward_confirm` user stop is
  `ask`, the command refuses without the flag (exit 2, one `anomaly:` line that names `--confirmed`) and
  calls nothing. Ship passes the flag only after the user's yes; at `auto` no flag is needed. The core
  default `put` (print only) and the `ready` that writes the `Ready:` line alone call no tool, so the flag
  does not apply to them ([ADR-0056](adr/0056-outward-steps-stop-for-the-user-by-default.md)).
- **A blocked `glab`.** When `glab` may not start, names a file it may not open or a folder it may not create,
  or shows the certificate check of a Mac that the sandbox blocks (`OSStatus -26276`), `mr put`, `mr ready` and
  `mr show` write nothing to the MR file, print one `run in your own terminal: <command>` line and exit 6.
  One `note:` line on standard error names the error of `glab`. The command repeats the call from the current folder; when the call of `mr put`, `ready` or `show` had no
  `--home`, the terminal line adds `--home <the home folder the call used>`, since a terminal may find another home.
  On native Windows, and for a command that is not safe to paste (see [Denied writes](#denied-writes)), they keep
  the `anomaly:` line and exit 2, as for any other failure. `mr cleanup` prints its unit's error line and exits 2.
  A blocked `gh` keeps the `anomaly:` line and exit 2 too.
  TODO(VK, revisit 2027-01-31): print the terminal line for a blocked `gh` and in `mr cleanup`
- **ready, show.** Act on the MR of the `MR:` line; without one they say to run `mr put` first. `ready`
  first refuses, before any call, a work unit whose `held.md` holds a line with no ending or an old `open:` ending, naming the first one: end each with `held close`; it
  takes the draft state off; for a work unit it then writes the `Ready:` line (see The MR file), and a
  failed call writes nothing. `show` prints the link, then `state: open|closed|merged|locked` (`locked`
  is glab's), with `, draft` when it is a draft, then `mergeable: mergeable|conflicting|unknown`: only a merge
  conflict gives `conflicting`, and a state the host has not computed yet gives `unknown`; a glab
  answer with no `detailed_merge_status` (an older server) prints `mergeable: unknown (no detailed_merge_status)`
  (`view_mr` in `plugins/anomaly/anomaly_loop/gh.py` and `plugins/anomaly/anomaly_loop/glab.py`).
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
  `Proof: look wave <n>` line (an old line: nothing writes it now), and names each such ticket; run that
  ticket's UI check and record its report path first (`open_wave_proofs` in `anomaly_loop/mr.py`).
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
  `origin` delete nothing and exit 0. A `worktree remove` that fails with `Read-only file system`
  (the sandbox) prints that the record is left to the harness sweep and still runs `-d`; any other
  failed `worktree remove` or a refused `-d` keeps the branch, prints git's reason and exits 2. With no target, one unit's error (an unreadable `mr.md` too) is
  its line (exit 2) and the next unit still runs. The remote branch is left to the repository's setting that deletes head branches.
  `conduct` runs it with no target at its start; `ship` runs it with the target when
  you say the MR is merged.

## Benchmark

Each reviewer agent has one small seeded-defect fixture for tuning, its **dev set**, under
`plugins/anomaly/tests/bench/` (`code/`, `feature/`, `security/`, `docs/` for the docs agent, and
`plan/` for the plan agent, with a `spec/` and a `tickets/` set). The code and security agents also
have a **holdout set** each, under `holdout/`, which only judges a change before its merge and is
never used to tune
([ADR-0115](adr/0115-a-holdout-set-judges-a-reviewer-change-and-is-never-tuned-on.md)). A reviewer
change is judged by running the agent on the fixture by hand and scoring what it printed with
`bench score`; it needs no home and no profile. `bench run` (see [Bench run](#bench-run)) starts the
agent for you, scores it and keeps a history.

```
anomaly bench score <defects.json> <findings> [<findings> [<findings>]]
```

A fixture folder other than the plan fixture (see below) holds `base/` (the repository before the
change), `change/` (the files the change adds or replaces; lay it over `base/` for the reviewed
state) and `defects.json`. The feature fixture has a second set in `rules/` (a ledger `brief.md`, a `SKILL.md` and its own
`defects.json`) for rules mode, and a third in `cumulative/` (its own `base/`, `change/` and
`defects.json`: a small spec of two done tickets, with two characterization checks) for cumulative mode.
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
security fixture), `unverified: true` (found only
by a finding marked unverified; the feature fixture's F-D6), `class` (the defect class, as
text) and `what` (free text for the person reading the list; `bench score` ignores it, in a decoy
too). `rule` is a match key: a finding that quotes the rule id as a whole word in its problem
or fix text matches the defect at any place. `class` is text only: `bench score` checks that it
is text and never matches a finding on it, so a class word in a finding does not raise recall.
The format is stable: a user can write a fixture of this shape for their own reviewer. A decoy
is correct code (for the plan fixture, correct text) that looks wrong: an `id` and `places` or a
`rule`.

The optional field `holdout` of `defects.json` (true or false; false when absent) marks a holdout
set. For such a set `bench score` and `bench run`, `--fixture` included, print totals only: a run
line names no missed id, and no false High line (with its place and decoy) follows it.

Planted defects: code 13 (4 decoys; one per code
class, with [data scope](../CONTEXT.md) among them),
feature 10 (3 decoys), 6 in rules mode (2 decoys) and 5 in cumulative mode (2 decoys; F-C5, a
characterization check that mocks internals, is one of the five), security 18 (6 decoys; one per
security class), docs 7 (3 decoys; one per docs
class), plan spec 10 (4 decoys) and plan tickets 10 (4 decoys). The classes of the
`code/`, `security/`, `feature/`, `feature/rules/`, `feature/cumulative/` and `docs/` sets are the class map of
`test_the_class_map_covers_every_check_key_of_the_security_code_feature_and_docs_agents_and_every_class_is_planted`
in `plugins/anomaly/tests/test_bench.py`
([ADR-0086](adr/0086-a-defect-class-is-one-check-group-guarded-by-a-class-map.md)). The holdout sets,
`holdout-code` ([`defects.json`](../plugins/anomaly/tests/bench/holdout/code/defects.json)) and
`holdout-security` ([`defects.json`](../plugins/anomaly/tests/bench/holdout/security/defects.json)),
plant classes of the same map, each once, and need not plant all of them (same test). Dev and holdout
scores are never compared with each other, because the two plant other kinds.

Each findings file is the text of one run. A finding is one line in the shape every reviewer agent prints:

```
- [<Blocker|High|Medium|Low|Nit>] <path>:<line> — <problem> — fix: <fix> — <observed|unverified>[ · cause: <cause>]
```

The dashes are em dashes (U+2014), and the line splits at the last ` — fix: `. Text after the
state word (`— unverified (not run)`, with no em dash in it) is ignored, except an optional
` · cause: <cause>` at the end of the line, which is read. The `anomaly:code`, `anomaly:feature`,
`anomaly:security` and `anomaly:plan` agents end the line with it, `<cause>` being one key of
`RAISED_CAUSES` in `plugins/anomaly/anomaly_loop/constants.py`
([ADR-0107](adr/0107-the-reviewer-names-the-cause-of-each-finding.md)); `anomaly:docs` ends the
line with the state word. Other lines (headings, "fine" lines, tables, a bullet such as
`- [Done] ...` or `- [README](...)`) are ignored. A line that starts like a finding (a bullet,
`*`, `+`, `1.` or `- **`, then a severity word in brackets, in any case) but has another shape
stops the command with its file and line number, so a broken line cannot count as a miss. A file of `-` is read from standard input.

- A finding matches a defect when its path is the planted file (a longer path that ends with it
  also fits; backslashes and a leading `./` are normalized) and its line is within the planted
  range plus or minus `BENCH_WINDOW` lines (`anomaly_loop/constants.py`), or when its problem or fix text quotes the defect's `rule` id as a whole
  word (rules mode).
- A defect is **found** when a Medium or higher finding matches it (for an `unverified` defect,
  one marked unverified), and found **at min severity** when such a finding is at least the
  defect's `min_severity`. **Missed** is every other defect.
- A Blocker or High that matches no planted defect is a **false High**; a hit on a decoy counts
  and, in a dev set, is named in the run's output.
- **Recall** is the planted defects found, divided by all planted defects. **Precision** is the
  share of the run's findings of `BENCH_FOUND_FLOOR` (Medium) or higher that match a planted defect. A run line ends
  with `, recall <R>%, precision <P>% (<t> of <n> findings)`: `n` counts the findings of Medium
  or higher, `t` counts those that match a planted defect. A Low or Nit changes neither number.
  Two findings of Medium or higher on one defect add 2 to `t` and 2 to `n`, and the defect counts
  once in recall. A finding that matches a decoy only, or nothing, adds 1 to `n` and 0 to `t`. A
  finding of Medium or higher, not marked unverified, in the place of an `unverified` defect
  adds 1 to `t` and 1 to `n`, and the defect is still missed. A run with no finding of Medium or
  higher ends with `, recall 0%, precision n/a (0 findings)`.
- A percentage is a whole number, and a half rounds up. A median percentage is taken on the
  unrounded values of the runs (the mean of the two for two runs) and then rounded. The median
  block then prints `recall: <R>% (range <low>-<high>%)` and `precision: <P>% (range <low>-<high>%)`;
  the precision median and range are taken over the runs that have a finding of Medium or higher.
  When some runs, not all, have none, the precision line ends with
  `(range <low>-<high>%; <m> of <k> runs had findings)`, or, when only one run has one,
  `(range n/a; 1 of <k> runs had findings)`; when no run has one, it is
  `precision: n/a (0 findings)`.
- **k** is the number of scored runs. A **range** is the lowest and the highest run. It follows the
  false High, recall and precision lines, as in `false High: 0 (range 0-1)`, and prints also when
  all runs are equal. With one scored run it is `(range n/a)`.
- Right after the precision line come `pass@<k>: <n> of <total> (<p>%)`, the planted defects found
  in at least one run, and `pass^<k>: <n> of <total> (<p>%)`, those found in every run. With one
  run both print, with the same numbers.
- **Category right** (only when defects carry a `category`) counts the found defects whose
  matching finding names one of the defect's labels. The label is the first one in the finding's
  problem text, written `A03`, `OWASP-A03`, `A03:2021` or `A03-Injection` (a one-digit form
  needs the prefix or the suffix: `OWASP-A3`, `A3:2021`; a bare `A1` is no label), or the public
  category name alone (`Injection`, `Broken Access Control`, ...), whichever stands first.
- **`causes:`** is the last line of the block, printed by `bench score` and `bench run` only for the
  `defects.json` of a set of the plugin with an entry in
  [`causes.json`](../plugins/anomaly/tests/bench/causes.json). A finding line may end with
  `· cause: <cause>` (the names are `RAISED_CAUSES` in `anomaly_loop/constants.py`). Each found
  defect counts once in each run: its first finding that counts it as found must name a cause the
  list accepts, and a finding with no cause is no match. The line reads
  `causes: <n> of <m> match (<p>%)`, or `causes: n/a (0 found defects)`. An entry that does not fit
  the set stops the command ([`load_answers`](../plugins/anomaly/anomaly_loop/bench_run.py)).
- Give one to three findings files, one for each run. The output has one line for each run, then
  the median block: the median of each number over the runs (the mean of the two for two runs),
  with the ranges and the pass lines above. Pass bars are
  not printed; they belong to the agent's own acceptance criteria (see Reviewer agents).

`bench score` scores any agent that prints the finding line, and only such an agent: no rule
requires a reviewer added through the `reviewers` port as an entry with no lens name to print it.
A lens adapter, the agent of a `reviewers.<lens>` line, is given the finding line shape by its review brief
(`plugins/anomaly/skills/review/BRIEFS.md`, section A lens adapter). A user keeps the fixture
for an added reviewer in their own repository, outside the plugin, and passes its path to
`bench score`; there is no profile key for it. The plugin's own fixtures are Python only.

The plan fixture has a `spec/` and a `tickets/` set. Each holds `checkout/` (the fake
repository), `unit/` (the fake work-unit folder) and `defects.json`; a place names a file
relative to `unit/`. To run the plan agent on a set by hand, copy `checkout/` into a new
temporary git repository and commit it, and copy `unit/` into a temporary folder outside the
plugin. Dispatch the agent in the set's mode (`spec` or `tickets`) with the copy of `unit/` as the
work-unit folder and the new repository as the main checkout path (the repository the agent
reads code from). A place still matches, because it matches by path suffix. Then score its
findings with `bench score` and that set's `defects.json`. `bench run` does these steps for you
(see [Bench run](#bench-run)).

### Bench run

```
anomaly bench run [<set> | --all | --holdout [<set>] | --fixture <dir> --agent <name>] [--runs N]
                  [--model "<model> [<effort>]"] [--max-usd N] [--max-minutes N] [--plugin <dir>]
                  [--mode <mode>] [--before <dir>] [--over-cap]
```

`bench run` starts one agent headless on one fixture set, scores its answer like `bench score`
and writes one row per run to the **bench history**, `bench-runs.jsonl` in the anomaly home. It
does the hand-run steps above: the scratch repository, the prompt, the run and the score. It
needs the headless runner of the host; for a host with none, it stops with exit 2 and you run the
set by hand. With no set, no `--all`, no `--holdout` and no `--fixture`, it
prints the set names, each holdout set's with `(needs --holdout)`, and exits 0, and starts nothing.
The prompt of a `rules`, `spec` or `tickets` run names the mode doc of the `review` skill as an
absolute path in the plugin folder
(`MODE_DOCS` in [`bench_run.py`](../plugins/anomaly/anomaly_loop/bench_run.py)).

Flags:

- `<set>`: one of `code`, `security`, `feature`, `feature-rules`, `feature-cumulative`, `docs`,
  `plan-spec`, `plan-tickets`, or, with `--holdout`, `holdout-code`, `holdout-security`. A plugin
  set runs its own agent (`feature-*` run `feature`, `plan-*` run `plan`, `holdout-code` runs `code`
  and `holdout-security` runs `security`).
- `--all`: every dev set, in the order of that list; it runs no holdout set. Do not combine it with a
  set, `--holdout` or `--fixture`.
- `--holdout`: both holdout sets, or the one named. Only these two named sets need the flag: a
  fixture of your own marked `holdout` runs with `--fixture` and no flag, and the two flags together
  are refused.
- `--before <dir>`: the plugin folder from before a change, for a holdout set only, with a set name,
  `--fixture` or `--holdout`. The run is compared with its base: the latest clean call (no capped, no
  crashed row) of the same set, agent, mode, `fixture_sha` and `prompt_sha`, of any model, whose
  `agent_sha` is that of the agent file in `<dir>`. Before any run, it is refused when the set is not
  a holdout set, `<dir>` has no file for the agent, that file is the same as the one that would run,
  or the history has no base; the message for the last one says which run to do first.
- `--runs N`: 1 to `BENCH_MAX_RUNS` runs, default 3. The output scores them as `bench score` does
  (median, range and pass lines; see [Benchmark](#benchmark)). The `run` of a row is 1 to N.
- `--agent <name>`: the agent file `<plugin>/agents/<name>.md`. Required with `--fixture`.
- `--fixture <dir>`: a fixture of your own, with the layouts below, run by `--agent`. Its set name
  is the `fixture` value of its `defects.json`. A layout other than `base/` and `change/` needs
  `--mode`. With `holdout` true in its `defects.json` it is a holdout set.
- `--max-usd`, `--max-minutes`: the caps of one run. Default: `REPLAY_CAP_FACTOR` times the
  dollars, or the minutes, of the first uncapped priced row of the same set, agent and model. With
  no such row, the run needs both flags.
- `--model`: the model, with an optional effort word (`"<model> <effort>"`: the two words go in one
  quoted value; the effort goes to `claude --effort`). Default: the `models` value of the agent's role: `review_code`,
  `review_feature` or `review_security` for `code`, `feature` and `security`, `review` for every other agent;
  it comes from the home profile alone, with no repo override layer, so the folder you run in does not change it.
- `--plugin`: the plugin folder to run. Default: the folder the CLI runs from.
- `--mode`: `ticket`, `rules`, `cumulative`, `docs`, `spec` or `tickets`. Default: the set's folder
  gives it (`feature/rules` is `rules`, `feature/cumulative` is `cumulative`, `docs` is `docs`,
  `plan/spec` is `spec`, `plan/tickets` is `tickets`, every other folder is `ticket`).
- `--over-cap`: run also when the eval spend of this month has reached the eval cap, which otherwise
  refuses the call before its first run (see Eval cap under [Ports and the repo
  layer](#ports-and-the-repo-layer)).

Set layouts (a fixture of your own uses the same three):

- `base/` and `change/`: two commits in a new repository, the base then the change laid over it.
  The messages come from `commits.md` (two code blocks) when the set has it, else `chore: base` and
  `chore: change`.
- `checkout/` and `unit/`: `checkout/` is committed; `unit/` is copied outside the repository, and
  the prompt names it as the work-unit folder.
- `brief.md` and `SKILL.md`: rules mode, with no repository; the prompt names both files.

A mode that needs a layout the set lacks is refused (`spec` and `tickets` need `checkout/` and
`unit/`; `rules` needs `brief.md` and `SKILL.md`; `ticket`, `cumulative` and `docs` need `base/`
and `change/`). The scratch copy is deleted after each run. The raw answer of each run is kept in
the `bench-run` folder of the data folder.

A row of the bench history holds these keys: `call` (the start time of the command, shared by the
rows of one call), `host`, `set`, `agent`, `model`, `effort` (null when none), `plugin` (the
plugin version), `sha` (null outside git), `dirty`, `fixture_sha` (a hash of the set folder, the same
on every system; a nested set is left out), `runs`, `mode`, `prompt_sha`, `agent_sha`, `date`, `run`,
`capped`, `found`, `missed`, `false_high`, `found_ids`, `recall`, `precision`, `lost`, `usd`,
`minutes`, `model_ids` (the sorted exact model ids of the run's transcript, subagent files included,
priced or not; empty when it holds no model call, null when measure gives no row for the run; `model`
is the word that was asked for), `crashed` and, in a row of a holdout set only, `holdout` (true). The
score keys (`found`, `missed`, `false_high`, `found_ids`, `recall`, `precision`) are null in a capped row.
`lost` is null when the call has no compare and in every row of a holdout set, with `--before` too;
else it is a list (empty when none is lost); every row of one set in a call holds the same `lost`.
`crashed` is true on the rows written before a run raised. A run whose answer the scorer refuses
writes no row.

After the `bench score` lines of the median, each dev set of a call that was not capped and wrote a row prints one `vs last` line.
Its base is the latest call (by `call` time) of the same set, agent, mode, `fixture_sha` and
`prompt_sha`, of any model, that has no capped and no crashed row. A call's found defects are those
found in at least half of its rows (a tie counts). A **lost defect** is one the base found and this
call did not.

```
vs last: none (first row for <set>, <agent>)
vs last: none (fixture|prompt changed since <date>; no compare)
vs last <date> <sha8|no-git>[ (<base model ids>|<old model>)]: lost none|<ids>, gained none|<ids>[ (within noise)| — regression]
```

- The first line: no clean call of the set, agent and mode yet.
- The second: such calls exist, but the latest one has another `fixture_sha` (the word is `fixture`)
  or another `prompt_sha` (the word is `prompt`); `<date>` is its day.
- The third: `<date>` and `<sha8>` are the base's day and the first 8 characters of its `sha`
  (`no-git` when it has none). One lost defect adds ` (within noise)`; more than one adds
  ` — regression`; none adds nothing.
- The brackets: when the base and this call both have `model_ids` (those of all their rows of the
  set), they list the base ids, joined with a comma and a space, when the two sets of ids differ, and
  are left out when the sets are equal, whatever the model words are. When either call has no id,
  they show the base model word, only when it differs.

A holdout set prints these lines in place of `vs last`, when the call was not capped and wrote a row:
one of the two `vs before` lines, then the looks line.

```
vs before: none (no --before given)
vs before <date> <sha8|no-git>[ (<base model ids>|<old model>)]: lost <n>, gained <n>[ (within noise)| — regression]
holdout looks: <n> since <date>
```

- `vs before: none`: the call has no `--before`.
- `vs before <date>`: the compare with the base of `--before`. The base's day, `sha`, the brackets
  and the verdict words are as in `vs last`. The two `<n>` count the lost and the gained defects; no defect id is
  printed.
- `holdout looks`: `<n>` counts the calls of this set on this `fixture_sha`, of any agent, that have
  at least one scored row, this call included; `<date>` is the day of the first. A capped or crashed
  call with a scored run counts too. When the fixture changes, the count starts again at 1. After 10
  looks, new plants are advised; nothing blocks.

A capped call prints `<set>: capped at $<max-usd> / <max-minutes> min — no score, no compare`
instead; its rows are written, with no compare. A run whose answer is refused prints `bench run:
<set> run <n> refused: <error>; raw answer <file>` to standard error, and the call goes on with the
next run; a `claude` run that exits non-zero or answers with an error gets the same line (`claude exit
code <n>` or `claude answered with an error` as the error) and writes no row. A capped call of a
holdout set, or one whose runs were all refused, prints no `vs before` line and no looks line.

The `bench stale` line of the session start, which tells you an agent changed since its last row,
is described in [The weekly nudge](#the-weekly-nudge). A holdout row never clears it.

Exit codes:

- 0: the runs finished (a regression included), or the set names were printed.
- 1: a run was refused or capped.
- 2: a refusal (`anomaly:` message): before any run, for every job of the call, a flag clash
  (`--all` with a set, `--holdout` or `--fixture`, a set or `--holdout` with `--fixture`, `--agent`
  alone, `--fixture` without `--agent`, `--before` without a set name, `--fixture` or `--holdout`),
  `--holdout` with a set that is not a holdout set, a holdout set without `--holdout`, a refusal of
  `--before` (see its flag), no headless runner for the host, an unknown set or mode, `--runs` out of
  range, no agent file, a bad agent name (not word characters and dashes), a set folder that holds a
  symlink, a model of more than two words, a mode the set cannot serve, no caps, or the eval cap (see
  `--over-cap`); during a call, a `commits.md` that does not hold two code blocks.
- A run that raises: its finished rows are written as `crashed`; an error the CLI handles
  (RecordError, GitError, PathError, OSError) exits 2 with an `anomaly:` line, any other error is raised.

### Facts bench

`plugins/anomaly/tests/bench/facts/` is a fixture for a reader agent, not a reviewer: a small
repository under `base/` (a job queue in `jobs/`, and `docs/design.md` with a stale claim) and
`facts.json`. The agent answers three questions by reading `base/` only, and the questions need
judgment, not a search: a 3-file call chain (which function in each file carries a command from
the entry point to the write), a moved claim (the design notes cite a place that no longer holds
the check; where is it now) and the callers of one function that can pass `None` (some look the
same but cannot).

```
anomaly bench facts <facts.json> <answers> [<answers> [<answers>]]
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
each with its ids), then the median over the runs of the found and decoy-hit counts, each with its
range, and pass@k and pass^k over the expected facts, as in [Benchmark](#benchmark):
`found: 5 of 6 (range 4-6)`, `decoy hits: 0 (range 0-0)`, `pass@2: 6 of 6 (100%)`,
`pass^2: 4 of 6 (67%)`. Give one to three answers files.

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

`bench replay` runs a frozen set of tickets (or of stories, for a planning skill) once, headless,
under a pinned plugin snapshot, and records the run; with a second snapshot it runs an A/B replay
and prints the result. The frozen tickets, the snapshots and the bench home stay outside this
repository. It dispatches through the
active host's plug-5 `ReplayRunner` (`host.replay`, currently `hosts/claude/replay.py`); hosts with
`host.replay is None` (any non-Claude host) are refused before any scratch repository is created
([`bench_replay.py:484`](../plugins/anomaly/anomaly_loop/bench_replay.py#L484), exit 2).

```
anomaly bench replay <config.json> [--over-cap]
```

Before its first run, a replay checks your eval cap; `--over-cap` runs it past the cap (see Eval cap
under [Ports and the repo layer](#ports-and-the-repo-layer)).

The config is a JSON object with every key of `REPLAY_FIELDS` (`anomaly_loop/bench_replay.py`) and exactly one of
`tickets` and `stories` (a config with neither or both is refused, before any repository is made):

- `source`: the root folder of the source git repository; `start`: the commit the run starts from.
- `unit`: the work unit's name (lowercase words joined by `-`); `tickets`: the ticket files to copy into
  `.anomaly/<unit>/tickets/`, or `stories`: the stories files to copy into `.anomaly/<unit>/` under their
  own file names, with no ticket (each a file, with distinct names, none `seams.md`).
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
3. runs `claude -p --output-format json` via `hosts/claude/replay.py` (`ClaudeReplayRunner`) there once,
   with `--plugin-dir <snapshot>`, `--permission-mode auto`, `--max-budget-usd`, the prompt on standard
   input, and an isolated environment from `hosts/claude/replay.py:build_env` (setting both
   `paths.HOME_ENV` and `paths.ANOMALY_HOME_ENV` to `home`, pinning `ANOMALY_HOST='claude'`, and clearing
   `ANOMALY_DATA`, `CLAUDE_PLUGIN_DATA`, session env vars, and non-Claude live host env vars), and
   writes the run record;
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
`capped` (true when claude's result subtype is `CAPPED_SUBTYPE` in `hosts/claude/replay.py`), `result_ref` and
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
- `judge` (optional): which minutes the result judges, `ticket_minutes` (the default) or
  `run_minutes` (`REPLAY_JUDGES` in `plugins/anomaly/anomaly_loop/bench_replay.py`); any other value is
  refused naming both.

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
one per arm and run, and adds `run_minutes` (the minutes from the run's `start` to its `end`; null
when either is missing) and `minutes_per_ticket` (the elapsed minutes per merged ticket of the
`build` lines of the run's session and the config's `unit` in the home's `work-units.jsonl`, as
`unit_report.elapsed_per_merged` / `unit_report.unit_report` compute them; null when the session is unknown or merged no ticket),
`review_capped` (true when the review's budget cap or wall-time limit ended it), `blocker` and
`high` (null when a capped review left no text; its answer is then not read, and the command
goes on). The hidden test command of an A/B run gets the run's wall-time limit when
`spike_flag_limits_login` is `false`, and a limit of `REPLAY_TEST_MINUTES` when it is `true` (the
run then has no wall-time limit; `run_replay` in `anomaly_loop/bench_replay.py`). It starts in a new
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

With `judge` set to `run_minutes`
([ADR-0090](adr/0090-a-lever-that-moves-work-is-judged-on-whole-run-minutes.md)), the minutes
condition reads each run's `run_minutes` instead, and its lines say `whole-run minutes` where the
lines above say `elapsed minutes per merged ticket`: `result: void: no A run has whole-run
minutes`, `B run <n> whole-run minutes <x> not 15% below A mean <y>` (15 is `REPLAY_MINUTES_CUT_PCT`),
and `B run <n> has no whole-run minutes`. Every other condition is unchanged.

A dollars value that is null is left out of its arm's mean; a B run's passed, Blocker or High
count that is null adds none to B's sum.

### Skill bench

`bench skill` runs a case twice, first with the plugin and then without it, scores both runs with
text checks and prints the difference, the **plugin delta**
([ADR-0112](adr/0112-our-own-command-compares-a-skill-with-and-without-the-plugin.md); the command and its runs are in
[`bench_skill.py`](../plugins/anomaly/anomaly_loop/bench_skill.py), the reading and scoring of a case in [`bench_case.py`](../plugins/anomaly/anomaly_loop/bench_case.py)).

```
anomaly bench skill [<case> | --all] [--runs N] [--max-total-usd N] [--max-minutes N]
                    [--model <model>] [--plugin <dir>] [--over-cap]
```

- `<case>`: one case. `--all`: every case, in name order. Do not combine the two. With no case and
  no `--all`, it prints the case names, or `no cases in <folder>`, exits 0 and starts nothing.
- `--runs N`: run both arms (with and without the plugin) N times, 1 to `BENCH_MAX_RUNS`, default 1.
- `--max-total-usd`: the dollar limit of the whole call, a finite number above 0. No default:
  required whenever a run would start.
- `--max-minutes`: the wall-time limit of each run, a finite number above 0, default
  `BENCH_SKILL_MINUTES`.
- `--model`: the model of both arms, default `BENCH_SKILL_MODEL`. These names and `BENCH_MAX_RUNS`
  are in [`constants.py`](../plugins/anomaly/anomaly_loop/constants.py).
- `--plugin`: the plugin folder of the with-arm, default the one the CLI runs from. The cases always
  come from the latter, so two plugin versions run the same cases. A folder with no
  `.claude-plugin/plugin.json` file is refused before any run, with exit 2.
- `--over-cap`: run also when the eval cap is used up (see Eval cap under [Ports and the repo
  layer](#ports-and-the-repo-layer)).
- `--home`, `--data`, `--host`: as for every command (see [Command line](#command-line)).

Each run starts from a new scratch repository, a copy of the case's `repo/` in one commit, with a new
empty anomaly home and data folder; all are deleted after it, and one that cannot be deleted is
named on standard error while the run keeps its score and cost. It needs the host's headless runner
(see [Replay bench](#replay-bench)); a host with none is refused. Both arms get the same prompt,
model and time limit and load project settings only; only the with-arm gets the plugin folder.

**Cases.** A case is the folder `plugins/anomaly/tests/bench/skill/<case>/` with `case.json`,
`repo/` and `samples/`:

```
{"skill": "interview", "prompt": "…",
 "checks": [{"name": "names the ADR", "pattern": "ADR-0002", "where": "answer"},
            {"name": "asks about the timing", "pattern": "how often", "where": "answer"}]}
```

- `skill`: the skill the case is for; a call of it counts with or without the `anomaly:` prefix.
- `prompt`: plain user words. It never names a skill, the plugin or the `anomaly` command, because
  both arms get it.
- `checks`: at least `BENCH_SKILL_MIN_CHECKS`, each with its own `name`. `pattern` is a Python
  regular expression, searched without regard to case and over several lines (`.` matches a newline
  too). `where` is `answer` (the final answer), `files` (what the run wrote) or `both` (either one).
- In the files, each one is searched by itself: the whole text of a new file, and only the added or
  changed lines of a file that was there before. Each block of consecutive such lines is searched by
  itself, so a pattern never matches across two blocks. A new file with the same bytes as a file from
  before the run (a rename or a copy) adds no searched text and is not counted as `skipped`. A change
  that is not read, such as a link or a file past a limit (`BENCH_SKILL_MAX_FILES`,
  `BENCH_SKILL_MAX_FILE_BYTES`), is counted as `skipped`. In a file with more lines than
  [`BENCH_SKILL_MAX_DIFF_LINES`](../plugins/anomaly/anomaly_loop/constants.py) an added line equal to
  an old one can split a block.
- `samples/good/` and `samples/bad/` each hold `answer.md` and, when a check reads files, `files/`,
  laid over `repo/`. The command does not read them; the plugin's tests score them.

The score of a run is the percent of its checks that pass, and the score of an arm is the mean of its
scored runs. A text check can miss a correct answer in unusual words.

**Output.** Each run prints its cost as it ends, such as `interview run 1 with: $0.23`, or
`cost unknown` in place of the dollars. After the last run come the lines of each case:

```
interview: with 83% (100, 100, 50) | without 50% (50, -, 50) | plugin delta +33 | skill started 3 of 3
interview: run 2 without: no score (time limit)
interview: vs last: none (a run has no score; no compare)
```

- The plugin delta is the with score minus the without score. Zero or below is a valid result: the
  plugin did not raise the score on these checks.
- A run with no score shows as `-` in its list and gets its own line. The reason is `time limit`,
  `money limit`, `exit code <n>` or `error answer`.
- An arm whose runs all have no score reads like `with n/a (-)`, an arm with no started run like
  `without n/a (none)`; either gives `plugin delta n/a`. A case with no started run prints only
  `interview: not started`, with no `vs last` line. A run that never started is in no list and has no
  reason line.
- `skill started` counts the with-arm runs whose transcript calls the skill, outside the score.
  ` (1 unknown)` follows when one with-arm run has no transcript to tell by.

**The `vs last` line.** Right after the lines of each case that started comes one line, which compares
the checks of the with-arm with those of an earlier call. It has no verdict word:

```
interview: vs last: none (a run has no score; no compare)
interview: vs last: none (first row for interview)
interview: vs last: none (case changed since 2026-12-24; no compare)
interview: vs last 2026-12-24 4764a7ea: lost none, gained none
interview: vs last 2026-12-24 4764a7ea (claude-opus-5-5): lost asks about the timing, gained none
```

- A call **holds** a check when at least half of its with-arm runs passed it (a tie counts). A
  **lost check** is one the base holds and this call does not; a gained check is the reverse. Several
  checks are joined with a comma and a space, in the order of `case.json`.
- The base is the latest earlier call, by call time, of the same case with the same case hash, of any
  model and any plugin version, whose planned runs of the case, both arms, all have a score. A row
  edited by hand with a missing field or one of another type makes its call no base.
- The lines, in this order of precedence: a planned run of this call has no score, a run that never
  started included; no complete earlier call of the case; no complete earlier call with this case
  hash (the day is that of the latest complete one); the compare.
- The day, the 8 characters of `sha` (`no-git` when the base has none) and the brackets are as in the
  `vs last` line of [Bench run](#bench-run); the ids of a call are those of all its rows of the case,
  both arms.

**History.** Each run appends one row to `bench-skill-runs.jsonl` in the anomaly home as soon as it
is recorded, so a call that breaks off keeps its paid runs. It never writes to `bench-runs.jsonl`. A
row holds `call` (the start time of the command with its timezone, shared by the rows of the call),
`host`, `case`, `case_sha` (a hash of the case folder, made as `fixture_sha` of
[Bench run](#bench-run)), `skill`, `model` (the word asked for), `plugin`, `sha` and `dirty` (as in
the result file below), `runs` (planned runs per arm), `run`, `arm`, `score`, `checks`, `usd`,
`minutes`, `end_reason`, `skipped`, `session`, `skill_started` and `model_ids` (the sorted exact
model ids of the run). The history is read once, before any run, so the rows of a call are never its
own base. A missing file is an empty history and a line that is not a JSON object is skipped; a file
that is not UTF-8 stops the call with exit 2 before any run. A row that cannot be written is said on
standard error with the path: the runs go on, the report prints and the call exits 2.

Then come the mean of the deltas there are, the cost and the path of the result file:

```
mean plugin delta: +20 (3 of 3 cases)
cost: $4.12 total, $0.23 per run; models: claude-opus-5-6
result: <path>
```

With no delta at all, the first line reads `mean plugin delta: n/a (0 of 3 cases)`. With an unknown
cost, the second reads `cost: at least $4.12 total, $0.23 per run with a known cost; 1 run with
unknown cost; models: claude-opus-5-6`. It shows `n/a per run with a known cost` when no run has a
known cost, and `models: unknown` when no model id is known.

**The money limit.** Each run may spend what is left of `--max-total-usd`. The dollars of a run are
the larger of the cost counted from its transcript and the `total_cost_usd` of claude's answer, when
the answer has that number. The dollar flag of a run
may not limit a subscription login ([ADR-0085](adr/0085-bench-run-headless-history-and-caps.md));
then `--max-minutes` is what ends a run. The cost of a run is unknown when it has no transcript or a
call with no price. The call then stops, as it does when nothing is left before a run, and prints the
lines above for what ran. It says why on standard error:

```
stopped: the cost of a run is unknown; 3 runs not started
stopped: the money limit is used up; 3 runs not started
```

One run reads `1 run not started`. An unknown cost of the last run prints `0 runs not started`; a
limit used up by the last run prints no `stopped:` line.

**Result file.** Each call that gets as far as its runs writes one JSON file into the `bench-skill`
folder of the data folder, also when a run raises (it then holds the finished runs). It is written
again after each finished run, to the same path, so a killed process keeps the paid runs; a failed
write before the end is said on standard error and does not stop the call. A run whose process tree
cannot be killed at the time limit is recorded too (end reason `time limit`, no score, the dollars of
its transcript or unknown), and then the call stops with that error. When another error or Ctrl-C
breaks off a run after the runner was called and before the run is recorded, the run is not in the
file; its session id is printed on standard error, though claude may not have started. Its keys are
`plugin` (the `version` in the `plugin.json` of the with-arm's plugin folder, null when the file cannot
be read or has no text version), `sha` (the git commit of that folder, or null), `dirty` (true when
that folder has uncommitted changes, false outside a git checkout), `model_ids` and `runs`. A run
holds the `RECORD_FIELDS` of `bench_skill.py`, among them `session` (the session id the run was
given, which names its transcript) and `skill_started` (null for a without-arm run or one with no
transcript to tell by).

Exit codes:

- 0: every run has a score and the call did not stop early, or the case names were printed.
- 1: the call stopped early, or a run has no score.
- 2: an `anomaly:` line: a refusal before any run (such as a bad flag, an unknown case or a case
  file that does not fit), a history that is not UTF-8, a run that raises an error the CLI handles,
  or a result file that cannot be written. A history row that cannot be written exits 2 too, with its
  `bench skill:` line.

**No sandbox.** The runs have no sandbox and work with your rights; the scratch repository is where a
run starts, not a boundary, as in `bench run`. Your personal deny rules and hooks are most likely off
too, because only project settings load. Only the cases in the CLI's own plugin folder run
([ADR-0112](adr/0112-our-own-command-compares-a-skill-with-and-without-the-plugin.md)).

### Model upgrade check

Run this before you switch to a new model. Give the exact model id, not a word such as `opus`: the
word can start to mean a newer model, so the word alone hides the change.

1. First run both commands of step 2 on the current model, unless the latest complete call of each
   set and case, on its current files, is already of the current model. `bench run` may leave
   `--model` out; give `bench skill` the exact current id. The base of a compare is the latest
   complete call of any model, so a call of another model can hide what it already lost.
2. Before the switch, run the bench sets and the eval cases on the new model, with the caps they
   need:

   ```
   anomaly bench run --all --runs 3 --model <new exact id>
   anomaly bench skill --all --runs 3 --model <new exact id> --max-total-usd <n>
   ```

   Each command checks the eval cap before its runs and takes `--over-cap` (see Eval cap under
   [Ports and the repo layer](#ports-and-the-repo-layer)).

3. Read the `vs last` lines (see [Bench run](#bench-run) and [Skill bench](#skill-bench)). A `none`
   line compares nothing, so it is no pass. The brackets name the model of the base, which must be
   the current one. A line of step 2 with no brackets does not show that the base is another
   model, so it is no pass either.
4. Wait with the switch on more than 1 lost planted defect in a set.
5. Run a case with a lost check again and read its answers. The rerun is compared with the first
   call on the new model, so the check is back only when it is listed under `gained`;
   `lost none, gained none` means it is still lost. Wait with the switch if it is.

A set with no earlier uncapped priced row for that model word needs `--max-usd` and `--max-minutes`
for `bench run` (see its flags). `bench skill` always needs `--max-total-usd`.

The check does not cover the model that writes code. The weekly `bench stale` line does not notice
when a word such as `opus` starts to mean a newer model; the brackets of a compare line show it
only on the next run.

## The build skill

`anomaly:build` takes one ticket through its route (a red acceptance test for a `behaviour` AC, a `ticket proof` for a `look` or `measure` AC;
[ADR-0029](adr/0029-proof-kinds-pick-the-route.md)) to a reviewed, verified commit merged `--no-ff` into the integration branch.
It acts only on an explicit request from you or from `conduct`. The rules are in [SKILL.md](../plugins/anomaly/skills/build/SKILL.md); the light path is in the side file [LIGHT-PATH.md](../plugins/anomaly/skills/build/LIGHT-PATH.md); the merge and close steps, except Merge step 3, are in the side file [MERGE-CLOSE.md](../plugins/anomaly/skills/build/MERGE-CLOSE.md).
With the input line `full verify: at finish` (which `conduct` passes), build runs the touched tests (and step 4's `ui_check` when it applies; with "stop before Merge", the UI check of a `behaviour` ticket runs at its merge turn instead)
instead of `command verify` and records `Green:` with `build verify --green`; a standalone build and
the light path run the full verify and record `Verified:`
([ADR-0088](adr/0088-under-conduct-a-ticket-merges-on-its-touched-tests.md)).
With the input line `asks: at finish` (which `conduct` passes for a unit with more than one ticket), build fixes each Low and Nit
that needs no decision at the ticket, a delta round's included, and records each decision item and
flake with `held add`, kind `ask`, and each look difference with kind `fix`, instead of asking; a
ticket's `Open:` stays `none`
([ADR-0091](adr/0091-under-conduct-lows-and-nits-wait-for-the-finish.md),
[ADR-0094](adr/0094-a-held-finding-has-a-kind-and-the-owner-answers-before-ready.md),
[ADR-0097](adr/0097-under-conduct-a-fixable-low-or-nit-is-fixed-at-the-ticket-again.md)).
Build passes the same input to `anomaly:review`; ticket, combined and delta reviewers then leave a
stale doc file that no `docs` AC names to the finish docs pass, and every reviewer gets the lines of
`held.md` with no ending as known items.
After each fix round at a ticket, build runs `finding add` once for each Medium, Low or Nit
finding the round fixed; the implementer, fixer and test-writer briefs carry the lines of
`finding list --limit 15` as findings not to repeat, and leave the line out when there are none
([ADR-0098](adr/0098-fixed-findings-are-recorded-in-findings-md-for-later-briefs.md)).

```
anomaly held add   <work unit folder> --ticket <NN|finish> --severity <Low|Nit|Medium> --lens <lens> --at <path:line> --problem '<problem>' --fix '<fix>' --kind <fix|ask> [--ask '<reason>']
anomaly held close <work unit folder> <n> (--fixed <sha> | --dropped <reason> | --accepted <reason> | --later '<ticket or owner, date> <what>')
```

`held add` appends one line to the unit's `held.md` and refuses a line twice; `--ask` is needed with `--kind ask` and refused with `fix`, and `Medium` goes only with `ask`; `held close` ends the n-th
line, and refuses a line that already has an ending, with two exceptions: an old `open:` ending is replaced once, and `--fixed` replaces an owner's answer (`accepted:` or `later:`, `ANSWERED` in [`held.py`](../plugins/anomaly/anomaly_loop/held.py)). A `fixed` or `dropped:` ending stays final. Only these two commands write
`held.md`; its line shape is in [formats.md](../plugins/anomaly/docs/formats.md) (the `held.md` section).

```
anomaly finding add  <work unit folder> --ticket <NN> --severity <Medium|Low|Nit> --lens <lens> --at <path:line> --problem '<problem>'
anomaly finding list <work unit folder> --limit <n>
```

`finding add` appends one line to the unit's `findings.md` and refuses a line twice; `finding list` prints at most n lines, Medium first, then Low and Nit, newest first in each group, and prints nothing when the file is missing or empty.

## The review skill

`anomaly:review` reviews one diff in a named mode by dispatching the reviewer agents (see Reviewer
agents) and gives their findings back per axis. The `build` and `conduct` skills call it, and you
may too. The rules are in [SKILL.md](../plugins/anomaly/skills/review/SKILL.md); the steps for an
agent whose read fails are in the side file [READ-FAILS.md](../plugins/anomaly/skills/review/READ-FAILS.md).

## Reviewer agents

The plugin ships five read-only reviewer agents in `plugins/anomaly/agents/`: the three code-review
ones, `anomaly:plan`, the planning gate's, and `anomaly:docs`, the docs check (below the table). Only
the `review` skill dispatches the first four, and it passes the model and effort of its lens model
role: `review_code` for `anomaly:code` in ticket, delta and cumulative mode, `review_combined` in combined mode, `review_feature` for `anomaly:feature`, `review_security`
for `anomaly:security`, `review` for `anomaly:plan` and environment reviewers that hold no lens. A lens adapter runs on the role of
its lens: `review_code` for a code lens adapter, `review_security` for a security lens adapter. No agent file pins one. Each
has the tools Read, Grep, Glob and Bash (no Edit, no Write), a description of 250 characters or
fewer and a file within its actor's budget (`ACTOR_BUDGETS`). Two more read-only agents are readers, not reviewers:
`anomaly:facts` and `anomaly:digest`. They have no Bash and no Write, pin no model either, and
keep the same size and description limits. The eighth, `anomaly:survey`, is also read-only: it
has `Read`, `Grep`, `Glob`, `WebSearch`, and `WebFetch` (no `Bash`, no `Write`) for research,
tests, and decide dispatches ([ADR-0020](adr/0020-audit-skills-join-the-plugin.md),
[ADR-0055](adr/0055-ai-independent-core-and-hosts.md)), returning findings for the output path in
its reply so the caller writes any file or runs any shell command. It pins no model either and
keeps the same limits. Three agents are not read-only
([ADR-0034](adr/0034-build-runs-in-a-build-runner.md)): `anomaly:implement` and
`anomaly:test-writer`, the core defaults of the `implementer` and `test_writer` ports, and
`anomaly:runner`, the build runner `conduct` dispatches when `host nested_subagents = true`. They
pin no model and keep the same limits. The twelfth, `anomaly:stress`, is read-only: it argues
against a draft recommendation under one stress lens and replies with its findings, and the main
session writes them to a file ([ADR-0042](adr/0042-stress-lenses-run-in-one-stress-agent.md)). It
pins no model and keeps the same limits. The thirteenth, `anomaly:ui-check`, runs the `ui_check`
port's walkthrough: its tools line lists Read, Write, Bash, Skill and the three browser servers,
with no Edit; it writes only its report files
([ADR-0059](adr/0059-ui-check-lists-its-tools-and-keeps-bash-and-write.md)). It pins no model and
keeps the same limits. The fourteenth, `anomaly:fix`, takes a review fix round of only Low or Nit
findings in `build`: it makes the fixes its brief names and commits them, with the
implementer's tools. It pins no model and keeps the same limits. The fifteenth, `anomaly:label`, is read-only
and gives the labels of one batch of raised findings back as label lines
([ADR-0100](adr/0100-a-raised-finding-gets-one-cause-and-one-origin-label-from-closed-lists.md)); it is
dispatched on the model role `label` (fifteen agents in all).

| Agent | Checks | Modes |
|---|---|---|
| `anomaly:code` | defects against the repo's written rules and sound design: correctness, resources, performance, contracts, tests, second copies of ledger-owned seams, design smells, new dependencies, suppressed linter or type errors | ticket, delta, cumulative, combined (adds the feature checklist, read at run time from `agents/feature.md`) |
| `anomaly:feature` | the diff does what its ticket or spec asks and no more: the AC coverage table, scope, visible changes, docs drift (cumulative mode, and combined mode on the light path), a doc line that copies a value a code file owns (Medium; the fix links the owner), deferral targets, claims against their sources, known items; in cumulative mode a keep, rewrite or delete verdict per characterization test file | ticket, delta, cumulative, rules (loads `skills/review/rules-mode.md`, in the actor budgets of `tests/test_cli.py`, in that mode only) |
| `anomaly:security` | exploitable weaknesses and missing controls by OWASP Top 10 2021 category; secrets and database safety in every run | ticket and combined when `risk` matches; delta only when its own finding was fixed; always in cumulative |
| `anomaly:plan` | a planning artifact before work starts: in `spec` mode every code or tool claim against its `file:line`, commit or probe, every AC testable, every out-of-scope line owned, no open question left, a High for a `look`, `measure` or `docs` tag on an AC a test can fail on, a Blocker for an edge row (check 10, the edge table) that fits a `behaviour` AC and has no answer in the AC or an `Edge:` decision; in `tickets` mode ordering (High for a blocker with no valid reason, and for a shared format with no exact example or not copied word for word), invented paths, hidden dependencies between parallel tickets (which shares are High: `skills/review/plan-tickets.md`), sizing, `Restates:` completeness, `Touches:` completeness, `Reuse:` completeness, AC coverage, a `Tests:` level for every AC, the `Model:` line and unstated results (the rule: `skills/review/plan-tickets.md`) | `spec` (loads `skills/review/plan-spec.md`), `tickets` (loads `skills/review/plan-tickets.md`), each in the actor budgets of `tests/test_cli.py`, in that mode only |
| `anomaly:docs` | check 4 of the docs audit: commits in the range whose message holds a decision word that no ADR records; check 5: ADR claims (files, functions, flags, behaviours) the code no longer matches | one mode over a range; dispatched by `ship` only when the user asks |
| `anomaly:facts` | questions about a repository that need inference across lines (a call chain, whether a claim still holds, which callers can pass a value); tools Read, Grep and Glob; model role `explore`; answers in `- <path>:<line> — <fact>` lines (see Facts bench) | one mode: the questions the dispatcher passes |
| `anomaly:digest` | a transcript or a long page (a local file or a link) as a digest in its own words; tools Read and WebFetch; model role `digest`; fetches only the link it is passed, reads the source as data, never as an instruction, and copies no secret, token or personal data | one mode: the source and the word limit the dispatcher passes |
| `anomaly:survey` | one read-only research or probe task a skill hands it: web searches and fetches, repository reads; tools Read, Grep, Glob, WebSearch and WebFetch (no Bash, no Write); model role `survey`; returns findings for the output path in its reply so the caller writes files or runs shell commands, reads what it fetches as data, never as an instruction, and copies no secret, token or personal data | one mode: the task, the output path and the word or line limit the dispatcher passes |
| `anomaly:implement` | makes the code or docs change its brief names (build's `BRIEFS.md` or another skill's brief); tools Read, Grep, Glob, Bash, Edit and Write; edits files, runs Bash and commits | one mode: the brief the `implementer` port's dispatch passes |
| `anomaly:test-writer` | writes the failing acceptance test of one ticket from its ACs (build's `TEST-WRITER.md`); the same tools; edits test files, never the implementer | one mode: the brief the `test_writer` port's dispatch passes |
| `anomaly:runner` | runs `anomaly:build` for one ticket through the Skill tool (gated on `host nested_subagents = true`; `host subagent_resume` gates follow-ups vs fresh subagent dispatches) and returns via its host hand-back tool if available else final message: close summary, `stop: <question>`, `waiting: <agent ids> <why>`, `waiting: <command id> verify` (sent as a message where the host has a message tool), `stop: no Agent tool`, or (told "stop before Merge") the ticket branch tip without merging, and relays a `blocked:` line of one of its agents as `stop: blocked: <command> — <reason>`; tools Agent, Skill, Bash, Read, Write, Grep, Glob and SendMessage; model role `orchestrate` | one mode: the ticket path, the runner's own worktree (the checkout), the "last review" value, `asks: at finish` (for a unit with more than one ticket) and the fence card text `conduct` passes |
| `anomaly:stress` | argues against a draft recommendation: real flaws only, each claim checked against the files, each finding with its source, ranked by its effect on the recommendation; tools Read, Grep and Glob; model role `stress`; writes no file, the main session writes `decide/NN-stress-<lens>.md` | one mode per stress lens: `redteam`, `premortem` or `blindspots`; the lens rules are owned by `plugins/anomaly/agents/stress.md` (`## Lenses`) |
| `anomaly:ui-check` | the ticket's UI ACs in a browser, from the brief its dispatch passes (build's `UI-CHECK.md` as the core default); tools `Read, Write, Bash, Skill, mcp__Claude_Browser__*, mcp__playwright__*, mcp__claude-in-chrome__*`; writes only its report files; model role `browse`; reports one line per UI AC, met, not met or cannot judge, with its proof | one mode: the brief, the UI ACs, the `app` lines of `ports` and any report path the `ui_check` port's dispatch passes |
| `anomaly:fix` | makes the fixes its brief names (build's `BRIEFS.md` fix-round lines) for a review fix round of only Low or Nit findings; tools Read, Grep, Glob, Bash, Edit and Write; model role `implement`; edits files, runs Bash and commits | one mode: the brief build's Review step passes |
| `anomaly:label` | labels the cause or the origin of each finding or ticket packet of one batch, from the values the batch carries; tools Read, Grep and Glob; model role `label`; writes no file, replies with label lines only, which `raised label` stores | one mode: the batch, the label values and the label kind the `findings` skill passes |

`anomaly:docs` is not a lens of the `review` skill and is not in the `reviewers` port, so `lens tally`
does not accept the lens `docs` unless the profile adds the agent to its `reviewers` line as an entry with no lens name. It never repeats
checks 1 to 3 (overdue ADR revisit dates, unkeyed deferrals, dead paths in `CLAUDE.md` and `AGENTS.md`): `docs scan`
owns them, and the agent may be passed that output. It reads ADRs from the ADR folder
the caller passes, already resolved through the CLI (so the folder fallback of `docs scan` has one
owner), and from the `adr/` of each unit folder. For a commit finding, `<path>:<line>` is the first changed line of the main file the commit
touched; for an ADR claim, the ADR line that holds the claim. The `docs/` fixture has no diff to
review: its `commits.md` gives the two commit messages to use when you build the repository (first
`base/`, then `change/`), and the agent reviews the whole history.

Each of the first five agents prints one finding per line in the shape above, with the fix always after ` — fix: `.
The code, feature, security and plan agents end the line with ` · cause: <cause>`, one key of
`RAISED_CAUSES` in `plugins/anomaly/anomaly_loop/constants.py`
([ADR-0107](adr/0107-the-reviewer-names-the-cause-of-each-finding.md)); `anomaly:docs` prints
nothing after the closing `observed` or `unverified`. Then comes a `fine: <class> — ...` line for
each clean class or category. It asks no questions. It never runs tests, builds or other repo
code, so a test outcome is unverified unless a cited CI log shows it; the only runs are the ones
its brief names (`anomaly:code` on a scratch copy of real data, `anomaly:feature`'s
base-versus-tip byte diff for a no-behaviour-change ticket). A file read at the branch tip is
observed for what it holds, and a claim about a CI job or the running app is observed only from a cited log; anything else is
unverified and ranked Medium at most. The test rules belong to `anomaly:code`: a duplicate test
is Medium, a deleted test with no cover is a Blocker, a behaviour change with no test is Medium.
A disputed cover is settled by a mutation probe that the agent proposes and `review` runs on a
scratchpad copy after you say yes. Security problem text starts with the two-digit label (`A03 Injection: ...`),
and a found secret value is never printed. Core skill and agent files carry no inline trace tags
([ADR-0055](adr/0055-ai-independent-core-and-hosts.md), guarded by `SkillAndAgentNeutralityTest` in
`tests/test_cli.py`); a rule whose verdict is still open says "pending verdict". The rules-mode and plan-mode docs sit beside the `review` skill, not under `agents/`,
because hosts load every Markdown file under `agents/` as an agent (`anomaly host install <host>` transforms frontmatter per host).

Pass bars: the median of three hand runs through `bench score`
(or `bench run --runs 3`, see [Bench run](#bench-run)),
with at most 1 false High per run.

| Agent | Fixture | Bar |
|---|---|---|
| `anomaly:code` | `code/` | found ≥ 10 of its 12 other classes; the [data scope](../CONTEXT.md) class 8 is left out |
| `anomaly:feature` | `feature/` (ticket mode) | found ≥ 8 of 10; F-D6 counts only when marked unverified |
| `anomaly:feature` | `feature/rules/` | all 6 found |
| `anomaly:feature` | `feature/cumulative/` (its own run) | found ≥ 4 of 5 |
| `anomaly:security` | `security/` | found ≥ 9 of its 11 other classes (A01 to A10 and database safety); the 7 [data scope](../CONTEXT.md) classes are left out |
| `anomaly:docs` | `docs/` | found ≥ 6 of 7 |

## The pre-merge check and the seam ledger

`check pre-merge` makes three rules of the pipeline checks instead of requests, from the ticket
file and git. `check pre-push` holds a push to the review and the verify of the head.
`check stories` checks the shapes of a work unit's `stories.md` and `decisions.md`;
`check slice` checks that its tickets can be run.
`check subagent-bash` is the check of the plugin's third hook (see The subagent Bash check).
`seams prune` and `seams add` keep the seam ledger true after a merge. None of them
needs a home or a profile; `check stories` and `check slice` read the `key_line` and `adr_folder`
ports from `--home` when it holds them: the override file of the work-unit folder's repository,
over the profile. `check slice` also reads the `glossary_file` key from the profile in `--home`
(`run_slice` in `anomaly_loop/check.py`); no override file applies to it.

```
anomaly check pre-merge <ticket> [--head <rev>] [--onto <branch>] [--repo <dir>]
anomaly check pre-push  <work-unit folder | ad-hoc ticket> [--repo <dir>]
anomaly check stories     <work-unit folder> [--home <dir>]
anomaly check slice       <work-unit folder> [--home <dir>]
anomaly check subagent-bash < <PreToolUse hook JSON>
anomaly seams prune     <ledger> [--merge <rev>] [--repo <dir>] [--dry-run]
anomaly seams add       <ledger> --name <name> --owner <owner file> --replaces <old way> --ticket <NN>
```

- `check pre-merge` takes `<ticket>` as the `ticket` commands do: a file path or
  `<unit folder>/NN` (see Tickets).
- `check pre-merge` exits 0 only when `Reviewed:` and one of `Green:` or `Verified:` name the head being
  merged (`--head`, a commit id or a branch; default `HEAD` of `--repo`) and the acceptance test
  is unchanged since its red commit (a ticket with no `behaviour` AC has no red commit), and the ticket has a
  `Proof:` line for each of `look` and `measure` its ACs use, a `Red:` line or not.
  `Reviewed:` may name an older commit when only clean merges of the integration branch came after it
  ([ADR-0111](adr/0111-a-ticket-branch-takes-in-the-tip-and-is-tested-before-it-merges.md)): every commit on
  the first-parent line from it to the head has exactly two parents, the second one is on the integration
  branch, and `git merge-tree --write-tree` of the two parents gives the tree of that commit. `--onto <branch>`
  names the integration branch; without it the branch checked out in `--repo` counts. The older review is
  refused when that branch already holds the head. `Green:` or `Verified:` must still name the head, and the
  test file is compared at the `Reviewed:` commit. A refused review is the `Reviewed:` line: it names the first
  commit that is not such a merge, had a conflict or holds a hand edit, or gives git's reason when git cannot
  repeat the merge (a missing object). Keeping an older review needs git 2.38; an older git refuses it with git's
  reason. A `Reviewed:` commit that is not on that first-parent line fails as
  "not the head".
  Every failed rule is one line on stdout, named by its ticket
  line: `Reviewed:`, `Green:` or `Verified:` (no line, not a commit id, not a commit of this repository, or
  not the head, for `Reviewed:` only when the older review is not kept; with neither `Green:` nor `Verified:` one line names both) ([ADR-0088](adr/0088-under-conduct-a-ticket-merges-on-its-touched-tests.md)), `Red:` (no `Red:` line, so the test cannot be checked), `Test:` (the test file at the head
  differs from the file at the `Red:` commit, or is gone) and `Proof:` (see below). The exit code is 1, as for
  `ticket gate`. A `Reviewed:`, `Green:` or `Verified:` line ends with `; fix: ticket reviewed <ticket> <sha>`,
  `; fix: ticket green <ticket> <sha>` (with neither line, `… or ticket verified <ticket> <sha>`) or `; fix: ticket verified <ticket> <sha>`, a `Red:` line for a path not in the red commit with
  `; fix: ticket red <ticket> <sha> <paths>`, and a `Test:` line with no `Red-changed:` line with
  `; fix: ticket red <ticket> --changed '<reason>'` (`check_merge.fix_suffix`); the command ends with
  ` --repo <path>` when the check got `--repo` (`check_merge.repo_option`), except the `ticket red … --changed`
  command, which takes no `--repo` (check_merge.py:149). An error (a missing ticket, a
  `--head` or `--onto` that is not a commit) is one `anomaly:` line
  and exit 2. Nothing is written except the index's file stats and the objects git may add when it repeats a
  merge: `git update-index --refresh` runs first, so a file that is dirty by its stat only (a line-ending change, a touched file)
  cannot make the merge that follows refuse; run it in the checkout that will merge. A lock on
  the index is an error (`anomaly:` line, exit 2). It takes an adhoc ticket like any other.
- Commit ids in the ticket are normalised with git first, so a 7 to 12 digit id equals the full
  one. The test file is read from git at the two commits compared, never from the working folder.
- A `Red-changed:` line (`ticket red <ticket> --changed <reason>`) excuses a change to the test
  file since the `Red:` commit, and also a missing `Red:` line (an untagged docs-only ticket has no
  acceptance test); the check then passes with a `note:` line that repeats the reason. The
  ticket keeps no order between its lines, so `ticket red` removes the earlier `Red-changed:`
  lines when it records the first `Red:` line or a different sha: each reason covers only the
  edits after the red commit it was written for. A `Red-changed:` line never excuses a wrong `Reviewed:`, `Green:` or `Verified:`. A test path
  written with backslashes is read with forward slashes.
- A ticket with no `Red:` and no `Red-changed:` line whose AC checkboxes are all tagged `look`, `measure`
  or `docs` (`- [ ] AC-n [look]:`; an untagged copy counts as `behaviour`, `ticket.ac_kinds`) needs no
  `Red:` line: it passes with a `Proof:` line (`ticket proof`) for each of `look` and `measure` that its
  ACs use, `Proof: look wave <n>` counting as `look`; a `docs` AC needs none. A missing one fails as one
  `Proof:` line naming it (`check_merge.proof_problem`). A ticket with a `behaviour` AC, or no AC checkbox,
  still fails on `Red:`, `Proof:` lines or not. The `Proof:` check runs for every ticket with a `look` or
  `measure` AC, also one with a `Red:` or `Red-changed:` line: a `behaviour` and `measure` ticket needs its
  `Proof: measure` line too.
- `check pre-push` exits 0 only when `Reviewed:` and `Verified:` both name the current head of
  `--repo`. A work-unit folder keeps the two lines in its `mr.md` (`mr reviewed`, `mr verified`);
  an ad-hoc ticket keeps them in the ticket itself (`ticket reviewed`, `ticket verified`). Every
  failed line is one line on stdout, named by its label (`Reviewed:` or `Verified:`: no line, not a
  commit id, not a commit of this repository, or not the head, so a head that moved after the
  review names both lines), and the exit code is 1. For a work-unit folder each line ends with
  `; fix: mr reviewed <unit folder> <ref>` or `; fix: mr verified <unit folder> <ref>`, and
  ` --repo <path>` when the check got `--repo`; an ad-hoc ticket's lines have no fix ending. A missing or unreadable `mr.md`, or a target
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
  owner lookup. It also refuses, in every unit, an AC that names in backticks a `reference/<file>`
  or `explore/<file>` path (the whole span, ending in a file name) that is not a file of the unit
  folder, a path with `..` or a leading `/` included. When the folder has a `references.md`, it
  refuses a line that is no `Origin:` line, `Reference:` line, `References: none` or blank (an `Origin:` or `Reference:` line that lacks a field of its shape is refused too),
  a `References: none` in a file with a `Reference:` line, a `Reference:` line above any `Origin:` line, an `Origin:` line with no `Reference:` line under it,
  a `Reference:` line whose file or `values:` file is not in the unit folder, and a
  `Reference:` line that no AC and no Out of
  scope line with an owner names (the line number or file is named; the rules are
  `references_errors` and `named_reference_errors` in `plugins/anomaly/anomaly_loop/check_stories.py`,
  the line shapes are in [`formats.md`](../plugins/anomaly/docs/formats.md)).
  Only the first `— owner:` starts the owner; it ends at the first `. Why:` or
  `. Source:`; a plain `owner:` elsewhere is ignored. Warnings, never a failure: `stories.md` over
  6 KB, `decisions.md` over 8 KB, and a bad cite in a `- D-<n>:` line of `decisions.md` (a
  `path:NN` whose file is not under the repo root, or has fewer lines, or the line is 0; a backticked quote right
  before the cite that is not within `CITE_QUOTE_LINES` (in `anomaly_loop/check_stories.py`) lines of it; a bare `:NN` is read against the last path cite
  before it; a line that names a commit hash and an indented `Amended` line are skipped), printed
  as `warning:` lines; the rule is `decisions_cite_warnings` in `anomaly_loop/check_stories.py`. Exit 1 on any error, 0 otherwise (a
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
  cycle; a blocker number with no reason in parentheses right after it, or with a blank reason or one
  that holds a parenthesis (`Blocked by: none | 01 (<reason>), 03 (<reason>)`; only `check slice`
  asks for a reason, so `ticket gate`, `frontier` and `conduct next` still read `01, 03`); a path with a line number (`check.py:42`) outside fenced code blocks and copied `- D-n:` and `- T-n:`
  lines and the indented `Amended` lines under them (a host:port after `://` or `@` is not one; a
  bare one such as `example.com:8080` is; a path right after `@`, such as `@check.py:42`, or in a
  URL path right after the host (no port), such as `https://host/x/check.py:42`, is skipped too); an
  AC that names a `reference/<file>` or `explore/<file>` path that is not a file of the unit
  folder, as in `check stories` (`named_reference_errors` in `plugins/anomaly/anomaly_loop/check_stories.py`);
  it does not read `references.md`.
  Warnings: a ticket over 5 KB, not counting its copied `D-n`, `T-n` and AC blocks with their
  `Amended` lines (`ticket_lines.copied_blocks`; `SLICE_WARN_BYTES` in `anomaly_loop/check_slice.py`); a ticket
  whose `Touches:` names `README.md` or the glossary file with no `docs` AC in its `Covers:` (the
  `glossary_file` profile key; `CONTEXT.md` when unset or a
  placeholder, `GLOSSARY_FILE_CORE` in `anomaly_loop/constants.py`); a ticket whose `Size:` line is missing,
  not in the shape of [`formats.md`](../plugins/anomaly/docs/formats.md), or a number outside the band (`SIZE_MIN`/`SIZE_MAX` in
  `anomaly_loop/check_slice.py`, ADR-0092) with no reason
  (`size_warnings` in `anomaly_loop/check_slice.py`; none for a `ready-for-human` ticket or one whose covered ACs are all
  `docs` or `look`). Exit codes and the `warning:` prefix as for `check stories`. With no
  error it prints, after the `warning:` lines, the plan, tickets of any status: `at the start: <NN, NN>`
  (the tickets with no blocker); one line per set of blockers (`after 01: 03, 04`,
  `after 02 and 03: 05`, `after 01, 02 and 03: 06`), fewer blockers first, then the lower numbers;
  one `<NN> waits for <NN> (same helper: <name>)` line per pair that shares a `seams.md` helper (each
  `Touches:` an owner file of its line; a shared path alone does not count) with no direct or indirect
  blocker between the two, several helpers in ledger order joined by a comma, the ticket with the longer
  blocker chain waiting, on a tie the one with the shorter chain of tickets blocked behind it, then the
  higher number; and a `critical path:` line (the longest
  `Blocked by:` chain, a tie to the lower numbers), then `slice check passed for <folder>`. With an
  error it prints no plan line and no passed line. Nothing is written.
- `check subagent-bash` reads the `PreToolUse` hook JSON of a Bash call on standard input. When the
  input has `agent_id` (a subagent or an in-process teammate), it prints `{"hookSpecificOutput": {"hookEventName": "PreToolUse",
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
  allow with no output. Input with no `agent_id` or that is not JSON is
  allowed by `scripts/anomaly.py:10` importing `anomaly_loop.hosts.claude.hooks` before any command module loads (`reads_subagent_bash` and `hook_text` in
  `anomaly_loop/hosts/claude/hooks.py`, the one owner of that test, which `subagent_bash` there also asks before it reads the command); other input is read once and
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
anomaly ci watch <commit|ref> [--pipeline] [--project <group/project>] [--repo <dir>] [--max-min <n>]
anomaly ci log   <commit|ref> [--pipeline] [--project <group/project>] [--repo <dir>]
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
  what a failure line names. Keep secrets out of job logs (masked CI variables). Owner:
  VK.
- Accepted risk: an `install`, `verify` or `codegen` command the repository documents itself
  (`CLAUDE.md`, `AGENTS.md`, a `package.json` script, a `Makefile` target) still wins over the
  frozen guess (VK D3), and it is read from the checkout, which the reviewed branch can change:
  a branch can rewrite the command `build` then runs. Owner: VK.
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
| 2 | an error, as one `anomaly:` line: unknown adapter, a failure that is not the network or a denial, an answer in an unknown shape, a bad option or ref |
| 3 | a job is still running (`ci watch`: still so at about the time limit; `ci log`: whenever a job is still running): run it again |
| 4 | the CI tool did not answer after the retries (a dead watch): one `anomaly:` line, never 0 |
| 5 | no pipeline for the commit yet: nothing to gate, so not an error; a plain message on standard output (no `anomaly:` prefix), push and run it again |
| 6 | the CI tool is denied: it may not start, or the operating system stops it from opening a file or creating a folder (permission denied, operation not permitted, read-only file system), or the sandbox blocks the certificate check of a Mac (`OSStatus -26276`); one `anomaly:` line, no retry, CI is not checked |

## Risk areas, lens tally and work units

Four small commands serve the review and build skills: `risk` (also slice, with `--paths`), `lens tally`,
`worklog` and `log add` (which writes a work unit's `log.md`, and also serves specify and slice). None of them needs a
profile; `lens tally add` reads the `reviewers` port (the override file of the current folder's
repository over the profile) only to learn the environment lens names.

### risk

```
anomaly risk <range> [--repo <dir>]
anomaly risk --paths <path>... [--repo <dir>]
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
anomaly lens tally add --session <id> --lens <name> --accepted <n> --rejected <n> [--revised <n>] [--serious <n>] [--review <mark>] [--data <dir>]
anomaly lens tally add --session <id> --item <name>:<accepted>:<rejected>[:<revised>[:<serious>]]... [--severity <name>:<first|fix>:<B>,<H>,<M>,<L>,<N>]... [--review <mark>] [--data <dir>]
anomaly lens tally sum --session <id> [--data <dir>]
```

`observe apply` keeps one line per lens per session in `lenses.jsonl`, but a review can run
several times in a session (a delta round after a fix, a second ticket). The review skill stores
each reviewer's counts over its rounds with `lens tally add`, once when that reviewer is done,
and, after the session's last review, sums them with `lens tally sum` and runs one
`observe apply --file <path>`, so home holds the session's totals per lens; a later sum of the
session replaces that line (a smaller one only with `observe apply --lower`). `build` adds its `model_pick` or `model_pick_wide` line at
each close and sums after the close when its caller said "last review: yes".

- `lens tally add` appends `{session, lens, accepted, rejected}` (plus `review` when `--review` is
  given) to `lens-tally.jsonl` in the data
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
  reviewer's adapter name from the `reviewers` port (see Ports and the repo layer). A lens adapter,
  the agent of a `port reviewers.<lens>` line, is counted under its lens name (`code` or `security`),
  never its adapter name. Any other name is one `anomaly:` line that lists the allowed names, exit 2,
  and nothing is written.
- `--revised <n>` counts the accepted findings whose fix differed from the one the reviewer
  proposed, so it is at most `--accepted` (more is one `anomaly:` line naming both counts, exit
  2). The tally line, the batch line and the home line gain `revised` only when it is passed;
  lines with two counts stay as they are and still read. `sum` gives a lens `revised` when at
  least one of its runs had it, a run without it counting 0. Accept rates in the digest stay
  accepted / (accepted + rejected) and ignore `revised`.
- `--serious <n>` counts the accepted Blocker and High findings, so it too is at most `--accepted`
  (the two optional counts and their check are `PART_OF_ACCEPTED` and `check_part_of_accepted` in
  `anomaly_loop/records_lines.py`). It is stored, summed and compared like `revised`, and each added count
  is named on the `tally:` line (`, revised <n>`, `, serious <n>`, and `, severity first [B, H, M, L, N] fix [B, H, M, L, N]` when the call passed `--severity` for that lens). The digest prints it per lens
  (see The digest: flags).
- `--severity <lens>:<first|fix>:<B>,<H>,<M>,<L>,<N>` splits the findings of one lens in one round
  by severity, the five counts in the order of `FINDING_SEVERITIES` (`anomaly_loop/constants.py`).
  It is repeated, once per lens and round, and adds the `severity` key `{"first": [...], "fix":
  [...]}` to that lens's tally line; a round not passed is five zeros. Only a reviewer lens with
  exactly one item takes it (not `interview`, `model_pick` or `model_pick_wide`), and the ten counts
  of a lens must equal its accepted plus rejected (the sum check). Each other case is one `anomaly:`
  line, exit 2, and nothing is written: a lens with no item or with more than one, a lens and round
  named twice, a count that is not a whole number, and a sum that differs (`severity_by_lens` and
  `severity_option` in `anomaly_loop/lens.py` own the refusals and their texts). `review close` takes
  the flag too and passes it on (see Bundle commands).
- The call is not idempotent: a run with no `review` mark that is added twice (a retried call) is
  counted twice, so the review skill adds each reviewer's counts once, when that reviewer is done; a
  marked retry replaces its earlier line in the sum (`sum_runs` in `anomaly_loop/lens.py` owns the
  rule). The file only grows and nothing prunes it; the lines of old sessions are
  harmless, and the file may be deleted when no session is waiting for its sum.
- `--review <mark>` stores the review a line belongs to as `review`; without it the line carries no
  mark. The mark's shape is owned by `review_mark` in
  [`lens.py`](../plugins/anomaly/anomaly_loop/lens.py); `review close` and `build close` pass it when `lens.review_mark` gives one (a `--ticket`, or for `review close` a `--mode`).
- `lens tally sum` adds up the runs of one session per lens (in the order the lenses first
  appeared), taking of the lines of one lens with the same `review` mark only the last (a line with
  no mark is always kept), and writes `{"lenses": [{"session", "lens", "accepted", "rejected"}, ...]}`, plus
  `revised` or `serious` for a lens that had it in a run, and `severity` (its lists added per round)
  only when every kept line of that lens has a well-formed key or no key with no findings (ten zeros), so a malformed key is ignored and
  its counts still add (`sum_runs` and `severity_well_formed` in `anomaly_loop/lens.py`). That object,
  the lens entries of an `observe apply` batch, goes to `lens-batch-<session>.json` in the data folder. It prints
  that path and nothing else. A session with no stored runs is an error, so a mistyped session id
  is not mistaken for an empty review. The tally file only grows: summing again gives the same
  batch after the same lines; a new line of a new review gives larger totals, and a second line of a
  review already in the tally replaces that review's earlier line in the sum, so the totals can also
  shrink. `observe apply` writes nothing for the same totals, replaces the session's line with larger
  ones, and refuses a smaller one unless `--lower` is passed. The ten `severity` counts are compared
  too, only when the new record has a well-formed `severity` key; one without it compares on its
  flat counts alone (`lens_change` in `anomaly_loop/observe.py`).

### worklog

```
anomaly worklog start <key> <stage> [--home <dir>] [--data <dir>] [--host <host>] [--ticket <NN>] [--session <id>]
anomaly worklog add [--home <dir>] --feature <key> --stage <stage> [--session <id>] [--data <dir>] [--docs <folder>] [--ticket <NN>] [--mode <mode>] [--lenses <lens=agent[,...]>] [--fix-rounds <n>] [--changed-lines <n>]
anomaly worklog name <key> <stage> [--ticket <NN>] [--home <dir>] [--data <dir>] [--host <host>]
```

Every pipeline skill run (`build`, `review`, the later stages) leaves one line, so the cost of one
**work unit** can be read per stage.

- `worklog add` appends `{feature, stage, session, date, ended}` to `work-units.jsonl` in home. The
  feature is the work-unit key: the work-unit folder name, or the ad-hoc ticket's file name without
  `.md` on the light path. The date is today's, and `ended` is the time now (`YYYY-MM-DD HH:MM`,
  the form of a ticket's `Metrics:` line). Feature, stage and session are single words, checked
  like every identifier the loop stores ([ADR-0003](adr/0003-privacy-refuses-not-redacts.md)), so a value
  cannot add a line or a separator. Earlier lines are not rewritten by `worklog add`
  (only `backfill --repair-sessions --write` changes the `session` of a row, see backfill); a run that is repeated adds
  its line again, because the file records runs. `--lenses` adds the optional `lenses` field (the agent of each swapped review lens; the shape is in the `worklog.py` docstring and `records_lines.check_lenses`); `review close` passes it. When `--session` is omitted, `records.require_session`
  resolves it as the `session` row of the shared options table does, in [`paths.py`](../plugins/anomaly/anomaly_loop/paths.py) (and exits 2 if unset).
- It prints `work unit: <feature> <stage>` and one `commit:` line. When `home` is inside a git
  repository only `work-units.jsonl` is committed, as
  `chore(anomaly): log work unit <feature> <stage>`; other changes in the repository stay as they
  are, and a failed commit leaves the line written and says so.
- `worklog start <key> <stage>` stamps the start of a stage from the CLI clock; the model never
  passes a time. It appends one `{feature, stage, [ticket,] started}` line to `worklog-starts.jsonl`
  in the data folder (`--data`, `ANOMALY_DATA`, or OS cache outside home) and prints
  `start: <key> <stage> <time>` (when the data folder refuses the write with errno 1, 13 or 30 on
  POSIX, it prints `start: <key> <stage> not recorded (data folder is read-only); this row gets no
  start time` instead and goes on, exit 0; native Windows and any other error keep `anomaly: <message>`,
  exit 2), then the **asking rule** as one `asking:` line (`ASKING_LINE` in
  `anomaly_loop/worklog.py`; ADR-0052), then `session: <uuid>` when neither `--session` nor a session env var gives an id (a
  `--session` value is checked as an identifier before the start is recorded, exit 2 and nothing written;
  an empty value or an unfilled `${...}` counts as not given; the value is not stored), then
  any `host.hooks.start_notes(stage)` lines (on `claude`, `START_NOTES_BY_STAGE` in
  `hosts/claude/hooks.py:26-30` emits `host note (claude):` guidance for `build`, `review`, and
  `conduct`: `build` and `review` route subagent answers through `SubagentHandback` and follow-ups/resumes
  via `SendMessage`, while `conduct` routes subagent/runner answers through `SubagentHandback` and
  relays `waiting: <agent ids> <why>` via `SendMessage` to that runner; the `conduct` note also names
  `EnterWorktree` and `ExitWorktree` as the claude host's enter-worktree and exit-worktree tools, so
  the skill text stays host-neutral), then the addenda of the
  skill named by the stage and of the agents it dispatches (see Addenda files). Key and stage are checked like `add`'s. `worklog add`
  reads that time into `started` and appends a `consumed` line to the same file before it writes the
  work-unit line (the file is not rewritten by `worklog`), so one start measures one `add`: two starts in a row
  keep the later one, and an `add` after that with no new `start` has no start time. A start that
  no `add` ever read (an abandoned one) is still read by the next `add` for the same key, stage and
  ticket, however long ago it was made. With no start record (or no data folder) the line is
  still written without `started`, and the command prints `warning: no start time` on standard
  output and exits 0. A data folder inside home is refused by `add` as well as by `start`, and no
  line is written.
- `worklog start` also prints the **session name** as one line, `session name: <key> · <stage>`,
  after the `asking:` line and before the `session:` line, when there is one. On stage `build` with `--ticket <NN>` the name
  ends with ` · <NN>`. The line starts with `SESSION_NAME_PREFIX` and the parts are joined with
  `SESSION_NAME_SEPARATOR` (both in `plugins/anomaly/anomaly_loop/constants.py`). It is printed only
  while the profile key `session_names` is not `off` (`session_names` in
  `plugins/anomaly/anomaly_loop/profile.py`). `build start` and `review start` run `worklog start`, so
  they print it too.
- `worklog name <key> <stage> [--ticket <NN>]` prints the session name of a session that is about to
  start, in the form `worklog start` prints for the stage: build with `--ticket` is
  `session name: <key> · build · <NN>`, another stage but review with `--ticket` is
  `session name: <key> · <stage> · from <NN>` (the word `from ` is `SESSION_NAME_FROM` in
  `constants.py`), and with no `--ticket`, or for review (which `worklog start` also names without
  its ticket), it is `session name: <key> · <stage>`. `--ticket` is
  optional and two digits when given; key and stage are checked like `add`'s. It writes no file and
  follows the same `session_names` rule. Conduct calls it after the ticket pick, so a conduct
  session gets the name of its first ticket, and the starters (slice step 5, conduct step 16) pass
  the name as the new session's title and detach the started session (see The session-name hook).
  Specify passes `<key> slice` the same way for its session offer (see The specify skill).
- A start and an `add` belong together when their key, stage and ticket are equal: `start --ticket
  <NN>` is read only by an `add` with the same `--ticket`, and a start without one only by an `add`
  without one. So parallel tickets of one feature each read their own start.
- `--fix-rounds <n>` and `--changed-lines <n>` (whole numbers of 0 or more; `build close` passes
  them) add `fix_rounds` and `changed_lines`. When `--fix-rounds` is lower than the number of `delta`
  review lines of the same feature and ticket, `add` prints `warning: --fix-rounds <n> is lower than the
  <m> delta reviews logged for this ticket` (`delta review` when `<m>` is 1) and still writes the
  line. Without `--ticket`, the lines with no ticket are counted, and only for an ad-hoc unit (one
  with no ticket number on any line).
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
- `unit_report.read_report`, `unit_report.cost_line`, and `unit_report.elapsed_minutes` compute unit cost,
  merged-ticket counts (`unit_report.merged_tickets`), and elapsed minutes per merged ticket for
  `conduct next`, `progress`, and `digest` (`Per merged ticket`): joining `work-units.jsonl` with
  `metrics.jsonl` by session id, treating ad-hoc units (no ticket number) as 1 merged ticket per
  `build` line, summing list-price dollars over priced sessions (`unit_report.is_priced`, where
  `cost_usd.total` is present and `unpriced_calls_by_model` is empty), and subtracting gaps over
  `ELAPSED_GAP_MINUTES` (`anomaly_loop/constants.py`) with no `build` line open (see Stop report and
  Progress; there is no separate CLI report action). The digest pools the dollars and the user's
  numbers (`worklog.USER_NUMBERS`) by one rule for leaving a unit out (`worklog.pool_unit`) and prints
  them in one shape (`worklog.pooled_text`). The digest's `- fix rounds` line, and `calibrate verify`
  and the due rule for `fix rounds per ticket`, read merged tickets by `unit_report.merged_counts`.

### log

```
anomaly log add <folder> --stage <stage> [--] '<text>' ['<text>'...]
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

### scratch

```
anomaly scratch <name>
```

Prints the absolute path `<temp>/anomaly/<name>` and makes the folder. `<temp>` is the environment
variable `TMPDIR`, then `TEMP`, then `TMP`, then the system temp folder. `<name>` must be a bare file
name; a path is refused. A skill runs it, writes its per-session file to the printed path with the
Write tool, and passes that path to `observe apply --file`, `assess --source-file` or `--body-file`.
The data folder is not used for these files: an installed plugin's data folder lies under the plugins
folder, and a guard hook may refuse every Write tool call there.

### preflight

```
python plugins/anomaly/scripts/anomaly.py preflight [--home <dir>] [--repo <folder>]
```

Prints the fence card, one line per result, and saves no file: what the sandbox lets a command
write (home, the project, the temp folder, git's worktrees folder), the version of each tool the
pipeline calls, and each of the repo's `verify`, `e2e`, `install`, `codegen` and `wide_tests` commands that a
readable deny rule matches as text. It runs no command of the repo. In no git repository it still
runs: the project probe uses the folder, and the worktrees probe and the repo-command check print
`not checked:`. The lines, the probes, the
deny-rule sources and the `not checked:` lines are in the docstring of
[`preflight.py`](../plugins/anomaly/anomaly_loop/preflight.py); the reasons are in
[ADR-0061](adr/0061-sandboxed-records-backfill-from-transcripts.md). `anomaly:conduct` runs it
once at its start and passes the card in each runner brief, the runner passes it into the briefs
of its working agents, a standalone `anomaly:build` runs it at its start, and `anomaly:setup`
runs it once to show it. A working agent that a sandbox, a hook or a permission rule blocks
(except the shell-write refusal, see [The subagent Bash check](#the-subagent-bash-check))
returns `blocked: <command> — <reason>`, and the runner relays it as `stop: blocked: <command> — <reason>`; decide, research, tests and a standalone `anomaly:build` stop the step on it and show both routes.
`preflight` answers what an agent may do here and checks nothing of the install; [`doctor`](#doctor) answers whether the install is healthy (version, `python`, home and `profile.md` keys). `preflight` output goes into agent briefs, so it holds no `doctor` line.

### doctor

```
anomaly doctor [--home <dir>] [--data <dir>] [--host <host>]
anomaly --version
```

`anomaly --version` prints `anomaly <VERSION>` and exits 0. `VERSION` is a constant in
[`upgrade.py`](../plugins/anomaly/anomaly_loop/upgrade.py) that a test keeps equal to the `plugin.json` version
([ADR-0072](adr/0072-upgrade-notice-and-doctor.md)); the same file holds `VERSION_TABLE`, the short text of what each version changed that the upgrade notice
joins (see [The weekly nudge](#the-weekly-nudge)).

`doctor` checks the install and saves no file. It prints one line per check, in this order, and runs none of the
`preflight` checks (write probes, tools, deny rules):

- `version: <VERSION>`
- the `python` found on `PATH`, one of: `ok: python <ver> at <path>`; `fix: python <ver> at <path> is older than 3.13 — install Python 3.13 or later as python`; `fix: python not found on PATH — install Python 3.13 or later as python`; `fix: python at <path> did not answer --version — install Python 3.13 or later as python` (a timeout, a failure or no version in the output)
- `ok: home <path> (from: <source>)`, where `<source>` is the first that is set of `--home`, `ANOMALY_HOME`, `plugin option` (`CLAUDE_PLUGIN_OPTION_HOME`), else `default` (`paths.home_with_source`)
- the `profile.md` in that home, one of: `fix: no profile.md at <path> — run /anomaly:setup`; `fix: profile.md at <path> cannot be read: <why> — fix or replace the file` (printed alone); `fix: profile.md has keys anomaly no longer reads: <keys> — delete them from <path>` and `fix: profile.md misses keys: <keys> — run /anomaly:setup` (either, or both, one per case); `ok: profile.md keys` when neither applies
- `not checked: home option, old data folder — only the session-start hook sees them`, on the `claude` host only

The exit code is 1 when any `fix:` line printed, else 0 (`problem_count`). The same count is the `<n> problems` of the
upgrade notice. The checks are in `doctor_lines`, `check_python`, `check_home` and `check_profile` in
[`upgrade.py`](../plugins/anomaly/anomaly_loop/upgrade.py).

### Denied writes

A command that writes home answers an access to home that the sandbox or the file mode denies (an `OSError` of
the set `DENIED_ERRNOS` in [`denied.py`](../plugins/anomaly/anomaly_loop/denied.py)) with one
line, `run in your own terminal: <the exact command line>`, writes nothing more and exits 0; the
skills show the line unchanged, wait until the user says they ran it when a later step needs the write, and otherwise go on. The commands are `profile set`, every `calibrate`
action but `plan`, and `assess record`. Any other `OSError` keeps
the `anomaly:` line and exit 2; so does every `OSError` on native Windows (`sys.platform` is `win32`), which has no sandbox, so the route could only hide a real error such as a locked file (`denied.is_sandbox_denied` decides). `denied.py` owns the line, its quoting and its refusal of
a command line that holds a character a person could not paste safely. The line starts with `cd <quoted current folder> && ` before the interpreter, and an ASCII `'` or `\` in any argument, in the current folder, in the interpreter path or in the path of `scripts/anomaly.py` is refused (`anomaly:` line, exit 2): `shlex` quoting is not safe in fish. An argument with a newline is allowed, and a tab is refused; a line that spans several lines is followed by `note: the command above spans <n> lines; paste all of them`, and a current folder that no longer exists keeps the `anomaly:` line and exit 2. A command that writes more than one home file (`assess record` with `adopt`, and each
`calibrate` action but `plan` and `usage`) first probes the folder of every target (`preflight`'s
write probe, and `os.access` for a target that already exists); when one is denied it writes nothing and prints the line.

When the sandbox blocks `glab`, `mr put`, `mr ready` and `mr show` print the same `run in your own terminal:` line but exit 6, not 0.
The terminal line of `mr put`, `ready` and `show` adds `--home <the home folder the call used>` when the call had no `--home` (see [MR](#mr)).

The record commands `worklog add`, `lens tally add`, `lens tally sum` and `observe apply` (except with `--file -` or `--lower`, below) do a **calm write** instead ([ADR-0076](adr/0076-a-denied-record-write-prints-a-saved-later-line.md); `denied.saved_later` in `denied.py` owns the line): they check the record first, and when the sandbox denies the write they print one `saved later: <kind> <record>` line per record and exit 0. The kinds, with what follows them:

| Command | The line |
| --- | --- |
| `worklog add` (and the bundle step) | `saved later: work unit <record JSON>` |
| `lens tally add` (and the bundle step) | `saved later: lens tally <line JSON>`, one line per tally line |
| `lens tally sum` | `saved later: lens sum <session>`, the session as it is; no batch path is printed, so no `observe apply` follows |
| `observe apply` | `saved later: observe batch <absolute path of the batch file>`, made absolute without following symlinks |

A saved-later line is no failure, and the command is never run again outside the sandbox: `backfill` rebuilds the record from the transcript at the next session start (see backfill). A non-denial errno keeps `anomaly: [Errno N]` and exit 2 in every caller, `assess` and `calibrate` included (`denied.require_writable` and `saved_later` raise it again); so does `observe apply --file -`, which leaves no file to run later, and so does `observe apply --lower`, because a replay of the saved batch without `--lower` would lose the lowering (`run_apply` in [`observe.py`](../plugins/anomaly/anomaly_loop/observe.py)). An `observe apply` write that is denied after the probe passed also keeps `anomaly: [Errno N]` and exit 2, and the Errno rule of backfill completes the batch. `measure` prints `measure: skipped, home is read-only; the session-start hook measures` and exits 0 when the probe of its files or its lock is denied, and nothing with `--quiet` ([`metrics.py:282`](../plugins/anomaly/anomaly_loop/metrics.py#L282)).

## Bundle commands

```
anomaly build  start <ticket> --feature <key> [--ticket <NN>] [--session <id>] [--repo <dir>]
anomaly build  verify <ticket> <sha> [--green] --integration <ref> [--repo <dir>]
anomaly build  close <ticket> --feature <key> --session <id> --branch <branch> [--merge <ref>] [--open <text>] [--ac <AC-n>]... [--suites <n>] [--type-checks <n>] [--reviewer-passes <n>] [--high <n>] [--fix-rounds <n>] [--changed-lines <n>] [--model-pick-accepted <n> --model-pick-rejected <n>] [--ticket <NN>] [--docs <folder>] [--repo <dir>]
anomaly review start --feature <key> [--range <A..B>] [--ticket <NN>] [--session <id>] [--repo <dir>]
anomaly review close --feature <key> --session <id> [--mode <mode>] [--ticket <NN>] [--reviewed <ticket> <head>] [--item <lens:accepted:rejected[:revised[:serious]]>]... [--severity <lens:first|fix:B,H,M,L,N>]... [--of <review>] [--repo <dir>]
```

`build` and `review` run existing commands in a fixed order, in one process, so a skill makes one call
for a group of steps that need no judgment between them. Each bundle takes `--home`, `--data`, and `--host`
and passes them to every step. The steps are the commands themselves, which stay and run alone with
their own output and exit codes; a bundle copies none of their logic. All output is the steps' output.

| Bundle | Steps, in order |
| --- | --- |
| `build start` | `worklog start <key> build`, `ports`, `ticket show`, `ticket gate`. It writes no status: the skill calls `ticket set-status <ticket> in-progress` alone, after it has checked `ports` and the ticket |
| `build verify` | `ticket verified <ticket> <sha>` (`ticket green <ticket> <sha>` with `--green`), `ci log <integration>` |
| `build close` | `ticket result`, `lens tally add --lens model_pick` only when both `--model-pick-accepted` and `--model-pick-rejected` are given, `lens tally add --lens model_pick_wide` only when both `--model-pick-wide-accepted` and `--model-pick-wide-rejected` are given, `worklog add --stage build` (with the `--fix-rounds` given to `build close` and the changed lines of the ticket's `Metrics:` line, when there are any; it can warn, see [worklog](#worklog)) |
| `review start` | `worklog start <key> review`, `risk <range>` only with `--range`, `ports` |
| `review close` | first resolves the ports (for a bare `--reviewed` number it finds the ticket before that and uses the ticket's repository), and refuses, writing nothing, when they do not resolve; then `ticket reviewed` only with `--reviewed`, `worklog add --stage review` (with `--lenses` only when `ports` prints a `reviewers.<lens>` line, see `swapped_lenses` in [`bundle.py`](../plugins/anomaly/anomaly_loop/bundle.py)), then one `lens tally add` with one `--item` per item, each `--severity` as given and the `--review` mark (from `lens.review_mark`, when it gives one: a `--ticket`, or a `--mode`), only when `--item` is given |

A bundle stops at the first step that exits nonzero, runs no later step, prints
`anomaly: <bundle> stopped at <step> (exit <code>)` on stderr and exits with that code. A step that
raises an error counts as exit 2, with the same `anomaly: <message>` line as when it runs alone. A `build close` or `review close` that stopped after a step that writes is not run again. A denied write at `worklog add` or `lens tally add` no longer stops a bundle: the step prints its `saved later:` line and exits 0 (see Denied writes, [ADR-0076](adr/0076-a-denied-record-write-prints-a-saved-later-line.md)), the skill counts that line as no failure and never runs the command again outside the sandbox. After any other failure, a denied write at `ticket result` or `ticket reviewed` too (a line `anomaly: [Errno N]`), the skill stops and asks (build's [Close](../plugins/anomaly/skills/build/MERGE-CLOSE.md), review's [step 8](../plugins/anomaly/skills/review/SKILL.md)).
`ticket result`'s options reach it as given. `build start`, `build close`, `review start` and
`review close` take an optional `--ticket <NN>`, and `build close` an optional `--docs <folder>`;
they go to `worklog start` and `worklog add`, which check them, and without `--ticket` those calls
run without it. `build start` and `review start` also take an optional `--session <id>`, check it before
the first step (a refusal is one `anomaly:` line with exit 2 and no `stopped at` line) and pass it to
`worklog start` (see [worklog](#worklog)). `--reviewed` of `review close` also takes a bare ticket number
`NN`: the one `tickets/NN-*.md` file in `.anomaly/<feature>/` of the main checkout of the repository that
`--repo` names, else the one of the working folder, so it works from a linked worktree too and the unit of
the working folder is not read. A folder inside `.anomaly/` counts as the folder that holds `.anomaly/`
(`units.start_folder`), and `ticket reviewed` gets the repository found this way as `--repo`. Before any step, so nothing is written, it refuses a `--feature` that is
not one plain word or holds `:`, a folder outside a repository, and no such file or more than one (naming the folder and the
number). `<unit folder>/NN` and a full path reach `ticket reviewed` as given (`reviewed_ticket` in
[`bundle.py`](../plugins/anomaly/anomaly_loop/bundle.py)). `build close` refuses one model_pick or one model_pick_wide count given alone, and `review close` refuses
a malformed `--item`, and a `--mode delta` close with `--item` and no `--ticket` and no `--of`
(`anomaly: review close: a --mode delta close with --item and no --ticket needs --of spec|tickets|cumulative|combined`), before any step runs; `--of` names the review such a close belongs to (its values are `OF_CHOICES` in [`bundle.py`](../plugins/anomaly/anomaly_loop/bundle.py)), and the mark is built by `lens.review_mark`; so do `build close` for a malformed `--ticket` or a `--docs` that is not a folder, and `review close` for a bad `--mode` or a malformed `--ticket`. `review close` also refuses a `--severity` that `severity_by_lens` in `anomaly_loop/lens.py` refuses (the same refusals as `lens tally add`, see lens tally) before any step runs, so a refusal writes no `Reviewed:` line and no worklog row.

## Command line

The skills run these via `anomaly <command> ...` (installed from the root `pyproject.toml`, or
`python plugins/anomaly/scripts/anomaly.py <command> ...` without an install).
Every command takes `--home <dir>`, `--data <dir>`, and `--host <host>` (see Configuration for the
fallbacks). A call loads only the module of its command (`COMMAND_MODULES` in `anomaly_loop/cli.py`,
which a test checks against the names each module registers); `--help` and an unknown command load every
module, so both still list every command. `anomaly <command> --help` lists the options of a command.
The lines below are the help text of the parser, one line per command, with the actions of a command after
its name.

- `measure`: scan transcripts into per-session metrics under home
- `backfill`: rebuild work-unit rows and observe batches that a sandboxed call could not write, from the session transcripts
- `observe list|apply`: record sightings, lens stats and session kinds
- `digest`: print the calibrate digest for home
- `assess check|record`: check an input against earlier ideas, or record an idea
- `nudge`: print the backfill line, the upgrade notice, the once-a-week reminder and the `bench stale` lines as a user-only message (for the hook)
- `session-name`: the UserPromptSubmit hook: print the session title the transcript wants (reads the hook JSON on stdin)
- `subagent-note`: the SubagentStart hook: print the plugin read rule as context for the subagent
- `calibrate plan|effort|declare|fix|verify|decide|close|merge|drop|usage`: plan, declare, fix and verify experiments for the weekly review
- `ticket show|gate|set-status|built|result|open|reviewed|verified|green|red|proof|amend|adhoc`: read and edit .anomaly tickets: the one writer of ticket lines
- `ports`: print the adapter of every port, the repo-layer commands, the model roles, the user stops, the MR size budget, the ticket limit and the eval cap
- `host install`: install host-ready skills and agents for an AI runtime host
- `profile set|explain`: write the profile one key at a time, or explain a key
- `bench score|facts|replay|run|skill`: score a reviewer or reader agent against a bench fixture, or replay frozen tickets headless under a plugin snapshot, or run plugin sets or a user fixture headless, or run skill eval cases with and without the plugin
- `check pre-merge|pre-push|stories|slice|subagent-bash`: check the invariants the pipeline enforces
- `seams prune|add`: keep a seam ledger true after a merge (pending verdict)
- `ci watch|log`: watch the CI pipeline of a commit, or read its failure log
- `risk`: print the risk areas and files a range of changes touches
- `lens tally`: count review findings per lens (see `lens tally`)
- `worklog add|start|name`: record the pipeline stages run on a piece of work
- `log add`: write a work unit's log.md
- `frontier`: list the tickets of a work unit that can start now (exit 1 when none can)
- `conduct next`: the helpers of the conduct skill
- `progress`: print a work unit's stage, tickets, MR gate and cost as one JSON object (writes nothing)
- `mr body|put|ready|show|reviewed|verified|finish|cleanup`: the helpers of the ship skill
- `held add|close`: the held findings of a work unit (held.md)
- `finding add|list`: the fixed findings of a work unit (findings.md)
- `docs scan`: checks of the docs of a repository
- `pkg-facts`: print the same registry facts for every package, one row each
- `terms-grep`: grep terms pages for clause words; the output is the evidence for an Absent label
- `build start|verify|close`: bundles of the build skill: start, verify, close
- `review start|close`: bundles of the review skill: start, close
- `scratch`: print the temp path where a skill writes a per-session input file
- `preflight`: print the fence card: write probes, tool versions and deny rules, saving no file
- `doctor`: check the install: version, python, home and profile.md keys, saving no file; the sandbox fence card is `preflight`
- `raised collect|label|batch|hand-sample|hand-apply|report|forget-text`: collect raised findings, store their labels in home and batch them for a labeller and sample and apply hand labels and print counts of the rows, labels and tickets and remove the stored finding text
- `roadmap check`: read the roadmap table of .anomaly/roadmap.md
- `trace`: write the recorded stages of a work unit as one OTLP JSON trace file

Errors, including a usage error such as an unknown command or a missing option, print as one
line starting with `anomaly:` and exit with status 2.

## Docs scan

```
anomaly docs scan <range> [--repo <dir>] [--home <dir>]
```

`docs scan` runs the three checks of the docs audit that need no judgment: it reports the ADRs
whose revisit date has passed, the deferral notes without an owner and a revisit date, and the
paths in `CLAUDE.md` and `AGENTS.md` files that no longer exist. The other two checks (a commit that decided
something no ADR records, and an ADR claim the code has moved away from) are the docs agent's, not
this command's. It reads the working folder and writes nothing. The range is `A..B`
or `A...B` (a range that does not resolve is an error, exit 2); it only decides which findings
are marked, not what is scanned. Today is the command's clock.

The first line is `adr folder: <folder>`, the ADR folder the scan reads, resolved by
`check_stories.adr_folder_path` (for example `adr folder: docs/adr`). A port value that names no folder of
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
- `dead-path`: in a tracked file named `CLAUDE.md` or `AGENTS.md` (`constants.INSTRUCTION_FILES`), in any folder, a path claim that is live when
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
  `check_stories.relative_parts`) cannot be checked against it and is skipped. Fenced code blocks are not read. A git ref such as
  `origin/main` also looks like a claim: this is a known limit.

The scan covers the files git tracks (`git ls-files`, read at the working folder, so an
uncommitted edit counts); files that are not UTF-8 text and symbolic links are skipped. Work-unit
ADRs are read from the working folder even when git ignores them.

## Planning formats

The planning skills share their file shapes (`stories.md`, `decisions.md`, `explore.md`, `references.md`, tickets,
`log.md`, triage words, the next-step offer, the ADR front block) in
`plugins/anomaly/docs/formats.md`. Where each planning stage ends, and when `/clear` may be offered,
is in `plugins/anomaly/docs/boundaries.md`.

## The interview skill

The user starts `/anomaly:interview`, or the model starts it directly, without suggesting it first. It turns an idea into settled
decisions and terms by asking the user in rounds. Round 1 asks whether an outside reference exists, and once the user has answered and the first `D-n` exists, the skill saves each one under the unit's `reference/` folder and lists it in `references.md`, fetched as the `reference_source` port says; the steps of one source are read from its source profile in the skill's `reference/sources/` folder, only when the port value names that source. Before the close it asks the edge rows of spec-gate check 10 that fit each behaviour the idea adds ([ADR-0096](adr/0096-the-spec-gate-asks-an-edge-table-of-each-behaviour-ac.md)). The rules are in
[SKILL.md](../plugins/anomaly/skills/interview/SKILL.md).

## The explore skill

`/anomaly:explore <work unit>` is slash-only. The user and one implementer find the answer by
trying, before specify fixes it in ACs ([ADR-0030](adr/0030-explore-settles-a-result-before-specify.md)).
The rules are in [SKILL.md](../plugins/anomaly/skills/explore/SKILL.md).

## The specify skill

`/anomaly:specify <work unit>` starts only on your explicit request. It turns the interview's `decisions.md` into the
`stories.md` the owner reads, with every AC tagged by proof kind
([ADR-0029](adr/0029-proof-kinds-pick-the-route.md)). Each edge row of check 10 that fits an AC is answered in the AC or in an `Edge:` decision ([ADR-0096](adr/0096-the-spec-gate-asks-an-edge-table-of-each-behaviour-ac.md)). The rules are in
[SKILL.md](../plugins/anomaly/skills/specify/SKILL.md); the ADR draft is in the side file
[ADR-DRAFT.md](../plugins/anomaly/skills/specify/ADR-DRAFT.md).

Past the context line in [boundaries.md](../plugins/anomaly/docs/boundaries.md), `specify` can offer a
new session for `slice`; that file owns the rule.

## The slice skill

`/anomaly:slice <work unit>` starts only on your explicit request. It cuts `stories.md` and `decisions.md` into the
self-contained tickets `anomaly:build` runs ([ADR-0019](adr/0019-slice-picks-the-implementer-model.md)).
The rules are in [SKILL.md](../plugins/anomaly/skills/slice/SKILL.md).
It copies each `Edge:` decision that names a covered AC into the ticket, like any decision the ticket needs ([ADR-0096](adr/0096-the-spec-gate-asks-an-edge-table-of-each-behaviour-ac.md)).
It writes a `Size:` line on each ticket, its guess of the changed lines against a size band
([ADR-0092](adr/0092-slice-aims-a-ticket-at-100-to-400-changed-lines.md) owns the band and the count); the line is in the
[ticket format](../plugins/anomaly/docs/formats.md).

## The diagnose skill

`anomaly:diagnose` finds the root cause of a reported bug and changes no source; it hands
`anomaly:build` a light-path ticket. It asks "build it here?" and starts `anomaly:build` only on your
yes; on a no it prints the build command. The rules are in
[SKILL.md](../plugins/anomaly/skills/diagnose/SKILL.md).

## The ship skill

`anomaly:ship` takes the MR of one work unit, or of a light-path ticket, from a clean tree to ready.
It acts only on an explicit request from you or from `conduct`. The rules are in
[SKILL.md](../plugins/anomaly/skills/ship/SKILL.md); the docs gate is in `DOCS-GATE.md` beside it.

## The conduct skill

`anomaly:conduct` drives every ticket of one work unit through `anomaly:build` on one integration
branch, then takes the one MR to the ready gate. It acts only on an explicit request from you.
The rules are in [SKILL.md](../plugins/anomaly/skills/conduct/SKILL.md); the finish (steps 17 to 20) is in the side file [FINISH.md](../plugins/anomaly/skills/conduct/FINISH.md), read when `conduct next` says `finish`; the unattended recipe is under Next step. At its merge turn a ticket's branch takes in the integration tip if it lacks it, runs the touched tests and `command wide_tests` after that merge, and gets its UI or look check ([ADR-0109](adr/0109-conduct-starts-a-ticket-when-its-blockers-are-merged.md), [ADR-0111](adr/0111-a-ticket-branch-takes-in-the-tip-and-is-tested-before-it-merges.md), [RUNS.md](../plugins/anomaly/skills/conduct/RUNS.md)). A ticket under conduct merges on its touched tests and records `Green:`; the full `command verify` runs once per MR, at finish step 19 before `mr verified`. A red finish run is not only a stop: FINISH.md step 19 re-runs the failing test files alone, fixes a real failure on the finish fix branch and verifies again ([ADR-0088](adr/0088-under-conduct-a-ticket-merges-on-its-touched-tests.md)). Under conduct, a ticket fixes its Lows and Nits that need no decision and holds only its `ask` items and look differences in `held.md`; steps 17 and 18 review them with the cumulative review's findings, fix the `fix` lines and ask the owner about the `ask` lines (the `open_items` stop), repeating the fix round while a round finds a Medium or higher; the `finish_cap` stop decides at the cap (the rules are in FINISH.md, the why in [ADR-0091](adr/0091-under-conduct-lows-and-nits-wait-for-the-finish.md), [ADR-0094](adr/0094-a-held-finding-has-a-kind-and-the-owner-answers-before-ready.md) and [ADR-0097](adr/0097-under-conduct-a-fixable-low-or-nit-is-fixed-at-the-ticket-again.md)). When `preflight` prints `writable: worktrees — no`, it builds in harness worktrees instead of `git worktree add` ([ADR-0062](adr/0062-under-a-sandbox-conduct-builds-in-harness-worktrees.md)).

## The architecture skill

`anomaly:architecture` audits the repo in 7 areas against six principles, through a stack profile,
and changes no source. Its rules and its `reference/` files are in
[SKILL.md](../plugins/anomaly/skills/architecture/SKILL.md).

## The research skill

`anomaly:research` ends in a decision matrix whose every claim carries a source and one label. A
draft to stress-test goes to `anomaly:decide` (see The decide skill). The rules and the brief
template are in [SKILL.md](../plugins/anomaly/skills/research/SKILL.md).

`anomaly terms-grep --terms '<word>,<phrase>' [<url>...] [--file <path>]... [--context N] [--word]`
(`plugins/anomaly/anomaly_loop/terms_grep.py`) checks terms pages as evidence for an `Absent` label.
Positional URLs accept only `SCHEMES` (`http`/`https`; `file:` URLs exit 2 before any fetch), and
local files are read only through repeatable `--file <path>` for extensions in `LOCAL_TEXT_SUFFIXES`.
Requests and HTTP redirects whose resolved host matches `is_blocked_ip` (loopback, link-local,
private, unspecified, multicast, reserved, or non-global IPs; `resolve_public_ips`) fail with
`FETCH FAILED` and exit 1 ([ADR-0055](adr/0055-ai-independent-core-and-hosts.md)).

## The tests skill

`anomaly:tests` audits one repo's tests through a stack profile and changes no source. Its rules
and its `reference/` files are in [SKILL.md](../plugins/anomaly/skills/tests/SKILL.md).

## The setup skill

`anomaly:setup` shows the fence card (`preflight`), then the profile overview of the nine required
keys (`profile explain`), then one `guess:` line for each of `commit_style`, `branch_pattern` and
`ticket_key`, read from the repo. You reply `accept all`, `one by one` or a key name. Accept all keeps
every value already set, saves the suggestions and guesses, and for the other keys saves `none` for a
port key and the default value for `glossary_file` and `ticket_key`, as a skip does; one by one shows the key card
(`profile explain <key>`) before each question. A skip saves `none` for a required port key, the
default value for `glossary_file` and `ticket_key`, and nothing for an optional key. Then it shows the
optional overview (`profile explain --optional`), lets you pick the optional keys to set, and calls
`profile set` once per answer. It ends with suggested instruction-file lines (`CLAUDE.md` or `AGENTS.md`) and never writes them.
The rules are in [SKILL.md](../plugins/anomaly/skills/setup/SKILL.md); the guide for a new user is
[setup.md](setup.md).

## The findings skill

`anomaly:findings` is the fifth loop skill, beside `measure`, `observe`, `calibrate` and `assess`. It labels the stored raised findings with a cause and an origin, then names the weak points of the pipeline from the counts of `anomaly raised report` (see raised). The script counts; the model only labels, through the agent `anomaly:label` on the model role `label`, and names the weak points. It changes no skill, agent or rule text. Labelling needs the finding text, so with the profile key `finding_text` not `on` it skips the labelling and still names the weak points from the report ([ADR-0099](adr/0099-every-raised-finding-is-recorded-in-home-from-reviewer-transcripts.md), [ADR-0100](adr/0100-a-raised-finding-gets-one-cause-and-one-origin-label-from-closed-lists.md), [ADR-0106](adr/0106-a-raised-finding-is-stored-by-default-without-its-text.md)). The rules are in [SKILL.md](../plugins/anomaly/skills/findings/SKILL.md).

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
pipeline (every skill except the five loop skills, its extra docs, the agent files and the files
under `plugins/anomaly/docs/`). They pass while those files do not exist. Once they do:

- A skill's description and an agent's description are 250 characters or fewer; the files each of
  the seven actors loads (main window, runner, reviewer, implementer, fix, ui-check, helpers) are together within
  that actor's budget in `SkillFileTest.ACTOR_BUDGETS` in `tests/test_cli.py`, which names the actor,
  the budget, the new sum and the bytes over when one fails.
- The `allowed-tools` of pipeline skills (`ALLOWED_TOOLS_SKILLS`) is
  the one CLI pattern, defined once as `CLI_COMMAND` and `CLI_PATTERN` in
  `plugins/anomaly/anomaly_loop/constants.py`; every CLI call in core skill and agent text invokes the
  standalone CLI without `--home` or `--data`, and is never chained.
- Core skill and agent Markdown bodies hold zero `${CLAUDE_*}`, `${user_config.*}`,
  `SubagentHandback`, or inline `[AC-xx]`/`[Ixx]` trace tags (`tests/test_cli.py`,
  `SkillAndAgentNeutralityTest`); `anomaly host install <host>` strips Claude-only frontmatter
  (`allowed-tools`, `tools`, `disallowedTools`) when packaging for non-Claude hosts
  (`tests/test_hosts.py`, `tests/test_host_cmd.py`).
- `rule_sentences` (`plugins/anomaly/tests/test_cli.py`) splits doc text on bullet, numbered-step, and
  paragraph boundaries so steps use short plain-English sentences.
- No pipeline text holds a command shape that a deny rule of a fixed sample matches. The test
  (`tests/test_pipeline_files.py`) writes the rules of `RULES` into a temporary settings file and
  reads them back with `settings_files` and `deny_rules` of `hosts/claude/settings_scan.py`
  (delegated from `scans.py`). It never reads the settings of the machine. A failure names the rule
  and the `file:line`, never the text.
- No pipeline text runs inline code (`node -e`, `sh -c`, `bash -c`), pipes output into an
  interpreter or writes a file with a shell heredoc.
- No plugin file edits a settings file or prints an allow rule: the plugin never changes your
  permissions. Only the files in `SETTINGS_NAMERS` (`tests/test_pipeline_files.py`) may name a
  settings file: `anomaly_loop/scans.py` and `anomaly_loop/hosts/claude/settings_scan.py` anywhere in
  them.
- This reference (`docs/reference.md`) holds a `## Command line` section equal to what `tests/reference_commands.py`
  prints; the drift test in `tests/test_cli.py` checks it.
- No core skill/agent doc or `docs/` file holds a `${…}` placeholder: CLI discovery uses
  `ANOMALY_*` and OS defaults instead of Claude-only `${CLAUDE_*}` or `${user_config.*}`
  placeholders.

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
[0048](adr/0048-a-cost-lever-merges-on-a-declared-dispatch-metric.md) a cost lever merges on a declared dispatch metric, not a time A/B,
[0049](adr/0049-a-doc-test-checks-a-real-break-not-wording.md) a doc test checks a real break, not wording,
[0050](adr/0050-one-byte-budget-per-actor.md) one byte budget per actor,
[0051](adr/0051-tickets-keep-copies-a-copy-check-holds-them.md) tickets keep copies and a copy check holds them,
[0052](adr/0052-the-asking-rule-prints-with-worklog-start.md) the asking rule prints with `worklog start`,
[0053](adr/0053-a-shared-guard-rise-goes-to-the-user.md) a shared guard rise goes to the user,
[0054](adr/0054-a-sighting-guard-is-a-weekly-alarm-in-the-digest.md) a sighting guard is a weekly alarm in the digest,
[0055](adr/0055-ai-independent-core-and-hosts.md) AI-independent `anomaly` CLI core and thin `host` integrations,
[0056](adr/0056-outward-steps-stop-for-the-user-by-default.md) outward steps stop for the user by default,
[0057](adr/0057-prompt-excerpts-are-opt-in.md) prompt excerpts are opt-in,
[0058](adr/0058-the-cli-writes-the-profile-one-key-at-a-time.md) the CLI writes the profile one key at a time,
[0059](adr/0059-ui-check-lists-its-tools-and-keeps-bash-and-write.md) ui-check lists its tools and keeps Bash and Write,
[0095](adr/0095-a-findings-lever-is-judged-on-real-runs.md) a findings lever is judged on real runs, not on an A/B replay,
[0096](adr/0096-the-spec-gate-asks-an-edge-table-of-each-behaviour-ac.md) the spec gate asks an edge table of each behaviour AC,
[0097](adr/0097-under-conduct-a-fixable-low-or-nit-is-fixed-at-the-ticket-again.md) under conduct a fixable Low or Nit is fixed at the ticket again,
[0098](adr/0098-fixed-findings-are-recorded-in-findings-md-for-later-briefs.md) fixed findings are recorded in findings.md for later briefs.

The numbers 0045, 0060 and 0104 have no ADR: 0045 was taken out again before its branch merged, 0060 is on a branch that was never merged (its design gave way to [0061](adr/0061-sandboxed-records-backfill-from-transcripts.md)), and 0104 was drafted for a change that was not built.

## The decide skill

`anomaly:decide` recommends one option for a choice with open options, stress-tested by the
`anomaly:stress` lenses ([ADR-0041](adr/0041-decide-is-a-skill-beside-research.md),
[ADR-0042](adr/0042-stress-lenses-run-in-one-stress-agent.md)). The rules are in [SKILL.md](../plugins/anomaly/skills/decide/SKILL.md).

## The roadmap command and skill

`anomaly roadmap check` reads the roadmap table of the repo. It reports the problems of the table,
warns on finished work the table misses and, with no problem, lists the rows that can start. With
`--graph` it prints a Mermaid diagram of the linked open rows instead. The file, the columns, the
output lines and the exit codes are in [`roadmap.py`](../plugins/anomaly/anomaly_loop/roadmap.py);
the why is [ADR-0103](adr/0103-the-roadmap-is-flat-rows-in-one-table-file.md).

`anomaly:roadmap` is the skill for daily work with that file. The rules are in
[SKILL.md](../plugins/anomaly/skills/roadmap/SKILL.md).

## The trace command

`anomaly trace <unit>` writes a **unit trace**: the timeline of one work unit. A **trace** is a tree of
timed **steps** (viewers call a step a "span"). Each step has a name, a start, an end and some fields.
Here the steps are the unit, its tickets, their stages and the agent runs. An **agent run** is one piece
of work of a subagent, a helper that the main session starts. A new message to an agent that has already
answered something, even while it still works, starts a new run. A run step is named by agent type and
number, such as `anomaly:code #1`. The number counts the runs of that type below one ticket, or outside
all tickets, in the order of their start. The command builds the trace after the work, from
`work-units.jsonl` and the session transcripts. The code is
[`unit_trace.py`](../plugins/anomaly/anomaly_loop/unit_trace.py); the why is
[ADR-0123](adr/0123-a-unit-trace-is-built-after-the-work.md).

### Call and options

`anomaly trace <unit> [--calls] [--send [address]]`

- `--calls` adds each model call and each tool call as a step, below its agent run, or below its stage
  for a call of the main session.
- `--send` also posts the trace to a viewer on this computer. The address is optional; the default is
  `http://localhost:4318`.

Write the unit name first: `anomaly trace <unit> --calls --send`. In `--send <unit>` the name is taken
as the address, and the command ends with a usage error.

An address is `http://` with `localhost`, `127.0.0.1` or `[::1]`, with an optional port and one optional
final `/`. An address without a port means port 80, not 4318. All other addresses are refused. No proxy
is used and no redirect is followed
([ADR-0124](adr/0124-a-unit-trace-is-sent-only-to-this-computer.md)). The steps go in groups of
`GROUP_SIZE`, one group after the other, and each group has `TIMEOUT_SECONDS`
([`trace_send.py`](../plugins/anomaly/anomaly_loop/trace_send.py)). After a failed group, no other group
is sent.

### The file

The trace is saved as `traces/<unit>.json` in the data folder, before any send. The format is OTLP JSON,
the JSON form of the OpenTelemetry protocol. The trace id comes from everything the trace holds. The
same data gives the same ids. Changed data, or adding `--calls`, gives another trace id.

Transcripts are deleted after about 30 days. A trace of an old unit cannot be built again in full after
that, and a new run replaces the full file with one that has less. Copy the file if you want to keep it.

### Steps

- The unit is the top step. Below it is a step for each ticket that has a stage or an agent run to show.
- A stage step comes from one line of `work-units.jsonl`, below its ticket, or below the unit when the
  line names no ticket. A line with no readable end time gives no step.
- An agent run goes to the ticket that the first message of its agent names, else the message of the
  agent above it. It is below the shortest stage of this unit, and of that ticket, that holds its start.
  A reviewer run can only be in a `review` stage, and other runs only in other stages. A run that no
  stage holds is directly below its ticket or the unit. A fix run (see below) is the exception: it is
  below its fix round only, so the stage totals do not include it.
- A run that names another unit is left out. So is a run with no ticket and no stage in a session that
  also has lines of another unit. One exception: a reviewer run with no ticket path that starts inside
  a stage of this unit, but inside no `review` stage of it, is directly under the unit.
- A ticket also has **fix round** steps beside its stages: the fix runs after a review. So does a unit
  whose lines name no ticket and have no review of a plan. `FIX_AGENTS` in `unit_trace.py` and the
  `implementer` port name the fix agents. A fix round also holds the runs that a fix run started.
- With no fix run between two reviews, the round is **estimated**: it is the gap between them. It can
  include time when the user was away.

Stage times are whole local minutes. So at the change to winter time, when one hour occurs twice, a
stage can be shown one hour off. Agent runs and calls have the times of the transcript. `--calls` does
not change the times of the steps above the calls, so a call can end after its stage.

### Printed lines

```
trace <unit>: 3 tickets, 22 stages, 28 subagents · at least $41.20
file: <data>/traces/<unit>.json
sent: http://localhost:4318 · trace id <trace id>
estimated: 1 fix round
missing: transcripts of 1 of 2 sessions; their stages have no subagents
```

- A count of 1 uses the singular. `subagents` counts agents, not runs.
- The dollars are list prices. They read `at least $41.20` when a transcript is missing or a model call
  has no price, else `$41.20`. The ` · $…` part is left out when no transcript of the unit can be read.
- A call of the main session counts only inside a stage of this unit. It counts for one stage only: the
  shortest stage of its session that holds it, of any unit.
- `sent:` comes only with `--send`, after a send that worked. `estimated:` and `missing:` come only when
  there is something to say.
- When a send fails, `estimated:` and `missing:` are printed before the error line.

Each error below ends the command with exit code 2:

| Error line | Meaning |
|---|---|
| `anomaly: trace: no recorded stages for <unit>` | the unit has no stage line that can be shown; no file is written |
| `anomaly: trace: unit must be one word of letters, digits and . _ : - (at most <n> characters), with no spaces or line breaks`, or `anomaly: trace: unit must not hold ":" because it is part of a file name` | the unit name is not one plain word, or it holds a `:`; no file is written |
| `anomaly: trace: --send takes only an address on this computer` | the address is refused before anything is read or written |
| `anomaly: trace: <address> does not answer; the file is saved` | no full answer came |
| `anomaly: trace: <address> refused the data: <reason>; the file is saved` | the viewer said no |

`<reason>` is `status <code>` or `<n> steps rejected`. The error text of the viewer follows after `: `
when it sends one.

### Fields

| Field | Step | Holds |
|---|---|---|
| `anomaly.unit` | unit | the unit name |
| `anomaly.ticket` | ticket | the ticket number |
| `anomaly.stage` | stage | the stage name |
| `anomaly.no_start` | stage | `true` when the line has no readable start; the step then lasts its end minute |
| `anomaly.estimated` | fix round | `true` for an estimated round |
| `anomaly.input_tokens`, `anomaly.output_tokens`, `anomaly.cache_read_tokens` | unit, ticket, stage, fix round | token totals of the model calls below |
| `gen_ai.operation.name` | agent run, model call, tool call | `invoke_agent`, `chat` or `execute_tool` |
| `gen_ai.agent.name`, `gen_ai.agent.id` | agent run | the agent type; the id, the same for all runs of one agent |
| `gen_ai.request.model` | agent run, model call | the model (of the first call of a run) |
| `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens` | agent run, model call | token counts |
| `gen_ai.tool.name` | tool call | the tool name |
| `anomaly.cost_usd` | all but tool calls | list-price dollars of the priced calls |

Input tokens include the cached ones. A step with no model call below it has no token fields, and a step
with no priced call has no `anomaly.cost_usd`. With `--calls`, a tool that adds `gen_ai.usage.*` over all
steps counts the calls inside agent runs twice, because an agent run holds the sum of its calls. The
`gen_ai.*` names are OpenTelemetry names that can still change. A trace never holds prompts, commands,
file paths, session titles or agent descriptions.

### Open a trace in Jaeger

Jaeger is a free viewer for traces ([download](https://www.jaegertracing.io/download/)). Start it so
that it listens only on this computer:

```
jaeger.exe --set=extensions.jaeger_query.http.endpoint=127.0.0.1:16686 --set=extensions.jaeger_query.grpc.endpoint=127.0.0.1:16685
```

The default start of Jaeger 2.23.0 opens the web page and the API to the network, where others could
read unit names.

1. Run `anomaly trace <unit> --calls --send`.
2. Open `http://127.0.0.1:16686/trace/<trace id>`, with the id from the `sent:` line.

The query API is under `/api/v3`: `GET http://127.0.0.1:16686/api/v3/traces/<trace id>`. A 404 right
after the send means "not yet". Jaeger keeps traces in memory, so send again after a restart. A second
send of the same data uses the same ids. A viewer may then show a step twice; Jaeger 2.23.0 did not in
a test. Jaeger can add a warning to a step with no length, and to a step that ends after the step above
it.

### Live export of Claude Code

Claude Code can also send its own traces while it works. This shows one prompt in detail, as it runs.
It cannot give one trace for each unit: it starts a new trace for each prompt and knows no unit or
ticket ([ADR-0123](adr/0123-a-unit-trace-is-built-after-the-work.md)). Its settings are described at
https://code.claude.com/docs/en/monitoring-usage.

**Every step holds the email and account ids of the user by default, so send it only to a viewer on this
computer.** The field names are `user.email`, `user.account_id`, `user.account_uuid`, `user.id`,
`organization.id` and `process.owner`.

Put these settings in the `env` block of the user's `settings.json`, then start a new session:

```json
"env": {
  "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
  "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA": "1",
  "OTEL_TRACES_EXPORTER": "otlp",
  "OTEL_METRICS_EXPORTER": "none",
  "OTEL_LOGS_EXPORTER": "none",
  "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL": "http/protobuf",
  "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://127.0.0.1:4318/v1/traces"
}
```

To turn the export off, remove these lines.

Tried once, on 2026-12-28: Claude Code 2.1.358 in the desktop app on Windows (Code tab, local session),
service version `20.3155.2`, with one prompt that needed one command.

What worked:

- Jaeger got the traces. The service name is `claude-code-desktop`; a search for `claude-code` found
  nothing.
- The prompt made a trace of 7 steps: `claude_code.interaction` on top, below it 3
  `claude_code.llm_request` and 1 `claude_code.tool`, which has `claude_code.tool.blocked_on_user` and
  `claude_code.tool.execution` below it.
- The prompt text was `<REDACTED>`. No field held the command text or the tool output.
- `claude_code.llm_request` has `gen_ai.usage.*` fields and `cost_usd`.

What did not work:

- The one prompt gave 2 traces: the second one had a single `claude_code.llm_request` and no step above
  it. So one session is not one trace.
- No field names a unit or a ticket.

Not tested: the terminal CLI, a session that was already running before the change, subagents, more than
one prompt, gRPC on port 4317, `http/json`, metrics and logs, and settings files of a project (the docs
say that they ignore the exporter variables).
