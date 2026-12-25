# ADR-0007: Dates are checked

Status: Accepted · Date: 2026-04-06 · Owner: maintainer

## Context

A listing is sorted by date, so a wrong date puts a visit in the wrong place.

## Decision

- `add` passes every date through `check_date` before it writes.
- `check_date` refuses text that is not a date.
- `check_date` refuses a date in the future.

## Why

A visit is logged after it happened, and a wrong year is a common slip.

## Consequences

- A refused date writes nothing.
