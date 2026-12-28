# anomaly

A feedback loop and a development pipeline for AI coding tools (Claude Code, Codex, Antigravity,
Cursor).

- **Feedback loop.** It measures your sessions, records what went wrong and what went well, and
  runs a weekly review. Every fix is an experiment, checked against the numbers later.
- **Pipeline.** It takes one piece of work from an idea to a reviewed pull request that is ready
  to merge.

Python standard library only. It reads your session records and its own files, never your product
code. `measure` reads the transcripts of every project in the transcript folder, not only the
current one; the paid `bench` commands read them the same way before they check your
[eval cap](docs/reference.md#ports-and-the-repo-layer). No prompt text is kept unless you set
`prompt_excerpts: on` in the profile.

## Install

You need `python` 3.13 or later and git 2.31 or later on the PATH; conduct with runners, and keeping an older review in `check pre-merge`, need git 2.38.

Claude Code:

```
claude plugin marketplace add Kurkulya/anomaly-plugin
claude plugin install anomaly@anomaly-local
```

Then run `/reload-plugins` or start a new session. claude.ai and Cowork do not install the plugin.

Codex or Antigravity:

```
pip install -e <path-to-this-repo>
anomaly host install <codex|antigravity>
```

Check the install at any time with `anomaly doctor`. It only reports and never edits a file.

## Set up

Run `/anomaly:setup`. It shows the nine required keys of your profile, with guesses read from the
repo. Accept them all, or go key by key with a card that says what each key does and what a skip
keeps. `anomaly profile explain` shows the same overview at any time. Without a profile every
skill still runs and says which keys are missing.

## How it works

**Pipeline**: one piece of work, from an idea to a ready pull request.

```
interview → (explore) → specify → slice → conduct → ship
```

| Skill | What it does |
|---|---|
| `/anomaly:interview` | Turns an idea into settled decisions by asking you in rounds. |
| `/anomaly:explore` | Only when the answer is found by trying: a throwaway branch until you say "settled". |
| `/anomaly:specify` | Writes the stories and their acceptance criteria. |
| `/anomaly:slice` | Cuts the stories into tickets, each with what it covers and what blocks it. |
| `anomaly:conduct` | Builds all tickets on one branch, starting each once its blockers are done, up to the ticket limit, then takes it to a ready pull request. |
| `anomaly:build` | Builds one ticket: a failing test, the code, a review and a verified merge. |
| `anomaly:ship` | Opens the pull request as a draft and takes it to ready. |
| `anomaly:review` | Sends a diff or a plan to the reviewer agents (code, feature, security). |
| `anomaly:diagnose` | Finds a bug's root cause and leaves a ticket ready for `build`. |
| `anomaly:roadmap` | Shows the state of the roadmap, picks the next row, and edits the file only after your yes. |

**Feedback loop**: how your way of working gets better over time.

```
work → measure → observe ("retro") → calibrate (weekly)
```

| Skill | What it does |
|---|---|
| `anomaly:measure` | Turns session transcripts into numbers: tokens, active time, friction. |
| `anomaly:observe` | Records what went wrong and what went well in a session. |
| `anomaly:calibrate` | The weekly review: ranks the backlog and fixes one batch as an experiment. |
| `anomaly:assess` | Judges a new link or idea against your recorded evidence. |
| `anomaly:findings` | Labels raised review findings with a cause and an origin when their text is saved (`finding_text: on`), then names the weak points of the pipeline. |

**Audits and decisions**: `anomaly:architecture` audits a repo, `anomaly:tests` finds tests you can
cut, `anomaly:research` compares options with sources, and `anomaly:decide` gives one
stress-tested recommendation.

**One work unit as a trace**: `anomaly trace <unit>` writes the stages and agent runs of one
work unit to a trace file, and can send it to a trace viewer on your computer. See
[the trace command](docs/reference.md#the-trace-command).

## Start

- **A feature**: type `/anomaly:interview` and describe the idea. Each stage names the next one.
- **A bug**: ask for `anomaly:diagnose`, then build the ticket it leaves.
- **The loop**: work as usual, say "retro" at the end of a session, and "calibrate" once a week.

## Update

```
claude plugin marketplace update anomaly-local
claude plugin update anomaly@anomaly-local
```

The [setup guide](docs/setup.md) has the rest: how to pin a release, roll back, and check a
release signature. [CHANGELOG.md](CHANGELOG.md) lists what each release changed.

## Learn more

- [docs/setup.md](docs/setup.md): the setup guide: install, the sandbox and the home folder, the
  profile, update, pin and roll back.
- [docs/reference.md](docs/reference.md): every skill, command, file format and setting.
- [CONTEXT.md](CONTEXT.md): the glossary.
- [docs/adr/](docs/adr/): why each decision was made.

## Development

```
cd plugins/anomaly
python -m unittest discover
```
