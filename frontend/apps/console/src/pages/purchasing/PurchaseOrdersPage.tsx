import { useQueryClient } from '@tanstack/react-query';
import { Button, Flex, Input, Select, Table, Tag } from 'antd';
import { useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';

import {
  queryKeys,
  usePurchaseOrders,
  useVendor,
  type PurchaseOrder,
  type PurchaseOrderView,
} from '@supportx/api-client';
import { refreshList, refreshRecord, useListChannel } from '@supportx/realtime';
import {
  FilterBar,
  ListPage,
  NoAccess,
  NotInPlan,
  PageHeader,
  ToneTag,
  WriteButton,
  loadedEmpty,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
  useLicence,
} from '@supportx/ui';

import { SEARCH_DELAY_MS, useDebounced } from '../../useDebounced';
import { formatMoney, refName, statusTone } from './look';

const VIEWS: readonly PurchaseOrderView[] = [
  'open',
  'waiting_for_approval',
  'to_receive',
  'mine',
  'closed',
  'all',
  'trash',
];

/**
 * Purchase orders (WP-065 B1; PUR-005): the built-in views and a title search, live through the
 * `purchase_orders` list channel (rule c). The total shows only to readers holding
 * purchase_orders.view_costs (D-164: the server leaves it out for everyone else).
 */
export function PurchaseOrdersPage() {
  const t = useLabel();
  const navigate = useNavigate();
  const { locale } = useAppearance();
  const dates = useDateTime();
  const { can } = useAccess();
  const { has, isAdmin } = useLicence();
  const allowed = can('purchase_orders.view');
  const costs = can('purchase_orders.view_costs');
  const [view, setView] = useState<PurchaseOrderView>('open');
  const [search, setSearch] = useState('');
  const text = useDebounced(search.trim(), SEARCH_DELAY_MS);
  const trash = view === 'trash';
  // B8 (D-229): a scorecard's measure opens the list filtered to its vendor (`?vendor=`).
  const [params, setParams] = useSearchParams();
  const vendorId = params.get('vendor') ?? undefined;
  const vendor = useVendor(can('vendors.view') ? vendorId : undefined);
  const list = usePurchaseOrders({ view, search: text, vendorId }, allowed);
  const queryClient = useQueryClient();
  useListChannel(
    allowed ? 'purchase_orders' : null,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched the list
      refreshList(queryClient, [...queryKeys.purchaseOrders.all, 'list']);
      for (const id of message.ids) {
        refreshRecord(queryClient, queryKeys.purchaseOrders.detail(id, false), message);
      }
    },
    { covers: [[...queryKeys.purchaseOrders.all, 'list']] },
  );
  const rows = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);
  const total =
    list.data === undefined
      ? undefined
      : (list.data.pages[0]?.estimated_total ?? (list.hasNextPage ? undefined : rows.length));
  const open = (row: PurchaseOrder) => `/purchasing/orders/${row.id}`;

  if (!has('procurement')) return <NotInPlan titleKey="nav.purchasing" isAdmin={isAdmin} />;
  if (!allowed) return <NoAccess titleKey="nav.purchasing" />;
  return (
    <ListPage
      testId="purchase-orders-list"
      header={
        <PageHeader
          title={t('nav.purchasing')}
          count={total == null ? undefined : String(total)}
          testId="purchase-orders-header"
          extra={
            <Flex gap={8} wrap>
              {can('vendors.view') && (
                <Button
                  onClick={() => void navigate('/purchasing/scorecards')}
                  data-testid="purchase-orders-scorecards"
                >
                  {t('vendor_scorecard.open')}
                </Button>
              )}
              {can('purchase_orders.configure') && (
                <Button
                  onClick={() => void navigate('/purchasing/settings')}
                  data-testid="purchase-orders-numbers"
                >
                  {t('purchase_order.numbers.title')}
                </Button>
              )}
              {can('purchase_orders.configure') && (
                <Button
                  onClick={() => void navigate('/purchasing/approval-limits')}
                  data-testid="purchase-orders-limits"
                >
                  {t('purchase_order.limits.title')}
                </Button>
              )}
              {can('purchase_orders.create') && (
                <WriteButton
                  type="primary"
                  onClick={() => void navigate('/purchasing/orders/new')}
                  data-testid="purchase-orders-new"
                >
                  {t('purchase_order.action.new')}
                </WriteButton>
              )}
            </Flex>
          }
        />
      }
      filters={
        <FilterBar
          testId="purchase-orders-filters"
          view={
            <Select<PurchaseOrderView>
              aria-label={t('purchase_order.view')}
              value={view}
              onChange={setView}
              style={{ minWidth: 220 }}
              options={VIEWS.filter((v) => v !== 'trash' || can('purchase_orders.delete')).map(
                (v) => ({ value: v, label: t(`purchase_order_view.${v}`) }),
              )}
              data-testid="purchase-orders-view"
            />
          }
          search={
            <Input.Search
              allowClear
              aria-label={t('purchase_order.field.title')}
              placeholder={t('purchase_order.field.title')}
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
              }}
              data-testid="purchase-orders-search"
            />
          }
          quick={
            vendorId === undefined ? undefined : (
              <Tag
                closable
                onClose={() => {
                  setParams((current) => {
                    const next = new URLSearchParams(current);
                    next.delete('vendor');
                    return next;
                  });
                }}
                data-testid="purchase-orders-vendor-filter"
              >
                {vendor.data?.name === undefined
                  ? t('purchase_order.filter.one_vendor')
                  : t('purchase_order.filter.vendor', { name: vendor.data.name })}
              </Tag>
            )
          }
        />
      }
    >
      <div
        role="region"
        aria-label={t('nav.purchasing')}
        tabIndex={0}
        style={{ overflowX: 'auto' }}
      >
        <Table<PurchaseOrder>
          rowKey="id"
          data-testid="purchase-orders-table"
          loading={list.isPending && list.fetchStatus === 'fetching'}
          dataSource={rows}
          pagination={false}
          locale={{ emptyText: loadedEmpty(list.isPending, t('purchase_order.empty')) }}
          onRow={(row) => ({
            onClick: () => {
              if (!trash) void navigate(open(row));
            },
            style: { cursor: trash ? undefined : 'pointer' },
          })}
          columns={[
            {
              key: 'id',
              title: t('purchase_order.field.display_id'),
              width: 1,
              render: (_, row) => {
                const id = (
                  <strong dir="ltr" style={{ whiteSpace: 'nowrap' }}>
                    {row.display_id}
                  </strong>
                );
                return trash ? (
                  id
                ) : (
                  <Link
                    to={open(row)}
                    style={{ color: 'inherit' }}
                    onClick={(event) => {
                      event.stopPropagation(); // the row's own click would navigate again
                    }}
                  >
                    {id}
                  </Link>
                );
              },
            },
            {
              key: 'title',
              title: t('purchase_order.field.title'),
              render: (_, row) => <bdi>{row.title}</bdi>,
            },
            {
              key: 'vendor',
              title: t('purchase_order.field.vendor_id'),
              render: (_, row) => <bdi>{refName(t, row, row.vendor_id)}</bdi>,
            },
            {
              key: 'status',
              title: t('purchase_order.field.status'),
              render: (_, row) => (
                <ToneTag tone={statusTone(row.status)}>
                  {t(`purchase_order_status.${row.status}`)}
                </ToneTag>
              ),
            },
            {
              key: 'needed_by',
              title: t('purchase_order.field.needed_by'),
              render: (_, row) => (
                <span style={{ whiteSpace: 'nowrap' }}>
                  {row.needed_by === null ? '' : dates.formatDay(row.needed_by)}
                </span>
              ),
            },
            ...(costs
              ? [
                  {
                    key: 'total',
                    title: t('purchase_order.field.total'),
                    align: 'end' as const,
                    render: (_: unknown, row: PurchaseOrder) => (
                      <bdi dir="ltr" style={{ whiteSpace: 'nowrap' }}>
                        {formatMoney(locale, row.currency, row.total)}
                      </bdi>
                    ),
                  },
                ]
              : []),
          ]}
        />
      </div>
      {list.hasNextPage && (
        <Flex justify="center">
          <Button onClick={() => void list.fetchNextPage()} loading={list.isFetchingNextPage}>
            {t('purchase_order.more')}
          </Button>
        </Flex>
      )}
    </ListPage>
  );
}
