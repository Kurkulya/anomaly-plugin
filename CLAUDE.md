# anomaly

An AI-independent feedback loop and development pipeline CLI (`anomaly`, exposed by `pyproject.toml` → `plugins/anomaly/anomaly_loop/cli.py`, with `plugins/anomaly/scripts/anomaly.py` as direct-script fallback) plus multi-host skills, agents, and thin host integrations under `plugins/anomaly/anomaly_loop/hosts/`. Here a **host** is the AI runtime (`claude`, `antigravity`, `codex`, `cursor`, `generic`), distinct from an **adapter** (a `ports.py` environment tool value). `docs/reference.md` is the reference for commands, file formats and rules; it summarises each skill and links its SKILL.md; the README is the short landing page.

## Commands

```
pip install -e .
anomaly host install <claude|antigravity|codex> [--target <dir>]
cd plugins/anomaly
python -m unittest discover
```

Standard library only (Python 3.13+). Runtime paths and host/session discovery use `ANOMALY_HOME`, `ANOMALY_DATA`, `ANOMALY_HOST`, and `ANOMALY_SESSION_ID`; `profile.md` and repo overrides scope model picks per host with `models.<host>:` (bare `models:` aliases `models.claude:`).

## Where things live

- `plugins/anomaly/anomaly_loop/` — CLI code (`plugins/anomaly/anomaly_loop/hosts/` — 5-plug host modules); `tests/` — unittest suite and bench fixtures.
- `pyproject.toml` — standalone `anomaly` CLI package (`anomaly = "anomaly_loop.cli:main"`).
- `docs/adr/` — the why of each decision. `CONTEXT.md` — glossary.
- `.anomaly/` — work units (stories, tickets, briefs) and `.anomaly/roadmap.md` (ADR-0103). Git-excluded (ADR-0011):
  they exist only in the local checkout, never in a clone.
- `.claude/skills/release/` — the `/release` project skill: prepares the release pull request;
  the `release` job in `.github/workflows/tests.yml` tags after the merge (ADR-0068).

## Rules

- **Tracked text holds no environment facts**: no employer, product, repository or colleague names, no
  local paths. `plugins/anomaly/tests/test_neutral.py` guards plugin files.
- **Edit cited files last.** Docs cite other files by `file:line`. Never insert lines above a
  cited line; append, or re-check every cite below the insert. The rule binds cites in tracked
  files only; a cite in a `.anomaly/` note gets an Amended line instead.
- **Fix cheap Lows before the merge.** At a ticket's close, conduct included, fix the cheap Low
  and Nit review findings in the same change, a delta round's included. A Low or Nit raised by a
  delta round is fixed with the touched tests run and no further delta round (ADR-0066,
  ADR-0097). Under conduct (a unit with more than one ticket), a Low, Nit or Medium that needs a
  decision waits for the finish as a held finding of kind `ask` (ADR-0094, ADR-0097), and a
  ticket's `Open:` stays `none`. Elsewhere (standalone build, light path, one-ticket unit), ask
  only about items that need a decision; `Open:` holds only decision items, items kept open on
  purpose and a delta round's new Medium outside the fixed lines. A fix brief changes only the
  lines each finding names; when a fix adds a branch, check or clause, the same brief names the
  test that covers it.
- **Show every case in a display choice.** When asking how output should look, show the exact
  line for every code path the choice touches, not one example.
- **Start an audit from the roadmap.** An audit of the plugin starts from `.anomaly/roadmap.md` and the last audit note.
- **Read shared links in full** before reporting on them; say so if only a summary was seen.
- **Before calling a skill missing**, find its `SKILL.md` on disk; slash-only skills are not in
  the skill list.
- **Windows paths in scripts**: write backslash paths with an editor tool or a raw string, never
  through `sed` or a plain Python literal. Write files with `newline='\n'`.
- **Skill-text tests check one block.** A skill-text test checks its key tokens inside one
  paragraph, bullet, or numbered step block, through the `rule_sentences` helper of
  `plugins/anomaly/tests/test_cli.py`, never across a character window.
- **`Accepted` means merged to `main`.** An ADR in `docs/adr/` says `Accepted`, or `Superseded` when
  another ADR replaces it, and never `Proposed` (ADR-0118). `plugins/anomaly/tests/test_adr.py`
  guards the statuses.
- **A revisit date only when the date is the trigger.** An ADR has a revisit date only when the date
  itself is the trigger; otherwise it names the event that reopens it (ADR-0118).
- **A new module needs a domain.** Give each new module of `anomaly_loop/` a domain in
  `plugins/anomaly/tests/test_module_map.py` (ADR-0125).
- **A module keeps three more rules.** No import circle, 600 lines at most, no new direct call to
  a program, the network or a file. See `plugins/anomaly/tests/test_module_map.py` and
  ADR-0126.
