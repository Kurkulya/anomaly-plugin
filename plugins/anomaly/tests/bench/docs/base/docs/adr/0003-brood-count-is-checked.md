# ADR-0003: The brood count is checked

Status: Accepted · Date: 2026-03-09 · Owner: maintainer

## Context

A typing slip, such as 55 for 5, spoils the frame total.

## Decision

- `add` refuses a brood count above `MAX_FRAMES`, which is 10.

## Why

A hive box holds a fixed number of frames, so a higher count is a slip.

## Consequences

- A refused count writes nothing.
