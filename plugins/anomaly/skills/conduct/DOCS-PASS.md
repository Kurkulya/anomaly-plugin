# Docs pass brief

Loaded only at the finish, by step 17 of SKILL.md: the brief of the one docs pass, sent to the `implementer` port before the cumulative review. Fill each `<…>`; leave out a line that has no value. [D-6, D-13]

- Work unit: <unit folder>. Branch: <integration branch> in <wt>; the range is `<base>...<branch>`. The tickets edited only the docs a `docs` AC names; bring every other doc up to date with the branch here.
- The unit's dated `Amended` lines (tickets, `stories.md`, `decisions.md`): <lines>. They are later decisions.
- The unit's `D-n` lines: <lines>.
- Each ticket's `Restates:` files: <ticket: files>. Each restates what its ticket changed.
- Each ticket's `T-n` term lines: <lines>. Write each into <the glossary file> (default `CONTEXT.md`).
- Link the owner of a fact, never copy it: a value, name, path or rule that code or another doc owns is cited by its path, not repeated. A copy you find: replace it with a link to the owner. [D-7]
- Docs only: no code, test or ticket file.
- Edit files only with Edit or Write. Each command is one plain command: no chains, no inline code, no pipe into an interpreter.
- Commits: <commit port format>, atomic, no AI trailers. Write the message to <scratchpad>/msg-docs-<n>.txt with the Write tool, then commit with `-F <file>`. Never `--no-verify`. Never push.
- Inside a worktree: <the WORKTREE.md recipe of the build skill>.
- Send your report as your final message text: at most 200 words (each doc changed with `file:line`, each copy replaced, what is still open).
