import type { KitSeries } from '@supportx/charts';

/**
 * A gauge's one value: the first measure's total over the whole report, named by that measure.
 *
 * Never the first series' name: with a second grouping the series are that grouping's values,
 * so the overall total (64) was labelled "P3 – Medium" (QA P7-03).
 */
export function gaugeSeries(totals: (number | null)[], measureName: string): KitSeries[] {
  return [{ name: measureName, values: [totals[0] ?? null] }];
}
