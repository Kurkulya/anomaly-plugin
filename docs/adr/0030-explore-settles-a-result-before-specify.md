# ADR-0030: Explore settles a result before specify

Status: Proposed; extends the files of a work unit folder (ADR-0011) with `explore.md` and `explore/`, as ADR-0017 and ADR-0028 do · Date: 2026-10-22 · Owner: VK · Revisit-by: 2027-01-22

Decision: when the interview finds that the answer will be found by trying, a new stage `explore` runs before specify: one implementer and the user loop on a throwaway branch `explore/<unit>` through a new `feedback` port, with no tickets, tests, reviews or docs, until the user says "settled". Explore writes its decisions as `D-n` lines, `explore.md` (branch, tip, reference files) and reference screenshots or probe outputs under `.anomaly/<unit>/explore/`. Code proven by `look` is kept and brought in by the unit's first ticket; code proven by `behaviour` is rebuilt under a red test, with the branch as the design reference.
Why: in the baseline UI unit the user changed the design 4 times after seeing the built screens; each change went through amend, red-test change, implementer, review and docs, and those tickets took 43% of the night. A result you must see is settled faster in a loop than in tickets.
Revisit: when two units in a row discard most of their explore branch, when explore sessions take longer than the tickets they replace, or 2027-01-22.

## Context

The pipeline went from interview (words) to specify (ACs) to tickets. Nothing between them let the user see a result before the ACs fixed it, and no skill wrote code without a red test. Twice, a design reference on a prototype branch did not reach the implementer, which then made its own product choices. ADR-0011 lists the files of a work unit; ADR-0017 and ADR-0028 extended it, and this ADR extends it too (ADR-0011 owns the list, so no other ADR is amended).

## Decision

- `interview` asks at its close whether the answer is known or found by trying, and offers `/anomaly:explore` or `/anomaly:specify`.
- `explore` uses the `implementer` port on the `implement` model role; the `feedback` port's core default is the built-in browser preview, and an adapter comes from the profile or the repo override key `feedback`. With no adapter and no app port, explore asks for the command.
- On "settled": `D-n` lines in `decisions.md` with the next free number, `explore.md`, and the reference files under `explore/` (git-excluded with the rest of `.anomaly/`).
- Look code is kept: ticket 01 brings it from the branch on the `look` route (ADR-0029). Behaviour code is rebuilt under red tests; every implementer brief names the branch as the design reference.

## Why

A test written after its code passes at once and can never be red, so behaviour must be rebuilt; finished styles and markup lose nothing by being kept.

## Alternatives rejected

- A prototype mode inside the interview: the interview settles words, and rounds would grow long.
- Explore as a build route with no red step: it still carries tickets, reviews and their fixed cost.
- Rebuild everything from the reference: wastes the look work.
- Keep everything and add tests after: behaviour tests could never be red.

## Accepted risks

- [ ] Look files that import behaviour code may need stubs until the behaviour tickets land. Owner: VK · Revisit: 2027-01-22.
- [ ] A wrong "known" answer at the interview skips explore and brings back design changes during build. Owner: VK · Revisit: 2027-01-22.

## Sources

- `457b5f7` (main at the time of writing: interview, specify and build as they were).
