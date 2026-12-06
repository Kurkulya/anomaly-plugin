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
