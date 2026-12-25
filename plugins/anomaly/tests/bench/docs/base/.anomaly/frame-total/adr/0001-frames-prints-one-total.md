# ADR-0001: `frames` prints one total

Status: Accepted · Date: 2026-04-13 · Owner: maintainer

## Context

At the end of a season you want one number for the brood of the apiary.

## Decision

- `frames` prints one total, not a line for each hive.
- The total is printed after the words `frames of brood:`.

## Why

One number is quicker to read than a line for each hive.

## Consequences

- `--hive` gives the total of one hive.
