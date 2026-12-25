# ADR-0002: The listing is a table

Status: Superseded by ADR-0004 · Date: 2026-03-04 · Owner: maintainer

## Context

A list of visits has the same few facts on every row.

## Decision

- `print_table` in `apiary/table.py` draws the listing as a table.

## Why

Columns are quick to compare by eye.

## Consequences

- Long notes are cut to the width of their column.
