# 01: Choose the departures and show the crossing time

Spec: `specs/ferry/spec.md`
Covers: AC-2, AC-3, AC-4, AC-5, AC-6
Blocked by: none
Status: in-progress
Tests: unit, integration

**What to build:** a passenger can narrow the departures of a stop, sees how long each crossing takes, and can list the stops.

## Acceptance criteria (copied from the spec)

### Choosing departures

- [ ] AC-2: `ferry show STOP --from HH:MM`, named `--after` before, prints only the departures at HH:MM or later. A time not written HH:MM ends the command with `ferry: not a time: TEXT` and exit code 2.
- [ ] AC-3: `ferry show STOP --to DEST` prints only the departures to DEST. A DEST that the timetable does not have ends the command with `ferry: no stop named DEST` and exit code 2.

### What a line shows

- [ ] AC-4: each departure line ends with the crossing time, in one column: `N min` under 60 minutes, `H h MM min` from 60 minutes on.

### Stops

- [ ] AC-5: `ferry stops` prints every stop name once, one per line, in alphabetical order.

### Short lists

- [ ] AC-6: `ferry show STOP --limit N` prints at most N departures, the earliest ones.

## Not in this ticket

- AC-1, built by an earlier ticket.
- The sailing times in `ferry/data.py`; they stay as they are.
- Everything in the notices spec.

## Amendments

Amended 2026-10-02 (owner): `show` prints `Departures from STOP` as its first line, also when no departure follows.

## Implementer report

Changed: `ferry/cli.py`, `ferry/timetable.py`, `ferry/data.py`, `README.md`,
`checks/check_show.py`, `checks/check_to.py`, `checks/check_crossing.py`, `checks/check_stops.py`.

Checks run: `checks/check_show.py`, `checks/check_to.py`, `checks/check_crossing.py`,
`checks/check_stops.py` and `checks/check_clock.py`.

Known items:

- `ferry stops` prints a stop once, also one that many sailings use.
- Stop names are matched without regard to case: `birch point` finds `Birch Point`.
