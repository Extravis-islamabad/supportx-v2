import { Flex, List, Tag, Typography } from 'antd';

import type { GoodsReceived, PurchaseOrderLine } from '@supportx/api-client';
import { useLabel } from '@supportx/ui';

/**
 * What a delivery made, per line: licences (their IDs and seats), assets (tags, else serials),
 * stock, or "counted as received; no record made" for a line that makes no record. It never
 * implies a record that wasn't made (the coordinator, 12-17). Shared by the Receive goods dialog
 * (WP-065 B3-2) and the phone receiving page (Annexure B item 22).
 */
export function ReceivedLines({
  received,
  orderLines,
}: {
  received: GoodsReceived;
  orderLines: readonly PurchaseOrderLine[];
}) {
  const t = useLabel();
  return (
    <List
      dataSource={received.lines}
      renderItem={(line) => {
        const item = orderLines.find((l) => l.id === line.line_id);
        return (
          <List.Item data-testid="purchase-order-receive-result-line">
            <Flex vertical gap={4} style={{ width: '100%' }}>
              <Typography.Text strong>
                <bdi>{item?.item_text}</bdi> × {line.quantity}
              </Typography.Text>
              <Typography.Text
                type={line.made === 'counted' ? 'secondary' : undefined}
                data-testid="purchase-order-receive-made"
              >
                {t(`receipt_line_made.${line.made}`)}
              </Typography.Text>
              {line.assets.length > 0 && (
                <Flex gap={8} wrap>
                  {line.assets.map((asset) => (
                    <Tag key={asset.id} data-testid="purchase-order-receive-asset">
                      <bdi>{asset.tag ?? asset.serial ?? t('purchase_order.receive.untagged')}</bdi>
                    </Tag>
                  ))}
                </Flex>
              )}
              {line.stock.length > 0 && (
                <Typography.Text type="secondary" data-testid="purchase-order-receive-stock">
                  {t('purchase_order.receive.stock_added', {
                    count: line.stock.reduce((sum, s) => sum + Number(s.quantity), 0),
                  })}
                </Typography.Text>
              )}
              {line.licences.length > 0 && (
                <Flex gap={8} wrap>
                  {line.licences.map((licence) => (
                    <Tag key={licence.id} data-testid="purchase-order-receive-licence">
                      <bdi>{licence.display_id}</bdi> ·{' '}
                      {t('purchase_order.receive.seats', { count: licence.quantity })}
                    </Tag>
                  ))}
                </Flex>
              )}
            </Flex>
          </List.Item>
        );
      }}
    />
  );
}
