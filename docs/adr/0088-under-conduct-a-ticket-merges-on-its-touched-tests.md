# ADR-0088: Under conduct a ticket merges on its touched tests, and the full verify runs once per MR

Status: Proposed; replaces the invariant "one full verify per ticket" of ADR-0007, the rest of ADR-0007 stands; a lever that merges on an ADR-0047 direct measure declared before the merge, not on an A/B replay `pass` · Date: 2026-12-10 · Owner: VK · Revisit-by: 2027-03-10

Decision: a ticket that `build` runs for conduct merges after its touched tests pass and records that in a `Green: <sha>` line; `check pre-merge` accepts `Green:` or `Verified:` on the head being merged. The full `command verify` runs once per MR, at conduct's finish, before `mr verified`. A standalone `build` and the light path keep their own full verify and the `Verified:` line.
Why: conduct's finish already runs the full suite on the unit's branch, so every per-ticket run under conduct is a second run of the same suite, at 290 to 836 seconds each (ADR-0044). Merge queues work the same way: they run the final check once for a group and split the group only on a failure.
Revisit: a red finish run whose cause a per-ticket full run would have caught costs more than the runs saved in that unit; the `late-catch sightings` guard gets worse in the ADR-0002 experiment; or 2027-03-10.

## Context

ADR-0007 lists "one full verify per ticket" among the invariants the CLI and conduct enforce. In code, `check pre-merge` refuses a merge unless the ticket's `Verified:` line resolves to the head being merged; `ticket verified` checks only that the sha is a commit, and no code checks that the suite ran. Conduct's finish runs one more full verify on the whole branch before `mr verified`, with no skip rule. One work unit is one branch and one MR, and a unit over the MR line budget is split into two units at slice, so each MR has its own finish run.

The full suite takes 290 to 836 seconds (ADR-0044), and a ticket under conduct pays for it once in its own build and once more in the unit's finish.

## Decision

- Conduct passes the runner the input line `full verify: at finish`. With it, build's Verify step runs the touched tests and starts no `command verify`; every later "verify again" of that ticket also means the touched tests.
- `anomaly ticket green <ticket> <sha>` writes `Green: <sha>`; `build verify --green` runs it in place of `ticket verified`. `check pre-merge` accepts a ticket with `Green:` or `Verified:` on the head. The pre-push check of an ad-hoc ticket still needs `Verified:`, so the light path's full run stays enforced in code.
- `Verified:` keeps one meaning: a full `command verify` run at that commit.
- At the finish, a failing test file is re-run alone once. A real failure goes to one implementer with the failure output, on the finish fix branch. Only when the run is still red after that fix does conduct run the suite on the ticket merge commits, halving the range, to name the ticket for the next fix. A fix of a red finish run is treated as a finish fix: a delta review round reads it and the full verify runs again on the new tip before `mr reviewed` and `mr verified`.
- A ticket built under conduct records `full suites 0`; the MR body adds the line `- Full verify at the finish: passed on <sha>`. `progress --json` gains a `green` field per ticket and stays schema 1 (ADR-0025).
- The change is a lever that can cut more than 15% of a ticket's elapsed minutes. ADR-0047 keeps an A/B `pass` (ADR-0040) for such a lever; this lever is the exception, by the user's decision of 2026-12-10, because the small A/B was void: the account's weekly usage limit (HTTP 429) ended both B runs. The lever removes a fixed step, so a count shows it. It merges on a direct measure declared before the merge: full-suite runs per conducted unit fall from tickets + 1 to 1, taken on the first unit conducted after the merge. After the merge, calibrate declares one ADR-0002 experiment: metric `active minutes per merged ticket`, guard `late-catch sightings`. The finish names a red finish run as an observe candidate.

## Why

The saving is one full run per ticket. The checks that hold quality stay: each ticket still passes its own red test and its touched tests, each ticket is still reviewed before its merge, and no MR is marked verified without a full run on its tip.

## Alternatives rejected

- A full run once per wave: a wave of one ticket, the common case in a chain of dependent tickets, saves nothing.
- A full run every N tickets: conduct would have to count, and N has no evidence behind it.
- One line `Verified: <sha> touched`: "verified" would then mean two things.
- An A/B replay `pass` under ADR-0040, which ADR-0047 asks of a lever whose effect can reach 15%: the small A/B of 2026-12-10 was void (usage limit, HTTP 429), so the lever merges on the direct measure instead. A count of suite runs compares no hidden tests and no Blocker or High findings.
- A search for the failing ticket on every red finish run: each step costs one full run, and a failing test usually names its file.

## Accepted risks

- [ ] A break shows only at the finish, so later tickets of the unit may be built on it. How often the full run fails after the touched tests pass was not recorded before this change. Owner: VK · revisit 2027-03-10.
- [ ] The guard counts sightings that a model writes by judgement, so red finish runs can be undercounted. Owner: VK · revisit 2027-03-10.
- [ ] `active minutes per merged ticket` drops gaps over five minutes, so the experiment may not show the wall time saved; the count of full-suite runs per unit is the proof of the saving. Owner: VK · revisit 2027-03-10.
- [ ] `check pre-merge` cannot tell a conduct ticket from a standalone one, so a standalone build could merge on `Green:`; the rule that it runs the full verify is skill text, as the full-run rule already was. Owner: VK · revisit 2027-03-10.
- [ ] The direct measure counts suite runs, not minutes: a red finish run of a unit and its fix rounds add runs that the count of tickets + 1 to 1 does not show, so the saving can look larger than it is. Owner: VK · revisit 2027-03-10.
- [ ] Until an outside UI reads `green`, every conduct ticket shows as not verified. Owner: VK · revisit 2027-03-10.

## Revisit

The decision flips if red finish runs cost more than the per-ticket runs saved, or if the guard of the experiment gets worse. Or 2027-03-10.

## Sources

- Main at `6352eb97`: `plugins/anomaly/anomaly_loop/check.py` (`pre_merge`, `head_problem`), `plugins/anomaly/anomaly_loop/ticket.py` (`ticket verified`), `plugins/anomaly/anomaly_loop/bundle.py` (`build verify`), `plugins/anomaly/anomaly_loop/mr.py` (`mr verified`, the MR body), `plugins/anomaly/skills/build/SKILL.md` (Verify), `plugins/anomaly/skills/conduct/FINISH.md` (step 19), `plugins/anomaly/skills/conduct/SKILL.md` (one unit, one MR).
- ADR-0007 (the invariant), ADR-0025 (schema), ADR-0040 and ADR-0043 (levers), ADR-0044 (suite duration), ADR-0047 (direct measure).
- User, 2026-12-10: the interview and the specify questions of unit `lighter-build`.
