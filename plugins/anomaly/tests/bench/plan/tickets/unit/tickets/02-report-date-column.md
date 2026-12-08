# 02: Date in each report row
Status: ready-for-agent
Blocked by: none
Covers: AC-2
Tests: unit
Key: no-ticket
Model: implement

What to build: each report row ends with its expiry date, written with `format_date` from `pantry/dates.py` (ticket 01).
Touches: pantry/report.py (`format_row` gets a date column)

- [ ] AC-2: A report row ends with the expiry date.
Decisions:
- D-2: A report row ends with the expiry date. Why: the name is the first thing the eye looks for. Source: user, 2026-11-02
