import type { ReportResult, ReportRow } from '@supportx/api-client';

// The busy-hours heatmap's data (REQ-RPT-028 AC3, REQ-DSH-044): pure, so it is unit-tested.

/**
 * Whether a result is the busy-hours shape (REQ-RPT-028 AC3): one time grouped twice, by weekday
 * then by hour of the day. Chosen by the shape, never by the widget, so a report someone builds
 * the same way draws as a heatmap too.
 */
export function isBusyHours(result: ReportResult): boolean {
  const [first, second] = result.groups;
  return (
    result.groups.length === 2 &&
    first?.bucket === 'day_of_week' &&
    second?.bucket === 'hour_of_day' &&
    first.field === second.field
  );
}

const id = (key: unknown) => JSON.stringify(key ?? null);

/** The grid behind the heatmap: every weekday by every hour, with the row behind each cell. */
export interface BusyHoursGrid {
  rows: unknown[];
  columns: unknown[];
  values: (number | null)[][];
  /** The result row behind a cell; undefined where the server returned none (an empty cell). */
  cells: (ReportRow | undefined)[][];
}

/**
 * The result as a full grid. The server sends only the cells it found (sparse rows) and both
 * axes whole: weekdays from the tenant's first day, hours 0 to 23. A cell it did not send is
 * `matrix_empty` (0 for a count); a value it sent as null stays blank, never 0 (D-199).
 */
export function busyHoursGrid(result: ReportResult): BusyHoursGrid {
  const rows = result.matrix_rows ?? [];
  const columns = result.matrix_columns ?? [];
  const empty = result.matrix_empty?.[0] ?? null;
  const found = new Map(result.rows.map((row) => [id(row.keys), row]));
  const cells = rows.map((r) => columns.map((c) => found.get(id([r, c]))));
  const values = cells.map((line) =>
    line.map((row) => (row === undefined ? empty : (row.values[0] ?? null))),
  );
  return { rows, columns, values, cells };
}

/**
 * The ramp's two ends from the theme: the brand's background shade for a quiet hour, and its
 * text shade for the busiest. The text shade is the one the theme keeps readable on a card in
 * every mode: in dark mode it is the light one, so busy reads bright on dark, not dim
 * (`colorPrimary` there fell to 2.3:1 on the card; measured in busy-hours.test.ts).
 */
export function heatmapRamp(token: {
  colorPrimaryBg: string;
  colorPrimaryText: string;
}): readonly [string, string] {
  return [token.colorPrimaryBg, token.colorPrimaryText];
}
