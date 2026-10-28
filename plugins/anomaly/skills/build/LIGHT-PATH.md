## Light path: a free-text task [N8, N9, AC-39]

Start as in SKILL.md's Start, but:
1. `ticket adhoc` prints the ticket's path; pass that path where `<unit folder>/NN` stands. Work-unit key = that file name without `.md`. `build start`/`close` take no `--ticket` or `--docs`. Resume by that path.
2. A `branch` or `commit` value that holds `<key>`: as Start step 2. [I2]
3. Start branch = the head's branch; read it for the integration branch, `<integration>` and `<checkout>` in SKILL.md (no step 6). Detached head, head on the base branch, or (resuming) off the start branch: ask the user. [I8] Ticket-branch slug and merge subject use the adhoc stem.
4. Red first, Implement and the Shared close, with a combined review and no `seams prune` or `seams add`; `high_cap`, `last_ticket` ask.
