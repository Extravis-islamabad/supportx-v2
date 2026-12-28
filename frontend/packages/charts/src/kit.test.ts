import { describe, expect, it } from 'vitest';

import { kitOption, LARGE_SERIES } from './kit';

type Any = Record<string, unknown>;

function first(option: Any): Any {
  const [series] = option.series as Any[];
  if (series === undefined) throw new Error('no series');
  return series;
}

describe('chart kit (REQ-RPT-044)', () => {
  it('keeps a category colour on single-series bars and doughnut slices', () => {
    const input = {
      categories: ['P1', 'P2'],
      series: [{ name: 'Incidents', values: [3, 5] }],
      categoryColors: ['#c00', undefined],
    };
    const bar = kitOption({ ...input, type: 'bar' }) as Any;
    const barData = first(bar).data as Any[];
    expect(barData[0]).toEqual({ value: 3, itemStyle: { color: '#c00' } });
    const pie = kitOption({ ...input, type: 'doughnut' }) as Any;
    const slices = first(pie).data as Any[];
    expect(slices[0]).toMatchObject({ name: 'P1', value: 3, itemStyle: { color: '#c00' } });
  });

  it('counts tick in whole numbers; fractional values keep free ticks (QA 12-14 R4-21)', () => {
    const counts = kitOption({
      type: 'bar',
      categories: ['Planning', 'Build', 'Testing'],
      series: [{ name: 'Releases', values: [1, 2, null] }],
    }) as Any;
    expect((counts.yAxis as Any).minInterval).toBe(1);
    const rates = kitOption({
      type: 'line',
      categories: ['Oct', 'Nov'],
      series: [{ name: 'On time', values: [0.5, 0.75] }],
    }) as Any;
    expect((rates.yAxis as Any).minInterval).toBeUndefined();
  });

  it('keeps a series colour (priority as the second grouping, QA R3-1)', () => {
    const option = kitOption({
      type: 'stacked_bar',
      categories: ['Network team'],
      series: [
        { name: 'P1', values: [2], color: '#c00' },
        { name: 'Other', values: [1] },
      ],
    }) as Any;
    const [p1, other] = option.series as Any[];
    expect(p1?.color).toBe('#c00');
    expect(other?.color).toBeUndefined();
  });

  it('stacks, fills areas and samples large line series', () => {
    const stacked = kitOption({
      type: 'stacked_bar',
      categories: ['a'],
      series: [
        { name: 'x', values: [1] },
        { name: 'y', values: [2] },
      ],
    }) as Any;
    expect((stacked.series as Any[]).every((s) => s.stack === 'total')).toBe(true);
    const many = Array.from({ length: LARGE_SERIES + 1 }, (_, i) => String(i));
    const area = kitOption({
      type: 'area',
      categories: many,
      series: [{ name: 'x', values: many.map(() => 1) }],
    }) as Any;
    const series = first(area);
    expect(series.areaStyle).toEqual({});
    expect(series.sampling).toBe('lttb');
  });

  it('draws a gauge from the first value with the given maximum', () => {
    const gauge = kitOption({
      type: 'gauge',
      categories: [],
      series: [{ name: 'Compliance', values: [93] }],
      max: 100,
    }) as Any;
    const series = first(gauge);
    expect(series.max).toBe(100);
    expect(series.data).toEqual([{ value: 93, name: 'Compliance' }]);
  });

  it('VMQA-56: a count beside a percentage sits on its own axis, each in its own unit', () => {
    const percent = (v: number) => `${String(v)}%`;
    const count = (v: number) => `${String(v)} incidents`;
    const option = kitOption({
      type: 'bar',
      categories: ['Network and access', 'Service desk'],
      series: [
        { name: 'Compliance', values: [100, 80], format: percent },
        { name: 'Incidents', values: [10, 4], format: count, secondary: true },
      ],
      format: percent,
    }) as {
      yAxis: { axisLabel?: { formatter: (v: number) => string } }[];
      series: { yAxisIndex: number; tooltip?: { valueFormatter: (v: unknown) => string } }[];
    };
    expect(option.yAxis).toHaveLength(2);
    expect(option.yAxis[0]?.axisLabel?.formatter(50)).toBe('50%');
    expect(option.yAxis[1]?.axisLabel?.formatter(10)).toBe('10 incidents');
    expect(option.series.map((s) => s.yAxisIndex)).toEqual([0, 1]);
    expect(option.series[1]?.tooltip?.valueFormatter(10)).toBe('10 incidents');
  });

  it('VMQA-56: one unit keeps one axis; long bar labels wrap between words, never cut', () => {
    const option = kitOption({
      type: 'bar',
      categories: ['Islamabad headquarters'],
      series: [{ name: 'Open', values: [3] }],
    }) as {
      xAxis: unknown;
      yAxis: { type: string; axisLabel: { overflow: string } };
    };
    // A-03 (#1061): a name over 12 characters runs across, beside its bar: one value axis
    // (across the bottom), and the name wraps between words, never cut.
    expect(Array.isArray(option.xAxis)).toBe(false);
    expect(option.yAxis.type).toBe('category');
    expect(option.yAxis.axisLabel.overflow).toBe('break');
  });

  it("VMQA-56: a second axis's bars never stack onto the first axis's", () => {
    const option = kitOption({
      type: 'stacked_bar',
      categories: ['A'],
      series: [
        { name: 'Met', values: [80] },
        { name: 'Missed', values: [20] },
        { name: 'Incidents', values: [10], secondary: true },
      ],
    }) as { series: { stack?: string }[] };
    expect(option.series.map((s) => s.stack)).toEqual(['total', 'total', undefined]);
  });
});
