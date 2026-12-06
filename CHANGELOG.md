# Changelog

Each release is a signed git tag `vX.Y.Z`, and the same number is the `version` in
`plugins/anomaly/.claude-plugin/plugin.json` and in the root `pyproject.toml`. The numbers follow
semantic versioning: while the first number is 0, a minor step (0.1 → 0.2) may change commands,
file formats or skills in a way that needs action from you. The README says how to pin a release
and how to roll back to one.

## v0.2.0 — 2026-12-06

Breaking changes (action needed):

- Removed the `worklog report` and `conduct status` subcommands. `worklog` and `conduct` stay
  commands. `anomaly progress --json --unit <name>` gives the same counts and next tickets, and the
  same cost (weighted tokens, merged, build minutes), as one JSON object; move scripts that call
  them to it.
- Removed the `upstream` command and its `upstream` port. No replacement command exists; delete any
  script that calls it, and remove `upstream_tool` and `upstream_repo` from your `profile.md` and
  repo override files.

Added:

- `bin/anomaly`, a shell launcher that runs `scripts/anomaly.py` with `python`, so the CLI can be
  called by name without the path to the script in Claude Code's Bash tool while the plugin is
  enabled.

To go back to 0.1.0, follow the rollback steps in the install section of [README.md](README.md).

## v0.1.0 — 2026-12-06

First tagged release: `main` as it was before the `feat/ai-independent-core` merge.

- Feedback loop skills: measure, observe, calibrate, assess.
- Pipeline skills: explore, interview, specify, slice, conduct, pilot, build, review, ship,
  diagnose, setup, and the audit skills (architecture, tests, research, decide).
- Python CLI `anomaly.py`, standard library only, Python 3.13 or later.
- CI runs the test suite on Python 3.13 and 3.14 on every push and pull request.
