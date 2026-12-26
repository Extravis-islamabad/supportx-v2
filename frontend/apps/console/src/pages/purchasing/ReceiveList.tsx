import { CalendarOutlined, EnvironmentOutlined, ShopOutlined } from '@ant-design/icons';
import { Alert, Button, Card, Empty, Flex, Spin, Typography, theme } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router';

import { ApiError } from '@supportx/api-client';
import {
  ChipValue,
  PageHeader,
  ScanField,
  SPACE,
  ToneTag,
  useDateTime,
  useLabel,
  usePageCrumbs,
} from '@supportx/ui';

import { statusTone } from './look';
import { useReceivableOrders, type ReceivableOrder } from './receiving';

const orderPath = (id: string) => `/purchasing/receive/${id}`;

// Typing filters once the keys pause: a handheld scanner types a whole number in a few
// milliseconds, so filtering per key would flicker and ask the server once per character
// (lane A's #1107 review). A scan (Enter) never waits.
export const FILTER_PAUSE_MS = 200;

/**
 * "To receive" (Annexure B item 22; desktop layout VMQA-67, Haider 12-25): the orders waiting for
 * goods as cards in the purchase order page's style, and ONE field that both finds and scans.
 * Typing filters by number or title as you type; a handheld scanner (keyboard wedge, the
 * coordinator 12-21) or the camera ends a scan with Enter, and when the number names exactly one
 * order it opens at once. Full width on a desk, one column of thumb-sized cards on a phone. Live
 * through the adapter (rule c).
 */
export function ReceiveList() {
  const t = useLabel();
  const navigate = useNavigate();
  const [search, setSearch] = useState('');
  const [scanned, setScanned] = useState<string | null>(null);
  const pending = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(
    () => () => {
      clearTimeout(pending.current);
    },
    [],
  );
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
      <PageHeader title={t('nav.purchasing_receive')} testId="receive-header" />
      <div style={{ maxWidth: 560 }}>
        <ScanField
          label={t('purchase_order.receive_page.find')}
          placeholder={t('purchase_order.receive_page.find')}
          testId="receive-scan-order"
          keepAfterScan
          onType={(text) => {
            setScanned(null);
            clearTimeout(pending.current);
            pending.current = setTimeout(() => {
              setSearch(text);
            }, FILTER_PAUSE_MS);
          }}
          onScan={(code) => {
            clearTimeout(pending.current); // the scan decides now, not the last key's timer
            setSearch(code);
            setScanned(code);
          }}
        />
      </div>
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
        // As many 320 px columns as fit: four on a wide desk, one on a phone (390 px).
        <div
          role="list"
          data-testid="receive-orders"
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fill, minmax(min(320px, 100%), 1fr))',
            gap: SPACE.md,
          }}
        >
          {list.orders.map((order) => (
            <OrderCard key={order.id} order={order} />
          ))}
        </div>
      )}
      {list.hasMore && search.trim() === '' && (
        <Flex justify="center">
          <Button size="large" onClick={list.loadMore} loading={list.loadingMore}>
            {t('purchase_order.more')}
          </Button>
        </Flex>
      )}
    </>
  );
}

/** One order as the purchase order page shows it: number, status, title, vendor, where, when. */
function OrderCard({ order }: { order: ReceivableOrder }) {
  const t = useLabel();
  const dates = useDateTime();
  const { token } = theme.useToken();
  return (
    <Link
      to={orderPath(order.id)}
      role="listitem"
      style={{ color: 'inherit', display: 'block', height: '100%' }}
      data-testid="receive-order-card"
    >
      <Card hoverable size="small" style={{ height: '100%' }}>
        <Flex vertical gap={SPACE.xs}>
          <Flex justify="space-between" align="center" gap={SPACE.xs} wrap>
            <Typography.Text
              strong
              dir="ltr"
              style={{ color: token.colorLink }}
              data-testid="receive-order-number"
            >
              {order.display_id}
            </Typography.Text>
            <ToneTag tone={statusTone(order.status)} testId="receive-order-status">
              {t(`purchase_order_status.${order.status}`)}
            </ToneTag>
          </Flex>
          <Typography.Text strong>
            <bdi>{order.title}</bdi>
          </Typography.Text>
          <Flex vertical gap={SPACE.xxs}>
            {order.vendor !== null && (
              <ChipValue icon={<ShopOutlined />} testId="receive-order-vendor">
                {order.vendor}
              </ChipValue>
            )}
            {order.deliver_to !== null && (
              <ChipValue icon={<EnvironmentOutlined />} testId="receive-order-deliver-to">
                {t('purchase_order.receive_page.deliver_to', { site: order.deliver_to })}
              </ChipValue>
            )}
            {order.needed_by !== null && (
              <ChipValue icon={<CalendarOutlined />} testId="receive-order-needed-by">
                {t('purchase_order.receive_page.needed_by', {
                  date: dates.formatDay(order.needed_by),
                })}
              </ChipValue>
            )}
          </Flex>
          <Flex gap={SPACE.xs} align="center" wrap style={{ marginTop: SPACE.xxs }}>
            <ToneTag tone="info" testId="receive-order-open-lines">
              {t('purchase_order.receive_page.open_lines', { count: order.open_lines })}
            </ToneTag>
            <Typography.Text type="secondary" data-testid="receive-order-open-units">
              {t('purchase_order.receive_page.open_units', { count: order.open_units })}
            </Typography.Text>
          </Flex>
        </Flex>
      </Card>
    </Link>
  );
}
