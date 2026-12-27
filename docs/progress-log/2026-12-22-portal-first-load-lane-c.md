### 2026-12-22 — The portal's first load back under its budget, with margin (lane C)

The portal's first load (REQ-PRT-023, budget 900,000 B gzip) had reached 899,692 on main, so PR
runs flipped over it by a few hundred bytes (#1018, #1028).

The cause: `@supportx/ui` declared no `sideEffects`. Its barrel (`src/index.ts`) re-exports every
component, and without the flag the bundler must keep each re-exported module, with its Ant
Design imports, in case importing it does something. So every app's first load carried the
console's record pages, builders and the rest.

- **Fix:** `"sideEffects": false` in `packages/ui/package.json`. No module there works by being
  imported (checked: no bare import of our own files or CSS, no top-level code), so only what an
  app imports by name stays.
- **Measured (production builds, `tooling.bundle_budget`'s sum):**
  - portal 899,692 → **787,887** (−111,805);
  - console 1,053,593 → **935,159** (−118,434; it has no budget yet, WP-066 adds one).
  The budget stays at 900,000: ~112 KB of margin.
- **Guard:** `packages/ui/src/sideEffects.test.ts` fails if a module ever relies on being imported
  (a bare relative or CSS import, or top-level code), since the flag would then drop it. It was
  checked to fail on a probe file.
- The bigger split (each module's labels loaded with its routes) is still WP-066.
