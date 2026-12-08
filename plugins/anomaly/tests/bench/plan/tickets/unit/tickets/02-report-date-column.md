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
- D-2: A report row ends with the expiry date. Why: the name is the first thing the eye looks for. Source: user, 2026-11-02
- D-1: Dates print as `YYYY-MM-DD`. Why: they sort as text. Source: user, 2026-11-02

Amended 2026-11-03: the date is written with `format_date` from `pantry/dates.py`, which ticket 01 creates — user, 2026-11-03
