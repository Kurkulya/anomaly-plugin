# ADR-0087: A lens tally line counts its findings by severity and round

Status: Proposed · Date: 2026-12-09 · Owner: VK · Revisit-by: 2027-03-09

Decision: a reviewer lens line in the tally and in `lenses.jsonl` gains one optional key, `severity: {first: [B,H,M,L,N], fix: [B,H,M,L,N]}`, counting every raised finding (accepted and rejected) once, in the round that first raised it; a finding first raised in a `delta` review is `fix`. `review close` and `lens tally add` take it as a repeated `--severity <lens>:<first|fix>:<B>,<H>,<M>,<L>,<N>` and refuse a lens whose ten counts do not sum to its accepted plus rejected. The digest prints the Low/Nit share of fix-round findings per lens.
Why: the P1-16 error analysis of December 2026 (the owner's local analysis report) found that code, feature and security findings are 96 %, 92 % and 100 % non-serious and sit in sessions with many fix rounds, but the tally records neither severity below `serious` nor the round, so it cannot say whether fix rounds raise mostly Low and Nit findings. The P2-05 baseline and the P2-11 stop rule need that number.
Revisit: when reviewer findings are schema-checked JSON (roadmap row P3-02) and the CLI can count findings itself, so that a finding-level record costs no hand counting; or 2027-03-09.

## Context

A lens line holds one reviewer's counts over all its rounds of one review: accepted, rejected, and the optional `revised` and `serious` (accepted Blocker and High), plus the review mark of ADR-0082. `lens tally sum` takes the last line of each review and adds across reviews. The reviewer agents already tag each finding with one of five severities (`FINDING_SEVERITIES`), and a fix round runs as a `delta` review, but the main window passes only totals.

## Decision

- **Shape.** One key `severity` with two lists of five counts in the order Blocker, High, Medium, Low, Nit. Absent on lines without it; old lines stay as they are and history is not rebuilt.
- **What is counted.** Every raised finding, accepted or rejected, by the severity its agent gave. A finding repeated by a later round counts once, in the round that first raised it, in `--item` and `--severity` alike.
- **Round.** `fix` when a `delta` review first raised the finding (conflict-merge rounds included, as they close with `--mode delta`); else `first`.
- **Check.** Per lens, the ten counts sum to accepted plus rejected; a mismatch is refused with both sums named and nothing written.
- **Every path.** The sum, `observe apply`, `saved later:` lines and backfill carry the key. `observe apply` compares the severity counts like the other counts: a smaller one needs `--lower`. A reader ignores a malformed `severity` key and keeps the line's other counts.
- **Digest.** Each lens line ends with `; fix rounds: <L+N> of <all fix> Low/Nit (<pct>%) in <S> sessions` (`session` for S = 1), or `; fix rounds: 0 findings in <S> sessions`; S counts only sessions whose line has the key. No tail without the key.
- **Lenses.** Reviewer lenses only (`code`, `feature`, `security`, `plan`, environment reviewer adapters); `interview`, `model_pick` and `model_pick_wide` have no severities, and a `--severity` for them is refused.
- The ADR-0082 review mark stays a separate field; this closes ADR-0082's second open item.

## Why

- Counts on the existing line keep the ADR-0082 last-line sum working, with the smallest change to settled rules.
- Rejected findings count because the question is what reviewers raise; a rejected Low is churn too.
- A new flag beside `--item` leaves the old form and its backfill parse unchanged, and names the round in the flag.
- A refused mismatch costs one retry; a wrong record would reach the baseline.

## Alternatives rejected

- One line per lens per round: the review mark would need a round and the ADR-0082 sum rule would change.
- A finding-level file now: a new writer, new backfill and saved-later shapes, and the model still counts by hand until P3-02.
- Accepted findings only: a rejected Nit, pure noise, would vanish.
- A longer `--item` with seven parts: the order is easy to swap with no error.
- Write and warn on a mismatch: wrong numbers would reach P2-05.

## Open

- [ ] Two swapped severities that keep the sum pass the check; only P3-02's structured findings remove that. Owner: VK · revisit 2027-03-09.
