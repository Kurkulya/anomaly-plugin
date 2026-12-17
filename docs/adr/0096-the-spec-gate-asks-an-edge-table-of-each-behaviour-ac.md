# ADR-0096: The spec gate asks an edge table of each behaviour AC, and an answer outside the AC is an `Edge:` decision

Status: Proposed · Date: 2026-12-17 · Owner: VK · Revisit-by: 2027-03-17

Decision: the spec gate gets a tenth check, the edge table. For each `behaviour` AC, each of five trigger rows that fits it must have an answer: an external call (the failure outcome and the timeout); outside input (the validation and the refusal); a state change (the allowed states, who may do it, a repeated or concurrent call); a list, loop or retry over stored or external data (the limit); a new query, table or migration (the index and the way back). The answer is in the AC text or in a decision with the prefix `Edge:`, which may say "not applicable" with a reason. A fitting row with no answer is a Blocker. `interview` asks the rows, `specify` writes the answers, `slice` copies an `Edge:` decision into the ticket like any decision, and each `Edge:` decision that states an outcome has a test of that outcome (an extended test counts). There is no separate ticket line for failure cases.
Why: in an audit of 432 held findings on 2026-12-17, 150 findings and 69 of 97 Mediums were behaviour the spec never stated. `specify` asked for "real error paths", but none of the gate's nine checks looked for them.
Revisit: when the plan reviewer raises an edge Blocker the owner calls wrong in more than a third of specs; when Medium findings at first review per ticket do not fall after 10 tickets specified with the check; or 2027-03-17.

## Context

The spec gate is the `spec` mode of the plan reviewer; its checks live in `skills/review/plan-spec.md`. `specify` stops only on a Blocker and lists every other finding in the handoff. A ticket carries its ACs and the decisions it needs word for word, and the test writer tests only what an AC, a decision or an amended line states. A decision line may start with a prefix (`Test seam:`, `Risk:`, `Open:`, `Breaking:`); only `Breaking:` is read by code.

## Decision

- Check 10 of `plan-spec.md` holds the five rows and the Blocker rule. It owns the rows; `interview` and `specify` link it and copy no row.
- An edge answer outside the AC text is one line: `- D-n: Edge: AC-n, <trigger> → <outcome>. Why: … Source: …`.
- A row that fits but needs no outcome is answered with an `Edge:` decision that says "not applicable" and why.
- `slice` copies each `Edge:` decision that names a covered AC into the ticket.
- Each `Edge:` decision of the ticket that states an outcome has a test of that outcome; an extended test counts.
- The plan-spec bench fixture plants one missing edge answer and one "not applicable" decoy.
- The check is a findings lever under ADR-0095 and merges with no A/B replay.

## Why

A High would not stop `specify`, so the gap would still reach the tickets; a Blocker forces an answer or a stated "not applicable". A decision line is already copied into the ticket and already read by the test writer, so the answer has one owner and no second shape that can drift.

## Alternatives rejected

- A High for a missing answer: `specify` lists it and goes on.
- A ticket line `Failure cases: <trigger> -> <outcome>` written by `slice`: the same fact in two places, and "a name or doc no longer true" is itself a large group of the audit.
- A constitution file or a checklist per feature: more text per ticket, and no audit group supports it.

## Accepted risks

- [ ] The plan reviewer may raise a Blocker for a row that does not really fit an AC; the answer then costs the owner one "not applicable" line. Owner: VK · revisit 2027-03-17.
- [ ] An answer written inside the AC text gets no `Edge:` decision and no test of its own; the AC's test must cover it. Owner: VK · revisit 2027-03-17.
- [ ] No CLI check reads `Edge:` lines, so only the reviewer enforces the rule. Owner: VK · revisit 2027-03-17.
- [ ] Units specified before this check have no edge answers. Owner: VK · revisit 2027-03-17.
