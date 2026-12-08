# 09: Names cut at 24 characters
Status: ready-for-agent
Blocked by: none
Covers: AC-10
Tests: unit
Key: no-ticket
Model: implement_wide

What to build: `clean_name` cuts a name to 24 characters (it was 30).
Touches: pantry/names.py (`MAX_NAME`)
Restates: README.md

- [ ] AC-10: `clean_name` cuts a name to 24 characters.
Decisions:
- D-9: A name is cut at 24 characters (it was 30). Why: the report fits a narrow terminal. Source: user, 2026-11-03
