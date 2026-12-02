---
name: slice
description: Slash-only skill, started as /anomaly:slice. Cuts stories.md and decisions.md into self-contained tickets after the owner approves a numbered list, checks the set and ends at the tickets gate.
disable-model-invocation: true
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" *)
---

# slice

Started by the user as `/anomaly:slice <work unit>`; the model never starts it. Ids in brackets are for the rule trace. The ticket shape, the status words and the next-step line are in [formats.md](../../docs/formats.md); the stage end and `/clear` are in [boundaries.md](../../docs/boundaries.md). Repeat neither. The issue source and the tracker are read only; a page the user wants there is handed over as markdown, never written. [N11, T15]

## The CLI calls

One plain command each, exactly in this form: no chains, inline code, pipe into an interpreter, heredoc or redirection. Free text goes in single quotes; write a ' as ’. No `python`: try `python3`. Leave `--home` as written; unfilled, it falls back to the default home.

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" worklog start <work unit> slice --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ports --home '${user_config.home}' --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" check slice <work unit folder> --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" risk --paths <path> --home '${user_config.home}' --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ticket gate <ticket> --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" log add <work unit folder> --stage slice '<text>' --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" worklog add --feature <work unit> --stage slice --session ${CLAUDE_SESSION_ID} --docs <work unit folder> --home '${user_config.home}'
```

## Before it writes

1. The argument is the work unit key. Read `.anomaly/<work unit>/stories.md`, `decisions.md` and any `explore.md` in full; a proof-kind tag in `stories.md` or an `explore.md`: load [KINDS.md](KINDS.md). No `stories.md`: look the unit up in `work-units.jsonl` in `${user_config.home}` (unfilled: the default home) and in other repos' `.anomaly/` before calling it missing. Found in another repo: say the unit folder path and to run `/anomaly:slice` there, then stop; found only in `work-units.jsonl`: say the stages and dates it shows, ask where the folder is, then stop; found nowhere: stop and offer `/anomaly:specify <work unit>`. [T3] `worklog start`, then `ports`. Make sure `.anomaly/` is in `.git/info/exclude`. [C8]
2. Read the glossary file (default `CONTEXT.md`) and the ADRs of every branch, and use their words. [T4] Read the code through the `gather` port; one search per ticket shows whether it is already built. [Q6]
3. When the stories or decisions list the rows of a ledger (rules, seams, migrations), make the row → ticket table first, one owning ticket per row. [N5]
4. Draft the slices.
   - A prefactor or a spike goes first (with `explore.md`, after the look ticket 01: KINDS.md); the tickets that need it are blocked by it. [T5]
   - Each slice is vertical, through every layer, and checkable alone. [T6, T7]
   - A wide refactor: expand, migrate in batches, contract. [T10]
   - A docs repo: a slice is one complete change with its `Tests:` check. [N10]
5. Show a numbered list: title, blocked by, covers, tests. Ask about the size, the edges, and what to merge or split. Iterate until the user approves it; nothing is written before the approval. [T11] `command byte_caps` set: run it, list each ticket's expected bytes per capped file, ask one approval for every cap raise, then add them to `decisions.md` as one `D-n` each ticket copies, in formats.md's shape: the raises (path, actor, new budget), `Why:` the expected bytes, `Source: user, <date>`; unset: skip the list. [AC-29] Give the unit's estimated changed lines; above the `budget mr_lines` line of `ports`, propose a split into two units, for the user to decide. [AC-48]

## Write the tickets

Write each `tickets/NN-slug.md` with Write, from 01, in dependency order, in the shape of [formats.md](../../docs/formats.md), the key line included (the line the `key_line` port names). [T12, T16, C1]

- Self-contained: `build` reads only the ticket and `seams.md`. Copy every AC it covers, verbatim, and the `D-n` lines it needs. [N1, C4]
- Every `Covers:` AC has a `Tests:` level; every story AC is in some `Covers:`. [N2, P5]
- No line numbers: write no `path:NN` anchor outside a copied `- D-n:` line and fenced code. Use paths and symbols. A copied decision keeps its `Source:` word for word, `file:line` included. [N3, T17]
- A prototype snippet that encodes a decision may go in fenced code. [T18]
- `Status:` only `ready-for-agent`, or `ready-for-human` with its reason, for work only a person can do. [Q1, Q4, Q10]
- Add `Gate:` when a date or an outside step blocks the ticket. [N6]
- A ticket that changes a rule gets `Restates:`, the files that repeat it, found by a grep for each wording of the rule (its key terms, its synonyms, its id) in skills, agents, docs and the README. [N4]
- `Model:` is `implement_wide` when the ticket has `Restates:` or its `Touches:` names a seam another ticket owns, in `seams.md` or in the seam row → ticket table of step 3; else `implement`. [AC-13, D-14]
- `Out of scope:` names the sibling ticket that owns the next thing. [Q13]
- Each `T-n` term line and each ADR draft (`.anomaly/<work unit>/adr/…`, written by `specify`) lands in the first ticket that needs it; an ADR draft is named in its `Touches:`, a `T-n` line is not: the glossary file is left to the finish docs pass. `Touches:` names `README.md` or the glossary file only when a `docs` AC makes it the deliverable; `check slice` warns on one with no `docs` AC. [AC-23, AC-5]
- It never writes the lines formats.md lists as written later (`Result:` and the rest). [T16]
- A ticket over 5 KB, copied lines not counted, is a warning: suggest a split. [N7]

## The checks and the gate

1. `check slice`. Exit 1 stops the skill before the review: fix each error line. `warning:` lines, the `wave N:` lines and the `critical path:` line go into the handoff. [N8]
2. Run `anomaly:review` in mode `tickets` with the work unit folder. [N8]
3. A Blocker stops the skill before it offers the next build step. List every other finding in the handoff. After a fix, ask `anomaly:review` for a delta round with the work unit folder, and say when this is the session's last review so `lens tally sum` runs.

## After the gate

1. `log add`, stage `slice`: one line per gate result (the `check slice` result, the review verdict). `log.md` lines carry no cost numbers. [G17]
2. `worklog add`, stage `slice`. [N9]
3. Count the tickets whose status is `ready-for-agent`, whatever their blockers, because conduct builds a chain in order; skip `ready-for-human`, `needs-info`, `wontfix` and any other status. [C6]
4. Name the next step by that count: `/anomaly:conduct <work unit>` for 2 or more, `/anomaly:build <work unit> <NN>` for exactly 1 when `ticket gate` passes it (its ticket number), no command for none or for a single ticket that the gate holds. [AC-4, D-18]
5. When step 4 names a command, if the host can start a session, propose a new session that runs that command and start it only on the user's yes, as boundaries.md says. Otherwise, with that command, offer `/clear` once, as boundaries.md says, then the command; never run `/clear`. [AC-5, D-33]
