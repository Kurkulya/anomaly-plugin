# Docs pass brief

Loaded only by step 17 of SKILL.md: the docs-pass brief for the `implementer` port on the `implement_wide` role, with effort. Fill each `<…>`; leave out a line with no value. The last section is for the main window. [D-6, D-13]

- Work unit: <unit folder>. Branch: <docs branch> in <wt>; the range is `<base>...<branch>`. Bring every doc no `docs` AC named up to date with the branch.
- The unit's dated `Amended` lines (tickets, `stories.md`, `decisions.md`): <lines>. They are later decisions.
- The unit's `D-n` lines: <lines>.
- Each ticket's `Restates:` files: <ticket: files>. Each restates its ticket's change.
- Each ticket's `T-n` term lines: <lines>. Write each one <the glossary file> (default `CONTEXT.md`) lacks.
- Link the owner of a fact, never copy it: a value, name, path or rule that code or another doc owns is cited by its path; replace a copy you find with a link to the owner. [D-7]
- Docs only: no code, test or ticket file.
- Before you write what a tool checks or enforces, read its config or script and cite it. [X4]
- A file at its byte cap: never cut existing rule text to fit; stop and report the file, its cap and the bytes needed.
- Edit files only with Edit or Write. Each command is one plain command: no chains, no inline code, no pipe into an interpreter.
- Commits: <commit port format>, atomic, no AI trailers. Write the message to <scratchpad>/msg-docs-<n>.txt with the Write tool, then commit with `-F <file>`. Never `--no-verify`. Never push.
- Inside a worktree: <the WORKTREE.md recipe of the build skill>.
- Report as your final message: at most 200 words (each doc changed with `file:line`, each copy replaced, what is still open).

## Main window

`log.md` already has a `docs pass` line: skip the pass. Else one docs branch off the integration tip (`branch` port, slug `<key>-docs`). After the report, merge it `--no-ff`, subject `chore(<scope>): merge <key>-docs`, message via a scratchpad file and `-F`. Then `log add` `docs pass <merge sha>`.
