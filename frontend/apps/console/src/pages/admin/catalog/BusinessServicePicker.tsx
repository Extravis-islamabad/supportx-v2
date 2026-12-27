import { Select } from 'antd';
import { useMemo, useState } from 'react';

import { useCi, useCiPicker, useCiTypes } from '@supportx/api-client';
import { useLabel } from '@supportx/ui';

import { SEARCH_DELAY_MS, useDebounced } from '../../../useDebounced';

const BUSINESS_SERVICE = 'business_service'; // cmdb's built-in type

/**
 * The item's business service (WP-047b S3; REQ-CAT-029): a CI of the business service type, by
 * name or ID, through cmdb's picker (so end-of-life CIs follow the tenant's picker rule). The
 * server checks the choice again; the saved one shows by name, never by its ID (rule 5d).
 */
export function BusinessServicePicker({
  value,
  onChange,
}: {
  value: string | null;
  onChange: (id: string | null) => void;
}) {
  const t = useLabel();
  const [search, setSearch] = useState('');
  const [opened, setOpened] = useState(false);
  const q = useDebounced(search.trim(), SEARCH_DELAY_MS);
  const types = useCiTypes(opened);
  const typeId = types.data?.items.find((type) => type.api_name === BUSINESS_SERVICE)?.id;
  const picker = useCiPicker(q, typeId, opened && typeId !== undefined);
  const saved = useCi(value ?? undefined);
  const options = useMemo(() => {
    const found = (picker.data?.items ?? []).map((ci) => ({
      value: ci.id,
      label: [ci.display_id, ci.name].filter(Boolean).join(' · '),
    }));
    if (value !== null && !found.some((o) => o.value === value)) {
      const ci = saved.data;
      found.unshift({
        value,
        // While it loads it is not yet known whether the reader may see it (lane C, #936).
        label: saved.isPending
          ? t('shell.loading')
          : ci === undefined
            ? t('catalog_tech.ci_hidden')
            : [ci.display_id, ci.name].filter(Boolean).join(' · '),
      });
    }
    return found;
  }, [picker.data, saved.data, saved.isPending, value, t]);
  return (
    <Select
      allowClear
      showSearch
      filterOption={false}
      value={value ?? undefined}
      onChange={(id?: string) => {
        onChange(id ?? null);
      }}
      onSearch={setSearch}
      onOpenChange={(open) => {
        if (open) setOpened(true);
      }}
      loading={picker.isFetching}
      placeholder={t('catalog_admin.business_service_placeholder')}
      notFoundContent={picker.isFetching ? undefined : t('cis.link.none_found')}
      options={options}
      style={{ width: '100%' }}
      aria-label={t('catalog_admin.business_service')}
      data-testid="cat-business-service"
    />
  );
}
