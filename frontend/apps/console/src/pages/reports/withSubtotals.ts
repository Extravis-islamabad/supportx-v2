import type { ReportRow } from '@supportx/api-client';

/** A row of the table: a group, or a first grouping's subtotal (REQ-RPT-031 AC1). */
export type ShownRow = ReportRow & { subtotal?: boolean };

/**
 * The groups with each first-grouping value's subtotal right after its own rows, once.
 *
 * Rows sorted by a measure interleave first-grouping values (A, B, A). The subtotal used to follow
 * every run of a value, so A's showed twice with the same table key, and React could duplicate or
 * drop rows (QA 2026-12-13 C-09). Each value's rows now stay together in one block, in the order
 * the value first appears (a stable sort, so the measure order holds inside and between blocks),
 * and its subtotal follows the block (the coordinator and lane C, #918).
 */
export function withSubtotals(
  rows: readonly ReportRow[],
  subtotals: readonly ReportRow[],
): ShownRow[] {
  if (subtotals.length === 0) return [...rows];
  const firstKey = (row: ReportRow) => JSON.stringify(row.keys[0] ?? null);
  const bySame = new Map(subtotals.map((s) => [firstKey(s), s]));
  const blocks = new Map<string, ReportRow[]>();
  for (const row of rows) {
    const key = firstKey(row);
    const block = blocks.get(key);
    if (block === undefined) blocks.set(key, [row]);
    else block.push(row);
  }
  const out: ShownRow[] = [];
  for (const [key, block] of blocks) {
    out.push(...block);
    const sub = bySame.get(key);
    if (sub !== undefined) out.push({ ...sub, subtotal: true });
  }
  return out;
}
