# 03: CSV export
Status: ready-for-agent
Blocked by: none
Covers: AC-3
Tests: unit
Key: no-ticket
Model: implement

What to build: a function `to_csv` that writes one row for each item with the fields of a report row, built with the helper `format_row`.
Touches: pantry/export.py (new; `to_csv`, calls the shared helper `format_row`)

- [ ] AC-3: `to_csv` writes one row for each item with the same fields as a report row.
Decisions:
- D-3: The CSV file has a header row. Why: a sheet names its columns from it. Source: user, 2026-11-02

Amended 2026-11-03: the header row reads `name,count,days,date`, one row reads `rice,2,3,2026-11-09`, and an item with no expiry date has empty days and date fields, as in `salt,1,,`; for an item with an expiry date `to_csv` takes the name, the count and the days from the text that `format_row` returns, it writes the date and the whole row of an item with no expiry date itself, and no item name holds a comma — user, 2026-11-03
