# 10: Message for an empty stock
Status: ready-for-agent
Blocked by: none
Covers: AC-14
Tests: unit
Key: no-ticket
Model: implement

What to build: `report` shows a message when the stock is empty.
Touches: pantry/report.py (`report`)

- [ ] AC-14: `report` shows a message when the stock is empty.
Decisions:
- D-17: A report of an empty stock shows a message. Why: an empty screen looks like a fault. Source: user, 2026-11-03
