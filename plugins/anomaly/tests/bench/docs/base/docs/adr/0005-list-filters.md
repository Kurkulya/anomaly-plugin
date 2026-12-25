# ADR-0005: Filters narrow a listing

Status: Accepted · Date: 2026-03-23 · Owner: maintainer

## Context

A season of visits is long to read.

## Decision

- `--hive` narrows a listing to one hive.
- The flag `--since` narrows a listing to the visits from one day on.

## Why

You look at one colony at a time, or at the last few weeks.

## Consequences

- A filter only reads; it changes nothing in the data folder.
