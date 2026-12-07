# ADR-0072: A one-time upgrade notice from a version table, and a `doctor` command apart from `preflight`

Status: Proposed · Date: 2026-12-07 · Owner: VK · Revisit-by: 2027-03-07

Decision: the Claude session-start hook shows one upgrade notice on the first start of a new version: the changes since the last seen version, read from a table in core code with one entry per version, then the count of problems `doctor` would find, then one sentence per hook-only finding. A new `doctor` command checks install health (version, `python`, home, profile keys) and only reports; it never repeats the `preflight` checks. Records that v0.2.0 skills wrote to the default home are named in the notice once and never merged.
Why: v0.2.0 removed commands, a skill and a port, and split custom homes and data folders, with no message at update time; stale profile keys are silently ignored. Removed commands can only be named from a list, and stale keys or a split home can only be found by checking. The CHANGELOG is at the repo root, outside the installed plugin folder (`.claude-plugin/marketplace.json` sets the source to `./plugins/anomaly`), so the hook cannot read it.
Revisit: when the table and the CHANGELOG drift in a release; when Claude Code gives Bash calls the plugin variables (hook-only checks could move into `doctor`); or 2027-03-07.

## Context

At `b77a63d8`, no code reads the installed version and no last seen version is stored; no `doctor`, `status` or `version` command exists (`plugins/anomaly/anomaly_loop/cli.py`). The `nudge` hook shows its line to the user as a `systemMessage` and keeps a week marker in the data folder (`plugins/anomaly/anomaly_loop/nudge.py`). `preflight` builds the sandbox fence card that agent briefs carry, and always exits 0 (`plugins/anomaly/anomaly_loop/preflight.py`). Only hook processes see `CLAUDE_PLUGIN_OPTION_HOME` and `CLAUDE_PLUGIN_DATA`.

## Decision

- `VERSION` is a core constant, kept equal to `plugin.json` by the ADR-0068 version test; `anomaly --version` prints it.
- The last seen version is a marker in the data folder, beside the nudge week marker. No marker with a home `profile.md` means an upgrade from an unknown version ("since 0.1.0"); no marker and no `profile.md` means a fresh install, which prints nothing. A rollback prints nothing.
- The notice rides on the existing `nudge` hook as part of its one `systemMessage`; hosts with no hooks get no notice.
- A test fails when a table version has no CHANGELOG section, or `VERSION` has no table entry.
- `doctor` prints `ok:`, `fix:` and `not checked:` lines, exits 1 on any `fix:`, writes nothing, and names `preflight` in its help. Hook-only findings (home split, old plugin data folder, stray records in the default home) appear only as notice sentences, because `doctor` in a Bash call cannot see them.
- Stray records in the default home are named once and never merged.

## Why

- One owner per question: `preflight` says what an agent may do here, `doctor` says whether the install is healthy; `preflight` output goes into agent briefs, so extra lines there cost tokens on every run.
- The marker is throwaway state (ADR-0001): losing it shows the notice once more. Home is committed to git and may be shared across machines on different versions.
- A merge of two homes is code and tests for a path that runs once, for a short window (v0.2.0 from 2026-12-06) and few custom-home users; ADR-0070 used the same rule for the data folder.

## Alternatives rejected

- A notice with the changes only, or the problems only: a v0.1.0 user needs both.
- `doctor` that also runs `preflight`, or the checks added to `preflight`: two owners for one question, and longer agent briefs.
- The hook saves its findings for `doctor` to read: under the sandbox Bash calls cannot read the data folder, and home is the very thing that may be split.
- The marker in home: commits and cross-machine flips.
- A merge command for stray home records.

## Accepted risks

- [ ] The version table is a second copy of the CHANGELOG's changes; the test checks only that each version has a section, not the text. Owner: VK · revisit 2027-03-07.
- [ ] A notice with every finding is a long line (about 60 words). Owner: VK · revisit 2027-03-07.
- [ ] `doctor` catches a missing or old `python` only when run through `python3`, since `bin/anomaly` itself needs `python`; no version check is added inside `bin/anomaly`. Owner: VK · revisit 2027-03-07.
- [ ] Stray records in the default home stay uncounted unless the user moves them by hand. Owner: VK · revisit 2027-03-07.

## Revisit

When the table and the CHANGELOG drift, when Bash calls get the plugin variables, or 2027-03-07.

## Sources

`b77a63d8` (main at specify); ADR-0001, ADR-0055, ADR-0061, ADR-0064, ADR-0068, ADR-0070 (draft, unit `session-names`); unit `smooth-upgrade` decisions D-1 to D-34.
