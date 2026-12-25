# 02: Date in each report row
Status: ready-for-agent
Blocked by: none
Covers: AC-2
Tests: unit
Key: no-ticket
Model: implement

What to build: each report row ends with its expiry date.
Touches: pantry/report.py (`format_row` gets a date column)

- [ ] AC-2: A report row ends with the expiry date.
Decisions:
- D-2: A report row ends with the expiry date. Why: the date is what tells the cook what is late. Source: user, 2026-11-02
- D-1: Dates print as `YYYY-MM-DD`. Why: they sort as text. Source: user, 2026-11-02

Amended 2026-11-03: the date is written with `format_date` from `pantry/dates.py`, which ticket 01 creates — user, 2026-11-03
Amended 2026-11-03: one report row reads `rice x2 (3 days) 2026-11-09`, and the row of an item with no expiry date reads `salt x1 (no date)` — user, 2026-11-03
