### 2026-12-23 — Polish follow-up: steps, the approval chip's contrast, the home cards (lane C)

Fixes from the coordinator's after-merge screenshots of rounds 1–2b.

## What changed

- **QA-1223-1:** only the first open step says "Next", later ones "Later". An internal step's name
  stays hidden (REQ-SR-051 AC2).
- **QA-1223-2:** the approvals card's state chip uses the shared, contrast-checked `ToneTag`.
- **QA-1223-3:** the home's KPI cards fill their row's height, and their labels wrap (KpiTile
  `fill` and `wrapLabel`, opt-in).
- **Lane B's #1059 nit:** a whole-number `count` in an approval summary line pluralises.
