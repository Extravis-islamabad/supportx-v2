import {
  App,
  Button,
  DatePicker,
  Flex,
  Form,
  Input,
  InputNumber,
  Radio,
  Select,
  Switch,
  Typography,
} from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useMemo, useState } from 'react';

import {
  ApiError,
  useContractTypes,
  useCreateContract,
  useUnits,
  useTenantSettings,
  useUpdateContract,
  useVendors,
  type Contract,
  type ContractInput,
} from '@supportx/api-client';
import {
  ConflictDialog,
  Drawer,
  WriteButton,
  lengthLimit,
  reportError,
  useAccess,
  useAppearance,
  useConflict,
  useLabel,
  RichTextField,
} from '@supportx/ui';

import { UserPicker } from '../incidents/pickers';
import { typeName } from './look';
import { NotifyPeople } from './NotifyPeople';

interface Draft {
  name: string;
  type_id?: string;
  vendor_id?: string;
  owner_id: string | null;
  term: 'fixed' | 'open';
  starts_on?: Dayjs;
  ends_on?: Dayjs | null;
  cost?: number | null;
  site_ids: string[];
  support_details?: string;
  comments?: string;
  // Item 44 (0280): rich text, cleaned by the server.
  terms?: string;
  clauses?: string;
  // WP-065 B4 (REQ-CON-006..008, D-230).
  reminder_days: number[];
  notify_ids: string[];
  auto_renew: boolean;
  renew_months?: number | null;
  // B8 (9014): calendar hours; empty = no target, never 0.
  response_target_hours?: number | null;
  resolution_target_hours?: number | null;
}

const DAY = 'YYYY-MM-DD';
// B8 (9014): each target is 1 to 8,760 calendar hours (a year); the server checks the same.
const TARGETS = ['response_target_hours', 'resolution_target_hours'] as const;
const TARGET_MIN = 1;
const TARGET_MAX = 8760;
// D-230: reminders at 90, 60, 30 and 7 days before the end by default, editable per contract.
const DEFAULT_REMINDERS = [90, 60, 30, 7] as const;
const LEAD_TIMES = [180, 120, 90, 60, 45, 30, 14, 7, 3, 1];

function sameAsDefault(days: number[]): boolean {
  const sorted = [...days].sort((x, y) => y - x);
  return (
    sorted.length === DEFAULT_REMINDERS.length && sorted.every((d, i) => d === DEFAULT_REMINDERS[i])
  );
}

function draftOf(contract: Contract | undefined): Draft {
  if (contract === undefined)
    return {
      name: '',
      owner_id: null,
      term: 'fixed',
      site_ids: [],
      reminder_days: [...DEFAULT_REMINDERS],
      notify_ids: [],
      auto_renew: false,
    };
  return {
    name: contract.name,
    type_id: contract.type_id,
    vendor_id: contract.vendor_id,
    owner_id: contract.owner_id,
    term: contract.term,
    starts_on: dayjs(contract.starts_on),
    ends_on: contract.ends_on === null ? null : dayjs(contract.ends_on),
    cost: contract.cost == null ? null : Number(contract.cost),
    site_ids: contract.site_ids,
    support_details: contract.support_details ?? '',
    comments: contract.comments ?? '',
    terms: contract.terms ?? '',
    clauses: contract.clauses ?? '',
    reminder_days: contract.reminder_days,
    notify_ids: contract.notify_ids,
    auto_renew: contract.auto_renew,
    renew_months: contract.renew_months,
    response_target_hours: contract.response_target_hours,
    resolution_target_hours: contract.resolution_target_hours,
  };
}

/**
 * The body the API takes from a draft; a fixed term's end only, an empty text as null. `cost`
 * only for someone holding contracts.view_costs (D-164): the server refuses it from anyone else.
 */
function bodyOf(draft: Draft, costs: boolean): ContractInput {
  const text = (value: string | undefined) => (value?.trim() ? value.trim() : null);
  return {
    name: draft.name.trim(),
    type_id: draft.type_id ?? '',
    vendor_id: draft.vendor_id ?? '',
    owner_id: draft.owner_id ?? undefined,
    term: draft.term,
    starts_on: draft.starts_on?.format(DAY) ?? '',
    ends_on: draft.term === 'fixed' ? (draft.ends_on?.format(DAY) ?? null) : null,
    ...(costs ? { cost: draft.cost == null ? null : String(draft.cost) } : {}),
    site_ids: draft.site_ids,
    support_details: text(draft.support_details),
    comments: text(draft.comments),
    terms: draft.terms?.trim() ? draft.terms : null,
    clauses: draft.clauses?.trim() ? draft.clauses : null,
    // The default lead times are sent as none, so a contract keeps following the default.
    reminder_days: sameAsDefault(draft.reminder_days) ? null : draft.reminder_days,
    notify_ids: draft.notify_ids,
    auto_renew: draft.term === 'fixed' && draft.auto_renew,
    renew_months: draft.term === 'fixed' && draft.auto_renew ? (draft.renew_months ?? null) : null,
    response_target_hours: draft.response_target_hours ?? null,
    resolution_target_hours: draft.resolution_target_hours ?? null,
  };
}

/**
 * A contract's fields, new or edited (WP-054 S1; REQ-CON-001): the server checks every rule (the
 * period, the vendor, the type) and answers per field; an edit is sent with the version it opened
 * (If-Match) and a conflict opens the ConflictDialog (rule g).
 */
export function ContractFormDrawer({
  contract,
  onClose,
  onCreated,
}: {
  contract?: Contract;
  onClose: () => void;
  onCreated?: (made: Contract) => void;
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  const { message } = App.useApp();
  const { can } = useAccess();
  const costs = can('contracts.view_costs');
  // The cost is in the contract's currency, or the tenant's for a new one (as PO prices are;
  // the coordinator's #970 QA, the R5-UX-42 class).
  const base = useTenantSettings(costs && contract === undefined).data?.base_currency;
  const currency = contract?.currency ?? base;
  const [form] = Form.useForm<Draft>();
  const types = useContractTypes();
  const vendors = useVendors(true);
  const sites = useUnits('sites');
  const create = useCreateContract();
  const update = useUpdateContract(contract?.id ?? '');
  const conflict = useConflict();
  const [opened, setOpened] = useState(contract);
  const [key] = useState(() => crypto.randomUUID());
  // Watched, so the end date shows only for a fixed term (undefined before the form mounts).
  const watched = Form.useWatch('term', form) as Draft['term'] | undefined;
  const term = watched ?? draftOf(contract).term;
  const autoRenew =
    Form.useWatch<boolean | undefined>('auto_renew', form) ?? contract?.auto_renew ?? false;
  // The people already named, as the server named them (rule d: never an ID on screen).
  const names = Object.fromEntries(
    Object.entries(contract?.names ?? {}).map(([id, ref]) => [id, ref.label ?? null]),
  );
  const vendorOptions = useMemo(
    () =>
      (vendors.data?.pages ?? [])
        .flatMap((p) => p.items)
        .map((v) => ({ value: v.id, label: v.name })),
    [vendors.data],
  );
  const show = (error: unknown) => {
    if (conflict.take(error)) return;
    // Each refused field under its own input (the API's codes, in words), else one problem.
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
    const body = bodyOf(draft, costs);
    if (contract === undefined) {
      create.mutate(
        { body, key },
        {
          onSuccess: (made) => {
            void message.success(t('contract.created', { id: made.display_id }));
            // The record opens on its own: the close would send the person back to the list.
            if (onCreated === undefined) onClose();
            else onCreated(made);
          },
          onError: show,
        },
      );
      return;
    }
    update.mutate(
      { changes: body, version: version ?? opened?.version ?? contract.version },
      {
        onSuccess: () => {
          void message.success(t('contract.saved'));
          onClose();
        },
        onError: show,
      },
    );
  };
  return (
    <Drawer
      open
      title={contract === undefined ? t('contract.action.new') : t('contract.action.edit')}
      width="min(640px, 100vw)"
      destroyOnHidden
      onClose={onClose}
      data-testid="contract-form"
      footer={
        <Flex justify="end" gap={8}>
          <Button onClick={onClose} data-testid="contract-cancel">
            {t('actions.cancel')}
          </Button>
          <WriteButton
            type="primary"
            loading={create.isPending || update.isPending}
            onClick={() => {
              form.submit();
            }}
            data-testid="contract-save"
          >
            {t('actions.save')}
          </WriteButton>
        </Flex>
      }
    >
      <Form<Draft>
        form={form}
        layout="vertical"
        initialValues={draftOf(contract)}
        onFinish={(draft) => {
          save(draft);
        }}
      >
        <Form.Item name="name" label={t('contract.field.name')} rules={[{ required: true }]}>
          <Input count={lengthLimit(200)} data-testid="contract-name" />
        </Form.Item>
        <Flex gap={12} wrap>
          <Form.Item
            name="type_id"
            label={t('contract.field.type_id')}
            rules={[{ required: true }]}
            style={{ flex: '1 1 220px' }}
          >
            <Select
              data-testid="contract-type"
              options={(types.data ?? [])
                .filter((x) => x.is_active || x.id === contract?.type_id)
                .map((x) => ({ value: x.id, label: typeName(t, locale, x) }))}
            />
          </Form.Item>
          <Form.Item
            name="vendor_id"
            label={t('contract.field.vendor_id')}
            rules={[{ required: true }]}
            style={{ flex: '1 1 220px' }}
          >
            <Select
              showSearch
              optionFilterProp="label"
              data-testid="contract-vendor"
              options={vendorOptions}
            />
          </Form.Item>
        </Flex>
        <Form.Item name="owner_id" label={t('contract.field.owner_id')}>
          <UserPicker
            value={null}
            onChange={() => undefined}
            ariaLabel={t('contract.field.owner_id')}
            testId="contract-owner"
          />
        </Form.Item>
        <Form.Item name="term" label={t('contract.field.term')}>
          <Radio.Group
            options={(['fixed', 'open'] as const).map((x) => ({
              value: x,
              label: t(`contract_term.${x}`),
            }))}
          />
        </Form.Item>
        <Flex gap={12} wrap>
          <Form.Item
            name="starts_on"
            label={t('contract.field.starts_on')}
            rules={[{ required: true }]}
            style={{ flex: '1 1 200px' }}
          >
            <DatePicker style={{ width: '100%' }} data-testid="contract-starts" />
          </Form.Item>
          {term === 'fixed' && (
            <Form.Item
              name="ends_on"
              label={t('contract.field.ends_on')}
              rules={[{ required: true }]}
              style={{ flex: '1 1 200px' }}
            >
              <DatePicker style={{ width: '100%' }} data-testid="contract-ends" />
            </Form.Item>
          )}
        </Flex>
        {costs && (
          <Form.Item
            name="cost"
            label={currency ? t('contract.field.cost_in', { currency }) : t('contract.field.cost')}
          >
            <InputNumber
              min={0}
              step={0.01}
              style={{ width: '100%' }}
              data-testid="contract-cost"
            />
          </Form.Item>
        )}
        <Form.Item name="site_ids" label={t('contract.field.site_ids')}>
          <Select
            mode="multiple"
            maxCount={50}
            optionFilterProp="label"
            options={(sites.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
          />
        </Form.Item>
        <Form.Item name="support_details" label={t('contract.field.support_details')}>
          <Input.TextArea rows={3} count={lengthLimit(10000)} />
        </Form.Item>
        <Form.Item name="comments" label={t('contract.field.comments')}>
          <Input.TextArea rows={3} count={lengthLimit(10000)} />
        </Form.Item>
        <Form.Item
          name="terms"
          label={t('contract.field.terms')}
          extra={t('contract.field.terms_help')}
        >
          <RichTextField label={t('contract.field.terms')} testId="contract-form-terms" />
        </Form.Item>
        <Form.Item
          name="clauses"
          label={t('contract.field.clauses')}
          extra={t('contract.field.clauses_help')}
        >
          <RichTextField label={t('contract.field.clauses')} testId="contract-form-clauses" />
        </Form.Item>
        <Form.Item
          name="reminder_days"
          label={t('contract.field.reminder_days')}
          extra={t('contract.reminder_days_help')}
          rules={[{ required: true, type: 'array', min: 1, max: 10 }]}
        >
          <Select
            mode="multiple"
            maxCount={10}
            data-testid="contract-reminders"
            options={LEAD_TIMES.map((d) => ({
              value: d,
              label: t('contract.days_before', { count: d }),
            }))}
          />
        </Form.Item>
        <Form.Item
          name="notify_ids"
          label={t('contract.field.notify_ids')}
          extra={t('contract.notify_help')}
        >
          <NotifyPeople names={names} />
        </Form.Item>
        {term === 'fixed' && (
          <Flex gap={12} wrap align="end">
            <Form.Item
              name="auto_renew"
              label={t('contract.field.auto_renew')}
              valuePropName="checked"
              style={{ flex: '1 1 200px' }}
            >
              <Switch data-testid="contract-auto-renew" />
            </Form.Item>
            {autoRenew && (
              <Form.Item
                name="renew_months"
                label={t('contract.field.renew_months')}
                rules={[{ required: true }]}
                style={{ flex: '1 1 200px' }}
              >
                <InputNumber
                  min={1}
                  max={120}
                  precision={0}
                  style={{ width: '100%' }}
                  data-testid="contract-renew-months"
                />
              </Form.Item>
            )}
          </Flex>
        )}
        <Typography.Title level={5} data-testid="contract-service-targets">
          {t('contract.section.service_targets')}
        </Typography.Title>
        <Typography.Paragraph type="secondary">
          {t('contract.service_targets_help')}
        </Typography.Paragraph>
        <Flex gap={12} wrap>
          {TARGETS.map((name) => (
            <Form.Item
              key={name}
              name={name}
              label={t(`contract.field.${name}`)}
              style={{ flex: '1 1 200px' }}
              dependencies={TARGETS.filter((other) => other !== name)}
              rules={[
                ({ getFieldValue }) => ({
                  validator: () => {
                    const response = getFieldValue('response_target_hours') as number | null;
                    const resolution = getFieldValue('resolution_target_hours') as number | null;
                    return response != null && resolution != null && response > resolution
                      ? Promise.reject(new Error(t('errors.field.contract_targets_order')))
                      : Promise.resolve();
                  },
                }),
              ]}
            >
              <InputNumber
                min={TARGET_MIN}
                max={TARGET_MAX}
                precision={0}
                style={{ width: '100%' }}
                data-testid={`contract-${name.replaceAll('_', '-')}`}
              />
            </Form.Item>
          ))}
        </Flex>
      </Form>
      {contract !== undefined && (
        <ConflictDialog
          open={conflict.open}
          error={conflict.error}
          opened={opened}
          latest={contract}
          fieldLabel={(field) => t(`contract.field.${field}`)}
          onReload={() => {
            conflict.clear();
            setOpened(contract);
            form.setFieldsValue(draftOf(contract));
          }}
          onKeepMine={() => {
            const version = conflict.latestVersion ?? contract.version;
            conflict.clear();
            save(form.getFieldsValue(true) as Draft, version);
          }}
        />
      )}
    </Drawer>
  );
}
