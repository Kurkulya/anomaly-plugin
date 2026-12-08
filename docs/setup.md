# Setup guide

This guide takes a new user from install to the first pipeline run. The README has the short
version; [docs/reference.md](reference.md) has the full reference.

## Install

Add the marketplace and install the plugin:

```
claude plugin marketplace add Kurkulya/anomaly-plugin
claude plugin install anomaly@anomaly-local
```

Then run `/reload-plugins` in a session, or start a new session. The skill list shows the `anomaly:*` skills, except explore, specify and slice: you start those by typing them.

## Python

A marketplace install needs `python` 3.13 on the PATH under that name (ADR-0064); claude.ai and Cowork do not install the plugin. The plugin uses only the standard library, so there is nothing to install. It also needs git 2.31 or later.

## The sandbox and the home folder

The `home` folder holds your durable data: anomalies, metrics and the profile. The default is in the `home` row of the [Configuration](reference.md#configuration) table of the reference.

On macOS, Linux and WSL2, a sandboxed Bash command cannot write outside the working directory, so the first write to the home folder fails with `EPERM`, for example `profile set` during `/anomaly:setup` or `worklog add`.

Fix it by adding the home folder to the `sandbox.filesystem.allowWrite` setting in your user settings file `~/.claude/settings.json`, which grants sandboxed Bash commands write access to paths outside the working directory. The project files `.claude/settings.json` and `.claude/settings.local.json` also work.

```json
{"sandbox": {"filesystem": {"allowWrite": ["<home>"]}}}
```

Each entry is a string in an array. An absolute path is used as it is, and a path that starts with `~` is relative to your home directory. On Linux and WSL2, an entry for a path that does not exist yet has no effect, so create the folder first.

Arrays from several settings scopes are merged: Claude Code combines the paths instead of replacing one scope's array with another's.

Without that entry the plugin still works. A record write to home or the data folder that the sandbox denies (`worklog add`, `lens tally add`, `lens tally sum`, `observe apply`) prints a `saved later: <kind> <record>` line and exits 0: it is no failure, and the command is never run again outside the sandbox. `measure` prints `measure: skipped, home is read-only; the session-start hook measures`. Any other denied write to home (for example `assess record`, `calibrate`, `profile set`) prints one line, `run in your own terminal: cd <current folder> && <command>`: run that line yourself once. On native Windows there is no sandbox, so a denied write there is an `anomaly:` error with exit 2. The work-unit rows and observe batches that a sandboxed call could not write are rebuilt from the session transcripts by `backfill` at the next session start (see [backfill](reference.md#backfill)). `/anomaly:setup` and `/anomaly:conduct` also run `preflight`, which prints what the sandbox allows in the repo (see [preflight](reference.md#preflight)).

On native Windows, Claude Code runs commands unsandboxed, so this block does not show there.

If you set the plugin `home` option to a custom folder, Claude Code gives it only to hooks. The session-start hook exports it as `ANOMALY_HOME` for later Bash calls, so skills use the same folder; the `home` row of the [Configuration](reference.md#configuration) table and [ADR-0071](adr/0071-session-start-hook-exports-anomaly-home.md) say when it does not. After an update, the first session shows an upgrade notice, and [`anomaly doctor`](reference.md#doctor) checks the install on demand.

## The profile and `/anomaly:setup`

The profile is `<home>/profile.md`. It holds the facts about your environment: tracker, ticket key, branch pattern, merge request tool and models. [The template](../plugins/anomaly/templates/profile.md) explains each key in one line; `anomaly profile explain <key>` prints the full key card (see [profile explain](reference.md#profile-explain)).

Run `/anomaly:setup` to fill it. The skill first shows an overview of the nine required keys: what each key does, its current value, and a suggestion read from the repo. Then you reply `accept all`, `one by one` or a key name. In one by one, it shows a key card (what the key is, who uses it, what a skip keeps) before each question. A skip of a required port key saves `none`, which keeps the core default; a skip of `glossary_file` or `ticket_key` saves its default value. Then it lists the optional keys and lets you pick which to set.

`/anomaly:setup` reads the home folder by the precedence and default in the [Configuration](reference.md#configuration) table of the reference (or `--home` / the `home: placeholder unfilled, using <home>` notice when `--home` is passed).

At the end it prints suggested CLAUDE.md lines (or AGENTS.md lines) for you to paste. It never writes CLAUDE.md or AGENTS.md itself.

Without a profile every skill still runs and says which keys are missing.

## The pipeline flow

Feature work goes through these skills in order: `/anomaly:interview`, `/anomaly:specify`, `/anomaly:slice`, `anomaly:conduct`, `anomaly:ship`. Add `/anomaly:explore` after the interview when the answer is found by trying.

Bugs go to `anomaly:diagnose` first, then to `anomaly:build`.

## Suggested CLAUDE.md lines

`/anomaly:setup` prints a short block of lines that make the pipeline the default way of working. Paste them into your CLAUDE.md. They say two things:

```
Feature work goes interview, specify, slice, conduct, ship.
Bugs go diagnose, then build.
```

The wording is the skill's: [skills/setup/SKILL.md](../plugins/anomaly/skills/setup/SKILL.md) owns the lines, so what it prints can differ from this block.

A user who skips the paste keeps a plugin that Claude does not reach for.

## Update, pin or roll back

To update:

```
claude plugin marketplace update anomaly-local
claude plugin update anomaly@anomaly-local
```

The installed version is the `version` field of `plugin.json`, so an update brings new commits
from `main` only after a release raises that field. Or turn on auto-update for this marketplace
under `/plugin`; it is off by default. Then start a new session: `claude plugin list` shows the
`Version` of `anomaly@anomaly-local`, and `anomaly --version` prints the running version.

On the first start of a new version the session-start hook shows one upgrade notice: what changed
since the last version it saw and how many problems `anomaly doctor` finds on this install. Run
`anomaly doctor` at any time to check the install (version, `python`, home folder, profile keys);
it only reports and never edits a file. See [doctor](reference.md#doctor).

To install a tagged release, add the marketplace pinned to the tag with
`claude plugin marketplace add Kurkulya/anomaly-plugin@<tag>`, then install as above. Releases
are signed git tags, the first is `v0.1.0`, and [CHANGELOG.md](../CHANGELOG.md) lists what each
one changed. CI signs each new release tag with a release-only key, and `.github/allowed_signers`
holds the public half of every key that signed a release; to check one, run
`git -c gpg.ssh.allowedSignersFile=.github/allowed_signers tag -v <tag>`.

To roll back to a release, for example `v0.1.0`, swap the marketplace for one pinned to the tag:

```
claude plugin uninstall anomaly@anomaly-local --keep-data
claude plugin marketplace remove anomaly-local
claude plugin marketplace add Kurkulya/anomaly-plugin@v0.1.0
claude plugin install anomaly@anomaly-local
```

The roll back keeps the plugin data folder through `--keep-data` and never touches your home
folder, so metrics, anomalies and the profile stay. Start a new session and check that
`claude plugin list` shows `0.1.0`. To leave the pin, run the same four lines with
`Kurkulya/anomaly-plugin` and no tag.
