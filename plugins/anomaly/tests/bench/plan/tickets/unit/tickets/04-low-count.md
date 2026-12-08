# 04: Low stock at 3 or fewer
Status: ready-for-agent
Blocked by: none
Covers: AC-4, AC-5
Tests: unit for AC-4
Key: no-ticket
Model: implement_wide

What to build: `low_items` counts an item as low when 3 or fewer are left (it was 2),
and it returns the names in alphabetical order.
Touches: pantry/stock.py (`LOW_COUNT`, `low_items`)
Restates: README.md

- [ ] AC-4: `low_items` returns the names that have 3 or fewer left.
- [ ] AC-5: `low_items` returns the names in alphabetical order.
Decisions:
- D-4: An item is low when 3 or fewer are left (it was 2). Why: a week of use needs 3. Source: user, 2026-11-02
