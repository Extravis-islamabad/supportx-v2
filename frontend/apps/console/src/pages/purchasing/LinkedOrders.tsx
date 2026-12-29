import { useQueryClient } from '@tanstack/react-query';
import { Button, Card, Flex, Table } from 'antd';
import { useMemo } from 'react';
import { Link } from 'react-router';

import { queryKeys, usePurchaseOrders, type PurchaseOrder } from '@supportx/api-client';
import { refreshList, useListChannel } from '@supportx/realtime';
import { ToneTag, loadedEmpty, useAccess, useAppearance, useLabel } from '@supportx/ui';

import { formatMoney, statusTone } from './look';

/**
 * The purchase orders of a vendor or raised against a contract, from their pages (bid items 21
 * and 37, QA-BID-004): ID, title, status and, with the cost right, the total (D-164); each opens
 * the order. Live on the orders list channel. The caller shows it only with purchase_orders.view.
 */
export function LinkedOrders({
  vendorId,
  contractId,
  testId,
}: {
  vendorId?: string;
  contractId?: string;
  testId: string;
}) {
  const t = useLabel();
  const { can } = useAccess();
  const { locale } = useAppearance();
  const costs = can('purchase_orders.view_costs');
  const list = usePurchaseOrders({ view: 'all', vendorId, contractId, limit: 20 });
  const queryClient = useQueryClient();
  useListChannel(
    'purchase_orders',
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched the list
      refreshList(queryClient, [...queryKeys.purchaseOrders.all, 'list']);
    },
    { covers: [[...queryKeys.purchaseOrders.all, 'list']] },
  );
  const rows = useMemo(() => list.data?.pages.flatMap((p) => p.items) ?? [], [list.data]);
  return (
    <Card size="small" title={t('purchase_order.linked_title')} data-testid={testId}>
      <Table<PurchaseOrder>
        rowKey="id"
        size="small"
        pagination={false}
        loading={list.isPending}
        dataSource={rows}
        locale={{ emptyText: loadedEmpty(list.isPending, t('purchase_order.linked_none')) }}
        columns={[
          {
            key: 'id',
            title: t('purchase_order.field.display_id'),
            render: (_, row) => (
              <Link to={`/purchasing/orders/${row.id}`}>
                <strong dir="ltr" style={{ whiteSpace: 'nowrap' }}>
                  {row.display_id}
                </strong>
              </Link>
            ),
          },
          {
            key: 'title',
            title: t('purchase_order.field.title'),
            render: (_, row) => <bdi>{row.title}</bdi>,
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
      {list.hasNextPage && (
        <Flex justify="center">
          <Button onClick={() => void list.fetchNextPage()} loading={list.isFetchingNextPage}>
            {t('purchase_order.linked_more')}
          </Button>
        </Flex>
      )}
    </Card>
  );
}
