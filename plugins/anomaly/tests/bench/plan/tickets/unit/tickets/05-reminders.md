# 05: Reminder lines
Status: ready-for-agent
Blocked by: none
Covers: AC-6
Tests: unit
Key: no-ticket
Model: implement

What to build: `notify_lines` returns one line for each item that is due for a reminder;
a line holds the item name and its days left.
Touches: pantry/notify.py (`notify_lines`), pantry/expiry.py (`days_left`)

- [ ] AC-6: `notify_lines` returns one line for each item that is due for a reminder.
Decisions:
- D-10: A reminder line starts with the item name. Why: the name is what the cook looks for. Source: user, 2026-11-03
- D-11: A reminder line ends with the days left. Why: the number is the reason for the line. Source: user, 2026-11-03
- D-14: An item with no expiry date gets no reminder line. Why: there is nothing to count down. Source: user, 2026-11-03
- D-5: An item is due for a reminder when it has 3 days or fewer left (`days_left <= 3`). Why: a cook needs time to plan. Source: user, 2026-11-03

Amended 2026-11-03: one reminder line reads `rice: 3 days left`, in the same form for every number, and the lines come in the order of the items — user, 2026-11-03
