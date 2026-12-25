# Spec: firings

`kiln` plans the firings of a small pottery workshop in a terminal. A piece list names the pieces that wait for the kiln.
The potter saves the plan of a week with `kiln plan`, and `kiln time` reads that saved plan and prints the hours of each firing.

## Acceptance criteria

### Reading the piece list

- AC-1: The reading of the piece list moves out of `kiln/plan.py` into a new `kiln/pieces.py`. `kiln plan FILE` prints the same bytes as before the move; characterization checks pin them.

### Saving a plan

- AC-2: `kiln plan FILE --save PLAN` prints the plan and also writes it to PLAN, one line for each firing, coolest first. A file that is already at PLAN is replaced.

### Hours of a plan

- AC-3: `kiln time PLAN` prints one line for each firing of PLAN, in the order of PLAN: `Firing N: H h`, with one decimal. The hours are the heating, 100 C an hour from 0 C, and the hold.

### A plan that cannot be read

- AC-4: A PLAN that is missing, or that has a line that is not a firing, ends `kiln time` with a message on standard error and exit code 2.

### Pieces of a list

- AC-5: `kiln pieces FILE` prints every piece name of the list once, one per line, in alphabetical order.

## Not in this spec

- Glazes and their recipes.
- More than one kiln.
- A firing with more pieces than the kiln holds.
- The cooling after a firing.
