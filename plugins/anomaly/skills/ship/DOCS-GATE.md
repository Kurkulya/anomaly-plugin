# Ready gate

Read-only: neither the scan nor the docs agent edits a file.

1. Run the `docs scan` call of SKILL.md on `<base>...<head>`. Re-run it for a ready MR's later push only when that push changed docs.
2. On exit 1 (a `[touched]` line), show each line and stop the gate. It goes on when the finding is fixed (a `build` light-path ticket, never an edit here; then step 2 of SKILL.md again before the push, then scan again) or when the user waives it.
3. On exit 0, show findings in untouched files; they do not stop the gate. Exit 2 is an error: stop and print it. A unit's ADR findings are never `[touched]`.
4. A waiver is a finding the user accepts (for example a planted fixture line): add one line in Tested inside the result line. On the light path the body has no Tested section, so show it as one chat line and record it with the `ticket amend` call of SKILL.md.
5. Format the result line for `--docs-gate` as one plain line: the counts, `clean` when none, `waived: <path>:<line>` per waiver, and the agent counts if it ran.
6. Run `anomaly:docs` (checks 4 and 5) only when the user asks. Its brief passes the main checkout path, the range, the `adr folder:` line `docs scan` prints (resolved, not the raw `ports` value), a limit of 300 words, and optionally the `docs scan` output, on `model review` and effort. Relay the counts and the top 5 findings with `file:line` as reported. A High stops the gate like a `[touched]` line; lower findings are listed only.
7. Run CI after `mr put` using the `ci watch` call of SKILL.md. With no `origin`, skip it and say so. Exit 0 goes on ("no CI gate" if printed). Exit 3 (running) runs it again. Exit 5 (no pipeline yet) runs it again once; if still 5, say so and go on. Exits 1, 2, and 4 stop and are never green; on exit 1, read the failure lines it prints, with no `ci log` after it. Exit 6 (CI tool denied) stops as exit 2 does and is never green: ask the user to check the pipeline; go on to the tracker re-check, then `mr ready`, only when the user says that it is green.
8. Run the tracker re-check after CI (read-only, `tracker` port): print one line per AC added, removed, or changed since the stories' `Gathered:` date. Any such line stops the gate until the user answers. With no tracker, no stories, or unreadable data, print one line saying skipped and why.
