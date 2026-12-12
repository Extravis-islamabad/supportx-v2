import {
  BranchesOutlined,
  QuestionCircleOutlined,
  SafetyOutlined,
  TagOutlined,
} from '@ant-design/icons';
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
  ChipValue,
  FormProblem,
  PersonValue,
  PropertiesPanel,
  PropertyList,
  useFormProblem,
  ToneTag,
  useAppearance,
  useDateTime,
  useLabel,
  type PropertyItem,
  type Tone,
} from '@supportx/ui';

import { StatusSlaCard } from '../incidents/RecordGlance';
import { personName } from '../incidents/labels';
import { riskTone } from './labels';
import { listValueName, statusName } from '../staged/labels';
import { useHiddenPersonLabel } from '../../maskedPeople';

/**
 * The change's properties on the end side (template A): where it is, what kind it is, its risk
 * and its people. Only the fields that hold a value (D-155); editing stays in the tabs.
 */
// A staged status's tone from its fixed meaning (open, waiting, resolved, finished).
const CATEGORY_TONES: Record<string, Tone> = {
  open: 'info',
  paused: 'warning',
  resolved: 'success',
  closed: 'default',
  canceled: 'default',
};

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
      content: assignable ? (
        <OwnerPicker change={change} />
      ) : change.technician_id ? (
        <PersonValue
          name={person(change.technician_id)}
          email={change.people[change.technician_id]?.email}
        />
      ) : null,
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
                  tone={
                    awaitingApproval
                      ? 'warning'
                      : (CATEGORY_TONES[change.status_category] ?? 'default')
                  }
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
        // The value column's width (QA 12-13: a 200 px minimum ran past the panel's edge).
        style={{ width: '100%', minWidth: 0 }}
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
