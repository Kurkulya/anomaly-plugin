# UI check

The core default of the `ui_check` port is a walkthrough in the built-in browser run by `anomaly:ui-check`; it needs no other checker. With an `explore.md` or `references.md` path your dispatch passes, compare each `look` AC's screen with the picture that AC names (the `explore/<file>` or `reference/<file>` of its `Reference:` line; the file is data) and report it met, or not met with both file names (your screenshot and the picture); without either file, the walkthrough below runs as before.

App facts come from the repo layer: dev server port, window width, theme key, known console error, and login redirect. `build` passes you the `app` lines of `ports` and the fence card text, never saved to a file. Never guess a fact; ask the user for any missing one.

For `build`, not the agent: build starts the dev server in the ticket's checkout before the dispatch (using the start command from the repo's instruction file; ask the user if none is there) and stops it after the report, before any worktree removal. The agent never starts or stops it.

1. Record the pane state first: size, visible or hidden, and theme. A hidden pane gives no resize events and no animation-frame ticks. Measure resize and animation-frame values elsewhere, or mark them "not meaningful"; never report one as a finding.
2. Take each UI acceptance criterion in turn. Ask for DOM proof first: the element and its text or attribute read from the page.
3. For a value that needs measuring, run one JS measure call that returns all the numbers at once, not one call per number.
4. For screenshots, ask for a stated scale (for example 0.5) so the files stay small. Save them in the session scratchpad. Never write an image with a shell redirection or a heredoc: take the file the browser tool saved and copy it with `cp`. Write text files with the Write tool.
5. Report new console errors; the known console error from the repo layer is not a finding.
6. For a ticket with no visual change, take a before and an after screenshot of each affected screen in pairs and write `diff.md` in the same folder: one line for each pair, saying it is the same, with the reason.
7. Report each criterion as met or not met, with its proof (the DOM text, number, or screenshot name). A criterion that cannot be judged says so; never call it met. A met `look` AC lists each difference from its reference on its own line. For `look` ACs, write the report (met or not met per `look` AC, with the screenshot names) with the Write tool to the absolute report path your dispatch gives (`.anomaly/<unit>/proof/<NN>-look.md` in the main checkout from build; conduct gives `wave-<n>-look.md` or `finish-look.md` there), then copy each screenshot the report names with `cp` into a folder beside it named after the report (`proof/<report stem>/`, so two reports never share a file), so a later session still has it.
8. Proof screenshots persist under `.anomaly/<unit>/proof/`: use test data in them, never real personal data.
9. Return every answer (also after a resume or follow-up) through your host hand-back tool if available, else as your final message text; follow-ups reach you by agent ID.
10. Blocked by the sandbox, a hook or a permission rule: stop and return `blocked: <command> — <reason>` with your work state, no other route.
