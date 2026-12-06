# Changelog

Each release is a signed git tag `vX.Y.Z`, and the same number is the `version` in
`plugins/anomaly/.claude-plugin/plugin.json`. The numbers follow semantic versioning: while the
first number is 0, a minor step (0.1 → 0.2) may change commands, file formats or skills in a way
that needs action from you. The README says how to pin a release and how to roll back to one.

## v0.1.0 — 2026-12-06

First tagged release: `main` as it was before the `feat/ai-independent-core` merge.

- Feedback loop skills: measure, observe, calibrate, assess.
- Pipeline skills: explore, interview, specify, slice, conduct, pilot, build, review, ship,
  diagnose, setup, and the audit skills (architecture, tests, research, decide).
- Python CLI `anomaly.py`, standard library only, Python 3.13 or later.
- CI runs the test suite on Python 3.13 and 3.14 on every push and pull request.
