---
name: review
description: Reviews one diff in a named mode (ticket, delta, cumulative, combined or rules), or a plan (spec, tickets), by dispatching the anomaly reviewer agents, and returns their findings per axis. The build and conduct skills call it; the user may too.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" *)
---

# review

The machine review of each ticket; the one human review is the MR, owned by `conduct`. [O2] Findings go back to the caller, never to a report file in the repo. Ids in brackets are for the rule trace.

The caller passes: mode, range (spec and tickets: the work-unit folder instead), reviewed checkout, work-unit key, ticket number, ticket path (or spec path or task text), the implementer's known items; for ticket mode, the open tickets that will call the reviewed code; for rules mode, the brief path and the new SKILL.md.

## The CLI calls

One plain command each, in exactly this form, none of: chains, inline code, a pipe into an interpreter, redirection. [N10, N11] No `python`: try `python3`. Leave `--home` as written; unfilled, it falls back to the default home. Leave out `--ticket` with no ticket number, `--reviewed` while a Blocker or High is open, `--item` before an agent's last round. Each `--item` gives the lens and all four counts, 0 included.

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" review start --feature <key> --range <range> --ticket <NN> --home '${user_config.home}' --data "${CLAUDE_PLUGIN_DATA}" --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" review close --feature <key> --session ${CLAUDE_SESSION_ID} --mode <mode> --reviewed <ticket> <head sha> --item <lens>:<accepted>:<rejected>:<revised>:<serious> --ticket <NN> --home '${user_config.home}' --data "${CLAUDE_PLUGIN_DATA}" --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" lens tally sum --session ${CLAUDE_SESSION_ID} --home '${user_config.home}' --data "${CLAUDE_PLUGIN_DATA}"
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" observe apply --home '${user_config.home}' --data "${CLAUDE_PLUGIN_DATA}" --file <printed path>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" log add <work-unit folder> --stage review '<text>'
```

## Modes

| Mode | Range | Agents | Security joins |
|---|---|---|---|
| ticket | `<integration>...<ticket tip>` | `anomaly:code` + `anomaly:feature` | when `risk` matches |
| delta | `<last reviewed sha>..HEAD`, tip merges ignored | any fix round: every agent whose finding was fixed, warm by SendMessage | if its finding was fixed |
| cumulative | `<target>...<integration>`: always, whole branch, before the MR [N3] | code + feature + security | always |
| combined | ticket range, or light path `<start branch>...<ticket tip>` | one `anomaly:code` in combined mode | when `risk` matches |
| rules | brief + new SKILL.md | `anomaly:feature` in rules mode; it loads [rules-mode.md](rules-mode.md) itself [N7] | never |
| spec | work-unit folder; no range, no diff | `anomaly:plan` in spec mode, lens `plan` | never |
| tickets | work-unit folder; no range, no diff | `anomaly:plan` in tickets mode, lens `plan` | never |

Combined mode: a ticket whose ACs are all `look` or `docs`, or a docs-only diff (no source, config, script or test file), or a `behaviour` ticket's small diff: up to 40 lines in up to 2 files, counting only source, config and script files (no docs or tests); ticket mode: any other ticket but the light path, also over 40 lines or 2 files, not docs-only; `risk` adds security in both. [I22] Ticket or combined mode, when the ticket's `Tests:` line (`ticket show`) names `rule trace <brief path> <SKILL.md path>` (SKILL.md in the checkout; brief absolute or relative to the main checkout), also dispatches `anomaly:feature` in rules mode on that pair, budgets from the brief; its High findings go back to the caller, its counts join the `feature` lens. No rule trace: reviewed as before. [AC-1]

## Steps

1. `review start` once per round: `worklog start`, `risk` on `--range` (error: unresolved range), `ports`. Run `git diff --name-only <range>` in the checkout (no files: empty diff). Rules, spec and tickets modes skip both (no `--range`). Rules mode or a rule trace: check the brief and the SKILL.md exist; spec and tickets: the work-unit folder. On any failure, stop before dispatch and tell the caller.
2. `ports`: `reviewers` lists the agents (the core three and each environment reviewer); spec and tickets dispatch only `anomaly:plan`, which is not from the port. From `conventions`, load only the sections for the touched areas, for `anomaly:code` only. [R5, I23] Model roles (model, then effort if set): `review_code` for `anomaly:code` in ticket, delta and cumulative mode, `review_combined` for `anomaly:code` in combined mode, `review_feature` for `anomaly:feature` (also in rules mode), `review_security` for `anomaly:security`; `review` for `anomaly:plan` and environment reviewers. [R1, N2]
3. Security joins when the first line of `risk` starts with `risk areas:`; its brief gets the `<area>: <path>` lines as printed. [N4]
4. Fill [BRIEFS.md](BRIEFS.md) per agent; send the first round in one message, in the background. [R1] Each agent file owns read-only git and the finding shape. [R2, I25, R3]
5. Present findings per axis, one heading per agent, as reported; never merge or re-rank across axes. [N6] When two axes report the same file:line with the same cause, mark the later one `also <axis>` and count it once, in the lens that owns the cause: correctness `code`, spec or docs `feature`, OWASP `security`. An unverified finding is Medium at most; an unrun test outcome is never High. [R4, N8] Spec and tickets: a Blocker stops the calling skill; every other finding (warnings and nits) is listed in its handoff.
6. After each round run `git status --short` on the reviewed checkout and report files a reviewer left [X6]; show the user each command a reviewer proposes; run it only after a yes ([BRIEFS.md](BRIEFS.md), last section). Re-read a reviewer's `file:line` before it goes into a ticket line. [X7]
7. Only when no Blocker or High is open (in the rules pass too), `--reviewed <ticket> <head sha>` writes `Reviewed: <head sha>` (on the light path, in the adhoc ticket); spec and tickets skip it. [N12]
8. `review close` with the mode once per round: `ticket reviewed`, `worklog add`, `lens tally add`. A `review close` that stopped after a step that writes is never run again: stop and ask.
9. One `--item` per agent, at that agent's last round, when done (after its last delta round, or its first if none of its findings was fixed; spec and tickets: no Blocker): under its lens (`code`, `feature`, `security`, `plan`, or an environment reviewer's adapter name), counts over all its rounds, 0/0 included. Accepted = fixed or kept as an `Open:` item; rejected = judged wrong, with one reason; revised = accepted, but fixed differently than proposed; serious = accepted Blocker and High findings. A finding marked `also <axis>` counts only in the lens that owns its cause (step 5). [N5, N14]
10. Once, at the end of the session's last review (the caller says "last review: yes": the user, `specify`, `slice`, or `conduct` in its cumulative review; `build` says "no" and sums itself when its caller said "yes", or when it asks the user at its close and the user says yes): `lens tally sum`, then `observe apply --file <printed path>`; a later apply replaces the session's line of each lens.

## Delta rounds

For a delta or conflict-merge round, read [delta-rounds.md](delta-rounds.md).

## When an agent's read fails

Keep no copy here; SendMessage the one copy to the same agent:

- `anomaly:code` in combined mode, `${CLAUDE_PLUGIN_ROOT}/agents/feature.md`: send its Ticket-mode checklist and Severity sections.
- `anomaly:feature` in rules mode, `${CLAUDE_PLUGIN_ROOT}/skills/review/rules-mode.md`: send that file.
- `anomaly:plan`, `${CLAUDE_PLUGIN_ROOT}/skills/review/plan-spec.md` or `plan-tickets.md`: send the file of its mode.

`build` and `conduct` dispatch the UI walkthrough (`anomaly:ui-check`, `ui_check` port, `browse` model role and effort). [R10, R11, N13]
