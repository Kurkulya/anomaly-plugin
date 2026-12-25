# 01: Save a plan

Spec: `specs/firings/spec.md`
Covers: AC-1, AC-2
Blocked by: none
Status: done
Tests: integration

**What to build:** the potter keeps the plan of a week in a file.

## Acceptance criteria (copied from the spec)

### Reading the piece list

- [x] AC-1: The reading of the piece list moves out of `kiln/plan.py` into a new `kiln/pieces.py`. `kiln plan FILE` prints the same bytes as before the move; characterization checks pin them.

### Saving a plan

- [x] AC-2: `kiln plan FILE --save PLAN` prints the plan and also writes it to PLAN, one line for each firing, coolest first. A file that is already at PLAN is replaced.

## Not in this ticket

- The hours of a firing; ticket 02 owns them.
- Reading a saved plan; ticket 02 owns it.
- The format of the piece list; it stays as it is.

## Decisions

- `kiln/pieces.py` reads the list, and `kiln/plan.py` groups and saves the firings.
- A line of a saved plan holds the temperature in C, the hold in minutes and the pieces, separated by tabs.
