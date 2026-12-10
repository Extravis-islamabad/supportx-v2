import { Select } from 'antd';
import { useState } from 'react';

import {
  useAssignStaged,
  useChangeDetails,
  useIncidentAssignees,
  useStagedSettings,
  type Change,
} from '@supportx/api-client';
import {
  FormProblem,
  PropertiesPanel,
  PropertyList,
  useFormProblem,
  useAppearance,
  useLabel,
  type PropertyItem,
} from '@supportx/ui';

import { personName } from '../incidents/labels';
import { listValueName, statusName } from '../staged/labels';
import { useHiddenPersonLabel } from '../../maskedPeople';

/**
 * The change's properties on the end side (template A): where it is, what kind it is, its risk
 * and its people. Only the fields that hold a value (D-155); editing stays in the tabs.
 */
export function ChangeProperties({ change }: { change: Change }) {
  const hidden = useHiddenPersonLabel();
  const t = useLabel();
  const { locale } = useAppearance();
  const details = useChangeDetails(change.id).data;
  const settings = useStagedSettings('changes');
  const own = (list: string, code: string | null | undefined) =>
    code
      ? listValueName(
          t,
          locale,
          list,
          settings.data?.own_lists?.[list]?.find((v) => v.code === code),
          code,
        )
      : null;
  const assignable = change.operations.find((o) => o.action === 'assign')?.allowed === true;
  const items: PropertyItem[] = [
    {
      key: 'status',
      label: t('work_item.field.status'),
      content: statusName(t, change.status),
      filled: true,
    },
    {
      key: 'path',
      label: t('changes.col.path'),
      content: change.stage_path ? t(`stage_path.${change.stage_path}`) : null,
      filled: Boolean(change.stage_path),
    },
    {
      key: 'type',
      label: t('work_item.field.change_type'),
      content: own('change_type', details?.change_type),
      filled: Boolean(details?.change_type),
    },
    {
      key: 'reason',
      label: t('work_item.field.change_reason'),
      content: own('change_reason', details?.change_reason),
      filled: Boolean(details?.change_reason),
    },
    {
      key: 'risk',
      label: t('work_item.field.risk'),
      content: details?.risk ? t(`risk_level.${details.risk}`) : null,
      filled: Boolean(details?.risk),
    },
    {
      key: 'owner',
      label: t('work_item_role.change_owner'),
      // Set here (QA P5-05: the Roles tab sent people to this panel, which had no control).
      content: assignable ? (
        <OwnerPicker change={change} />
      ) : change.technician_id ? (
        personName(change.people, change.technician_id, hidden)
      ) : null,
      filled: assignable || Boolean(change.technician_id),
    },
    {
      key: 'requester',
      label: t('work_item.field.requester_id'),
      content: personName(change.people, change.requester_id, hidden),
      filled: true,
    },
  ];
  return (
    <PropertiesPanel
      testId="change-properties"
      sections={[
        {
          key: 'change',
          title: t('changes.properties'),
          children: <PropertyList items={items} testId="change-props" />,
        },
      ]}
    />
  );
}

/** The change owner: someone from the change's group, as its assign offers (REQ-CHG-034). */
function OwnerPicker({ change }: { change: Change }) {
  const t = useLabel();
  const hidden = useHiddenPersonLabel();
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState(false);
  const people = useIncidentAssignees(change.group_id, search, open, 'changes');
  const assign = useAssignStaged('changes');
  const problem = useFormProblem();
  const current = change.technician_id ?? undefined;
  const options = new Map<string, string>();
  if (current !== undefined) options.set(current, personName(change.people, current, hidden));
  for (const p of people.data ?? []) options.set(p.id, p.display_name);
  return (
    <>
      <Select
        showSearch
        allowClear
        filterOption={false}
        size="small"
        style={{ minWidth: 200, maxWidth: '100%' }}
        aria-label={t('work_item_role.change_owner')}
        placeholder={t('staged.roles.nobody')}
        value={current}
        onOpenChange={setOpen}
        onSearch={setSearch}
        loading={people.isFetching}
        options={[...options].map(([value, label]) => ({ value, label }))}
        data-testid="change-owner"
        onChange={(technician: string | undefined) => {
          assign.mutate(
            {
              id: change.id,
              version: change.version,
              groupId: change.group_id,
              technicianId: technician ?? null,
            },
            { onError: problem.show },
          );
        }}
      />
      <FormProblem problem={problem} />
    </>
  );
}
