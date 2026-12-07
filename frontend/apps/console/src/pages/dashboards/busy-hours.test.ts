import { theme } from 'antd';
import { describe, expect, it } from 'vitest';

import type { ReportResult } from '@supportx/api-client';
import { buildTheme, THEME_MODES } from '@supportx/ui';

import { busyHoursGrid, heatmapRamp, isBusyHours } from './heatmapData';

// The busy-hours heatmap's data (REQ-RPT-028 AC3, REQ-DSH-044; lane A): the shape that draws as
// one, the full grid from sparse rows, and a ramp readable in every theme mode.
const CREATED = { field: 'created_at', kind: 'datetime', label_prefix: null };
const RESULT = {
  entity: 'incident',
  list_path: 'incidents',
  as_of: '2026-12-07T10:00:00Z',
  time_zone: 'UTC',
  groups: [
    { ...CREATED, bucket: 'day_of_week' },
    { ...CREATED, bucket: 'hour_of_day' },
  ],
  measures: [{ code: 'count', unit: 'count', better: 'neutral' }],
  rows: [
    { keys: [3, 9], values: [4], drill: null },
    { keys: [1, 0], values: [null], drill: null },
  ],
  totals: [4],
  truncated: false,
  drill_all: null,
  matrix_rows: [6, 7, 1, 2, 3, 4, 5], // a tenant whose week starts on Saturday
  matrix_columns: Array.from({ length: 24 }, (_, hour) => hour),
  matrix_empty: [0],
} as unknown as ReportResult;

/** WCAG 2.1 contrast ratio of two opaque #rrggbb colours. */
function contrast(a: string, b: string): number {
  const luminance = (hex: string) => {
    const value = Number.parseInt(hex.slice(1, 7), 16);
    const [r, g, b] = [value >> 16, (value >> 8) & 0xff, value & 0xff].map((channel) => {
      const c = channel / 255;
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    }) as [number, number, number];
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (high + 0.05) / (low + 0.05);
}

describe('which results draw as the heatmap', () => {
  it('one time by weekday then hour, whoever built it; any other shape keeps its own view', () => {
    expect(isBusyHours(RESULT)).toBe(true);
    const swapped = { ...RESULT, groups: [...RESULT.groups].reverse() };
    expect(isBusyHours(swapped)).toBe(false); // hours as rows is a plain matrix
    const twoTimes = {
      ...RESULT,
      groups: [RESULT.groups[0], { ...RESULT.groups[1], field: 'resolved_at' }],
    } as ReportResult;
    expect(isBusyHours(twoTimes)).toBe(false);
    expect(isBusyHours({ ...RESULT, groups: [RESULT.groups[0]] } as ReportResult)).toBe(false);
  });
});

describe('the grid from sparse rows', () => {
  it('every weekday by every hour, in the tenant week order; a missing cell is matrix_empty', () => {
    const grid = busyHoursGrid(RESULT);
    expect(grid.rows).toEqual([6, 7, 1, 2, 3, 4, 5]);
    expect(grid.values).toHaveLength(7);
    expect(grid.values.every((line) => line.length === 24)).toBe(true);
    expect(grid.values[4]?.[9]).toBe(4); // Wednesday (ISO 3) is the 5th row from Saturday
    expect(grid.cells[4]?.[9]?.keys).toEqual([3, 9]);
    expect(grid.values[0]?.[9]).toBe(0); // not sent: 0 for a count
    expect(grid.cells[0]?.[9]).toBeUndefined(); // and nothing to open
  });

  it('a value sent as null stays blank, never 0 (D-199)', () => {
    const grid = busyHoursGrid(RESULT);
    expect(grid.values[2]?.[0]).toBeNull(); // Monday at midnight
  });

  it('an anonymous result, where an unsent cell may be withheld, leaves it blank', () => {
    const grid = busyHoursGrid({ ...RESULT, matrix_empty: [null] });
    expect(grid.values[0]?.[9]).toBeNull();
  });
});

describe('the ramp in every theme mode', () => {
  it.each(THEME_MODES)(
    '%s: the busiest shade stands out from the card (3:1, WCAG 1.4.11)',
    (mode) => {
      const token = theme.getDesignToken(buildTheme(mode));
      const [, busiest] = heatmapRamp(token);
      expect(contrast(busiest, token.colorBgContainer)).toBeGreaterThanOrEqual(3);
    },
  );

  it.each(THEME_MODES)('%s: the quietest and busiest shades are told apart (3:1)', (mode) => {
    const token = theme.getDesignToken(buildTheme(mode));
    const [quietest, busiest] = heatmapRamp(token);
    expect(contrast(quietest, busiest)).toBeGreaterThanOrEqual(3);
  });
});
