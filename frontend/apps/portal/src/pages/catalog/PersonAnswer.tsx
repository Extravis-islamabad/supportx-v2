import { Select } from 'antd';
import { useState } from 'react';

import { usePortalPeople } from '@supportx/api-client';
import { useLabel } from '@supportx/ui';

// Names seen in this tab (a search's results, the person chosen), so a chosen answer keeps its
// name when the search moves on. An answer restored from a draft or the cart may have no name
// here yet: it shows "Chosen person", never its ID (rule d).
const seen = new Map<string, string>();

/**
 * A "person" question on a portal request form (the D-237 picker): search people by name. Who
 * can be found is the tenant's scope, decided on the server; names only, never contact details.
 */
export function PersonAnswer({
  id,
  value,
  onChange,
  disabled,
}: {
  id: string;
  value: string | null;
  onChange: (person: string | null) => void;
  disabled: boolean;
}) {
  const t = useLabel();
  const [search, setSearch] = useState('');
  const found = usePortalPeople(search);
  for (const person of found.data?.items ?? []) seen.set(person.id, person.display_name);
  const options = (found.data?.items ?? []).map((p) => ({ value: p.id, label: p.display_name }));
  if (value !== null && !options.some((o) => o.value === value)) {
    options.unshift({ value, label: seen.get(value) ?? t('portal.person.chosen') });
  }
  return (
    <Select
      id={id}
      showSearch
      allowClear
      disabled={disabled}
      value={value ?? undefined}
      placeholder={t('portal.person.search')}
      aria-label={t('portal.person.search')}
      filterOption={false}
      onSearch={setSearch}
      onChange={(person: string | undefined) => {
        onChange(person ?? null);
      }}
      notFoundContent={
        <span data-testid="portal-person-none">
          {search.trim().length < 2 ? t('portal.report.type_two') : t('portal.person.nobody')}
        </span>
      }
      loading={found.isFetching}
      options={options}
      data-testid="portal-person-answer"
    />
  );
}
