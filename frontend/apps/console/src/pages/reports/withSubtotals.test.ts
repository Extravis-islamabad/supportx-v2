import { describe, expect, it } from 'vitest';

import type { ReportRow } from '@supportx/api-client';

import { withSubtotals } from './withSubtotals';

// QA 2026-12-13 C-09: rows sorted by a measure interleave first-grouping values, and the
// subtotal followed every run of a value: the same subtotal twice, with the same table key.

const row = (first: string, second: string, count: number): ReportRow => ({
  keys: [first, second],
  values: [count],
  drill: null,
});
const subtotal = (first: string, count: number): ReportRow => ({
  keys: [first],
  values: [count],
  drill: null,
});

const tableKey = (r: { subtotal?: boolean; keys: unknown[] }) =>
  JSON.stringify([r.subtotal === true, r.keys]);

describe('withSubtotals (C-09)', () => {
  it('two first-grouping values sharing a second id, interleaved: one subtotal each, keys unique', () => {
    // Network: 5 on site S1, Desktop: 4 on S1, Network: 2 on S2 (sorted by count).
    const rows = [row('network', 's1', 5), row('desktop', 's1', 4), row('network', 's2', 2)];
    const shown = withSubtotals(rows, [subtotal('network', 7), subtotal('desktop', 4)]);

    expect(shown.filter((r) => r.subtotal === true).map((r) => r.keys[0])).toEqual([
      'network',
      'desktop',
    ]);
    const keys = shown.map(tableKey);
    expect(new Set(keys).size).toBe(keys.length);
    // Each value's rows stay together, in first-appearance order, its subtotal right after.
    expect(shown.map((r) => `${r.subtotal === true ? 'sub:' : ''}${r.keys.join('/')}`)).toEqual([
      'network/s1',
      'network/s2',
      'sub:network',
      'desktop/s1',
      'sub:desktop',
    ]);
  });

  it('contiguous groups keep a subtotal right after each group', () => {
    const rows = [row('a', 'x', 3), row('a', 'y', 1), row('b', 'x', 2)];
    const shown = withSubtotals(rows, [subtotal('a', 4), subtotal('b', 2)]);
    expect(shown.map((r) => (r.subtotal === true ? `sub:${String(r.keys[0])}` : 'row'))).toEqual([
      'row',
      'row',
      'sub:a',
      'row',
      'sub:b',
    ]);
  });

  it('no subtotals: the rows unchanged', () => {
    const rows = [row('a', 'x', 1)];
    expect(withSubtotals(rows, [])).toEqual(rows);
  });
});
