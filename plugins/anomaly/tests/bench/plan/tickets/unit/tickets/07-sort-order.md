# 07: Rows by oldest expiry
Status: ready-for-agent
Blocked by: none
Covers: AC-8, AC-12
Tests: unit
Key: no-ticket
Model: implement

What to build: `sort_key` puts the row with the oldest expiry first (rows were sorted by name);
`sort_rows` returns the rows in that order, and rows with the same expiry in the order of their names.
Touches: pantry/sorting.py (`sort_key`, `sort_rows` new)
Restates: docs/rules.md

- [ ] AC-8: `sort_key` puts the row with the oldest expiry first.
- [ ] AC-12: `sort_rows` lists rows with the same expiry in the order of their names.
Decisions:
- D-7: Rows are listed by oldest expiry first (they were listed by name). Why: the oldest is used first. Source: user, 2026-11-03
- D-16: Rows with the same expiry are listed by name. Why: two reports then list the rows in the same order. Source: user, 2026-11-03

Amended 2026-11-03: a row with no expiry date comes last — user, 2026-11-03
