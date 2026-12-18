---
description: Label the raised findings with causes and origins, then name the weak points from the report counts. Use when the user asks why reviews raise findings, for the causes of findings, or to refresh the raised-findings report.
---

# findings

Reviewers raise findings. This skill gives each stored finding a cause and an origin label, then reads
the counts of `anomaly raised report` to name the weak points of the pipeline. It only reads and
labels: it changes nothing in the plugin.

## Run it

Run each command with the Bash tool. The report command is:

```
anomaly raised report
```

1. Run `anomaly raised report`. On a line that says `raised: off`, say that the profile key `finding_text` is not `on`, and stop. On a line that says `raised report: no rows`, say that the session-start hook fills the rows (or that the user can run `anomaly raised collect`), and stop.
2. Label at most one cause batch and one origin batch per run, unless the user asks for more.
3. For a cause batch, run `anomaly raised batch cause --out <new file>`. For an origin batch, run `anomaly raised batch origin --out <new or empty folder>`. Keep the default `--limit` unless the user asks for more. The command prints the count of rows or packets written; for a cause batch a count of 0 means nothing is waiting, for an origin batch it means no packet could be built; skip a batch with a count of 0.
4. Dispatch `anomaly:label` on the `label` role (model, then effort if set) with the file or folder of the batch and the kind of label, and store its reply with `anomaly raised label --file <reply file> --model <model name>`, one reply file per batch. The main session writes the reply of the labeller to that file, outside the repo working tree (the session scratchpad); `--file -` reads standard input instead.
5. Run `anomaly raised report` again, after the replies of the batches are stored.

## Weak points

Name the weak points of the pipeline from these lines of the report, each with its count and no other source:

- `cause <key>: N`, the findings of one cause; a large count is a weak point.
- `other share: N%` or `other share: none`; a high share means the cause values do not fit the findings.
- `no cause label: N`, the findings still without a cause.
- `<kind>: labels unchecked`, the labels of that kind are not yet checked against hand labels; say so before using them.
- `tickets <cause|origin> <value>: N · fix rounds … · High … · minutes … · tokens … · dollars …`, the cost of the tickets with that cause or origin; when `dollars` ends `(N of M units without a full price)`, N of the M units have a session with no price, so say so before using the dollars.
- `a link, not a proof: tokens and dollars are unit averages`; once after the tickets lines, so the tokens and dollars of a tickets line are averages of the unit, a link, not a proof.
- `subagent seconds <type>: N`, the time of each subagent type.

## Rules

- Change no skill, agent or rule text in this run; each weak point becomes its own unit of work, which the user starts.
- Name a weak point only with the counts of the report, and never invent a report line.
- Do not open transcript files yourself and do not edit `raised-findings.jsonl` or `finding-labels.jsonl` by hand.
- Before a decision, say what it is about from zero (which part, what it does today, what goes wrong) and why the user's call is needed, and give the reason for your pick.
