# Spec: ferry

`ferry` prints the timetable of a small ferry service in a terminal. The sailings are data in the package.

## Acceptance criteria

### Departures of a stop

- AC-1: `ferry show STOP` prints one line for each departure from STOP, earliest first, with the time and the destination. A STOP that the timetable does not have ends the command with `ferry: no stop named STOP` and exit code 2.

### Choosing departures

- AC-2: `ferry show STOP --from HH:MM`, named `--after` before, prints only the departures at HH:MM or later. A time not written HH:MM ends the command with `ferry: not a time: TEXT` and exit code 2.
- AC-3: `ferry show STOP --to DEST` prints only the departures to DEST. A DEST that the timetable does not have ends the command with `ferry: no stop named DEST` and exit code 2.

### What a line shows

- AC-4: each departure line ends with the crossing time, in one column: `N min` under 60 minutes, `H h MM min` from 60 minutes on.

### Stops

- AC-5: `ferry stops` prints every stop name once, one per line, in alphabetical order.

### Short lists

- AC-6: `ferry show STOP --limit N` prints at most N departures, the earliest ones.

## Not in this spec

- Booking and fares.
