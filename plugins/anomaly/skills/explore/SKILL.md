---
name: explore
description: Slash-only skill, started as /anomaly:explore. Finds an answer by trying, the user and one implementer looping on a throwaway branch until the user says settled, then records the result for specify.
disable-model-invocation: true
allowed-tools: Bash(anomaly *)
---

# explore

Started by the user as `/anomaly:explore <work unit>`, which `interview` offers when the answer is found by trying; the model never starts it. Line shapes are in [formats.md](../../docs/formats.md), stage end and `/clear` in [boundaries.md](../../docs/boundaries.md); repeat neither.

No tickets, tests, reviews, or docs: it never dispatches the test writer or a reviewer, and never edits a doc. The implementer's brief says the same.

## The CLI calls

One plain command each, in this exact form: no chains, inline code, pipes into an interpreter, heredocs, or redirection. Omit `--session` when the host env sets it; otherwise pass the token from `SessionStart` or `worklog start`'s `session:` line.

```
anomaly worklog start <work unit> explore
anomaly ports --repo <checkout>
anomaly worklog add --feature <work unit> --stage explore --session <session-id> --docs <work unit folder>
```

## Start

1. The argument is the work unit key. Read `.anomaly/<work unit>/decisions.md` in full. Run `worklog start`, then `ports`. Make sure `.anomaly/` is in `.git/info/exclude`.
2. With no `feedback` adapter (`port feedback` prints the core default value, `[core default]` or, after `feedback: none` in the override file, `[override]`) and no app `port` fact (no `app port` line), stop before the loop and ask the user for the command that shows the result, naming the repo override key `feedback`. Never guess a command.
3. Once, run `git -C <main> worktree add <wt> -b explore/<work unit> <start>` to make the branch from the repo base. `<wt>` sits beside `<main>` and is named `<repo name>-explore-<work unit>`. `<start>` is `origin/<repo base>` (the `repo base` of `ports`) after `git fetch` (or the local base with no remote). If the branch and worktree already exist, reuse them. `<main>` stays on the base branch; all code work happens in `<wt>`. Then run `command install` from `ports`, once, in `<wt>`.
4. Every `.anomaly/<work unit>/` path here is the unit folder by absolute path in the main checkout; it is not in the worktree.

## The loop

Each turn:

1. Hand the user's feedback, as written, to one agent: dispatch the `implementer` port for the stack with the `implement` model role and its effort on the first turn. On later turns, send feedback to the same agent when `host subagent_resume = true` (from `ports`); when `host subagent_resume = false`, dispatch a fresh agent instead. Its brief gives the user's words, the `D-n` lines, the branch, no tests and no docs, and one commit on `explore/<work unit>` per turn.
2. Show the result through the `feedback` port: the core default opens the app at its `app port` in the built-in browser preview; an adapter runs as `ports` names it.
3. Ask what to change, in plain text. Repeat until the user says "settled".

## Settled

When the user says "settled":

1. Append each decision of the loop as a `D-n` line to `decisions.md` with the next free number and its `Source:`.
2. Save each reference screenshot or probe output under `.anomaly/<work unit>/explore/`.
3. Write `.anomaly/<work unit>/explore.md` in the shape of [formats.md](../../docs/formats.md).
4. Run `worklog add`, stage `explore`. End with the next-step line `/anomaly:specify <work unit>`.

## Stopped without settled

A user who stops without "settled" gets no `explore.md`. Run `worklog add`, then show the next-step line `/anomaly:specify <work unit>`: specify runs as today.
