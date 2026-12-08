# 09: Names cut at 24 characters
Status: ready-for-agent
Blocked by: none
Covers: AC-10, AC-13
Tests: unit
Key: no-ticket
Model: implement_wide

What to build: `clean_name` cuts a name to 24 characters (it was 30); `is_too_long` tells whether a name is longer than that.
Touches: pantry/names.py (`MAX_NAME`, `is_too_long` new)
Restates: README.md

- [ ] AC-10: `clean_name` cuts a name to 24 characters.
- [ ] AC-13: `is_too_long` is true for a name of more than 24 characters and false for a name of 24 or fewer.
Decisions:
- D-9: A name is cut at 24 characters (it was 30). Why: the report fits a narrow terminal. Source: user, 2026-11-03
