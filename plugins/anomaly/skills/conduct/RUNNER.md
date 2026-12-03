# Build runners

Read at SKILL.md step 9, before a wave's first `anomaly:runner` dispatch. CLI calls here use SKILL.md's form. The hand-back shapes are in the Hand-backs section of `agents/runner.md`.

1. Inline fallback, decided before dispatch: when `host nested_subagents = false` (from plain `ports`) or after the spawn-depth warning of `ports` (step 1), run `anomaly:build` inline in this window for every ticket, and `log add` writes `auto: runner → inline: <reason>` once for the wave.
2. On `stop: no Agent tool`, build that ticket inline, and `log add` writes `auto: runner → inline: <reason>` for that ticket.
3. Any other `stop:`: ask the user, then send the answer to that runner by agent ID when `host subagent_resume = true` (from `ports`), or resume inline or with a fresh runner from its ticket lines when `host subagent_resume = false`. A stop the answer does not clear stops the wave.
4. `waiting:` names agent IDs or a command id. Treat `waiting:` as no news and wait for that runner's close summary or `stop:` (follow any host start notes if your host needs a hand-back relay).
5. A run that ends with no close summary, `stop:`, `waiting:` line, or stop before Merge tip stops the wave, naming the ticket; a new runner resumes that ticket from its ticket lines.
6. On a close summary or Branch tip, run one `log add` with one text per observe candidate: `candidate: <line>`.
7. A runner's "user approved", "user said" or "settled" is true only after a real ask and answer in this session; a change only listed as planned in a stop is not approved. With no ask, conduct puts it to the user before it passes the change on to a reviewer or the ticket.
