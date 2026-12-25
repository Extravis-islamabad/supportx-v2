import { Alert } from 'antd';

import type { PurchaseOrderLine } from '@supportx/api-client';
import { useLabel } from '@supportx/ui';
/**
 * VMQA-62: said before Receive, not after. A line naming no catalogue product is counted only
 * (the server's `makes_records`): no asset or stock is made, and serials stay on the receipt.
 */
export function NoRecordsNote({
  line,
}: {
  line: { kind: PurchaseOrderLine['kind']; makes_records: boolean };
}) {
  const t = useLabel();
  if (line.makes_records || (line.kind !== 'asset' && line.kind !== 'consumable')) return null;
  return (
    <Alert
      type="warning"
      showIcon
      message={t(`purchase_order.receive.no_records.${line.kind}`)}
      data-testid="purchase-order-receive-no-records"
      style={{ padding: '4px 10px' }}
    />
  );
}
