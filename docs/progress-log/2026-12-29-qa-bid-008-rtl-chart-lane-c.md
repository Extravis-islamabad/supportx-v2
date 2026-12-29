### 2026-12-29 — Arabic line charts no longer collapse at some widths (QA-BID-008, lane C)

The 29 Dec visual matrix (#1061's run) showed the dashboard's "Created vs resolved" in Arabic at
1440 px as one vertical line at the right edge, with no dates. The coordinator reproduced it on
main (Arabic, tile 569 px: broken; at 647 px: correct) and filed QA-BID-008 (Medium), its own PR.

## Cause
- RTL charts were mirrored with `xAxis.inverse: true` (packages/charts/src/rtl.ts).
- ECharts 6's grid layout (outer bounds, which fits the labels in; our tree-shaken setup uses it)
  squeezes an **inverted category x axis**'s plot to 0 px over a band of widths. Every point lands
  at one x, and `hideOverlap` hides every date.
- **Isolated** in headless Chromium with the live option the coordinator captured from the
  page, the app's tree-shaken ECharts 6.1.0 and Inter + Noto Sans Arabic:
  - the renderer reproduced the live state exactly (grid x 535, w 0 at 569 px);
  - with `inverse` off: no collapse at any width;
  - moving the value axis, the edge alignments or `hideOverlap`: still collapses;
  - #1061's sideways bars (`yAxis.inverse`) never collapse in either direction.
- **Rejected:** registering `LegacyGridContainLabel`. It stopped the collapse, but its label fit
  cut edge labels (the last date in LTR, "Not set" on rotated bars).

## What changed
- `mirrorForRtl` mirrors a line or bar chart's single category x axis by **reversing** its
  categories and each series' points. It sets no `inverse`, and the edge alignments stay as they
  are. A heatmap (its tooltip reads a cell's column from the cell) and an axis of unknown shape
  (several x axes, no category list) keep `inverse` as before.
- `reversedCategories` says how many were reversed. Chart maps ECharts' data index back
  (n − 1 − i) for clicks (drill-downs), keyboard focus (highlight, tooltip) and the spoken point,
  so callers keep their own order.
- **Left to right is untouched.**

## Checked
- **Before/after** (main vs this branch) on the captured live charts:
  - the Arabic "Created vs resolved" goes from 0 px to a 527 px plot with all 30 days;
  - the 7 English showcase Home charts and the bank's chart are byte-identical.
- **Arabic sweep, 400–1000 px:** no collapse.
- **Unchanged by design:** tables and exports build from the report's own rows; live updates
  rebuild the option, and the mirror is applied again; the only dataZoom is on a y axis
  (#1061), which isn't reversed.

## Tests
Vitest:
- rtl (reversal, heatmap kept on inverse, fallback, count);
- Chart (an RTL click drills into the right category, keyboard focus highlights the drawn point,
  LTR unchanged).
