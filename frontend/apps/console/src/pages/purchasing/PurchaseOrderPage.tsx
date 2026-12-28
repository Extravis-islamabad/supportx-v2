import {
  CalendarOutlined,
  DeleteOutlined,
  EditOutlined,
  EnvironmentOutlined,
  FileProtectOutlined,
  InboxOutlined,
  PrinterOutlined,
  ShopOutlined,
  SendOutlined,
  ShoppingCartOutlined,
} from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { App, Flex, Input, Result, Typography } from 'antd';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router';

import {
  ApiError,
  queryKeys,
  useDeletePurchaseOrder,
  usePurchaseOrder,
  usePurchaseOrderAction,
  type PurchaseOrder,
  type PurchaseOrderAction,
} from '@supportx/api-client';
import { useJoinParts } from '@supportx/labels';
import { useRecordChannel } from '@supportx/realtime';
import {
  ChipValue,
  HeaderActions,
  NoAccess,
  NotInPlan,
  PersonValue,
  PropertiesPanel,
  PropertyList,
  RecordHeader,
  RecordPage,
  SPACE,
  ToneTag,
  WriteButton,
  lengthLimit,
  markHandled,
  reportError,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
  useLicence,
  usePageCrumbs,
} from '@supportx/ui';

import { currencyName, formatMoney, refName, statusTone } from './look';
import { PurchaseOrderFormDrawer } from './PurchaseOrderForm';
import { InvoicesSection } from './InvoicesSection';
import { PurchaseOrderLines } from './PurchaseOrderLines';
import { ReceiveGoodsDialog } from './ReceiveGoodsDialog';
import { OrderApprovalSection } from './OrderApprovalSection';
import { ReceivedCard } from './ReceivedCard';
import { SectionTitle } from './SectionTitle';

const UUID_LIKE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
// Shown in the menu, in this order; submit is the primary button when allowed.
const MENU: readonly PurchaseOrderAction[] = ['withdraw', 'mark_ordered', 'close', 'cancel'];
const NEEDS_REASON = new Set<PurchaseOrderAction>(['cancel']);
const ASKS_REASON = new Set<PurchaseOrderAction>(['cancel', 'close', 'withdraw']);

/** One purchase order (WP-065 B1; PUR-005..008), live, on the record pattern (#914; mock 09). */
export function PurchaseOrderPage() {
  const { id = '' } = useParams();
  const t = useLabel();
  const { can } = useAccess();
  const { has, isAdmin } = useLicence();
  const valid = UUID_LIKE.test(id);
  const found = usePurchaseOrder(valid ? id : undefined);
  const queryClient = useQueryClient();
  useRecordChannel(
    'purchase_order',
    valid ? id : undefined,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched it
      void queryClient.invalidateQueries({ queryKey: queryKeys.purchaseOrders.detail(id, false) });
    },
    { covers: [queryKeys.purchaseOrders.detail(id, false)] },
  );
  if (!has('procurement')) return <NotInPlan titleKey="nav.purchasing" isAdmin={isAdmin} />;
  if (!can('purchase_orders.view')) return <NoAccess titleKey="nav.purchasing" />;
  if (!valid || found.isError) {
    return (
      <div data-testid="purchase-order-not-found">
        <Result status="404" title={t('errors.purchase_order_not_found')} />
      </div>
    );
  }
  if (found.isPending) return null;
  return <PurchaseOrderRecord order={found.data} />;
}

function PurchaseOrderRecord({ order }: { order: PurchaseOrder }) {
  const t = useLabel();
  const navigate = useNavigate();
  const { locale } = useAppearance();
  const dates = useDateTime();
  const { message, modal } = App.useApp();
  const { can } = useAccess();
  const join = useJoinParts();
  const act = usePurchaseOrderAction(order.id);
  const remove = useDeletePurchaseOrder(order.id);
  const [editing, setEditing] = useState(false);
  const [receiving, setReceiving] = useState(false);
  usePageCrumbs([{ label: t('nav.purchasing'), path: '/purchasing' }, { label: order.display_id }]);
  const name = (id: string | null | undefined) => refName(t, order, id);
  const money = (amount: string | null | undefined) => formatMoney(locale, order.currency, amount);
  // D-164: the server leaves money out for a reader without purchase_orders.view_costs.
  const costs = order.total !== undefined;
  const state = (key: PurchaseOrderAction) => (order.actions ?? []).find((a) => a.action === key);
  // A refusal at a field (BID-029: no vendor chosen yet) is said in its own words here, never
  // as the generic "check the form" notice: this page has no form to point at.
  const failed = (error: unknown) => {
    const field = error instanceof ApiError ? error.fieldErrors[0] : undefined;
    if (field === undefined) {
      reportError(error);
      return;
    }
    markHandled(error);
    void message.error(t(field.message_key, field.params));
  };
  const run = (key: PurchaseOrderAction) => {
    const go = (reason?: string) =>
      act
        .mutateAsync({ action: key, version: order.version, reason })
        .then(() => {
          void message.success(t(`purchase_order.done.${key}`, { id: order.display_id }));
        })
        .catch(failed);
    if (!ASKS_REASON.has(key)) {
      void go();
      return;
    }
    let reason = '';
    modal.confirm({
      title: t(`purchase_order.confirm.${key}`, { id: order.display_id }),
      content: (
        <Input.TextArea
          rows={3}
          count={lengthLimit(500)}
          aria-label={t('purchase_order.reason')}
          placeholder={t(
            NEEDS_REASON.has(key) ? 'purchase_order.reason_required' : 'purchase_order.reason',
          )}
          onChange={(event) => {
            reason = event.target.value;
          }}
          data-testid="purchase-order-reason"
        />
      ),
      okText: t(`purchase_order_action.${key}`),
      okButtonProps: { danger: key === 'cancel', 'data-testid': `purchase-order-${key}-confirm` },
      cancelText: t('actions.cancel'),
      onOk: () => {
        if (NEEDS_REASON.has(key) && reason.trim() === '') {
          void message.error(t('purchase_order.reason_required'));
          return Promise.reject(new Error('reason required'));
        }
        return go(reason.trim() || undefined);
      },
    });
  };
  const submit = state('submit');
  const requester = name(order.requester_id);
  const draft = order.status === 'draft';
  // WP-065 B3: deliveries are taken in while the order is ordered or partly received.
  const receivable = order.status === 'ordered' || order.status === 'partly_received';
  // VMQA-61 (3): the next step is the primary button: Receive, Submit, or Mark as ordered.
  const markOrdered = state('mark_ordered');
  const primaryAction: PurchaseOrderAction | 'receive' | undefined =
    receivable && can('purchase_orders.receive')
      ? 'receive'
      : submit?.allowed
        ? 'submit'
        : markOrdered?.allowed
          ? 'mark_ordered'
          : undefined;
  const site = name(order.deliver_site_id);
  const deliverTo = join(
    [site, order.deliver_note].filter((x): x is string => Boolean(x)),
    ', ',
  );
  return (
    <RecordPage
      testId="purchase-order-record"
      header={
        <RecordHeader
          icon={<ShoppingCartOutlined />}
          kind="purchase_order" // VMQA-61 (2): the type's tinted tile, as every record
          typeLabel={t('purchase_order.type')}
          displayId={order.display_id}
          title={order.title}
          testIds={{ id: 'purchase-order-id', title: 'purchase-order-title' }}
          tags={
            <>
              <ToneTag tone={statusTone(order.status)} testId="purchase-order-header-status">
                {t(`purchase_order_status.${order.status}`)}
              </ToneTag>
              {/* BID-029: a low stock's draft before the buyer chooses its vendor. */}
              {order.vendor_id === null && (
                <ToneTag tone="warning" testId="purchase-order-header-no-vendor">
                  {t('purchase_order.no_vendor_yet')}
                </ToneTag>
              )}
            </>
          }
          meta={[
            t('purchase_order.raised_by', { name: requester ?? '' }),
            t('purchase_order.created_at', { when: dates.format(order.created_at) }),
          ]}
        />
      }
      actions={
        <HeaderActions
          testId="purchase-order-actions"
          primary={
            receivable && can('purchase_orders.receive') ? (
              <WriteButton
                type="primary"
                icon={<InboxOutlined />}
                onClick={() => {
                  setReceiving(true);
                }}
                data-testid="purchase-order-receive"
              >
                {t('purchase_order.receive.button')}
              </WriteButton>
            ) : submit?.allowed ? (
              <WriteButton
                type="primary"
                loading={act.isPending}
                onClick={() => {
                  run('submit');
                }}
                data-testid="purchase-order-submit"
              >
                {t('purchase_order_action.submit')}
              </WriteButton>
            ) : markOrdered?.allowed ? (
              <WriteButton
                type="primary"
                icon={<SendOutlined />}
                loading={act.isPending}
                onClick={() => {
                  run('mark_ordered');
                }}
                data-testid="purchase-order-mark_ordered"
              >
                {t('purchase_order_action.mark_ordered')}
              </WriteButton>
            ) : undefined
          }
          buttons={
            can('purchase_orders.edit') && draft
              ? [
                  {
                    key: 'edit',
                    node: (
                      <WriteButton
                        icon={<EditOutlined />}
                        onClick={() => {
                          setEditing(true);
                        }}
                        data-testid="purchase-order-edit"
                      >
                        {t('actions.edit')}
                      </WriteButton>
                    ),
                  },
                ]
              : []
          }
          more={[
            // Item 22 (4b): a sheet with the order's QR code and barcode, printed for the dock
            // and scanned on the phone receiving page (lane C).
            ...(receivable && can('purchase_orders.receive')
              ? [
                  {
                    key: 'receiving_sheet',
                    label: t('purchase_order.receiving_sheet.action'),
                    icon: <PrinterOutlined />,
                    testId: 'purchase-order-receiving-sheet',
                    onClick: () => {
                      void navigate(`/purchasing/receive/${order.id}/sheet`);
                    },
                  },
                ]
              : []),
            // The primary button's action is not repeated in "More".
            ...MENU.filter((key) => state(key)?.allowed && key !== primaryAction).map((key) => ({
              key,
              label: t(`purchase_order_action.${key}`),
              danger: key === 'cancel',
              onClick: () => {
                run(key);
              },
              testId: `purchase-order-${key}`,
            })),
            ...(can('purchase_orders.delete') && (draft || order.status === 'canceled')
              ? [
                  {
                    key: 'delete',
                    label: t('purchase_order.action.delete'),
                    icon: <DeleteOutlined />,
                    danger: true,
                    testId: 'purchase-order-delete',
                    onClick: () => {
                      modal.confirm({
                        title: t('purchase_order.delete_confirm', { id: order.display_id }),
                        okText: t('purchase_order.action.delete'),
                        okButtonProps: { danger: true },
                        cancelText: t('actions.cancel'),
                        onOk: () =>
                          remove
                            .mutateAsync(order.version)
                            .then(() => {
                              void message.success(
                                t('purchase_order.deleted', { id: order.display_id }),
                              );
                              void navigate('/purchasing');
                            })
                            .catch(reportError),
                      });
                    },
                  },
                ]
              : []),
          ]}
        />
      }
      panel={
        <PropertiesPanel
          testId="purchase-order-panel"
          sections={[
            {
              key: 'order',
              title: t('purchase_order.section.order'),
              children: (
                <PropertyList
                  testId="purchase-order-properties"
                  items={[
                    {
                      key: 'vendor',
                      label: t('purchase_order.field.vendor_id'),
                      content: (
                        <Flex vertical gap={SPACE.xs}>
                          <ChipValue icon={<ShopOutlined />} testId="purchase-order-vendor">
                            {name(order.vendor_id) ?? t('purchase_order.no_vendor_yet')}
                          </ChipValue>
                          {/* BID-029: why it can't be submitted yet, before anyone tries. */}
                          {submit?.reason === 'purchase_order_vendor_required' && (
                            <Typography.Text
                              type="secondary"
                              data-testid="purchase-order-vendor-needed"
                            >
                              {t('action_reason.purchase_order_vendor_required')}
                            </Typography.Text>
                          )}
                        </Flex>
                      ),
                      filled: true,
                    },
                    {
                      key: 'contract',
                      label: t('purchase_order.field.contract_id'),
                      content: (
                        <ChipValue icon={<FileProtectOutlined />} testId="purchase-order-contract">
                          {name(order.contract_id)}
                        </ChipValue>
                      ),
                      filled: order.contract_id !== null,
                    },
                    {
                      key: 'cost_centre',
                      label: t('purchase_order.field.cost_centre'),
                      content: <bdi>{order.cost_centre}</bdi>,
                      filled: order.cost_centre !== null,
                    },
                    {
                      key: 'deliver',
                      label: t('purchase_order.field.deliver_site_id'),
                      content: (
                        <ChipValue icon={<EnvironmentOutlined />} testId="purchase-order-deliver">
                          {deliverTo}
                        </ChipValue>
                      ),
                      filled: deliverTo !== '',
                    },
                    {
                      key: 'needed_by',
                      label: t('purchase_order.field.needed_by'),
                      content: (
                        <ChipValue icon={<CalendarOutlined />}>
                          {order.needed_by === null ? null : dates.formatDay(order.needed_by)}
                        </ChipValue>
                      ),
                      filled: order.needed_by !== null,
                    },
                    {
                      key: 'requester',
                      label: t('purchase_order.field.requester_id'),
                      content: <PersonValue name={requester} testId="purchase-order-requester" />,
                      filled: true,
                    },
                    {
                      key: 'currency',
                      label: t('purchase_order.field.currency'),
                      // VMQA-61 (6): the code with its name; never a symbol or icon (D-251).
                      content: (
                        <span data-testid="purchase-order-currency">
                          <bdi dir="ltr">{order.currency}</bdi>
                          {currencyName(locale, order.currency) && (
                            <Typography.Text type="secondary">
                              {' · '}
                              {currencyName(locale, order.currency)}
                            </Typography.Text>
                          )}
                        </span>
                      ),
                      filled: true,
                    },
                  ]}
                />
              ),
            },
            ...(costs
              ? [
                  {
                    key: 'totals',
                    title: t('purchase_order.section.totals'),
                    children: (
                      <PropertyList
                        testId="purchase-order-totals"
                        items={[
                          {
                            key: 'subtotal',
                            label: t('purchase_order.field.subtotal'),
                            content: <bdi dir="ltr">{money(order.subtotal)}</bdi>,
                            filled: true,
                          },
                          // Haider 12-27: an order with no tax shows no "Sales tax USD 0" line.
                          ...(order.tax_rate === null && Number(order.tax_amount ?? 0) === 0
                            ? []
                            : [
                                {
                                  key: 'tax',
                                  label:
                                    order.tax_rate === null
                                      ? t('purchase_order.field.tax_amount')
                                      : t('purchase_order.tax_at', {
                                          rate: new Intl.NumberFormat(locale, {
                                            maximumFractionDigits: 2,
                                          }).format(Number(order.tax_rate)),
                                        }),
                                  content: <bdi dir="ltr">{money(order.tax_amount)}</bdi>,
                                  filled: true,
                                },
                              ]),
                          {
                            key: 'total',
                            label: t('purchase_order.field.total'),
                            content: (
                              <Typography.Text strong data-testid="purchase-order-total">
                                <bdi dir="ltr">{money(order.total)}</bdi>
                              </Typography.Text>
                            ),
                            filled: true,
                          },
                        ]}
                      />
                    ),
                  },
                ]
              : []),
          ]}
        />
      }
    >
      {/* RecordPage's main column is itself the card: titled sections inside it, never a card
          in a card (QA-1222-3; the record pattern, as ContractPage). */}
      {/* VMQA-61 (1): clear of the card's top edge, titled like the panel's cards. */}
      <Flex vertical gap={20} style={{ paddingTop: SPACE.md }}>
        <Flex vertical gap={8} data-testid="purchase-order-items">
          <SectionTitle>{t('purchase_order.section.items')}</SectionTitle>
          <PurchaseOrderLines order={order} editable={draft && can('purchase_orders.edit')} />
        </Flex>
        <OrderApprovalSection order={order} />
        <ReceivedCard order={order} />
        <InvoicesSection order={order} />
        {order.notes !== null && order.notes !== '' && (
          <Flex vertical gap={4} data-testid="purchase-order-notes">
            <Typography.Text strong>{t('purchase_order.field.notes')}</Typography.Text>
            <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', margin: 0 }}>
              <bdi>{order.notes}</bdi>
            </Typography.Paragraph>
          </Flex>
        )}
      </Flex>
      {receiving && (
        <ReceiveGoodsDialog
          order={order}
          onClose={() => {
            setReceiving(false);
          }}
        />
      )}
      {editing && (
        <PurchaseOrderFormDrawer
          order={order}
          onClose={() => {
            setEditing(false);
          }}
        />
      )}
    </RecordPage>
  );
}
