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
  id = 'asset-cost-centre',
  labelKey = 'assets.record.cost_centre',
}: {
  value?: string | null;
  onChange?: (value: string | null) => void;
  currentCode?: string | null;
  testId?: string;
  /** The field's ID and label: an asset's by default; a purchase order passes its own. */
  id?: string;
  labelKey?: string;
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  const centres = useCostCentres();
  const options = (centres.data ?? []).map((c) => ({
    value: c.id,
    label: costCentreLabel(c, locale),
  }));
  if (value != null && !options.some((o) => o.value === value)) {
    options.push({ value, label: currentCode ?? t('cost_centre.retired') });
  }
  return (
    <Form.Item label={t(labelKey)} htmlFor={id} style={{ flex: '1 1 240px' }}>
      <Select
        id={id}
        allowClear
        showSearch
        optionFilterProp="label"
        loading={centres.isPending}
        value={value ?? undefined}
        onChange={(next: string | undefined) => {
          onChange?.(next ?? null);
        }}
        options={options}
        data-testid={testId}
      />
    </Form.Item>
  );
}
