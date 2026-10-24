# ADR-0037: The pilot skill names the local settings file

Status: Proposed; partly supersedes ADR-0023 (which files may name a settings file) · Date: 2026-10-24 · Owner: VK · Revisit-by: 2027-01-24

Decision: `plugins/anomaly/skills/pilot/SKILL.md` may name `.claude/settings.local.json`, so that pilot Start can tell the user where the allow rule for `mcp__ccd_session_mgmt__clear_session` goes when `conduct next` shows `clear_rule: missing`. The settings guard in the tests skips only that one literal in the pilot skill, and only for its settings-file-name match. The plugin still edits no settings file and prints no allow rule.
Why: a notice that says only "add an allow rule" leaves the user to find the file, and the rule must sit in the repo's local settings, not the user-wide ones (the pilot skill's Risk paragraph). The guard would fail on the one sentence that says so.
Revisit: when a second skill needs to name a settings file, or 2027-01-24.

## Context

The pilot needs a permission allow rule for `mcp__ccd_session_mgmt__clear_session` in the repo's local settings for a run with no clicks (ADR-0036). `conduct next` now reports `clear_rule: missing` when that file holds no matching allow rule, and pilot Start tells the user. The settings guard (`settings_edit_hits` in `plugins/anomaly/tests/test_pipeline_files.py`) flags every plugin file outside the tests that names a settings file, prints an allow rule or, in a Markdown body, shows a tool rule such as `Bash(...)`. ADR-0023 let only `anomaly_loop/scans.py` name settings files, exempted by path, so the pilot's Start sentence failed the guard at the full verify.

## Decision

- `SETTINGS_NAMERS` in `plugins/anomaly/tests/test_pipeline_files.py` lists `anomaly_loop/scans.py` and `skills/pilot/SKILL.md`. `anomaly_loop/scans.py` skips the settings-file-name match as a whole file; in `skills/pilot/SKILL.md` only the literal `.claude/settings.local.json` is taken out of a line before that match, so any other settings file name there is still reported. The allow-rule match and the tool-rule match still apply to both.
- Pilot Start names the file and the entry to add in words; it shows no allow-rule JSON and changes no settings.
- **Partly supersedes ADR-0023**, its line that only `anomaly_loop/scans.py` names the settings files and that the guard exempts that one file by path (ADR-0023:21): the pilot skill names one too, and the guard exempts that one literal in it. The rest of ADR-0023 stands.

## Alternatives rejected

- Keep the guard as it was and leave the file unnamed: the user has to find the file, and the unit's AC for pilot Start asks it to name the file and the entry to add.
- Print the allow-rule JSON for the user to paste: the guard's allow-rule match still forbids it, and the plugin never writes the user's permissions.

## Accepted risks

- [ ] The exemption is the one literal `.claude/settings.local.json`, matched as text, so a longer path that ends in it (such as the user-wide `~/.claude/settings.local.json`) passes the guard too. Owner: VK · Revisit: 2027-01-24.

## Sources

- Commits 92d9b24 (the guard exempts the pilot skill) and 159b796 (merge of ticket 04).
- `plugins/anomaly/tests/test_pipeline_files.py:41-42` (`SETTINGS_NAMERS`), `:239` (the guarded matches), `:590` (the pilot test) and `plugins/anomaly/skills/pilot/SKILL.md:24` (Start step 2) at 159b796.
- Commit e9bf3f4 (fix round: the pilot skill's exemption narrowed to the one literal `.claude/settings.local.json`; `SETTINGS_NAMERS` at `plugins/anomaly/tests/test_pipeline_files.py:41-42`, the match at `:239`, the planted-file test at `:590`).
