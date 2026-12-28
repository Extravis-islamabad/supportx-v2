import type { EChartsCoreOption } from 'echarts/core';

// One chart kit for reports and dashboard widgets (REQ-RPT-044): the same data gives the same
// chart type, order and colours wherever it is shown. Pure (no DOM), so it is unit-tested and the
// server can mirror it for PDF exports later. Knows nothing about reports: callers pass labelled
// categories and series.

export type KitChartType = 'bar' | 'stacked_bar' | 'line' | 'area' | 'doughnut' | 'gauge';

export interface KitSeries {
  /** Already translated. */
  name: string;
  values: (number | null)[];
  /**
   * A fixed colour for this series (e.g. P1's red when priority is the second grouping), or
   * undefined to use the theme's order (REQ-RPT-044 AC2).
   */
  color?: string;
  /** This series' own value format (its unit); the input's `format` when absent. */
  format?: (value: number) => string;
  /**
   * On a second value axis (VMQA-56): a count beside a percentage never shares the 0–100% axis,
   * where 10 incidents would read as 10%.
   */
  secondary?: boolean;
}

export interface KitInput {
  type: KitChartType;
  /** Category labels along the axis (or slices), already translated. */
  categories: string[];
  series: KitSeries[];
  /**
   * A fixed colour per category (e.g. P1 is always the same red), or undefined to use the theme's
   * order. Used for single-series bars and doughnut slices.
   */
  categoryColors?: (string | undefined)[];
  /** Formats a value for tooltips and labels (units, percent, durations), already localised. */
  format?: (value: number) => string;
  /** Gauge only: the maximum (100 for percentages). */
  max?: number;
  /**
   * A narrow place (a dashboard widget of 4 columns or less): a doughnut leaves the names to its
   * legend, which wraps, instead of slice labels cut to "P…" (QA WP-036 C1).
   */
  compact?: boolean;
}

/** Longest category name shown on an axis or slice label; the tooltip and table show it whole. */
export const LABEL_MAX = 24;

/**
 * `text` shortened in the middle ("QA35 789…Support Beta"), so names that differ only at the end
 * stay apart (QA WP-035 BUG-06). Counts what readers see as one character (grapheme), so an
 * Arabic letter keeps its marks.
 */
const graphemes = new Intl.Segmenter(undefined, { granularity: 'grapheme' });

export function middleEllipsis(text: string, max = LABEL_MAX): string {
  const chars = Array.from(graphemes.segment(text), (part) => part.segment);
  if (chars.length <= max) return text;
  const head = Math.floor((max - 1) / 2);
  const tail = max - 1 - head;
  return `${chars.slice(0, head).join('')}…${chars.slice(chars.length - tail).join('')}`;
}

const shortLabel = (value: string | number) => middleEllipsis(String(value));

/** Above this many points a line or area chart samples (LTTB) so the page never freezes. */
export const LARGE_SERIES = 2_000;

// A-03 (Haider 12-17): when bars run across, read together. More than ACROSS_COUNT names, or any
// name longer than ACROSS_NAME characters, turn the bars sideways (unless LARGE_SERIES, which
// stays upright and samples). A name longer than ACROSS_LABEL_MAX is shortened in the middle
// (BUG-06: names that differ only at the end stay apart) and wraps; the tooltip and table keep
// it whole. Above ACROSS_VISIBLE names the bars scroll (dataZoom), so a tile of 20 technicians
// never overlaps its labels.
export const ACROSS_COUNT = 4;
export const ACROSS_NAME = 12;
export const ACROSS_LABEL_MAX = 40;
export const ACROSS_VISIBLE = 10;

function valueTooltip(format: KitInput['format']) {
  return format === undefined
    ? undefined
    : (value: unknown) => (typeof value === 'number' ? format(value) : '');
}

/** Whether every value is a whole number (or missing): the axis then ticks in whole steps. */
function integral(series: KitInput['series']): boolean {
  return series.every((s) => s.values.every((v) => v === null || Number.isInteger(v)));
}

/** The ECharts option for `input` (ECharts' own theme and RTL are applied by `<Chart>`). */
export function kitOption(input: KitInput): EChartsCoreOption {
  const format = valueTooltip(input.format);
  if (input.type === 'doughnut') {
    const first = input.series[0]?.values ?? [];
    return {
      tooltip: { trigger: 'item', valueFormatter: format },
      legend: { type: input.compact === true ? 'plain' : 'scroll', bottom: 0 },
      series: [
        {
          type: 'pie',
          // Up and a little smaller, so the slices never reach the legend row (QA BUG-03).
          center: ['50%', '44%'],
          radius: ['40%', '64%'],
          avoidLabelOverlap: true,
          // Labels keep apart: a margin between them, slices too thin for a label go without
          // one, and any label that would still overlap is hidden; the legend and tooltip name
          // every slice (QA6-RPT-02: "P1 - Critical" and "P2 - High" nearly touched).
          minShowLabelAngle: 6,
          label: {
            show: input.compact !== true,
            minMargin: 6,
            formatter: (params: { name: string }) => shortLabel(params.name),
          },
          labelLine: { length: 12, length2: 10 },
          labelLayout: { hideOverlap: true },
          data: input.categories.map((name, i) => ({
            name,
            value: first[i] ?? 0,
            itemStyle: input.categoryColors?.[i] ? { color: input.categoryColors[i] } : undefined,
          })),
        },
      ],
    };
  }
  if (input.type === 'gauge') {
    const value = input.series[0]?.values[0] ?? 0;
    return {
      tooltip: { show: false },
      series: [
        {
          type: 'gauge',
          min: 0,
          max: input.max ?? 100,
          progress: { show: true },
          detail: { valueAnimation: false, formatter: format ?? '{value}' },
          data: [{ value, name: input.series[0]?.name ?? '' }],
        },
      ],
    };
  }
  const line = input.type === 'line' || input.type === 'area';
  const large = input.categories.length > LARGE_SERIES;
  const single = input.series.length === 1;
  const primary = input.series.filter((s) => s.secondary !== true);
  const secondary = input.series.filter((s) => s.secondary === true);
  const valueAxis = (of: KitSeries[], axisFormat: KitInput['format']) => ({
    type: 'value',
    axisLabel: axisFormat ? { formatter: axisFormat } : undefined,
    // Counts tick in whole numbers: never "0.5 releases" (QA 12-14 R4-21). Any fraction in
    // the data (a rate, a mean) keeps ECharts' own ticks.
    minInterval: integral(of) ? 1 : undefined,
  });
  // A-03 (Haider 12-17): bars of names that would crowd ("Business appli…" slanted and cut) run
  // across instead, each name whole beside its bar, wrapped if long. Mirrored in RTL by
  // mirrorForRtl: the value axis runs from the right and the names sit on the right.
  const across =
    !line &&
    !large &&
    secondary.length === 0 &&
    (input.categories.length > ACROSS_COUNT ||
      input.categories.some((name) => name.length > ACROSS_NAME));
  const scrolls = input.categories.length > ACROSS_VISIBLE;
  if (across) {
    return {
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: format },
      legend: single ? undefined : { type: 'scroll', bottom: 0 },
      grid: {
        left: 8,
        right: scrolls ? 32 : 16,
        top: 8,
        bottom: single ? 8 : 40,
        containLabel: true,
      },
      yAxis: {
        type: 'category',
        data: input.categories,
        // The first category on top, as a list reads.
        inverse: true,
        axisLabel: {
          interval: 0,
          width: 140,
          overflow: 'break',
          formatter: (value: string | number) => middleEllipsis(String(value), ACROSS_LABEL_MAX),
        },
      },
      // Many names: the first ACROSS_VISIBLE show and the rest scroll (wheel or the slider).
      dataZoom: scrolls
        ? [
            {
              // The wheel scrolls the bars; a drag or a swipe never does, so on a phone a swipe
              // over the tile still scrolls the page (lane A's #1061 review).
              type: 'inside',
              yAxisIndex: 0,
              startValue: 0,
              endValue: ACROSS_VISIBLE - 1,
              zoomLock: true,
              moveOnMouseMove: false,
              preventDefaultMouseMove: false,
              zoomOnMouseWheel: false,
              moveOnMouseWheel: true,
            },
            {
              type: 'slider',
              yAxisIndex: 0,
              startValue: 0,
              endValue: ACROSS_VISIBLE - 1,
              zoomLock: true,
              width: 12,
              // On the side away from the names: the right here, the left in RTL (mirrorForRtl).
              right: 4,
              showDetail: false,
              brushSelect: false,
            },
          ]
        : undefined,
      xAxis: {
        type: 'value',
        axisLabel: format ? { formatter: format } : undefined,
        minInterval: integral(input.series) ? 1 : undefined,
      },
      series: input.series.map((s) => ({
        name: s.name,
        type: 'bar',
        color: s.color,
        stack: input.type === 'stacked_bar' ? 'total' : undefined,
        data:
          single && input.categoryColors
            ? s.values.map((value, i) => ({
                value,
                itemStyle: input.categoryColors?.[i]
                  ? { color: input.categoryColors[i] }
                  : undefined,
              }))
            : s.values,
      })),
    };
  }
  return {
    tooltip: { trigger: 'axis', valueFormatter: format },
    legend: single ? undefined : { type: 'scroll', bottom: 0 },
    grid: { left: 8, right: 8, top: 16, bottom: single ? 8 : 40, containLabel: true },
    xAxis: {
      type: 'category',
      data: input.categories,
      // Bars name every bar (QA10-P4-20, P1-12: every second label was dropped at narrow
      // widths): all shown, slanted and shortened when crowded. Dates on a line keep thinning,
      // and their first and last labels stay inside the card (P4-37).
      axisLabel: line
        ? {
            hideOverlap: true,
            formatter: shortLabel,
            alignMinLabel: 'left',
            alignMaxLabel: 'right',
          }
        : {
            interval: 0,
            formatter: shortLabel,
            rotate: input.categories.length > 4 ? 30 : 0,
            width: 96,
            // Wrapped between words, never cut to "Islamabad hea…" (VMQA-56); the tooltip names
            // it whole too.
            overflow: 'break',
          },
    },
    yAxis:
      secondary.length > 0
        ? [
            valueAxis(primary, input.format),
            valueAxis(secondary, secondary[0]?.format ?? input.format),
          ]
        : valueAxis(input.series, input.format),
    series: input.series.map((s) => ({
      name: s.name,
      type: line ? 'line' : 'bar',
      yAxisIndex: s.secondary === true ? 1 : 0,
      // Each series says its value in its own unit (a percentage, a count).
      tooltip: s.format ? { valueFormatter: valueTooltip(s.format) } : undefined,
      color: s.color,
      // A second-axis series never stacks onto the first axis's bars (lane C's #1091 note).
      stack: input.type === 'stacked_bar' && s.secondary !== true ? 'total' : undefined,
      areaStyle: input.type === 'area' ? {} : undefined,
      showSymbol: line && !large,
      sampling: line && large ? 'lttb' : undefined,
      large: !line && large,
      data:
        single && !line && input.categoryColors
          ? s.values.map((value, i) => ({
              value,
              itemStyle: input.categoryColors?.[i] ? { color: input.categoryColors[i] } : undefined,
            }))
          : s.values,
    })),
  };
}
