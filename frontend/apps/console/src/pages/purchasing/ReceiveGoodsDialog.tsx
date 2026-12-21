import {
  Alert,
  Button,
  Flex,
  Form,
  Input,
  InputNumber,
  List,
  Modal,
  Select,
  Tag,
  Typography,
} from 'antd';
import { useMemo, useState } from 'react';
import { Link } from 'react-router';

import {
  ApiError,
  useReceiveGoods,
  useUnits,
  type GoodsReceived,
  type PurchaseOrder,
  type PurchaseOrderLine,
} from '@supportx/api-client';
import { lengthLimit, reportError, useAccess, useLabel } from '@supportx/ui';

/**
 * Take one delivery in against an ordered purchase order (WP-065 B3-2; the API is B3-1's).
 *
 * Every line with something still to come, its quantity defaulting to what is open; serial
 * numbers for asset lines (one per row, at most one per unit); the site it was taken in at (the
 * order's delivery site by default; stock needs one); a note. One Idempotency-Key per opening of
 * the dialog, so a double click or a retry never takes the goods in twice.
 *
 * After saving, the dialog says per line what was made: licences (their IDs), assets, stock, or
 * "counted as received; no record made" for a line that makes no record (a service, or a
 * line naming no catalogue product). It never
 * implies a record that wasn't made (the coordinator, 12-17).
 */

interface LineDraft {
  quantity: number | null;
  serials: string;
}

interface Draft {
  lines: Record<string, LineDraft>;
  site_id: string | null;
  note: string;
}

const open = (line: PurchaseOrderLine) => Math.max(line.quantity - line.received_quantity, 0);

export function ReceiveGoodsDialog({
  order,
  onClose,
}: {
  order: PurchaseOrder;
  onClose: () => void;
}) {
  const t = useLabel();
  const { can } = useAccess();
  const [form] = Form.useForm<Draft>();
  const receive = useReceiveGoods(order.id);
  const sites = useUnits('sites');
  const [key] = useState(() => crypto.randomUUID());
  const [done, setDone] = useState<GoodsReceived | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const orderLines = useMemo(() => order.lines ?? [], [order.lines]);
  const waiting = useMemo(() => orderLines.filter((l) => open(l) > 0), [orderLines]);
  const initial: Draft = {
    lines: Object.fromEntries(waiting.map((l) => [l.id, { quantity: open(l), serials: '' }])),
    site_id: order.deliver_site_id ?? null,
    note: '',
  };

  const save = (draft: Draft) => {
    setProblem(null);
    const sent = waiting
      .map((l) => ({ line: l, value: draft.lines[l.id] }))
      .filter(({ value }) => value !== undefined && (value.quantity ?? 0) > 0)
      .map(({ line, value }) => ({
        line_id: line.id,
        quantity: value?.quantity ?? 0,
        serials: (value?.serials ?? '')
          .split('\n')
          .map((s) => s.trim())
          .filter(Boolean),
      }));
    if (sent.length === 0) {
      setProblem(t('errors.field.receipt_no_lines'));
      return;
    }
    receive
      .mutateAsync({
        key,
        body: { lines: sent, site_id: draft.site_id ?? null, note: draft.note.trim() || null },
      })
      .then(setDone)
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.fieldErrors.length > 0) {
          // lines.N.<field> → this dialog's row for the N-th line sent.
          type FieldData = Parameters<typeof form.setFields>[0][number];
          form.setFields(
            error.fieldErrors.flatMap((f): FieldData[] => {
              const match = /^(?:body\.)?lines\.(\d+)\.(\w+)$/.exec(f.field);
              const row = match ? sent[Number(match[1])] : undefined;
              const message = [t(f.message_key, f.params)];
              if (row === undefined) {
                const name = f.field.replace(/^body\./, '');
                return name === 'site_id' || name === 'note'
                  ? [{ name, errors: message }]
                  : [{ name: 'note', errors: message }];
              }
              const field = match?.[2] === 'serials' ? 'serials' : 'quantity';
              return [{ name: ['lines', row.line_id, field], errors: message }];
            }),
          );
          return;
        }
        if (error instanceof ApiError) {
          setProblem(t(error.messageKey, error.params));
          return;
        }
        reportError(error);
      });
  };

  if (done !== null) {
    return (
      <Modal
        open
        title={t('purchase_order.receive.done_title', { receipt: done.receipt.display_id })}
        onCancel={onClose}
        footer={
          <Button type="primary" onClick={onClose} data-testid="purchase-order-receive-close">
            {t('actions.close')}
          </Button>
        }
        data-testid="purchase-order-receive-result"
      >
        <List
          dataSource={done.lines}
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
                          {/* A link only for a reader who may open the asset; text otherwise. */}
                          {can('assets.view') ? (
                            <Link to={`/assets/${asset.id}`} onClick={onClose}>
                              <bdi>
                                {asset.tag ?? asset.serial ?? t('purchase_order.receive.untagged')}
                              </bdi>
                            </Link>
                          ) : (
                            <bdi>
                              {asset.tag ?? asset.serial ?? t('purchase_order.receive.untagged')}
                            </bdi>
                          )}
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
                          {/* Demo step 5: one click to the licence, its order filter and dialog
                              (#1019), for a reader who may open it; a receiver without
                              software.view sees the ID as text, never a no-access page. */}
                          {can('software.view') ? (
                            <Link
                              to={`/software?tab=licences&order=${order.id}&licence=${licence.id}`}
                              onClick={onClose}
                            >
                              <bdi>{licence.display_id}</bdi>
                            </Link>
                          ) : (
                            <bdi>{licence.display_id}</bdi>
                          )}{' '}
                          · {t('purchase_order.receive.seats', { count: licence.quantity })}
                        </Tag>
                      ))}
                    </Flex>
                  )}
                </Flex>
              </List.Item>
            );
          }}
        />
      </Modal>
    );
  }

  return (
    <Modal
      open
      width={720}
      title={t('purchase_order.receive.title', { order: order.display_id })}
      okText={t('purchase_order.receive.ok')}
      cancelText={t('actions.cancel')}
      confirmLoading={receive.isPending}
      onOk={() => {
        form.submit();
      }}
      onCancel={onClose}
      destroyOnHidden
      data-testid="purchase-order-receive-dialog"
      okButtonProps={{ 'data-testid': 'purchase-order-receive-save' }}
    >
      {problem !== null && (
        <Alert type="error" showIcon message={problem} style={{ marginBottom: 12 }} />
      )}
      <Form<Draft> form={form} layout="vertical" initialValues={initial} onFinish={save}>
        {waiting.map((line) => (
          <Flex
            key={line.id}
            vertical
            gap={4}
            style={{ marginBottom: 12 }}
            data-testid="purchase-order-receive-line"
          >
            <Flex gap={8} align="center" wrap>
              <Typography.Text strong>
                <bdi>{line.item_text}</bdi>
              </Typography.Text>
              <Tag>{t(`purchase_order_line_kind.${line.kind}`)}</Tag>
              <Typography.Text type="secondary">
                {t('purchase_order.receive.open', {
                  open: open(line),
                  ordered: line.quantity,
                })}
              </Typography.Text>
            </Flex>
            <Flex gap={12} wrap>
              <Form.Item
                name={['lines', line.id, 'quantity']}
                label={t('purchase_order.receive.quantity')}
                style={{ flex: '0 1 160px', marginBottom: 0 }}
              >
                <InputNumber
                  min={0}
                  max={open(line)}
                  precision={0}
                  style={{ width: '100%' }}
                  data-testid="purchase-order-receive-quantity"
                />
              </Form.Item>
              {line.kind === 'asset' && (
                <Form.Item
                  name={['lines', line.id, 'serials']}
                  label={t('purchase_order.receive.serials')}
                  extra={t('purchase_order.receive.serials_help')}
                  style={{ flex: '1 1 260px', marginBottom: 0 }}
                >
                  <Input.TextArea rows={2} data-testid="purchase-order-receive-serials" />
                </Form.Item>
              )}
            </Flex>
          </Flex>
        ))}
        <Flex gap={12} wrap>
          <Form.Item
            name="site_id"
            label={t('purchase_order.receive.site')}
            style={{ flex: '1 1 220px' }}
          >
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              data-testid="purchase-order-receive-site"
              options={(sites.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
            />
          </Form.Item>
          <Form.Item
            name="note"
            label={t('purchase_order.receive.note')}
            style={{ flex: '1 1 260px' }}
          >
            <Input count={lengthLimit(2000)} data-testid="purchase-order-receive-note" />
          </Form.Item>
        </Flex>
      </Form>
    </Modal>
  );
}
