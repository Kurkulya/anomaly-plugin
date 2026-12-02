# ADR-0058: The CLI writes the profile one key at a time

Status: Proposed · Date: 2026-12-01 · Owner: VK · Revisit-by: 2027-03-01

Decision: a new CLI command `profile set <key> '<value>'` writes one key of `<home>/profile.md`. On first use it creates the file from the plugin's template; it keeps the comments, refuses an unknown key and a value the loader would read as missing, and keeps the `ticket_key` regex check. A new `anomaly:setup` skill walks the user through the keys and calls it once per answer. The plugin never writes the user's CLAUDE.md; setup prints suggested lines for the user to paste.
Why: today users copy the template by hand and only `ticket_key` is checked, so a new user meets missing-key notices with no guided way out. One writer in code checks each value and keeps the file shape, the same way the CLI owns every other record.
Revisit: when the profile format changes (for example per-host keys from ADR-0055), or 2027-03-01.

## Context

At commit `52982409`, no CLI command writes `profile.md` (`plugins/anomaly/anomaly_loop/cli.py:30-58`). The reference tells users to copy `plugins/anomaly/templates/profile.md` by hand. `load` treats a blank or `<placeholder>` value as missing (`plugins/anomaly/anomaly_loop/profile.py:29-36`), and only `ticket_key` is validated (`profile.py:74-77`). Commands print `profile: <path>; missing keys: …` (`profile.py:104-117`). ADR-0007:38 says the plugin never edits settings; no rule covered CLAUDE.md.

## Decision

- `profile set <key> '<value>'`: one key per call, file created from the template on first use, comments kept.
- Exit 2 with the reason for a key outside `PROFILE_KEYS` and `OPTIONAL_KEYS`, a missing-looking value, an invalid `ticket_key` regex, a `prompt_excerpts` value other than `on` or `off`, a value the `ports` checks refuse (`mr_lines`, `models`, `user_stops`), or a value line that is `---` or starts with `#`.
- The missing-keys line names `/anomaly:setup`.
- Setup prints suggested CLAUDE.md lines; it never writes CLAUDE.md.

## Why

A code writer is testable and keeps the file valid; a skill that writes the file with the Write tool would depend on the model keeping the frontmatter shape. Printing the CLAUDE.md lines keeps the plugin's rule of never writing user config.

## Alternatives rejected

- The skill writes `profile.md` with the Write tool: no check of values, shape kept only by the model.
- `profile init` copies the template and the user edits by hand: no guidance per key.
- Setup appends to the user's CLAUDE.md after a yes: a new kind of write into user config.

## Accepted risks

- [ ] A new CLI command with its tests is the biggest item of its unit — owner: VK, revisit 2027-03-01
- [ ] A user who skips the paste keeps a plugin that the model does not reach for — owner: VK, revisit 2027-03-01

## Revisit

When ADR-0055 per-host profile keys land, when users ask for setup to write CLAUDE.md, or 2027-03-01.

## Sources

Commit `52982409` (code facts); `.anomaly/plugin-hardening/decisions.md` D-27 to D-32, D-44.
