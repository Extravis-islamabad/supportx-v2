import { DeleteOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons';
import {
  Alert,
  App,
  Button,
  Flex,
  Form,
  Input,
  InputNumber,
  Modal,
  Progress,
  Select,
  Table,
  Tooltip,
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
  ToneTag,
  WriteButton,
  lengthLimit,
  loadedEmpty,
  reportError,
  useAccess,
  useAppearance,
  useLabel,
} from '@supportx/ui';

import { LineProductPicker } from './LineProductPicker';
import { formatMoney, lineKindTone, PICKER_RIGHT } from './look';

const KINDS: readonly PurchaseOrderLineKind[] = ['asset', 'consumable', 'software', 'service'];

interface LineDraft {
  kind: PurchaseOrderLineKind;
  item_text: string;
  quantity: number;
  unit_cost?: number | null;
  product_id?: string | null; // VMQA-62 (A): the catalogue product, so receiving makes records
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
            {
              key: 'item',
              title: t('purchase_order.column.item'),
              // Haider 12-27: a line that will make nothing when received says so on the order
              // itself, before it is marked as ordered (not only in the receive dialog).
              render: (_, line) => (
                <Flex gap={8} align="center" wrap>
                  <bdi>{line.item_text}</bdi>
                  {!line.makes_records && PICKER_RIGHT[line.kind] !== undefined && (
                    <Tooltip title={t(`purchase_order.line.no_product.${line.kind}`)}>
                      <span>
                        <ToneTag
                          tone="warning"
                          testId={`purchase-order-line-no-product-${line.id}`}
                        >
                          {t('purchase_order.line.no_product_tag')}
                        </ToneTag>
                      </span>
                    </Tooltip>
                  )}
                </Flex>
              ),
            },
            {
              key: 'kind',
              title: t('purchase_order.column.type'),
              // VMQA-61 (4): the type as a chip, as on the other record lists.
              render: (_, line) => (
                <ToneTag
                  tone={lineKindTone(line.kind)}
                  testId={`purchase-order-line-kind-${line.id}`}
                >
                  {t(`purchase_order_line_kind.${line.kind}`)}
                </ToneTag>
              ),
            },
            {
              key: 'quantity',
              title: t('purchase_order.column.quantity'),
              align: 'end',
              render: (_, line) => new Intl.NumberFormat(locale).format(line.quantity),
            },
            ...(costs
              ? [
                  {
                    key: 'unit_cost',
                    title: t('purchase_order.column.unit_price'),
                    align: 'end' as const,
                    render: (_: unknown, line: PurchaseOrderLine) => (
                      <bdi dir="ltr" style={{ whiteSpace: 'nowrap' }}>
                        {money(line.unit_cost) ?? t('purchase_order.no_price')}
                      </bdi>
                    ),
                  },
                  {
                    key: 'line_total',
                    title: t('purchase_order.column.line_total'),
                    align: 'end' as const,
                    render: (_: unknown, line: PurchaseOrderLine) => (
                      <bdi dir="ltr" style={{ whiteSpace: 'nowrap' }}>
                        {money(line.line_total)}
                      </bdi>
                    ),
                  },
                ]
              : []),
            {
              key: 'received',
              title: t('purchase_order.column.received'),
              align: 'end',
              // VMQA-61 (4): "2 of 6" with a small bar under it, green once all are in.
              render: (_, line) => {
                const share =
                  line.quantity > 0
                    ? Math.round((100 * line.received_quantity) / line.quantity)
                    : 0;
                return (
                  <Flex vertical align="end" gap={2}>
                    <span
                      style={{ whiteSpace: 'nowrap' }}
                      data-testid="purchase-order-line-received"
                    >
                      {t('purchase_order.received_of', {
                        received: new Intl.NumberFormat(locale).format(line.received_quantity),
                        quantity: new Intl.NumberFormat(locale).format(line.quantity),
                      })}
                    </span>
                    <Progress
                      aria-hidden // the words above say it; the bar only shows it
                      percent={Math.min(share, 100)}
                      showInfo={false}
                      size="small"
                      status={share >= 100 ? 'success' : 'normal'}
                      style={{ width: 72, margin: 0, lineHeight: 1 }}
                      data-testid="purchase-order-line-received-bar"
                    />
                  </Flex>
                );
              },
            },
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
  const { can } = useAccess();
  const [form] = Form.useForm<LineDraft>();
  const change = usePurchaseOrderLine(order.id);
  // Undefined until the form mounts (the watch's own type says otherwise).
  const watched = Form.useWatch('kind', form) as PurchaseOrderLineKind | undefined;
  const kind = watched ?? line?.kind ?? 'asset';
  const product = Form.useWatch('product_id', form);
  const right = PICKER_RIGHT[kind];
  const picking = right !== undefined && can(right);
  const initial: LineDraft =
    line === undefined
      ? { kind: 'asset', item_text: '', quantity: 1, unit_cost: null, product_id: null }
      : {
          kind: line.kind,
          item_text: line.item_text,
          quantity: line.quantity,
          unit_cost: line.unit_cost == null ? null : Number(line.unit_cost),
          product_id: line.product_id,
        };
  const save = (draft: LineDraft) => {
    // A price is sent only by someone who may set prices (D-164: else the server refuses it).
    const body = {
      kind: draft.kind,
      item_text: draft.item_text.trim(),
      quantity: draft.quantity,
      // Sent as chosen, or null: a service line names no product (the type was changed).
      product_id: PICKER_RIGHT[draft.kind] === undefined ? null : (draft.product_id ?? null),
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
              onChange={() => {
                form.setFieldValue('product_id', null); // another type's product never stays
              }}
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
        {picking && (
          <Form.Item
            name="product_id"
            label={t('purchase_order.line.product')}
            extra={t('purchase_order.line.product_help')}
          >
            <LineProductPicker
              kind={kind}
              value={product}
              current={
                line?.product_id != null && line.kind === kind
                  ? { id: line.product_id, name: line.item_text }
                  : undefined
              }
              onChange={(picked) => {
                form.setFieldValue('product_id', picked?.id ?? null);
                // The product's name fills an empty item; a typed one is kept.
                if (
                  picked !== null &&
                  String(form.getFieldValue('item_text') ?? '').trim() === ''
                ) {
                  form.setFieldValue('item_text', picked.name);
                }
              }}
            />
          </Form.Item>
        )}
        {picking && (product === null || product === undefined) && (
          <Alert
            type="warning"
            showIcon
            message={t(`purchase_order.line.no_product.${kind}`)}
            style={{ marginBottom: 16 }}
            data-testid="purchase-order-line-no-product"
          />
        )}
      </Form>
    </Modal>
  );
}
