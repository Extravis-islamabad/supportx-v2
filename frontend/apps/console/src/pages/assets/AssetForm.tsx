import {
  Alert,
  Button,
  DatePicker,
  Flex,
  Form,
  Input,
  InputNumber,
  Select,
  TreeSelect,
} from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useMemo, useState } from 'react';
import { Link } from 'react-router';

import {
  useAssetProduct,
  useAssetProducts,
  useAssetProductTypes,
  useCustomFields,
  useTenantSettings,
  useUnits,
  useVendors,
} from '@supportx/api-client';
import { lengthLimit, pickerFormat, useAccess, useAppearance, useLabel } from '@supportx/ui';

import { useDebounced } from '../../useDebounced';
import { CustomFieldControl } from '../customFields/fields';
import { fieldName } from '../customFields/values';
import { nameOf } from '../admin/assets/shared';
import { typeTree, type TypeNode } from '../admin/assets/tree';
import { CostCentrePicker } from '../costCentres/CostCentrePicker';
import type { AssetDraft } from './draft';

// Where the asset is (BID-005): typed in the user's own script, so the direction follows it.
const WHERE = new Set(['location', 'building', 'floor', 'room']);

/**
 * The asset's fields. The product picker is grouped by product type; only active vendors are
 * offered, except the one the asset already names (REQ-PUR-001 AC2). The tag may stay empty on
 * a new asset: the server gives the next one of the pattern (REQ-AST-008).
 */
export function AssetFields({
  draft,
  onChange,
  creating,
}: {
  draft: AssetDraft;
  onChange: (next: AssetDraft) => void;
  creating: boolean;
}) {
  const t = useLabel();
  const access = useAccess();
  const { locale, dates } = useAppearance();
  const types = useAssetProductTypes();
  // Searching picker: the server finds products by name, manufacturer or part number, a page
  // at a time (scrolling loads more); the current one is fetched on its own if not loaded.
  const [productSearch, setProductSearch] = useState('');
  const searched = useDebounced(productSearch, 250);
  const products = useAssetProducts({ search: searched === '' ? undefined : searched });
  const current = useAssetProduct(draft.product_id === '' ? undefined : draft.product_id);
  const vendors = useVendors(false);
  // The tenant's asset custom fields (migration 0083): every active one, in its order.
  const custom = useCustomFields('asset');
  const customFields = (custom.data ?? [])
    .filter((f) => !f.retired && !f.removed)
    .sort((a, b) => a.sort_order - b.sort_order);
  const productChoices = useMemo(() => {
    const rows = products.data?.pages.flatMap((p) => p.items) ?? [];
    const walk = (nodes: TypeNode[]): object[] =>
      nodes.flatMap((node) => {
        const own = [
          ...rows,
          ...(current.data !== undefined && !rows.some((p) => p.id === current.data.id)
            ? [current.data]
            : []),
        ]
          .filter((p) => p.product_type_id === node.id)
          .map((p) => ({ value: p.id, title: p.name }));
        const below = walk(node.children ?? []);
        if (own.length === 0 && below.length === 0) return [];
        return [
          {
            value: `type:${node.id}`,
            title: nameOf(node.names, locale),
            selectable: false,
            children: [...own, ...below],
          },
        ];
      });
    return walk(typeTree(types.data ?? []));
  }, [products.data, current.data, types.data, locale]);
  // No products at all (not merely none matching a search): an empty picker would leave the
  // person stuck, so the form says where products come from (QA10-P4-38), with a link for an
  // admin who may open the asset catalogue (its configure right, as the setup map asks).
  const noProducts =
    searched === '' &&
    products.data !== undefined &&
    products.data.pages.every((p) => p.items.length === 0) &&
    current.data === undefined;
  const mayConfigure = access.can('config.assets') || access.can('settings.manage');
  const seesMoney = access.can('assets.view_financials');
  // D-253: an asset is priced in the tenant's base currency, never another (totals add up).
  const base = useTenantSettings().data?.base_currency;
  const otherCurrency =
    base !== undefined && draft.currency !== '' && draft.currency.toUpperCase() !== base;
  const vendorChoices = (vendors.data?.pages.flatMap((p) => p.items) ?? [])
    .filter((v) => v.is_active || v.id === draft.vendor_id)
    .map((v) => ({ value: v.id, label: v.name }));
  // Its managing group (0183, D-172): who reaches it at `group` scope. Groups are listed for
  // those who may view them; the saved one still shows by its ID's choice otherwise.
  const groups = useUnits('groups', access.can('groups.view'));
  const sites = useUnits('sites');
  const groupChoices = (groups.data ?? []).map((g) => ({ value: g.id, label: g.name }));
  const set = (patch: Partial<AssetDraft>) => {
    onChange({ ...draft, ...patch });
  };
  const text = (
    field:
      'tag' | 'serial_number' | 'barcode' | 'location' | 'building' | 'floor' | 'room' | 'gl_code',
    max: number,
  ) => (
    <Form.Item label={t(`assets.record.${field}`)} htmlFor={`asset-${field}`}>
      <Input
        id={`asset-${field}`}
        dir={WHERE.has(field) ? 'auto' : 'ltr'}
        count={lengthLimit(max)}
        placeholder={field === 'tag' && creating ? t('assets.record.tag_auto') : undefined}
        value={draft[field]}
        onChange={(event) => {
          set({ [field]: event.target.value });
        }}
        data-testid={`asset-${field}`}
      />
    </Form.Item>
  );
  const amount = (field: 'purchase_price' | 'purchase_tax') => (
    <Form.Item label={t(`assets.record.${field}`)} htmlFor={`asset-${field}`}>
      <InputNumber<string>
        id={`asset-${field}`}
        stringMode
        min="0"
        step="0.01"
        precision={2}
        value={draft[field]}
        onChange={(value) => {
          set({ [field]: value === '' ? null : value });
        }}
        style={{ width: 160 }}
        data-testid={`asset-${field}`}
      />
    </Form.Item>
  );
  const day = (field: 'acquired_on' | 'warranty_expires_on') => (
    <Form.Item label={t(`assets.record.${field}`)} htmlFor={`asset-${field}`}>
      <DatePicker
        id={`asset-${field}`}
        value={draft[field] === null ? null : dayjs(draft[field])}
        format={pickerFormat(dates, false)}
        onChange={(value: Dayjs | null) => {
          // Cleared: antd passes null although its types say otherwise.
          set({ [field]: value?.format('YYYY-MM-DD') ?? null });
        }}
        data-testid={`asset-${field}`}
      />
    </Form.Item>
  );
  return (
    <Form layout="vertical">
      <Form.Item label={t('assets.record.name')} htmlFor="asset-name" required>
        <Input
          id="asset-name"
          dir="auto"
          count={lengthLimit(200)}
          value={draft.name}
          onChange={(event) => {
            set({ name: event.target.value });
          }}
          data-testid="asset-name"
        />
      </Form.Item>
      <Form.Item
        label={t('assets.record.product')}
        htmlFor="asset-product"
        required
        extra={
          noProducts ? (
            <span data-testid="asset-products-none">
              {t('assets.record.products_none_hint')}{' '}
              {mayConfigure && (
                <Link to="/admin/assets?tab=products" data-testid="asset-products-open">
                  {t('assets.record.products_open')}
                </Link>
              )}
            </span>
          ) : undefined
        }
      >
        <TreeSelect
          id="asset-product"
          aria-label={t('assets.record.product')}
          showSearch
          searchValue={productSearch}
          onSearch={setProductSearch}
          filterTreeNode={false}
          treeDefaultExpandAll
          loading={products.isFetching}
          notFoundContent={t('assets.record.no_products')}
          onPopupScroll={(event) => {
            const box = event.currentTarget;
            if (box.scrollTop + box.clientHeight >= box.scrollHeight - 24 && products.hasNextPage) {
              void products.fetchNextPage();
            }
          }}
          value={draft.product_id === '' ? undefined : draft.product_id}
          treeData={productChoices}
          onChange={(id: string) => {
            set({ product_id: id });
          }}
          data-testid="asset-product"
        />
      </Form.Item>
      <Flex gap={16} wrap>
        {text('tag', 120)}
        {text('serial_number', 120)}
        {text('barcode', 120)}
      </Flex>
      <Form.Item label={t('assets.record.vendor')} htmlFor="asset-vendor">
        <Select
          id="asset-vendor"
          aria-label={t('assets.record.vendor')}
          allowClear
          showSearch
          optionFilterProp="label"
          value={draft.vendor_id ?? undefined}
          options={vendorChoices}
          onChange={(id: string | undefined) => {
            set({ vendor_id: id ?? null });
          }}
          data-testid="asset-vendor"
        />
      </Form.Item>
      <Form.Item label={t('assets.record.managed_by_group')} htmlFor="asset-managed-by-group">
        <Select
          id="asset-managed-by-group"
          aria-label={t('assets.record.managed_by_group')}
          allowClear
          showSearch
          optionFilterProp="label"
          value={draft.managed_by_group_id ?? undefined}
          options={groupChoices}
          onChange={(id: string | undefined) => {
            set({ managed_by_group_id: id ?? null });
          }}
          data-testid="asset-managed-by-group"
        />
      </Form.Item>
      <Flex gap={16} wrap>
        {/* D-157: the price and tax are money: only people who may see it set them. */}
        {seesMoney && amount('purchase_price')}
        {seesMoney && amount('purchase_tax')}
        <Form.Item
          label={t('assets.admin.currency')}
          htmlFor="asset-currency"
          extra={t('assets.admin.currency_base_help')}
        >
          {/* D-253: the base currency, shown, never typed. */}
          <Input
            id="asset-currency"
            dir="ltr"
            readOnly
            value={draft.currency !== '' ? draft.currency : (base ?? '')}
            style={{ width: 96 }}
            data-testid="asset-currency"
          />
        </Form.Item>
      </Flex>
      {otherCurrency && (
        // An asset priced before D-253 in another currency: say so, and offer the base one.
        <Alert
          type="warning"
          showIcon
          style={{ marginBlockEnd: 16 }}
          message={t('assets.admin.currency_other', { currency: draft.currency, base })}
          action={
            <Button
              size="small"
              onClick={() => {
                // The old amount was in another currency: never relabel it, enter it again.
                set({ currency: base, purchase_price: null, purchase_tax: null });
              }}
              data-testid="asset-currency-use-base"
            >
              {t('assets.admin.currency_use_base', { base })}
            </Button>
          }
          data-testid="asset-currency-other"
        />
      )}
      <Flex gap={16} wrap>
        {day('acquired_on')}
        {day('warranty_expires_on')}
      </Flex>
      {/* REQ-AST-038: the GL code comes from the product when left empty on a new asset. */}
      <Flex gap={16} wrap>
        <CostCentrePicker
          value={draft.cost_centre_id}
          onChange={(cost_centre_id) => {
            set({ cost_centre_id });
          }}
        />
        {text('gl_code', 40)}
      </Flex>
      {/* BID-005 (0293): its site and where in it; `location` for anything finer (a desk). */}
      <Flex gap="small" wrap>
        <Form.Item
          label={t('assets.record.site_id')}
          htmlFor="asset-site_id"
          style={{ flex: '1 1 200px' }}
        >
          <Select
            id="asset-site_id"
            allowClear
            showSearch
            optionFilterProp="label"
            value={draft.site_id ?? undefined}
            onChange={(value: string | undefined) => {
              set({ site_id: value ?? null });
            }}
            options={(sites.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
            data-testid="asset-site"
          />
        </Form.Item>
        {text('building', 100)}
        {text('floor', 40)}
        {text('room', 60)}
      </Flex>
      {text('location', 200)}
      <Form.Item label={t('assets.admin.description')} htmlFor="asset-description">
        <Input.TextArea
          id="asset-description"
          dir="auto"
          rows={3}
          count={lengthLimit(2000)}
          value={draft.description}
          onChange={(event) => {
            set({ description: event.target.value });
          }}
        />
      </Form.Item>
      {customFields.map((field) => {
        const id = `asset-custom-${field.key}`;
        return (
          <Form.Item
            key={field.key}
            label={fieldName(field, locale)}
            htmlFor={id}
            required={field.validation.required}
          >
            <CustomFieldControl
              id={id}
              field={field}
              value={draft.custom[field.key] ?? null}
              onChange={(next) => {
                set({ custom: { ...draft.custom, [field.key]: next } });
              }}
              testId={id}
              ariaLabel={fieldName(field, locale)}
            />
          </Form.Item>
        );
      })}
    </Form>
  );
}
