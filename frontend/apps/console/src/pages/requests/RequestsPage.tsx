import {
  CheckCircleOutlined,
  ClockCircleOutlined,
  InboxOutlined,
  PlusOutlined,
  UserAddOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { Button, Empty, Input, Select, Skeleton, Space, Table, theme } from 'antd';
import type { ReactNode } from 'react';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';

import {
  serviceRequestKeys,
  useCatalogItems,
  useServiceRequestCatalogue,
  useServiceRequests,
  useServiceRequestViews,
  type ApprovalStatus,
  type FilterExpression,
} from '@supportx/api-client';
import { refreshQueries, useListChannel } from '@supportx/realtime';

import { BulkBar, BulkDialog, BulkProgress } from '../incidents/list/bulk';
import { useBulkRefresh, type Selection } from '../incidents/list/model';
import {
  CellText,
  ChannelIcon,
  FilterBar,
  ListPage,
  PageHeader,
  reportError,
  useAccess,
  useAppearance,
  useColumnWidths,
  usePaneWidth,
  useDateTime,
  useLabel,
} from '@supportx/ui';

import { searchOf } from '../incidents/searchOf';
import { personName } from '../incidents/labels';
import { PriorityTag, SlaTag, StatusTag, TechnicianCell } from '../incidents/tags';
import { useHiddenPersonLabel } from '../../maskedPeople';
import { SEARCH_DELAY_MS, useDebounced } from '../../useDebounced';
import { itemName } from './items';

const APPROVAL: ApprovalStatus[] = ['pending', 'approved', 'rejected', 'withdrawn', 'not_needed'];
// The views shown as tiles (UI pass 2, QA 2026-11-04 #6): the work a desk acts on first. Every
// other built-in view stays in the "View" picker.
type TileTone = 'error' | 'warning' | 'info' | 'success' | 'purple';
const TILES: { view: string; icon: ReactNode; tone: TileTone }[] = [
  { view: 'my_open', icon: <InboxOutlined />, tone: 'info' },
  { view: 'pending_approval', icon: <ClockCircleOutlined />, tone: 'warning' },
  { view: 'awaiting_fulfilment', icon: <CheckCircleOutlined />, tone: 'success' },
  { view: 'unassigned_in_my_groups', icon: <UserAddOutlined />, tone: 'purple' },
  { view: 'overdue', icon: <WarningOutlined />, tone: 'error' },
];
// Each column's own width, as the problems list: the table scrolls sideways on a phone and the
// ID and subject stay in view, never one letter per line (QA10V-02).
// Priority, technician and due as on the incident list, at its widths (QA 12-12 #10).
const OWN_WIDTHS = {
  id: 150,
  subject: 320,
  item: 200,
  status: 170,
  priority: 110,
  technician: 124,
  due: 160,
  approval: 150,
  updated: 170,
};
// The selection column's width, counted in the table's least width.
const SELECT_WIDTH = 48;
// Fit the pane (QA 12-14 R5-UX-18; lane C's #956 review): Status, Due and Priority ("P3 –
// Medium") keep their common values whole, the subject and the item share the room left over,
// and the table scrolls only when these minimums cannot fit (a phone). Nine columns at 1470: the
// subject starts narrowest (it ends in "…" and takes the room left over), so the update time
// shows whole (lane C: a cut date-time hides the part people scan for).
const FIT_MINS = {
  id: 90,
  // A-14 (Haider 12-17): at least about 40 characters of the subject, and the item readable.
  subject: 280,
  item: 160,
  status: 170,
  priority: 130,
  technician: 110,
  // A-16: "Overdue by 15 h 24 min" whole, never cut to "…".
  due: 200,
  approval: 100,
  updated: 160,
};

/** The view counts as tiles: the number large, the view's name below; pressing one filters. */
function ViewTiles({ active, onPick }: { active?: string; onPick: (view?: string) => void }) {
  const t = useLabel();
  const { token } = theme.useToken();
  const views = useServiceRequestViews();
  const counts = new Map((views.data ?? []).map((v) => [v.view, v]));
  const shown = TILES.filter((tile) => counts.has(tile.view));
  if (views.isLoading) return <Skeleton.Input active block style={{ height: 64 }} />;
  if (shown.length === 0) return null;
  // Theme tokens, so each mode (light, dark, high contrast) picks a readable pair.
  const tint: Record<TileTone, { bg: string; fg: string }> = {
    error: { bg: token.colorErrorBg, fg: token.colorErrorText },
    warning: { bg: token.colorWarningBg, fg: token.colorWarningText },
    info: { bg: token.colorInfoBg, fg: token.colorInfoText },
    success: { bg: token.colorSuccessBg, fg: token.colorSuccessText },
    purple: { bg: token.purple1, fg: token.purple7 },
  };
  return (
    <div
      role="group"
      aria-label={t('requests.views_title')}
      data-testid="sr-tiles"
      style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))',
        gap: 12,
      }}
    >
      {shown.map((tile) => {
        const found = counts.get(tile.view);
        const on = active === tile.view;
        return (
          <button
            key={tile.view}
            type="button"
            aria-pressed={on}
            onClick={() => {
              onPick(on ? undefined : tile.view);
            }}
            data-testid={`sr-tile-${tile.view}`}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 12,
              padding: '12px 14px',
              textAlign: 'start',
              font: 'inherit',
              color: token.colorText,
              cursor: 'pointer',
              background: on ? token.colorPrimaryBg : token.colorBgContainer,
              border: `1px solid ${on ? token.colorPrimary : token.colorBorderSecondary}`,
              borderRadius: token.borderRadius,
            }}
          >
            <span
              aria-hidden
              style={{
                width: 36,
                height: 36,
                flexShrink: 0,
                borderRadius: 8,
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                background: tint[tile.tone].bg,
                color: tint[tile.tone].fg,
                fontSize: 18,
              }}
            >
              {tile.icon}
            </span>
            <span style={{ display: 'flex', flexDirection: 'column', gap: 2, minWidth: 0 }}>
              <span style={{ fontSize: 20, fontWeight: 700, lineHeight: 1.1 }}>
                {found === undefined ? '' : `${String(found.count)}${found.capped ? '+' : ''}`}
              </span>
              <span style={{ fontSize: 12, fontWeight: 500, color: token.colorTextSecondary }}>
                {t(`work_item_view.${tile.view}`)}
              </span>
            </span>
          </button>
        );
      })}
    </div>
  );
}

/**
 * Service requests (WP-030, REQ-SR-009; UI pass 2 style from WP-031): the view counts as tiles,
 * a labelled view picker and approval filter, the list with the channel, item, status and
 * approval, live through the list channel. While it loads it shows a loading state, never the
 * empty one; an empty view says so and offers to raise a request.
 */
const SUBJECT_MIN = 180; // the subject stays readable however narrow it is dragged

// What a request list can do in bulk now; close and cancel follow with their dialogs (S1).
const SR_BULK: readonly string[] = ['assign', 'take'];

export function RequestsPage() {
  const t = useLabel();
  const { locale } = useAppearance();
  const { format } = useDateTime();
  const { can } = useAccess();
  const hidden = useHiddenPersonLabel(); // D-180: masked names read as a stand-in
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [approval, setApproval] = useState<ApprovalStatus | undefined>(undefined);
  const [view, setView] = useState<string | undefined>(undefined);
  const [search, setSearch] = useState('');
  // Bulk on requests (WP-047a S1; REQ-SR-002, QA10V-05): the engine's runner, as on changes.
  const [selection, setSelection] = useState<Selection>({ ids: [], all: false });
  const [bulkAction, setBulkAction] = useState<'assign' | 'take' | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const canBulk = can('requests.edit');
  const [paneRef, paneWidth] = usePaneWidth();
  const text = useDebounced(search.trim(), SEARCH_DELAY_MS);
  // The approval filter and the search through the filter DSL: the list route reads no
  // approval_status parameter, so the old one filtered nothing (QA10V-05).
  const parts = [
    ...(approval === undefined
      ? []
      : [{ field: 'approval_status', op: 'eq', value: approval } as FilterExpression]),
    ...[searchOf(text)].filter((f): f is FilterExpression => f !== undefined),
  ];
  const filter: FilterExpression | undefined =
    parts.length === 0 ? undefined : parts.length === 1 ? parts[0] : { and: parts };
  const list = useServiceRequests({ filter, view });
  const catalogue = useServiceRequestCatalogue();
  const views = useServiceRequestViews();
  const items = useCatalogItems();
  const byId = new Map((items.data ?? []).map((i) => [i.id, i]));
  useListChannel(
    'service-requests',
    (m) => {
      if (m.covered !== true) refreshQueries(queryClient, [...serviceRequestKeys.all, 'list']);
    },
    { covers: [[...serviceRequestKeys.all, 'list']] }, // every page and the view counts
  );
  useBulkRefresh('service_request', () => {
    void queryClient.invalidateQueries({ queryKey: [...serviceRequestKeys.all, 'list'] });
  });
  if (list.error) reportError(list.error);
  const rows = list.data?.items ?? [];
  const create = can('requests.create');
  // Each person's column widths, per view (Haider, 2026-11-10): drag or arrow keys on a header.
  // Service requests keep their own settings, apart from incidents' (lane A).
  const titles: Record<string, string> = {
    id: t('incidents.col.id'),
    subject: t('work_item.field.subject'),
    item: t('requests.item'),
    status: t('work_item.field.status'),
    priority: t('work_item.field.priority'),
    technician: t('work_item.field.technician_id'),
    due: t('incidents.col.due'),
    approval: t('requests.approval'),
    updated: t('incidents.col.updated'),
  };
  const widths = useColumnWidths({
    kind: 'service-requests',
    viewKey: view ?? 'all',
    keys: Object.keys(titles),
    defaults: OWN_WIDTHS,
    minWidths: { subject: SUBJECT_MIN },
    label: (key) => t('layout.resize_column', { column: titles[key] ?? '' }),
    fit: {
      pane: paneWidth,
      mins: FIT_MINS,
      grow: { subject: 2, item: 1 },
      extra: canBulk ? SELECT_WIDTH : 0,
    },
  });
  const tableWidth =
    widths.fitted?.total ??
    (canBulk ? SELECT_WIDTH : 0) +
      Object.keys(titles).reduce(
        (sum, key) => sum + (widths.width(key) ?? OWN_WIDTHS[key as keyof typeof OWN_WIDTHS]),
        0,
      );
  const people = list.data?.people ?? {};
  return (
    // The list template (D-124, Haider 2026-11-10): ListPage spaces it; one FilterBar.
    <ListPage
      testId="sr-page"
      header={
        <PageHeader
          title={t('nav.requests')}
          extra={
            <Space wrap>
              {/* WP-047b S3 (REQ-CAT-029): the technical catalogue view. */}
              <Button
                onClick={() => void navigate('/requests/catalog')}
                data-testid="sr-technical-catalog"
              >
                {t('catalog_tech.open')}
              </Button>
              {create && (
                <Button
                  type="primary"
                  icon={<PlusOutlined />}
                  onClick={() => void navigate('/requests/new')}
                  data-testid="sr-new"
                >
                  {t('requests.new')}
                </Button>
              )}
            </Space>
          }
        />
      }
      kpis={<ViewTiles active={view} onPick={setView} />}
      filters={
        selection.ids.length > 0 ? (
          <BulkBar
            selection={selection}
            onSelection={setSelection}
            pageCount={rows.length}
            total={null}
            capped={false}
            onAction={(action) => {
              if (action === 'assign' || action === 'take') setBulkAction(action);
            }}
            canEdit={(action) => SR_BULK.includes(action)}
            noun="service-requests"
          />
        ) : (
          <FilterBar
            testId="sr-filterbar"
            view={
              <Select
                id="sr-view-filter"
                allowClear
                prefix={`${t('requests.view_filter')}:`}
                aria-label={t('requests.view_filter')}
                value={view}
                onChange={(value: string | undefined) => {
                  setView(value);
                }}
                placeholder={t('requests.any_view')}
                style={{ minWidth: 260 }}
                options={(views.data ?? []).map((v) => ({
                  value: v.view,
                  label: `${t(`work_item_view.${v.view}`)} (${String(v.count)}${v.capped ? '+' : ''})`,
                }))}
                data-testid="sr-view-filter"
              />
            }
            quick={
              <Select
                id="sr-approval-filter"
                allowClear
                prefix={`${t('requests.approval_filter')}:`}
                aria-label={t('requests.approval_filter')}
                value={approval}
                onChange={(value: ApprovalStatus | undefined) => {
                  setApproval(value);
                }}
                placeholder={t('requests.any_approval')}
                style={{ minWidth: 220 }}
                options={APPROVAL.map((code) => ({
                  value: code,
                  label: t(`approval_status.${code}`),
                }))}
                data-testid="sr-approval-filter"
              />
            }
            search={
              <Input.Search
                allowClear
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value);
                }}
                placeholder={t('incidents.search')}
                aria-label={t('incidents.search')}
                style={{ maxWidth: 280 }}
                data-testid="sr-search"
              />
            }
            extra={
              widths.changed ? (
                <Button onClick={widths.reset} data-testid="sr-reset-widths">
                  {t('layout.reset_widths')}
                </Button>
              ) : undefined
            }
          />
        )
      }
    >
      <BulkDialog
        base="service-requests"
        action={bulkAction}
        count={selection.ids.length}
        request={{ recordIds: selection.ids }}
        onClose={() => {
          setBulkAction(null);
        }}
        onStarted={(job) => {
          setBulkAction(null);
          setSelection({ ids: [], all: false });
          setJobId(job.id);
        }}
      />
      <BulkProgress
        base="service-requests"
        jobId={jobId}
        onClose={() => {
          setJobId(null);
        }}
      />
      <div ref={paneRef} style={{ minWidth: 0 }}>
        <Table
          rowKey="id"
          loading={list.isPending}
          rowSelection={
            canBulk
              ? {
                  fixed: true,
                  columnWidth: SELECT_WIDTH, // as counted in tableWidth
                  selectedRowKeys: selection.ids,
                  onChange: (keys) => {
                    setSelection({ ids: keys.map(String), all: false });
                  },
                  getCheckboxProps: (row) => ({
                    title: t('incidents.bulk.select_row', { id: row.display_id }),
                  }),
                }
              : undefined
          }
          dataSource={rows}
          pagination={false}
          // The columns' own widths: a fixed 960 below their sum cut the last column (QA 12-12 #11).
          scroll={{ x: tableWidth }}
          data-testid="sr-list"
          onRow={(row) => ({
            // The whole row opens it, as on incidents; the ID stays a link for the keyboard.
            onClick: () => void navigate(`/requests/${row.id}`),
            style: { cursor: 'pointer' },
          })}
          components={widths.components}
          locale={{
            // An empty state only once the answer is in (QA 2026-11-04 #5 on incidents, same here).
            // Never while the first load runs (as lane C's loadedEmpty); the empty state here also
            // offers to raise a request, so it keeps its own shape.
            emptyText: list.isPending ? (
              <span data-testid="empty-loading" />
            ) : (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description={t(
                  view === undefined && approval === undefined && text === ''
                    ? 'requests.empty'
                    : 'requests.empty_view',
                )}
                data-testid="sr-empty"
              >
                {create && (
                  // The header's New request is the screen's one primary button.
                  <Button onClick={() => void navigate('/requests/new')}>
                    {t('requests.new')}
                  </Button>
                )}
              </Empty>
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
                <span
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 8,
                    whiteSpace: 'nowrap',
                  }}
                >
                  <ChannelIcon channel={row.channel} />
                  {/* Bold and in the text colour, as the incident list's IDs (QA10V-05). */}
                  <Link
                    to={`/requests/${row.id}`}
                    style={{ color: 'inherit' }}
                    // The row opens it too: one navigation, one history entry (lane C, #351).
                    onClick={(event) => {
                      event.stopPropagation();
                    }}
                    data-testid={`sr-row-${row.display_id}`}
                  >
                    <strong dir="ltr">{row.display_id}</strong>
                  </Link>
                </span>
              ),
            },
            {
              key: 'subject',
              title: t('work_item.field.subject'),
              width: widths.width('subject'),
              onHeaderCell: () => widths.header('subject'),
              fixed: 'left' as const,
              ellipsis: true,
              render: (_, row) => <CellText title={row.subject}>{row.subject}</CellText>,
            },
            {
              key: 'item',
              title: t('requests.item'),
              width: widths.width('item'),
              onHeaderCell: () => widths.header('item'),
              ellipsis: true,
              render: (_, row) => (
                <CellText>{itemName(byId.get(row.catalog_item_id ?? ''), locale)}</CellText>
              ),
            },
            {
              key: 'status',
              title: t('work_item.field.status'),
              width: widths.width('status'),
              onHeaderCell: () => widths.header('status'),
              ellipsis: { showTitle: true }, // the whole value on hover (R5-UX-18)
              // The dot chip of incidents and problems (QA10V-05).
              render: (_, row) => <StatusTag status={row.status} catalogue={catalogue.data} />,
            },
            {
              key: 'priority',
              title: titles.priority,
              width: widths.width('priority'),
              onHeaderCell: () => widths.header('priority'),
              render: (_, row) => (
                <PriorityTag
                  priority={row.priority}
                  source={row.priority_source}
                  defaultMarker={false}
                />
              ),
            },
            {
              key: 'technician',
              title: titles.technician,
              width: widths.width('technician'),
              onHeaderCell: () => widths.header('technician'),
              ellipsis: { showTitle: true }, // the whole value on hover (R5-UX-18)
              // A-05: an empty cell reads "Unassigned", in grey, never blank.
              render: (_, row) => (
                <TechnicianCell name={personName(people, row.technician_id, hidden)} />
              ),
            },
            {
              key: 'due',
              title: titles.due,
              width: widths.width('due'),
              onHeaderCell: () => widths.header('due'),
              ellipsis: { showTitle: true }, // the whole value on hover (R5-UX-18)
              render: (_, row) => (
                <SlaTag
                  policyId={row.sla_policy_id}
                  dueAt={row.resolution_due_at}
                  state={row.resolution_sla_state}
                  resolvedAt={row.resolved_at}
                  format={format}
                />
              ),
            },
            {
              key: 'approval',
              title: t('requests.approval'),
              width: widths.width('approval'),
              onHeaderCell: () => widths.header('approval'),
              ellipsis: { showTitle: true }, // the whole value on hover (R5-UX-18)
              // A-15 (Haider 12-17, over QA V-16's "said once"): "Pending" while it waits, so the
              // column is never empty on a request awaiting approval; blank only with none needed.
              render: (_, row) =>
                row.approval_status == null || row.approval_status === 'not_needed'
                  ? ''
                  : row.approval_status === 'pending'
                    ? t('requests.approval_pending') // the status chip already says "Awaiting"
                    : t(`approval_status.${row.approval_status}`),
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
      </div>
    </ListPage>
  );
}
