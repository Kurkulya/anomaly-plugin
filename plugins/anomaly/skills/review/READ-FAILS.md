## When an agent's read fails

Keep no copy here; send the one copy to the same agent when `host subagent_resume = true` (from `ports`), or dispatch a fresh agent when `host subagent_resume = false`:

- `anomaly:code` in combined mode, [agents/feature.md](../../agents/feature.md): send its Ticket-mode checklist and Severity sections.
- `anomaly:feature` in rules mode, [rules-mode.md](rules-mode.md): send that file.
- `anomaly:plan`, [plan-spec.md](plan-spec.md) or [plan-tickets.md](plan-tickets.md): send the file of its mode.

`build` and `conduct` dispatch the UI walkthrough (`anomaly:ui-check`, `ui_check` port, `browse` model role and effort).
