import { Select, Space, TreeSelect, Typography } from 'antd';
import { useMemo, useState } from 'react';

import {
  useIncidentAssignees,
  useIncidentCategories,
  useUnits,
  useStructure,
  useUser,
  useUsers,
} from '@supportx/api-client';
import { useJoinParts } from '@supportx/labels';
import { useAppearance, useLabel } from '@supportx/ui';

import { categoryLabel, duplicateNames } from './labels';
import { nobodyFound } from './nobodyFound';
import { shownName, useHiddenPersonLabel } from '../../maskedPeople';

/**
 * A person with a second line: the email always, so two people with the same display name are
 * never confused (Area 15 lesson). `extra` adds e.g. the open load of a technician.
 */
export function PersonOption({
  name,
  email,
  extra,
}: {
  name: string;
  email: string | null;
  extra?: string;
}) {
  const joinParts = useJoinParts();
  return (
    <Space direction="vertical" size={0}>
      <Typography.Text>{name}</Typography.Text>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {joinParts([email, extra].filter((part): part is string => part != null && part !== ''))}
      </Typography.Text>
    </Space>
  );
}

/**
 * What a screen reader says for an option (QA C7): the name and email, never the ID that
 * Ant Design's hidden accessibility list would otherwise fall back to. Parts of one person,
 * not a list: each isolated in right-to-left languages, paused with the language's comma.
 */
function useSpoken(): (name: string, email: string | null, extra?: string) => string {
  const t = useLabel();
  const joinParts = useJoinParts();
  return (name, email, extra) =>
    joinParts(
      [name, email, extra].filter((part): part is string => part != null && part !== ''),
      t('list.separator'),
    );
}

interface PickerProps {
  id?: string;
  value: string | null;
  onChange: (value: string | null) => void;
  /** Shown when the current value is not in the loaded page (e.g. an existing record's person). */
  current?: { id: string; name: string; email: string | null } | null;
  disabled?: boolean;
  testId: string;
  ariaLabel: string;
}

/** Any user of the tenant, searched by name or email (GET /users?q=). */
export function UserPicker({
  id,
  value,
  onChange,
  current,
  disabled,
  testId,
  ariaLabel,
  activeOnly = false,
}: PickerProps & {
  /** Only active people: where the server refuses a deactivated one (QA-BID-005). */
  activeOnly?: boolean;
}) {
  const t = useLabel();
  const hidden = useHiddenPersonLabel(); // D-180: masked names read as a stand-in
  const spoken = useSpoken();
  const [search, setSearch] = useState('');
  // Server search: half a name, a typo, Arabic or Urdu spellings, or the email (WP-027).
  const users = useUsers({
    q: search,
    sort: 'display_name',
    limit: 20,
    filter: activeOnly ? { field: 'status', op: 'eq', value: 'active' } : undefined,
  });
  const rows = useMemo(() => users.data?.pages.flatMap((p) => p.items) ?? [], [users.data]);
  const options = rows.map((u) => {
    // Deactivated people stay findable (old records), marked as such (WP-021).
    const extra = u.status === 'disabled' ? t('people.deactivated_marker') : undefined;
    return {
      value: u.id,
      name: shownName(u.display_name, hidden),
      'aria-label': spoken(shownName(u.display_name, hidden), u.email, extra),
      label: (
        <PersonOption name={shownName(u.display_name, hidden)} email={u.email} extra={extra} />
      ),
    };
  });
  if (current != null && !options.some((o) => o.value === current.id)) {
    options.unshift({
      value: current.id,
      name: current.name,
      'aria-label': spoken(current.name, current.email),
      label: <PersonOption name={current.name} email={current.email} />,
    });
  }
  // A chosen person not on the loaded page (or before it loads) is fetched by id; until then
  // the field says it is loading, never the raw id (rule 5d, QA10-P4-16). If that fails (gone,
  // or no users.view), it names them neutrally and raises no error toast (lane C's #325).
  const known = options.find((o) => o.value === value);
  const missing = value !== null && known === undefined;
  const person = useUser(missing ? value : undefined, { silent: true });
  return (
    <Select
      id={id}
      showSearch
      allowClear
      filterOption={false}
      value={value}
      labelRender={() =>
        known?.name ??
        (person.data === undefined ? undefined : shownName(person.data.display_name, hidden)) ??
        (person.isError ? t('incidents.person_unseen') : t('shell.loading'))
      }
      disabled={disabled}
      aria-label={ariaLabel}
      placeholder={t('incidents.pick_person')}
      onSearch={setSearch}
      onChange={(next: string | undefined) => {
        onChange(next ?? null);
      }}
      options={options}
      optionLabelProp="name"
      loading={users.isFetching}
      notFoundContent={t(nobodyFound(search))}
      data-testid={testId}
      style={{ width: '100%' }}
    />
  );
}

export function GroupPicker({
  id,
  value,
  onChange,
  disabled,
  testId,
  ariaLabel,
}: Omit<PickerProps, 'current'>) {
  const t = useLabel();
  const groups = useUnits('groups');
  return (
    <Select
      id={id}
      allowClear
      showSearch
      optionFilterProp="label"
      value={value}
      disabled={disabled}
      aria-label={ariaLabel}
      placeholder={t('incidents.no_group')}
      onChange={(next: string | undefined) => {
        onChange(next ?? null);
      }}
      options={(groups.data ?? []).map((g) => ({
        value: g.id,
        label: g.name,
        'aria-label': g.name,
      }))}
      data-testid={testId}
      style={{ width: '100%' }}
    />
  );
}

export function SitePicker({
  id,
  value,
  onChange,
  disabled,
  testId,
  ariaLabel,
  placeholder,
}: Omit<PickerProps, 'current'> & {
  /** Shown while no site is chosen; a filter says "All sites" (default: "No site"). */
  placeholder?: string;
}) {
  const t = useLabel();
  const sites = useUnits('sites');
  return (
    <Select
      id={id}
      allowClear
      showSearch
      optionFilterProp="label"
      value={value}
      disabled={disabled}
      aria-label={ariaLabel}
      placeholder={placeholder ?? t('incidents.no_site')}
      onChange={(next: string | undefined) => {
        onChange(next ?? null);
      }}
      options={(sites.data ?? []).map((s) => ({
        value: s.id,
        label: s.name,
        'aria-label': s.name,
      }))}
      data-testid={testId}
      style={{ width: '100%' }}
    />
  );
}

/** Departments (WP-021): inactive ones are offered only when already chosen. */
export function DepartmentPicker({
  id,
  value,
  onChange,
  disabled,
  testId,
  ariaLabel,
}: Omit<PickerProps, 'current'>) {
  const t = useLabel();
  const departments = useStructure('departments');
  return (
    <Select
      id={id}
      allowClear
      showSearch
      optionFilterProp="label"
      value={value}
      disabled={disabled}
      aria-label={ariaLabel}
      placeholder={t('incidents.no_department')}
      onChange={(next: string | undefined) => {
        onChange(next ?? null);
      }}
      options={(departments.data ?? [])
        .filter((d) => !d.disabled || d.id === value)
        .map((d) => ({ value: d.id, label: d.name, 'aria-label': d.name }))}
      data-testid={testId}
      style={{ width: '100%' }}
    />
  );
}

/**
 * Technicians of the chosen group only (REQ-INC-053), with email and open load as the second line;
 * the same name twice is always told apart by the email.
 */
export function TechnicianPicker({
  id,
  groupId,
  value,
  onChange,
  current,
  disabled,
  testId,
  ariaLabel,
  base = 'incidents',
  everyone = false,
  onPerson,
}: PickerProps & {
  groupId: string | null;
  /** The record type's prefix: who may be given a problem differs from an incident. */
  base?: 'incidents' | 'problems' | 'service-requests';
  /**
   * Anyone who can work the type, the group's members first (D-154a): someone of another group
   * is then assigned by moving the record to their group, never past it.
   */
  everyone?: boolean;
  /** The picked person's groups (or null when cleared), for that move. */
  onPerson?: (person: { id: string; name: string; groupIds: string[] } | null) => void;
}) {
  const t = useLabel();
  const hidden = useHiddenPersonLabel(); // D-180: masked names read as a stand-in
  const spoken = useSpoken();
  const joinParts = useJoinParts();
  const [search, setSearch] = useState('');
  const found = useIncidentAssignees(everyone ? null : groupId, search, disabled !== true, base);
  const inGroup = (groupIds: string[] | undefined) =>
    groupId === null || (groupIds ?? []).includes(groupId);
  // The group's own people first, then the rest, each part in the server's order. Someone in
  // no group cannot be given a record that has one (D-154a: no group to move it to), so they
  // are left out, never offered as a dead end (lane C's #337 review).
  const rows = [...(found.data ?? [])]
    .filter((r) => !everyone || inGroup(r.group_ids) || (r.group_ids ?? []).length > 0)
    .sort((a, b) => Number(!inGroup(a.group_ids)) - Number(!inGroup(b.group_ids)));
  const twice = duplicateNames(rows.map((r) => r.display_name));
  const options = rows.map((r) => {
    const outside = !inGroup(r.group_ids);
    const extra = joinParts(
      [
        t('incidents.open_load', { count: r.open_count }),
        ...(outside ? [t('incidents.not_in_this_group')] : []),
      ],
      t('list.separator'),
    );
    const shown = shownName(r.display_name, hidden);
    return {
      value: r.id,
      // Twin names get their e-mail to tell them apart, never for a masked session (D-180).
      name:
        hidden === null && twice.has(r.display_name.trim().toLocaleLowerCase())
          ? `${r.display_name} (${r.email})`
          : shown,
      'aria-label': spoken(shown, r.email, outside ? t('incidents.not_in_this_group') : undefined),
      label: <PersonOption name={shown} email={r.email} extra={extra} />,
    };
  });
  if (current != null && !options.some((o) => o.value === current.id)) {
    options.unshift({
      value: current.id,
      name: current.name,
      'aria-label': spoken(current.name, current.email),
      label: <PersonOption name={current.name} email={current.email} />,
    });
  }
  return (
    <Select
      id={id}
      showSearch
      allowClear
      filterOption={false}
      value={value}
      disabled={disabled}
      aria-label={ariaLabel}
      placeholder={t('incidents.no_technician')}
      onSearch={setSearch}
      onChange={(next: string | undefined) => {
        onChange(next ?? null);
        const row = rows.find((r) => r.id === next);
        onPerson?.(
          row === undefined
            ? null
            : { id: row.id, name: row.display_name, groupIds: row.group_ids ?? [] },
        );
      }}
      options={options}
      optionLabelProp="name"
      loading={found.isFetching}
      notFoundContent={t(nobodyFound(search))}
      data-testid={testId}
      style={{ width: '100%' }}
    />
  );
}

/** Category › subcategory › item; disabled nodes stay visible but cannot be chosen. */
export function CategoryPicker({
  id,
  value,
  onChange,
  disabled,
  testId,
  ariaLabel,
}: Omit<PickerProps, 'current'>) {
  const t = useLabel();
  const { locale } = useAppearance();
  const categories = useIncidentCategories();
  const tree = useMemo(() => {
    const nodes = categories.data ?? [];
    interface Node {
      value: string;
      title: string;
      disabled: boolean;
      children: Node[];
    }
    const byParent = new Map<string | null, Node[]>();
    for (const n of nodes) {
      const node: Node = {
        value: n.id,
        title: categoryLabel(t, n, locale),
        disabled: n.disabled,
        children: [],
      };
      const list = byParent.get(n.parent_id) ?? [];
      list.push(node);
      byParent.set(n.parent_id, list);
    }
    const attach = (list: Node[]): Node[] =>
      list.map((node) => ({ ...node, children: attach(byParent.get(node.value) ?? []) }));
    return attach(byParent.get(null) ?? []);
  }, [categories.data, t, locale]);
  return (
    <TreeSelect
      id={id}
      allowClear
      showSearch
      treeNodeFilterProp="title"
      value={value ?? undefined}
      disabled={disabled}
      aria-label={ariaLabel}
      placeholder={t('incidents.no_category')}
      onChange={(next: string | undefined) => {
        onChange(next ?? null);
      }}
      treeData={tree}
      data-testid={testId}
      style={{ width: '100%' }}
    />
  );
}
