# ADR-0001: The expiry window is 3 days
Status: draft

- Decision: An item counts as expiring soon when it has 0 to 3 days left.
- Why: Three days is long enough to plan a meal; the counts in `scratch/window-probe.txt` show one month of use.
- Revisit: when the pantry is shared by more than one household.

## Context
The first draft of the list used a window of 7 days.
Most items then looked urgent, and the list stopped helping.
A shorter window keeps the list short enough to read at a glance.
The constant `SOON_DAYS` in `pantry/expiry.py` holds the window, and `is_soon` reads it.
