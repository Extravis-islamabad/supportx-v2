import { ArrowDownOutlined, ArrowUpOutlined, CloseOutlined } from '@ant-design/icons';
import { Button, Checkbox, Empty, Input, List, Space, Table, Typography } from 'antd';
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router';

import {
  ApiError,
  useReportRecords,
  type ReportCell,
  type ReportDefinition,
  type ReportField,
} from '@supportx/api-client';
import { useIsolate, useLabels } from '@supportx/labels';
import { Drawer, SPACE, describeError, reportError, useDateTime } from '@supportx/ui';

import { GROUPS, RECORDS_PAGE, RECORD_ROUTES, columnGroup, matching, moved } from './columns';
import { useReportWords, type ReportWords } from './names';

/** The column chooser: search, headings, custom fields apart, reorder by buttons (REQ-RPT-026). */
export function ColumnChooser({
  open,
  onClose,
  fields,
  chosen,
  words,
  onChange,
}: {
  open: boolean;
  onClose: () => void;
  fields: readonly ReportField[];
  chosen: readonly string[];
  words: ReportWords;
  onChange: (columns: string[] | null) => void;
}) {
  const t = useLabels();
  const [search, setSearch] = useState('');
  const found = matching(fields, search, words.field);
  const toggle = (name: string, on: boolean) => {
    const next = on ? [...chosen, name] : chosen.filter((c) => c !== name);
    if (next.length > 0) onChange(next);
  };
  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={t('reports.columns')}
      width={420}
      data-testid="report-columns"
    >
      <Typography.Title level={5} style={{ marginTop: 0 }}>
        {t('reports.columns_chosen')}
      </Typography.Title>
      <List
        size="small"
        dataSource={[...chosen]}
        data-testid="report-columns-chosen"
        renderItem={(name, index) => {
          const label = words.field(name);
          return (
            <List.Item
              actions={[
                <Button
                  key="up"
                  size="small"
                  type="text"
                  icon={<ArrowUpOutlined />}
                  aria-label={t('reports.column_up', { name: label })}
                  disabled={index === 0}
                  onClick={() => {
                    onChange(moved(chosen, index, -1));
                  }}
                />,
                <Button
                  key="down"
                  size="small"
                  type="text"
                  icon={<ArrowDownOutlined />}
                  aria-label={t('reports.column_down', { name: label })}
                  disabled={index === chosen.length - 1}
                  onClick={() => {
                    onChange(moved(chosen, index, 1));
                  }}
                />,
                <Button
                  key="remove"
                  size="small"
                  type="text"
                  icon={<CloseOutlined />}
                  aria-label={t('reports.column_remove', { name: label })}
                  disabled={chosen.length === 1}
                  onClick={() => {
                    toggle(name, false);
                  }}
                />,
              ]}
            >
              {label}
            </List.Item>
          );
        }}
      />
      <Space direction="vertical" style={{ width: '100%', marginTop: SPACE.sm }}>
        <Input.Search
          allowClear
          placeholder={t('reports.columns_search')}
          aria-label={t('reports.columns_search')}
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
          }}
          data-testid="report-columns-search"
        />
        {found.length === 0 && (
          <Typography.Text type="secondary">{t('reports.columns_none_found')}</Typography.Text>
        )}
        {GROUPS.map((group) => {
          const inGroup = found.filter((f) => columnGroup(f) === group);
          if (inGroup.length === 0) return null;
          return (
            <section key={group} data-testid={`report-columns-group-${group}`}>
              <Typography.Text strong>{t(`reports.column_group.${group}`)}</Typography.Text>
              <Space direction="vertical" size={2} style={{ display: 'flex', marginTop: 4 }}>
                {inGroup.map((f) => (
                  <Checkbox
                    key={f.name}
                    checked={chosen.includes(f.name)}
                    onChange={(e) => {
                      toggle(f.name, e.target.checked);
                    }}
                  >
                    {words.field(f.name)}
                  </Checkbox>
                ))}
              </Space>
            </section>
          );
        })}
        <Button
          onClick={() => {
            onChange(null);
          }}
          data-testid="report-columns-reset"
        >
          {t('reports.columns_reset')}
        </Button>
      </Space>
    </Drawer>
  );
}

/**
 * The records behind the report, a page at a time (REQ-RPT-032 AC1): the server names every
 * cell, the total is the whole count, and the page refreshes live with the report (rule c: the
 * records query sits under the report runs the list channel refreshes).
 */
export function RecordsView({
  definition,
  fields,
  onColumns,
  cell: onlyCell = null,
}: {
  definition: ReportDefinition;
  fields: readonly ReportField[];
  onColumns: (fields: string[]) => void;
  /** Only one cell's records (an hour or a weekday drill, reports S4b). */
  cell?: ReportCell | null;
}) {
  const t = useLabels();
  const isolate = useIsolate();
  const dates = useDateTime();
  const words = useReportWords(undefined, definition.entity); // header fallback (VMQA-76)
  // The cursors of the pages seen so far: page n is read with cursors[n] (the first: none).
  const [cursors, setCursors] = useState<(string | undefined)[]>([undefined]);
  const [page, setPage] = useState(0);
  // A changed definition starts again at page one: the report page keys this view by it.
  const records = useReportRecords(definition, cursors[page], RECORDS_PAGE, true, onlyCell);
  const data = records.data;
  const refused = records.error instanceof ApiError && records.error.isRefusal;
  useEffect(() => {
    if (records.error && !refused) reportError(records.error);
  }, [records.error, refused]);
  useEffect(() => {
    if (data) onColumns(data.fields);
  }, [data, onColumns]);
  const typeOf = useMemo(() => new Map(fields.map((f) => [f.name, f.type])), [fields]);
  const route = data ? RECORD_ROUTES[data.list_path] : undefined;

  if (refused && records.error) {
    const problem = describeError(records.error, t);
    return (
      <Typography.Paragraph type="warning" data-testid="report-records-error">
        {problem.title} {problem.detail}
      </Typography.Paragraph>
    );
  }
  const cell = (
    name: string,
    value: string | number | null | undefined,
    id: string,
    at: number,
  ) => {
    if (value === null || value === undefined || value === '') return '';
    const type = typeOf.get(name);
    const shown =
      typeof value === 'string' && (type === 'datetime' || type === 'date')
        ? dates.format(value)
        : String(value);
    return at === 0 && route !== undefined ? (
      <Link to={`/${route}/${id}`}>
        <bdi>{shown}</bdi>
      </Link>
    ) : (
      <bdi>{shown}</bdi>
    );
  };
  const columns = (data?.fields ?? []).map((name, at) => ({
    key: name,
    title: data?.headers[at] ?? words.field(name), // VMQA-76: never the field's code
    render: (_: unknown, row: { id: string; cells: (string | number | null)[] }) =>
      cell(name, row.cells[at], row.id, at),
  }));
  const next = data?.next_cursor ?? undefined;
  return (
    <div data-testid="report-records">
      <Typography.Text strong data-testid="report-records-total">
        {data === undefined
          ? ''
          : data.total_capped
            ? t('reports.records_total_capped', { count: data.total })
            : t('reports.records_total', { count: data.total })}
      </Typography.Text>
      <Table
        size="small"
        rowKey="id"
        loading={records.isFetching}
        columns={columns}
        dataSource={data?.records ?? []}
        pagination={false}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: <Empty description={t('reports.records_total', { count: 0 })} /> }}
        style={{ marginTop: SPACE.xs }}
      />
      <Space style={{ marginTop: SPACE.xs }}>
        <Button
          disabled={page === 0}
          onClick={() => {
            setPage(page - 1);
          }}
          data-testid="report-records-previous"
        >
          {t('reports.page_previous')}
        </Button>
        <Typography.Text type="secondary">{isolate(String(page + 1))}</Typography.Text>
        <Button
          disabled={next === undefined}
          onClick={() => {
            if (next === undefined) return;
            setCursors([...cursors.slice(0, page + 1), next]);
            setPage(page + 1);
          }}
          data-testid="report-records-next"
        >
          {t('reports.page_next')}
        </Button>
      </Space>
    </div>
  );
}
