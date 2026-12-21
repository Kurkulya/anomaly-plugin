# ADR-0105: Label batches and the hand sample are a simple random sample, ordered by a hash

Status: Proposed; adds the pick order that ADR-0100 left open; replaces none; partly superseded by ADR-0107 (the hand sample is a plain random sample) · Date: 2026-12-21 · Owner: VK · Revisit-by: 2027-03-21

Decision: `raised batch` and `raised hand-sample` pick in the order of the sha256 of a name: the finding's id for a cause batch and the hand sample, the ticket (project folder, unit, number) for an origin batch. In a batch, what the owner labelled by hand still comes first. The sample is proportional to the findings, not an even number per unit.

Why: the file order gave only the oldest sessions. The first 100 cause labels of one home came from 2 sessions of 2 days, so their shares said nothing about later releases. With the hash order, 100 findings of the same home cover 63 sessions of 35 units.

Revisit: when a report must compare units with each other; when a cause that matters is too rare to show in a batch; or 2027-03-21.

## Decision

- One function, `sample_order` in `raised.py`, gives the order for all three picks.
- An origin batch orders tickets, not findings. A packet holds every waiting finding of its ticket, so with an order by finding a ticket with many findings would come first more often. So an origin batch is a random sample of tickets, not of single findings (a cluster sample), and shares from a few packets vary more.
- No label is dropped or changed, as ADR-0100 says. Labels stored before this order stay in the shares of `raised report` and lean to the oldest sessions.

## Why

- The question of the report is which causes make the most review work. That is a share of all findings, so each finding needs the same chance.
- A hash needs no stored seed: the same rows and labels give the same batch, on each run and in any file order.

## Alternatives rejected

- **An even number per unit.** Units differ a lot in size, so the findings of a small unit would count too much in every share.
- **The newest findings first.** It hides the time before a change, which a before and after comparison needs.
- **A random draw with a seed.** The seed would have to be stored or passed for a run to be repeated.

## Accepted risks

- [ ] A unit with few findings may get no place in a batch. Owner: VK · revisit 2027-03-21.
- [ ] The shares of the first report after this change still hold the labels of the old order. Owner: VK · revisit 2027-03-21.
- [ ] Hand-labelled findings are chosen first, so a batch smaller than the hand sample holds only those. The hand sample draws findings, so a ticket with many findings is more likely to be in it, and the first origin batches lean to such tickets. Owner: VK · revisit 2027-03-21.
