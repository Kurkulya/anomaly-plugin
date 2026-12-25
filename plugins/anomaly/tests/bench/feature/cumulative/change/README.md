# kiln

A command that plans the firings of a small pottery workshop.

## Use

Run it from the project root:

```
python -m kiln plan FILE
python -m kiln plan FILE --save PLAN
```

FILE is a piece list, one piece on a line: `piece,temperature,hold`, the temperature in C and the hold in minutes,
such as `cup,1000,30`. Blank lines are skipped.

`plan` puts the pieces of one temperature into one firing, held for the longest hold of its pieces. It prints one
line for each firing, coolest first, with the pieces in the order of the list: `1000 C, hold 30 min: bowl, cup`.
`--save PLAN` also writes the plan to PLAN, one line for each firing. A file that is already at PLAN is replaced.
The command does not say how long a firing takes; read that from the table on the kiln door.
A line that cannot be read, or a file that cannot be opened, ends the command with a message on standard error
and exit code 2.

## Checks

Run `python -m unittest discover -s checks -p "check_*.py"` from the project root.
