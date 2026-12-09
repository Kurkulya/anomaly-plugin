# Lower the service fee rate
Sources: sample unit of the slice proof · Gathered: 2026-12-09
Why: the fee is too high for small orders.
Rules for all stories: none

## 1. As a shop owner, I want the fee to be 5 percent of the amount, so that small orders cost less.
- AC-1 [behaviour]: `rates.fee(50)` returns 2.5.

## Out of scope
- A fee that depends on the amount — owner: TODO(sample, revisit 2027-06-01)
