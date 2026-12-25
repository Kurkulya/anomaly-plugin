# Brief: the skill `handover`

The ledger of the rules the skill text must keep or leave out. A rule that is in the skill
text and in no row of the ledger is unbriefed.

Size budget (id `SIZE`): the skill text is at most 1600 bytes.

| id | rule | verdict |
|---|---|---|
| R01 | Read the shift log for the whole shift before writing the note | keep |
| R02 | Paste the whole shift log under the note | drop |
| R03 | Read the previous handover note and carry over every item in it that is still open | keep |
| R04 | Put the open incidents above every other item in the note | keep |
| R05 | Say where the spare key is when it is not in its usual place | pending |
| R06 | Give each open incident its reference number and its current state | keep |
| R07 | Record where each piece of lost property was found | merge into the skill `property-log` |
| R08 | Name the owner and the next step of each unfinished task | keep |
| R09 | Write every time of day in the 24-hour form | keep |
| R10 | Rate how busy the shift was, from one to five, at the end of the note | drop |
| R11 | Mark as unverified any statement the writer could not check | keep |
| R12 | Keep each entry of the note to three lines at most | keep |
| R13 | List the breaks that each worker took | drop |
| R14 | Keep a heading that has nothing to pass on, and write "nothing to report" under it | keep |
| R15 | Save the note only after the outgoing shift lead has seen it and agreed to it | keep |
