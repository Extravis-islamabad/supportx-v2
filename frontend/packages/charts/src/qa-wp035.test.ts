import { describe, expect, it } from 'vitest';

import {
  ACROSS_LABEL_MAX,
  ACROSS_VISIBLE,
  kitOption,
  middleEllipsis,
  type KitChartType,
} from './kit';
import { mirrorForRtl } from './rtl';

// WP-035 QA findings on charts (~/Desktop/qa-wp035/QA-REPORT.md), one test per ID.

const AXIS_TYPES: KitChartType[] = ['bar', 'stacked_bar', 'line', 'area'];
const one = (type: KitChartType) =>
  kitOption({ type, categories: ['a', 'b'], series: [{ name: 'Incidents', values: [1, 2] }] });
const two = (type: KitChartType) =>
  kitOption({
    type,
    categories: ['a', 'b'],
    series: [
      { name: 'Open', values: [1, 2] },
      { name: 'Closed', values: [3, 4] },
    ],
  });

describe('QA WP-035', () => {
  it.each(AXIS_TYPES)('BUG-03: one measure has no legend in any direction (%s)', (type) => {
    for (const rtl of [false, true]) {
      expect(mirrorForRtl(one(type), rtl).legend).toBeUndefined();
    }
  });

  it.each(AXIS_TYPES)('BUG-03: a legend never overlaps the axis labels (%s)', (type) => {
    for (const rtl of [false, true]) {
      const option = mirrorForRtl(two(type), rtl) as {
        legend: { bottom: number };
        grid: { bottom: number; containLabel: boolean };
      };
      expect(option.legend.bottom).toBe(0);
      // The plot (with its axis labels, containLabel) ends above the legend's row.
      expect(option.grid.containLabel).toBe(true);
      expect(option.grid.bottom).toBeGreaterThanOrEqual(40);
    }
  });

  it('BUG-03: a doughnut keeps its slices clear of its legend', () => {
    const option = kitOption({
      type: 'doughnut',
      categories: ['a', 'b'],
      series: [{ name: 'Incidents', values: [1, 2] }],
    }) as { series: { center: [string, string]; radius: [string, string] }[] };
    const [, y] = option.series[0]?.center ?? ['50%', '50%'];
    const [, outer] = option.series[0]?.radius ?? ['0%', '100%'];
    expect(parseFloat(y) + parseFloat(outer) / 2).toBeLessThanOrEqual(80);
  });

  it('BUG-06: long names are shortened in the middle and stay apart; the full name is kept', () => {
    const alpha = 'QA35 789430 Customer Support Alpha';
    const beta = 'QA35 789430 Customer Support Beta';
    expect(middleEllipsis(alpha, 20)).not.toBe(middleEllipsis(beta, 20));
    expect(middleEllipsis(alpha, 20)).toContain('…');
    expect(middleEllipsis(alpha, 20).length).toBeLessThanOrEqual(20);
    expect(middleEllipsis('Short', 20)).toBe('Short');
    // A-03 (Haider 12-17): long names now run across, each whole and wrapped beside its bar,
    // so the two stay apart with nothing cut.
    const option = kitOption({
      type: 'bar',
      categories: [alpha, beta],
      series: [{ name: 'Incidents', values: [1, 2] }],
    }) as { yAxis: { type: string; data: string[]; axisLabel: { overflow: string } } };
    expect(option.yAxis.type).toBe('category');
    expect(option.yAxis.data).toEqual([alpha, beta]);
    expect(option.yAxis.axisLabel.overflow).toBe('break');
  });
});

describe('QA 11-09: a doughnut in Arabic gets no axis', () => {
  it('mirroring never adds an axis a chart does not have (the stray line through the ring)', () => {
    const doughnut = { series: [{ type: 'pie', data: [] }], legend: { bottom: 0 } };
    const mirrored = mirrorForRtl(doughnut, true) as Record<string, unknown>;
    expect(mirrored.xAxis).toBeUndefined();
    expect(mirrored.yAxis).toBeUndefined();
  });
});

describe('A-03: crowded bar names run across', () => {
  it('five names or a long one: horizontal bars, first on top; four short ones stay upright', () => {
    const across = kitOption({
      type: 'bar',
      categories: ['Business applications', 'Network and infrastructure', 'Unassigned'],
      series: [{ name: 'Open', values: [5, 3, 9] }],
    }) as { xAxis: { type: string }; yAxis: { type: string; inverse: boolean } };
    expect(across.yAxis.type).toBe('category');
    expect(across.yAxis.inverse).toBe(true);
    expect(across.xAxis.type).toBe('value');
    const upright = kitOption({
      type: 'bar',
      categories: ['P1', 'P2', 'P3', 'P4'],
      series: [{ name: 'Open', values: [1, 2, 3, 4] }],
    }) as { xAxis: { type: string } };
    expect(upright.xAxis.type).toBe('category');
  });

  it('in Arabic the names sit on the right and the bars grow from the right', () => {
    const option = mirrorForRtl(
      kitOption({
        type: 'bar',
        categories: ['تطبيقات الأعمال', 'الشبكة والبنية التحتية', 'غير مُسنَد', 'أ', 'ب'],
        series: [{ name: 'Open', values: [5, 3, 9, 1, 1] }],
      }),
      true,
    ) as { xAxis: { inverse: boolean }; yAxis: { position: string } };
    expect(option.yAxis.position).toBe('right');
    expect(option.xAxis.inverse).toBe(true);
  });
});

describe('A-03: many names scroll instead of overlapping (lane A)', () => {
  it('20 technicians: ten in view, the rest by scrolling; a very long name is shortened, whole in the data', () => {
    const names = Array.from({ length: 20 }, (_, i) => `Technician number ${String(i + 1)}`);
    names[0] = 'QA35 789430 Customer Support Alpha and a very long tail of words';
    const option = kitOption({
      type: 'bar',
      categories: names,
      series: [{ name: 'Open', values: names.map((_, i) => i) }],
    }) as {
      yAxis: { data: string[]; axisLabel: { formatter: (v: string) => string } };
      dataZoom: { yAxisIndex: number; startValue: number; endValue: number }[];
    };
    expect(option.dataZoom).toHaveLength(2);
    for (const zoom of option.dataZoom) {
      expect(zoom.yAxisIndex).toBe(0);
      expect(zoom.endValue - zoom.startValue + 1).toBe(ACROSS_VISIBLE);
    }
    expect(option.yAxis.data[0]).toBe(names[0]); // whole for the tooltip and the table
    const shown = option.yAxis.axisLabel.formatter(names[0]);
    expect(shown).toContain('…');
    expect(Array.from(shown).length).toBeLessThanOrEqual(ACROSS_LABEL_MAX);
  });

  it('ten or fewer names: no scrolling', () => {
    const option = kitOption({
      type: 'bar',
      categories: Array.from({ length: 10 }, (_, i) => `Group ${String(i)}`),
      series: [{ name: 'Open', values: Array.from({ length: 10 }, () => 1) }],
    }) as { dataZoom?: unknown };
    expect(option.dataZoom).toBeUndefined();
  });
});

describe("A-03: lane A's #1061 review", () => {
  const twenty = () =>
    kitOption({
      type: 'bar',
      categories: Array.from({ length: 20 }, (_, i) => `Technician ${String(i + 1)}`),
      series: [{ name: 'Open', values: Array.from({ length: 20 }, () => 1) }],
    });

  it('a swipe over the bars never scrolls them (the page scrolls on a phone); the wheel does', () => {
    const option = twenty() as { dataZoom: Record<string, unknown>[] };
    const inside = option.dataZoom.find((z) => z.type === 'inside');
    expect(inside?.moveOnMouseMove).toBe(false);
    expect(inside?.preventDefaultMouseMove).toBe(false);
    expect(inside?.moveOnMouseWheel).toBe(true);
  });

  it('in Arabic the slider and the grid room move to the left, with the names on the right', () => {
    const plain = twenty() as { grid: { left: number; right: number } };
    const option = mirrorForRtl(twenty(), true) as {
      grid: { left: number; right: number };
      dataZoom: Record<string, unknown>[];
      yAxis: { position: string };
    };
    expect(option.yAxis.position).toBe('right');
    expect(option.grid.left).toBe(plain.grid.right);
    expect(option.grid.right).toBe(plain.grid.left);
    const slider = option.dataZoom.find((z) => z.type === 'slider');
    expect(slider?.left).toBe(4);
    expect(slider?.right).toBeUndefined();
  });
});
