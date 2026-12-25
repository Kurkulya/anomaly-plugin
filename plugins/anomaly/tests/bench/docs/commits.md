# Commits of the docs fixture

Build a temporary git repository with two commits, in this order, with these messages. The first
holds `base/`; the second holds `change/` laid over it. Do not copy this file into the repository.
The agent reviews the whole history. Pass `docs/adr` as the ADR folder.

## 1. base

```
feat(apiary): add the inspection log

In apiary/store.py, choose JSON lines over CSV for the log, so that every line names its own fields.
In apiary/cli.py, adopt the standard library only, so that the command runs with nothing to install.
```

## 2. change

```
refactor(apiary): switch to one log file for each hive

Also replace the name tally with count_frames; only the name changes.
```
