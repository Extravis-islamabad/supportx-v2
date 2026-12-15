import { Button, Flex, Input, InputNumber, Select, Space, Tag, Typography } from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import type { ReactNode } from 'react';

import {
  useCustomFields,
  useIncidentCatalogue,
  useIncidentCategories,
  useStructure,
  useUser,
  type CustomField,
  type IncidentCatalogue,
  type RuleFieldOut,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { useAppearance, useLabel } from '@supportx/ui';

import { choiceName } from '../../customFields/values';
import { categoryPath, levelLabel, scaleLabel, statusLabel } from '../../incidents/labels';
import { CategoryPicker, UserPicker } from '../../incidents/pickers';
import { TagsInput } from '../../incidents/TagsInput';

import {
  LIST,
  NO_VALUE,
  OPERATORS,
  fieldOptions,
  useFieldName,
  type Condition,
  type Conditions,
} from './rules';

type Translate = ReturnType<typeof useLabel>;

/** A code of a rule field by its label (what the input offers and the read-only text shows). */
function codeLabelOf(
  t: Translate,
  catalogue: IncidentCatalogue | undefined,
  custom: readonly CustomField[] | undefined,
  name: string,
  code: string,
  locale: string,
): string {
  switch (name) {
    case 'priority':
    case 'impact':
    case 'urgency':
      return scaleLabel(t, catalogue, name, code, locale);
    case 'status':
      return statusLabel(t, catalogue, code, locale);
    case 'level':
      return levelLabel(t, catalogue, code, locale);
    case 'channel':
      return t(`work_item_channel.${code}`);
    case 'status_category':
      return t(`status_category.${code}`);
    // A CI's impact scale (R5-14: the value picker read "high").
    case 'business_impact':
    case 'criticality':
      return t(`cmdb_impact.${code}`);
    default: {
      const found = custom?.find((f) => `custom.${f.key}` === name);
      return found === undefined ? code : choiceName(t, found, code, locale);
    }
  }
}

const CODE_FIELDS = new Set(['priority', 'impact', 'urgency', 'status', 'level', 'channel']);

function unitKindOf(name: string): 'groups' | 'sites' | 'departments' | null {
  if (name.endsWith('group_id') || name === 'group_ids') return 'groups';
  if (name.endsWith('site_id') || name === 'site_ids') return 'sites';
  if (name.endsWith('department_id')) return 'departments';
  return null;
}

function Person({ id }: { id: string }) {
  const t = useLabel();
  const person = useUser(id, { silent: true });
  if (person.isError)
    return <Typography.Text type="secondary">{t('config_history.removed')}</Typography.Text>;
  const name = person.data?.display_name;
  return name === undefined ? (
    <Typography.Text type="secondary">{t('config_history.someone')}</Typography.Text>
  ) : (
    <bdi dir="auto">{name}</bdi>
  );
}

/**
 * One stored value of a rule field (or a configuration part), read-only and in words: codes by
 * their labels, groups, sites, departments and categories by name, people by name. Never an ID or
 * a code (P9, lane C's #863 review); something since removed says so.
 */
export function ValueText({
  name,
  value,
  kind,
}: {
  name: string;
  value: unknown;
  kind?: RuleFieldOut['kind'];
}): ReactNode {
  const t = useLabel();
  const { locale } = useAppearance();
  const list = useListFormat();
  const units = unitKindOf(name);
  const reference = kind === 'reference' || name.endsWith('_id') || name.endsWith('_ids');
  const coded =
    kind === 'code' || kind === 'codes' || CODE_FIELDS.has(name) || name.startsWith('custom.');
  const catalogue = useIncidentCatalogue(coded);
  const custom = useCustomFields('incident');
  const groups = useStructure('groups', units === 'groups');
  const sites = useStructure('sites', units === 'sites');
  const departments = useStructure('departments', units === 'departments');
  const categories = useIncidentCategories(name === 'category_id');
  const items = Array.isArray(value) ? (value as unknown[]) : [value];
  if (value === null || value === undefined || value === '' || items.length === 0) return '—';
  if (typeof value === 'boolean') return t(value ? 'history.yes' : 'history.no');
  if (reference && units === null && name !== 'category_id') {
    return (
      <Flex gap={4} wrap>
        {items.map((id) => (
          <Tag key={String(id)}>
            <Person id={String(id)} />
          </Tag>
        ))}
      </Flex>
    );
  }
  const word = (item: unknown): string => {
    const text = typeof item === 'string' || typeof item === 'number' ? String(item) : null;
    if (text === null)
      return typeof item === 'boolean'
        ? t(item ? 'history.yes' : 'history.no')
        : t('config_history.set');
    if (units !== null) {
      const pool =
        units === 'groups' ? groups.data : units === 'sites' ? sites.data : departments.data;
      return pool?.find((u) => u.id === text)?.name ?? t('config_history.removed');
    }
    if (name === 'category_id') {
      const path = categoryPath(t, categories.data ?? [], text, locale);
      return path === '' ? t('config_history.removed') : path;
    }
    if (coded) return codeLabelOf(t, catalogue.data, custom.data, name, text, locale);
    return text;
  };
  return <bdi dir="auto">{list(items.map(word))}</bdi>;
}

/** The input for one value of one field: codes by their labels, references by their names. */
export function ValueInput({
  field,
  value,
  onChange,
  multiple = false,
  testId,
  ariaLabel,
}: {
  field: RuleFieldOut;
  value: unknown;
  onChange: (value: unknown) => void;
  multiple?: boolean;
  testId: string;
  ariaLabel: string;
}): ReactNode {
  const t = useLabel();
  const { locale } = useAppearance();
  const catalogue = useIncidentCatalogue();
  const custom = useCustomFields('incident');
  const groups = useStructure('groups', field.name === 'group_id');
  const sites = useStructure(
    'sites',
    field.name === 'site_id' || field.name === 'requester.site_id',
  );
  const departments = useStructure(
    'departments',
    field.name === 'department_id' || field.name === 'requester.department_id',
  );
  const codeLabel = (code: string): string =>
    codeLabelOf(t, catalogue.data, custom.data, field.name, code, locale);
  const common = { 'data-testid': testId, 'aria-label': ariaLabel, style: { minWidth: 200 } };
  if (field.kind === 'code' || (field.kind === 'codes' && field.values !== null)) {
    return (
      <Select
        {...common}
        mode={multiple || field.kind === 'codes' ? 'multiple' : undefined}
        value={value as string | string[] | undefined}
        onChange={onChange}
        placeholder={t('automation.value_pick')}
        options={(field.values ?? []).map((code) => ({ value: code, label: codeLabel(code) }))}
      />
    );
  }
  if (field.kind === 'codes') {
    return (
      <TagsInput
        value={Array.isArray(value) ? (value as string[]) : []}
        onChange={onChange}
        testId={testId}
        ariaLabel={ariaLabel}
      />
    );
  }
  if (field.kind === 'boolean') {
    return (
      <Select
        {...common}
        value={value as boolean | undefined}
        onChange={onChange}
        options={[
          { value: true, label: t('history.yes') },
          { value: false, label: t('history.no') },
        ]}
      />
    );
  }
  if (field.kind === 'number') {
    return (
      <InputNumber
        {...common}
        value={typeof value === 'number' ? value : null}
        onChange={(next) => {
          onChange(next);
        }}
      />
    );
  }
  if (field.kind === 'reference') {
    const units =
      field.name === 'group_id'
        ? groups.data
        : field.name.endsWith('site_id')
          ? sites.data
          : field.name.endsWith('department_id')
            ? departments.data
            : undefined;
    if (units !== undefined) {
      return (
        <Select
          {...common}
          mode={multiple ? 'multiple' : undefined}
          showSearch
          optionFilterProp="label"
          value={value as string | string[] | undefined}
          onChange={onChange}
          options={units
            .filter((u) => !u.disabled || u.id === value)
            .map((u) => ({ value: u.id, label: u.name }))}
        />
      );
    }
    if (field.name === 'category_id') {
      return (
        <CategoryPicker
          value={(value as string | null) ?? null}
          onChange={onChange}
          testId={testId}
          ariaLabel={ariaLabel}
        />
      );
    }
    return (
      <UserPicker
        value={(value as string | null) ?? null}
        onChange={onChange}
        testId={testId}
        ariaLabel={ariaLabel}
      />
    );
  }
  return (
    <Input
      {...common}
      value={typeof value === 'string' ? value : ''}
      onChange={(event) => {
        onChange(event.target.value);
      }}
    />
  );
}

/** Conditions as rows: field, operator, value; joined by AND or OR (REQ-RUL-002). */
export function ConditionBuilder({
  fields,
  value,
  onChange,
  allowOp = () => true,
  invalid = () => false,
  recordType = 'incident',
}: {
  fields: RuleFieldOut[];
  /** Whose fields: a CI's are named by the CMDB's labels. */
  recordType?: string;
  value: Conditions;
  onChange: (next: Conditions) => void;
  /** Whether row `index` has a problem from the server (marked, QA WP-029 BUG-03). */
  invalid?: (index: number) => boolean;
  /** Narrows the operators offered (triggers: "changed from" for the status only). */
  allowOp?: (field: string, op: string) => boolean;
}) {
  const t = useLabel();
  const name = useFieldName(recordType);
  const byName = new Map(fields.map((f) => [f.name, f]));
  const update = (index: number, row: Condition) => {
    onChange({ ...value, rows: value.rows.map((r, i) => (i === index ? row : r)) });
  };
  return (
    <Space direction="vertical" style={{ width: '100%' }} data-testid="condition-builder">
      {value.rows.length === 0 ? (
        <Typography.Text type="secondary">{t('automation.conditions.none')}</Typography.Text>
      ) : (
        <Select
          aria-label={t('automation.conditions.join')}
          value={value.join}
          onChange={(join: 'and' | 'or') => {
            onChange({ ...value, join });
          }}
          options={[
            { value: 'and', label: t('automation.conditions.all') },
            { value: 'or', label: t('automation.conditions.any') },
          ]}
          style={{ width: 280 }}
          data-testid="condition-join"
        />
      )}
      {value.rows.map((row, index) => {
        const field = byName.get(row.field);
        const ops =
          field === undefined ? [] : OPERATORS[field.kind].filter((op) => allowOp(field.name, op));
        const status = invalid(index) ? 'error' : undefined;
        return (
          // Rows have no ID: they are edited in place, never reordered.
          <Flex
            key={index}
            gap={8}
            wrap
            align="center"
            data-testid={`condition-${String(index)}`}
            data-invalid={status}
          >
            <Select
              aria-label={t('automation.conditions.field')}
              showSearch
              optionFilterProp="label"
              value={row.field || undefined}
              placeholder={t('automation.conditions.field')}
              onChange={(next: string) => {
                update(index, { field: next, op: '', value: undefined });
              }}
              options={fieldOptions(fields, name)}
              style={{ minWidth: 200 }}
              status={status}
              data-testid={`condition-${String(index)}-field`}
            />
            <Select
              aria-label={t('automation.conditions.op')}
              value={row.op || undefined}
              placeholder={t('automation.conditions.op')}
              disabled={field === undefined}
              onChange={(next: string) => {
                update(index, { ...row, op: next, value: LIST.has(next) ? [] : undefined });
              }}
              options={ops.map((op) => ({ value: op, label: t(`rule_op.${op}`) }))}
              style={{ minWidth: 160 }}
              status={status}
              data-testid={`condition-${String(index)}-op`}
            />
            {field !== undefined && row.op !== '' && !NO_VALUE.has(row.op) && (
              <ValueInput
                field={field}
                value={row.value}
                multiple={LIST.has(row.op)}
                onChange={(next) => {
                  update(index, { ...row, value: next });
                }}
                testId={`condition-${String(index)}-value`}
                ariaLabel={t('automation.conditions.value')}
              />
            )}
            <Button
              icon={<DeleteOutlined />}
              aria-label={t('automation.conditions.remove')}
              onClick={() => {
                onChange({ ...value, rows: value.rows.filter((_, i) => i !== index) });
              }}
            />
          </Flex>
        );
      })}
      <Button
        icon={<PlusOutlined />}
        onClick={() => {
          onChange({ ...value, rows: [...value.rows, { field: '', op: '' }] });
        }}
        data-testid="condition-add"
      >
        {t('automation.conditions.add')}
      </Button>
    </Space>
  );
}
