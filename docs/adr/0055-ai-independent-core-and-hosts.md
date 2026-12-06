# ADR-0055: AI-independent `anomaly` CLI core and thin `host` integrations

Status: Accepted; supersedes ADR-0024; partly supersedes ADR-0001 (environment-variable precedence and default throwaway `data` folder), ADR-0020 (`terms-grep` `file:` scheme), ADR-0048 (`survey` and `ui-check` untrusted-read plus write/shell overlap; the `ui-check` half is partly superseded by ADR-0059), and ADR-0049 (the single-sentence `. `/`; ` split in `rule_sentences`); partly superseded by ADR-0070 (the `CLAUDE_PLUGIN_DATA` step of decision 3, `paths.resolve_data`) · Date: 2026-11-30 · Owner: VK · Revisit-by: 2027-02-28

Decision: `anomaly` becomes a standalone stdlib-only CLI installed via a root `pyproject.toml`, keeping `plugins/anomaly/{anomaly_loop,skills,agents}/` flat and single-tree in git with neutral prompt bodies (`anomaly <cmd>`), while isolating AI-runtime specifics behind a 5-plug `Host` interface under `plugins/anomaly/anomaly_loop/hosts/<host>/`. The feedback loop splits into a universal CLI-logged tier (active on every host on day 1) and an optional per-host transcript tier (`measure`, `trends`, token/time `verdict`) that never pools rows across hosts.
Why: `44` of `50` Python modules in `anomaly_loop/` and all `14` `MODEL_ROLES` already carry little or no Claude coupling, while renaming packages or moving `plugins/anomaly/skills/` would break `64` test imports and reset `gitrepo.py`'s non-`--follow` commit history (`56`-day unused-skill and `14`-day churn-grace clocks). Separating `host` (the AI runtime) from `adapter` (a `ports.py` tool value, `CONTEXT.md`) lets Claude Code, Antigravity, Codex, Cursor, and plain terminals share one codebase and one `<home>` without cross-host metric or model contamination.
Revisit: after Phase 3's live smoke test on Antigravity, when a third host integration lands, or 2027-02-28.

## Context

At commit `f2878dc`, `plugins/anomaly/` holds `50` Python modules (`15,680` LOC, stdlib-only Python 3.13+), `48` test files (`2,355` tests), `18` skills, and `14` agents:

- `27` modules are already host-neutral, `17` touch thin Claude wrappers, and `6` own Claude-specific formats (`metrics.py`, `scans.py`, `paths.py`, `constants.py` prices/defaults, `bench.py` `claude -p` replay, and `subagent_gate.py`).
- `18` skills hardcode `python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py"`, `--home '${user_config.home}'` (`76` hits, subject to ADR-0001's unfilled-placeholder split-brain), `--data "${CLAUDE_PLUGIN_DATA}"` (`50` hits), `--session ${CLAUDE_SESSION_ID}` (`23` hits), `SendMessage` (`16` hits), and `SubagentHandback` (`7` hits).
- In `CONTEXT.md`, **adapter** already means the environment value injected into a pipeline `port` (`ports.py`). Calling AI runtimes "adapters" would give one word two meanings.
- `gitrepo.py:11-12` reads path history without `--follow`, so moving `plugins/anomaly/skills/` to the repository root would reset every skill's first-commit date and restart `flags.py`'s `14`-day churn grace and `56`-day unused-skill windows.
- `0` of `43` calendar experiments reached `keep` (ADR-0040), and pooling sessions from different AI hosts into one `weighted tokens` or `active minutes` window would mix incompatible tokenizers, prompt caches, and subagent overhead.
- Sharing one `<home>/profile.md` across hosts breaks non-Claude subagent dispatch if `ports` prints Claude's `sonnet medium` or `opus` on a host whose subagent API accepts only host-specific tiers (such as Antigravity's `inherit`, `pro`, `flash`, `flash_lite`).

## Decision

1. **Terminology and repository layout.**
   - An AI runtime (`claude`, `antigravity`, `codex`, `cursor`) is a **host**, never an adapter.
   - Keep `plugins/anomaly/anomaly_loop/` flat (no split into nested `pipeline/` or `loop/` subpackages) and keep `plugins/anomaly/{skills,agents}/` in place. Expose `anomaly = "anomaly_loop.cli:main"` from a root `pyproject.toml` (`package-dir = {"": "plugins/anomaly"}`).
   - Place host modules under `plugins/anomaly/anomaly_loop/hosts/<host>/` behind a pure-data protocol in `hosts/base.py` covering five plugs: (1) packaging/frontmatter install, (2) optional hooks, (3) optional transcript importer, (4) role defaults + model validation + host capabilities, and (5) optional headless runner for `bench replay`.

2. **Two-tier feedback loop and `metrics.jsonl` contract.**
   - **Universal tier (every host, zero parser code):** `observe`, `assess`, `worklog` (`work-units.jsonl` -> elapsed minutes per merged ticket), `lens tally` (`lenses.jsonl`), `ADR-0054` weekly sighting alarms, rare-event recurrence verdicts, and `bench score`/`bench facts`.
   - **Optional transcript tier (partitioned by `host`):** `<home>/metrics.jsonl` upserts by `(host, session_id)`; legacy rows without `host` read as `'claude'`. Six fields are mandatory on every row: `host`, `session_id`, `first_ts`, `last_ts`, `wall_min`, and `active_min`. Any capability a host cannot observe (`denials`, `interrupts`, `weighted`, `cache_write_5m/1h`, `skills_invoked`) is written as `None` (never `0` or `{}`), so `trends.py` and `verdict.py` drop unobserved values and report `unknown` when fewer than `VERDICT_MIN_SAMPLES` exist.
   - `trends.py` and `verdict.py` filter rows to one target `host` and never pool across hosts. `flags.unused_skills` unions non-`None` `skills_invoked` across all hosts so a skill used on one host is not proposed for removal on another.

3. **Runtime host, home, data, and session discovery (partly supersedes ADR-0001).**
   - `paths.resolve_host`: `--host` -> `ANOMALY_HOST` -> live AI environment (`ANTIGRAVITY_AGENT` -> `'antigravity'`, `CLAUDECODE` or `CLAUDE_PLUGIN_ROOT` -> `'claude'`, `CODEX_SANDBOX` or `CODEX_CI` -> `'codex'`, `CURSOR_TRACE_ID` -> `'cursor'`) -> `profile.md` `default_host:` -> `'claude'`.
   - `paths.resolve_home`: `--home` -> `ANOMALY_HOME` -> `CLAUDE_PLUGIN_OPTION_HOME` -> `~/.claude/anomaly`.
   - `paths.resolve_data`: `--data` -> `ANOMALY_DATA` -> `CLAUDE_PLUGIN_DATA` -> OS-local cache folder outside `home` (`%LOCALAPPDATA%/anomaly/data` on Windows, `${XDG_CACHE_HOME:-~/.cache}/anomaly` on POSIX), preserving `not data.is_relative_to(home)`.
   - Drop `--home` and `--data` from all skill CLI lines. Keep `--session <session-id>`, falling back to `ANOMALY_SESSION_ID` -> `ANTIGRAVITY_CONVERSATION_ID` -> `CLAUDE_SESSION_ID` -> a `session:` token minted by `worklog start`, `build start`, or `review start`.

4. **`MODEL_ROLES` and pricing.**
   - Keep the `14` `MODEL_ROLES` and `MODEL_FALLBACKS` in `constants.py` as the sole capability abstraction (no extra `fast`/`balanced`/`deep` tier layer).
   - Each `hosts/<host>/` supplies its default role map, `valid_model()`, and environment-override warnings.
   - `profile.md` and repo override files accept `models.<host>:` per host; bare `models:` aliases `models.claude:` so existing Claude profiles stay valid without leaking Claude model strings into other hosts.
   - Move `PRICES`, `LONG_PROMPT_PRICES`, and `MODEL_FACTORS` out of `constants.py` into `anomaly_loop/data/prices.json`.

5. **Capability-gated orchestration and single-tree packaging.**
   - Keep ticket files and git branches as the durable pipeline state bus. Keep `agents/runner.md` and warm subagent resume in Core, gated by `ports` host lines (`host subagent_resume = true|false`, `host nested_subagents = true|false`) with fresh-agent and existing `RUNNER.md` inline `build` fallbacks.
   - Keep one canonical Markdown tree in `plugins/anomaly/{skills,agents}/` with neutral prompt bodies (zero `${CLAUDE_*}` or `SubagentHandback` in bodies) so `.claude-plugin/marketplace.json` continues to work directly from git with zero duplicated Markdown files.
   - On Claude, `SessionStart` (`startup|resume`) injects `anomaly session: <uuid>` from hook stdin JSON, and `conduct`/`build` `start` prints the `SubagentHandback` and `waiting:` host notes from `hosts/claude/`. `anomaly host install <host>` strips or maps `allowed-tools`, `tools`, and `disallowedTools` frontmatter when installing to non-Claude host directories (such as `~/.agents/skills/`).

6. **Prompt test rules (partly supersedes ADR-0049; keeps ADR-0050).**
   - Keep `SkillFileTest.ACTOR_BUDGETS` (ADR-0050), using the ~12 KB freed by removing `${CLAUDE_*}` boilerplate for clearer multi-sentence steps.
   - Amend `rule_sentences` (`plugins/anomaly/tests/test_cli.py:1744`) to split on bullet, numbered-step, and paragraph boundaries (`\n\s*(?:[-*]|\d+\.)\s|\n\n`) instead of `. ` and `; `, so steps can use short plain-English sentences without breaking behavioral key-token checks. Strip inline `[AC-xx]`/`[Ixx]` trace tags from runtime skill files in Phase 3.

7. **Pre-migration trim, security hardening, and Python API rule (supersedes ADR-0024; partly supersedes ADR-0020 and ADR-0048).**
   - Move `skills/pilot/` to `hosts/claude/skills/pilot/`.
   - Delete dead `worklog report` and `conduct status` (`0` callers in skills or agents) and delete `upstream` (`upstream.py`, its `ports` entry, and its `calibrate` step), superseding ADR-0024.
   - Keep `pkg-facts` and `terms-grep` for `research`, replacing `terms_grep.py`'s `file:` URL scheme with an explicit `--file` option and blocking loopback/private-IP HTTP redirects (closing ADR-0020's `2026-10-17` revisit item).
   - Separate untrusted web/page reads from `Bash` and `Write` in `agents/survey.md` and `agents/ui-check.md` (closing ADR-0048's accepted risk; the `ui-check` half is partly superseded by ADR-0059, which replaces `disallowedTools` with an explicit `tools:` allowlist keeping `Bash` and `Write` while dropping inherited connectors).
   - Every function in `hosts/base.py` and every module touched in Phases 1–2 must return plain Python dataclasses or dicts without calling `print()` or `sys.exit()`, keeping untouched modules unchanged until an MCP server or Python wave runner calls them.

## Why

- **Zero artificial churn:** Keeping `anomaly_loop/` flat under `plugins/anomaly/` preserves `64` test imports, `mock.patch` targets, `79` tracked doc references, `.claude-plugin/marketplace.json`, and `gitrepo.py` commit history.
- **No cross-host corruption:** Partitioning `metrics.jsonl` consumers by `host`, encoding unobserved fields as `None`, and scoping `models.<host>:` let one developer use Claude Code and Antigravity on the same `<home>` safely.
- **No Claude speed or cost regression:** Capability-gated warm resume preserves prompt-cache reads (`52.6%` of Claude build dollars in ADR-0048) and isolated `runner` waves on both Claude and Antigravity while giving stateless hosts deterministic inline fallbacks.
- **Multi-model instruction clarity:** Relaxing `rule_sentences` from single sentences to single bullets removes the test constraint that forced 6-clause colon chains, improving compliance on smaller and non-Claude models within ADR-0050's existing byte budgets.

## Alternatives rejected

- **Rename and split `anomaly_loop/` into `anomaly_core/{pipeline,loop,models,contracts}/` at repo root:** Breaks `64` test imports and `mock.patch` paths, invalidates tracked citations, and resets `gitrepo.py`'s `56`-day unused-skill and `14`-day churn clocks across all `18` skills.
- **Call AI runtimes `adapters/`:** Collides with `CONTEXT.md`'s settled definition of **adapter** (`ports.py`).
- **Require a `TranscriptImporter` for every host, or pool all hosts in `verdict.py`:** Blocks new hosts on fragile internal IDE log parsers, while pooling mixes incompatible token weights and runtimes.
- **Add abstract `fast`/`balanced`/`deep` model tiers above `MODEL_ROLES`:** `MODEL_ROLES` already abstracts dispatch intent; a middle tier adds vocabulary while losing per-role effort control.
- **Force cold stateless subagent dispatches on every host:** Loses warm prompt-cache reads on delta reviews and Blocker/High fix rounds on Claude and triggers ADR-0040's A/B gate without benefit.
- **Commit a second generated Claude Markdown tree or gitignore `./plugins/anomaly`:** Either doubles every prompt diff in git or breaks direct GitHub `/plugin install` via `.claude-plugin/marketplace.json`.
- **Delete `pkg-facts` and `terms-grep`:** Both are stdlib-only and actively prove registry and terms claims in `skills/research/SKILL.md`.

## Accepted risks

- [ ] Splitting session volume across two or more hosts reduces per-host sample counts for calendar `verdict` runs even further below ADR-0009's `20`-session window; pipeline levers continue to rely on `work-units.jsonl`, direct measures, and `bench`. Owner: VK · revisit 2027-02-28.
- [ ] Relaxing `rule_sentences` from one sentence to one bullet/step lets a multi-sentence bullet pass if key tokens split across two sentences with an unintended negation between them. Owner: VK · revisit 2027-02-28.
- [ ] Keeping `allowed-tools` and `tools` in `plugins/anomaly/` YAML frontmatter leaves harmless Claude frontmatter keys visible if a non-Claude host reads raw repo files directly instead of running `anomaly host install <host>`. Owner: VK · revisit 2027-02-28.
- [ ] Plain-terminal calls without `--host` or `ANOMALY_HOST` default to `profile.default_host` (else `'claude'`), so a user who switches primary AI hosts must set `default_host:` in `profile.md` for flagless terminal `digest`/`measure` runs to follow. Owner: VK · revisit 2027-02-28.
- [ ] Removing `upstream` drops the CLI helper for installed-copy users to file structured GitHub issues (ADR-0024); external users file standard GitHub issues directly. Owner: VK · revisit 2027-02-28.

## Revisit

After Phase 3's live smoke test of a neutralized skill (`review` or `build`) on Antigravity, when a third host integration (`codex` or `cursor`) is added, or 2027-02-28.

## Sources

Repo baseline at `f2878dc`; ADR-0001, ADR-0002, ADR-0007, ADR-0009, ADR-0020, ADR-0024, ADR-0034, ADR-0039, ADR-0040, ADR-0048, ADR-0049, ADR-0050, ADR-0054.
