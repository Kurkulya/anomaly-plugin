---
name: release
description: Prepare a release of this repository's plugin. Proposes the version number, drafts the CHANGELOG section, bumps the version files and opens the release pull request; CI signs the tag and publishes the GitHub Release after the merge. Use when the user says "make a release", "cut a release" or "release vX.Y.Z".
disable-model-invocation: true
---

# release

A release is one pull request. It sets the new number in `plugins/anomaly/.claude-plugin/plugin.json`, the root `pyproject.toml` and `VERSION` in `plugins/anomaly/anomaly_loop/upgrade.py`, adds the entry of the new number to `VERSION_TABLE` in that file, and adds a `## vX.Y.Z — <date>` section at the top of `CHANGELOG.md`. After the merge, the `release` job in `.github/workflows/tests.yml` signs and pushes the tag and publishes the GitHub Release (ADR-0068). This skill prepares that pull request and stops.

Never create, push or move a tag, and never merge: the tag is CI's job and the merge is the user's.

## Steps

1. **Start clean.** Run `git fetch origin`. Stop and tell the user when the working tree has changes, or when the branch to release from is not up to date with `origin/main`. Release from `main` unless the user names another base.
2. **Check the roadmap.** Run `python plugins/anomaly/scripts/anomaly.py roadmap check`. Show the user each problem and warning line, and go on only after they fix the roadmap or accept those lines. After a fix, run the check again. With no roadmap file, go on. If the command fails (exit 2), show the error and stop.
3. **Check the overdue dates.** Find the newest tag with `git describe --tags --abbrev=0 --match 'v*' origin/main`, then run `python plugins/anomaly/scripts/anomaly.py docs scan <tag>..origin/main`. At exit 0 or 1 alike, show the user every `adr-overdue` and `todo-overdue` line of a tracked file; exit 1 only means that the range touched a file with a finding, of any kind. Leave out the lines under `.anomaly/`: they are untracked drafts. Go on only after the user fixes or accepts those lines. A fix goes to `main` in its own pull request first; then start again at step 1. If the command fails (exit 2), show the error and stop.
4. **Collect.** Take the tag that step 3 found. List the commits since it with `git log --first-parent --oneline <tag>..origin/main`. For each merge, read its pull request title and body (`gh pr view <number>`), and note the ADRs that the range added (`git diff --name-only --diff-filter=A <tag>..origin/main -- docs/adr`). When the range is empty, say there is nothing to release and stop.
5. **Propose the number.** Follow the rule in the `CHANGELOG.md` preamble. While the first number is 0:
   - a change that needs action from users (a removed or renamed command, skill or port, a file format change, a new required setting) is a minor step;
   - a change in what a skill does is also a minor step;
   - fixes and documentation only are a patch step.
   Show the number, the one change that decided it, and the lower step you did not pick. Wait for the user's yes or their number.
6. **Draft the section.** Write it in the house style of the sections below it:
   - the heading `## vX.Y.Z — YYYY-MM-DD`, with today's date;
   - `Breaking changes (action needed):` first, only when there are such changes; each bullet says what changed and what the user must do;
   - then `Added:`, `Changed:` and `Fixed:`, each only when it has items; each bullet links its ADR as `[ADR-NNNN](docs/adr/<file>)` when one exists;
   - plain words, one item per change, no commit hashes, no pull request numbers in the text.
   Show the whole section and wait for the user's yes or edits.
7. **Branch and write.** Create `chore/no-ticket/release-vX.Y.Z` from `origin/main` with `git switch --no-track -c <branch> origin/main`. Set `"version"` in `plugin.json` and `version` under `[project]` in `pyproject.toml` to the new number, and set `VERSION` in `plugins/anomaly/anomaly_loop/upgrade.py` to it. Add a `VERSION_TABLE` entry in that file, keyed by the `'X.Y.Z'` version string: a lower-case phrase with no closing period, like the `0.2.0` entry, saying what the version changed; the upgrade notice joins the entries. Insert the section above the newest `## v` heading in `CHANGELOG.md`; leave the preamble unchanged.
8. **Check.** Run `python -m unittest discover` in `plugins/anomaly`. `VersionMatchTest` (`tests/test_pipeline_files.py`) checks that the version files, `VERSION`, `VERSION_TABLE` and the CHANGELOG sections agree; fix the files, never the test.
9. **Open the pull request.** Commit the four files (`plugin.json`, `pyproject.toml`, `upgrade.py`, `CHANGELOG.md`) as `chore(release): vX.Y.Z`, with a body that names the deciding change. Push the branch and run `gh pr create --base main` with the title `chore(release): vX.Y.Z` and the CHANGELOG section as the body. Give the user the pull request link and say what happens after the merge: CI signs `vX.Y.Z`, pushes it and publishes the GitHub Release.

## When CI did not finish a release

A failed `release` job leaves one of two states. With no tag, fix the cause in a normal pull request; the next push to `main` releases. With the tag but no GitHub Release, re-run the job: it verifies the tag's signature and creates only the release. Never move or delete a tag that was pushed; a wrong release is followed by a new, higher number.
