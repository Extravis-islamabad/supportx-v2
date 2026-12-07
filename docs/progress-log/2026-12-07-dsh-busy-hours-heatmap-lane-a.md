### 2026-12-07 — Busy-hours heatmap widget (REQ-RPT-028 AC3, REQ-DSH-044; lane A)

**Built (no dependency, no migration; branch `feat/dsh-busy-hours-heatmap`, the coordinator's S4
condition 5, after lane C's S4a #789 and S4b #790).**

- **Catalogue:** a new TIME widget, "Busy hours" (`busy_hours`): incidents of the last 30 days by
  weekday and then by hour of the day, both on `created_at`, as a matrix. Labels in en, ar, ur.
- **Drawn as a heatmap by shape, not by widget:** any matrix result grouped by one time with
  `day_of_week` and then `hour_of_day` draws as a heatmap on a dashboard
  (`dashboards/heatmapData.ts` `isBusyHours`). A report someone builds the same way draws the same
  way. The report page keeps lane C's matrix table for it. Every other matrix keeps the table.
- **Data:** the server's sparse rows fill a full grid from its axes (weekdays from the tenant's
  first day, hours 0 to 23). An unsent cell is `matrix_empty` (0 for a count); a value sent as
  null stays blank, never 0 (D-199).
- **Charts kit (lane C reviews it; rule 8):** `heatmapOption` / `heatmapPoints` in
  `packages/charts/src/heatmap.ts`. HeatmapChart and the continuous visual map are registered
  through `echarts/core` `use()`, so the bundle stays tree-shaken. `<Chart stride>` makes up and
  down move a whole row in a grid; without it, the arrows behave as before.
- **Colour is never the only carrier (REQ-DSH-047):** each cell says its weekday, hour and count
  in words in its tooltip and when reached by keyboard ("Wednesday, 9:00 AM: 4"). The header says
  the time zone ("Times in Asia/Karachi").
- **Ramp:** from the brand's background shade to its text shade. The first try (`colorPrimary`)
  measured 2.3:1 on a dark card, so the busiest end now uses `colorPrimaryText`, which reaches 3:1
  in light, dark and high contrast. `busy-hours.test.ts` measures both ends in every mode.
- **Drill:** a cell with records opens its own records through S4b's cell drill
  (`POST /reports/records` with `cell`). An empty cell opens nothing. This also fixed a matrix
  widget of an hour or a weekday: its cells used to drill by the row's (empty) list filter, and
  they now use the cell drill as the report page does.
- **Live:** the widget refreshes through the dashboard's existing list channel; there's no new
  path.

**Tests:** vitest for the charts kit (option, blank cells, row-major points, RTL mirroring of the
hour axis, grid keyboard), the grid and shape (`busy-hours.test.ts`), and the widget in the app
(`saved-widget.test.tsx`: the zone header, no table and no type switch, the keyboard walk
announcing each cell, Enter drilling the cell `[3, 9]`, an empty cell opening nothing). Pytest for
the catalogue entry (`analytics/tests/test_busy_hours_widget.py`). DSH-044 AC1 (23:30 UTC counts
on the next day in Karachi) is lane C's S4b test of the buckets.

**QA:** `~/Extravis/plans/lanea/qa-busy-hours.md`: 1440 and 390 px, Arabic RTL with the Arabic
labels' contrast measured directly (axe skips Arabic), dark and high-contrast modes.
