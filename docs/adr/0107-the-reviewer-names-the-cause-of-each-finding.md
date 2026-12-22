# ADR-0107: The reviewer names the cause of each finding

Status: Proposed; partly supersedes ADR-0100 (only the label agent or the owner gives a label) and ADR-0105 (the hand sample is a plain random sample); an exception to ADR-0040 and ADR-0043 · Date: 2026-12-21 · Owner: VK · Revisit-by: 2027-03-21

Decision: the code, feature, security and plan reviewers end each finding line with ` · cause: <value>`, one key of `RAISED_CAUSES`. The collector stores that word in the neutral row. The owner's hand label beats it, and it beats a label of the label agent. The reviewer gives no `origin`.

Why: with no text stored (ADR-0106), nobody can label a finding later. The reviewer has just read the code, while the label agent sees one finding line; on the first 200 labels of 2026-12-21 the label agent marked about one in four as unsure.

Revisit: when fewer than 24 of the owner's 30 hand labels match; when `other` passes a tenth of the reviewer causes; or 2027-03-21.

## Decision

- **Where the list stands.** Each of the four agent files holds the keys with their meanings, and a test keeps both equal to the list in code. Their size limits rise by the exact bytes added.
- **No guess.** A missing or unknown word is stored as no cause.
- **The proof.** This is a lever, but its aim is a new field, not speed, cost or fewer findings. So neither the A/B replay of ADR-0040 nor the real runs of ADR-0095 can judge it. It merges on the review benchmarks: 3 runs per set before and after, no set loses more than 1 planted defect, and at least 80% of the causes match an answer list the owner approved before the runs. The first try held the names alone and matched 72% of the causes, so the owner allowed one second try with the meanings, against the same answer list and mark. The second try matched 150 of 178 causes (84%) and no set lost more than 1 planted defect.
- **The check on real findings.** After the release the owner labels 30 real findings by hand, on a home that keeps the text. The hand sample puts findings with a reviewer cause first, in the order of ADR-0105, and hides that cause. When fewer than 24 of the 30 match, no new try at the texts starts; a code change then makes the report stop counting the reviewer's cause, and a new unit decides what comes next. Owner: VK · revisit 2027-03-21.

## Alternatives rejected

- **The label agent only.** It needs stored text.
- **The list in the shared brief.** The main session would have to paste it right in every review.
- **The reviewer gives the origin too.** The origin asks which earlier step could have stopped the finding, which a reviewer of a diff cannot judge well.

## Accepted risks

- [ ] A wrong cause cannot be checked once the text is gone. Owner: VK · revisit 2027-03-21.
- [ ] Planted defects are cleaner than real ones, so the 80% may not hold on real findings. Owner: VK · revisit 2027-03-21.
