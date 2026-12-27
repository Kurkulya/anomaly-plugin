# ADR-0027: The repo override file sets port adapters and model roles

Status: Accepted; partly supersedes ADR-0007 ("Adapters are values in `profile.md`") · Date: 2026-10-20 · Owner: VK · Revisit-by: 2027-01-20

Decision: the personal override file `<home>/repos/<repo>.md` may set the profile keys that feed `ports` (`implementers`, `test_writers`, `conventions`, `reviewers`, `gather`, `tracker`, `issue_source`, `ci`, `mr_tool`, `commit_style`, `branch_pattern`, `verify_ui`, `key_line`, `adr_folder`, `upstream_tool`) and `models`, written exactly as in `profile.md`; a set value wins over the profile, a map merges per entry, and `none` means "ignore the profile": the core default, or for a stack entry the line without a stack. Every command resolves the ports through the repo of its folder (default the cwd).
Why: one home holds one backlog and one metrics file (ADR-0001), but a work profile and a personal repo need different adapters: with `mr_tool: glab` and `ci: glab` in the profile, the pipeline ran GitLab tools on a GitHub repo, and the only way out was a second home that splits the backlog. ADR-0007 already ranks the repo layer above profile adapters; the code applied that only to commands.
Revisit: when a key outside this list needs a per-repo value, when a third source of adapters is proposed, or 2027-01-20.

## Context

ADR-0007 put adapters in `profile.md` and the repo's commands in the repo layer: what the repo documents itself, plus a personal file `<home>/repos/<repo>.md` that fills gaps and is never committed. Its precedence is org policy > repo layer > profile adapters > core defaults, but `ports.resolve` built the ports from the profile values only, and the override file held only commands, `base`, `ui_check` app facts and `risk_patterns`. On a machine whose profile is set for work (GitLab merge requests, a Jira issue source, Jira context skills in `gather`), a personal GitHub repo in the same home got those adapters too. Most commands call `resolve(home)` with the cwd, and `key_line` and `adr_folder` took no folder at all, so even a per-repo value would not have reached `mr`, `ci`, `lens`, `upstream`, `check stories` or `ticket show`. The frontmatter parser reads one level, so a nested `ports:` block holding `implementers:` would lose its grouping.

## Decision

- Keys: the fifteen port keys above and `models`. `ticket_key`, `build_skills`, `plugin_repo`, `upstream_repo` and `glossary_file` stay home-wide: `metrics`, `trends` and `calibrate` read them across all sessions with no repo.
- Shape: flat top-level keys beside the existing command keys, the same names and shape as in `profile.md`, so a line copies between the files unchanged.
- Precedence per key: a set override value, then `profile.md`, then the core default. Blank or `<placeholder>` counts as not set. `none` (any case, override file only) sets the port, a line without a stack or a model role to its core default; a stack entry set to `none` removes the profile's entry, so its per-stack line is not printed and the stack uses the line without a stack, which may be the profile's; a `review_*` role set to `none` falls back to `review`, as an unset one does; no adapter can be named `none`.
- Maps (`implementers`, `test_writers`, `conventions`, `models`): per entry; unnamed entries keep the profile's value.
- One merge: the override's values are laid over the profile values before the ports and models are resolved; `ports.resolve`, `key_line` and `adr_folder` take the folder (default the cwd; `docs scan` passes its `--repo`), and outside any repository the file of the folder's own name is read, as for commands.
- Output: sources `override` and `core default + override`; one `repo unknown = <key> [override]` line per key the file does not know, in file order, exit 0.
- Missing keys are still counted from `profile.md` only.
- Privacy: in every `<home>/repos/*.md`, the keys `profile_markers` reads (`implementers`, `test_writers`, `conventions`, `reviewers`, `gather`, `mr_tool`, `verify_ui`, `ci`, `upstream_tool`) give markers under its identifier rules, which join the upstream report check (ADR-0003).

## Why

The override file is already personal, per repository and outside the team repos, so it is the place ADR-0007 named for repo-specific values; it needed only to accept the adapter keys. Copying the profile's own shape costs no parser and no new format to learn. Per-entry merge means a repo writes only what differs. `none` is needed because blank already means "not set": without it a repo could not drop a work-only adapter. Resolving through the folder in one place keeps `ports` and the commands that act on its values in agreement.

## Alternatives rejected

- A second home per repo: no code change, but anomalies, metrics and work units split again, which is what moving the repo to one machine fixed.
- A `repos:` map inside `profile.md`: rejected by ADR-0007, because repo facts change with the repo.
- A nested `ports:` block in the override file: the one-level parser flattens `implementers:` and `models:` inside it.
- Only `ports --repo` showing the override: `mr` would still run the profile's tool while `ports` names the override.
- Every profile key overridable: `ticket_key` and `build_skills` are read with no repo, so a per-repo value has nothing to apply to.
- A whole-map replace: a repo that overrides one stack would silently lose the others.
- A notice when a command runs outside a repository and falls back to `profile.md`: outside a repository there is no override file to miss, so `profile.md` is the right answer, and a notice would print on every such run.

## Accepted risks

- [ ] The two callers that have no folder of their own (`lens tally add`, `upstream`) read the override file of the cwd's repository, so run from another repository they take its `reviewers` or `upstream_tool`, and say nothing. Owner: VK · Revisit: 2027-01-20.
- [ ] This repo's metrics still use the profile's `ticket_key`, so its `no-ticket` keys are not counted as keys. Owner: VK · Revisit: 2027-01-20.
- [ ] The markers of every override file apply to every upstream report, so a work repo's agent name also refuses a report about another repo that holds it. Owner: VK · Revisit: 2027-01-20.
- [ ] An override file's non-marker keys (commands, `ui_check`, an unknown key such as `upstream_repo`) give no privacy markers, so an org name only there passes the upstream check; the repo-layer name check still catches the repository name. Owner: VK · Revisit: 2027-01-20.
- [x] The known-key list must follow every new port key; a key added to `PORTS` but not to it prints as `repo unknown`. Closed by construction: the list follows `PORTS` through `constants.OVERRIDE_KEYS`. Owner: VK · Revisit: 2027-01-20.

## Sources

- `46855e0` (ADR-0007, the repo layer and the ports).
- `b30df88` (the upstream port; `repo_layer_names` reads the override file names for the privacy check).
- `c308b49` (main at the time of writing).

Amended 2026-12-27: the port keys are those of `PORTS`, now 16, not fifteen, and the override file may set `user_stops` too (`OVERRIDE_KEYS` in `plugins/anomaly/anomaly_loop/constants.py`). The `upstream` command and its port are removed (`VERSION_TABLE` in `plugins/anomaly/anomaly_loop/upgrade.py`), so `upstream_tool` and `upstream_repo` are no longer profile keys.
