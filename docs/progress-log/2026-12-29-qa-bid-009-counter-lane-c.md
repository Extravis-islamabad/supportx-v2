### 2026-12-29 — A text box's counter never covers the hint under it (QA-BID-009, lane C)

The 29 Dec visual matrix (#1061's run) found one clipped item: on the new-incident form at 390 px,
the "0 / 2000" counter under Impact details sat on the field's hint. The coordinator's reproduction
of the matrix showed it's on main, not #1061's, and filed it as QA-BID-009 (Low), its own PR.

## What changed
- **Cause**: Ant Design places a text box's counter outside the box, 22 px below it, the same
  spot where the form item's hint (`extra`) or error (`help`) begins. Every counted TextArea with a
  hint overlaps; `lengthLimit()` is used across the console.
- **Fix, once for all forms**: one rule in the shared page CSS (AppearanceProvider): when a form
  item has a hint or an error, a counted text box keeps 22 px below it for its counter. A field
  with no hint keeps the item's own margin, as before.
- **Guard**: an e2e check at 390 px (qa-fixes.spec.ts) that the counter ends above the hint.

## Tests
- Vitest: the ui package.
- e2e: the new check runs in CI's shards (no e2e against the shared stack).
