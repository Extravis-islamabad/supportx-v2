import { PlusOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { Button, Flex, Input, Select, Space, Table, theme } from 'antd';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';

import {
  problemKeys,
  useProblemCatalogue,
  useProblemCounters,
  useProblems,
  useProblemViews,
} from '@supportx/api-client';
import { useListChannel } from '@supportx/realtime';
import {
  CellText,
  FilterBar,
  ListPage,
  loadedEmpty,
  PageHeader,
  reportError,
  useAccess,
  useColumnWidths,
  useDateTime,
  useLabel,
} from '@supportx/ui';

import { searchOf } from '../incidents/searchOf';
import { PersonalCounters } from '../incidents/PersonalCounters';
import { PriorityTag, StatusTag } from '../incidents/tags';
import { SEARCH_DELAY_MS, useDebounced } from '../../useDebounced';
import { RepeatedIncidents } from './RepeatedIncidents';

/**
 * Problems (WP-044a s5, WP-044c S1): the list, live on the problems list channel (§8), with
 * "New problem" for those who may create one. The built-in views with their counts (known errors
 * and accepted ones due for review among them), and one search box for subject words or a
 * display ID (PRB-7), across problems and known errors alike (both are problems). The subject
 * ends in an ellipsis and the ID and subject stay in view when the table scrolls sideways.
 */
const SUBJECT_MIN = 180; // the subject stays readable however narrow it is dragged
const OWN_WIDTHS = { id: 130, subject: 320, status: 150, priority: 130, owner: 180, updated: 170 };

export function ProblemsPage() {
  const t = useLabel();
  const { format } = useDateTime();
  const { can } = useAccess();
  const navigate = useNavigate();
  const { token } = theme.useToken();
  const queryClient = useQueryClient();
  const [view, setView] = useState<string | undefined>();
  const [search, setSearch] = useState('');
  const text = useDebounced(search.trim(), SEARCH_DELAY_MS);
  const views = useProblemViews();
  // The list asks for the view the selector shows (QA 2026-11-10: "All open (7)" listed 8,
  // the closed one too, as no view meant every problem). Not before the views load; if they
  // fail or there are none, the whole list (lane C, #346: never a spinner for ever).
  const shown = view ?? views.data?.[0]?.view;
  const list = useProblems(
    { view: shown, filter: searchOf(text) },
    shown !== undefined || !views.isPending,
  );
  const catalogue = useProblemCatalogue();
  // REQ-PRB-074: the personal counters, each also a view of the same code; live with the list.
  const counters = useProblemCounters();
  // Each person's column widths, per view (Haider, 2026-11-10): drag or arrow keys on a header.
  const titles: Record<string, string> = {
    id: t('incidents.col.id'),
    subject: t('work_item.field.subject'),
    status: t('work_item.field.status'),
    priority: t('work_item.field.priority'),
    owner: t('problems.owner'),
    updated: t('incidents.col.updated'),
  };
  const widths = useColumnWidths({
    kind: 'problems',
    viewKey: shown ?? 'all',
    // Not before the views load: a resize then would land on another view's settings.
    enabled: view !== undefined || views.data !== undefined,
    keys: Object.keys(titles),
    defaults: OWN_WIDTHS,
    minWidths: { subject: SUBJECT_MIN },
    label: (key) => t('layout.resize_column', { column: titles[key] ?? '' }),
  });
  useListChannel(
    'problems',
    (m) => {
      if (m.covered === true) return;
      void queryClient.invalidateQueries({ queryKey: [...problemKeys.all, 'list'] });
      void queryClient.invalidateQueries({ queryKey: problemKeys.views });
      void queryClient.invalidateQueries({ queryKey: problemKeys.counters });
    },
    { covers: [[...problemKeys.all, 'list'], problemKeys.views, problemKeys.counters] },
  );
  if (list.error) reportError(list.error);
  const create = can('problems.create');
  const rows = list.data?.items ?? [];
  const people = list.data?.people ?? {};
  return (
    // The list template (D-124, Haider 2026-11-10): ListPage spaces it; one FilterBar.
    <ListPage
      testId="prb-page"
      header={
        <PageHeader
          title={t('nav.problems')}
          extra={
            <Space wrap>
              <Button
                onClick={() => void navigate('/problems/known-errors')}
                data-testid="prb-kedb"
              >
                {t('problems.known_error.database')}
              </Button>
              {create && (
                <Button
                  type="primary"
                  icon={<PlusOutlined />}
                  onClick={() => void navigate('/problems/new')}
                  data-testid="prb-new"
                >
                  {t('problems.new')}
                </Button>
              )}
            </Space>
          }
        />
      }
      kpis={
        <Flex vertical gap={12}>
          <PersonalCounters
            counters={counters.data}
            active={shown}
            onOpen={setView}
            testId="prb-counter"
          />
          <RepeatedIncidents enabled={create} />
        </Flex>
      }
      filters={
        <FilterBar
          testId="prb-filterbar"
          view={
            <Select
              style={{ minWidth: 260 }}
              prefix={`${t('incidents.view')}:`}
              aria-label={t('incidents.view')}
              value={shown}
              onChange={setView}
              loading={views.isLoading}
              // A counter's view is listed too (it is not among /views), so the selector names it.
              // Lane C: one option per code, a built-in view first if a counter shares its code.
              options={[
                ...(views.data ?? []),
                ...(counters.data ?? [])
                  .filter((c) => !(views.data ?? []).some((v) => v.view === c.counter))
                  .map((c) => ({ ...c, view: c.counter })),
              ].map((v) => ({
                value: v.view,
                label: `${t(`work_item_view.${v.view}`)} (${String(v.count)}${v.capped ? '+' : ''})`,
              }))}
              data-testid="prb-view"
            />
          }
          search={
            <Input.Search
              allowClear
              placeholder={t('problems.search')}
              aria-label={t('problems.search')}
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
              }}
              data-testid="prb-search"
            />
          }
          extra={
            widths.changed ? (
              <Button onClick={widths.reset} data-testid="prb-reset-widths">
                {t('layout.reset_widths')}
              </Button>
            ) : undefined
          }
        />
      }
    >
      <Table
        rowKey="id"
        loading={list.isPending}
        scroll={{ x: 960 }}
        dataSource={rows}
        pagination={false}
        data-testid="prb-list"
        components={widths.components}
        // QA-1223-4 (Haider): the whole row opens the problem, as on incidents and changes. The
        // ID stays a real link: the keyboard's way in, and a new tab on Ctrl/Cmd-click.
        onRow={(row) =>
          ({
            onClick: () => void navigate(`/problems/${row.id}`),
            style: { cursor: 'pointer' },
            'data-testid': `prb-tr-${row.display_id}`,
          }) as React.HTMLAttributes<HTMLElement>
        }
        locale={{
          // The same plain empty text as incidents and releases (QA6-PRB-04), never while the
          // first load runs (lane C's loadedEmpty, #345).
          emptyText: loadedEmpty(
            list.isPending,
            <span data-testid="prb-empty">
              {t(text === '' ? 'problems.empty' : 'problems.no_match')}
            </span>,
          ),
        }}
        columns={[
          {
            key: 'id',
            title: t('incidents.col.id'),
            width: widths.width('id'),
            onHeaderCell: () => widths.header('id'),
            fixed: 'left' as const,
            render: (_, row) => (
              <Link
                to={`/problems/${row.id}`}
                // QA-1223-4: the ID looks like the link it is (the row opens it too).
                className="sx-record-link"
                style={{ color: token.colorLink }}
                onClick={(event) => {
                  event.stopPropagation(); // the row's own click would navigate again
                }}
                data-testid={`prb-row-${row.display_id}`}
              >
                <strong dir="ltr" style={{ whiteSpace: 'nowrap' }}>
                  {row.display_id}
                </strong>
              </Link>
            ),
          },
          {
            key: 'subject',
            title: t('work_item.field.subject'),
            width: widths.width('subject'),
            onHeaderCell: () => widths.header('subject'),
            fixed: 'left' as const,
            // Cut with an ellipsis; the whole subject is the cell's tooltip.
            ellipsis: true,
            render: (_, row) => <CellText title={row.subject}>{row.subject}</CellText>,
          },
          {
            key: 'status',
            title: t('work_item.field.status'),
            width: widths.width('status'),
            onHeaderCell: () => widths.header('status'),
            render: (_, row) => <StatusTag status={row.status} catalogue={catalogue.data} />,
          },
          {
            key: 'priority',
            title: t('work_item.field.priority'),
            width: widths.width('priority'),
            onHeaderCell: () => widths.header('priority'),
            render: (_, row) => (
              <PriorityTag priority={row.priority} source={row.priority_source} />
            ),
          },
          {
            key: 'owner',
            title: t('problems.owner'),
            width: widths.width('owner'),
            onHeaderCell: () => widths.header('owner'),
            ellipsis: true,
            render: (_, row) => (
              <CellText>
                {row.technician_id === null ? '' : (people[row.technician_id]?.display_name ?? '')}
              </CellText>
            ),
          },
          {
            key: 'updated',
            title: t('incidents.col.updated'),
            width: widths.width('updated'),
            onHeaderCell: () => widths.header('updated'),
            render: (_, row) => format(row.updated_at),
          },
        ]}
      />
    </ListPage>
  );
}
