# ferry

A command that prints the timetable of a small ferry service. The sailings are held in `ferry/data.py`.

## Use

Run it from the project root:

```
python -m ferry show STOP
python -m ferry show STOP --after TIME
```

Quote a stop name that has a space in it, such as `"Aster Quay"`.

`show` prints the departures from STOP, earliest first, one on a line: the time and the destination.
`--after TIME` leaves out the departures before TIME, written `HH:MM`.
An unknown stop, or a time that cannot be read, ends the command with a message on standard error.

## Checks

Run `python -m unittest discover -s checks -p "check_*.py"` from the project root.
