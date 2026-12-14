import { PRIORITY_COLOURS } from '../incidents/priorityColours';

/** The part of a catalogue scale value the charts need: its code, rank and the tenant's colour. */
export interface ScaleValue {
  scale: string;
  code: string;
  rank: number;
  colour: string | null;
}

const BUILT_IN = Object.keys(PRIORITY_COLOURS);

/** A priority's place: the tenant's rank, else the built-in P1..P4 order, else last. */
function rankOf(code: unknown, scales: readonly ScaleValue[]): number {
  if (typeof code !== 'string') return Number.POSITIVE_INFINITY;
  const value = scales.find((v) => v.scale === 'priority' && v.code === code);
  if (value !== undefined) return value.rank;
  const index = BUILT_IN.indexOf(code);
  return index === -1 ? Number.POSITIVE_INFINITY : index;
}

/**
 * Items in priority order (P1 first), stable, so a chart's legend and slices read by priority, not
 * by count (QA 12-13 C-06, lane C's R3-1).
 */
export function byPriority<T>(
  items: readonly T[],
  code: (item: T) => unknown,
  scales: readonly ScaleValue[],
): T[] {
  return items
    .map((item, index) => ({ item, index, rank: rankOf(code(item), scales) }))
    .sort((a, b) => a.rank - b.rank || a.index - b.index)
    .map((entry) => entry.item);
}

/**
 * A priority's colour: the tenant's own, else the one every list and tag uses while it loads, so
 * P1 is the same red everywhere (REQ-RPT-044 AC2).
 */
export function priorityColour(code: unknown, scales: readonly ScaleValue[]): string | undefined {
  if (typeof code !== 'string') return undefined;
  return (
    scales.find((v) => v.scale === 'priority' && v.code === code)?.colour ??
    PRIORITY_COLOURS[code as keyof typeof PRIORITY_COLOURS]
  );
}
