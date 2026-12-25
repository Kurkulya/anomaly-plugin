# ferry

A command that prints the timetable of a small ferry service. The sailings are held in `ferry/data.py`.

## Use

Run it from the project root:

```
python -m ferry stops
python -m ferry show STOP
python -m ferry show STOP --from TIME
python -m ferry show STOP --to DEST
```

Quote a stop name that has a space in it, such as `"Aster Quay"`.
Add `--reverse` to `show` to print the latest departure first.

## Stops

`stops` prints every stop once, in alphabetical order. Use these names for STOP and DEST.

## Departures

`show` first prints a line that names the stop, then one line for each departure, earliest first:
the time, the destination and the crossing time.
`crossing_text` in `ferry/cli.py` says how a crossing time is written.
The destination is padded to 12 characters, so the crossing times stand in one column.

## Choosing departures

`--from TIME` leaves out the departures before TIME.
`--to DEST` keeps only the departures that go to DEST.
The two options can be used together.
An unknown stop name ends the command with a message on standard error.

TIME is read by `ferry/clock.py`, which takes `9:05` as well as `09:05`.
A time it cannot read also ends the command with a message on standard error.

## Checks

Run `python -m unittest discover -s checks -p "check_*.py"` from the project root.
