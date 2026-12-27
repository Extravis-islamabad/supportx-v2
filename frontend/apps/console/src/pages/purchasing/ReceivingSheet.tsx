import { PrinterOutlined } from '@ant-design/icons';
import { Button, Flex, Result, Skeleton, Table, Typography } from 'antd';
import { useParams } from 'react-router';

import { useReceivingCodes } from '@supportx/api-client';
import { NoAccess, NotInPlan, useAccess, useDateTime, useLabel, useLicence } from '@supportx/ui';

import { useReceivableOrder } from './receiving';

/**
 * Annexure B item 22 (4b): a purchase order's receiving sheet. The storekeeper prints it and, at
 * the dock, scans its QR code or barcode on the phone receiving page, which opens the order.
 *
 * Only what the receive-only read returns to this person (lane B's condition: print never shows
 * more than the screen, so no price or cost), and the codes as images, never markup. Printing
 * hides the app's chrome (the `@media print` rules below); right to left mirrors like any page.
 */
export function ReceivingSheet() {
  const t = useLabel();
  const { id } = useParams();
  const { has, isAdmin } = useLicence();
  const { can } = useAccess();
  const allowed = has('procurement') && can('purchase_orders.receive');
  const order = useReceivableOrder(allowed ? id : undefined);
  const codes = useReceivingCodes(allowed ? id : undefined);
  const dates = useDateTime();
  if (!has('procurement')) return <NotInPlan titleKey="nav.purchasing_receive" isAdmin={isAdmin} />;
  if (!can('purchase_orders.receive')) return <NoAccess titleKey="nav.purchasing_receive" />;
  if (order.isPending || codes.isPending) return <Skeleton active />;
  if (order.data === undefined || codes.data === undefined) {
    return (
      <Result
        status="404"
        title={t('purchase_order.receive_page.not_receivable')}
        data-testid="receiving-sheet-missing"
      />
    );
  }
  const po = order.data;
  const lines = po.lines.filter((line) => line.open > 0);
  return (
    <Flex vertical gap={16} className="receiving-sheet" data-testid="receiving-sheet">
      <style>{`
        @media print {
          body * { visibility: hidden; }
          .receiving-sheet, .receiving-sheet * { visibility: visible; }
          .receiving-sheet { position: absolute; inset: 0; padding: 12mm; }
          .receiving-sheet-actions { display: none !important; }
        }
      `}</style>
      <Flex justify="space-between" align="center" className="receiving-sheet-actions">
        <Typography.Title level={4} style={{ margin: 0 }}>
          {t('purchase_order.receiving_sheet.title')}
        </Typography.Title>
        <Button
          type="primary"
          icon={<PrinterOutlined />}
          onClick={() => {
            window.print();
          }}
          data-testid="receiving-sheet-print"
        >
          {t('purchase_order.receiving_sheet.print')}
        </Button>
      </Flex>
      <Flex gap={24} wrap align="center">
        <img
          src={codes.data.qr}
          alt={t('purchase_order.receiving_sheet.qr_alt', { number: codes.data.number })}
          style={{ width: 140, height: 140 }}
          data-testid="receiving-sheet-qr"
        />
        <Flex vertical gap={8}>
          <Typography.Title level={2} style={{ margin: 0 }}>
            <bdi dir="ltr" data-testid="receiving-sheet-number">
              {codes.data.number}
            </bdi>
          </Typography.Title>
          <img
            src={codes.data.code128}
            alt={t('purchase_order.receiving_sheet.barcode_alt', { number: codes.data.number })}
            style={{ width: 260, height: 64 }}
            data-testid="receiving-sheet-barcode"
          />
        </Flex>
      </Flex>
      <Typography.Text strong>
        <bdi dir="auto">{po.title}</bdi>
      </Typography.Text>
      <Flex vertical gap={4}>
        <Typography.Text>
          {t('purchase_order.receiving_sheet.vendor')}: <bdi dir="auto">{po.vendor_name}</bdi>
        </Typography.Text>
        {po.deliver_site_name != null && (
          <Typography.Text>
            {t('purchase_order.receiving_sheet.deliver_to')}:{' '}
            <bdi dir="auto">{po.deliver_site_name}</bdi>
          </Typography.Text>
        )}
        {po.needed_by != null && (
          <Typography.Text>
            {t('purchase_order.receive_page.needed_by', { date: dates.formatDay(po.needed_by) })}
          </Typography.Text>
        )}
      </Flex>
      <Table
        size="small"
        pagination={false}
        rowKey="id"
        dataSource={lines}
        data-testid="receiving-sheet-lines"
        columns={[
          {
            key: 'item',
            title: t('purchase_order.receiving_sheet.item'),
            render: (_: unknown, line: (typeof lines)[number]) => (
              <bdi dir="auto">{line.item_text}</bdi>
            ),
          },
          {
            key: 'open',
            title: t('purchase_order.receiving_sheet.to_receive'),
            align: 'end',
            render: (_: unknown, line: (typeof lines)[number]) => line.open,
          },
          {
            key: 'tick',
            title: t('purchase_order.receiving_sheet.received'),
            align: 'end',
            // An empty box to write in at the dock.
            render: () => <span style={{ display: 'inline-block', width: 48 }} />,
          },
        ]}
      />
      <Typography.Text type="secondary">
        {t('purchase_order.receiving_sheet.how_to')}
      </Typography.Text>
    </Flex>
  );
}
