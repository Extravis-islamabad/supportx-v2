import { App, Button, DatePicker, Flex, Form, Input, InputNumber, Select } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useMemo, useState } from 'react';

import {
  ApiError,
  useCreatePurchaseOrder,
  useSession,
  useUnits,
  useUpdatePurchaseOrder,
  useVendorContracts,
  useVendors,
  type PurchaseOrder,
  type PurchaseOrderPatch,
} from '@supportx/api-client';
import {
  ConflictDialog,
  Drawer,
  WriteButton,
  lengthLimit,
  reportError,
  useAccess,
  useConflict,
  useLabel,
} from '@supportx/ui';

import { CostCentrePicker } from '../costCentres/CostCentrePicker';
import { UserPicker } from '../incidents/pickers';
import { refName } from './look';

interface Draft {
  title: string;
  vendor_id?: string;
  contract_id?: string | null;
  requester_id: string | null;
  cost_centre_id?: string | null;
  deliver_site_id?: string | null;
  deliver_note?: string;
  needed_by?: Dayjs | null;
  tax_rate?: number | null;
  notes?: string;
}

const DAY = 'YYYY-MM-DD';

function draftOf(order: PurchaseOrder | undefined): Draft {
  if (order === undefined) return { title: '', requester_id: null };
  return {
    title: order.title,
    vendor_id: order.vendor_id,
    contract_id: order.contract_id,
    requester_id: order.requester_id,
    cost_centre_id: order.cost_centre_id,
    deliver_site_id: order.deliver_site_id,
    deliver_note: order.deliver_note ?? '',
    needed_by: order.needed_by === null ? null : dayjs(order.needed_by),
    tax_rate: order.tax_rate === null ? null : Number(order.tax_rate),
    notes: order.notes ?? '',
  };
}

/** The body the API takes from a draft; an empty text as null. */
function bodyOf(draft: Draft): PurchaseOrderPatch & { title: string; vendor_id: string } {
  const text = (value: string | undefined) => (value?.trim() ? value.trim() : null);
  return {
    title: draft.title.trim(),
    vendor_id: draft.vendor_id ?? '',
    contract_id: draft.contract_id ?? null,
    requester_id: draft.requester_id ?? undefined,
    cost_centre_id: draft.cost_centre_id ?? null,
    deliver_site_id: draft.deliver_site_id ?? null,
    deliver_note: text(draft.deliver_note),
    needed_by: draft.needed_by?.format(DAY) ?? null,
    tax_rate: draft.tax_rate == null ? null : String(draft.tax_rate),
    notes: text(draft.notes),
  };
}

/**
 * An order's fields, new or a draft's (WP-065 B1): the server checks every rule (the vendor, the
 * contract is the vendor's, the site) and answers per field; an edit is sent with the version it
 * opened (If-Match) and a conflict opens the ConflictDialog (rule g). Lines are kept on the record.
 */
export function PurchaseOrderFormDrawer({
  order,
  onClose,
  onCreated,
}: {
  order?: PurchaseOrder;
  onClose: () => void;
  onCreated?: (made: PurchaseOrder) => void;
}) {
  const t = useLabel();
  const { message } = App.useApp();
  const { can } = useAccess();
  const session = useSession();
  // QA-BID-001: only someone who may list people picks who raised it; GET /users answers 403
  // otherwise (a buyer). The server makes the raiser the requester when none is sent, so the
  // others see that name, read-only, and the form never asks for the people list.
  const pickPeople = can('users.view');
  const [form] = Form.useForm<Draft>();
  const vendors = useVendors(true);
  const sites = useUnits('sites');
  const create = useCreatePurchaseOrder();
  const update = useUpdatePurchaseOrder(order?.id ?? '');
  const conflict = useConflict();
  const [opened, setOpened] = useState(order);
  const [key] = useState(() => crypto.randomUUID());
  const vendor = Form.useWatch<string | undefined>('vendor_id', form) ?? order?.vendor_id;
  const contracts = useVendorContracts(vendor, can('contracts.view'));
  const vendorOptions = useMemo(
    () =>
      (vendors.data?.pages ?? [])
        .flatMap((p) => p.items)
        .map((v) => ({ value: v.id, label: v.name })),
    [vendors.data],
  );
  const show = (error: unknown) => {
    if (conflict.take(error)) return;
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
  };
  const save = (draft: Draft, version?: number) => {
    const body = bodyOf(draft);
    if (order === undefined) {
      create.mutate(
        { body, key },
        {
          onSuccess: (made) => {
            void message.success(t('purchase_order.created', { id: made.display_id }));
            if (onCreated === undefined) onClose();
            else onCreated(made);
          },
          onError: show,
        },
      );
      return;
    }
    update.mutate(
      { changes: body, version: version ?? opened?.version ?? order.version },
      {
        onSuccess: () => {
          void message.success(t('purchase_order.saved'));
          onClose();
        },
        onError: show,
      },
    );
  };
  return (
    <Drawer
      open
      title={order === undefined ? t('purchase_order.action.new') : t('purchase_order.action.edit')}
      width="min(640px, 100vw)"
      destroyOnHidden
      onClose={onClose}
      data-testid="purchase-order-form"
      footer={
        <Flex justify="end" gap={8}>
          <Button onClick={onClose} data-testid="purchase-order-cancel">
            {t('actions.cancel')}
          </Button>
          <WriteButton
            type="primary"
            loading={create.isPending || update.isPending}
            onClick={() => {
              form.submit();
            }}
            data-testid="purchase-order-save"
          >
            {t('actions.save')}
          </WriteButton>
        </Flex>
      }
    >
      <Form<Draft>
        form={form}
        layout="vertical"
        initialValues={draftOf(order)}
        onFinish={(draft) => {
          save(draft);
        }}
        onValuesChange={(changed: Partial<Draft>) => {
          // A contract belongs to its vendor: a new vendor clears it.
          if ('vendor_id' in changed) form.setFieldValue('contract_id', null);
        }}
      >
        <Form.Item
          name="title"
          label={t('purchase_order.field.title')}
          rules={[{ required: true, whitespace: true }]}
        >
          <Input count={lengthLimit(200)} data-testid="purchase-order-form-title" />
        </Form.Item>
        <Flex gap={12} wrap>
          <Form.Item
            name="vendor_id"
            label={t('purchase_order.field.vendor_id')}
            rules={[{ required: true }]}
            style={{ flex: '1 1 220px' }}
          >
            <Select
              showSearch
              optionFilterProp="label"
              data-testid="purchase-order-form-vendor"
              options={vendorOptions}
            />
          </Form.Item>
          {can('contracts.view') && (
            <Form.Item
              name="contract_id"
              label={t('purchase_order.field.contract_id')}
              style={{ flex: '1 1 220px' }}
            >
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                disabled={vendor === undefined}
                data-testid="purchase-order-form-contract"
                options={(contracts.data?.items ?? [])
                  .filter((c) => c.status !== 'canceled')
                  .map((c) => ({ value: c.id, label: `${c.display_id} ${c.name}` }))}
              />
            </Form.Item>
          )}
        </Flex>
        {pickPeople ? (
          <Form.Item name="requester_id" label={t('purchase_order.field.requester_id')}>
            <UserPicker
              value={null}
              onChange={() => undefined}
              ariaLabel={t('purchase_order.field.requester_id')}
              testId="purchase-order-form-requester"
            />
          </Form.Item>
        ) : (
          <Form.Item label={t('purchase_order.field.requester_id')}>
            <span data-testid="purchase-order-form-requester-fixed">
              {order === undefined
                ? (session.data?.user.display_name ?? '')
                : refName(t, order, order.requester_id)}
            </span>
          </Form.Item>
        )}
        <Flex gap={12} wrap>
          {/* WP-065 B7 (0271): the organization's cost centres; a retired one on the order
              stays shown by its code. */}
          <Form.Item name="cost_centre_id" noStyle>
            <CostCentrePicker
              id="purchase-order-cost-centre"
              labelKey="purchase_order.field.cost_centre"
              currentCode={order?.cost_centre ?? null}
              testId="purchase-order-form-cost-centre"
            />
          </Form.Item>
          <Form.Item
            name="needed_by"
            label={t('purchase_order.field.needed_by')}
            style={{ flex: '1 1 200px' }}
          >
            <DatePicker style={{ width: '100%' }} data-testid="purchase-order-form-needed-by" />
          </Form.Item>
        </Flex>
        <Flex gap={12} wrap>
          <Form.Item
            name="deliver_site_id"
            label={t('purchase_order.field.deliver_site_id')}
            style={{ flex: '1 1 220px' }}
          >
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              data-testid="purchase-order-form-site"
              options={(sites.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
            />
          </Form.Item>
          <Form.Item
            name="deliver_note"
            label={t('purchase_order.field.deliver_note')}
            style={{ flex: '1 1 220px' }}
          >
            <Input count={lengthLimit(300)} data-testid="purchase-order-form-deliver-note" />
          </Form.Item>
        </Flex>
        <Form.Item name="tax_rate" label={t('purchase_order.tax_rate_percent')}>
          <InputNumber
            min={0}
            max={100}
            step={0.5}
            precision={2}
            style={{ width: '100%' }}
            data-testid="purchase-order-form-tax"
          />
        </Form.Item>
        <Form.Item name="notes" label={t('purchase_order.field.notes')}>
          <Input.TextArea rows={3} count={lengthLimit(10000)} />
        </Form.Item>
      </Form>
      {order !== undefined && (
        <ConflictDialog
          open={conflict.open}
          error={conflict.error}
          opened={opened}
          latest={order}
          fieldLabel={(field) => t(`purchase_order.field.${field}`)}
          onReload={() => {
            conflict.clear();
            setOpened(order);
            form.setFieldsValue(draftOf(order));
          }}
          onKeepMine={() => {
            const version = conflict.latestVersion ?? order.version;
            conflict.clear();
            save(form.getFieldsValue(true) as Draft, version);
          }}
        />
      )}
    </Drawer>
  );
}
