# ADR-0068: CI signs and tags a release when the version changes

Status: Proposed · Date: 2026-12-06 · Owner: VK · Revisit-by: 2027-03-06

Decision: a push to `main` whose `plugin.json` version has no `vX.Y.Z` tag yet makes CI create that tag, signed with a release-only SSH key, and a GitHub Release whose notes are the CHANGELOG section of that version. The version bump and the CHANGELOG section stay a human pull request; a unit test keeps `plugin.json`, `pyproject.toml` and the newest CHANGELOG section on one number.
Why: the hand-made tag was the one release step done outside a pull request, and it could be forgotten or made on the wrong commit. A version number and the "action needed" notes need human judgement, so only the tag moves to CI.
Revisit: when a release-PR tool would save more than it costs, or the signing secret is exposed; or 2027-03-06.

## Context

Releases are signed git tags `vX.Y.Z` (README, CHANGELOG). The maintainer bumped `plugin.json` and `pyproject.toml`, wrote the CHANGELOG section, merged, and then made and pushed a signed tag by hand with a personal key. CI ran only the test suite, with read-only access. A test pinned the version to `0.2.0`, so a bump also meant a test edit.

## Decision

- The `release` job in `.github/workflows/tests.yml` runs on a push to `main`, after the `unittest` job passes. It stops when the tag for the `plugin.json` version and its GitHub Release both exist, so a merge without a bump releases nothing.
- With no tag, it signs `vX.Y.Z` on the merge commit with the key in the `RELEASE_SIGNING_KEY` secret (`gpg.format ssh`), checks the signature against `.github/allowed_signers`, and pushes the tag. With a tag but no GitHub Release (an earlier run failed after the push, or a release from before this job), it checks the tag's signature against `.github/allowed_signers` and only then creates the release, so a hand-pushed unsigned tag never gets one. The notes are the CHANGELOG section, read by `.github/scripts/release_notes.py`.
- The secret lives in a GitHub environment named `release`, which only `main` may deploy to, so a workflow edited on another branch cannot read it. This is a repository setting the repo cannot show: the environment's deployment branches are `main` only, and `RELEASE_SIGNING_KEY` is an environment secret with no repository secret of the same name.
- No secret means a failed job, never an unsigned tag. A missing CHANGELOG section also fails the job.
- The signing key is used only for releases. `.github/allowed_signers` holds its public half and the maintainer's public key, which signed `v0.1.0` and `v0.2.0` by hand, so a user can run `git tag -v` on any release. The principals are neutral names, not email addresses.
- Both actions are pinned to a full commit, and the release checkout keeps no token in `.git/config`; the tag push gets the workflow token through `gh auth setup-git`, never in the command line.
- `VersionMatchTest` no longer pins a number: it checks that `plugin.json`, `pyproject.toml` and the newest `## vX.Y.Z` CHANGELOG heading agree, and that the CHANGELOG sections go from the newest version down, so a lower version cannot become a release.
- The job runs in one `release` concurrency group, so two pushes never race to make the same tag.

## Why

- Tagging is mechanical once the number is chosen; the number and the breaking-change notes are not.
- A separate key can be rotated or revoked without touching the maintainer's own key.
- Signing in CI keeps the README promise that releases are signed tags.

## Alternatives rejected

- A release-PR bot that derives the number from commit types: a third-party action and config for a step that happens a few times a year, and its drafted notes still need the human "action needed" text.
- A version bump and tag on every merge: CI would need to push to `main`, and every merge would become a release.
- Unsigned CI tags: simpler, but they break the README promise and give users nothing to verify.

## Accepted risks

- [ ] Anyone who can push to `main`, or change the `release` environment's rules, can use the signing key through a workflow. Owner: VK · revisit 2027-03-06.
- [ ] No tag ruleset protects `v*` tags and no CODEOWNERS file guards `.github/`: a hand-made or moved tag shows only on `git tag -v`. On a single-writer repository both guard mainly against the owner's own mistakes; revisit when a second writer joins. Owner: VK · revisit 2027-03-06.
- [ ] A version bump merged by mistake releases at once; the version test makes the bump visible in review, nothing stops it. Owner: VK · revisit 2027-03-06.
- [ ] A tag pushed with the workflow token starts no other workflow; nothing runs on tags today. Owner: VK · revisit 2027-03-06.

## Revisit

When a release-PR tool would save more than it costs, or the signing secret is exposed; or 2027-03-06.

## Sources

User request, 2026-12-06.
