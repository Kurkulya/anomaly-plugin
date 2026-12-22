# ADR-0106: A raised finding is stored by default without its text

Status: Proposed; partly supersedes ADR-0099 (nothing is stored unless `finding_text` is `on`; a line the privacy check refuses is not stored) · Date: 2026-12-21 · Owner: VK · Revisit-by: 2027-03-21

Decision: `raised collect` stores a neutral row for every raised finding of every user: ids, date, lens, severity, round, state, unit, ticket, outcome, cause, kind of file and two fingerprints. The path, line, problem and fix go to a second file, `raised-text.jsonl`, and only with `finding_text: on`, whose default stays `off`. `raised forget-text --write` removes that file.

Why: the feature shipped off by default in v0.11.0 (f7078f37 and the commits around it) and recorded nothing on the owner's own two machines until 2026-12-21, because nobody turned it on. The text quotes code and names weak points of work repositories, so it cannot be on for everyone. The counts need none of it.

Revisit: when a user objects to the neutral rows; when a report needs a field that only the text holds; or 2027-03-21.

## Decision

- **Two files.** The presence of `raised-text.jsonl` says whether text is stored, and removing the text is the removal of one file.
- **Fingerprints.** A hash of the path and line lets a later run find the outcome in the unit's records, and a hash with the problem finds a repeated line. Neither shows the place.
- **The update deletes nothing.** The first run splits the old rows and moves all text. Only `raised forget-text --write` removes it.
- **A line the privacy check refuses** now gives its neutral row, without text. Before, the whole finding was lost from the counts.
- **No off switch** for the neutral rows, as for the session metrics.
- **One unit with ADR-0107**, as an exception to ADR-0043, which ships plain changes and levers apart. The benchmark that judges the lever runs the reviewers without the collector, so the storage change cannot move its result.

## Alternatives rejected

- **`finding_text` on by default.** An update would start to save text of work repositories before a user had a choice.
- **Ask each user once.** It keeps the choice, but a user who says no gives no counts at all, which the neutral row makes needless.
- **One file with empty text fields.** Every removal would rewrite every row.
- **No fingerprint.** Many outcomes would stay `unknown`, since a finding is often stored before it is fixed.

## Accepted risks

- [ ] A person who has the code can guess a path and test it against a fingerprint. Owner: VK · revisit 2027-03-21.
- [ ] A unit name can hint at the work. The work-unit log already holds it. Owner: VK · revisit 2027-03-21.
- [ ] Version 0.12.0 with `finding_text: on` can mark a neutral `unknown` row as `rejected`, so do not go back to it with that key on. Owner: VK · revisit 2027-03-21.
- [ ] Text already in home stays until the user runs `forget-text --write`; the report reminds them. Owner: VK · revisit 2027-03-21.
- [ ] `raised-scan.json` holds the full transcript paths as keys, so the OS user name and project folder names, for every user. `metrics.jsonl` already holds working folder paths. Owner: VK · revisit 2027-03-21.
