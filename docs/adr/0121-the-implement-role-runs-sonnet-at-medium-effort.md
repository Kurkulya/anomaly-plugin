# ADR-0121: The `implement` role runs Sonnet at medium effort

Status: Accepted; replaces the wait that ADR-0048 set for this lever · Date: 2026-12-27 (decided 2026-10-28) · Owner: VK

Decision: the core default of the `implement` model role is `sonnet medium`. The implementer, the test writer and the fix agent use this role; on a ticket marked `implement_wide`, the implementer uses that role instead. A profile can name another model or effort.
Why: agents on this role cost about 24% of the build spend, and a lower effort mainly cuts thinking tokens, which are billed as output.
Revisit: when an experiment judges this role, or when a new Sonnet version becomes the default.

## Context

Written after the fact. ADR-0048 planned this lever for after the `implement_wide` experiment. Commit `785e8e69` (2026-10-28) shipped it earlier, by the user's choice, and recorded no ADR. On 2026-12-27 the home folder held no experiment for this change, so its effect on cost and quality was never judged.

## Alternatives rejected

- Wait for the `implement_wide` experiment, as ADR-0048 planned: the saving comes later.

## Accepted risks

- [ ] The effect is not proven: two changes shared one metric window, and no verdict exists. Owner: VK.
- [ ] A lower effort can cause more fix rounds. Owner: VK.

## Sources

ADR-0018, ADR-0048. Commit `785e8e69`.
