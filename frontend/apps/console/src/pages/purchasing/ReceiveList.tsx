import { Alert, Button, Card, Empty, Flex, Input, Spin, Tag, Typography } from 'antd';
import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router';

import { ApiError } from '@supportx/api-client';
import { ScanField, useDateTime, useLabel, usePageCrumbs } from '@supportx/ui';

import { useReceivableOrders, type ReceivableOrder } from './receiving';

const orderPath = (id: string) => `/purchasing/receive/${id}`;

/**
 * "To receive" (Annexure B item 22): the orders waiting for goods as cards a thumb can hit, a
 * search by number or title, and a scan field for the number on the delivery note. A handheld
 * scanner (keyboard wedge, the coordinator 12-21) or the camera ends a scan with Enter: when the
 * number names exactly one order, it opens at once. Live through the adapter (rule c).
 */
export function ReceiveList() {
  const t = useLabel();
  const navigate = useNavigate();
  const [search, setSearch] = useState('');
  const [scanned, setScanned] = useState<string | null>(null);
  const list = useReceivableOrders(search);
  usePageCrumbs([{ label: t('nav.purchasing_receive') }]);

  // A scan waits until every page is in, then opens its order if exactly one matches: the
  // number exactly, else the only order the search leaves. Derived, not stored: typing or a new
  // scan replaces it.
  const { settled, orders } = list;
  let pick: ReceivableOrder | undefined;
  if (scanned !== null && settled) {
    const code = scanned.toLocaleLowerCase();
    const exact = orders.filter((o) => o.display_id.toLocaleLowerCase() === code);
    pick = exact.length === 1 ? exact[0] : orders.length === 1 ? orders[0] : undefined;
  }
  const missing = scanned !== null && settled && orders.length === 0 ? scanned : null;
  const pickId = pick?.id;
  useEffect(() => {
    if (pickId !== undefined) void navigate(orderPath(pickId));
  }, [pickId, navigate]);

  return (
    <>
      <Typography.Title level={3} style={{ margin: 0 }}>
        {t('nav.purchasing_receive')}
      </Typography.Title>
      <ScanField
        label={t('purchase_order.receive_page.scan_order')}
        testId="receive-scan-order"
        onScan={(code) => {
          setSearch(code);
          setScanned(code);
        }}
      />
      <Input.Search
        allowClear
        size="large"
        aria-label={t('purchase_order.receive_page.search')}
        placeholder={t('purchase_order.receive_page.search')}
        value={search}
        onChange={(event) => {
          setScanned(null);
          setSearch(event.target.value);
        }}
        data-testid="receive-search"
      />
      {missing !== null && (
        <Alert
          type="warning"
          showIcon
          message={t('purchase_order.receive_page.no_match', { code: missing })}
          data-testid="receive-scan-missing"
        />
      )}
      {list.error instanceof ApiError && (
        <Alert type="error" showIcon message={t(list.error.messageKey, list.error.params)} />
      )}
      {list.isPending && list.error === null ? (
        <Flex justify="center" style={{ paddingBlock: 24 }}>
          <Spin />
        </Flex>
      ) : list.orders.length === 0 && list.error === null ? (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={t('purchase_order.receive_page.empty')}
          data-testid="receive-empty"
        />
      ) : (
        <Flex vertical gap={12} role="list" data-testid="receive-orders">
          {list.orders.map((order) => (
            <OrderCard key={order.id} order={order} />
          ))}
        </Flex>
      )}
      {list.hasMore && search.trim() === '' && (
        <Button size="large" block onClick={list.loadMore} loading={list.loadingMore}>
          {t('purchase_order.more')}
        </Button>
      )}
    </>
  );
}

function OrderCard({ order }: { order: ReceivableOrder }) {
  const t = useLabel();
  const dates = useDateTime();
  return (
    <Link
      to={orderPath(order.id)}
      role="listitem"
      style={{ color: 'inherit', display: 'block' }}
      data-testid="receive-order-card"
    >
      <Card hoverable size="small">
        <Flex vertical gap={4}>
          <Flex justify="space-between" align="center" gap={8} wrap>
            <strong dir="ltr" data-testid="receive-order-number">
              {order.display_id}
            </strong>
            {order.open_lines !== null && (
              <Tag>{t('purchase_order.receive_page.open_lines', { count: order.open_lines })}</Tag>
            )}
          </Flex>
          <Typography.Text strong>
            <bdi>{order.title}</bdi>
          </Typography.Text>
          {order.vendor !== null && (
            <Typography.Text type="secondary">
              <bdi>{order.vendor}</bdi>
            </Typography.Text>
          )}
          {order.needed_by !== null && (
            <Typography.Text type="secondary">
              {t('purchase_order.receive_page.needed_by', {
                date: dates.formatDay(order.needed_by),
              })}
            </Typography.Text>
          )}
        </Flex>
      </Card>
    </Link>
  );
}
