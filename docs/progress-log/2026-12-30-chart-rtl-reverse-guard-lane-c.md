### 2026-12-30 — Right-to-left charts reverse only when every series has one point per category (lane C)

A follow-up to QA-BID-008 (#1158), from lane B's review of it. In right-to-left, a category
chart is mirrored by reversing its categories and each series' points. That is right only when each
series has exactly one point per category.

## What changed
- `packages/charts/src/rtl.ts`: before it reverses anything, the chart now checks that every series
  has its own data list whose length equals the category count. If any series doesn't, the chart
  keeps `inverse` as before:
  - a series with fewer or more points than categories;
  - a series drawn from a `dataset`.
  Reversed, such a series would sit against the wrong categories. Gaps given as nulls still count
  as one point per category and are reversed.
- Points that name their category by index (`[0, 3]`, `{ value: [0, 3] }`) also keep `inverse`: the
  index counts into the axis list, so after reversing, 0 would be the last category. Points that
  name their category (`["1 Dec", 3]`) are still reversed. Lane B asked for this after their review.
- **No chart on main is affected today.** Every chart goes through `kitOption`, and each caller
  gives one value per category, with null for a gap:
  - reports and dashboard widgets (`Results`);
  - the problem impact trend and the before-and-after chart.
  - Busy hours is a heatmap, which keeps `inverse`.
  The guard protects charts added later.

## Tests
- Vitest `rtl.test.ts`:
  - a short series, a dataset-only series and index-named points keep `inverse`, with their data
    unchanged and no index mapping;
  - points that name their category are reversed whole;
  - a series with null gaps is still reversed.
- The charts package's other tests.
