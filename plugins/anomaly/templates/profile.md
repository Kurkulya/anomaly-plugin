---
# Copy this file to <home>/profile.md and replace the placeholder values.
# Format: `key: value`. Indented lines continue the previous value.
# A line that starts with `#` is a comment.
# A key counts as missing when it is absent, blank or still a <placeholder>; the skills still run without it.
# The value `none` on a port key counts as set and keeps that port's core default (`anomaly profile explain <key>`).

# Where work items live and how they are tracked.
tracker: local markdown files under <repo>/.anomaly/<work-unit>/
# The repo-root file that holds the project vocabulary.
glossary_file: CONTEXT.md
# A regular expression that matches one ticket key in a branch name. `measure` uses it
# for the ticket_keys field of every metrics row.
ticket_key: [A-Z][A-Z0-9]+-\d+
# How branches are named.
branch_pattern: <type>/<key>/<slug>
# How commit messages are written.
commit_style: <type>(<key>): <summary>
# Which agent writes code, per stack. One `stack: agent` per indented line, with a space after
# the colon.
implementers:
  stack-a: <agent id>
  stack-b: <agent id>
# The tool that opens and updates the merge request: `glab` or `gh`. Without it `mr put` only
# prints the title and body.
mr_tool: <glab or gh>
# The skill or tool that checks a user interface.
verify_ui: <skill or tool>
# Where requirements come from, and whether the loop may write to it.
issue_source: <tracker name, read-only or read-write>

# Optional: skills that mean "this session was build work". This key is how sessions become
# `build`: the plugin ships no default list, so without it no session counts as build.
# build_skills: skill-a, skill-b

# Optional: the plugin's folder inside its git checkout (for example <checkout>/plugins/anomaly).
# Needed only when the installed plugin is a git-ignored copy and so has no repository of its
# own; `~` is expanded.
# plugin_repo: <path to the plugin folder in its git checkout>

# Optional ports for the pipeline (`ports` prints them). Absent, blank or a <placeholder>:
# the port stays on its core default. `implementers` and `verify_ui` above are ports too.
# Which agent writes acceptance tests, per stack. One `stack: agent` per indented line, with a
# space after the colon.
test_writers:
  stack-a: <agent id>
# Environment conventions read after the repo's own docs, per stack. One `stack: path` per indented
# line, with a space after the colon.
conventions:
  stack-a: <path to the conventions doc>
# Reviewers added beside the plugin's own three, separated by commas; a `code: <agent>` or `security: <agent>` line runs in place of that core reviewer.
reviewers: <agent id>
# Context skills added beside reading the repo, separated by commas.
gather: <skill>
# The tool the CI step watches and reads logs with.
ci: <ci tool>
# The tool or command that shows the explore stage's result, such as an emulator, a probe script
# or curl. Core default: the built-in browser preview.
feedback: <tool or command>
# Where the interview fetches the files of a reference, such as `claude-design`.
# Core default: the user names or saves the files.
reference_source: <source>
# The line that holds the ticket key. Core default: Key.
key_line: <line name>
# The repo folder ADR drafts are moved to. Core default: docs/adr/.
adr_folder: <repo-relative folder>
# Optional: default AI runtime host when no --host, ANOMALY_HOST, or live AI env var is set
# (claude, antigravity, codex, cursor, or generic). Core default: claude.
default_host: <host>
# The model per dispatch role. One role per indented line; a value is `<model>` or `<model> <effort>`
# (effort: low, medium, high, xhigh or max). A review_* role you leave out takes the value of review (review_combined: of review_code).
# Bare `models:` aliases `models.claude:`; other hosts use `models.<host>:` (such as `models.antigravity:`).
models:
  explore: <model>
  implement: <model>
  implement_wide: <model>
  digest: <model>
  survey: <model>
  review: <model>
  review_code: <model>
  review_feature: <model>
  review_security: <model>
  review_combined: <model>
  deep_analysis: <model>
  browse: <model>
  orchestrate: <model>
  stress: <model>
  label: <model>
# Optional: user stops set to `auto` or `ask`, one `name: value` per indented line.
# Names and core defaults: see User stops in the reference.
# user_stops:
#   context_stop: ask
# Optional: the MR size budget in changed lines, a positive whole number. Above it slice
# proposes a split and conduct marks the MR "over budget". Core default: 1500.
# mr_lines: 1500
# Optional: the ticket limit, the most tickets of one work unit that run at the same time, a
# positive whole number. `conduct next` uses it; `ports` prints it. Core default: 4.
# parallel_tickets: 4
# Optional: `on` lets `measure` keep a short redacted excerpt of each typed prompt in the
# data folder, read by the digest's repeated-prompts section. Core default: off, no excerpt kept.
# prompt_excerpts: on
# Optional: `off` stops the stage starts from printing the `session name:` line. Core default: on.
# session_names: off
# Optional: each review finding is saved in your home folder without its text. `on` also saves the path,
# line, problem and fix of findings collected from then on. With the key off,
# `anomaly raised forget-text --write` removes stored text.
# Core default: off, no finding text saved.
# finding_text: on
# Optional: the eval cap, the list-price dollars of the paid bench sessions of one calendar month,
# a positive whole number. The digest shows the eval spend against it; `ports` prints it; `bench run`,
# `bench skill` and `bench replay` stop at it. Core default: 75.
# eval_month_usd: 75
---

Free text after the closing line is ignored.
