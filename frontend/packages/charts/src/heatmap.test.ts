import { describe, expect, it } from 'vitest';

import { nextPoint } from './a11y';
import { cellAt, cellIndex, heatmapOption, heatmapPoints, type HeatmapInput } from './heatmap';
import { mirrorForRtl } from './rtl';

// The busy-hours heatmap (REQ-RPT-028 AC3, REQ-DSH-044; lane A): pure option and keyboard text.
const INPUT: HeatmapInput = {
  rows: ['Mon', 'Tue'],
  columns: ['00', '01', '02'],
  values: [
    [0, 4, null],
    [2, 0, 9],
  ],
  ramp: ['#f0e8fb', '#7e40d1'],
  describe: (r, c, value) =>
    `${String(r)}/${String(c)}=${value === null ? 'blank' : String(value)}`,
};

interface Option {
  xAxis: { data: string[]; inverse?: boolean };
  yAxis: { data: string[]; inverse: boolean; position?: string };
  visualMap: { min: number; max: number; inRange: { color: string[] } };
  series: { type: string; data: { value: [number, number, number | '-'] }[] }[];
  tooltip: { formatter: (params: { data: { value: unknown[] } }) => string };
}

describe('heatmapOption', () => {
  it('draws every cell row-major, a blank cell as no value (never 0), the ramp from 0 to the busiest', () => {
    const option = heatmapOption(INPUT) as unknown as Option;
    const data = option.series[0]?.data.map((d) => d.value) ?? [];
    expect(option.series[0]?.type).toBe('heatmap');
    expect(data).toHaveLength(6);
    expect(data[cellIndex(0, 1, 3)]).toEqual([1, 0, 4]);
    expect(data[cellIndex(0, 2, 3)]).toEqual([2, 0, '-']); // D-199: blank stays blank
    expect(data[cellIndex(1, 2, 3)]).toEqual([2, 1, 9]);
    expect(option.visualMap.min).toBe(0);
    expect(option.visualMap.max).toBe(9);
    expect(option.visualMap.inRange.color).toEqual(['#f0e8fb', '#7e40d1']);
    // The tenant's first weekday on top, as the matrix table has it.
    expect(option.yAxis.inverse).toBe(true);
  });

  it('a range of zeros keeps a top, so nothing is shaded as the busiest', () => {
    const quiet = heatmapOption({
      ...INPUT,
      values: [
        [0, 0, 0],
        [0, 0, 0],
      ],
    }) as unknown as Option;
    expect(quiet.visualMap.max).toBe(1);
  });

  it('says each value in words in the tooltip and by keyboard, in the same row-major order', () => {
    const option = heatmapOption(INPUT) as unknown as Option;
    expect(option.tooltip.formatter({ data: { value: [1, 0, 4] } })).toBe('0/1=4');
    expect(option.tooltip.formatter({ data: { value: [2, 0, '-'] } })).toBe('0/2=blank');
    const points = heatmapPoints(INPUT);
    expect(points).toHaveLength(6);
    expect(points[cellIndex(1, 2, 3)]).toBe('1/2=9');
  });

  it('right to left: the hour axis runs from the right, the weekday axis stays top-down', () => {
    const mirrored = mirrorForRtl(heatmapOption(INPUT), true) as unknown as Option;
    expect(mirrored.xAxis.inverse).toBe(true);
    expect(mirrored.yAxis.inverse).toBe(true);
    expect(mirrored.yAxis.position).toBe('right');
  });

  it('cellAt undoes cellIndex', () => {
    for (let r = 0; r < 7; r += 1) {
      for (let c = 0; c < 24; c += 1) {
        expect(cellAt(cellIndex(r, c, 24), 24)).toEqual({ row: r, column: c });
      }
    }
  });
});

describe('a grid by keyboard (stride)', () => {
  it('up and down move a whole row, left and right one cell, never off the grid', () => {
    expect(nextPoint('ArrowDown', -1, 168, false, 24)).toBe(0);
    expect(nextPoint('ArrowDown', 5, 168, false, 24)).toBe(29);
    expect(nextPoint('ArrowUp', 29, 168, false, 24)).toBe(5);
    expect(nextPoint('ArrowUp', 5, 168, false, 24)).toBe(5); // the top row stays
    expect(nextPoint('ArrowDown', 150, 168, false, 24)).toBe(150); // the bottom row stays
    expect(nextPoint('ArrowRight', 5, 168, false, 24)).toBe(6);
    expect(nextPoint('ArrowRight', 5, 168, true, 24)).toBe(4);
  });

  it('without a stride, up and down still move one point (the bar charts are unchanged)', () => {
    expect(nextPoint('ArrowDown', 1, 3, false)).toBe(2);
    expect(nextPoint('ArrowDown', 2, 3, false)).toBe(2);
    expect(nextPoint('ArrowUp', 0, 3, false)).toBe(0);
    expect(nextPoint('ArrowUp', -1, 3, false)).toBe(0);
  });
});
