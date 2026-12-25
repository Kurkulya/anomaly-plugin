# ADR-0001: Standard library only

Status: Accepted · Date: 2026-03-02 · Owner: maintainer

## Context

The command runs on an old laptop in the honey shed, often with no network.

## Decision

- The command uses the standard library only.

## Why

It must run from a copy of the folder, with nothing to install.

## Consequences

- `argparse` reads the command line.
