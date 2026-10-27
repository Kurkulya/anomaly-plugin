# ADR-0049: A doc test checks a real break, not the wording

Status: Proposed · Date: 2026-10-27 · Owner: VK · Revisit-by: 2027-01-27

Decision: a test of a skill, agent or doc file stays only when it catches a real break: frontmatter that does not parse, a link or cite that does not resolve, a CLI line in a skill that does not parse, a privacy or neutrality leak, a size over budget, or a rule a behaviour depends on that is gone. Exact-wording pins are deleted. A kept rule check tests key tokens inside one rule sentence through `rule_sentences` and `assert_one_sentence`.
Why: wording pins fail on every rewrite of a sentence that keeps its meaning, so each skill edit also edits tests, and a pin passes while the rule it pins is broken elsewhere; the key-token check already exists and is the repo rule for new skill-text tests.
Revisit: when a deleted pin's rule is lost and no kept test fails (a late-catch sighting that names it); when the work deferred under `TODO(VK, revisit 2026-11-16)` moves rule decisions into code; or 2027-01-27.

## Context

The suite holds about 2,500 test methods, bench fixtures included (test_cli.py alone 342). On 2026-10-24 the roadmap counted about 175 to 200 tests that pin skill or doc wording (U4 item 38); that count is not checked again. The 2026-10-10 test audit listed 73 prose-pin tests and left the rule open, recommending to keep them all. The repo rule since then is that a skill-text test checks its key tokens inside one sentence (`rule_sentences`, `plugins/anomaly/tests/test_cli.py`, from 2002bf6); 52 tests use it.

## Decision

- Kept test kinds: frontmatter parses; links and `file:line` cites resolve; every CLI line in a skill parses; privacy and neutrality (`tests/test_neutral.py`); size (ADR-0050); a rule a behaviour depends on is present; an owned seam's text is not restated in another file (a whole-file absence check of the owner's key tokens).
- A kept rule check names its rule's key tokens inside one sentence, never a long exact phrase and never a character window.
- An exact-wording pin with no rule a behaviour depends on is deleted.
- A rule that code could decide stays in skill text in this unit; moving it into code with a code test belongs to the deferred work owned by `TODO(VK, revisit 2026-11-16)`, because it changes what a skill tells the model (ADR-0043).

## Why

- A meaning-keeping rewrite should change no test; a pin makes every such rewrite a test edit as well.
- A pin checks a sentence in one file, not the behaviour, so it passes when the rule breaks in a copy.
- The kept kinds each fail on a defect a user would see: a skill that cannot load, a dead cite, a command that does not parse, a leak, a file past its budget, a lost rule.

## Alternatives rejected

- Keep all pins (the 2026-10-10 audit's recommendation): every later skill-text cut would edit tests too.
- Keep one pin per decided wording: still pins the words, not the rule.
- Move rule decisions into code in this unit: a lever under ADR-0043, so it ships in a separate unit.

## Accepted risks

- [ ] A deleted pin may have been the only guard of a rule a behaviour depends on; each deletion was judged by hand against its rule (a CLI line, a log line a command reads, a stop or cap, a hand-back route, a worklog or review step is kept), and only the kept kinds and kept pins were probed with a deliberate break. Owner: VK · revisit 2027-01-27.
- [ ] Key-token checks pass when the tokens stay but the sentence means something else. Owner: VK · revisit 2027-01-27.

## Revisit

When a late-catch sighting names a rule whose pin was deleted; when the work owned by `TODO(VK, revisit 2026-11-16)` lands; or 2027-01-27.

## Sources

2002bf6 (`rule_sentences`), ff4572f (main at the interview).
