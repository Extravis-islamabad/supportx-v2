import { useQueryClient } from '@tanstack/react-query';
import { App, Alert, Button, Card, Flex, Form, Input, InputNumber, Switch, Typography } from 'antd';
import { useEffect } from 'react';

import {
  ApiError,
  queryKeys,
  useProcurementSettings,
  useUpdateProcurementSettings,
  type ProcurementSettings,
} from '@supportx/api-client';
import { useTenantChannel } from '@supportx/realtime';
import {
  NoAccess,
  PageHeader,
  lengthLimit,
  reportError,
  useAccess,
  useLabel,
  usePageCrumbs,
} from '@supportx/ui';

import { exampleNumber } from './look';

interface Draft {
  prefix: string;
  with_year: boolean;
  padding: number;
  restart_yearly: boolean;
}

function draftOf(saved: ProcurementSettings | undefined): Draft {
  return {
    prefix: saved?.prefix ?? 'PO',
    with_year: saved?.with_year ?? false,
    padding: saved?.padding ?? 0,
    restart_yearly: saved?.restart_yearly ?? false,
  };
}

/**
 * Purchase order numbers (D-234; purchase_orders.configure). Prefix, the year (the year raised,
 * in the tenant's time zone), digits, and whether numbering restarts each year (only with the
 * year: the server refuses otherwise, so a number never repeats). Existing numbers never change.
 * Live: another admin's save arrives on the tenant broadcast.
 */
export function PoNumbersPage() {
  const t = useLabel();
  const { can } = useAccess();
  const { message } = App.useApp();
  const allowed = can('purchase_orders.configure');
  const saved = useProcurementSettings(allowed);
  const update = useUpdateProcurementSettings();
  const queryClient = useQueryClient();
  const [form] = Form.useForm<Draft>();
  // Partial until every field has mounted: the saved values fill the gaps.
  const draft = Form.useWatch([], form) as Partial<Draft> | undefined;
  usePageCrumbs([
    { label: t('nav.purchasing'), path: '/purchasing' },
    { label: t('purchase_order.numbers.title') },
  ]);
  useTenantChannel(
    (event) => {
      if (event.covered === true) return;
      if (event.type === 'procurement.settings_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.procurementSettings });
      }
    },
    { covers: [queryKeys.procurementSettings] },
  );
  useEffect(() => {
    if (saved.data !== undefined) form.setFieldsValue(draftOf(saved.data));
  }, [form, saved.data]);
  if (!allowed) return <NoAccess titleKey="purchase_order.numbers.title" />;

  const current: Draft = { ...draftOf(saved.data), ...draft };
  const save = (values: Draft) => {
    if (saved.data === undefined) return;
    update.mutate(
      {
        version: saved.data.version,
        changes: { ...values, prefix: values.prefix.trim().toUpperCase() },
      },
      {
        onSuccess: () => void message.success(t('purchase_order.numbers.saved')),
        onError: (error: unknown) => {
          if (error instanceof ApiError && error.fieldErrors.length > 0) {
            form.setFields(
              error.fieldErrors.map((f) => ({
                name: f.field.replace(/^body\./, '') as keyof Draft,
                errors: [t(f.message_key, f.params)],
              })),
            );
            return;
          }
          reportError(error);
        },
      },
    );
  };
  return (
    <Flex vertical gap={16} data-testid="po-numbers">
      <PageHeader title={t('purchase_order.numbers.title')} testId="po-numbers-header" />
      <Card loading={saved.isPending}>
        <Form<Draft>
          form={form}
          layout="vertical"
          initialValues={draftOf(saved.data)}
          onFinish={save}
          style={{ maxWidth: 480 }}
        >
          <Form.Item
            name="prefix"
            label={t('purchase_order.numbers.prefix')}
            extra={t('purchase_order.numbers.prefix_help')}
            rules={[{ required: true, whitespace: true }]}
          >
            <Input dir="ltr" count={lengthLimit(6)} data-testid="po-numbers-prefix" />
          </Form.Item>
          <Form.Item
            name="with_year"
            label={t('purchase_order.numbers.with_year')}
            extra={t('purchase_order.numbers.with_year_help')}
            valuePropName="checked"
          >
            <Switch data-testid="po-numbers-year" />
          </Form.Item>
          <Form.Item
            name="padding"
            label={t('purchase_order.numbers.padding')}
            extra={t('purchase_order.numbers.padding_help')}
          >
            <InputNumber min={0} max={8} precision={0} data-testid="po-numbers-padding" />
          </Form.Item>
          <Form.Item
            name="restart_yearly"
            label={t('purchase_order.numbers.restart_yearly')}
            extra={t('purchase_order.numbers.restart_yearly_help')}
            valuePropName="checked"
          >
            <Switch disabled={!current.with_year} data-testid="po-numbers-restart" />
          </Form.Item>
          <Alert
            type="info"
            showIcon
            data-testid="po-numbers-preview"
            message={
              <Flex vertical gap={4}>
                <Typography.Text>
                  {t('purchase_order.numbers.example')}{' '}
                  <bdi dir="ltr">
                    <strong>{exampleNumber(current, new Date().getFullYear(), 142)}</strong>
                  </bdi>
                </Typography.Text>
                {saved.data !== undefined && (
                  <Typography.Text type="secondary">
                    {t('purchase_order.numbers.next')} <bdi dir="ltr">{saved.data.next_number}</bdi>
                  </Typography.Text>
                )}
                <Typography.Text type="secondary">
                  {t('purchase_order.numbers.existing_kept')}
                </Typography.Text>
              </Flex>
            }
          />
          <Flex justify="end" style={{ marginTop: 16 }}>
            <Button
              type="primary"
              htmlType="submit"
              loading={update.isPending}
              data-testid="po-numbers-save"
            >
              {t('actions.save')}
            </Button>
          </Flex>
        </Form>
      </Card>
      {saved.data !== undefined && <InvoiceMatchingCard saved={saved.data} />}
    </Flex>
  );
}

interface Tolerance {
  invoice_tolerance_percent: number;
  invoice_tolerance_amount: number;
}

/**
 * The invoice match tolerance (WP-065 B5; PUR-012): how far an invoice's prices and amount may
 * be from the order and still match. 0 and 0 by default: any difference is flagged for a person.
 */
function toleranceOf(saved: ProcurementSettings): Tolerance {
  return {
    invoice_tolerance_percent: Number(saved.invoice_tolerance_percent),
    invoice_tolerance_amount: Number(saved.invoice_tolerance_amount),
  };
}

function InvoiceMatchingCard({ saved }: { saved: ProcurementSettings }) {
  const t = useLabel();
  const { message } = App.useApp();
  const update = useUpdateProcurementSettings();
  const [form] = Form.useForm<Tolerance>();
  const values = toleranceOf(saved);
  // Follows a new saved version (another admin's save arrives live), never mid-typing.
  useEffect(() => {
    form.setFieldsValue(toleranceOf(saved));
  }, [form, saved]);
  const save = (draft: Tolerance) => {
    update.mutate(
      {
        version: saved.version,
        changes: {
          invoice_tolerance_percent: draft.invoice_tolerance_percent.toFixed(2),
          invoice_tolerance_amount: draft.invoice_tolerance_amount.toFixed(2),
        },
      },
      {
        onSuccess: () => void message.success(t('purchase_order.matching.saved')),
        onError: reportError,
      },
    );
  };
  return (
    <Card title={t('purchase_order.matching.title')} data-testid="invoice-matching">
      <Form<Tolerance>
        form={form}
        layout="vertical"
        initialValues={values}
        onFinish={save}
        style={{ maxWidth: 480 }}
      >
        <Form.Item
          name="invoice_tolerance_percent"
          label={t('purchase_order.matching.percent')}
          extra={t('purchase_order.matching.percent_help')}
          rules={[{ required: true }]}
        >
          <InputNumber
            min={0}
            max={100}
            step={0.5}
            precision={2}
            data-testid="invoice-tolerance-percent"
          />
        </Form.Item>
        <Form.Item
          name="invoice_tolerance_amount"
          label={t('purchase_order.matching.amount')}
          extra={t('purchase_order.matching.amount_help')}
          rules={[{ required: true }]}
        >
          <InputNumber min={0} step={1} precision={2} data-testid="invoice-tolerance-amount" />
        </Form.Item>
        <Flex justify="end">
          <Button
            type="primary"
            htmlType="submit"
            loading={update.isPending}
            data-testid="invoice-matching-save"
          >
            {t('actions.save')}
          </Button>
        </Flex>
      </Form>
    </Card>
  );
}
