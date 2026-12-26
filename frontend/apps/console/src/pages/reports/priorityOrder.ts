import { STATUS_FALLBACK_COLOUR } from '@supportx/ui';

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

/** The part of a catalogue status the charts need: its code and colour, in life-cycle order. */
export interface StatusValue {
  code: string;
  colour: string;
}

/**
 * Items in the statuses' own order (VMQA-55: never by count), stable; an unknown code goes last.
 * The PDF orders them the same way from the same catalogue.
 */
export function byStatus<T>(
  items: readonly T[],
  code: (item: T) => unknown,
  statuses: readonly StatusValue[],
): T[] {
  const rank = (value: unknown) => {
    const index = statuses.findIndex((s) => s.code === value);
    return index === -1 ? statuses.length : index;
  };
  return items
    .map((item, index) => ({ item, index, rank: rank(code(item)) }))
    .sort((a, b) => a.rank - b.rank || a.index - b.index)
    .map((entry) => entry.item);
}

/** A status's colour, as its tag shows it; the design system's grey for one with none. */
export function statusColour(code: unknown, statuses: readonly StatusValue[]): string {
  return statuses.find((s) => s.code === code)?.colour ?? STATUS_FALLBACK_COLOUR;
}
