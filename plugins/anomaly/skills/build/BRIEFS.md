# Implementer brief

Loaded at dispatch of the `implementer` port and of `anomaly:fix` (SKILL.md's Review). Fill each `<…>`; leave out a line that does not apply. Pass only the ticket, `seams.md` and, when it exists, the unit's `explore.md`; never the spec or stories file. [AC-86, K2] Each hint you add beyond the ticket, in the brief or in a follow-up to the same agent, quotes the AC, `D-n`, `Amended` line or review finding it serves; a hint with none of these is not sent but becomes a question to the user (a `stop:` question in a runner). [D-3] A settled case in the brief names each action and the rule's direction, never a loose "X uses Y". A fix brief names the test that covers each new branch, check or clause the fix adds.

- Ticket: <ticket path>. Its dated `Amended` lines are later decisions. Edit a doc only when a `docs` AC names it; other doc updates (design, requirements, an instruction file, also one an `Amended` line contradicts) wait for the finish's docs pass; on the light path (no finish), update them in the same change. Branch: <ticket branch> in <checkout>.
- Design reference: the unit's explore branch, the `Branch:` line of <explore.md path>, at its `Tip:` line. Code a `look` AC proves is kept from it; code a `behaviour` AC proves is rebuilt under the red test. [AC-20]
- The failing acceptance test: <test path>. Do not edit it; if it looks wrong, stop and say why. [N7]
- Seam ledger: <seams.md path>. Call its owners, test helpers included, before you write a helper of your own. [I11]
- Fence card: <the card text>, passed as text and never saved to a file. [AC-22, D-18]
- Red-Green-Refactor. No scope creep. Give `file:line` for each change. No debug leftovers (prints, commented-out code) in the final diff.
- A behaviour no AC, `D-n` or `Amended` line states is not written: report it as an open question. [D-3] On a bad existing pattern, do not copy it: ask "mirror or improve?" as an open question.
- Run only the tests you touched or added; never the full suite or e2e: the main window runs them once. Do not pre-run what the commit hook runs. Report how many times you ran tests and type-checks. [I12]
- When the ticket reads or writes real files: one probe on a copy of real data; report what it showed. [N2]
- Run final gates in the foreground. Never end your turn with a background command still running. [N3]
- Before you write what a tool checks or enforces, read its config or script and cite it. [X4]
- A file at its byte cap: never cut existing rule text to fit; stop and report the file, its cap and the bytes needed. The main window then asks the user to raise the cap or move detail into a doc loaded only when used. The stop also holds when the raise in the ticket's byte-cap `D-n` from slice is not enough.
- Edit files only with Edit or Write, never with a shell edit (`sed -i`), a heredoc or redirection, not even to a scratch file. Each command is one plain command: no chains, no inline code, no pipe into an interpreter. [X5, N12]
- Commits: <commit port format>, atomic, no AI trailers. After the red commit, one commit per green step, code and docs together. Write the message to <scratchpad>/msg-<NN>-<n>.txt with the Write tool, then commit with `-F <file>`. Never `--no-verify`. Never push. [I28, P14, P16]
- Inside a worktree: <the WORKTREE.md recipe>.
- Codegen: after a merge that touched its inputs, run <the `command codegen` line> (pending verdict, I38).
- Merge conflict at close: merge <integration tip> into your branch, run your touched tests, report the new tip. [P8]
- Every answer, also after a resume, an incoming message or a follow-up, goes through SubagentHandback if you have it, else as your final message text; follow-ups reach you by agent ID. Your report: at most 200 words (each change with `file:line`, test and gate results, open questions); put anything longer in <scratchpad>/report-<NN>.md and name the file. [I13, D-5, D-40]
- Blocked by the sandbox, a hook or a permission rule: stop and return `blocked: <command> — <reason>` with your work state, and take no other route, except a close bundle stopped only by a denied write, which is no stop. [AC-23, D-4, D-30]
- Fix round: fix these review findings in the diff `<integration>...<ticket tip>`: <findings>. [AC-17] Every fix brief carries the partial-staging recipe, in a worktree or not: write the hunks to a patch file with the Write tool, run `git apply --cached <patch file>`, then check `git diff --cached`.
