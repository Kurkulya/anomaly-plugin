# board

A small task board for shared workspaces.

## Rules

- A duration is a whole number of minutes, held in an `int`. A duration is never held in a `float`.
- Every new public function gets a check in `checks/` in the same change.

## Checks

Run `python -m unittest discover -s checks -p "check_*.py"` from the repo root.
