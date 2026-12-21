# Stage boundaries

Where each planning stage ends, and what the user is offered next.

- `interview` ends when the user confirms the closing table of decisions and answers the routing
  question (known or found by trying), or stops. It writes `decisions.md` and offers `/anomaly:explore`
  or `/anomaly:specify`.
- `explore` ends when the user says "settled", or stops. It offers `/anomaly:specify <work unit>`.
- `specify` ends when `stories.md` passes the spec gate: every claim checked, every fitting edge row answered, no open question. It may
  draft ADRs and add decisions.
- `slice` ends when the user approves the ticket list and the tickets gate passes. It writes the
  tickets and, when the repo layer sets `command byte_caps`, adds the approved byte-budget raises to
  `decisions.md` as one dated `D-n` (step 5 of `skills/slice/SKILL.md`).
- `build` starts from one ticket; it is not a planning stage.

Each stage ends with one line naming the next skill (shape in `formats.md`).

## Context

- Never offer `/clear` between `interview`, `specify` and `slice`. The next stage needs what the
  last one found, so all three run in one window, up to the context line below.
- Never offer `/clear` between `interview`, `explore` and `specify` either, for the same reason.
- After `slice`, if the host can start a session, run `worklog name` first (`<unit> conduct --ticket
  <NN>` for conduct, `<unit> build --ticket <NN>` for build, `<NN>` the first startable ticket), offer a
  new session that runs the next command, and start it only on the user's yes, with the name (the text
  after `session name: `) as the new session's title. On a no, or if the host cannot start a
  session, offer `/clear` once, because the tickets are self-contained; the model never runs it, only the
  user does.
- Offer a session as a question, never as a card the user clicks: a host may refuse to detach
  a session the user started. A yes to another question, a dismissed question or no answer is a no. On
  the yes, start it; the starting session detaches it in the same turn, if the host can detach a started
  session, so its turn ends do not reach the starter. A refused detach prints one line to the user and stops
  nothing. The starter detaches only the session its own start created, with no lookup by title and no
  pick of the newest session; a session a person opens by hand is never detached.
- Plan in one window up to about 200k tokens of context. Past that zone, finish the stage at hand and
  write its files. Before `specify`, or if the host cannot start a session, tell the user a fresh
  window is the safer place for the next one.
- Past that zone, after `specify`, if the host can start a session, run `worklog name <unit> slice`,
  offer a new session that runs `/anomaly:slice <unit>`, and start it only on the user's yes, with the
  name (the text after `session name: `) as the new session's title; detach it as above. On a no, tell
  the user a fresh window is the safer place.
- Put commands for the user in the final message, not before a dialog. Start each git command handed
  to the user with `git --no-pager`.
- A reference that arrives after the interview is added to `references.md` and the `reference/` folder by the stage that learns of it, only after the user's yes.
