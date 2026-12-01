## Light path: a free-text task

Start as in SKILL.md's Start, with these differences:
1. `ticket adhoc` prints the ticket's path; pass that path where `<unit folder>/NN` stands. The work-unit key is that file name without `.md`. `build start` and `build close` take no `--ticket` or `--docs`. Resume by that path.
2. A `branch` or `commit` value that holds `<key>` follows Start step 2.
3. The start branch is the head's branch; use it for the integration branch, `<integration>`, and `<checkout>` in SKILL.md (skip step 6). On a detached head, head on the base branch, or (when resuming) off the start branch, ask the user. Ticket-branch slug and merge subject use the adhoc stem.
4. Run Red first, Implement, and Shared close with a combined review and no `seams prune` or `seams add`; `high_cap` and `last_ticket` ask.
