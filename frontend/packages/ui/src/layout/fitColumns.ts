/**
 * Columns that fit their pane (QA 12-14 R5-UX-18, the coordinator's fix): each column has a
 * minimum (wide enough for its common values) and a share of the room left over; the table
 * scrolls only when the minimums themselves cannot fit. A column cut at the pane's edge was the
 * one people read the list for ("Submitte…" with half the page empty).
 */
export interface FitColumn {
  key: string;
  /** The least it gets: its common values whole (a status, a priority, a person's name). */
  min: number;
  /** Its share of the room left over (0: never wider than its minimum). */
  grow?: number;
  /** A width someone chose by dragging: kept as it is, never stretched or shrunk. */
  fixed?: number;
}

export interface Fitted {
  widths: Record<string, number>;
  /** The table's own width (columns plus `extra`), for `scroll.x`. */
  total: number;
  /** The minimums do not fit: the table scrolls sideways inside its pane. */
  scrolls: boolean;
}

/**
 * Widths for `columns` in a pane `pane` px wide, `extra` px of which other columns take (the
 * selection boxes). An unmeasured pane (null) gives every column its minimum.
 */
export function fitColumns(columns: readonly FitColumn[], pane: number | null, extra = 0): Fitted {
  const base = (c: FitColumn) => c.fixed ?? c.min;
  const needed = extra + columns.reduce((sum, c) => sum + base(c), 0);
  const room = pane === null ? 0 : pane - needed;
  const shares = columns.reduce((sum, c) => sum + (c.fixed === undefined ? (c.grow ?? 0) : 0), 0);
  const widths: Record<string, number> = {};
  for (const c of columns) {
    const share = c.fixed === undefined ? (c.grow ?? 0) : 0;
    widths[c.key] =
      room > 0 && shares > 0 ? base(c) + Math.floor((room * share) / shares) : base(c);
  }
  const total = extra + Object.values(widths).reduce((sum, w) => sum + w, 0);
  return { widths, total, scrolls: pane !== null && needed > pane };
}
