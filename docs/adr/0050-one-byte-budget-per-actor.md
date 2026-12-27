# ADR-0050: One byte budget per actor replaces the per-file caps

Status: Proposed; extended by ADR-0117 · Date: 2026-10-27 · Owner: VK · Revisit-by: 2027-01-27

Decision: the plugin's skill, doc and agent files get one byte budget per actor (main window, runner, reviewer, implementer, fix, ui-check, helpers) instead of 47 per-file caps. A budget is the sum of the files that actor loads, at their size on the merge commit, plus 10% headroom. Growth past a budget stops the build and asks the user; an approved raise is one constant edit with a note. The `byte_caps` command keeps its `<path> <cap> <size>` line; a file's cap is its size plus the smallest headroom of the actors that load it.
Why: 47 constants are raised by hand, with about 15 raise notes on the build cap alone, and their 63 KB of total headroom (caps 252,991 B, sizes 189,793 B on 2026-10-27) lets the text grow by a third before anyone is asked; what costs tokens is what one actor loads, not one file.
Revisit: when an actor budget is raised three times; when a file grows past half its actor's budget; or 2027-01-27.

## Context

Caps lived as constants in `plugins/anomaly/tests/test_cli.py` (`SkillFileTest`, `SKILL_CAPS`, `BUILD_DOCS`, `DOC_BUDGETS` and per-class constants); `plugins/anomaly/tests/byte_caps.py` (d51a960) prints them for slice's byte plan, and `BytePlanTest` fails when a cap constant has no line there. A raise was a constant edit plus a note. The autopilot unit kept byte caps beside the rule budget ("Byte caps stay"); this ADR keeps a byte limit and changes its unit from a file to an actor.

## Decision

- Seven actor budgets in one table, `SkillFileTest.ACTOR_BUDGETS` in `plugins/anomaly/tests/test_cli.py`, each with the list of files its actor loads; a file loaded by two actors counts in both. An actor's list holds the files the old caps covered (agents, non-loop skills and their docs, and `plugins/anomaly/docs`), not every file a dispatch of that actor can load: the `main` list leaves out loop skills, `architecture/reference/*`, `tests/reference/*` and `research/BRIEF-TEMPLATE.md`; the main window lists the pipeline skills and their docs, the reviewer the reviewer agents and their docs, and `helpers` the facts, digest, survey and stress agents. A coverage test fails when a file under `agents/` or a non-loop skill's SKILL.md is in no actor's list, and names the file.
- Each budget is the summed size plus 10% (about 26 KB of headroom in total); growth past it is a user-approved raise, as a cap raise is today. One test, `test_every_actor_stays_within_its_budget`, fails with the actor, the budget, the new sum and the bytes over.
- The 250-character description check stays, as it is not a size budget.
- `byte_caps` prints the same line shape; slice, `build/BRIEFS.md`, `build/TEST-WRITER.md` and `conduct/DOCS-PASS.md` keep their text, because a per-file cap still exists as a derived number; slice's one phrase for a raise, `(path, actor, new budget)`, is the only skill text that changes.

## Why

- Tokens per dispatch depend on what an actor loads in one run, so the budget is set where the cost is.
- Seven numbers are easier to keep than 47, and 10% headroom (against a third today) asks the user much sooner.
- No equal-cut rule: at zero headroom no file could grow, and the build brief forbids cutting rule text to fit.
- Keeping the `byte_caps` line shape leaves every skill text unchanged except one phrase in slice. The slice phrase `(path, actor, new budget)` is a lever under ADR-0043:5. It merges without an A/B replay by the user's waiver (2026-10-27), because it only names the `ACTOR_BUDGETS` entry a raise edits, slice's steps stay the same, and it has no speed or cost effect an A/B could see.

## Alternatives rejected

- Actor budgets on top of the per-file caps: keeps all 47 constants.
- Keep the caps: the headroom stays and the raise notes keep growing.
- Print actor lines from `byte_caps`: slice, `build/BRIEFS.md`, `build/TEST-WRITER.md` and `conduct/DOCS-PASS.md` read the `<path> <cap> <size>` line, so a new line shape would change all four skill texts, each a lever.

## Accepted risks

- [ ] Inside one actor, one file can grow a lot by cutting another. Owner: VK · revisit 2027-01-27.
- [ ] The actor-to-file map is a hand list; it came from a reading of the skills and agents, not from a measured run, so an actor can list a file it does not load, or miss one it does. Owner: VK · revisit 2027-01-27.

## Revisit

When a budget is raised three times, when one file grows past half its actor's budget, or 2027-01-27.

## Sources

d51a960 (`byte_caps.py`), 96fcfc3 (main at the interview).
