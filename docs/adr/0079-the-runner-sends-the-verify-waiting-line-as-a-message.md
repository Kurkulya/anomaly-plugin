# ADR-0079: The runner sends the verify waiting line as a message and keeps its hand-back

Status: Proposed; partly supersedes ADR-0044 (the sentence that a runner hands back `waiting: <command id> verify`) · Date: 2026-12-08 · Owner: VK · Revisit-by: 2027-03-08

Decision: a build runner that starts the full verify in the background sends `waiting: <command id> verify` to its caller with the host's message tool, when the host has one, and ends its turn with no hand-back. The hand-back stays for the branch tip, the close summary and a `stop:`. A host with no message tool keeps the rule of ADR-0044.
Why: the host delivers one report per run of a subagent, and a wake by a finished background command starts no new run. The waiting line spent that one report on a line conduct reads as no news, so the real result was refused.
Revisit: when a host delivers more than one report per run; when a second host gets a message tool and no probe of this route ran on it; or 2027-03-08.

## Context

ADR-0044 put build's full verify in the background and told the runner to hand back `waiting: <command id> verify` right after the start. In the transcripts of 23 sessions that logged the problem, 42 hand-backs were refused by the host with "an earlier report of yours was already delivered". 40 of them came after a delivered verify waiting line, 37 with no message in between. The refused report was a branch tip or a close summary 34 times. No refusal came after an agent waiting line (`waiting: <agent ids> <why>`): the agent's reply is a new message, and a new message starts a new run.

## Decision

- **The verify wait.** After the background start of build's full verify, the runner sends the waiting line with the host's message tool and ends its turn. It makes no hand-back for it.
- **The hand-back.** It is kept for the branch tip, the close summary and a `stop:`. The rule that a run ends only with one of the four hand-backs gets this one exception.
- **Conduct.** A verify waiting line that arrives as a message is no news, as the handed-back one was.
- **Other hosts.** The runner text uses the if available, else form: the host's message tool if available, else a hand-back of the line. No host value is added.
- **The agent waiting line** stays a hand-back.

## Why

- One live run on the one host with a message tool showed the route: the line arrived by message, the turn ended, the command's exit woke the agent, and its hand-back was delivered.
- The "if available, else" form is the form the runner text already uses for the hand-back tool, so a host that was not probed keeps its behaviour.

## Alternatives rejected

- No waiting line at all: on the probed host the caller is told by the host that the agent waits, but conduct's rule for a run that ends with none of its lines relies on the line, and other hosts may say nothing.
- A host value for the message tool: a host declares two capability values today; a third for one sentence is more than the "if available, else" form needs.

## Open

- [ ] The wake-up of a runner whose turn ended with a background command still running rests on the runs behind ADR-0044 and on one probe, in one app version. Owner: VK · revisit 2027-03-08.
