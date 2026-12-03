---
name: diagnose
description: Acts on a reported bug or a request to diagnose. Finds the root cause with a red-capable command, changes no source, hands anomaly:build a ready light-path ticket.
allowed-tools: Bash(anomaly *)
---

# diagnose

Changes no source. Issue and log sources are read-only. For a small bug where the error names `file:line` with a one-file fix, use the `build` light path instead.

## The CLI calls

One plain command each, in this exact form: no chains, inline code, pipes into an interpreter, heredocs, or redirection. Free text goes in single quotes; write `'` as `’`. Omit `--session` when the host env sets it; otherwise pass the token from `SessionStart` or `worklog start`'s `session:` line. `<key>` is `<date>-<slug>`. Use one slug for `worklog start`, `--slug`, and `worklog add`; if the stem `ticket adhoc` prints differs, use it for `worklog add`. `<checkout>` is the repo of the bug.

```
anomaly worklog start <key> diagnose
anomaly ports --repo <checkout>
anomaly ticket adhoc --from <draft file> --slug <slug> --repo <checkout>
anomaly ticket show <ticket>
anomaly worklog add --feature <key> --stage diagnose --session <session-id>
```

## Steps

1. Intake. Input is bug text, a ticket key, or a CI log; read a key through the `gather` port. Ask only for what is missing: symptom, steps, and environment. Redact secrets in shown output, the draft, the ticket, and the loop script; read credentials from env vars, never in the script; if too little is left, say so and ask. Pick the slug, then run `worklog start` and `ports`. If an adhoc ticket for this bug already exists, run `ticket show` on it and stop. Ensure `.anomaly/` is in `.git/info/exclude`, then record `git status`.
2. Facts. Read the glossary file and the ADRs of the area. Trace the bad value back, compare working code, and check recent changes. Get facts with `file:line` from `anomaly:facts` (`explore` role, effort if set) briefed for facts only, never with a question pointing at a cause. Ranking and root cause stay in the main window.
3. Loop. Build one command that goes red on the symptom and run it before any hypothesis. Until step 5, write no cause, guess, or "likely" in chat or files. Keep the command deterministic, fast, and agent-runnable. Tighten it to run faster and sharper; if flaky, raise the repro rate. Try in order: a failing test, a script against the running app, a log or request replay, or a smaller input. Write the loop script with the Write tool to `.anomaly/adhoc/<key>-repro.<ext>` under the main checkout. In a worktree, stop and ask for the main checkout. Run the script as one plain command. As a last resort, ask the user to run the steps and paste the result. For a bug in real data, loop on a copy. For a UI bug, record the pane state, then use the `ui_check` port (`anomaly:ui-check` on the `browse` model role and effort).
4. Reproduce. Confirm the loop shows the user's symptom, not a nearby one. Cut the input one cut at a time until every part is needed. If no loop is possible, stop, list what was tried, and ask for access, a redacted artifact, or leave to add probes.
5. Hypotheses. Write 3-5 ranked, falsifiable hypotheses ("if X, changing Y fixes it"). Write the scratchpad draft with the Write tool containing only `## Hypotheses` and `1. <hypothesis>` lines before any probe file, even if one looks certain, with no pause.
6. Probe each listed hypothesis in rank order: one probe per prediction, one variable, using a debugger rather than log floods. Edit its draft line to `confirmed` or `refuted`, `probe <output>`. The draft keeps the last round's lines; earlier rounds move under Root cause as ruled out. Tag each debug log `[DEBUG-xxxx]`. For performance bugs, take a baseline, then bisect. After three refuted rounds, stop, report what is ruled out, and ask.
7. Root cause and gate. Cite `file:line` or probe output; with neither, mark it "unverified". Name the fix, scope (S/M/L), and risk. Scope L (over 5 files, cross-subsystem, or schema work) belongs on the feature path: stop and suggest `interview`. Name the seam where a test can catch the bug; if none is correct, report that as a finding.
8. Handoff. Remove every probe edit and tagged log. `git status` must match intake (clean), with no branch, commit, or push.
   - Fill the draft with the Edit tool in the light-path shape of [formats.md](../../docs/formats.md). Its `Repro:` runs the red loop command (the script's absolute path, if any) for build's test writer. Root cause holds the cause.
   - Run `ticket adhoc --from` with the draft. Fix each named problem and rerun. Run `ticket show` on the path it prints.
   - Run `worklog add`, stage `diagnose`, on every outcome, including when stopped.
   - Reply with 5 lines: symptom, repro, root cause `file:line`, fix and scope, and next step.
   - Ask "build it here?": on a yes, start `anomaly:build` on the adhoc ticket, on a no, print `/anomaly:build <adhoc ticket path>`. Nothing starts without the yes.
