### 2026-12-29 — Arabic line charts no longer collapse at some widths (QA-BID-008, lane C)

The 29 Dec visual matrix (#1061's run) showed the dashboard's "Created vs resolved" in Arabic at
1440 px as one vertical line at the right edge, with no dates. The coordinator reproduced it on
main (Mac stack, Arabic, tile 569 px wide; at 647 px it drew correctly) and filed it as QA-BID-008
(Medium), its own PR.

## Cause
- Every chart grid sets `containLabel: true` (packages/charts/src/kit.ts). **ECharts 6 honours it
  only when `LegacyGridContainLabel` is registered** (`echarts/features`). Our tree-shaken setup
  (Chart.tsx) didn't register it, so each grid fell back to ECharts 6's new outer-bounds layout
  (the dev build logs "Specified `grid.containLabel` but no `use(LegacyGridContainLabel)`").
- On a mirrored chart (RTL: inverted category axis, value axis on the right, edge-label alignment
  swapped) that layout squeezed the plot to 0 px over a band of widths: every point at one x, and
  every date hidden by `hideOverlap`.
- **Measured** in headless Chromium with the live option the coordinator captured, the app's
  tree-shaken ECharts 6.1.0 modules, and Inter + Noto Sans Arabic: without the feature, collapse
  at every width from 471 to 546 px, Arabic only (LTR none). With it, none from 400 to 1000 px.
  The band sits a little lower than the live 569 px because of font metrics.
- My first replays used the full `echarts.min.js`, which registers the feature itself, and so
  never collapsed.

## What changed
- Chart.tsx registers `LegacyGridContainLabel`, the layout every chart was designed and tested
  with. It's one feature, the only extra in the tree-shaken chunk.

## Tests
- Vitest: Chart registers the feature.
- The visual matrix's dashboard (ar 1440) shows it in CI.
