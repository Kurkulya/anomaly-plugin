# ADR-0086: A defect class is one check group of its agent, and a class map keeps the two in step

Status: Proposed · Date: 2026-12-09 · Owner: VK · Revisit-by: 2027-03-09

Decision: a defect class of a reviewer lens is one check group of that agent's file: an OWASP row or the database-safety line of the security agent, a numbered check of the code agent (the test check split into a missing test, a duplicate test and a deleted test with no cover), plus the data-scope classes. The security set has 18 classes, the code set 13. A guard test holds a class map from each check key of the agent file to its classes, and fails when the agent file has a key the map lacks, a mapped class has no planted defect, a planted class is not in the map, or a map key has no check in the agent file (the `data scope` key is excepted, as it has no agent check).
Why: [ADR-0078](0078-a-planted-defect-names-a-defect-class-and-the-fixture-format-is-stable.md) plants one defect per class but does not say how wide a class is. One class per "look for" item gives about 32 security and 25 code classes, three times the fixture text and past the 1,500-line budget of one pull request. Without a guard, a new agent check gets no planted defect and nobody sees it.
Revisit: when the dev and holdout split (P2-02) adds a second set of plants; when an agent file drops its row or number keys; or 2027-03-09.

## Context

At `68b80a5b` the code and security fixtures under `plugins/anomaly/tests/bench/` hold 10 planted defects each. The code agent found all 10 of its set in one `anomaly bench run` on 2026-12-09, so the set can no longer show a loss. The security agent file lists ten OWASP rows with one to four "look for" items each, and the code agent file lists eleven numbered checks. ADR-0078 ties a planted defect to a class and asks for a short class list per lens.

## Decision

- One class per check group, keyed by the OWASP row label or the check number. The data-scope classes are their own classes.
- The fixture plants one defect per class, plus 1 decoy per 3 planted defects (ADR-0078).
- A guard test in the bench tests holds the class map. `defects.json` names only the class, never an agent key.
- Two keys are named exclusions with no class: the code agent's "read every changed file in full" step (a method step, not a kind of fault) and the security agent's secrets line (the fixture plants no secret).

## Why

- A short list keeps the fixture small enough for one pull request and one review.
- The map keeps agent text out of `defects.json`, so a prompt rewrite does not touch the exam (ADR-0078).
- The test turns "a new check has no plant" from a silent gap into a red test.

## Alternatives rejected

- One class per "look for" item. About 3 times the text, and one pull request cannot hold it.
- The agent key inside each `class` text. It ties the exam to agent numbering, which ADR-0078 rejects.
- No guard test. The gap stays silent.

## Accepted risks

- One plant stands for a whole check group: an agent that finds SQL injection but misses HTML injection still scores full marks on A03. Other kinds go to the holdout fixtures of P2-02.
- A new "look for" item inside an existing row or number does not trip the guard test.
- One missed defect moves recall by about 5.6 points (security) or 7.7 points (code).

## Sources

- `plugins/anomaly/agents/security.md` and `plugins/anomaly/agents/code.md` at `68b80a5b` (the check rows and numbers).
- One `anomaly bench run code` on 2026-12-09 at commit `991d5168` (10 of 10 found, recall 100%, precision 91%); the run command is ADR-0085.
- ADR-0078 (defect class and fixture format); ADR-0085 (bench run).

Amended 2026-12-25: the class map now also covers the feature agent: the numbered checks of its ticket-mode checklist, the numbered steps of rules mode and the known phrases of cumulative mode. Cumulative mode has no numbered checks, so there the guard does not notice a new check in the cumulative line, but does notice a removed or reworded one, and a new verdict line. The feature checks with no planted defect are named exclusions too, each with its reason in the docstring of the guard test.

Amended 2026-12-25: the class map now also covers the docs agent: the numbered checks of `## Checks` in `plugins/anomaly/agents/docs.md` and the phrase on the `adr/` folder of every work unit. Two things have no planted defect: checks 1 to 3, because `docs scan` owns them, and a decision recorded only in part, because it is a Low finding, under `BENCH_FOUND_FLOOR`. Neither is a numbered item of `## Checks`, so both are named in the docstring of the guard test and are not in its exclusion set.

Amended 2026-12-26: the code and security agents now also have a holdout set (ADR-0115); the feature, docs and plan agents have none. A holdout set plants classes of the same map, each once, and need not plant every class; the guard test checks both.
