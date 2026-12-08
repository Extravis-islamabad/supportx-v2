// Charts by keyboard and without colour (REQ-DSH-047): pure helpers, unit-tested.

/**
 * The point a key moves to, or null when the key is not a move. Left and right follow the
 * reading direction (in right to left, right goes back); up and down are always back and on, by
 * one point, or by a whole row in a grid of `stride` points a row (the heatmap).
 */
export function nextPoint(
  key: string,
  current: number,
  count: number,
  rtl: boolean,
  stride = 1,
): number | null {
  if (count === 0) return null;
  const last = count - 1;
  const from = current < 0 ? -1 : current;
  switch (key) {
    case 'Home':
      return 0;
    case 'End':
      return last;
    case 'ArrowDown':
      // In a grid, the first press lands on the first point, as in a list.
      return from < 0 ? 0 : from + stride > last ? from : from + stride;
    case 'ArrowUp':
      return from < 0 ? 0 : from - stride < 0 ? from : from - stride;
    case 'ArrowRight':
      return rtl ? Math.max(from - 1, 0) : Math.min(from + 1, last);
    case 'ArrowLeft':
      return rtl ? Math.min(from + 1, last) : Math.max(from - 1, 0);
    default:
      return null;
  }
}

/**
 * Whether the chart tells things apart by colour alone: more than one series, or slices of a
 * pie. Those get patterns (ECharts decals) as well, so a colour-blind reader can tell them apart;
 * one series of bars or a line differs by position, not colour.
 */
export function needsPatterns(option: unknown): boolean {
  if (option === null || typeof option !== 'object') return false;
  const series = (option as { series?: unknown }).series;
  const list = Array.isArray(series) ? series : series === undefined ? [] : [series];
  if (list.length > 1) return true;
  return list.some(
    (one) => one !== null && typeof one === 'object' && (one as { type?: unknown }).type === 'pie',
  );
}
