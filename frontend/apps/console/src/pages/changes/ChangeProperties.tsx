import {
  BranchesOutlined,
  QuestionCircleOutlined,
  SafetyOutlined,
  TagOutlined,
} from '@ant-design/icons';
import { Select } from 'antd';
import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import {
  stagedKeys,
  useAssignStaged,
  useChangeDetails,
  useIncidentAssignees,
  useStagedSettings,
  type Change,
} from '@supportx/api-client';
import {
  ChipValue,
  InlineField,
  PersonValue,
  PropertiesPanel,
  PropertyList,
  ToneTag,
  useAppearance,
  useDateTime,
  useLabel,
  type PropertyItem,
} from '@supportx/ui';

import { StatusSlaCard } from '../incidents/RecordGlance';
import { personName } from '../incidents/labels';
import { riskTone } from './labels';
import { listValueName, statusName, statusTone } from '../staged/labels';
import { useHiddenPersonLabel } from '../../maskedPeople';

/**
 * The change's properties on the end side (template A): where it is, what kind it is, its risk
 * and its people. Only the fields that hold a value (D-155); editing stays in the tabs.
 */
export function ChangeProperties({
  change,
  awaitingApproval = false,
}: {
  change: Change;
  /** Approvals are pending: the status reads amber, as the header's chip (QA 12-12). */
  awaitingApproval?: boolean;
}) {
  const hidden = useHiddenPersonLabel();
  const t = useLabel();
  const dates = useDateTime();
  const person = (id: string | null) =>
    id === null ? null : personName(change.people, id, hidden);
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
  const assign = useAssignStaged('changes');
  const queryClient = useQueryClient();
  // The version after a refetch (a conflict's "keep mine" saves on top of it).
  const reloadVersion = async () => {
    await queryClient.invalidateQueries({ queryKey: stagedKeys('changes').detail(change.id) });
    return (
      queryClient.getQueryData<{ version: number }>(stagedKeys('changes').detail(change.id))
        ?.version ?? null
    );
  };
  const items: PropertyItem[] = [
    {
      key: 'path',
      label: t('changes.col.path'),
      content: change.stage_path ? (
        <ChipValue icon={<BranchesOutlined />}>{t(`stage_path.${change.stage_path}`)}</ChipValue>
      ) : null,
      filled: Boolean(change.stage_path),
    },
    {
      key: 'type',
      label: t('work_item.field.change_type'),
      content: details?.change_type ? (
        <ChipValue icon={<TagOutlined />}>{own('change_type', details.change_type)}</ChipValue>
      ) : null,
      filled: Boolean(details?.change_type),
    },
    {
      key: 'reason',
      label: t('work_item.field.change_reason'),
      content: details?.change_reason ? (
        <ChipValue icon={<QuestionCircleOutlined />}>
          {own('change_reason', details.change_reason)}
        </ChipValue>
      ) : null,
      filled: Boolean(details?.change_reason),
    },
    {
      key: 'risk',
      label: t('work_item.field.risk'),
      content: details?.risk ? (
        <ToneTag tone={riskTone(details.risk)} icon={<SafetyOutlined />} testId="change-panel-risk">
          {t(`risk_level.${details.risk}`)}
        </ToneTag>
      ) : null,
      filled: Boolean(details?.risk),
    },
    {
      key: 'owner',
      label: t('work_item_role.change_owner'),
      // Set here (QA P5-05: the Roles tab sent people to this panel, which had no control).
      // Edited in place like every other panel value (R5-UX-13/22: it was the one live select
      // among display-only values), through the change's assign action.
      content: (
        <InlineField<string | null>
          field="technician_id"
          label={t('work_item_role.change_owner')}
          value={change.technician_id}
          version={change.version}
          testIdPrefix="change-panel"
          empty={change.technician_id === null}
          save={
            assignable
              ? (changes, version) =>
                  assign.mutateAsync({
                    id: change.id,
                    version,
                    groupId: change.group_id,
                    technicianId: (changes.technician_id as string | null) ?? null,
                  })
              : undefined
          }
          reload={reloadVersion}
          conflictLabel={(name) => t(`work_item.field.${name}`)}
          control={({ value, set, id }) => (
            <OwnerSelect change={change} id={id} value={value} onChange={set} />
          )}
        >
          {change.technician_id ? (
            <PersonValue
              name={person(change.technician_id)}
              email={change.people[change.technician_id]?.email}
            />
          ) : (
            t('staged.roles.nobody')
          )}
        </InlineField>
      ),
      filled: assignable || Boolean(change.technician_id),
    },
    {
      key: 'requester',
      label: t('work_item.field.requester_id'),
      content: (
        <PersonValue
          name={person(change.requester_id)}
          email={change.people[change.requester_id]?.email}
        />
      ),
      filled: true,
    },
  ];
  return (
    <PropertiesPanel
      testId="change-properties"
      sections={[
        // Status and service level at a glance, as on incidents and requests (QA 12-12).
        {
          key: 'status',
          title: t('incidents.panel.status'),
          testId: 'change-panel-status',
          children: (
            <StatusSlaCard
              testId="change-glance"
              item={change}
              statusTag={
                <ToneTag
                  tone={statusTone(change.status_category, awaitingApproval)}
                  testId="change-glance-status"
                >
                  {statusName(t, change.status)}
                </ToneTag>
              }
              approval={change.approval_status}
              format={dates.format}
            />
          ),
        },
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
function OwnerSelect({
  change,
  id,
  value,
  onChange,
}: {
  change: Change;
  id: string;
  value: string | null;
  onChange: (next: string | null) => void;
}) {
  const t = useLabel();
  const hidden = useHiddenPersonLabel();
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState(false);
  const people = useIncidentAssignees(change.group_id, search, open, 'changes');
  const options = new Map<string, string>();
  if (change.technician_id !== null)
    options.set(change.technician_id, personName(change.people, change.technician_id, hidden));
  for (const p of people.data ?? []) options.set(p.id, p.display_name);
  return (
    <Select
      id={id}
      showSearch
      allowClear
      filterOption={false}
      size="small"
      // The value column's width (QA 12-13: a 200 px minimum ran past the panel's edge).
      style={{ width: '100%', minWidth: 0 }}
      aria-label={t('work_item_role.change_owner')}
      placeholder={t('staged.roles.nobody')}
      value={value ?? undefined}
      onOpenChange={setOpen}
      onSearch={setSearch}
      loading={people.isFetching}
      options={[...options].map(([key, label]) => ({ value: key, label }))}
      data-testid="change-owner"
      onChange={(next: string | undefined) => {
        onChange(next ?? null);
      }}
    />
  );
}
