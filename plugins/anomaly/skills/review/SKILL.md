---
name: review
description: Reviews one diff in a named mode (ticket, delta, cumulative, combined or rules), or a plan (spec, tickets), by dispatching the anomaly reviewer agents, and returns their findings per axis. The build and conduct skills call it; the user may too.
allowed-tools: Bash(anomaly *)
---

# review

The machine review of each ticket; the one human review is the MR, owned by `conduct`. Findings go back to the caller, never to a report file in the repo.

The caller passes: mode, range (for spec and tickets, the work-unit folder instead), reviewed checkout, work-unit key, ticket number, ticket path (or spec path or task text), the implementer's known items, the work-unit folder's `held.md` path when the file exists, and "asks: at finish" when the caller has it. For ticket mode it also passes the open tickets that will call the reviewed code; for rules mode, the brief path and the new SKILL.md.

## The CLI calls

One plain command each, in this exact form: no chains, inline code, pipes into an interpreter, or redirection. Omit `--session` when the host env sets it; otherwise pass the token from `SessionStart` or `review start`'s `session:` line. Leave out `--ticket` when there is no ticket number.

```
anomaly review start --feature <key> --range <range> --ticket <NN> --repo <checkout>
anomaly review close --feature <key> --session <session-id> --mode <mode> --reviewed <ticket> <head sha> --item <lens>:<accepted>:<rejected>:<revised>:<serious> --severity <lens>:<round>:<counts> --ticket <NN> --of <of> --repo <checkout>
anomaly lens tally sum --session <session-id>
anomaly observe apply --file <printed path>
anomaly log add <work-unit folder> --stage review '<text>'
```

## Modes

| Mode | Range | Agents | Security joins |
|---|---|---|---|
| ticket | `<integration>...<ticket tip>` | `anomaly:code` + `anomaly:feature` (or a lens adapter) | when `risk` matches |
| delta | `<last reviewed sha>..HEAD`, tip merges ignored | any fix round: every agent whose finding was fixed, warm when `host subagent_resume = true` (from `ports`), or a fresh agent when `host subagent_resume = false` | if its finding was fixed |
| cumulative | `<target>...<integration>`: always, whole branch, before the MR | code + feature + security (or a lens adapter) | always |
| combined | ticket range, or light path `<start branch>...<ticket tip>` | one `anomaly:code` in combined mode | when `risk` matches |
| rules | brief + new SKILL.md | `anomaly:feature` in rules mode; it loads [rules-mode.md](rules-mode.md) itself | never |
| spec | work-unit folder; no range, no diff | `anomaly:plan` in spec mode, lens `plan` | never |
| tickets | work-unit folder; no range, no diff | `anomaly:plan` in tickets mode, lens `plan` | never |

Use combined mode for a ticket whose ACs are all `look` or `docs`, a docs-only diff (no source, config, script, or test file), or a `behaviour` ticket's small diff of up to 40 lines in up to 2 files, counting only source, config, and script files (no docs or tests). Use ticket mode for any other ticket except the light path, including any diff over 40 lines or 2 files that is not docs-only. `risk` adds security in both modes. In ticket or combined mode, when the ticket's `Tests:` line (`ticket show`) names `rule trace <brief path> <SKILL.md path>` (SKILL.md in the checkout; brief absolute or relative to the main checkout), also dispatch `anomaly:feature` in rules mode on that pair with budgets from the brief; its High findings go back to the caller and its counts join the `feature` lens. With no rule trace, review as before. In ticket, delta and cumulative mode, the agent of a `port reviewers.<lens>` line runs in place of that lens's core agent. A lens with no such line keeps its core agent. In combined mode, dispatch the core `anomaly:code` and never a code lens adapter, with or without a `port reviewers.code` line. A security lens adapter joins as `anomaly:security` does, on a `risk` match in ticket and combined mode and always in cumulative mode.

## Steps

1. Run `review start` once per round: it runs `worklog start`, `risk` on `--range` (error on an unresolved range), and `ports`. Run `git diff --name-only <range>` in the checkout (no files means an empty diff). Rules, spec, and tickets modes skip both (no `--range`). For rules mode or a rule trace, check that the brief and SKILL.md exist; for spec and tickets, check the work-unit folder. On any failure, stop before dispatch and tell the caller.
2. From `ports`, `reviewers` lists the core agents no lens line replaces and each environment reviewer; a `port reviewers.<lens>` line names a lens adapter; spec and tickets dispatch only `anomaly:plan`, which is not from the port. From `conventions`, load only the sections for the touched areas, for `anomaly:code` or a code lens adapter only. Model roles (model, then effort if set): `review_code` for `anomaly:code` in ticket, delta and cumulative mode; `review_combined` for `anomaly:code` in combined mode; `review_feature` for `anomaly:feature` (also in rules mode); `review_security` for `anomaly:security`; `review` for `anomaly:plan` and environment reviewers. A code lens adapter runs on `review_code`, a security lens adapter on `review_security`, and an entry with no lens name on `review`.
3. Security joins when the first line of `risk` starts with `risk areas:`; pass its brief the `<area>: <path>` lines as printed.
4. Fill [BRIEFS.md](BRIEFS.md) per agent and send the first round in one message, in the background. Each agent file owns read-only git and the finding shape.
5. Present findings per axis, one heading per agent, as reported; never merge or re-rank across axes. When two axes report the same `file:line` with the same fault, mark the later one `also <axis>` and count it once in the lens that owns the fault: correctness `code`, spec or docs `feature`, OWASP `security`. An unverified finding is Medium at most, and an unrun test outcome is never High. Spec and tickets: a Blocker stops the calling skill; every other finding (warnings and nits) is listed in its handoff.
6. After each round run `git status --short` on the reviewed checkout and report any files a reviewer left. Show the user each command a reviewer proposes and run it only after a yes ([BRIEFS.md](BRIEFS.md), last section). Re-read a reviewer's `file:line` before putting it into a ticket line.
7. Only when no Blocker or High is open (including in the rules pass), pass `--reviewed <ticket> <head sha>` to write `Reviewed: <head sha>` (on the light path, in the adhoc ticket); spec and tickets skip it. After an edit the main window makes itself once the review is done, run the touched tests before `ticket reviewed`, not only the later full verify.
8. Run `review close` with the mode once per round: it runs `ticket reviewed`, `worklog add`, and `lens tally add`. A `saved later:` line is no failure, and the command is never run again outside the sandbox. A `review close` that stopped after a step that writes is never run again: after any other close failure (a denied write at `ticket reviewed` too), stop and ask. A `--mode delta` close of a plan, whole-branch or light-path review passes `--of spec|tickets|cumulative|combined` (combined: light path).
9. Pass one `--item` per lens at that agent's last round when done (after its last delta round, or its first if none of its findings was fixed; for spec and tickets, when no Blocker remains): under its lens (`code`, `feature`, `security`, `plan`, or an environment reviewer's adapter name; a lens adapter reports under its lens name), give counts over all its rounds, 0/0 included. Accepted = fixed or kept as an `Open:` item; rejected = judged wrong, with one reason; revised = accepted, but fixed differently than proposed; serious = accepted Blocker and High findings. A finding marked `also <axis>` counts only in the lens that owns its fault (step 5). Pass one `--severity` per lens and round with every `--item`: its counts cover every raised finding, accepted and rejected, by the severity the agent gave (format: `lens tally add --severity`). A finding's round is `fix` when a `delta` round (conflict-merge rounds included) first raised it, else `first`; plan reviews follow the same rule. A finding a later round repeats (same `file:line`, same fault) counts once, in the round that first raised it, in both `--item` and `--severity`.
10. Once, at the end of the session's last review (the caller says "last review: yes": the user, `specify`, `slice`, or `conduct` in its cumulative review; `build` says "no" and sums itself when its caller said "yes", or when it asks the user at its close and the user says yes), run `lens tally sum` and then `observe apply --file <printed path>` (`observe apply` is not run after a `saved later: lens sum` line). A later apply replaces the session's lens lines; `--lower` only after a review's counts were stored again, lower, for a finding judged wrong once counted, or whose severity or round was corrected.

## Delta rounds

For a delta or conflict-merge round, read [delta-rounds.md](delta-rounds.md).

## When an agent's read fails

When an agent's read fails, read [READ-FAILS.md](READ-FAILS.md).
