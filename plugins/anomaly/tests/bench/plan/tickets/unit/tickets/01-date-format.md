# 01: One date format
Status: ready-for-agent
Blocked by: none
Covers: AC-1
Tests: unit
Key: no-ticket
Model: implement

What to build: a function `format_date` that prints a date as `YYYY-MM-DD`, and exports it from the package.
Touches: pantry/dates.py (new), pantry/__init__.py (re-export `format_date`)

- [ ] AC-1: `format_date` returns a date as `YYYY-MM-DD`.
Decisions:
- D-1: Dates print as `YYYY-MM-DD`. Why: they sort as text. Source: user, 2026-11-02
