# 07: Rows by oldest expiry
Status: ready-for-agent
Blocked by: none
Covers: AC-8
Tests: unit
Key: no-ticket
Model: implement

What to build: `sort_key` puts the row with the oldest expiry first (rows were sorted by name).
Touches: pantry/sorting.py (`sort_key`)
Restates: docs/rules.md

- [ ] AC-8: `sort_key` puts the row with the oldest expiry first.
Decisions:
- D-7: Rows are listed by oldest expiry first (they were listed by name). Why: the oldest is used first. Source: user, 2026-11-03
