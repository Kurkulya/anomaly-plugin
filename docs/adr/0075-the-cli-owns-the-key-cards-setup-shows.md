# ADR-0075: The CLI owns the key cards that setup shows

Status: Proposed; extends ADR-0058, replaces nothing · Date: 2026-12-07 · Owner: VK · Revisit-by: 2027-03-07

Decision: a new read-only command `profile explain [<key>] [--optional] [--repo <dir>]` prints a profile overview (one row per key: meaning, current value, suggestion, what a skip keeps) or a key card for one key. Its plain-words text lives in one table in core beside `PROFILE_KEYS` and `OPTIONAL_KEYS`; a test fails when a key has no entry. The CLI detects the suggestion for `glossary_file` and `mr_tool` only; the setup skill shows the overview first, adds labelled guesses for three keys, and offers "accept all" or "one by one". The skill change is a lever under ADR-0043 whose A/B replay the user waives; one setup run by the user is its proof.
Why: the setup skill told the model to "say what it does" with no text to say (`plugins/anomaly/skills/setup/SKILL.md:27` at `6fb8a9c4`), so each run invented its own words, and the user did not understand the questions. Text in code is the same on every host, a coverage test keeps it complete, and the skill stays inside the `main` actor budget.
Revisit: after the user's proof run, when a host other than Claude runs setup, or 2027-03-07.

## Context

At `origin/main` `6fb8a9c4` the per-key text is one comment per key in `plugins/anomaly/templates/profile.md:8-30` and the Meaning column of `docs/reference.md:139-165`; the code has none. All 9 required keys have a core default (`constants.py:55`, `:174`, `:217-231`). A checkout reveals 2 keys for certain (`CONTEXT.md` present; the origin host, `gitrepo.py:136`), 3 only as guesses, and 4 not at all. The `main` actor had 10,150 B free of 168,300 B (ADR-0050).

## Decision

- `profile explain` prints the overview of the 9 required keys, `--optional` the overview of the 21 optional entries, `<key>` one card with `What:`, `Used by:`, `Skip keeps:` or `Default:`, `Values:` or `Format:`, `Now:` and, for the 2 detected keys, `Suggestion:`.
- One table in core holds the text of every key; the coverage test is a rule check (ADR-0049), not a wording pin.
- The skill shows the overview, prints `guess:` lines for `commit_style`, `branch_pattern` and `ticket_key`, lists what "accept all" saves before it saves, and shows a card per key when the user goes one by one.
- One fixed sentence before the `preflight` output says what the fence card is.
- ADR-0043 waiver: the frozen replay never runs setup and setup has no speed or cost effect, so the proof is the user's run on a fresh home (the same kind of waiver as ADR-0050).

## Why

The card mixes fixed text with values code computes (current value, core default, detection), so code owns both. Detection in code is the same on every run; guesses stay with the model and carry a label, so a guess never looks like a fact.

## Alternatives rejected

- The template comments as the owner, parsed by the CLI: fragile parsing and a template about twice as long.
- The text in the skill: about 2.5 KB of the budget, different words on each run, and no test can hold it.
- The CLI guessing all 5 detectable keys: heuristic code for weak signals.
- Waiting for the A/B replay: it cannot run setup, so the unit would wait with no date.

## Accepted risks

- [ ] The template comments and the reference Meaning column stay as short second copies that can drift from the table. Owner: VK · revisit 2027-03-07.
- [ ] One person's run is the only proof of "understood"; no second host is run. Owner: VK · revisit 2027-03-07.
- [ ] "Accept all" can save a labelled guess the user did not read. Owner: VK · revisit 2027-03-07.
- [ ] Suggestion detection does not recognise a self-hosted GitLab (or other self-hosted MR tool) origin, so it gives no `mr_tool` suggestion there. Owner: VK · revisit 2027-03-07.

## Revisit

After the user's proof run, when another host runs setup, or 2027-03-07.

## Sources

ADR-0043, ADR-0049, ADR-0050, ADR-0058; `.anomaly/setup-explains/decisions.md` D-1 to D-4, D-6, D-7, D-12 to D-15, D-21, D-22 (git-excluded). Implementing commits: to be added at this unit's merge.
