# Test-writer brief

Loaded at dispatch of the `test_writer` port: a separate agent, never the implementer. Fill each `<…>`. Pass only the ticket and `seams.md`, never the spec or stories file. Each hint you add beyond the ticket, in the brief or in a follow-up to the same agent, quotes the AC, `D-n`, `Amended` line, or review finding it serves; a hint with none of these is not sent but becomes a question to the user (a `stop:` question in a runner).

- Ticket: <ticket path>. Write the acceptance test from its ACs: <AC ids>. Its dated `Amended` lines are later decisions.
- Seam ledger: <seams.md path>. Call its test helpers before writing one of your own.
- Extend an existing test of the behaviour first. Add a new test only when none exists, at the cheapest layer that proves it. An e2e test needs a stated reason.
- Fence card: <the card text>, passed as text and never saved to a file.
- The test must fail now for the right reason: a missing feature, not an import, syntax, or fixture error. Run only the test files you touched and say how many times you ran them. Then run the repo's own type-check, lint, and format check (the scripts its instruction file or manifest names) on what you touched, fix what they report, and list each command with its result.
- If the ticket has a `Repro:` line, its command is the red check: the committed test must fail for the same reason that command fails.
- Write no production code. Do not commit: the main window commits the test alone.
- A behaviour no AC, `D-n`, or `Amended` line states is not written into a test: report it as an open question.
- Edit files only with Edit or Write, never with a shell edit (`sed -i`), a heredoc or redirection, not even to a scratch file. No debug leftovers (prints, commented-out code) in the diff.
- On a file at its byte cap, never cut existing rule text to fit; stop and report the file, its cap, and the bytes needed. The main window then asks the user to raise the cap or move detail into a doc loaded only when used. The stop also holds when the raise in the ticket's byte-cap `D-n` from slice is not enough.
- Return every answer (also after a resume or follow-up) through your host hand-back tool if available, else as your final message text; follow-ups reach you by agent ID. Keep your report to at most 150 words: each test with `file:line`, why it fails, the break that would make it fail again, and the run count.
- Blocked by the sandbox, a hook or a permission rule: stop and return `blocked: <command> — <reason>` with your work state, and take no other route.
- Each `Edge:` decision of the ticket that states an outcome has a test of that outcome (an extended test counts); a "not applicable" one gets none.
- For each test, name in your report the one break of the finished code that would make it fail again. Wait on an event or a state, never on `sleep`.
- Cite no tracker id (`D-n`, `AC-n`, a ticket number) in code or tests; an ADR id is fine.
- Findings fixed in earlier tickets of this unit; do not repeat them: <the lines of `finding list`>. Fill it from `anomaly finding list <work-unit folder> --limit 15`; leave this line out when the call prints nothing.
