import { useQueryClient } from '@tanstack/react-query';
import { Button, Flex, Input, Switch, Table, Typography, type TableProps } from 'antd';
import { useMemo, useState, type ReactNode } from 'react';
import { Link } from 'react-router';

import {
  queryKeys,
  useVendorScorecards,
  vendorScorecardKeys,
  type VendorScorecardPeriod,
  type VendorScorecardRow,
  type VendorScorecardSort,
} from '@supportx/api-client';
import { refreshList, useListChannel, useTenantChannel } from '@supportx/realtime';
import {
  FilterBar,
  ListPage,
  NoAccess,
  NotInPlan,
  PageHeader,
  ToneTag,
  loadedEmpty,
  useAccess,
  useLabel,
  useLicence,
} from '@supportx/ui';

import { SEARCH_DELAY_MS, useDebounced } from '../../useDebounced';
import { CountText, PercentTag, PeriodSwitch, SpendText } from './ScorecardParts';

type Measure = 'name' | 'on_time_pct' | 'sla_pct' | 'spend' | 'incidents_total';
const LIST_KEY = [...vendorScorecardKeys.all, 'list'];

function sortOf(sort: VendorScorecardSort): { column: Measure; descending: boolean } {
  const descending = sort.startsWith('-');
  return { column: (descending ? sort.slice(1) : sort) as Measure, descending };
}

/**
 * Vendor scorecards (WP-065 B8, D-229; REQ-PUR-022): each vendor's on-time delivery, incidents on
 * the items it covers and how many were resolved within SLA, and spend, over a chosen period,
 * sorted by name or by any measure on the server. Spend only for readers holding
 * purchase_orders.view_costs (D-164). Live: a recompute or a vendor change refetches the page.
 */
export function VendorScorecardsPage() {
  const t = useLabel();
  const { can } = useAccess();
  const { has, isAdmin } = useLicence();
  const allowed = can('vendors.view');
  const costs = can('purchase_orders.view_costs');
  const [period, setPeriod] = useState<VendorScorecardPeriod>('this_year');
  const [includeInactive, setIncludeInactive] = useState(false);
  const [sort, setSort] = useState<VendorScorecardSort>('name');
  const [search, setSearch] = useState('');
  const text = useDebounced(search.trim(), SEARCH_DELAY_MS);
  const list = useVendorScorecards({ period, includeInactive, sort, search: text }, allowed);
  const queryClient = useQueryClient();
  useListChannel(
    allowed ? 'vendor_scorecards' : null,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched the list
      refreshList(queryClient, LIST_KEY);
    },
    { covers: [LIST_KEY] },
  );
  useTenantChannel(
    (event) => {
      if (event.covered === true) return;
      // A vendor renamed, made inactive or removed: the list shows its name and active state.
      if (event.type === 'procurement.vendors_changed') {
        refreshList(queryClient, LIST_KEY);
        void queryClient.invalidateQueries({ queryKey: queryKeys.vendors.all });
      }
    },
    { covers: [LIST_KEY] },
  );
  const rows = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);
  const total =
    list.data === undefined
      ? undefined
      : (list.data.pages[0]?.estimated_total ?? (list.hasNextPage ? undefined : rows.length));
  const sorted = sortOf(sort);
  const order = (column: Measure) =>
    sorted.column === column ? (sorted.descending ? 'descend' : 'ascend') : null;

  const onChange: TableProps<VendorScorecardRow>['onChange'] = (_page, _filters, sorter) => {
    const one = Array.isArray(sorter) ? sorter[0] : sorter;
    const column = one?.columnKey as Measure | undefined;
    if (column === undefined || one?.order == null) {
      setSort('name');
      return;
    }
    setSort(`${one.order === 'descend' ? '-' : ''}${column}` as VendorScorecardSort);
  };

  if (!has('procurement')) return <NotInPlan titleKey="vendor_scorecard.title" isAdmin={isAdmin} />;
  if (!allowed) return <NoAccess titleKey="vendor_scorecard.title" />;
  return (
    <ListPage
      testId="vendor-scorecards"
      header={
        <PageHeader
          title={t('vendor_scorecard.title')}
          count={total == null ? undefined : String(total)}
          description={t('vendor_scorecard.help')}
          testId="vendor-scorecards-header"
          extra={
            <PeriodSwitch value={period} onChange={setPeriod} testId="vendor-scorecards-period" />
          }
        />
      }
      filters={
        <FilterBar
          testId="vendor-scorecards-filters"
          search={
            <Input.Search
              allowClear
              aria-label={t('vendor_scorecard.vendor')}
              placeholder={t('vendor_scorecard.vendor')}
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
              }}
              data-testid="vendor-scorecards-search"
            />
          }
          view={
            <Flex align="center" gap={8}>
              <Switch
                checked={includeInactive}
                onChange={setIncludeInactive}
                aria-label={t('vendor_scorecard.include_inactive')}
                data-testid="vendor-scorecards-inactive"
              />
              <Typography.Text>{t('vendor_scorecard.include_inactive')}</Typography.Text>
            </Flex>
          }
        />
      }
    >
      <div
        role="region"
        aria-label={t('vendor_scorecard.title')}
        tabIndex={0}
        style={{ overflowX: 'auto' }}
      >
        <Table<VendorScorecardRow>
          rowKey="vendor_id"
          data-testid="vendor-scorecards-table"
          loading={list.isPending && list.fetchStatus === 'fetching'}
          dataSource={rows}
          pagination={false}
          onChange={onChange}
          showSorterTooltip={false}
          locale={{ emptyText: loadedEmpty(list.isPending, t('vendor_scorecard.empty')) }}
          columns={[
            {
              key: 'name',
              title: t('vendor_scorecard.vendor'),
              sorter: true,
              sortOrder: order('name'),
              render: (_, row) => (
                <Flex gap={8} align="center" wrap>
                  <Link to={`/assets/vendors/${row.vendor_id}?tab=scorecard`}>
                    <bdi>{row.vendor_name}</bdi>
                  </Link>
                  {!row.is_active && (
                    <ToneTag tone="default">{t('vendor_scorecard.inactive')}</ToneTag>
                  )}
                </Flex>
              ),
            },
            {
              key: 'on_time_pct',
              title: t('vendor_scorecard.on_time'),
              sorter: true,
              sortOrder: order('on_time_pct'),
              render: (_, row) =>
                row.scorecard === null ? (
                  <NotComputed />
                ) : (
                  <ToCard vendorId={row.vendor_id}>
                    <PercentTag
                      value={row.scorecard.on_time_pct}
                      tone={row.scorecard.on_time_tone}
                      testId="vendor-scorecards-on-time"
                    />
                  </ToCard>
                ),
            },
            {
              key: 'sla_pct',
              title: t('vendor_scorecard.sla'),
              sorter: true,
              sortOrder: order('sla_pct'),
              render: (_, row) =>
                row.scorecard === null ? (
                  <NotComputed />
                ) : (
                  <ToCard vendorId={row.vendor_id}>
                    <PercentTag
                      value={row.scorecard.sla_pct}
                      tone={row.scorecard.sla_tone}
                      testId="vendor-scorecards-sla"
                    />
                  </ToCard>
                ),
            },
            {
              key: 'spend',
              title: t('vendor_scorecard.spend'),
              align: 'end',
              // Never sorted without the cost right: the order would tell the amounts (D-164).
              sorter: costs,
              sortOrder: costs ? order('spend') : null,
              render: (_, row) =>
                row.scorecard === null ? (
                  <NotComputed />
                ) : (
                  <ToCard vendorId={row.vendor_id}>
                    <SpendText card={row.scorecard} testId="vendor-scorecards-spend" />
                  </ToCard>
                ),
            },
            {
              key: 'incidents_total',
              title: t('vendor_scorecard.incidents_short'),
              align: 'end',
              sorter: true,
              sortOrder: order('incidents_total'),
              render: (_, row) =>
                row.scorecard === null ? (
                  <NotComputed />
                ) : (
                  <ToCard vendorId={row.vendor_id}>
                    <CountText
                      value={row.scorecard.incidents_total}
                      testId="vendor-scorecards-incidents"
                    />
                  </ToCard>
                ),
            },
          ]}
        />
      </div>
      {list.hasNextPage && (
        <Flex justify="center">
          <Button onClick={() => void list.fetchNextPage()} loading={list.isFetchingNextPage}>
            {t('vendor_scorecard.more')}
          </Button>
        </Flex>
      )}
    </ListPage>
  );
}

/** D-229: a measure on the list opens the vendor's scorecard (its records are one more click). */
function ToCard({ vendorId, children }: { vendorId: string; children: ReactNode }) {
  return (
    <Link to={`/assets/vendors/${vendorId}?tab=scorecard`} style={{ color: 'inherit' }}>
      {children}
    </Link>
  );
}

function NotComputed() {
  const t = useLabel();
  return (
    <Typography.Text type="secondary" title={t('vendor_scorecard.not_computed_help')}>
      {t('vendor_scorecard.not_computed')}
    </Typography.Text>
  );
}
