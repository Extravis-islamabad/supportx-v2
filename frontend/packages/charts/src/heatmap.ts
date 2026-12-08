import type { EChartsCoreOption } from 'echarts/core';

// The busy-hours heatmap (REQ-RPT-028 AC3, REQ-DSH-044): rows (weekdays) by columns (hours of the
// day), one cell per pair, shaded by its value. Pure (no DOM), like the rest of the kit: callers
// pass translated names and the theme's two ramp colours.

export interface HeatmapInput {
  /** Row names from top to bottom (weekdays from the tenant's first day), already translated. */
  rows: string[];
  /** Column names in reading order (hours 0 to 23), already translated. */
  columns: string[];
  /**
   * `values[row][column]`. A null cell is blank (a withheld or unknown value, D-199): it is never
   * drawn as 0 and has no shade.
   */
  values: (number | null)[][];
  /** The ramp's two ends from the theme: the lowest value, then the highest. */
  ramp: readonly [string, string];
  /**
   * What one cell says in its tooltip and by keyboard, already translated, with its value in words
   * ("Monday, 09:00: 4 incidents"; a blank cell says so): colour is never the only carrier
   * (REQ-DSH-047). The caller words it, so the order and punctuation follow the language.
   */
  describe: (row: number, column: number, value: number | null) => string;
}

/** One cell's position in the series data: row-major, the same order as the keyboard's points. */
export function cellIndex(row: number, column: number, columns: number): number {
  return row * columns + column;
}

/** The row and column of a series data index (the inverse of `cellIndex`). */
export function cellAt(index: number, columns: number): { row: number; column: number } {
  return { row: Math.floor(index / columns), column: index % columns };
}

interface CellParams {
  data?: { value?: unknown };
}

/** The ECharts option for `input` (`<Chart>` adds the theme's text colours and mirrors for RTL). */
export function heatmapOption(input: HeatmapInput): EChartsCoreOption {
  const { rows, columns, values } = input;
  const numbers = values.flat().filter((v): v is number => typeof v === 'number');
  // The ramp starts at 0, so a quiet hour is pale whatever the busiest one is; a range of all
  // zeros still has a top, so nothing is drawn as the busiest colour.
  const max = Math.max(1, ...numbers);
  const data: { value: [number, number, number | '-'] }[] = [];
  rows.forEach((_, r) => {
    columns.forEach((__, c) => {
      const value = values[r]?.[c] ?? null;
      // '-' is ECharts' "no value": the cell keeps its place, is not shaded and reads blank.
      data.push({ value: [c, r, value ?? '-'] });
    });
  });
  return {
    tooltip: {
      trigger: 'item',
      // The value in words beside the colour (REQ-DSH-047): colour is never the only carrier.
      formatter: (params: CellParams) => {
        const [c, r, value] = (params.data?.value ?? []) as [number, number, unknown];
        return input.describe(r, c, typeof value === 'number' ? value : null);
      },
    },
    grid: { left: 8, right: 8, top: 8, bottom: 8, containLabel: true },
    xAxis: {
      type: 'category',
      data: columns,
      splitArea: { show: false },
      // 24 hours never all fit a widget: every label that fits, none overlapping.
      axisLabel: { hideOverlap: true },
    },
    yAxis: {
      type: 'category',
      data: rows,
      // The first row (the tenant's first weekday) at the top, as in the matrix table.
      inverse: true,
      splitArea: { show: false },
    },
    visualMap: {
      type: 'continuous',
      min: 0,
      max,
      show: false,
      dimension: 2,
      inRange: { color: [input.ramp[0], input.ramp[1]] },
    },
    series: [
      {
        type: 'heatmap',
        data,
        // A thin gap keeps neighbouring cells apart where two shades are close.
        itemStyle: { borderWidth: 1, borderColor: 'transparent' },
        emphasis: { itemStyle: { borderWidth: 2 } },
        progressive: 0,
      },
    ],
  };
}

/** What each cell says by keyboard, row-major (the series data's order). */
export function heatmapPoints(input: HeatmapInput): string[] {
  return input.rows.flatMap((_, r) =>
    input.columns.map((__, c) => input.describe(r, c, input.values[r]?.[c] ?? null)),
  );
}
