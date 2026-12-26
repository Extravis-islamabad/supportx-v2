import type { EChartsCoreOption } from 'echarts/core';

type Axis = Record<string, unknown>;

/** Mirror category axes for right-to-left: first category on the right, value axis on the right. */
export function mirrorForRtl(option: EChartsCoreOption, rtl: boolean): EChartsCoreOption {
  if (!rtl) return option;
  const flip = (axis: unknown, key: 'inverse' | 'position', value: unknown) =>
    Array.isArray(axis)
      ? axis.map((one: Axis) => ({ ...one, [key]: value }))
      : { ...(axis as Axis | undefined), [key]: value };
  return {
    ...option,
    // Only axes that exist flip: an axis made here for a pie or doughnut was drawn as a stray
    // line through the ring in Arabic (QA 11-09).
    ...(option.xAxis === undefined
      ? {}
      : { xAxis: edgeLabels(flip(option.xAxis, 'inverse', true)) }),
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

const SIDES: Record<string, string> = { left: 'right', right: 'left' };

/**
 * An inverted axis puts its first label at the right edge: the alignments that keep the first and
 * last labels inside the card swap with it (QA 12-14 R5-UX-40: "13 ديسمبر 2026" was cut at the
 * edge in Arabic).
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
