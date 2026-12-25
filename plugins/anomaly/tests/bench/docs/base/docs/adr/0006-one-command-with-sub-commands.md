# ADR-0006: One command with sub-commands

Status: Accepted · Date: 2026-03-30 · Owner: maintainer

## Context

Adding, listing and counting are separate jobs on the same inspections.

## Decision

- The command has the sub-commands `add`, `list` and `frames`.
- Every sub-command is declared in `apiary/commands.py`.

## Why

One entry point is easier to remember than three scripts.

## Consequences

- `python -m apiary --help` lists the sub-commands.
