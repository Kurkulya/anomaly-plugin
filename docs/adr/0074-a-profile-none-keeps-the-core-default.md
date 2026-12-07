# ADR-0074: A profile `none` keeps a port's core default

Status: Proposed; partly supersedes ADR-0027 (`none` "override file only") · Date: 2026-12-07 · Owner: VK · Revisit-by: 2027-03-07

Decision: in `<home>/profile.md`, the value `none` (any case) on one of the 15 port keys keeps that port's core default, as on an empty profile, and the key counts as set, so the missing-keys line does not name it. In a map key (`implementers`, `test_writers`, `conventions`), a `none` line without a stack keeps the core default for that line, and stack lines still apply. Setup saves `none` when the user skips a required port key, and the default value itself when the user skips `glossary_file` (`CONTEXT.md`) or `ticket_key` (`[A-Z][A-Z0-9]+-\d+`). The 13 other optional entries keep today's handling.
Why: an unset required key makes `assess`, `calibrate` and `measure` print `missing keys: … run /anomaly:setup` on every run (`profile.py:125-139` at `6fb8a9c4`), so a skip had no quiet end. Writing the default text of a port breaks `mr_tool`, which takes only `gh` or `glab` (`mr.py:49`, `ports.py:294`). The override file already gives `none` this meaning (ADR-0027:17).
Revisit: when a port's core default can be named as a value, or 2027-03-07.

## Context

At `origin/main` `6fb8a9c4` a profile `none` is a literal value: `resolve_ports` resets only an override `none` (`ports.py:325`), and a map key keeps a profile `none` line as its base adapter (`ports.py:218-231`, `:328-336`). `glossary_file` and `ticket_key` are not ports; their readers are `check.py:922`, `profile.py:92-94` and the skill text of interview, assess, slice, specify and conduct's docs pass. `profile set` already refuses `none` for `prompt_excerpts`, `session_names`, `default_host` (`profile.py:161-166`), `mr_lines` and `user_stops` (`ports.py:439`, `:407`).

## Decision

- Port keys: one branch in `resolve_ports`, beside the override reset, gives the port its core default.
- Map keys: a `none` line without a stack, alone or merged with override stack lines, gives the core default for that line.
- `glossary_file` and `ticket_key`: no `none`; a skip saves the default value, so no reader changes.
- Other optional entries: unchanged; setup skips them by leaving them unset, which gives no reminder.
- ADR-0027's "override file only" no longer holds for the port keys in the profile; "no adapter can be named `none`" holds in both files.

## Why

In the profile, `none` on a port key, or on a map key's line without a stack, means the same as in the override file: keep the core default. A profile stack line keeps today's handling. The port default stays live, so a later change of a core default reaches the user. For `glossary_file` and `ticket_key` the default is a plain value that works as written, and keeping `none` away from them leaves those skills untouched.

## Alternatives rejected

- Write the core default text on every skip: breaks `mr_tool` and makes `preflight` probe the first word as a tool (`preflight.py:81`).
- Leave the key unset on a skip: the reminder never stops.
- `none` for `glossary_file` and `ticket_key` too: their skill-text readers would look for a file named `none`, so several skills would change.

## Accepted risks

- [ ] Breaking: a user who wrote `none` as a real value on a port key now gets the core default. Owner: VK · revisit 2027-03-07.
- [ ] A user who skipped `glossary_file` or `ticket_key` keeps today's default if it later changes. Owner: VK · revisit 2027-03-07.
- [ ] A profile stack line such as `web: none` stays a literal value and is not a reset, unlike the override file, where `web: none` removes that entry. Owner: VK · revisit 2027-03-07.

## Revisit

When a port's core default can be named as a value, or 2027-03-07.

## Sources

ADR-0027, ADR-0058; `.anomaly/setup-explains/decisions.md` D-11, D-18, D-19 and their Amended lines (git-excluded). Implementing commits: to be added at this unit's merge.
