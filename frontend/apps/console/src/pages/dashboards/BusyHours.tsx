import { Flex, theme, Typography } from 'antd';
import { useMemo } from 'react';

import type { ReportResult, ReportRow } from '@supportx/api-client';
import {
  cellAt,
  cellIndex,
  Chart,
  heatmapOption,
  heatmapPoints,
  type HeatmapInput,
} from '@supportx/charts';
import { useIsolate, useJoinParts, useLabels } from '@supportx/labels';

import type { ReportWords } from '../reports/names';
import { busyHoursGrid, heatmapRamp } from './heatmapData';

/**
 * The busy-hours heatmap (REQ-RPT-028 AC3, REQ-DSH-044): weekdays by hours, each cell shaded by
 * its count, with the count in words in its tooltip and by keyboard (REQ-DSH-047). The header
 * says the time zone the hours are in. A cell with records opens them (S4b's cell drill).
 */
export function BusyHoursHeatmap({
  result,
  words,
  height,
  onCell,
}: {
  result: ReportResult;
  words: ReportWords;
  height: number;
  onCell?: (row: ReportRow, title: string) => void;
}) {
  const t = useLabels();
  const isolate = useIsolate();
  const joinParts = useJoinParts();
  const { token } = theme.useToken();
  const [first, second] = result.groups;
  const measure = result.measures[0];
  const grid = useMemo(() => busyHoursGrid(result), [result]);
  const ready = first !== undefined && second !== undefined && measure !== undefined;
  const rows = ready ? grid.rows.map((key) => words.key(first, key)) : [];
  const columns = ready ? grid.columns.map((key) => words.key(second, key)) : [];
  const said = ready
    ? heatmapPoints({
        rows,
        columns,
        values: grid.values,
        ramp: heatmapRamp(token),
        describe: (r, c, value) =>
          t('dashboards.heatmap_cell', {
            day: rows[r] ?? '',
            hour: columns[c] ?? '',
            value: value === null ? t('dashboards.heatmap_blank') : words.value(measure, value),
          }),
      })
    : [];
  // What is drawn, as text: the option and the points change only when it does, so a widget's
  // re-render (a live announcement, a hover elsewhere) never redraws the chart (lane C, #792).
  const drawn = JSON.stringify([rows, columns, grid.values, heatmapRamp(token), said]);
  const chart = useMemo(() => {
    const [r, c, values, ramp, points] = JSON.parse(drawn) as [
      string[],
      string[],
      (number | null)[][],
      [string, string],
      string[],
    ];
    const input: HeatmapInput = {
      rows: r,
      columns: c,
      values,
      ramp,
      describe: (row, column) => points[cellIndex(row, column, c.length)] ?? '',
    };
    return { option: heatmapOption(input), points, rows: r, columns: c };
  }, [drawn]);
  if (!ready) return null;
  const columnCount = chart.columns.length;
  const select = (index: number) => {
    const { row, column } = cellAt(index, columnCount);
    const behind = grid.cells[row]?.[column];
    // An empty cell has no records to open.
    if (behind === undefined || onCell === undefined) return;
    onCell(behind, joinParts([chart.rows[row] ?? '', chart.columns[column] ?? '']));
  };
  return (
    <Flex vertical gap={4} data-testid="busy-hours">
      <Typography.Text type="secondary" data-testid="busy-hours-zone">
        {t('reports.times_in', { zone: isolate(result.time_zone) })}
      </Typography.Text>
      <Chart
        option={chart.option}
        ariaLabel={t('dashboards.heatmap_label', {
          measure: words.measure(result.entity, measure.code).name,
        })}
        height={height}
        onSelect={onCell === undefined ? undefined : select}
        points={chart.points}
        roleDescription={t('reports.chart_role')}
        stride={columnCount}
      />
    </Flex>
  );
}
