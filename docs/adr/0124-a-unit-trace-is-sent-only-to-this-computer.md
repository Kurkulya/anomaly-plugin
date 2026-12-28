# ADR-0124: A unit trace is sent only to a viewer on this computer

Status: Accepted · Date: 2026-12-28 · Owner: VK

Decision: `anomaly trace` writes a file, and only with `--send` posts it, only to an `http` address with the host `localhost`, `127.0.0.1` or `::1`. It uses no proxy and follows no redirect. A trace holds ids, names, times and numbers, never prompts, commands, file paths, session titles or agent descriptions.
Why: unit and ticket names of a work repository are private. With a free address, one wrong value would send them to another computer. A proxy setting or a redirect could do the same without the user seeing it.
Revisit: when a team needs a shared viewer.

## Context

The durable data and the transcripts stay on the machine they were made on. Data about a unit leaves it only when the user approves a push or a pull request.

## Alternatives rejected

- Write a file only: nothing is ever sent, but the user must load each file into the viewer by hand.
- Send to any address the user names: works with hosted viewers, but a wrong address leaks names.

## Accepted risks

- [ ] A program on this computer that listens on the port gets the names. Owner: VK.

## Sources

ADR-0003 (privacy refuses, it does not redact), ADR-0057 and ADR-0106 (text is stored only when the user turns it on).
