# 08: Version flag
Status: ready-for-agent
Blocked by: none
Covers: AC-9
Tests: unit
Key: no-ticket
Model: implement

What to build: a constant `__version__` and a `--version` flag of the command line that prints it.
Touches: pantry/__init__.py (`__version__`), pantry/cli.py (`main` handles `--version`)

- [ ] AC-9: `--version` prints the package version.
Decisions:
- D-8: The version comes from one constant in `pantry/__init__.py`. Why: one place to change. Source: user, 2026-11-03

Amended 2026-11-03: the flag prints only the value of `__version__`, which is `0.1.0`, and exits with 0 — user, 2026-11-03
