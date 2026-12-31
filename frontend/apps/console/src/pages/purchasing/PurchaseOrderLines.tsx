import { DeleteOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons';
import {
  App,
  Button,
  Flex,
  Form,
  Grid,
  Input,
  InputNumber,
  Modal,
  Select,
  Table,
  Typography,
} from 'antd';
import { useState } from 'react';

import {
  ApiError,
  usePurchaseOrderLine,
  type PurchaseOrder,
  type PurchaseOrderLine,
  type PurchaseOrderLineKind,
} from '@supportx/api-client';
import {
  WriteButton,
  lengthLimit,
  loadedEmpty,
  reportError,
  useAccess,
  useAppearance,
  useLabel,
} from '@supportx/ui';

import { formatMoney } from './look';

const KINDS: readonly PurchaseOrderLineKind[] = ['asset', 'consumable', 'software', 'service'];

interface LineDraft {
  kind: PurchaseOrderLineKind;
  item_text: string;
  quantity: number;
  unit_cost?: number | null;
}

/**
 * An order's lines (mock 09's Items): type, quantity, unit price, line total and "x of y"
 * received. A draft's lines are added, changed and removed here, each under the order's
 * version. Prices show, and may be set, only with purchase_orders.view_costs (D-164).
 */
export function PurchaseOrderLines({
  order,
  editable,
}: {
  order: PurchaseOrder;
  editable: boolean;
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  const { modal } = App.useApp();
  const { can } = useAccess();
  const costs = order.total !== undefined;
  const change = usePurchaseOrderLine(order.id);
  const [open, setOpen] = useState<PurchaseOrderLine | 'new' | null>(null);
  const lines = order.lines ?? [];
  const money = (amount: string | null | undefined) => formatMoney(locale, order.currency, amount);
  // QA-1222-7: on a phone each line is one stacked cell (item, type, prices, received) rather
  // than six columns squeezing the item to a word a line and pushing the prices off screen.
  const phone = Grid.useBreakpoint().sm === false;
  const number = (n: number) => new Intl.NumberFormat(locale).format(n);
  const kind = (line: PurchaseOrderLine) => t(`purchase_order_line_kind.${line.kind}`);
  const unitPrice = (line: PurchaseOrderLine) => (
    <bdi dir="ltr" style={{ whiteSpace: 'nowrap' }}>
      {money(line.unit_cost) ?? t('purchase_order.no_price')}
    </bdi>
  );
  const lineTotal = (line: PurchaseOrderLine) => (
    <bdi dir="ltr" style={{ whiteSpace: 'nowrap' }}>
      {money(line.line_total)}
    </bdi>
  );
  const received = (line: PurchaseOrderLine) => (
    <span style={{ whiteSpace: 'nowrap' }} data-testid="purchase-order-line-received">
      {t('purchase_order.received_of', {
        received: number(line.received_quantity),
        quantity: number(line.quantity),
      })}
    </span>
  );
  return (
    <>
      <div
        role="region"
        aria-label={t('purchase_order.section.items')}
        tabIndex={0}
        style={{ overflowX: 'auto' }}
      >
        <Table<PurchaseOrderLine>
          rowKey="id"
          data-testid="purchase-order-lines"
          dataSource={lines}
          pagination={false}
          locale={{ emptyText: loadedEmpty(false, t('purchase_order.no_lines')) }}
          columns={[
            ...(phone
              ? [
                  {
                    key: 'item',
                    title: t('purchase_order.column.item'),
                    render: (_: unknown, line: PurchaseOrderLine) => (
                      <Flex vertical gap={2} data-testid="purchase-order-line-stacked">
                        <bdi>{line.item_text}</bdi>
                        <Typography.Text type="secondary">{kind(line)}</Typography.Text>
                        {costs && (
                          <>
                            <Pair label={t('purchase_order.column.unit_price')}>
                              {unitPrice(line)}
                            </Pair>
                            <Pair label={t('purchase_order.column.line_total')}>
                              {lineTotal(line)}
                            </Pair>
                          </>
                        )}
                        <Pair label={t('purchase_order.column.received')}>{received(line)}</Pair>
                      </Flex>
                    ),
                  },
                ]
              : [
                  {
                    key: 'item',
                    title: t('purchase_order.column.item'),
                    // QA-1222-7: never squeezed to a word a line by the number columns
                    width: 200,
                    render: (_: unknown, line: PurchaseOrderLine) => <bdi>{line.item_text}</bdi>,
                  },
                  {
                    key: 'kind',
                    title: t('purchase_order.column.type'),
                    render: (_: unknown, line: PurchaseOrderLine) => kind(line),
                  },
                  {
                    key: 'quantity',
                    title: t('purchase_order.column.quantity'),
                    align: 'end' as const,
                    render: (_: unknown, line: PurchaseOrderLine) => number(line.quantity),
                  },
                  ...(costs
                    ? [
                        {
                          key: 'unit_cost',
                          title: t('purchase_order.column.unit_price'),
                          align: 'end' as const,
                          render: (_: unknown, line: PurchaseOrderLine) => unitPrice(line),
                        },
                        {
                          key: 'line_total',
                          title: t('purchase_order.column.line_total'),
                          align: 'end' as const,
                          render: (_: unknown, line: PurchaseOrderLine) => lineTotal(line),
                        },
                      ]
                    : []),
                  {
                    key: 'received',
                    title: t('purchase_order.column.received'),
                    align: 'end' as const,
                    render: (_: unknown, line: PurchaseOrderLine) => received(line),
                  },
                ]),
            ...(editable
              ? [
                  {
                    key: 'edit',
                    width: 1,
                    render: (_: unknown, line: PurchaseOrderLine) => (
                      <Flex gap={4}>
                        <Button
                          type="text"
                          icon={<EditOutlined />}
                          aria-label={t('purchase_order.line.edit', { item: line.item_text })}
                          onClick={() => {
                            setOpen(line);
                          }}
                          data-testid="purchase-order-line-edit"
                        />
                        <Button
                          type="text"
                          danger
                          icon={<DeleteOutlined />}
                          aria-label={t('purchase_order.line.remove', { item: line.item_text })}
                          onClick={() => {
                            modal.confirm({
                              title: t('purchase_order.line.remove_confirm', {
                                item: line.item_text,
                              }),
                              okText: t('purchase_order.line.remove_ok'),
                              okButtonProps: { danger: true },
                              cancelText: t('actions.cancel'),
                              onOk: () =>
                                change
                                  .mutateAsync({
                                    op: 'remove',
                                    lineId: line.id,
                                    version: order.version,
                                  })
                                  .catch(reportError),
                            });
                          }}
                          data-testid="purchase-order-line-remove"
                        />
                      </Flex>
                    ),
                  },
                ]
              : []),
          ]}
        />
      </div>
      {editable && (
        <Flex style={{ padding: 12 }}>
          <WriteButton
            icon={<PlusOutlined />}
            onClick={() => {
              setOpen('new');
            }}
            data-testid="purchase-order-line-add"
          >
            {t('purchase_order.line.add')}
          </WriteButton>
        </Flex>
      )}
      {open !== null && (
        <LineDialog
          order={order}
          line={open === 'new' ? undefined : open}
          prices={can('purchase_orders.view_costs')}
          onClose={() => {
            setOpen(null);
          }}
        />
      )}
    </>
  );
}

/** A label and its value on one line of a stacked (phone) row. */
function Pair({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <Flex gap={8} justify="space-between" wrap>
      <Typography.Text type="secondary">{label}</Typography.Text>
      {children}
    </Flex>
  );
}

function LineDialog({
  order,
  line,
  prices,
  onClose,
}: {
  order: PurchaseOrder;
  line?: PurchaseOrderLine;
  prices: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const [form] = Form.useForm<LineDraft>();
  const change = usePurchaseOrderLine(order.id);
  const initial: LineDraft =
    line === undefined
      ? { kind: 'asset', item_text: '', quantity: 1, unit_cost: null }
      : {
          kind: line.kind,
          item_text: line.item_text,
          quantity: line.quantity,
          unit_cost: line.unit_cost == null ? null : Number(line.unit_cost),
        };
  const save = (draft: LineDraft) => {
    // A price is sent only by someone who may set prices (D-164: else the server refuses it).
    const body = {
      kind: draft.kind,
      item_text: draft.item_text.trim(),
      quantity: draft.quantity,
      ...(prices ? { unit_cost: draft.unit_cost == null ? null : String(draft.unit_cost) } : {}),
    };
    const sent =
      line === undefined
        ? change.mutateAsync({ op: 'add', body, version: order.version })
        : change.mutateAsync({ op: 'change', lineId: line.id, body, version: order.version });
    sent.then(onClose).catch((error: unknown) => {
      if (error instanceof ApiError && error.fieldErrors.length > 0) {
        form.setFields(
          error.fieldErrors.map((f) => ({
            name: f.field.replace(/^body\./, '') as keyof LineDraft,
            errors: [t(f.message_key, f.params)],
          })),
        );
        return;
      }
      reportError(error);
    });
  };
  return (
    <Modal
      open
      title={t(line === undefined ? 'purchase_order.line.add' : 'purchase_order.line.edit_title')}
      okText={t('actions.save')}
      cancelText={t('actions.cancel')}
      confirmLoading={change.isPending}
      onOk={() => {
        form.submit();
      }}
      onCancel={onClose}
      destroyOnHidden
      data-testid="purchase-order-line-dialog"
      okButtonProps={{ 'data-testid': 'purchase-order-line-save' }}
    >
      <Form<LineDraft> form={form} layout="vertical" initialValues={initial} onFinish={save}>
        <Form.Item
          name="item_text"
          label={t('purchase_order.column.item')}
          rules={[{ required: true, whitespace: true }]}
        >
          <Input count={lengthLimit(300)} data-testid="purchase-order-line-item" />
        </Form.Item>
        <Flex gap={12} wrap>
          <Form.Item
            name="kind"
            label={t('purchase_order.column.type')}
            style={{ flex: '1 1 180px' }}
          >
            <Select
              data-testid="purchase-order-line-kind"
              options={KINDS.map((k) => ({ value: k, label: t(`purchase_order_line_kind.${k}`) }))}
            />
          </Form.Item>
          <Form.Item
            name="quantity"
            label={t('purchase_order.column.quantity')}
            rules={[{ required: true }]}
            style={{ flex: '1 1 120px' }}
          >
            <InputNumber
              min={1}
              max={1_000_000}
              precision={0}
              style={{ width: '100%' }}
              data-testid="purchase-order-line-quantity"
            />
          </Form.Item>
          {prices && (
            <Form.Item
              name="unit_cost"
              label={t('purchase_order.unit_price_in', { currency: order.currency })}
              style={{ flex: '1 1 180px' }}
            >
              <InputNumber
                min={0}
                step={0.01}
                precision={2}
                style={{ width: '100%' }}
                data-testid="purchase-order-line-price"
              />
            </Form.Item>
          )}
        </Flex>
      </Form>
    </Modal>
  );
}
