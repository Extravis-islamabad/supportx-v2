import { DeleteOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import {
  App,
  Button,
  Checkbox,
  DatePicker,
  Flex,
  Form,
  Input,
  InputNumber,
  Modal,
  Typography,
} from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useState } from 'react';

import {
  ApiError,
  invoicesKey,
  queryKeys,
  usePurchaseInvoice,
  usePurchaseInvoices,
  useRecordFiles,
  type PurchaseInvoice,
  type PurchaseOrder,
} from '@supportx/api-client';
import { useRecordChannel } from '@supportx/realtime';
import {
  Attachments,
  EmptyText,
  ToneTag,
  WriteButton,
  lengthLimit,
  reportError,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
  type Tone,
} from '@supportx/ui';

import { formatMoney } from './look';
import { SectionTitle } from './SectionTitle';

// Invoices are money (D-164): the section exists only for readers holding the cost right, as the
// server answers 404 without it (lane B's B5; rights interim until Haider's 24 Dec answer).
const READ = ['purchase_orders.view', 'purchase_orders.view_costs'];
const WRITE = [...READ, 'purchase_orders.edit'];
const INVOICEABLE = new Set(['partly_received', 'received', 'invoice_received', 'closed']);
const DAY = 'YYYY-MM-DD';

const MATCH_TONES: Record<PurchaseInvoice['match_state'], Tone> = {
  matched: 'success',
  flagged: 'warning',
  accepted: 'info',
  disputed: 'error',
};

/**
 * A purchase order's invoices and the three-way match (WP-065 B5; PUR-011, PUR-012): each
 * invoice with its match (matched, or flagged with the reasons, then accepted or disputed by a
 * person with a reason), its files, and what is invoiced and not yet invoiced. A titled section
 * of the record's main card (QA-1222-3). Live: an invoice change moves the order, whose channel
 * refetches the invoices.
 */
export function InvoicesSection({ order }: { order: PurchaseOrder }) {
  const { can } = useAccess();
  if (!READ.every((p) => can(p))) return null;
  if (!INVOICEABLE.has(order.status)) return null; // nothing to bill before goods arrive
  return <Invoices order={order} manage={WRITE.every((p) => can(p))} />;
}

type Dialog =
  | { kind: 'edit'; invoice?: PurchaseInvoice }
  | { kind: 'decide'; invoice: PurchaseInvoice; accept: boolean };

function Invoices({ order, manage }: { order: PurchaseOrder; manage: boolean }) {
  const t = useLabel();
  const dates = useDateTime();
  const { locale } = useAppearance();
  const { can } = useAccess();
  const { modal } = App.useApp();
  const queryClient = useQueryClient();
  const key = invoicesKey(order.id);
  const found = usePurchaseInvoices(order.id);
  const files = useRecordFiles('purchase_order', order.id);
  const change = usePurchaseInvoice(order.id);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const filesKey = queryKeys.files.record('purchase_order', order.id);
  useRecordChannel(
    'purchase_order',
    order.id,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched them
      void queryClient.invalidateQueries({ queryKey: key });
      if (message.type === 'files.changed')
        void queryClient.invalidateQueries({ queryKey: filesKey });
    },
    { covers: [key, filesKey] },
  );
  const money = (amount: string) => formatMoney(locale, order.currency, amount);
  const data = found.data;
  const invoices = data?.invoices ?? [];
  const refreshFiles = () => {
    void queryClient.invalidateQueries({ queryKey: filesKey });
  };
  return (
    <Flex vertical gap={8} data-testid="purchase-order-invoices">
      <SectionTitle
        extra={
          manage && (
            <WriteButton
              icon={<PlusOutlined />}
              onClick={() => {
                setDialog({ kind: 'edit' });
              }}
              data-testid="purchase-order-invoice-add"
            >
              {t('purchase_order.invoice.add')}
            </WriteButton>
          )
        }
      >
        {t('purchase_order.section.invoices')}
      </SectionTitle>
      {data !== undefined && (
        <Flex gap={16} wrap data-testid="purchase-order-invoiced">
          <Typography.Text type="secondary">
            {t('purchase_order.invoiced')} <bdi dir="ltr">{money(data.invoiced_total)}</bdi>
          </Typography.Text>
          <Typography.Text type="secondary">
            {t('purchase_order.outstanding')} <bdi dir="ltr">{money(data.outstanding)}</bdi>
          </Typography.Text>
        </Flex>
      )}
      {found.isSuccess && invoices.length === 0 && (
        <EmptyText>{t('purchase_order.invoice.none')}</EmptyText>
      )}
      {invoices.map((invoice) => (
        <Flex
          key={invoice.id}
          vertical
          gap={4}
          data-testid="purchase-order-invoice"
          style={{ borderTop: '1px solid var(--ant-color-split)', paddingTop: 8 }}
        >
          <Flex gap={8} wrap align="center" justify="space-between">
            <Flex gap={8} wrap align="center">
              <Typography.Text strong>
                <bdi>{invoice.number}</bdi>
              </Typography.Text>
              <bdi dir="ltr">{money(invoice.amount)}</bdi>
              <span data-testid="invoice-match-state">
                <ToneTag tone={MATCH_TONES[invoice.match_state]}>
                  {t(`invoice_match_state.${invoice.match_state}`)}
                </ToneTag>
              </span>
            </Flex>
            <Flex gap={4} wrap>
              {invoice.may_accept && (
                <Button
                  size="small"
                  onClick={() => {
                    setDialog({ kind: 'decide', invoice, accept: true });
                  }}
                  data-testid="purchase-order-invoice-accept"
                >
                  {t('purchase_order.invoice.accept')}
                </Button>
              )}
              {invoice.may_dispute && (
                <Button
                  size="small"
                  danger
                  onClick={() => {
                    setDialog({ kind: 'decide', invoice, accept: false });
                  }}
                  data-testid="purchase-order-invoice-dispute"
                >
                  {t('purchase_order.invoice.dispute')}
                </Button>
              )}
              {manage && (
                <>
                  <Button
                    type="text"
                    size="small"
                    icon={<EditOutlined />}
                    aria-label={t('purchase_order.invoice.edit', { number: invoice.number })}
                    onClick={() => {
                      setDialog({ kind: 'edit', invoice });
                    }}
                    data-testid="purchase-order-invoice-edit"
                  />
                  <Button
                    type="text"
                    size="small"
                    danger
                    icon={<DeleteOutlined />}
                    aria-label={t('purchase_order.invoice.remove', { number: invoice.number })}
                    onClick={() => {
                      modal.confirm({
                        title: t('purchase_order.invoice.remove_confirm', {
                          number: invoice.number,
                        }),
                        okText: t('purchase_order.invoice.remove_ok'),
                        okButtonProps: { danger: true },
                        cancelText: t('actions.cancel'),
                        onOk: () =>
                          change
                            .mutateAsync({
                              op: 'remove',
                              invoiceId: invoice.id,
                              version: order.version,
                            })
                            .catch(reportError),
                      });
                    }}
                    data-testid="purchase-order-invoice-remove"
                  />
                </>
              )}
            </Flex>
          </Flex>
          {invoice.match_reasons.length > 0 && (
            <Flex gap={8} wrap data-testid="invoice-match-reasons">
              {invoice.match_reasons.map((reason) => (
                <Typography.Text key={reason} type="warning">
                  {t(`invoice_match_reason.${reason}`)}
                </Typography.Text>
              ))}
            </Flex>
          )}
          <Flex gap={12} wrap>
            <Typography.Text type="secondary">
              {t('purchase_order.invoice.received_on')} {dates.formatDay(invoice.received_on)}
            </Typography.Text>
            {invoice.due_on !== null && (
              <Typography.Text type="secondary">
                {t('purchase_order.invoice.due_on')} {dates.formatDay(invoice.due_on)}
              </Typography.Text>
            )}
            {invoice.reminded_on !== null && (
              <Typography.Text type="secondary">
                {t('purchase_order.invoice.reminder_sent', {
                  date: dates.formatDay(invoice.reminded_on),
                })}
              </Typography.Text>
            )}
            {invoice.created_by_name && (
              <Typography.Text type="secondary">
                {t('purchase_order.invoice.entered_by', { name: invoice.created_by_name })}
              </Typography.Text>
            )}
          </Flex>
          {invoice.decided_at !== null && (
            <Typography.Text data-testid="invoice-decision">
              {t('purchase_order.invoice.decided', {
                state: t(`invoice_match_state.${invoice.match_state}`),
                name: invoice.decided_by_name ?? t('layout.restricted_hidden'),
                date: dates.format(invoice.decided_at),
                reason: invoice.decision_reason ?? '',
              })}
            </Typography.Text>
          )}
          {invoice.match_state === 'flagged' &&
            !invoice.may_accept &&
            can('purchase_orders.match_invoices') && (
              <Typography.Text type="secondary">
                {t('purchase_order.invoice.self_accept_hint')}
              </Typography.Text>
            )}
          {invoice.comments && (
            <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', margin: 0 }}>
              <bdi>{invoice.comments}</bdi>
            </Typography.Paragraph>
          )}
          <Attachments
            compact
            files={(files.data ?? []).filter(
              (f) => f.owner_type === 'purchase_invoice' && f.owner_id === invoice.id,
            )}
            target={manage ? { ownerType: 'purchase_invoice', ownerId: invoice.id } : null}
            onStored={refreshFiles}
            onRemoved={refreshFiles}
            canRemove={manage}
            canRescan={can('files.manage')}
            testId="purchase-order-invoice-files"
          />
        </Flex>
      ))}
      {dialog?.kind === 'edit' && (
        <InvoiceDialog
          order={order}
          invoice={dialog.invoice}
          onClose={() => {
            setDialog(null);
          }}
        />
      )}
      {dialog?.kind === 'decide' && (
        <DecisionDialog
          order={order}
          invoice={dialog.invoice}
          accept={dialog.accept}
          onClose={() => {
            setDialog(null);
          }}
        />
      )}
    </Flex>
  );
}

interface LineDraft {
  include: boolean;
  quantity: number;
  unit_cost: number;
}

interface InvoiceDraft {
  number: string;
  received_on: Dayjs;
  due_on: Dayjs | null;
  amount: number;
  comments: string;
  remind: boolean;
  lines: Record<string, LineDraft>;
}

function fieldName(field: string): (string | number)[] {
  // body.lines.0.quantity → the form's lines.<order line id>.quantity is not known from the
  // index here, so line problems show on the dialog as a whole (reportError) instead.
  return field.replace(/^body\./, '').split('.');
}

/** Enter or change an invoice: prefilled from what was received at the order's prices. */
function InvoiceDialog({
  order,
  invoice,
  onClose,
}: {
  order: PurchaseOrder;
  invoice?: PurchaseInvoice;
  onClose: () => void;
}) {
  const t = useLabel();
  const [form] = Form.useForm<InvoiceDraft>();
  const change = usePurchaseInvoice(order.id);
  const [key] = useState(() => crypto.randomUUID());
  const billed = new Map((invoice?.lines ?? []).map((ln) => [ln.line_id, ln]));
  const lines = order.lines ?? [];
  const initial: InvoiceDraft = {
    number: invoice?.number ?? '',
    received_on: invoice ? dayjs(invoice.received_on) : dayjs(),
    due_on: invoice?.due_on ? dayjs(invoice.due_on) : null,
    amount: Number(invoice?.amount ?? 0),
    comments: invoice?.comments ?? '',
    remind: invoice?.remind ?? false,
    lines: Object.fromEntries(
      lines.map((ln) => {
        const was = billed.get(ln.id);
        return [
          ln.id,
          {
            include: invoice ? was !== undefined : ln.received_quantity > 0,
            quantity: was?.quantity ?? Math.max(ln.received_quantity, 1),
            unit_cost: Number(was?.unit_cost ?? ln.unit_cost ?? 0),
          },
        ];
      }),
    ),
  };
  const save = (draft: InvoiceDraft) => {
    const body = {
      number: draft.number.trim(),
      received_on: draft.received_on.format(DAY),
      due_on: draft.due_on?.format(DAY) ?? null,
      amount: draft.amount.toFixed(2),
      comments: draft.comments.trim() || null,
      remind: draft.remind,
      lines: lines
        .filter((ln) => draft.lines[ln.id]?.include === true)
        .map((ln) => ({
          line_id: ln.id,
          quantity: draft.lines[ln.id]?.quantity ?? 1,
          unit_cost: (draft.lines[ln.id]?.unit_cost ?? 0).toFixed(2),
        })),
    };
    const sent =
      invoice === undefined
        ? change.mutateAsync({ op: 'add', body, key, version: order.version })
        : change.mutateAsync({
            op: 'change',
            invoiceId: invoice.id,
            body,
            version: order.version,
          });
    sent.then(onClose).catch((error: unknown) => {
      const header = new Set(['number', 'received_on', 'due_on', 'amount', 'comments', 'remind']);
      if (error instanceof ApiError && error.fieldErrors.length > 0) {
        const own = error.fieldErrors.filter((f) => header.has(fieldName(f.field)[0] as string));
        if (own.length === error.fieldErrors.length) {
          form.setFields(
            own.map((f) => ({
              name: fieldName(f.field) as [keyof InvoiceDraft],
              errors: [t(f.message_key, f.params)],
            })),
          );
          return;
        }
      }
      reportError(error);
    });
  };
  return (
    <Modal
      open
      title={
        invoice === undefined
          ? t('purchase_order.invoice.add')
          : t('purchase_order.invoice.edit', { number: invoice.number })
      }
      okText={t('purchase_order.invoice.save')}
      cancelText={t('actions.cancel')}
      confirmLoading={change.isPending}
      onOk={() => {
        form.submit();
      }}
      onCancel={onClose}
      destroyOnHidden
      width={640}
      data-testid="purchase-order-invoice-dialog"
      okButtonProps={{ 'data-testid': 'purchase-order-invoice-save' }}
    >
      <Form<InvoiceDraft> form={form} layout="vertical" initialValues={initial} onFinish={save}>
        <Flex gap={12} wrap>
          <Form.Item
            name="number"
            label={t('purchase_order.invoice.number')}
            rules={[{ required: true, whitespace: true }]}
            style={{ flex: '1 1 200px' }}
          >
            <Input count={lengthLimit(100)} data-testid="purchase-order-invoice-number" />
          </Form.Item>
          <Form.Item
            name="amount"
            label={t('purchase_order.invoice.amount_in', { currency: order.currency })}
            rules={[{ required: true }]}
            style={{ flex: '1 1 180px' }}
          >
            <InputNumber
              min={0}
              step={0.01}
              precision={2}
              style={{ width: '100%' }}
              data-testid="purchase-order-invoice-amount"
            />
          </Form.Item>
        </Flex>
        <Flex gap={12} wrap>
          <Form.Item
            name="received_on"
            label={t('purchase_order.invoice.received_on')}
            rules={[{ required: true }]}
            style={{ flex: '1 1 180px' }}
          >
            <DatePicker style={{ width: '100%' }} data-testid="purchase-order-invoice-received" />
          </Form.Item>
          <Form.Item
            name="due_on"
            label={t('purchase_order.invoice.due_on')}
            style={{ flex: '1 1 180px' }}
          >
            <DatePicker style={{ width: '100%' }} data-testid="purchase-order-invoice-due" />
          </Form.Item>
        </Flex>
        <Form.Item name="remind" valuePropName="checked">
          <Checkbox data-testid="purchase-order-invoice-remind">
            {t('purchase_order.invoice.remind')}
          </Checkbox>
        </Form.Item>
        <Typography.Text strong>{t('purchase_order.invoice.lines')}</Typography.Text>
        <Flex vertical gap={8} style={{ marginBlock: 8 }}>
          {lines.map((ln) => (
            <Flex
              key={ln.id}
              gap={12}
              wrap
              align="center"
              data-testid="purchase-order-invoice-line"
            >
              <Form.Item
                name={['lines', ln.id, 'include']}
                valuePropName="checked"
                style={{ flex: '1 1 220px', margin: 0 }}
              >
                <Checkbox
                  aria-label={t('purchase_order.invoice.line_include', { item: ln.item_text })}
                >
                  <bdi>{ln.item_text}</bdi>{' '}
                  <Typography.Text type="secondary">
                    {t('purchase_order.received_of', {
                      received: ln.received_quantity,
                      quantity: ln.quantity,
                    })}
                  </Typography.Text>
                </Checkbox>
              </Form.Item>
              <Form.Item
                name={['lines', ln.id, 'quantity']}
                aria-label={t('purchase_order.invoice.line_quantity')}
                style={{ flex: '0 1 110px', margin: 0 }}
              >
                <InputNumber
                  min={1}
                  max={1_000_000}
                  precision={0}
                  aria-label={t('purchase_order.invoice.line_quantity')}
                  style={{ width: '100%' }}
                />
              </Form.Item>
              <Form.Item
                name={['lines', ln.id, 'unit_cost']}
                style={{ flex: '0 1 150px', margin: 0 }}
              >
                <InputNumber
                  min={0}
                  step={0.01}
                  precision={2}
                  aria-label={t('purchase_order.invoice.line_unit_cost')}
                  style={{ width: '100%' }}
                />
              </Form.Item>
            </Flex>
          ))}
        </Flex>
        <Form.Item name="comments" label={t('purchase_order.invoice.comments')}>
          <Input.TextArea autoSize={{ minRows: 2, maxRows: 6 }} count={lengthLimit(2000)} />
        </Form.Item>
      </Form>
    </Modal>
  );
}

/** Accept or dispute a flagged invoice; the reason is kept with the name and the time (AC2). */
function DecisionDialog({
  order,
  invoice,
  accept,
  onClose,
}: {
  order: PurchaseOrder;
  invoice: PurchaseInvoice;
  accept: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const [form] = Form.useForm<{ reason: string }>();
  const change = usePurchaseInvoice(order.id);
  const decide = ({ reason }: { reason: string }) => {
    change
      .mutateAsync({
        op: accept ? 'accept' : 'dispute',
        invoiceId: invoice.id,
        reason: reason.trim(),
        version: order.version,
      })
      .then(onClose)
      .catch(reportError);
  };
  return (
    <Modal
      open
      title={t(
        accept ? 'purchase_order.invoice.accept_title' : 'purchase_order.invoice.dispute_title',
        { number: invoice.number },
      )}
      okText={t(accept ? 'purchase_order.invoice.accept' : 'purchase_order.invoice.dispute')}
      okButtonProps={{ danger: !accept, 'data-testid': 'purchase-order-invoice-decide' }}
      cancelText={t('actions.cancel')}
      confirmLoading={change.isPending}
      onOk={() => {
        form.submit();
      }}
      onCancel={onClose}
      destroyOnHidden
      data-testid="purchase-order-invoice-decision"
    >
      <Form form={form} layout="vertical" onFinish={decide}>
        <Form.Item
          name="reason"
          label={t('purchase_order.invoice.reason')}
          extra={t('purchase_order.invoice.reason_help')}
          rules={[{ required: true, whitespace: true }]}
        >
          <Input.TextArea
            autoSize={{ minRows: 2, maxRows: 6 }}
            count={lengthLimit(500)}
            data-testid="purchase-order-invoice-reason"
          />
        </Form.Item>
      </Form>
    </Modal>
  );
}
