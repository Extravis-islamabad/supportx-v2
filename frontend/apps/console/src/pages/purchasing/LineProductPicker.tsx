import { Select } from 'antd';
import { useEffect, useMemo, useState } from 'react';

import {
  useAssetProducts,
  useConsumables,
  useSoftwareTitles,
  type PurchaseOrderLineKind,
} from '@supportx/api-client';
import { useAccess, useLabel } from '@supportx/ui';

import { PICKER_RIGHT } from './look';

// VMQA-62, option A (Haider 12-25): a line may name its catalogue product, so receiving makes the
// records: an asset product, a consumable, or a software title by the line's type. Optional:
// free text stays allowed (counted only, and the screens say so). Only what this reader may see:
// each list is the owning module's own read, under its own right (assets.view, software.view).

export interface PickedProduct {
  id: string;
  name: string;
}

interface Option {
  value: string;
  label: string;
}

function useDebounced(value: string, ms = 250): string {
  const [shown, setShown] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => {
      setShown(value);
    }, ms);
    return () => {
      clearTimeout(timer);
    };
  }, [value, ms]);
  return shown;
}

function useOptions(kind: PurchaseOrderLineKind, search: string, enabled: boolean): Option[] {
  const assets = useAssetProducts({ search }, enabled && kind === 'asset');
  const stock = useConsumables({ search }, enabled && kind === 'consumable');
  const titles = useSoftwareTitles('all', search, enabled && kind === 'software');
  return useMemo(() => {
    if (kind === 'asset') {
      return (assets.data?.pages ?? [])
        .flatMap((page) => page.items)
        .filter((p) => !p.hide_from_purchase_orders) // the catalogue's own "not for POs"
        .map((p) => ({ value: p.id, label: p.name }));
    }
    if (kind === 'consumable') {
      // A consumable line names the consumable itself (what receiving stocks).
      return (stock.data ?? []).map((c) => ({ value: c.id, label: c.product_name }));
    }
    if (kind === 'software') {
      return (titles.data?.pages ?? [])
        .flatMap((page) => page.items)
        .map((title) => ({ value: title.id, label: title.name }));
    }
    return [];
  }, [kind, assets.data, stock.data, titles.data]);
}

/**
 * The line's product, searched by name. `current` keeps an already chosen product shown even
 * when it is not on the loaded page. Hidden (returns null) for a service line, or for a reader
 * without the type's right: the line then stays free text.
 */
export function LineProductPicker({
  kind,
  value,
  current,
  onChange,
}: {
  kind: PurchaseOrderLineKind;
  value: string | null | undefined;
  current?: PickedProduct;
  onChange: (picked: PickedProduct | null) => void;
}) {
  const t = useLabel();
  const { can } = useAccess();
  const right = PICKER_RIGHT[kind];
  const allowed = right !== undefined && can(right);
  const [typed, setTyped] = useState('');
  const search = useDebounced(typed.trim());
  const found = useOptions(kind, search, allowed);
  const options = useMemo(
    () =>
      current !== undefined && !found.some((o) => o.value === current.id)
        ? [{ value: current.id, label: current.name }, ...found]
        : found,
    [found, current],
  );
  if (!allowed) return null;
  return (
    <Select<string>
      showSearch
      allowClear
      filterOption={false}
      value={value ?? undefined}
      placeholder={t(`purchase_order.line.product_placeholder.${kind}`)}
      aria-label={t('purchase_order.line.product')}
      notFoundContent={t('purchase_order.line.product_none')}
      options={options}
      onSearch={setTyped}
      onChange={(id) => {
        const chosen = options.find((o) => o.value === id);
        onChange(chosen === undefined ? null : { id: chosen.value, name: chosen.label });
      }}
      style={{ width: '100%' }}
      data-testid="purchase-order-line-product"
    />
  );
}
