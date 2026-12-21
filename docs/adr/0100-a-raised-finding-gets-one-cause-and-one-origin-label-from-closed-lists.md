# ADR-0100: A raised finding gets one cause and one origin label, each written once from a closed list

Status: Proposed; replaces none; adds the model role `label` to the roles of ADR-0018 and ADR-0055; partly superseded by ADR-0107 (only the label agent or the owner gives a label) · Date: 2026-12-18 · Owner: VK · Revisit-by: 2027-03-18

Decision: the skill `anomaly:findings` gives each raised finding two labels. `cause` is the kind of defect, one of 16 keys or `other`. `origin` is the earliest step that could have stopped the finding: `review`, `spec`, `slice`, `convention`, `test` or `implement`, picked by an ordered procedure. A label is written once to `finding-labels.jsonl` in home, by the agent `anomaly:label` on the model role `label` (core default sonnet) or by the owner's hand, and a hand label wins. Under a read-only home a label waits in a pending file of the project. A script makes every count; the model only labels and names the weak points. The analysis changes no skill, agent or rule text.

Why: on 2026-12-17 one model grouped 432 findings afterwards and nobody checked the groups, so a second run could not be compared with the first. Stored labels from a closed list keep counts comparable between runs and between users. In the explore runs of 2026-12-18 a labeller given 100 findings over about 60 tickets read 6 tickets and guessed the rest, and a labeller's own summary line miscounted its labels in four places.

Revisit: when the owner's 30 hand labels show under 80% agreement for either label; when `other` passes a tenth of the labelled findings; when the lists change; or 2027-03-18.

## Context

ADR-0099 stores every raised finding. ADR-0095 judges a change aimed at fewer findings on real runs, by its own metric, and names 12 groups made by one model from two service repositories and this plugin. ADR-0018 gives each kind of subagent dispatch its own agent and model role.

Explore runs on 2026-12-18 gave these numbers. With the 12 groups, 27 of 100 findings got `other`. With four more groups, on a sample of 100 in the real severity mix, 1 got `other` and the four new groups took 38. With loose origin rules one model was unsure on 11 of 21 findings; with an ordered procedure two models agreed on 17 of 21. A run of five ticket packets read all five and cost about a third per packet of a run of one. Cause cost about 400 tokens per finding.

## Decision

- **Cause list.** The 12 groups of ADR-0095 as keys, plus `unclear-text`, `layout`, `wrong-result` and `rule-broken`, plus `other`. The lists live once in code with a one-line meaning each; the labeller's input carries them, and the agent file names none.
- **Origin procedure.** Six questions asked in order, stopping at the first yes: is the finding wrong (`review`); is the ticket silent or flawed in its own text (`spec`); do its criteria imply a place its scope leaves out (`slice`); is it a repository rule the ticket never cites (`convention`); is it a test or a missing test for a stated criterion (`test`); else `implement`.
- **Input.** Cause is judged from the finding text, at most 100 findings per run. Origin is judged from ticket packets, one ticket's full text with its findings, at most five packets per run. A finding with no ticket file gets a cause only.
- **Store.** One row per label, never changed. A second model label for the same finding and kind is skipped; only a model cause of `other` may be labelled again when the list grows. A value outside the lists stores nothing.
- **Read-only home.** `raised label` and `raised hand-apply` write to `.anomaly/raised/pending-labels.jsonl` in the project; the report reads it; the hook's collect moves its lines to home. One lock file in the project guards the pending file.
- **Check.** The owner labels 30 findings by hand through a file. The report prints `labels unchecked` for a label kind until 30 findings have both a hand and a model label and at least 80% agree.
- **Report.** Counts by lens, severity, round, outcome, cause and origin, the share of `other`, and per cause and origin the tickets with their fix rounds, minutes, tokens and dollars, marked as a link and not a proof.

## Why

- A label written once is cheap to keep and makes two reports comparable; grouping again at each run is neither.
- A closed list gives the same counts to every user; a high share of `other` is the signal to grow it.
- Labelling outside the build keeps the build and review skill text unchanged, so the unit is no lever (ADR-0043).
- A pending file lets one sandboxed session label and then report, in host-neutral code.

## Alternatives rejected

- **A cause and origin option on `finding add`.** It labels at fix time with full context, but it adds rule text to the main session and the runner, and it covers only fixed Medium, Low and Nit findings.
- **Grouping at analysis time with no stored label.** That is the audit of 2026-12-17; its groups move between runs.
- **The `saved later:` line of ADR-0076 for labels.** The labels would appear only after the next session start, so a session could not label and report, and the rebuild is code of one host.
- **An origin value `brief`.** Briefs are stored nowhere, so nobody can check what a brief held.
- **Per-user cause lists in the profile.** Two users' reports could not be compared.

## Accepted risks

- The order of the origin procedure moves the counts: on the same 21 findings `implement` fell from 10 to 5 when the rules changed. No origin count is trusted before the hand check.
- The origin `review` got 0 of 21 labels: a labeller that sees only the ticket cannot tell that a reviewer misread the code. Reviewer noise is read from the reject record.
- The cause groups overlap: a labeller was unsure on 47 of 100, and `unclear-text` may act as a second catch-all.
- The 16 groups were grouped by one model; the hand check is their first check by a person.
- Tokens and dollars are unit averages, so a cost beside a cause is an estimate.
