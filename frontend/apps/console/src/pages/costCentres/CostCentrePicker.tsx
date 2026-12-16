import { Form, Select } from 'antd';

import { useCostCentres } from '@supportx/api-client';
import { useAppearance, useLabel } from '@supportx/ui';

import { costCentreLabel } from './look';

/**
 * The organization's cost centres (WP-065 B7; D-231): the active ones, searched by code or name.
 * A retired one already on the record stays shown (by the record's own code) until changed.
 */
export function CostCentrePicker({
  value,
  onChange,
  currentCode,
  testId = 'cost-centre-picker',
}: {
  value: string | null;
  onChange: (value: string | null) => void;
  currentCode?: string | null;
  testId?: string;
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  const centres = useCostCentres();
  const options = (centres.data ?? []).map((c) => ({
    value: c.id,
    label: costCentreLabel(c, locale),
  }));
  if (value !== null && !options.some((o) => o.value === value)) {
    options.push({ value, label: currentCode ?? t('cost_centre.retired') });
  }
  return (
    <Form.Item
      label={t('assets.record.cost_centre')}
      htmlFor="asset-cost-centre"
      style={{ flex: '1 1 240px' }}
    >
      <Select
        id="asset-cost-centre"
        allowClear
        showSearch
        optionFilterProp="label"
        loading={centres.isPending}
        value={value ?? undefined}
        onChange={(next: string | undefined) => {
          onChange(next ?? null);
        }}
        options={options}
        data-testid={testId}
      />
    </Form.Item>
  );
}
