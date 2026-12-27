import { Table, Typography } from 'antd';
import type { ReactNode } from 'react';

import type { ReportDefinition, ReportResult, ReportRow } from '@supportx/api-client';
import { useJoinParts, useLabels } from '@supportx/labels';
import { HEADER_HEIGHT } from '@supportx/ui';

import { percentOf, type ReportWords } from './names';

/** One row of the pivot: a first-grouping value, its cells by column, and its total. */
interface PivotRow {
  key: unknown;
  cells: Map<string, ReportRow>;
  total: ReportRow | undefined;
}

const id = (key: unknown) => JSON.stringify(key ?? null);

/**
 * A matrix report (RPT-033, reports S4a): rows by the first grouping, columns by the second, the
 * first measure in each cell, with row, column and grand totals. The server orders both axes and
 * adds a calendar axis's empty periods; a cell it did not return shows `matrix_empty` (0 for a
 * count, blank otherwise, and always blank on anonymous results, where it may be withheld). A
 * withheld total is blank too (D-199: one withheld cell hides every total). Every number with
 * records behind it opens them (the drill), by click or by Enter; the first column stays in
 * place while the columns scroll, and the table mirrors right to left with the page.
 */
export function MatrixTable({
  result,
  definition,
  words,
  onDrill,
  onDrillAll,
}: {
  result: ReportResult;
  definition: ReportDefinition;
  words: ReportWords;
  onDrill?: (row: ReportRow, title: string) => void;
  onDrillAll?: () => void;
}) {
  const t = useLabels();
  const joinParts = useJoinParts();
  const [first, second] = result.groups;
  const measure = result.measures[0];
  if (first === undefined || second === undefined || measure === undefined) return null;
  const empty = result.matrix_empty?.[0] ?? null;
  // An hour, a weekday (S4b) or a related record's field (ADR-056) drills by its cell, as the
  // server says: a total spans cells, so it opens nothing.
  const byCell = result.drill_by_cell;
  const totalRow = (row: ReportRow | undefined) => (byCell ? undefined : row);
  const shown = (value: number | null | undefined) =>
    definition.percent && measure.unit === 'count'
      ? percentOf(value, result.totals[0])
      : words.value(measure, value);

  const byRow = new Map<string, PivotRow>();
  for (const key of result.matrix_rows ?? []) {
    byRow.set(id(key), { key, cells: new Map(), total: undefined });
  }
  for (const row of result.rows) {
    byRow.get(id(row.keys[0]))?.cells.set(id(row.keys[1]), row);
  }
  for (const total of result.subtotals ?? []) {
    const pivot = byRow.get(id(total.keys[0]));
    if (pivot !== undefined) pivot.total = total;
  }
  const columnKeys = result.matrix_columns ?? [];
  const columnTotals = new Map((result.column_totals ?? []).map((r) => [id(r.keys[0]), r]));

  /** A number that opens its records, or plain text where there are none to open. */
  const number = (value: ReactNode, row: ReportRow | undefined, title: string, testId: string) => {
    if (row === undefined || onDrill === undefined) {
      return <span data-testid={testId}>{value}</span>;
    }
    return (
      <Typography.Link
        onClick={() => {
          onDrill(row, title);
        }}
        data-testid={testId}
      >
        {value}
      </Typography.Link>
    );
  };

  // One time by two buckets (a weekday by hour): the axes are named by their buckets.
  const axis = (group: typeof first) =>
    first.field === second.field && group.bucket
      ? t(`report_bucket.${group.bucket}`)
      : words.field(group.field);
  const rowName = (pivot: PivotRow) => words.key(first, pivot.key);
  const columnName = (key: unknown) => words.key(second, key);
  const rows = [...byRow.values()];
  return (
    <Table<PivotRow>
      size="small"
      bordered
      rowKey={(pivot) => id(pivot.key)}
      dataSource={rows}
      pagination={{ pageSize: 50, hideOnSinglePage: true }}
      scroll={{ x: 'max-content' }}
      // The header row sticks below the sticky top bar (QA 12-13 C-17).
      sticky={{ offsetHeader: HEADER_HEIGHT }}
      columns={[
        {
          key: 'row',
          title: `${axis(first)} / ${axis(second)}`,
          fixed: 'left' as const,
          render: (_: unknown, pivot: PivotRow) => rowName(pivot),
        },
        ...columnKeys.map((column, ci) => ({
          key: `c${String(ci)}`,
          title: columnName(column),
          align: 'end' as const,
          render: (_: unknown, pivot: PivotRow) => {
            const cell = pivot.cells.get(id(column));
            return number(
              shown(cell === undefined ? empty : (cell.values[0] ?? null)),
              cell,
              joinParts([rowName(pivot), columnName(column)]),
              `matrix-cell-${String(ci)}`,
            );
          },
        })),
        {
          key: 'total',
          title: t('reports.total'),
          align: 'end' as const,
          render: (_: unknown, pivot: PivotRow) => (
            <Typography.Text strong>
              {number(
                shown(pivot.total?.values[0] ?? null),
                totalRow(pivot.total),
                rowName(pivot),
                'matrix-row-total',
              )}
            </Typography.Text>
          ),
        },
      ]}
      summary={() => (
        <Table.Summary fixed="bottom">
          <Table.Summary.Row data-testid="matrix-column-totals">
            <Table.Summary.Cell index={0}>
              <Typography.Text strong>{t('reports.total')}</Typography.Text>
            </Table.Summary.Cell>
            {columnKeys.map((column, ci) => {
              const total = columnTotals.get(id(column));
              return (
                <Table.Summary.Cell key={id(column)} index={ci + 1} align="end">
                  <Typography.Text strong>
                    {number(
                      shown(total?.values[0] ?? null),
                      totalRow(total),
                      columnName(column),
                      `matrix-column-total-${String(ci)}`,
                    )}
                  </Typography.Text>
                </Table.Summary.Cell>
              );
            })}
            <Table.Summary.Cell index={columnKeys.length + 1} align="end">
              <Typography.Text strong>
                {onDrillAll === undefined || byCell || result.totals[0] === null ? (
                  <span data-testid="matrix-grand-total">{shown(result.totals[0] ?? null)}</span>
                ) : (
                  <Typography.Link onClick={onDrillAll} data-testid="matrix-grand-total">
                    {shown(result.totals[0] ?? null)}
                  </Typography.Link>
                )}
              </Typography.Text>
            </Table.Summary.Cell>
          </Table.Summary.Row>
        </Table.Summary>
      )}
      data-testid="report-matrix"
    />
  );
}
