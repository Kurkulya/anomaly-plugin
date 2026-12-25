# 02: Time a plan

Spec: `specs/firings/spec.md`
Covers: AC-3, AC-4
Blocked by: 01
Status: done
Tests: integration

**What to build:** the potter sees how long each firing of a plan takes.

## Acceptance criteria (copied from the spec)

### Hours of a plan

- [x] AC-3: `kiln time PLAN` prints one line for each firing of PLAN, in the order of PLAN: `Firing N: H h`, with one decimal. The hours are the heating, 100 C an hour from 0 C, and the hold.

### A plan that cannot be read

- [x] AC-4: A PLAN that is missing, or that has a line that is not a firing, ends `kiln time` with a message on standard error and exit code 2.

## Not in this ticket

- AC-1 and AC-2, built by ticket 01.

## Decisions

- A line of a plan holds the temperature in C, the hold in hours and the pieces, separated by tabs.
