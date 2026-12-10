# ADR-0089: A profile reviewer can replace the core reviewer of one lens

Status: Proposed; partly supersedes ADR-0007 (the one fixed mode "add" of the `reviewers` port); ships as a plain change though ADR-0043 calls a change to which agent runs a lever (owner's call, see Accepted risks) · Date: 2026-12-10 · Owner: VK · Revisit-by: 2027-03-10

Decision: a `<lens>: <agent>` line under `reviewers:` (a lens adapter) runs that agent in place of the core reviewer of the lens in ticket, delta and cumulative mode. Only `code` and `security` can be named; `anomaly:feature` always holds the feature lens, and combined mode always dispatches the core `anomaly:code`, never a code lens adapter (a security agent still joins on a `risk` match). An entry with no lens name is still added beside the core reviewers. `ports` prints each lens adapter as `port reviewers.<lens> = <agent>`; the tally counts it under its lens name.
Why: the `reviewers` port only adds. One team's profile lists 2 reviewers, so its build sessions ran 5 reviewer kinds per ticket, and reviewers took 541 active minutes against 135 for implementers over 10 measured build sessions (user, 2026-12-10). A team with its own code or security reviewer pays for two reviewers of the same lens.
Revisit: when a team needs a feature lens adapter, when a lens adapter misses a Blocker or High that the core reviewer of its lens would have caught, or 2027-03-10.

## Context

ADR-0007 gave every port one fixed mode, and `reviewers` the mode "add" (`docs/adr/0007-one-plugin-ports-and-adapters.md:18-19`): the profile's reviewers are joined to `anomaly:code`, `anomaly:feature` and `anomaly:security` (the `reviewers` row of `PORTS` in `plugins/anomaly/anomaly_loop/constants.py` and `combined()` in `plugins/anomaly/anomaly_loop/ports.py`, at `8a3e177a`). ADR-0074 lets a profile `none` put the port back on the core three, but no value removes one core reviewer. The per-stack ports already read `name: adapter` lines and print `port <name>.<stack>` lines (`stack_lines` and `port_lines` in `plugins/anomaly/anomaly_loop/ports.py`, at `8a3e177a`). Each core reviewer has duties tied to its agent file: `anomaly:code` loads conventions and checks the seam ledgers, `anomaly:feature` checks the ticket and runs rules mode, `anomaly:security` labels findings by OWASP category.

## Decision

- A `<lens>: <agent>` line names a lens adapter. Lenses that can be named: `code`, `security`. `feature:`, a lens named twice, a name that is not a lens, a bulleted lens line or a lens line with more than one agent is a problem line of `ports`.
- In ticket, delta and cumulative mode the lens adapter runs in place of the core agent of its lens; other lenses keep the core agent.
- Combined mode dispatches the core `anomaly:code`, never a code lens adapter, with or without a `code:` lens line; a security agent still joins on a `risk` match (ADR-0046).
- A security lens adapter joins as `anomaly:security` does: on a `risk` match in ticket and combined mode, always in cumulative mode.
- A lens adapter runs on its lens's model role (`review_code`, `review_security`); its brief states the finding line shape; a code lens adapter gets the brief content of `anomaly:code` and a line saying the lens owns those checks.
- `ports` prints `port reviewers.<lens> = <agent> [profile]` (`[override]` from the override file); the base line keeps the core reviewers no lens line replaces, then the entries with no lens name.
- The override file's `reviewers` value still replaces the profile's whole value (ADR-0027).
- A lens adapter is counted under its lens name in `review close --item` and `lens tally`; `weighted tokens without security` subtracts the tokens of `anomaly:security` and of the agent that holds the security lens, both when they differ; ports that cannot be read stop that metric.
- A profile with no lens line resolves, reviews and counts as before: a plain change under ADR-0043.

## Why

Replacing per lens removes the second reviewer of one lens and keeps the other lenses on the plugin default, so a team writes only what differs. The feature lens stays core because its checks depend on the ticket and spec formats, and prompts cannot enforce an interface (ADR-0007 Context). Combined mode stays one core reviewer because that reviewer also applies the feature checklist. Printing one line per lens reuses the per-stack line shape, so the review skill and `lens tally` read the lens from the line name with no new parse rule. Counting under the lens name keeps experiments and the digest comparable across profiles.

## Alternatives rejected

- Keep "add" only: a team keeps paying for two reviewers of one lens.
- Let any profile reviewer replace all core reviewers: the feature lens would lose its ticket checks.
- A lens adapter in combined mode: the one combined reviewer must carry the feature checklist, which only `anomaly:code` knows.
- All reviewers on one `ports` line with `<lens>: <agent>` items: a second parse rule for the same port (user, 2026-12-10).
- Merging the override file's `reviewers` per lens: existing override files would change meaning (user, 2026-12-10).
- Count a lens adapter under its adapter name: lens numbers would not compare across profiles.

## Accepted risks

- [ ] A lens adapter follows its own instructions; no code can check that it does its lens's duties (ADR-0007 accepted risk on org agents). Owner: VK · revisit 2027-03-10.
- [ ] A team's own code rules do not reach a combined-mode diff (up to 40 lines in 2 files) until the cumulative review; the way around is the repo's conventions docs, which `anomaly:code` loads in every mode. Owner: VK · revisit 2027-03-10.
- [ ] A core agent and a lens adapter share one lens name, so a tally cannot tell them apart. Owner: VK · revisit 2027-03-10.
- [ ] `weighted tokens without security` reads today's `reviewers` port for old rows, so a row from a time or repo with another security agent is judged with today's. Owner: VK · revisit 2027-03-10.
- [ ] The review skill text changes for every review, though it changes no dispatch without a lens line; ADR-0043 calls a skill edit that changes what the model does a lever, and this unit is sorted as plain on the user's call (2026-12-10). Owner: VK · revisit 2027-03-10.

## Revisit

When a team needs a feature lens adapter, when a lens adapter misses a Blocker or High that the core reviewer of its lens would have caught, or 2027-03-10.

## Sources

ADR-0007, ADR-0027, ADR-0043, ADR-0046, ADR-0074. Facts read at `origin/main` `8a3e177a`. Implementing commits: to be added at this unit's merge.
