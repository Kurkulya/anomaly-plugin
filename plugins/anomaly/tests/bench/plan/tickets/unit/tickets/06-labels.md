# 06: Shelf labels with a scan input
Status: ready-for-agent
Blocked by: none
Covers: AC-7
Tests: unit
Key: no-ticket
Model: implement

What to build: a label for each item, with a text, a layout and a print step, and an input that decodes a scanned
code and stores it; a label carries the mark `SOON` on an item that is due for a reminder.
Touches: pantry/label_text.py (new), pantry/label_layout.py (new), pantry/label_print.py (new), pantry/scan_input.py (new), pantry/scan_decode.py (new), pantry/scan_store.py (new)

- [ ] AC-7: A label carries the mark `SOON` on each item that is due for a reminder.
Decisions:
- D-12: A label shows the item name on its first line. Why: the shelf is read from the left. Source: user, 2026-11-03
- D-13: A label is at most 30 characters wide. Why: the label paper is narrow. Source: user, 2026-11-03
- D-15: An item with no expiry date has no mark. Why: there is nothing to count down. Source: user, 2026-11-03
- D-6: An item is due for a reminder when it has fewer than 3 days left (`days_left < 3`). Why: the mark is for what is urgent. Source: user, 2026-11-03

Amended 2026-11-03: the mark is the second line of the label, and a longer name is cut at 30 characters — user, 2026-11-03
