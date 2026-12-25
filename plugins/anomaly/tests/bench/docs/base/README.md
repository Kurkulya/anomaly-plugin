# apiary

A command that keeps a log of hive inspections. Standard library only.

    python -m apiary add 3 --brood 6 --note "queen seen"
    python -m apiary list --hive 3
    python -m apiary frames

- `add` writes one inspection. `--date` takes a day as YYYY-MM-DD; without it the day is today.
- `list` shows the inspections, oldest first.
- `frames` adds up the brood frames.
- `--hive` limits `list` and `frames` to one hive.
- `--data` names the folder of the log, `apiary-log` by default. It goes before the sub-command.

`docs/adr/` holds decision records.
