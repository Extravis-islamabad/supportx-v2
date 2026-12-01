import { Select } from 'antd';
import { useState } from 'react';

import {
  useAssetPicker,
  useCiPicker,
  useStructure,
  useUnits,
  type CatalogQuestion,
} from '@supportx/api-client';

import { useLabel } from '../appearance';
import type { QuestionValue } from './answers';

// A lookup question's input (WP-047b S2c; REQ-CAT-009): records the person filling the form may
// see, from the owning module's own picker (assets, CMDB, sites, departments), each of which
// decides on the server what it offers. An asset question scoped to "mine" offers the
// requested-for person's own assets (AC1) through the assets picker's `for_user`, which gives
// someone else's only to people who may see them. The server checks every answer again.

// The server's MAX_LOOKUPS (service_catalog/domain/items.py): a lookup names at most 10 records.
const MAX_LOOKUPS = 10;

interface Option {
  value: string;
  label: string;
  'aria-label': string;
}

function useOptions(
  kind: string,
  search: string,
  forUser: string | null,
  opened: boolean,
): { options: Option[]; loading: boolean; fallback: boolean } {
  const assets = useAssetPicker(search, forUser, opened && kind === 'asset');
  // The coordinator's condition 1: when the picker offers nothing of the requested-for person's
  // (the submitter may not see them), the submitter's own are offered, as the server accepts.
  const fallback =
    forUser !== null && kind === 'asset' && assets.isSuccess && assets.data.length === 0;
  const own = useAssetPicker(search, null, opened && fallback);
  const cis = useCiPicker(search, undefined, opened && kind === 'ci');
  const sites = useUnits('sites', opened && kind === 'site');
  const departments = useStructure('departments', opened && kind === 'department', true);
  // Sites and departments come as whole lists: typing narrows them here (lane C's #659 review).
  const words = search.trim().toLocaleLowerCase();
  const matching = (options: Option[]) =>
    words === '' ? options : options.filter((o) => o.label.toLocaleLowerCase().includes(words));
  const option = (value: string, label: string): Option => ({
    value,
    label,
    'aria-label': label,
  });
  switch (kind) {
    case 'asset':
      return {
        options: ((fallback ? own.data : assets.data) ?? []).map((a) =>
          option(a.id, a.tag != null && a.tag !== '' ? `${a.tag} · ${a.name}` : a.name),
        ),
        loading: assets.isFetching || own.isFetching,
        fallback,
      };
    case 'ci':
      return {
        options: (cis.data?.items ?? []).map((c) => option(c.id, `${c.display_id} · ${c.name}`)),
        loading: cis.isFetching,
        fallback: false,
      };
    case 'site':
      return {
        options: matching((sites.data ?? []).map((s) => option(s.id, s.name))),
        loading: sites.isFetching,
        fallback: false,
      };
    default:
      return {
        options: matching(
          (departments.data ?? []).filter((d) => !d.disabled).map((d) => option(d.id, d.name)),
        ),
        loading: departments.isFetching,
        fallback: false,
      };
  }
}

export function LookupField({
  question,
  value,
  onChange,
  forUser,
  disabled = false,
  id,
  label,
}: {
  question: CatalogQuestion;
  value: QuestionValue;
  onChange: (value: QuestionValue) => void;
  /** The requested-for person, for an asset question scoped to "mine" (null: the signed-in). */
  forUser: string | null;
  disabled?: boolean;
  id: string;
  label: string;
}) {
  const t = useLabel();
  const [opened, setOpened] = useState(false);
  const [search, setSearch] = useState('');
  const mine = question.kind === 'asset' && question.scope === 'mine';
  const found = useOptions(question.kind, search, mine ? forUser : null, opened);
  const many = question.multiple === true;
  const chosen = Array.isArray(value)
    ? value.filter((v): v is string => typeof v === 'string')
    : typeof value === 'string'
      ? value
      : undefined;
  return (
    <Select
      id={id}
      data-testid={id}
      aria-label={label}
      mode={many ? 'multiple' : undefined}
      maxCount={many ? MAX_LOOKUPS : undefined}
      allowClear
      showSearch
      filterOption={false}
      onSearch={setSearch}
      disabled={disabled}
      value={chosen}
      onChange={(next: string | string[] | undefined) => {
        onChange(next ?? null);
      }}
      onOpenChange={(open) => {
        if (open) setOpened(true);
      }}
      loading={found.loading}
      notFoundContent={found.loading ? undefined : t('catalog.lookup.none')}
      placeholder={t(
        found.fallback
          ? 'catalog.lookup.own'
          : mine
            ? 'catalog.lookup.mine'
            : 'catalog.lookup.search',
      )}
      options={found.options}
      style={{ width: '100%' }}
    />
  );
}
