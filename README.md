# anomaly

An AI-independent feedback loop and development pipeline for AI coding runtimes (`claude`, `antigravity`, `codex`, `cursor`, `generic`). It has two halves:

- **Feedback loop.** It measures your sessions (when the active host provides a transcript importer), records what went wrong and what went well, and runs a weekly review. Every fix is an experiment, checked against the numbers later.
- **Pipeline.** It takes one piece of work from an idea to a reviewed merge request that is ready to merge: interview, explore (when the answer is found by trying), specify, slice, build, ship.

Python standard library only (`pyproject.toml` exposes the standalone `anomaly` CLI with zero external dependencies). The loop reads only your session transcripts/CLI records and its own files, never your product code. On hosts with a transcript importer, `measure` reads the transcripts of every project in the transcript folder, not only the current one. It keeps no prompt excerpt unless you opt in with `prompt_excerpts: on` in the profile.

## Install

Requirements: a marketplace install needs `python` 3.13 on the PATH (ADR-0064; claude.ai and Cowork
do not install the plugin) and git 2.31 or later; nothing else is installed.

### Standalone CLI + any host (`claude`, `antigravity`, `codex`)

```
pip install -e <path-to-this-repo>
anomaly host install <claude|antigravity|codex> [--target <dir>]
```

`anomaly host install` (`plugins/anomaly/anomaly_loop/host_cmd.py`) copies the core skills and agents into `<target>/<skills_dir>` and `<target>/<agents_dir>` (`~` by default) and transforms YAML frontmatter per each host's `PackagingSpec` (see [Install](docs/reference.md#standalone-anomaly-cli-and-multi-host-skill-install)). Non-Claude hosts strip Claude frontmatter tool lists (`allowed-tools`, `tools`, `disallowedTools`), so agents that read untrusted input (`survey`, `ui-check`) rely on host tool sandboxing.

### Claude Code local plugin marketplace

From GitHub, with no clone:

```
claude plugin marketplace add Kurkulya/anomaly-plugin
claude plugin install anomaly@anomaly-local
```

To work on the plugin itself, clone the repository and add the marketplace from the clone instead:
`claude plugin marketplace add <path-to-the-clone>`. Skills then load from that folder on
`/reload-plugins`, so a skill edit needs no new version.

Then run `/reload-plugins` in a session, or start a new session. The skill list shows the
`anomaly:*` skills. Without a profile (see Configuration) every skill still runs and says once
which keys are missing.

To update:

```
claude plugin marketplace update anomaly-local
claude plugin update anomaly@anomaly-local
```

The installed version is the `version` field of `plugin.json`, so an update brings new commits
from `main` only after a release raises that field. Or turn on auto-update for this marketplace
under `/plugin`; it is off by default.

Then start a new session and confirm the installed version: `claude plugin list` shows it as the
`Version` of `anomaly@anomaly-local`. `anomaly --version` prints the running version too.

On the first start of a new version the session-start hook shows one upgrade notice: what changed since the last
version it saw and how many problems `anomaly doctor` finds on this install. Run `anomaly doctor` at any time to check
the install (version, `python`, home folder, profile keys); it only reports and never edits a file. A custom `home`
option reaches skills through an export by the hook ([ADR-0071](docs/adr/0071-session-start-hook-exports-anomaly-home.md)).
See [doctor](docs/reference.md#doctor) and [The weekly nudge](docs/reference.md#the-weekly-nudge) for the lines and the rules.

To install a tagged release, add the marketplace pinned to the tag with `claude plugin marketplace add Kurkulya/anomaly-plugin@<tag>`, then install as above. Releases are signed git tags, the first is `v0.1.0`, and [CHANGELOG.md](CHANGELOG.md) lists what each one changed. CI signs each new release tag with a release-only key, and `.github/allowed_signers` holds the public half of every key that signed a release; to check one, run `git -c gpg.ssh.allowedSignersFile=.github/allowed_signers tag -v <tag>`.

To roll back to a release, for example `v0.1.0`, swap the marketplace for one pinned to the tag:

```
claude plugin uninstall anomaly@anomaly-local --keep-data
claude plugin marketplace remove anomaly-local
claude plugin marketplace add Kurkulya/anomaly-plugin@v0.1.0
claude plugin install anomaly@anomaly-local
```

The roll back keeps the plugin data folder through `--keep-data` and never touches your home folder, so metrics, anomalies and the profile stay. Start a new session and check that `claude plugin list` shows `0.1.0`. To leave the pin, run the same four lines with `Kurkulya/anomaly-plugin` and no tag.

The [setup guide](docs/setup.md) walks through install, Python, the sandbox note for the home folder, the profile and the pipeline flow.

## What's inside

### Feedback loop

| Skill | What it does |
|---|---|
| `anomaly:measure` | Turns session transcripts into numbers (tokens, active time, friction, tools) on hosts with a transcript importer (`claude`), at no model cost. |
| `anomaly:observe` | Looks back over a session and records **anomalies**: things that went wrong, and wins worth keeping. |
| `anomaly:calibrate` | The weekly review. Ranks the backlog, fixes one batch, records the batch as one experiment. |
| `anomaly:assess` | Judges a new link, text or opinion against the recorded evidence, and keeps the verdict as an idea. |
| `anomaly:setup` | Fills your profile: it shows an overview of the nine required keys with guesses read from the repo, then you accept all, go one by one with a key card for each key, or name a key. It then offers the optional keys, then ends with suggested CLAUDE.md lines for you to paste. It never writes CLAUDE.md. |

On Claude Code, five hooks (`plugins/anomaly/hooks/hooks.json`) run without a model. The **weekly nudge** tells you in the first session of the week when the backlog needs you, and while records could not be rebuilt (and injects `anomaly session: <uuid>` on `startup|resume|clear|compact`). The **measure run** refreshes the metrics in the background at the start and the resume of a session. The **backfill run** starts with it, neither waits for the other, and rebuilds the records that a sandboxed command could not write. The **subagent Bash check** stops a subagent from writing files through the shell. The **session-name hook** sets the name of a pipeline session in your session list (for example `<unit> · interview`); see The session-name hook in [docs/reference.md](docs/reference.md).

An experiment can name the metric **active minutes per merged ticket**: a session's active minutes
divided by the distinct merged tickets of the work-unit build lines that the session wrote. A
ticket built twice in one session counts once, and a light-path build line in a unit with no ticket
numbers counts as one. A ticket built in two sessions counts once in each session. A session with
no merged ticket is left out, not counted as 0.

### Pipeline

One **work unit** (a feature, kept in `.anomaly/<work-unit>/`) goes through these stages:

| Stage | Skill | What it does |
|---|---|---|
| 1 | `/anomaly:interview` | Turns an idea into settled decisions by asking you in rounds. |
| 2 | `/anomaly:explore` | Only when the answer is found by trying: you and one implementer loop on a throwaway branch until you say "settled". |
| 3 | `/anomaly:specify` | Writes the stories and their acceptance criteria. |
| 4 | `/anomaly:slice` | Cuts the stories into tickets. Each ticket says what it covers and what blocks it. |
| 5 | `anomaly:conduct` | Runs the tickets in waves through `build`, on one integration branch. When `host nested_subagents = true`, each ticket is built by a **build runner** (`anomaly:runner`), so the conduct window holds only short summaries; otherwise `conduct` builds tickets inline. After ship it runs `observe` by itself, unless you set `observe_offer` to `ask`. |
| 5 | `anomaly:build` | Takes one ticket through the steps its ACs need (a red acceptance test for behaviour, a screenshot check or a measurement otherwise; a docs AC is checked by review) to a reviewed, verified merge. |
| 6 | `anomaly:ship` | Opens the merge request as a draft and takes it to ready. |

Two skills help at every stage. `anomaly:review` sends the diff or the plan to the reviewer
agents (code, feature, security, plan) and returns their findings. `anomaly:diagnose` finds a
bug's root cause, leaves a ready ticket for `build` and asks "build it here?". The read-only `anomaly:stress` agent
argues against a draft recommendation under one **stress lens**: redteam, premortem or blindspots.

You start explore, specify and slice by typing them; they are not in the skill list. Interview is in the list, and you or the model can start it. `build`,
`conduct` and `ship` act only when you ask for them.

### Audits

| Skill | What it does |
|---|---|
| `anomaly:architecture` | Audits a repo in 7 areas against 6 principles, with a score and a lock for each area. |
| `anomaly:research` | Compares options or vendors in a decision matrix. Every claim has a source and a label. |
| `anomaly:decide` | Recommends one option for a choice: research, a draft, stress lenses against it, a claim check and a "what changed" table. Light mode or full mode. |
| `anomaly:tests` | Finds tests you can cut, on any stack. Each cut is proven by a deliberate break. Changes no code. |

## Quick start

**Feedback loop**

1. Work as usual for a few sessions.
2. Run `anomaly measure` (or say "measure" on hosts with a transcript importer) to get fresh numbers.
3. At the end of a session, say "retro". `observe` records the anomalies.
4. Once a week, say "calibrate". The nudge reminds you.

**Pipeline**

1. Type `/anomaly:interview` and describe the idea.
2. Type the command the interview offers: `/anomaly:explore` when the answer is found by trying,
   else `/anomaly:specify`. After explore, type `/anomaly:specify`. Then type `/anomaly:slice`.
   Slice ends by naming the next step: `/anomaly:conduct` for two or more tickets,
   `/anomaly:build` for one. It can start that step in a new session when you say yes.
3. Ask your AI host to conduct the work unit. Each ticket gets built and reviewed.
4. Ask your AI host to ship it.

## Configuration

Runtime path, host, and session discovery live in `plugins/anomaly/anomaly_loop/paths.py` (full precedence and defaults in [Configuration](docs/reference.md#configuration)):

- **`home`** (`--home` / `ANOMALY_HOME`): durable data folder (anomalies, metrics, your profile). Put it under git if you want history.
- **`data`** (`--data` / `ANOMALY_DATA`): throwaway state folder; defaults to an OS cache folder outside `home`.
- **`host`** (`--host` / `ANOMALY_HOST`): active AI runtime (`claude`, `antigravity`, `codex`, `cursor`, `generic`), distinct from an **adapter** (a `ports.py` tool value).
- **`session`** (`--session` / `ANOMALY_SESSION_ID`): current session identifier.
- **Profile**: `<home>/profile.md` holds the facts about your environment: tracker, ticket key,
  branch pattern, merge request tool, models (`models.<host>:`, with bare `models:` aliasing `models.claude:`). Copy [the template](plugins/anomaly/templates/profile.md) and fill it in. Without a profile the skills still run and say which keys are missing.
- **Repo override**: `<home>/repos/<repo>.md` sets one repository's commands and adapters (`mr_tool: gh`) over the profile.
- **User stops**: a `user_stops:` key in the profile or a repo override sets which stops ask you
  (`ask`) and which the pipeline answers for you (`auto`). One of them, `outward_confirm`, asks
  before the first push of a unit, `mr put` and `mr ready`. The names and their defaults are in
  [User stops](docs/reference.md#user-stops).
- **MR size budget**: an `mr_lines:` key, in the profile only, sets how many changed lines one
  merge request should hold. Above it slice proposes a split, and conduct's MR size line adds
  `over budget`. See MR size budget in [Ports and the repo layer](docs/reference.md#ports-and-the-repo-layer).

The core plugin holds no environment facts. Your own tools and names come in only through the
profile and the repo override files.

## Documentation

- [docs/setup.md](docs/setup.md): the setup guide for a new user.
- [docs/reference.md](docs/reference.md): the full reference of commands, file
  formats and rules; it summarises each skill and links its SKILL.md.
- [CONTEXT.md](CONTEXT.md): the glossary.
- [docs/adr/](docs/adr/): why each decision was made.
- [plugins/anomaly/docs/formats.md](plugins/anomaly/docs/formats.md): the shapes of stories,
  tickets and the other planning files.

## Development

```
cd plugins/anomaly
python -m unittest discover
```
