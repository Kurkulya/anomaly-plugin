# Proposed Amended lines

For the main window, at the end of the review only. Keep the lines of all rounds; `anomaly:feature` labels each `fact` or `decision`.

1. A `fact` line names the `file:line` that shows it; one with no cite is a `decision` line. With `amend_facts` at `ask`, every line is a `decision` line.
2. With `amend_facts` at `auto`, check each `fact` line against the code it cites. For a confirmed line that states just the moved cite or the corrected claim, write it with no question (step 4) and record `auto: amend_facts → <ticket>`: in a runner, as one of its `auto:` lines; otherwise with the `log add` call of SKILL.md, `log add <work-unit folder>` (no work unit means no line). Any other line, or one the check does not confirm, becomes a `decision` line.
3. Handle `decision` lines by caller:
   - Under conduct (a runner, or conduct's own window for an inline build): the `decision` lines are handed back unasked; conduct asks them at its next real stop.
   - Otherwise (a review the user started, or a build the user started): show one list of the lines not yet written and ask one yes at the end of the review; a yes writes each (step 4), a no writes none.
4. Write a line with `ticket amend <file> --after <AC-n|D-n|T-n> '<text>'`; a line with no AC-n, D-n or T-n gets `ticket amend <file> '<text>'`, without `--after`. List them in the handoff.
5. At steps 3 and 4, before a line is shown or written, check each behaviour claim in it (what raises, reads, returns) against the code at its cites, not only the cites themselves; reword or drop a wrong clause before the user's yes.
