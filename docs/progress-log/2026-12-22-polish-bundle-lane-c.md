### 2026-12-22 — Polish bundle: tenant text direction, plural probe (lane C)

Two small fixes from the 12-21 QA round and review notes. The portal hero's search button
(QA-1221-2) is its own draft: a visible design change, held for Haider.

- **QA-1221-3, tenant text direction.** Catalogue item and category names and descriptions are
  wrapped in `<bdi dir="auto">`, so an English summary on an Arabic page ends with its full
  stop. The block keeps the page's alignment.
- **Labels plural probe.** `label()` and `useLabels()` read a label's unfilled text to decide
  isolation; they now ask with the count when there is one. A plural-only key (`x_one`/`x_other`)
  no longer logs a false "[labels] missing label" warning.

Tests: labels 71/71 (two new: no warning for a plural-only key, through `label()` and the hook),
portal 153/153 (the summary's `bdi`), typecheck across all packages, eslint.
