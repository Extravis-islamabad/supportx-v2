import { Flex } from 'antd';
import { useParams } from 'react-router';

import { NoAccess, NotInPlan, useAccess, useLicence } from '@supportx/ui';

import { ReceiveList } from './ReceiveList';
import { ReceiveOrder } from './ReceiveOrder';

/**
 * Receive goods on a phone (Annexure B item 22: "receive by scanning a barcode or QR code"):
 * the orders waiting to be received, then one order's open lines with thumb-sized steppers and
 * scanned serials, then what the delivery made. A responsive page in the console's own shell, no
 * native app (Haider 12-21: air-gapped sites, no app stores). One narrow column at every width,
 * so a store-keeper's phone (390 px) and a tablet (768 px) read the same; logical CSS only (RTL).
 *
 * Who: purchase_orders.receive alone, under the procurement licence: the reads are lane B's
 * receive-only endpoints (WP-065 B3-3, receiving.ts), so no purchase_orders.view is needed.
 */
export function ReceivePage() {
  const { id } = useParams();
  const { can } = useAccess();
  const { has, isAdmin } = useLicence();
  if (!has('procurement')) return <NotInPlan titleKey="nav.purchasing_receive" isAdmin={isAdmin} />;
  if (!can('purchase_orders.receive')) return <NoAccess titleKey="nav.purchasing_receive" />;
  return (
    <Flex
      vertical
      gap={12}
      style={{ width: '100%', maxWidth: 640, marginInline: 'auto' }}
      data-testid="receive-page"
    >
      {id === undefined ? <ReceiveList /> : <ReceiveOrder key={id} id={id} />}
    </Flex>
  );
}
