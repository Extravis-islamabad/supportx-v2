import { Checkbox, Flex, Form, Select, Typography } from 'antd';
import { useState } from 'react';

import { useContracts, type SoftwareLicenceRow } from '@supportx/api-client';
import { useAccess, useLabel } from '@supportx/ui';

import { DepartmentPicker, SitePicker, UserPicker } from '../incidents/pickers';
import type { Draft } from './LicencesTab';

/**
 * BID-046: who owns a licence (its expiry reminders go to them), the department and site that
 * hold it, or the whole organisation, and the contract it comes under. The API takes and checks
 * them all; a contract the reader may not see reads "Restricted", never its name or ID.
 */
export function LicenceHolding({
  draft,
  set,
  row,
}: {
  draft: Draft;
  set: (patch: Partial<Draft>) => void;
  row: SoftwareLicenceRow | null;
}) {
  const t = useLabel();
  const access = useAccess();
  const seesContracts = access.can('contracts.view');
  const [search, setSearch] = useState('');
  const contracts = useContracts({ view: 'active', search, limit: 20 }, seesContracts);
  const found = (contracts.data?.pages ?? []).flatMap((page) => page.items);
  const options = found.map((c) => ({
    value: c.id,
    label: [c.display_id, c.name].filter(Boolean).join(' · '),
  }));
  if (
    row?.contract_id != null &&
    row.contract_name != null &&
    !options.some((o) => o.value === row.contract_id)
  ) {
    options.unshift({ value: row.contract_id, label: row.contract_name });
  }
  return (
    <>
      <Typography.Title level={5}>{t('software.licences.holding')}</Typography.Title>
      <Flex gap={12} wrap>
        <Form.Item
          label={t('software.licences.field.owner')}
          extra={t('software.licences.field.owner_help')}
          htmlFor="licence-owner"
          style={{ flex: '1 1 240px' }}
        >
          <UserPicker
            id="licence-owner"
            value={draft.owner_id}
            onChange={(owner_id) => {
              set({ owner_id });
            }}
            current={
              row?.owner_id != null && row.owner_name != null
                ? { id: row.owner_id, name: row.owner_name, email: null }
                : null
            }
            testId="licence-owner"
            ariaLabel={t('software.licences.field.owner')}
          />
        </Form.Item>
        <Form.Item
          label={t('software.licences.field.department')}
          htmlFor="licence-department"
          style={{ flex: '1 1 240px' }}
        >
          <DepartmentPicker
            id="licence-department"
            value={draft.department_id}
            onChange={(department_id) => {
              set({ department_id });
            }}
            testId="licence-department"
            ariaLabel={t('software.licences.field.department')}
          />
        </Form.Item>
      </Flex>
      <Flex gap={12} wrap align="center">
        <Form.Item
          label={t('software.licences.field.site')}
          htmlFor="licence-site"
          style={{ flex: '1 1 240px' }}
        >
          <SitePicker
            id="licence-site"
            value={draft.org_wide ? null : draft.site_id}
            disabled={draft.org_wide}
            onChange={(site_id) => {
              set({ site_id });
            }}
            testId="licence-site"
            ariaLabel={t('software.licences.field.site')}
          />
        </Form.Item>
        <Checkbox
          checked={draft.org_wide}
          onChange={(event) => {
            set({ org_wide: event.target.checked, site_id: null });
          }}
          data-testid="licence-org-wide"
        >
          {t('software.compliance.whole_organisation')}
        </Checkbox>
      </Flex>
      <Form.Item label={t('software.licences.field.contract')} htmlFor="licence-contract">
        {seesContracts ? (
          <Select
            id="licence-contract"
            allowClear
            showSearch
            filterOption={false}
            onSearch={setSearch}
            value={draft.contract_id ?? undefined}
            onChange={(id: string | undefined) => {
              set({ contract_id: id ?? null });
            }}
            options={options}
            aria-label={t('software.licences.field.contract')}
            data-testid="licence-contract"
          />
        ) : (
          <Typography.Text type="secondary" data-testid="licence-contract-restricted">
            {row?.contract_id != null ? t('software.licences.restricted') : ''}
          </Typography.Text>
        )}
      </Form.Item>
    </>
  );
}
