import { describe, expect, it } from 'vitest';

import { kitOption } from '@supportx/charts';

import { gaugeSeries } from './gauge';

describe('the gauge (QA P7-03)', () => {
  it("names the overall total by its measure, never by the first group's value", () => {
    // Grouped by state, then priority: the chart's series are the priorities ("P3 – Medium"
    // first), but a gauge shows one number, the report's total.
    const option = kitOption({
      type: 'gauge',
      categories: ['Open', 'In progress'],
      series: gaugeSeries([64], 'Count of records'),
    }) as { series: { data: { name: string; value: number | null }[] }[] };
    expect(option.series[0]?.data).toEqual([{ name: 'Count of records', value: 64 }]);
    expect(JSON.stringify(option)).not.toContain('P3');
  });

  it('a report with no total shows no value, not zero', () => {
    expect(gaugeSeries([], 'Count of records')).toEqual([
      { name: 'Count of records', values: [null] },
    ]);
  });
});
