import {
  AppstoreOutlined,
  BranchesOutlined,
  NumberOutlined,
  SafetyOutlined,
  TagOutlined,
} from '@ant-design/icons';

import {
  useReleaseChanges,
  useReleaseDetails,
  useReleaseRoles,
  useSubReleases,
  type Release,
} from '@supportx/api-client';
import {
  ChipValue,
  PersonValue,
  PropertiesPanel,
  PropertyList,
  ToneTag,
  useAppearance,
  useDateTime,
  useLabel,
  type PropertyItem,
} from '@supportx/ui';

import { riskTone } from '../changes/labels';
import { StatusSlaCard } from '../incidents/RecordGlance';
import { personName } from '../incidents/labels';
import { PriorityTag } from '../incidents/tags';
import { statusTone } from '../staged/labels';
import { useHiddenPersonLabel } from '../../maskedPeople';
import { listValueName, statusName } from './labels';
import { useOwnList } from './lists';

/** The two roles a release always names (REQ-REL-023), shown with their holder in the panel. */
const PANEL_ROLES = ['release_manager', 'release_engineer'] as const;

/**
 * The release's properties on the end side (template A, as changes since #914): a first card with
 * its status, priority and approval as tags; then where it is, what kind it is, its risk, version
 * and people, each value with its icon or avatar; its schedule and associations. Editing stays in
 * the Details and Roles tabs, so fields change only through them (REQ-REL-058 AC2). The
 * association counts follow the record channel: a change linked from its own page shows here at
 * once (AC3). Only the fields that hold a value (D-155).
 */
export function ReleaseProperties({
  id,
  release,
  awaitingApproval = false,
}: {
  id: string;
  release: Release;
  /** Approvals are pending: the status reads amber, as the header's chip (QA 12-12 R2-10). */
  awaitingApproval?: boolean;
}) {
  const t = useLabel();
  const hidden = useHiddenPersonLabel();
  const { locale } = useAppearance();
  const { format } = useDateTime();
  const details = useReleaseDetails(id).data;
  const roles = useReleaseRoles(id).data;
  const types = useOwnList('release_type');
  const changes = useReleaseChanges(id).data;
  const subReleases = useSubReleases(id).data;
  const type = types.find((v) => v.code === details?.release_type);
  // The roles' holders, named by the roles view (it masks as every people map does, D-180).
  const holder = (code: string): string | null => {
    const role = roles?.roles.find((r) => r.code === code);
    const user = role?.user_ids[0];
    return user === undefined ? null : (roles?.people[user] ?? null);
  };
  const items: PropertyItem[] = [
    {
      key: 'path',
      label: t('releases.path'),
      content: release.stage_path ? (
        <ChipValue icon={<BranchesOutlined />}>{t(`stage_path.${release.stage_path}`)}</ChipValue>
      ) : null,
      filled: Boolean(release.stage_path),
    },
    {
      key: 'type',
      label: t('work_item.field.release_type'),
      content: details?.release_type ? (
        <ChipValue icon={<AppstoreOutlined />}>
          {listValueName(t, locale, 'release_type', type, details.release_type)}
        </ChipValue>
      ) : null,
      filled: Boolean(details?.release_type),
    },
    {
      key: 'risk',
      label: t('work_item.field.risk'),
      content: details?.risk ? (
        <ToneTag
          tone={riskTone(details.risk)}
          icon={<SafetyOutlined />}
          testId="release-panel-risk"
        >
          {t(`release_risk.${details.risk}`)}
        </ToneTag>
      ) : null,
      filled: Boolean(details?.risk),
    },
    {
      key: 'version',
      label: t('work_item.field.release_version'),
      content: details?.release_version ? (
        <ChipValue icon={<TagOutlined />}>
          <bdi dir="ltr">{details.release_version}</bdi>
        </ChipValue>
      ) : null,
      filled: Boolean(details?.release_version),
    },
    ...PANEL_ROLES.map((code) => {
      const name = holder(code);
      return {
        key: code,
        label: t(`work_item_role.${code}`),
        content:
          name === null ? null : <PersonValue name={name} testId={`release-panel-${code}`} />,
        filled: name !== null,
      };
    }),
    {
      key: 'requester',
      label: t('work_item.field.requester_id'),
      content: (
        <PersonValue
          name={personName(release.people, release.requester_id, hidden)}
          email={release.people[release.requester_id]?.email}
        />
      ),
      filled: true,
    },
  ];
  const scheduled = Boolean(details?.scheduled_start) || Boolean(details?.scheduled_end);
  const schedule: PropertyItem[] = [
    {
      key: 'start',
      label: t('work_item.field.scheduled_start'),
      content: details?.scheduled_start ? format(details.scheduled_start) : null,
      filled: Boolean(details?.scheduled_start),
    },
    {
      key: 'end',
      label: t('work_item.field.scheduled_end'),
      content: details?.scheduled_end ? format(details.scheduled_end) : null,
      filled: Boolean(details?.scheduled_end),
    },
  ];
  // Counted with the ones you may not see (they show only that they are there).
  const associations: PropertyItem[] = [
    {
      key: 'changes',
      label: t('releases.tab.changes'),
      content:
        changes === undefined ? null : (
          <ChipValue icon={<NumberOutlined />}>{String(changes.length)}</ChipValue>
        ),
      filled: changes !== undefined,
    },
    {
      key: 'sub-releases',
      label: t('releases.tab.sub_releases'),
      content:
        subReleases === undefined ? null : (
          <ChipValue icon={<NumberOutlined />}>{String(subReleases.length)}</ChipValue>
        ),
      filled: subReleases !== undefined,
    },
  ];
  return (
    <PropertiesPanel
      testId="release-properties"
      sections={[
        // Status, priority, approval and service level at a glance, as on every record (#914).
        {
          key: 'status',
          title: t('incidents.panel.status'),
          testId: 'release-panel-status',
          children: (
            <StatusSlaCard
              testId="release-glance"
              item={release}
              statusTag={
                <ToneTag
                  tone={statusTone(release.status_category, awaitingApproval)}
                  testId="release-glance-status"
                >
                  {statusName(t, release.status)}
                </ToneTag>
              }
              priorityTag={
                <PriorityTag priority={release.priority} source={release.priority_source} />
              }
              approval={release.approval_status}
              format={format}
            />
          ),
        },
        {
          key: 'release',
          title: t('releases.properties'),
          children: <PropertyList items={items} testId="release-props" />,
        },
        // Nothing scheduled yet: no empty Schedule card (D-155); the Schedule tab plans it.
        ...(scheduled
          ? [
              {
                key: 'schedule',
                title: t('releases.tab.schedule'),
                children: <PropertyList items={schedule} testId="release-schedule" />,
              },
            ]
          : []),
        {
          key: 'associations',
          title: t('releases.associations'),
          children: <PropertyList items={associations} testId="release-associations" />,
        },
      ]}
    />
  );
}
