---
name: pilot
description: Drives one work unit's conduct sessions to the ready gate in the desktop app: starts, clears and re-sends them as `conduct next` says at each wake. Model-invocable; acts only on an explicit request from the user.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" *)
---

# pilot

Explicit request only. [AC-50] The pilot drives a unit's conduct sessions; the user answers inside them. [T-3]

`<unit>`: the unit folder by absolute path in the main checkout. `<main>`: the main checkout.

## The CLI calls

One plain command each, exactly this form: no chains, inline code, heredoc or redirection. No `python`: try `python3`. Leave `--home` as written; unfilled, it falls back to the default home. Never pass `--context`: the pilot sees no context figure. [D-67]

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" conduct next <unit> --json --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" mr show <unit> --repo <main> --home '${user_config.home}'
```

## Start

1. No session tools (the desktop app's tools that start, clear and wake a session): say the pilot needs the desktop app and its session tools, and stop. [AC-52]
2. Start a conduct session for the unit with `wake_when_done`, a wake on its turn end, and send it `/anomaly:conduct <unit> pilot`. With the argument `pilot`, conduct prints its fresh-session card as plain text, no chip, so no click starts a second conduct session. [AC-50, D-9, D-68]
3. A refused start or clear: show the fresh-session card (conduct's [KICKOFF.md](../conduct/KICKOFF.md), filled as conduct's step 16 fills it) and stop. [AC-52, D-9]

Risk: in the default permission mode each `clear_session` asks the user; a run with no clicks needs auto mode. [D-43]

## At each wake

4. `conduct next` and act on its `action`. [AC-50, D-9]
5. `fresh_session`: clear the conduct session (`clear_session`) and send it `/anomaly:conduct <unit> pilot` again; conduct rebuilds its state from the unit's files. Once per `at`: a repeated `at` means conduct stopped again before any new log line, so report that and wait for the next wake; never clear twice. [AC-51, D-67, D-68]
6. `ask_user`: wait for the next wake while the user answers in the conduct session. [AC-51, D-9]
7. `finish`: `mr show` first. A `finish` on a unit whose mr.md has a `Ready:` line is a stop, never a new Finish: report it and end. No CLI call prints that line; `mr ready` writes it when it marks the MR ready, so a `state:` line without `draft` stands for it. A draft, or exit 2 (the `mr` core default, no `origin`, no MR yet): step 8. [Amended 2026-10-24]
8. `wave`, or `finish` with no `Ready:` line: conduct stopped where `conduct next` sees no stop (a red tip, a scope change, the ready gate); report the action and wait for the next wake, as for `ask_user`. [D-71]
9. `done`: report it and end; the MR is ready on the tip. [AC-51]
