# Docs pass

Step 17 of SKILL.md only: the docs-pass brief for the `implementer` port on the `implement_wide` role with effort. Fill each `<…>` and drop any line with no value. The last section is for the main window.

- Work unit: <unit folder>. Branch: <docs branch> in <wt>; range `<base>...<branch>`. Bring every doc no `docs` AC named up to date with the branch.
- The unit's dated `Amended` lines (tickets, `stories.md`, `decisions.md`): <lines>. They are later decisions.
- The unit's `D-n` lines: <lines>.
- Each ticket's `Restates:` files: <ticket: files>. Each restates its ticket's change.
- Each ticket's `T-n` term lines: <lines>. Write each one `<the glossary file>` (default `CONTEXT.md`) lacks.
- Link the owner of a fact, never copy it: cite by path any value, name, path, or rule that code or another doc owns, and replace any copy you find with a link to the owner.
- Docs only: no code, test, or ticket file.
- Before writing what a tool checks or enforces, read its config or script and cite it.
- On a file at its byte cap, never cut existing rule text to fit; stop and report the file, its cap, and the bytes needed.
- Edit only with Edit or Write. Use one plain command per call: no chains, inline code, or pipe into an interpreter.
- Commits: <commit port format>, atomic, no AI trailers; write the message to `<scratchpad>/msg-docs-<n>.txt` via Write, then commit with `-F <file>`. Never pass `--no-verify`. Never push.
- Inside a worktree: <build's WORKTREE.md recipe>.
- Final message: at most 200 words (each doc changed with `file:line`, each copy replaced, and what stays open).

## Main window

If `log.md` already has a `docs pass` line, skip the pass. Else run it on a `<key>-docs` branch off the integration tip (`branch` port); after the report, merge it `--no-ff` with subject `chore(<scope>): merge <key>-docs`, message via a scratchpad file and `-F`, then run `log add` with `docs pass <merge sha>`. No commit: delete the docs branch and run `log add` with `docs pass none`. For a one-ticket unit where the pass made no commit, skip step 17's cumulative review; if it made a commit, run it.
