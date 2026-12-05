---
name: decide
description: Recommends one option for a choice, stress-tested. When a choice has open options, suggest it in one line; start only after the user's yes. A vendor comparison with a decision matrix and terms or registry proofs is research.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" *)
---

# decide

A recommendation for one choice, argued against before anyone acts on it: research, a draft,
stress lenses against the draft, a claim check, and a table of what changed. A **light mode** run
has 1 research agent and 1 stress lens; a **full mode** run has one research agent per topic and
all 3 stress lenses. The lens rules are in the `anomaly:stress` agent; this file does not repeat them.

## The CLI calls

One plain command each, exactly in this form: no chains, inline code, pipe into an interpreter, heredoc or redirection. Free text goes in single quotes; write a ' as ’. No `python`: try `python3`. Leave `--home` as written; unfilled, it falls back to the default home. `<unit folder>` is `.anomaly/<unit>/` in `<checkout>`.

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" worklog start <unit> decide --home '${user_config.home}'
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" ports --home '${user_config.home}' --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" preflight --home '${user_config.home}' --repo <checkout>
python "${CLAUDE_PLUGIN_ROOT}/scripts/anomaly.py" worklog add --feature <unit> --stage decide --session ${CLAUDE_SESSION_ID} --docs <unit folder> --home '${user_config.home}'
```

**Paths.** `<checkout>` is the root of the repo the choice is for (ask when the session is not in
one). Every file of a run goes in `.anomaly/<unit>/decide/` in `<checkout>`, named below as
`decide/NN-<name>.md`. It is git-excluded, so nothing here is committed. Each new file takes the
next free two-digit `NN` in that folder at the time it is written. Before the first write, make sure the file at `git rev-parse --git-path info/exclude` has a `.anomaly/` line, and add it when missing (the Edit tool, or the Write tool when the file itself is missing). Use that
command for the path: in a worktree `.git` is a file.

## Steps

1. **Scope with the user, one dialog.** Ask the real limit first (time, money, team, reversible or one-way), before any research or dispatch.
   Then recommend a mode: full when the choice is hard to reverse or has 3 or more options, else light.
   The user's pick sets the mode. Then ask the work unit name (`<unit>`), the options and the
   topics, and note how the run started: from an interview `Open:` item (the item and its file)
   or standalone. Then run `worklog start` and `ports`.
2. **Write the brief** at `decide/NN-brief.md`: the choice, the limit, the mode, the options and
   the topics with their questions. Give each topic its file number in the brief (the next free numbers after the brief) before the dispatch, so parallel agents never pick the same one.
   In light mode the brief gives the one agent one file for all its topics, as topic 1.
3. **Research.** Dispatch `anomaly:survey` agents in parallel, in one message (`survey` role: model, effort if set): exactly 1 in light mode, one per topic in full mode.
   The prompt is three lines: read `<checkout>/.anomaly/<unit>/decide/NN-brief.md` fully, you own topic N and write only `<checkout>/.anomaly/<unit>/decide/NN-<slug>.md` (the path the brief names for topic N), then reply in 8 lines. Run `preflight` once at the start and add its card text to each survey prompt, never saved to a file. [AC-22, D-18] A `blocked:` reply from an agent stops this step: show its command and both routes (your own terminal, or ask your admins), and never re-dispatch the agent or do its work. [AC-16, D-5]
   In full mode the main session may run `anomaly:research` for a vendor-shaped topic instead of a survey agent, with one line to the user that says so. Done when every topic file the brief named exists, or, for a topic handed to research, its decision matrix.
4. **Draft.** The main session writes the draft recommendation to `decide/NN-draft.md` from the topic files and the latest `research/NN-decision-matrix*.md` for a topic handed to research, before any stress dispatch.
   Before it advises where code lives, it reads the ADRs of `<checkout>` with Glob and Read, never from memory. [AC-47]
5. **Stress.** Dispatch `anomaly:stress` (`stress` role: model, effort if set) with one lens each, and pass the lens, the path of `decide/NN-draft.md`, `<checkout>` and a word limit.
   In light mode run only `redteam`.
   In full mode run `redteam`, `premortem` and `blindspots` in parallel, in one message.
   The main session writes each reply to `decide/NN-stress-<lens>.md`, ending with the agent's verdict line.
6. **Check the deciding claims, in the main session.** The main session re-reads each claim that decides the recommendation from its source.
   Record each in `decide/NN-verifications.md`: a quote of at most 15 words, the source, and either Proven or a correction.
   A claim that is not proven stays `Unknown` and never decides the recommendation.
7. **Recommend.** Write `decide/NN-recommendation.md`, the last file of the run.
   It holds one "what changed" table: the draft recommendation, each stress finding that changed it, the final recommendation and the facts that would flip it.
   A stress row may take its finding from the verdict line that ends each `decide/NN-stress-<lens>.md`.
8. **Close.** Run `worklog add` (stage `decide`, `--docs` the unit folder) first. Then end by how
   the run started, with one line:
   - From an interview `Open:` item: `/anomaly:interview Work unit <unit>. Idea: answer Open: <item> from <file>`, where `<file>` is `.anomaly/<unit>/decide/NN-recommendation.md`.
   - Standalone and hard to reverse: one line that suggests an ADR through `/anomaly:interview`, naming `.anomaly/<unit>/decide/NN-recommendation.md`.
   - Otherwise no line.

   Interview does not read `decide/` on its own, so the line names the file; its decisions cite
   `decide/NN-…:<line>`.
