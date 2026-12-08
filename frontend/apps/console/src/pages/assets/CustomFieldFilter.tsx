import { App, DatePicker, Flex, Input, InputNumber, Select } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useEffect, useMemo, useRef, useState } from 'react';

import { useCustomFields, type CustomField, type FilterCondition } from '@supportx/api-client';
import { pickerFormat, useAppearance, useLabel } from '@supportx/ui';

import { useDebounced } from '../../useDebounced';
import { choiceName, fieldName } from '../customFields/values';
import {
  conditionOf,
  filterableFields,
  inputOf,
  isGoneField,
  type CustomFilterValue,
} from './customFilter';

// "Custom field = value" on the asset list (REQ-AST-004 AC3, the Release 1 slice): pick a live
// custom field, then a value with an input suited to its type. The condition goes into the
// list's filter (ANDed with the view, the tree node and the search), so "save as a view", the
// export and "select all N" carry it. A field removed meanwhile clears it with a notice.

/** A whole day of a date-and-time field, in the person's own time. */
const dayBounds = (day: string): [string, string] => [
  dayjs(day).startOf('day').toISOString(),
  dayjs(day).endOf('day').toISOString(),
];

export function CustomFieldFilter({
  onChange,
  listError,
}: {
  /** The condition to AND into the list's filter; null: none. */
  onChange: (condition: FilterCondition | null) => void;
  /** The list's own error: a 422 `unknown_field` on this field clears the condition. */
  listError: unknown;
}) {
  const t = useLabel();
  const { locale } = useAppearance();
  const { message } = App.useApp();
  const custom = useCustomFields('asset');
  const fields = useMemo(() => filterableFields(custom.data), [custom.data]);
  const [key, setKey] = useState<string>();
  const [value, setValue] = useState<CustomFilterValue>();
  const field = fields.find((f) => f.key === key);
  // The field and its value settle together (typing waits a moment), so a value is never sent
  // with another field's key.
  const chosen = useDebounced(
    useMemo(() => ({ key, value }), [key, value]),
    300,
  );
  // Cleared (by hand or because the field is gone): at once, never after the pause.
  const condition = useMemo(
    () =>
      key === undefined
        ? null
        : conditionOf(
            fields.find((f) => f.key === chosen.key),
            chosen.value,
            dayBounds,
          ),
    [fields, chosen, key],
  );
  useEffect(() => {
    onChange(condition);
  }, [condition, onChange]);
  // Hidden (the trash) or gone: its condition goes with it, never left on the list unseen.
  useEffect(
    () => () => {
      onChange(null);
    },
    [onChange],
  );
  // The field was removed, retired or sealed meanwhile (the list says so, or it left the live
  // list): the condition goes, and the person is told why. Cleared while rendering (React's
  // "adjust state on a change"); the notice is the effect.
  const gone =
    key !== undefined && (isGoneField(listError, key) || (custom.isSuccess && field === undefined));
  const [cleared, setCleared] = useState(0);
  const told = useRef(0);
  if (gone) {
    setKey(undefined);
    setValue(undefined);
    setCleared((n) => n + 1);
  }
  useEffect(() => {
    // Once per clearing (the effect also re-runs when the language or the app changes).
    if (cleared <= told.current) return;
    told.current = cleared;
    void message.warning(t('assets.custom_filter.removed'));
  }, [cleared, message, t]);
  if (fields.length === 0) return null;
  return (
    <Flex gap={8} wrap align="center" data-testid="assets-custom-filter">
      <Select
        allowClear
        showSearch
        optionFilterProp="label"
        aria-label={t('assets.custom_filter.field')}
        placeholder={t('assets.custom_filter.field')}
        value={field?.key}
        onChange={(next: string | undefined) => {
          setKey(next);
          setValue(undefined);
        }}
        options={fields.map((f) => ({ value: f.key, label: fieldName(f, locale) }))}
        style={{ minWidth: 160 }}
        data-testid="assets-custom-filter-field"
      />
      {field !== undefined && (
        <ValueInput field={field} value={value} onChange={setValue} locale={locale} />
      )}
    </Flex>
  );
}

function ValueInput({
  field,
  value,
  onChange,
  locale,
}: {
  field: CustomField;
  value: CustomFilterValue;
  onChange: (value: CustomFilterValue) => void;
  locale: string;
}) {
  const t = useLabel();
  const { dates } = useAppearance();
  const label = t('assets.custom_filter.value', { field: fieldName(field, locale) });
  const common = { 'aria-label': label, 'data-testid': 'assets-custom-filter-value' };
  switch (inputOf(field)) {
    case 'choices':
      return (
        <Select
          {...common}
          mode="multiple"
          allowClear
          maxTagCount="responsive"
          optionFilterProp="label"
          placeholder={t('assets.custom_filter.any_of')}
          value={Array.isArray(value) ? value : []}
          onChange={(next: string[]) => {
            onChange(next);
          }}
          options={field.choices
            .filter((c) => c.code != null)
            .map((c) => ({
              value: c.code ?? '',
              label: choiceName(t, field, c.code ?? '', locale),
            }))}
          style={{ minWidth: 180 }}
        />
      );
    case 'yes_no':
      return (
        <Select
          {...common}
          allowClear
          placeholder={t('assets.custom_filter.choose')}
          value={typeof value === 'boolean' ? (value ? 'yes' : 'no') : undefined}
          onChange={(next: 'yes' | 'no' | undefined) => {
            onChange(next === undefined ? undefined : next === 'yes');
          }}
          options={[
            { value: 'yes', label: t('filter.yes') },
            { value: 'no', label: t('filter.no') },
          ]}
          style={{ minWidth: 100 }}
        />
      );
    case 'number':
      return (
        <InputNumber
          {...common}
          placeholder={t('assets.custom_filter.equals')}
          value={typeof value === 'number' ? value : null}
          onChange={(next) => {
            onChange(typeof next === 'number' ? next : undefined);
          }}
        />
      );
    case 'date':
    case 'day':
      return (
        <DatePicker
          {...common}
          placeholder={t('assets.custom_filter.on_day')}
          format={pickerFormat(dates, false)}
          value={typeof value === 'string' ? dayjs(value) : null}
          onChange={(next: Dayjs | null) => {
            // Cleared: antd passes null although its types say otherwise.
            onChange(next?.format('YYYY-MM-DD') ?? undefined);
          }}
        />
      );
    case 'text':
      return (
        <Input
          {...common}
          allowClear
          placeholder={t('assets.custom_filter.contains')}
          value={typeof value === 'string' ? value : ''}
          onChange={(event) => {
            onChange(event.target.value);
          }}
          style={{ width: 180 }}
        />
      );
    default:
      return null;
  }
}
