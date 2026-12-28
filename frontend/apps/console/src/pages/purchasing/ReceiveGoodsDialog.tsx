import {
  Alert,
  Button,
  Flex,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Tag,
  Typography,
} from 'antd';
import { useMemo, useState } from 'react';

import { useUnits, type GoodsReceived, type PurchaseOrder } from '@supportx/api-client';
import { lengthLimit, reportError, useLabel } from '@supportx/ui';

import { NoRecordsNote } from './NoRecordsNote';
import { ReceivedLines } from './ReceivedLines';
import {
  buildReceipt,
  openQuantity as open,
  splitSerials,
  useReceiveDelivery,
  waitingLines,
} from './receiveDraft';

/**
 * Take one delivery in against an ordered purchase order (WP-065 B3-2; the API is B3-1's).
 *
 * Every line with something still to come, its quantity defaulting to what is open; serial
 * numbers for asset lines (one per row, at most one per unit); the site it was taken in at (the
 * order's delivery site by default; stock needs one); a note. One Idempotency-Key per opening of
 * the dialog, so a double click or a retry never takes the goods in twice. The draft (body, key,
 * `lines.N` errors) lives in receiveDraft.ts, shared with the phone receiving page.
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

export function ReceiveGoodsDialog({
  order,
  onClose,
}: {
  order: PurchaseOrder;
  onClose: () => void;
}) {
  const t = useLabel();
  const [form] = Form.useForm<Draft>();
  const receive = useReceiveDelivery(order.id);
  const sites = useUnits('sites');
  const [done, setDone] = useState<GoodsReceived | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const orderLines = useMemo(() => order.lines ?? [], [order.lines]);
  const waiting = useMemo(() => waitingLines(orderLines), [orderLines]);
  // Stock rises at a site, so a delivery that takes a consumable in needs one (the server's
  // receipt_site_required); otherwise the site is optional (Haider 12-27: say which). Only the
  // consumable lines received in THIS delivery count, as on the server (lane C's #1104 note):
  // an asset-only delivery from a mixed order never asks for a site.
  const typed = Form.useWatch('lines', form) as Draft['lines'] | undefined;
  // Before the form has values (its first render) a line counts as its open quantity, as the
  // form starts; a quantity the person cleared counts as nothing received (lane C's #1137 note).
  const received = (line: (typeof waiting)[number]): number =>
    typed === undefined ? open(line) : (typed[line.id]?.quantity ?? 0);
  const needsSite = waiting.some((line) => line.kind === 'consumable' && received(line) > 0);
  const initial: Draft = {
    lines: Object.fromEntries(waiting.map((l) => [l.id, { quantity: open(l), serials: '' }])),
    site_id: order.deliver_site_id ?? null,
    note: '',
  };

  const save = (draft: Draft) => {
    setProblem(null);
    const receipt = buildReceipt(
      waiting,
      (l) => {
        const value = draft.lines[l.id];
        return value && { quantity: value.quantity, serials: splitSerials(value.serials) };
      },
      { site_id: draft.site_id, note: draft.note },
    );
    if (receipt === null) {
      setProblem(t('errors.field.receipt_no_lines'));
      return;
    }
    void receive.send(receipt).then((outcome) => {
      switch (outcome.kind) {
        case 'received':
          setDone(outcome.received);
          return;
        case 'fields':
          // lines.N.<field> → this dialog's row for the N-th line sent.
          form.setFields(
            outcome.errors.map((f) => ({
              name: f.line_id === null ? f.field : ['lines', f.line_id, f.field],
              errors: [t(f.message_key, f.params)],
            })),
          );
          return;
        case 'problem':
          setProblem(t(outcome.error.messageKey, outcome.error.params));
          return;
        case 'failed':
          reportError(outcome.error);
      }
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
        <ReceivedLines
          received={done}
          orderLines={orderLines}
          orderId={order.id}
          onNavigate={onClose}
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
      confirmLoading={receive.pending}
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
            <NoRecordsNote line={line} />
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
            required={needsSite}
            rules={
              needsSite
                ? [{ required: true, message: t('purchase_order.receive.site_required') }]
                : []
            }
          >
            <Select
              allowClear
              showSearch
              placeholder={t('purchase_order.receive.site_placeholder')}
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
