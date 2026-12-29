import { useQueryClient } from '@tanstack/react-query';
import {
  Button,
  Checkbox,
  Flex,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  Table,
  Typography,
} from 'antd';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';

import {
  queryKeys,
  useVendorCategories,
  useVendorChange,
  useVendors,
  type Vendor,
  type VendorKind,
} from '@supportx/api-client';
import { useTenantChannel } from '@supportx/realtime';
import {
  CellText,
  EmptyText,
  ListPage,
  NoAccess,
  PageHeader,
  lengthLimit,
  reportError,
  ToneTag,
  useAccess,
  useAppearance,
  useLabel,
  WriteButton,
} from '@supportx/ui';

import { categoryName, categoryTone } from '../contracts/vendorLook';
import { Problems } from '../admin/incidents/shared';
import { UserPicker } from '../incidents/pickers';
import { useAssetSaveProblems } from './problems';

// Item 34 (VMQA-84 S1): the contact person, e-mail and phone are no longer typed here; they
// come from the vendor's primary contact (its page's Contacts), which the server mirrors.
const FIELDS = [
  ['name', 200],
  ['fax', 120],
  ['website', 300],
  ['currency', 3],
  ['address', 2000],
  ['description', 2000],
] as const;
type Field = (typeof FIELDS)[number][0];
// Item 34 S3 (D-256): tax numbers, payment terms and a structured address. Codes and numbers
// read left to right inside a right-to-left screen.
const DETAILS = [
  ['ntn', 32],
  ['sales_tax_number', 32],
  ['payment_terms_note', 200],
  ['address_line1', 200],
  ['address_line2', 200],
  ['city', 120],
  ['region', 120],
  ['postal_code', 20],
  ['country', 2],
] as const;
type Detail = (typeof DETAILS)[number][0];
// The address lines, city ... country: DETAILS after the tax and terms fields.
const ADDRESS = DETAILS.slice(3);
const LTR_DETAILS: ReadonlySet<Detail> = new Set([
  'ntn',
  'sales_tax_number',
  'postal_code',
  'country',
]);
// Bank details: offered only when the server says this reader holds the bank right (one
// policy check there, D-256), so only on a vendor already saved. The IBAN is never read back:
// a new one is typed in full, or the stored one removed.
const BANK = [
  ['bank_name', 120],
  ['bank_account_title', 200],
] as const;
type BankField = (typeof BANK)[number][0];
type Draft = Record<Field, string> &
  Record<Detail, string> &
  Record<BankField, string> & {
    is_active: boolean;
    kind: VendorKind;
    owner_id: string | null;
    category_ids: string[];
    payment_terms_days: number | null;
    bank_iban: string;
    remove_iban: boolean;
  };
const KINDS: VendorKind[] = ['external', 'internal'];
// `checked`: a save was tried, so a missing name is marked under its field (QA10-P4-39).
interface Editing {
  vendor: Vendor | null;
  draft: Draft;
  key: string;
  checked?: boolean;
}

const draftOf = (vendor: Vendor | null): Draft => ({
  name: vendor?.name ?? '',
  fax: vendor?.fax ?? '',
  website: vendor?.website ?? '',
  currency: vendor?.currency ?? '',
  address: vendor?.address ?? '',
  description: vendor?.description ?? '',
  is_active: vendor?.is_active ?? true,
  kind: vendor?.kind ?? 'external',
  owner_id: vendor?.owner_id ?? null,
  category_ids: vendor?.category_ids ?? [],
  ntn: vendor?.ntn ?? '',
  sales_tax_number: vendor?.sales_tax_number ?? '',
  payment_terms_note: vendor?.payment_terms_note ?? '',
  address_line1: vendor?.address_line1 ?? '',
  address_line2: vendor?.address_line2 ?? '',
  city: vendor?.city ?? '',
  region: vendor?.region ?? '',
  postal_code: vendor?.postal_code ?? '',
  country: vendor?.country ?? '',
  payment_terms_days: vendor?.payment_terms_days ?? null,
  bank_name: vendor?.bank_name ?? '',
  bank_account_title: vendor?.bank_account_title ?? '',
  bank_iban: '',
  remove_iban: false,
});

const sameIds = (a: readonly string[], b: readonly string[]) =>
  a.length === b.length && [...a].sort().join() === [...b].sort().join();

/**
 * Vendors as their own list (REQ-PUR-001; WP-049a s2): add, change, make inactive, delete.
 * An inactive vendor stays on the records that name it; one still named cannot be deleted.
 * Another person's change arrives live (procurement.vendors_changed).
 */
export function VendorsPage() {
  const t = useLabel();
  const { locale } = useAppearance();
  const navigate = useNavigate();
  const access = useAccess();
  const queryClient = useQueryClient();
  const allowed = access.can('vendors.view');
  const vendors = useVendors(false, allowed);
  const categories = useVendorCategories(allowed);
  const categoryById = new Map((categories.data ?? []).map((c) => [c.id, c]));
  const change = useVendorChange();
  const { problems, show, clear } = useAssetSaveProblems();
  const [editing, setEditing] = useState<Editing>();
  useTenantChannel(
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched it
      if (message.type === 'procurement.vendors_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.vendors.all });
      }
      if (message.type === 'procurement.vendor_categories_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.vendors.categories });
      }
    },
    { covers: [queryKeys.vendors.all, queryKeys.vendors.categories] },
  );
  if (!allowed) return <NoAccess titleKey="assets.record.vendors" />;
  const rows = vendors.data?.pages.flatMap((p) => p.items) ?? [];
  const canAdd = access.can('vendors.create');
  const canManage = access.can('vendors.manage');
  const open = (vendor: Vendor | null) => {
    clear();
    setEditing({ vendor, draft: draftOf(vendor), key: crypto.randomUUID() });
  };
  const save = () => {
    if (editing === undefined) return;
    // The name is checked here before sending; the server still refuses an empty one.
    if (editing.draft.name.trim() === '') {
      setEditing({ ...editing, checked: true });
      return;
    }
    const blank = (v: string) => (v.trim() === '' ? null : v.trim());
    const all: Record<string, unknown> = Object.fromEntries(
      FIELDS.map(([field]) => [
        field,
        field === 'name' ? editing.draft.name.trim() : blank(editing.draft[field]),
      ]),
    );
    const close = () => {
      setEditing(undefined);
    };
    if (editing.vendor === null) {
      const body: Record<string, unknown> = Object.fromEntries(
        Object.entries(all).filter(([, v]) => v !== null),
      );
      if (editing.draft.kind !== 'external') body.kind = editing.draft.kind; // the default
      if (editing.draft.owner_id !== null) body.owner_id = editing.draft.owner_id;
      if (editing.draft.category_ids.length > 0) body.category_ids = editing.draft.category_ids;
      for (const [field] of DETAILS) {
        const value = blank(editing.draft[field]);
        if (value !== null) body[field] = value;
      }
      if (editing.draft.payment_terms_days !== null) {
        body.payment_terms_days = editing.draft.payment_terms_days;
      }
      change.mutate(
        { kind: 'create', key: editing.key, body: body as never },
        { onSuccess: close, onError: show },
      );
      return;
    }
    const before = draftOf(editing.vendor);
    const body: Record<string, unknown> = Object.fromEntries(
      FIELDS.filter(([field]) => editing.draft[field] !== before[field]).map(([field]) => [
        field,
        all[field],
      ]),
    );
    if (editing.draft.is_active !== before.is_active) body.is_active = editing.draft.is_active;
    if (editing.draft.kind !== before.kind) body.kind = editing.draft.kind;
    if (editing.draft.owner_id !== before.owner_id) body.owner_id = editing.draft.owner_id;
    if (!sameIds(editing.draft.category_ids, before.category_ids)) {
      body.category_ids = editing.draft.category_ids;
    }
    for (const [field] of DETAILS) {
      if (editing.draft[field] !== before[field]) body[field] = blank(editing.draft[field]);
    }
    if (editing.draft.payment_terms_days !== before.payment_terms_days) {
      body.payment_terms_days = editing.draft.payment_terms_days;
    }
    if (editing.vendor.bank_details_allowed) {
      for (const [field] of BANK) {
        if (editing.draft[field] !== before[field]) body[field] = blank(editing.draft[field]);
      }
      if (editing.draft.remove_iban) body.bank_iban = null;
      else if (editing.draft.bank_iban.trim() !== '')
        body.bank_iban = editing.draft.bank_iban.trim();
    }
    change.mutate(
      { kind: 'update', id: editing.vendor.id, version: editing.vendor.version, body },
      { onSuccess: close, onError: show },
    );
  };
  // The server's count when it gives one, else the rows when they are all loaded.
  const total =
    vendors.data === undefined
      ? undefined
      : (vendors.data.pages[0]?.estimated_total ?? (vendors.hasNextPage ? undefined : rows.length));
  return (
    <ListPage
      testId="vendors-page"
      header={
        <PageHeader
          title={t('assets.record.vendors')}
          back={{ label: t('nav.assets'), onClick: () => void navigate('/assets') }}
          count={total === undefined ? undefined : String(total)}
          extra={
            <Flex gap={8} wrap>
              <Link to="/assets/vendors/documents-expiring" data-testid="vendor-expiring-link">
                {t('vendor.expiring.title')}
              </Link>
              {canManage && (
                <Link to="/assets/vendors/categories" data-testid="vendor-categories-link">
                  {t('vendor.categories_admin.open')}
                </Link>
              )}
              {canAdd && (
                <WriteButton
                  type="primary"
                  onClick={() => {
                    open(null);
                  }}
                  data-testid="vendor-add"
                >
                  {t('actions.add')}
                </WriteButton>
              )}
            </Flex>
          }
        />
      }
    >
      <Table<Vendor>
        size="small"
        rowKey="id"
        pagination={false}
        loading={vendors.isLoading}
        dataSource={rows}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: <EmptyText>{t('assets.record.no_vendors')}</EmptyText> }}
        columns={[
          {
            key: 'name',
            title: t('settings.name'),
            render: (_: unknown, vendor: Vendor) => (
              <Flex gap={8} align="center">
                {/* Its own page: its contracts and assets (REQ-PUR-001 AC1). */}
                <Link to={`/assets/vendors/${vendor.id}`} data-testid={`vendor-name-${vendor.id}`}>
                  <CellText title={vendor.name}>{vendor.name}</CellText>
                </Link>
                {!vendor.is_active && (
                  <ToneTag tone="default">{t('assets.record.inactive')}</ToneTag>
                )}
                {vendor.kind === 'internal' && (
                  <ToneTag tone="info" testId={`vendor-internal-${vendor.id}`}>
                    {t('vendor_kind.internal')}
                  </ToneTag>
                )}
              </Flex>
            ),
          },
          {
            key: 'categories',
            title: t('vendor.categories'),
            render: (_: unknown, vendor: Vendor) => (
              <Flex gap={4} wrap>
                {(vendor.category_ids ?? []).map((id) => (
                  <ToneTag key={id} tone={categoryTone(categoryById.get(id))}>
                    {categoryName(t, locale, categoryById.get(id))}
                  </ToneTag>
                ))}
              </Flex>
            ),
          },
          {
            key: 'contact',
            title: t('assets.record.contact_person'),
            render: (_: unknown, vendor: Vendor) => (
              <CellText>{vendor.contact_person ?? ''}</CellText>
            ),
          },
          {
            key: 'email',
            title: t('assets.record.email'),
            render: (_: unknown, vendor: Vendor) => <bdi dir="ltr">{vendor.email ?? ''}</bdi>,
          },
          {
            key: 'phone',
            title: t('assets.record.phone'),
            render: (_: unknown, vendor: Vendor) => <bdi dir="ltr">{vendor.phone ?? ''}</bdi>,
          },
          {
            key: 'actions',
            title: <span className="sr-only">{t('assets.admin.actions')}</span>,
            render: (_: unknown, vendor: Vendor) =>
              canManage && (
                <Flex gap={4} justify="end">
                  <Button
                    type="link"
                    onClick={() => {
                      open(vendor);
                    }}
                    data-testid={`vendor-edit-${vendor.id}`}
                  >
                    {t('actions.edit')}
                  </Button>
                  <Popconfirm
                    title={t('assets.admin.delete_confirm', { name: vendor.name })}
                    okText={t('actions.delete')}
                    cancelText={t('actions.cancel')}
                    onConfirm={() => {
                      change.mutate(
                        { kind: 'delete', id: vendor.id, version: vendor.version },
                        { onError: reportError },
                      );
                    }}
                  >
                    <Button type="link" danger>
                      {t('actions.delete')}
                    </Button>
                  </Popconfirm>
                </Flex>
              ),
          },
        ]}
      />
      <Modal
        open={editing !== undefined}
        width={640}
        title={
          editing?.vendor === null ? t('assets.record.add_vendor') : t('assets.record.edit_vendor')
        }
        okText={t('actions.save')}
        cancelText={t('actions.cancel')}
        onOk={save}
        onCancel={() => {
          setEditing(undefined);
        }}
        confirmLoading={change.isPending}
        destroyOnHidden
        data-testid="vendor-dialog"
      >
        {editing !== undefined && (
          <Form layout="vertical">
            <Problems problems={problems} testId="vendor-problems" />
            {FIELDS.map(([field, max]) => (
              <Form.Item
                key={field}
                label={t(`assets.record.${field === 'name' ? 'vendor_name' : field}`)}
                htmlFor={`vendor-${field}`}
                required={field === 'name'}
                {...(field === 'name' &&
                editing.checked === true &&
                editing.draft.name.trim() === ''
                  ? {
                      validateStatus: 'error' as const,
                      help: (
                        <span data-testid="vendor-name-needed">
                          {t('errors.field.name_required')}
                        </span>
                      ),
                    }
                  : {})}
              >
                {field === 'address' || field === 'description' ? (
                  <Input.TextArea
                    id={`vendor-${field}`}
                    dir="auto"
                    rows={2}
                    count={lengthLimit(max)}
                    value={editing.draft[field]}
                    onChange={(event) => {
                      setEditing({
                        ...editing,
                        draft: { ...editing.draft, [field]: event.target.value },
                      });
                    }}
                  />
                ) : (
                  <Input
                    id={`vendor-${field}`}
                    dir={
                      ['email', 'phone', 'fax', 'website', 'currency'].includes(field)
                        ? 'ltr'
                        : 'auto'
                    }
                    count={lengthLimit(max)}
                    value={editing.draft[field]}
                    onChange={(event) => {
                      const value =
                        field === 'currency'
                          ? event.target.value.toUpperCase()
                          : event.target.value;
                      setEditing({ ...editing, draft: { ...editing.draft, [field]: value } });
                    }}
                    data-testid={`vendor-${field}`}
                  />
                )}
              </Form.Item>
            ))}
            <Form.Item label={t('vendor.kind_field')} htmlFor="vendor-kind">
              <Select<VendorKind>
                id="vendor-kind"
                value={editing.draft.kind}
                onChange={(kind) => {
                  setEditing({ ...editing, draft: { ...editing.draft, kind } });
                }}
                options={KINDS.map((kind) => ({ value: kind, label: t(`vendor_kind.${kind}`) }))}
                data-testid="vendor-kind"
              />
            </Form.Item>
            <Form.Item
              label={t('vendor.owner')}
              htmlFor="vendor-owner"
              extra={t('vendor.owner_help')}
            >
              <UserPicker
                id="vendor-owner"
                value={editing.draft.owner_id}
                onChange={(owner) => {
                  setEditing({ ...editing, draft: { ...editing.draft, owner_id: owner ?? null } });
                }}
                testId="vendor-owner"
                ariaLabel={t('vendor.owner')}
              />
            </Form.Item>
            <Form.Item label={t('vendor.categories')} htmlFor="vendor-categories">
              <Select<string[]>
                id="vendor-categories"
                mode="multiple"
                value={editing.draft.category_ids}
                onChange={(ids) => {
                  setEditing({ ...editing, draft: { ...editing.draft, category_ids: ids } });
                }}
                optionFilterProp="label"
                // A retired category stays while the vendor has it; it is never offered anew.
                options={(categories.data ?? [])
                  .filter((c) => c.is_active || editing.draft.category_ids.includes(c.id))
                  .map((c) => ({ value: c.id, label: categoryName(t, locale, c) }))}
                data-testid="vendor-categories"
              />
            </Form.Item>
            <VendorDetailFields
              draft={editing.draft}
              onChange={(draft) => {
                setEditing({ ...editing, draft });
              }}
            />
            {editing.vendor?.bank_details_allowed === true && (
              <VendorBankFields
                draft={editing.draft}
                last4={editing.vendor.bank_iban_last4 ?? null}
                onChange={(draft) => {
                  setEditing({ ...editing, draft });
                }}
              />
            )}
            {editing.vendor !== null && (
              <Checkbox
                checked={editing.draft.is_active}
                onChange={(event) => {
                  setEditing({
                    ...editing,
                    draft: { ...editing.draft, is_active: event.target.checked },
                  });
                }}
                data-testid="vendor-active"
              >
                {t('assets.record.active_help')}
              </Checkbox>
            )}
          </Form>
        )}
      </Modal>
    </ListPage>
  );
}

interface SectionProps {
  draft: Draft;
  onChange: (draft: Draft) => void;
}

/** Item 34 S3: tax numbers, payment terms and the structured address. */
function VendorDetailFields({ draft, onChange }: SectionProps) {
  const t = useLabel();
  const text = (field: Detail, max: number) => (
    <Form.Item
      key={field}
      label={t(`vendor.field.${field}`)}
      // An acronym kept as is (Haider, 12-14) carries its full meaning in a tooltip.
      tooltip={field === 'ntn' ? t('vendor.field.ntn_meaning') : undefined}
      htmlFor={`vendor-${field}`}
    >
      <Input
        id={`vendor-${field}`}
        dir={LTR_DETAILS.has(field) ? 'ltr' : 'auto'}
        count={lengthLimit(max)}
        value={draft[field]}
        onChange={(event) => {
          const value = field === 'country' ? event.target.value.toUpperCase() : event.target.value;
          onChange({ ...draft, [field]: value });
        }}
        data-testid={`vendor-${field}`}
      />
    </Form.Item>
  );
  return (
    <>
      <Typography.Title level={5} data-testid="vendor-section-tax">
        {t('vendor.section.tax_payment')}
      </Typography.Title>
      {text('ntn', 32)}
      {text('sales_tax_number', 32)}
      <Form.Item
        label={t('vendor.field.payment_terms_days')}
        htmlFor="vendor-payment_terms_days"
        extra={t('vendor.field.payment_terms_days_help')}
      >
        <InputNumber
          id="vendor-payment_terms_days"
          min={0}
          max={365}
          precision={0}
          value={draft.payment_terms_days}
          onChange={(days) => {
            onChange({ ...draft, payment_terms_days: days ?? null });
          }}
          data-testid="vendor-payment_terms_days"
        />
      </Form.Item>
      {text('payment_terms_note', 200)}
      <Typography.Title level={5} data-testid="vendor-section-address">
        {t('vendor.section.address')}
      </Typography.Title>
      {ADDRESS.map(([field, max]) => text(field, max))}
    </>
  );
}

/** Bank details (D-256): the bank right only; the IBAN by its last four, never read back. */
function VendorBankFields({ draft, last4, onChange }: SectionProps & { last4: string | null }) {
  const t = useLabel();
  return (
    <>
      <Typography.Title level={5} data-testid="vendor-section-bank">
        {t('vendor.section.bank')}
      </Typography.Title>
      {BANK.map(([field, max]) => (
        <Form.Item key={field} label={t(`vendor.field.${field}`)} htmlFor={`vendor-${field}`}>
          <Input
            id={`vendor-${field}`}
            dir="auto"
            count={lengthLimit(max)}
            value={draft[field]}
            onChange={(event) => {
              onChange({ ...draft, [field]: event.target.value });
            }}
            data-testid={`vendor-${field}`}
          />
        </Form.Item>
      ))}
      <Form.Item
        label={t('vendor.field.bank_iban')}
        tooltip={t('vendor.field.bank_iban_meaning')}
        htmlFor="vendor-bank_iban"
        extra={
          last4 === null
            ? t('vendor.field.bank_iban_help_new')
            : t('vendor.field.bank_iban_help_stored', { last4 })
        }
      >
        <Input
          id="vendor-bank_iban"
          dir="ltr"
          autoComplete="off"
          disabled={draft.remove_iban}
          placeholder={last4 === null ? undefined : `•••• ${last4}`}
          value={draft.bank_iban}
          onChange={(event) => {
            onChange({ ...draft, bank_iban: event.target.value.toUpperCase() });
          }}
          data-testid="vendor-bank_iban"
        />
      </Form.Item>
      {last4 !== null && (
        <Checkbox
          checked={draft.remove_iban}
          onChange={(event) => {
            onChange({ ...draft, remove_iban: event.target.checked, bank_iban: '' });
          }}
          data-testid="vendor-remove-iban"
        >
          {t('vendor.field.bank_iban_remove')}
        </Checkbox>
      )}
    </>
  );
}
