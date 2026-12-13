import type { ReportRow } from '@supportx/api-client';

/** A row of the table: a group, or a first grouping's subtotal (REQ-RPT-031 AC1). */
export type ShownRow = ReportRow & { subtotal?: boolean };

/**
 * The groups with each first-grouping value's subtotal after the last of its own rows, once.
 *
 * Rows sorted by a measure interleave first-grouping values (A, B, A). The subtotal used to follow
 * every run of a value, so A's showed twice, with the same table key, and React could duplicate or
 * drop rows (QA 2026-12-13 C-09, the home dashboard).
 */
export function withSubtotals(
  rows: readonly ReportRow[],
  subtotals: readonly ReportRow[],
): ShownRow[] {
  if (subtotals.length === 0) return [...rows];
  const firstKey = (row: ReportRow) => JSON.stringify(row.keys[0] ?? null);
  const bySame = new Map(subtotals.map((s) => [firstKey(s), s]));
  const last = new Map<string, number>();
  rows.forEach((row, index) => last.set(firstKey(row), index));
  const out: ShownRow[] = [];
  rows.forEach((row, index) => {
    out.push(row);
    const key = firstKey(row);
    const sub = bySame.get(key);
    if (sub !== undefined && last.get(key) === index) out.push({ ...sub, subtotal: true });
  });
  return out;
}
