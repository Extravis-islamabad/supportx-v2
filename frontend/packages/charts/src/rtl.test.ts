import { describe, expect, it } from 'vitest';

import { mirrorForRtl, reversedCategories } from './rtl';

describe('mirrorForRtl', () => {
  it('R5-UX-40: an inverted date axis keeps its first and last labels inside the card', () => {
    const option = {
      xAxis: {
        type: 'category',
        axisLabel: { alignMinLabel: 'left', alignMaxLabel: 'right', hideOverlap: true },
      },
      yAxis: { type: 'value' },
    };
    const mirrored = mirrorForRtl(option, true) as {
      xAxis: { inverse: boolean; axisLabel: Record<string, unknown> };
    };
    expect(mirrored.xAxis.inverse).toBe(true);
    // The first label now sits at the right edge: it aligns right, the last aligns left.
    expect(mirrored.xAxis.axisLabel.alignMinLabel).toBe('right');
    expect(mirrored.xAxis.axisLabel.alignMaxLabel).toBe('left');
    expect(mirrored.xAxis.axisLabel.hideOverlap).toBe(true);
  });

  it('leaves left to right and axes without edge alignments as they are', () => {
    const option = { xAxis: { axisLabel: { alignMinLabel: 'left' } } };
    expect(mirrorForRtl(option, false)).toBe(option);
    const bars = mirrorForRtl({ xAxis: { axisLabel: { interval: 0 } } }, true) as {
      xAxis: { axisLabel: Record<string, unknown> };
    };
    expect(bars.xAxis.axisLabel).toEqual({ interval: 0 });
  });

  it('VMQA-56: with two value axes, the first sits right and the second left', () => {
    const mirrored = mirrorForRtl({ yAxis: [{ type: 'value' }, { type: 'value' }] }, true) as {
      yAxis: { position: string }[];
    };
    expect(mirrored.yAxis.map((axis) => axis.position)).toEqual(['right', 'left']);
  });
});

describe('QA-BID-008: a category x axis mirrors by reversing, never by inverse', () => {
  const line = {
    xAxis: {
      type: 'category',
      data: ['1 Dec', '2 Dec', '3 Dec'],
      axisLabel: { alignMinLabel: 'left', alignMaxLabel: 'right', hideOverlap: true },
    },
    yAxis: { type: 'value' },
    series: [
      { type: 'line', data: [1, 2, 3] },
      { type: 'bar', data: [{ value: 4, itemStyle: { color: 'red' } }, 5, 6] },
    ],
  };

  it('reverses the categories and each series, keeps the edge alignments, sets no inverse', () => {
    const mirrored = mirrorForRtl(line, true) as {
      xAxis: { inverse?: boolean; data: string[]; axisLabel: Record<string, unknown> };
      series: { data: unknown[] }[];
    };
    // ECharts 6's layout squeezed an inverted x axis's plot to 0 px at some widths.
    expect(mirrored.xAxis.inverse).toBeUndefined();
    expect(mirrored.xAxis.data).toEqual(['3 Dec', '2 Dec', '1 Dec']);
    expect(mirrored.series[0]?.data).toEqual([3, 2, 1]);
    expect(mirrored.series[1]?.data).toEqual([6, 5, { value: 4, itemStyle: { color: 'red' } }]);
    // Reversed, the first category drawn (left) is the last one: alignments stay as they are.
    expect(mirrored.xAxis.axisLabel.alignMinLabel).toBe('left');
    expect(mirrored.xAxis.axisLabel.alignMaxLabel).toBe('right');
    // The caller's own option is never changed (the table and exports read it in order).
    expect(line.xAxis.data).toEqual(['1 Dec', '2 Dec', '3 Dec']);
    expect(line.series[0]?.data).toEqual([1, 2, 3]);
  });

  it('says how many categories it reversed, so Chart maps indices back; none in LTR', () => {
    expect(reversedCategories(line, true)).toBe(3);
    expect(reversedCategories(line, false)).toBeNull();
    expect(reversedCategories({ series: [{ type: 'pie', data: [1] }] }, true)).toBeNull();
  });

  it('leaves a heatmap on inverse, as before (its tooltip reads the column from the cell)', () => {
    const heat = {
      xAxis: { type: 'category', data: ['Mon', 'Tue'] },
      yAxis: { type: 'category', data: ['9', '10'] },
      series: [{ type: 'heatmap', data: [{ value: [0, 0, 5] }, { value: [1, 0, 7] }] }],
    };
    const mirrored = mirrorForRtl(heat, true) as {
      xAxis: { inverse: boolean; data: string[] };
      series: { data: unknown[] }[];
    };
    expect(mirrored.xAxis.inverse).toBe(true);
    expect(mirrored.xAxis.data).toEqual(['Mon', 'Tue']);
    expect(mirrored.series[0]?.data).toEqual([{ value: [0, 0, 5] }, { value: [1, 0, 7] }]);
    expect(reversedCategories(heat, true)).toBeNull();
  });

  it('keeps inverse when a series has not one point per category, or no data list of its own', () => {
    const short = {
      xAxis: { type: 'category', data: ['1 Dec', '2 Dec', '3 Dec'] },
      series: [
        { type: 'line', data: [1, 2, 3] },
        { type: 'line', data: [4, 5] },
      ],
    };
    const fromDataset = {
      xAxis: { type: 'category', data: ['1 Dec', '2 Dec'] },
      dataset: {
        source: [
          ['1 Dec', 1],
          ['2 Dec', 2],
        ],
      },
      series: [{ type: 'bar' }],
    };
    // Points that name their category by index: after reversing, 0 would be the last category.
    const byIndex = {
      xAxis: { type: 'category', data: ['1 Dec', '2 Dec'] },
      series: [
        {
          type: 'line',
          data: [
            [0, 1],
            [1, 2],
          ],
        },
      ],
    };
    const byIndexObjects = {
      xAxis: { type: 'category', data: ['1 Dec', '2 Dec'] },
      series: [{ type: 'bar', data: [{ value: [0, 1] }, { value: [1, 2] }] }],
    };
    for (const option of [short, fromDataset, byIndex, byIndexObjects]) {
      const mirrored = mirrorForRtl(option, true) as {
        xAxis: { inverse: boolean; data: string[] };
        series: unknown;
      };
      // Reversed, the short series' points would sit against the wrong dates.
      expect(mirrored.xAxis.inverse).toBe(true);
      expect(mirrored.xAxis.data).toEqual(option.xAxis.data);
      expect(mirrored.series).toEqual(option.series);
      expect(reversedCategories(option, true)).toBeNull();
    }
  });

  it('still reverses a series whose gaps are nulls (one point per category)', () => {
    const gaps = {
      xAxis: { type: 'category', data: ['1 Dec', '2 Dec', '3 Dec'] },
      series: [{ type: 'line', data: [1, null, 3] }],
    };
    const mirrored = mirrorForRtl(gaps, true) as { series: { data: unknown[] }[] };
    expect(mirrored.series[0]?.data).toEqual([3, null, 1]);
    expect(reversedCategories(gaps, true)).toBe(3);
  });

  it('still reverses points that name their category ([name, value]): each keeps its own', () => {
    const named = {
      xAxis: { type: 'category', data: ['1 Dec', '2 Dec'] },
      series: [
        {
          type: 'line',
          data: [
            ['1 Dec', 1],
            ['2 Dec', 2],
          ],
        },
      ],
    };
    const mirrored = mirrorForRtl(named, true) as { series: { data: unknown[] }[] };
    expect(mirrored.series[0]?.data).toEqual([
      ['2 Dec', 2],
      ['1 Dec', 1],
    ]);
    expect(reversedCategories(named, true)).toBe(2);
  });

  it('keeps inverse for an axis whose shape it does not know (several x axes)', () => {
    const two = mirrorForRtl({ xAxis: [{ type: 'category' }, { type: 'category' }] }, true) as {
      xAxis: { inverse: boolean }[];
    };
    expect(two.xAxis.map((axis) => axis.inverse)).toEqual([true, true]);
  });
});
