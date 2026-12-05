# Build runners

Read at SKILL.md step 9, before a wave's first `anomaly:runner` dispatch. CLI calls here use SKILL.md's form. The hand-back shapes: the Hand-backs section of `agents/runner.md`. [AC-3, AC-5, AC-6, AC-7, AC-57, D-2, D-4, D-39, D-59]

1. Inline fallback, decided before dispatch: after the spawn-depth warning of `ports` (step 1), `anomaly:build` runs every ticket inline in this window, as before, and `log add` writes `auto: runner → inline: <reason>` once for the wave (`writable: worktrees — no`: no inline fallback, conduct stops and asks).
2. `stop: no Agent tool`: build that ticket inline, and `log add` writes `auto: runner → inline: <reason>` for that ticket (`writable: worktrees — no`: no inline fallback, conduct stops and asks).
3. Any other `stop:` but item 9's: ask the user, then send the answer to that runner by agent ID (SendMessage). A stop the answer does not clear stops the wave.
4. `waiting:` names agent IDs or a command id. A hand-back from one of the agent IDs that reaches conduct: SendMessage it verbatim to that runner by agent ID, keep no copy. A command id has no hand-back to relay, so that line, like any other `waiting:`, is no news: wait for that runner's close summary or `stop:`.
5. A run that ends with no close summary, `stop:`, `waiting:` line or stop before Merge tip stops the wave, naming the ticket; a new runner resumes that ticket from its ticket lines.
6. A close summary or Branch tip: one `log add` with one text per observe candidate, `candidate: <line>`.
7. A runner's "user approved", "user said" or "settled" is true only after a real ask and answer in this session; a change only listed as planned in a stop is not approved. With no ask, conduct puts it to the user before it passes the change on to a reviewer or the ticket.
8. The runner passes the fence card of its brief, as text, into the implement, fix, test-writer and ui-check briefs, never saved to a file. [AC-22, D-5, D-18]
9. The runner relays an agent's `blocked:` line as exactly `stop: blocked: <command> — <reason>`, naming both routes: run the command in your own terminal and rerun the ticket, or ask your admins to allow it. Conduct shows a relayed `blocked:` stop line with both routes to the user and sends that runner no answer. The ticket stops, with no resume loop. In a parallel wave the other runners finish their own ticket up to its merge, then the wave stops and asks the user. In a sequential wave that stop ends the wave and conduct asks the user. [AC-24, D-4, D-6]
