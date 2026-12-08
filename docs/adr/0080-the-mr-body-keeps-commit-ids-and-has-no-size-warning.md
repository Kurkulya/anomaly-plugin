# ADR-0080: The MR body keeps commit ids and has no size warning

Status: Proposed; partly supersedes ADR-0028 (the words "cleaned of commit ids as every fact is" of its Reader line) · Date: 2026-12-08 · Owner: VK · Revisit-by: 2027-03-08

Decision: `mr body` keeps a commit id that a fact holds, in every text it cleans, and prints no warning for a long body. It still drops an attribution line, turns `|` into `/` and folds a fact to one line.
Why: removing an id left the words around it broken ("merged in at ;", "(merge )"), and no reason for the removal was ever recorded. The size warning asked the caller to shorten a body that the ship skill may not edit, so no one could act on it.
Revisit: when a squash merge makes an id in a body point at a commit the base does not hold and a reader is misled by it; when the body gets an allowed way to be shortened; or 2027-03-08.

## Context

`mr body` builds the body from facts that sit in files. Its first version removed every commit id from a fact "so the body stays short", and ADR-0028 repeated that for finish items. The removal left an empty word where the id was; only an empty bracket pair was cleaned. ADR-0003 lets commit ids pass the privacy check. The size warning (over 2,560 bytes) was printed at each ready gate of a long unit; the ship skill shows it and is told never to edit the body file. Most bytes of a long body are the Still open items, copied whole from ticket lines that can only be appended to.

## Decision

- **Commit ids stay** in the title summary, an Open item, a Why line, a What to build line, a finish item and a commit subject.
- **No size warning.** The body is written at any size.
- **The other cleaning stays**: no attribution line, no table row, one line per fact.

## Why

- A sentence with its id is whole; a sentence without it is not, and a pattern-based clean-up of the leftovers would still break on unusual wording.
- A warning with no allowed action is noise at every gate.
- Cutting the Still open items would hide open items from a pull request's readers, who cannot see the ticket files.

## Alternatives rejected

- Remove the id together with its bracket or small word: it works on word patterns only.
- Replace the id with the words "a commit": the reader cannot tell which commit is meant.
- Keep the warning and name the biggest section: still no allowed action follows from it.

## Open

- [ ] After a squash merge an id in the body can name a commit that the base branch does not hold; accepted as the cost. Owner: VK · revisit 2027-03-08.
