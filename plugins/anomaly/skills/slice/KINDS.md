# Kinds

Loaded only when `stories.md` has a proof-kind tag or the unit has `explore.md`; used when drafting the slices. A ticket's route is the proof kinds of the ACs it covers; [build's ROUTES.md](../build/ROUTES.md) owns the routes. CLI calls here use the form of SKILL.md's CLI calls.

- ACs of one route whose `Touches:` paths share a parent directory go in one ticket. It is a merge rule, not a limit: a ticket may touch more than one directory. [D-21]
- A `behaviour` AC whose planned `Touches:` paths `risk --paths <path>...` matches gets its own ticket. [D-21]
- With `explore.md`, ticket 01 is the `look` ticket that covers the unit's `look` ACs and brings their kept files from `explore/<work unit>`; a prefactor or a spike follows as 02. The kept files are the files `git diff --name-only <base>...<Tip>` lists (`<Tip>`: the `Tip:` line of `explore.md`; `<base>`: the repo base the explore branch was made from, `origin/<repo base>`, no remote: the local base) that a `look` AC proves. Build is briefed from the ticket, so ticket 01's `What to build` names `explore/<work unit>` at the `Tip:` sha and its `Touches:` lists the kept files. Every ticket touching them is blocked by 01. [D-23]
