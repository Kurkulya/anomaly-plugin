# ADR-0078: A planted defect names a defect class of its lens, and the fixture format is stable

Status: Proposed · Date: 2026-12-08 · Owner: VK · Revisit-by: 2027-03-08

Decision: a planted defect is tied to a defect class of its lens (one kind of fault the lens must catch), held in an optional text field `class` of `defects.json`, never to a line of an agent file. A fixture plants one defect per class, plus 1 decoy per 3 planted defects. The fixture format is documented as stable. The plugin ships fixtures only for its own agents; a user keeps a fixture for an added reviewer in their own repository and passes its path to `bench score`.
Why: a fixture that mirrors one agent file changes with every prompt rewrite, so scores before and after cannot be compared, and a reviewer added through the `reviewers` port has no exam at all. `bench score` reads finding lines and a defect list from any path and knows no agent, so one format can serve every reviewer.
Revisit: when a profile key for fixture folders is asked for; when a second fixture language is needed; or 2027-03-08.

## Context

At `f412ca09` the fixtures under `plugins/anomaly/tests/bench/` hold about 10 planted defects each, picked by hand. A lookup on 2026-12-08 compared the checks of the agent files with the planted defects: about 12 checks of the code, feature and security agents have no planted defect, and the plan agent has no fixture. 23 commits touch the code, feature, security and plan agent files since the fixtures were last changed on 2026-10-07 (`git log --oneline --since=2026-10-07 f412ca09` on the 4 files).

`defects.json` has a `rule` field. It is a match key: `matches` in `plugins/anomaly/anomaly_loop/bench.py` counts a finding as a hit when its problem or fix text quotes the rule id as a whole word, at any place. Rules mode of the feature reviewer needs this.

The `reviewers` port adds reviewers beside the core ones. No rule of the review skill says which line shape an added reviewer prints.

## Decision

- Each lens has a short list of defect classes. The checks of today's agent files are the first source of the list.
- A planted defect may carry `class`, a text field. `bench score` checks that it is text and never matches a finding on it. `rule` keeps its meaning.
- A new or rewritten fixture plants one defect per class of its lens, plus 1 decoy per 3 planted defects.
- The reference documents every field of `defects.json` and says the format is stable.
- `bench score` scores any agent that prints the finding line. The reference says so.
- The plugin's own fixtures are Python only. A user's fixture lives outside the plugin.
- No profile key points to a fixture folder.

## Why

- The exam belongs to the job of the lens, not to one prompt. A prompt or model experiment then has the same exam on both sides.
- A label must not change a score. A class held in `rule` would let a finding match by word alone and raise recall.
- One shape that the user adapts keeps user data out of the plugin and needs no new setting.

## Alternatives rejected

- One planted defect per rule of the agent file. Each prompt change can move the recall denominator.
- The class in the `rule` field. It changes matching.
- A fixed 10 planted defects per fixture. That size is how 12 checks ended with no planted defect.
- A profile key with a fixture folder per reviewer. A new key and more code for a case a path argument already covers.
- A second fixture language now. It doubles the fixture work before a first score exists.

## Accepted risks

- The class list is updated by hand. A new agent check gets no planted defect until someone adds its class.
- A documented format is hard to change later.
- A score on Python fixtures may not hold for a change in another language.
- With one planted defect per class, one missed defect moves recall by 8 to 11 points.

## Sources

- `plugins/anomaly/anomaly_loop/bench.py` at `f412ca09` (`parse_item`, `load_fixture`, `matches`, `names_rule`).
- `plugins/anomaly/skills/review/SKILL.md` at `f412ca09` (the `reviewers` line).
- ADR-0007 (one plugin, ports and adapters); ADR-0077 (how recall and precision are counted).
