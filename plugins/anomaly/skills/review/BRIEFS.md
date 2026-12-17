# Reviewer briefs

Loaded at dispatch; the last section is for the main window. Fill one brief per agent and drop any line with no value. Never paste an environment name or path into core text: it comes from the ports line.

## Every agent

- Mode: <mode>. Range: <range>, explicit; ignore tip merges. Tip: <tip sha>.
- Main checkout: <path>. Read files at the tip with `git show <tip>:<path>`.
- Seam ledgers: every `.anomaly/*/seams.md`.
- A CI log is read only through the CLI's `ci log`, never by piping the CI tool's output.
- Word limit: 500 words (delta: 250).
- Return every answer (also after a resume or follow-up) through your host hand-back tool if available, else as your final message; follow-ups reach you by agent ID.
- Blocked by the sandbox, a hook or a permission rule: stop and return `blocked: <command> — <reason>` with your work state, and take no other route.
- A `saved later:` line is no failure, and the command is never run again outside the sandbox.
- Known items: the lines of <held.md path> with no ending; raise one again only when you judge it more severe than its held severity, and at least Medium. Ticket, combined, delta and cumulative mode.
- Ticket, combined and delta mode, with `asks: at finish`: report no stale doc file that no `docs` AC names; the finish docs pass owns it.

## anomaly:code

- Repo docs, and the environment conventions sections for the touched areas only.
- Combined mode: also apply the ticket-mode checklist named in agents/code.md's combined line to <ticket path or task text>. Light path: <yes|no>.

## anomaly:feature

- Ticket: <ticket path>; its dated `Amended` lines are later decisions. Spec: <spec path>. Docs drift: cumulative only.
- Known items the implementer reported: <items>.
- Ticket mode: the open tickets that will call the reviewed code: <paths>.
- No-behaviour-change ticket (main window first clones the main checkout at the base into the session scratchpad; paste only what follows): base copy at <that path>, or propose the byte-diff commands.
- Cumulative mode: the spec is `stories.md` + `decisions.md`; give one keep / rewrite / delete verdict per characterization test file.
- Rules mode: brief <path>, new SKILL.md <path> and its extra docs, budgets <bytes>.
- Check every "X owns Y" deferral against X's own text.

## anomaly:security

- Matched risk areas and files: the `<area>: <path>` lines as `risk` printed them.
- Cumulative mode: all ten categories.

## anomaly:plan

- Mode: spec or tickets. Work-unit folder: <path>, in place of Range and Tip. Main checkout: <path>. Ports line, word limit.

## An environment reviewer

- The same range and tip as the core agents; its findings go under its own heading and lens.

## A lens adapter

- A lens adapter gets the core agents' range and tip, and reports under its lens name. Finding line shape: `- [<Blocker|High|Medium|Low|Nit>] <path>:<line> — <problem> — fix: <fix> — <observed|unverified>`.
- A code lens adapter gets what `anomaly:code` gets: the repo docs, the conventions sections, the seam ledgers and the risky files.
- Tell a code lens adapter in one line that the lens owns those checks.
- A security lens adapter gets what `anomaly:security` gets: the `<area>: <path>` lines; in cumulative mode, all ten categories.
- A security lens adapter, in every run, also checks for hardcoded secrets and database safety (unguarded destructive statements, irreversible migrations); name only file and line, never print a secret.
- A lens adapter stays read-only: git only to read refs; no checkout, stash, commit or file edit.

## Delta round (follow-up to the same agent when `host subagent_resume = true`, else fresh agent)

- Range `<last reviewed sha>..HEAD`, tip merges ignored (plan: the work-unit folder, no range). Check: (a) is each earlier finding fixed? (b) the new code: <names>; (c) any new problems.

## Commands a reviewer proposes (main window)

A reviewer proposes a mutation probe, or byte-diff commands when it has no base copy, as plain commands and never runs them. Show each to the user and run it only after a yes, on a scratchpad copy (of the tip; for a byte diff, of the base and of the tip), never in the worktree. Send the result back to that reviewer's finding.

Keep proposed Amended lines for other tickets from all rounds; at the end of the review, read [AMENDED.md](AMENDED.md) and follow it.
