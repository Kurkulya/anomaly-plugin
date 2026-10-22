---
name: explore
description: Slash-only skill, started as /anomaly:explore. Finds an answer by trying, the user and one implementer looping on a throwaway branch until the user says settled, then records the result for specify.
disable-model-invocation: true
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" *)
---

# explore

Started by the user as `/anomaly:explore <work unit>`, which `interview` offers when the answer is found by trying; the model never starts it. Line shapes are in [formats.md](../../docs/formats.md), stage end and `/clear` in [boundaries.md](../../docs/boundaries.md); repeat neither.

No tickets, tests, reviews or docs: it never dispatches the test writer or a reviewer, and never edits a doc. The implementer's brief says the same.

## The CLI calls

One plain command each, exactly in this form: no chains, inline code, pipe into an interpreter, heredoc or redirection. No `python`: try `python3`. Leave `--home` as written; unfilled, it falls back to the default home.

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" worklog start <work unit> explore --home '${user_config.home}' --data "${CLAUDE_PLUGIN_DATA}"
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ports --home '${user_config.home}' --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" worklog add --feature <work unit> --stage explore --session ${CLAUDE_SESSION_ID} --docs <work unit folder> --home '${user_config.home}' --data "${CLAUDE_PLUGIN_DATA}"
```

## Start

1. The argument is the work unit key. Read `.anomaly/<work unit>/decisions.md` in full. `worklog start`, then `ports`. Make sure `.anomaly/` is in `.git/info/exclude`.
2. With no `feedback` adapter (`port feedback` prints the core default value, `[core default]` or, after `feedback: none` in the override file, `[override]`) and no app `port` fact (no `app port` line): stop before the loop and ask the user for the command that shows the result, naming the repo override key `feedback`. Never guess a command.
3. Once: `git -C <main> worktree add <wt> -b explore/<work unit> <start>`, the branch made from the repo base; `<wt>` beside `<main>`, named `<repo name>-explore-<work unit>`; `<start>` is `origin/<repo base>` (the `repo base` of `ports`) after `git fetch` (no remote: the local base). Existing: reuse the branch and its worktree. `<main>` stays on the base branch; the code work is only in `<wt>`. Then `command install` from `ports`, once, in `<wt>`.
4. Every `.anomaly/<work unit>/` path here is the unit folder by absolute path in the main checkout; it is not in the worktree.

## The loop

Each turn:

1. Hand the user's feedback, as written, to one agent: dispatch the `implementer` port for the stack with the `implement` model role and its effort on the first turn, then SendMessage to the same agent. Its brief: the user's words, the `D-n` lines, the branch, no tests and no docs, and one commit on `explore/<work unit>` per turn.
2. Show the result through the `feedback` port: the core default opens the app at its `app port` in the built-in browser preview; an adapter runs as `ports` names it.
3. Ask what to change, in plain text. Repeat until the user says "settled".

## Settled

When the user says "settled":

1. Append each decision of the loop as a `D-n` line to `decisions.md` with the next free number and its `Source:`.
2. Save each reference screenshot or probe output under `.anomaly/<work unit>/explore/`.
3. Write `.anomaly/<work unit>/explore.md` in the shape of [formats.md](../../docs/formats.md).
4. `worklog add`, stage `explore`. End with the next-step line `/anomaly:specify <work unit>`.

## Stopped without settled

A user who stops without "settled" gets no `explore.md`. `worklog add`, then the next-step line `/anomaly:specify <work unit>`: specify runs as today.
