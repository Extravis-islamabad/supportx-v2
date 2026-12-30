import type { EChartsCoreOption } from 'echarts/core';

type Axis = Record<string, unknown>;

/**
 * Mirror category axes for right-to-left: first category on the right, value axis on the right.
 *
 * QA-BID-008: a category x axis is mirrored by reversing its categories and each series' points,
 * never by `inverse: true`. ECharts 6's grid layout (outer bounds, which fits the labels in)
 * squeezed an inverted x axis's plot to 0 px over a band of widths: "Created vs resolved" in
 * Arabic at a 569 px tile drew every point at one edge with no dates. Reversed data looks the
 * same and lays out like left to right. The data indices ECharts reports then count from the
 * other end: `reversedCategories` tells Chart how many there are, so clicks, keyboard focus and
 * the spoken point map back (n - 1 - i). Lines and bars only: a heatmap, or an axis whose shape
 * is not known here (several x axes, no category list), keeps `inverse` as before.
 */
export function mirrorForRtl(option: EChartsCoreOption, rtl: boolean): EChartsCoreOption {
  if (!rtl) return option;
  const flip = (axis: unknown, key: 'inverse' | 'position', value: unknown) =>
    Array.isArray(axis)
      ? axis.map((one: Axis) => ({ ...one, [key]: value }))
      : { ...(axis as Axis | undefined), [key]: value };
  const count = categoryCount(option);
  return {
    ...option,
    // Only axes that exist flip: an axis made here for a pie or doughnut was drawn as a stray
    // line through the ring in Arabic (QA 11-09).
    ...(option.xAxis === undefined
      ? {}
      : count === null
        ? { xAxis: edgeLabels(flip(option.xAxis, 'inverse', true)) }
        : {
            xAxis: {
              ...(option.xAxis as Axis),
              data: [...((option.xAxis as Axis).data as unknown[])].reverse(),
            },
            series: reverseSeries(option.series),
          }),
    // The value axis to the right; with a second one (VMQA-56, mixed units), the first goes
    // right and the second left, never both on one side over each other.
    ...(option.yAxis === undefined
      ? {}
      : {
          yAxis: Array.isArray(option.yAxis)
            ? option.yAxis.map((one: Axis, i: number) => ({
                ...one,
                position: i === 0 ? 'right' : 'left',
              }))
            : flip(option.yAxis, 'position', 'right'),
        }),
    // Only a legend that exists moves: adding one here drew a default legend over the axis for a
    // single measure in Arabic (QA WP-035 BUG-03).
    ...(option.legend === undefined
      ? {}
      : { legend: { ...(option.legend as Axis), right: 'auto', left: 0 } }),
  };
}

/**
 * How many categories mirroring reverses, when a chart's point indices count from the other end
 * in right-to-left (a line's or a bar's: one point per category); null when they don't (left to
 * right, a pie, a heatmap, whose cells keep their order, or an axis kept `inverse`).
 */
export function reversedCategories(option: EChartsCoreOption, rtl: boolean): number | null {
  return rtl ? categoryCount(option) : null;
}

/**
 * The category count of a single category x axis with its own list whose series all have one
 * point per category (lines and bars), else null. A heatmap keeps `inverse`, as before: its
 * tooltip reads a cell's column from the cell itself, which reversing would change.
 *
 * "One point per category" is checked, not assumed (lane B's #1158 review): a series with fewer
 * or more points than categories, or one drawn from a dataset (no data list of its own), would
 * sit against the wrong categories once both are reversed. Such a chart keeps `inverse`. So does
 * one whose points name their category by index (`[0, 3]`, `{ value: [0, 3] }`): the index counts
 * into the axis list, so after reversing, 0 would be the last category.
 */
function categoryCount(option: EChartsCoreOption): number | null {
  const axis = option.xAxis;
  if (axis === undefined || Array.isArray(axis)) return null;
  const { type, data } = axis as Axis;
  if (type !== 'category' || !Array.isArray(data)) return null;
  const series = option.series === undefined ? [] : ([option.series].flat() as Axis[]);
  if (series.some((s) => s.type !== 'line' && s.type !== 'bar')) return null;
  if (series.some((s) => !Array.isArray(s.data) || s.data.length !== data.length)) return null;
  if (series.some((s) => (s.data as unknown[]).some(indexedPoint))) return null;
  return data.length;
}

/** A point that names its category by index: `[0, 3]` or `{ value: [0, 3] }`. */
function indexedPoint(point: unknown): boolean {
  const value =
    point !== null && typeof point === 'object' && !Array.isArray(point)
      ? (point as Axis).value
      : point;
  return Array.isArray(value) && typeof value[0] === 'number';
}

/** Each line's or bar's points in the mirrored order (one per category). */
function reverseSeries(series: unknown): unknown {
  const one = (s: Axis): Axis =>
    Array.isArray(s.data) ? { ...s, data: [...(s.data as unknown[])].reverse() } : s;
  if (series === undefined) return series;
  return Array.isArray(series) ? series.map((s: Axis) => one(s)) : one(series as Axis);
}

const SIDES: Record<string, string> = { left: 'right', right: 'left' };

/**
 * An inverted axis puts its first label at the right edge: the alignments that keep the first and
 * last labels inside the card swap with it (QA 12-14 R5-UX-40: "13 ديسمبر 2026" was cut at the
 * edge in Arabic). Only for an axis kept `inverse`; a reversed one keeps its alignments.
 */
function edgeLabels(axis: unknown): unknown {
  const one = (a: Axis): Axis => {
    const label = a.axisLabel as Axis | undefined;
    if (label === undefined) return a;
    const min = label.alignMinLabel;
    const max = label.alignMaxLabel;
    if (min === undefined && max === undefined) return a;
    return {
      ...a,
      axisLabel: {
        ...label,
        alignMinLabel: typeof min === 'string' ? (SIDES[min] ?? min) : min,
        alignMaxLabel: typeof max === 'string' ? (SIDES[max] ?? max) : max,
      },
    };
  };
  return Array.isArray(axis) ? axis.map((a: Axis) => one(a)) : one(axis as Axis);
}
