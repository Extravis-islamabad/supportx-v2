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
    // A-03: the grid's room and a scrolling chart's slider go to the other side with the names
    // (lane A's #1061 review): the slider on the left, away from the names on the right.
    ...(option.grid === undefined ? {} : { grid: swapSides(option.grid) }),
    ...(option.dataZoom === undefined ? {} : { dataZoom: mirrorZoom(option.dataZoom) }),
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

/** A box's left and right room swapped (a grid's, a slider's), for RTL. */
function swapSides(box: unknown): unknown {
  const one = (b: Axis): Axis => {
    if (b.left === undefined && b.right === undefined) return b;
    const { left, right, ...rest } = b;
    return {
      ...rest,
      ...(right === undefined ? {} : { left: right }),
      ...(left === undefined ? {} : { right: left }),
    };
  };
  return Array.isArray(box) ? box.map((b: Axis) => one(b)) : one(box as Axis);
}

/** Only a slider has a place on screen; the wheel zoom has none to move. */
function mirrorZoom(zoom: unknown): unknown {
  const one = (z: Axis): Axis => (z.type === 'slider' ? (swapSides(z) as Axis) : z);
  return Array.isArray(zoom) ? zoom.map((z: Axis) => one(z)) : one(zoom as Axis);
}
