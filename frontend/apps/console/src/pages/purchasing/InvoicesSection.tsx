import { DeleteOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import {
  App,
  Button,
  Checkbox,
  DatePicker,
  Flex,
  Form,
  Grid,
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
  type PurchaseOrderLine,
} from '@supportx/api-client';
import { useIsolate } from '@supportx/labels';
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

import { centsToAmount, expectedCents, groupedNumber, lineCents } from './invoiceFigures';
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
  quantity: number | null;
  unit_cost: number | null;
}

interface InvoiceDraft {
  number: string;
  received_on: Dayjs;
  due_on: Dayjs | null;
  /** The total as printed on the invoice, typed by the person: never prefilled (QA-1223-7). */
  amount: number | null;
  comments: string;
  remind: boolean;
  lines: Record<string, LineDraft>;
}

function fieldName(field: string): (string | number)[] {
  // body.lines.0.quantity → the form's lines.<order line id>.quantity is not known from the
  // index here, so line problems show on the dialog as a whole (reportError) instead.
  return field.replace(/^body\./, '').split('.');
}

/**
 * Enter or change an invoice: the lines prefilled from what was received at the order's prices;
 * the total typed from the paper, so the three-way match compares two figures rather than one
 * copied into the other (QA-1223-7).
 */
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
  const { locale } = useAppearance();
  const isolate = useIsolate();
  const phone = Grid.useBreakpoint().sm === false; // 390 px: each line stacked (QA-1223-8)
  const [form] = Form.useForm<InvoiceDraft>();
  const change = usePurchaseInvoice(order.id);
  const [key] = useState(() => crypto.randomUUID());
  const billed = new Map((invoice?.lines ?? []).map((ln) => [ln.line_id, ln]));
  const lines = order.lines ?? [];
  const initial: InvoiceDraft = {
    number: invoice?.number ?? '',
    received_on: invoice ? dayjs(invoice.received_on) : dayjs(),
    due_on: invoice?.due_on ? dayjs(invoice.due_on) : null,
    amount: invoice ? Number(invoice.amount) : null,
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
  const watchedLines = Form.useWatch('lines', form) as InvoiceDraft['lines'] | undefined;
  const watchedAmount = Form.useWatch('amount', form) as number | null | undefined;
  const draftLines = watchedLines ?? initial.lines;
  const ticked = lines.flatMap((ln) => {
    const draft = draftLines[ln.id];
    return draft?.include === true ? [draft] : [];
  });
  const expected = ticked.length > 0 ? expectedCents(ticked, order.tax_rate) : null;
  const printed =
    typeof watchedAmount === 'number' && Number.isFinite(watchedAmount)
      ? BigInt(Math.round(watchedAmount * 100))
      : null;
  const money = (cents: bigint) => formatMoney(locale, order.currency, centsToAmount(cents)) ?? '';
  const whole = groupedNumber(locale, 0);
  const cents = groupedNumber(locale, 2);
  const lineTotal = (lineId: string) => {
    const draft = draftLines[lineId];
    return money(lineCents({ quantity: draft?.quantity, unit_cost: draft?.unit_cost }));
  };
  const save = (draft: InvoiceDraft) => {
    const body = {
      number: draft.number.trim(),
      received_on: draft.received_on.format(DAY),
      due_on: draft.due_on?.format(DAY) ?? null,
      amount: (draft.amount ?? 0).toFixed(2),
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
  const quantityInput = (ln: PurchaseOrderLine) => (
    <InputNumber
      min={1}
      max={1_000_000}
      precision={0}
      formatter={whole.formatter}
      parser={whole.parser}
      aria-label={t('purchase_order.invoice.line_quantity_for', { item: ln.item_text })}
      style={{ width: '100%' }}
      data-testid="purchase-order-invoice-line-quantity"
    />
  );
  const unitCostInput = (ln: PurchaseOrderLine) => (
    <InputNumber
      min={0}
      step={0.01}
      precision={2}
      formatter={cents.formatter}
      parser={cents.parser}
      aria-label={t('purchase_order.invoice.line_unit_cost_for', { item: ln.item_text })}
      style={{ width: '100%' }}
      data-testid="purchase-order-invoice-line-unit-cost"
    />
  );
  const include = (ln: PurchaseOrderLine) => (
    <Form.Item
      name={['lines', ln.id, 'include']}
      valuePropName="checked"
      style={{ flex: '1 1 200px', margin: 0 }}
    >
      <Checkbox aria-label={t('purchase_order.invoice.line_include', { item: ln.item_text })}>
        <bdi>{ln.item_text}</bdi>{' '}
        <Typography.Text type="secondary">
          {t('purchase_order.received_of', {
            received: ln.received_quantity,
            quantity: ln.quantity,
          })}
        </Typography.Text>
      </Checkbox>
    </Form.Item>
  );
  const total = (ln: PurchaseOrderLine) => (
    <bdi dir="ltr" data-testid="purchase-order-invoice-line-total">
      {lineTotal(ln.id)}
    </bdi>
  );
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
      width={720}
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
            label={t('purchase_order.invoice.printed_total')}
            extra={t('purchase_order.invoice.printed_total_help', { currency: order.currency })}
            rules={[
              { required: true, message: t('purchase_order.invoice.printed_total_required') },
            ]}
            style={{ flex: '1 1 200px' }}
          >
            <InputNumber
              min={0}
              step={0.01}
              precision={2}
              formatter={cents.formatter}
              parser={cents.parser}
              prefix={<bdi dir="ltr">{order.currency}</bdi>}
              style={{ width: '100%' }}
              data-testid="purchase-order-invoice-amount"
            />
          </Form.Item>
          <Flex
            vertical
            gap={4}
            style={{ flex: '1 1 200px', paddingBlockStart: 4 }}
            data-testid="purchase-order-invoice-expected"
          >
            <Typography.Text type="secondary">
              {t('purchase_order.invoice.expected')}
            </Typography.Text>
            <Typography.Text strong data-testid="purchase-order-invoice-expected-amount">
              {expected === null ? (
                t('purchase_order.invoice.expected_none')
              ) : (
                <bdi dir="ltr">{money(expected)}</bdi>
              )}
            </Typography.Text>
            {Number(order.tax_rate ?? 0) > 0 && (
              <Typography.Text type="secondary">
                {t('purchase_order.invoice.expected_tax', {
                  rate: isolate(Number(order.tax_rate)),
                })}
              </Typography.Text>
            )}
            {/* Words, not colour alone; said when it changes (QA-1223-7). */}
            <div aria-live="polite" data-testid="purchase-order-invoice-difference">
              {expected !== null && printed !== null && (
                <Difference difference={printed - expected} money={money} />
              )}
            </div>
          </Flex>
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
        {phone ? (
          // A phone: each line a group of its own, labels above the inputs (QA-1223-8).
          <Flex
            vertical
            gap={8}
            style={{ marginBlock: 8 }}
            data-testid="purchase-order-invoice-lines-stacked"
          >
            {lines.map((ln) => (
              <Flex
                key={ln.id}
                vertical
                gap={8}
                role="group"
                aria-label={ln.item_text}
                data-testid="purchase-order-invoice-line"
                style={{
                  border: '1px solid var(--ant-color-split)',
                  borderRadius: 8,
                  padding: 12,
                }}
              >
                {include(ln)}
                <Form.Item
                  name={['lines', ln.id, 'quantity']}
                  label={t('purchase_order.invoice.line_quantity')}
                  style={{ margin: 0 }}
                >
                  {quantityInput(ln)}
                </Form.Item>
                <Form.Item
                  name={['lines', ln.id, 'unit_cost']}
                  label={t('purchase_order.invoice.line_unit_cost')}
                  style={{ margin: 0 }}
                >
                  {unitCostInput(ln)}
                </Form.Item>
                <Flex gap={8} justify="space-between" wrap>
                  <Typography.Text type="secondary">
                    {t('purchase_order.invoice.line_total')}
                  </Typography.Text>
                  {total(ln)}
                </Flex>
              </Flex>
            ))}
          </Flex>
        ) : (
          <Flex
            vertical
            gap={8}
            style={{ marginBlock: 8 }}
            data-testid="purchase-order-invoice-lines-table"
          >
            <Flex gap={12} align="end" data-testid="purchase-order-invoice-line-headers">
              <Typography.Text type="secondary" style={{ flex: '1 1 200px' }}>
                {t('purchase_order.column.item')}
              </Typography.Text>
              <Typography.Text type="secondary" style={{ flex: '0 0 110px' }}>
                {t('purchase_order.invoice.line_quantity')}
              </Typography.Text>
              <Typography.Text type="secondary" style={{ flex: '0 0 140px' }}>
                {t('purchase_order.invoice.line_unit_cost')}
              </Typography.Text>
              <Typography.Text type="secondary" style={{ flex: '0 0 120px', textAlign: 'end' }}>
                {t('purchase_order.invoice.line_total')}
              </Typography.Text>
            </Flex>
            {lines.map((ln) => (
              <Flex key={ln.id} gap={12} align="center" data-testid="purchase-order-invoice-line">
                {include(ln)}
                <Form.Item
                  name={['lines', ln.id, 'quantity']}
                  style={{ flex: '0 0 110px', margin: 0 }}
                >
                  {quantityInput(ln)}
                </Form.Item>
                <Form.Item
                  name={['lines', ln.id, 'unit_cost']}
                  style={{ flex: '0 0 140px', margin: 0 }}
                >
                  {unitCostInput(ln)}
                </Form.Item>
                <span style={{ flex: '0 0 120px', textAlign: 'end' }}>{total(ln)}</span>
              </Flex>
            ))}
          </Flex>
        )}
        <Form.Item name="comments" label={t('purchase_order.invoice.comments')}>
          <Input.TextArea autoSize={{ minRows: 2, maxRows: 6 }} count={lengthLimit(2000)} />
        </Form.Item>
      </Form>
    </Modal>
  );
}

/** The printed total against the expected one, in words with a tone (never colour alone). */
function Difference({
  difference,
  money,
}: {
  difference: bigint;
  money: (cents: bigint) => string;
}) {
  const t = useLabel();
  const isolate = useIsolate();
  if (difference === 0n)
    return <Typography.Text type="success">{t('purchase_order.invoice.matches')}</Typography.Text>;
  const under = difference < 0n;
  return (
    <Typography.Text type="warning">
      {t(under ? 'purchase_order.invoice.under_by' : 'purchase_order.invoice.over_by', {
        amount: isolate(money(under ? -difference : difference)),
      })}
    </Typography.Text>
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
