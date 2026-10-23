# Build runners

Read at SKILL.md step 9, before a wave's first `anomaly:runner` dispatch. CLI calls here use SKILL.md's form. The runner hands back a close summary, `stop: <question>` or `waiting: <agent id> <why>`. [AC-3, AC-5, AC-6, AC-7, AC-57, D-2, D-4, D-39, D-59]

1. Inline fallback, decided before dispatch: after the spawn-depth warning of `ports` (step 1), `anomaly:build` runs every ticket inline in this window, as before, and `log add` writes `auto: runner → inline: <reason>`.
2. `stop: no Agent tool`: build that ticket inline, and `log add` writes `auto: runner → inline: <reason>`.
3. Any other `stop:`: ask the user, then send the answer to that runner by agent ID (SendMessage).
4. `waiting:` is no news: wait for that runner's close summary or `stop:`.
5. A run that ends with no close summary, `stop:` or `waiting:` line stops the wave, naming the ticket; a new runner resumes that ticket from its ticket lines.
