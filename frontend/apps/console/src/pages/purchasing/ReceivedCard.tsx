import { useQueryClient } from '@tanstack/react-query';
import { Flex, Tag, Typography } from 'antd';
import { Link } from 'react-router';

import {
  licenceKeys,
  receiptsKey,
  useGoodsReceipts,
  useSoftwareLicences,
  type PurchaseOrder,
} from '@supportx/api-client';
import { useRecordChannel, useTenantChannel } from '@supportx/realtime';
import { useAccess, useDateTime, useLabel } from '@supportx/ui';
import { SectionTitle } from './SectionTitle';

/**
 * What came in against the order (WP-065; demo step 5, the coordinator's option 2): its receipts,
 * and the licences made from it, so the asset manager follows PO → RCV-n → licence from the order
 * itself, not only from the receiver's result dialog.
 *
 * - Receipts: lane B's `GET …/receipts` (purchase_orders.view). Live: a receipt changes the order
 *   (`procurement.purchase_order.changed` on its record channel, lane B), which refetches them.
 * - Licences: the licences list filtered by this order (software.view; the card leaves them out
 *   for a reader without it). Each opens the licence through #1019's deep link. Live on the
 *   tenant's `assets.software_changed`.
 * - Assets per receipt are not shown: a stored receipt keeps no record of what it made (lane B's
 *   after-demo list).
 */
export function ReceivedCard({ order }: { order: PurchaseOrder }) {
  const t = useLabel();
  const dates = useDateTime();
  const { can } = useAccess();
  const queryClient = useQueryClient();
  const seesSoftware = can('software.view');
  const receipts = useGoodsReceipts(order.id);
  const licences = useSoftwareLicences({ purchaseOrderId: order.id }, seesSoftware);
  // The api-client's own key (lane B's export), so this refresh always hits the receipts query.
  const receiptsOf = receiptsKey(order.id);
  useRecordChannel(
    'purchase_order',
    order.id,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched it
      void queryClient.invalidateQueries({ queryKey: receiptsOf });
    },
    { covers: [receiptsOf] },
  );
  useTenantChannel(
    (message) => {
      if (message.covered === true) return;
      if (message.type === 'assets.software_changed') {
        void queryClient.invalidateQueries({ queryKey: licenceKeys.all });
      }
    },
    { covers: [licenceKeys.all] },
  );
  const rows = receipts.data ?? [];
  const made = licences.data?.pages.flatMap((page) => page.items) ?? [];
  if (rows.length === 0) return null; // nothing received yet: no empty card on a new order
  return (
    // A section of the record's main card (QA-1222-3): a title and plain rows, no nested card and
    // no list indent, so the receipts line up with "Licences from this order".
    <Flex vertical gap={8} data-testid="purchase-order-received">
      <SectionTitle>{t('purchase_order.section.received')}</SectionTitle>
      <Flex vertical gap={4}>
        {rows.map((receipt) => (
          <Flex key={receipt.id} gap={8} wrap align="baseline" data-testid="purchase-order-receipt">
            <Typography.Text>
              <bdi>{receipt.display_id}</bdi>
            </Typography.Text>
            <Typography.Text type="secondary">{dates.format(receipt.received_at)}</Typography.Text>
            {/* Who took it in (lane B's received_by_name: a name only, no users.view needed).
                Null when the person is gone, unnamed or their name is withheld: left out. */}
            {receipt.received_by_name ? (
              <Typography.Text type="secondary" data-testid="purchase-order-receipt-by">
                <bdi>{receipt.received_by_name}</bdi>
              </Typography.Text>
            ) : null}
          </Flex>
        ))}
      </Flex>
      {seesSoftware && made.length > 0 && (
        <Flex vertical gap={6} data-testid="purchase-order-received-licences">
          <Typography.Text type="secondary">
            {t('purchase_order.received.licences')}
          </Typography.Text>
          <Flex gap={8} wrap>
            {made.map((licence) => (
              <Tag key={licence.id} data-testid="purchase-order-received-licence">
                <Link to={`/software?tab=licences&order=${order.id}&licence=${licence.id}`}>
                  <bdi>{licence.display_id}</bdi>
                </Link>{' '}
                · {t('purchase_order.receive.seats', { count: licence.quantity ?? 0 })}
              </Tag>
            ))}
          </Flex>
        </Flex>
      )}
    </Flex>
  );
}
