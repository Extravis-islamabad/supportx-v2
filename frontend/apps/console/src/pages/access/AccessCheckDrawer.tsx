import { Alert, Flex, Segmented, Spin, Typography } from 'antd';
import { useState } from 'react';

import {
  queryKeys,
  useRecordAccess,
  type ExplainableType,
  type ExplainSource,
  type RecordAccess,
  type RecordAccessAction,
} from '@supportx/api-client';
import { useRecordChannel } from '@supportx/realtime';
import { describeError, Drawer, useLabel } from '@supportx/ui';

import { UserPicker } from '../incidents/pickers';
import { FieldList, GrantReach, OriginChips } from './explainedParts';

/** A work item type's realtime channel and custom field entity, by its API path. */
const ENTITY: Record<ExplainableType, string> = {
  incidents: 'incident',
  'service-requests': 'service_request',
  problems: 'problem',
  changes: 'change',
  releases: 'release',
};

/** ADM-024 (C): the drawer behind "Check someone's access" (see useAccessCheck). */
export function AccessCheckDrawer({
  type,
  recordId,
  onClose,
}: {
  type: ExplainableType;
  recordId: string;
  onClose: () => void;
}) {
  const t = useLabel();
  const [person, setPerson] = useState<string | null>(null);
  const [action, setAction] = useState<RecordAccessAction>('view');
  const [source, setSource] = useState<ExplainSource>('any');
  const found = useRecordAccess(type, recordId, person ?? undefined, action, source);
  // Live (rule c): a stage, group or assignee change on the record can change the verdict.
  useRecordChannel(ENTITY[type], recordId, () => void found.refetch(), {
    covers: [queryKeys.access.all],
  });
  return (
    <Drawer
      open
      onClose={onClose}
      width={520}
      title={t('access_explain.check_title')}
      data-testid="access-check"
    >
      <Flex vertical gap={12}>
        <Typography.Text type="secondary">{t('access_explain.check_help')}</Typography.Text>
        <UserPicker
          value={person}
          onChange={setPerson}
          testId="access-check-person"
          ariaLabel={t('access_explain.check_person')}
        />
        <Flex gap={8} wrap>
          <Segmented<RecordAccessAction>
            value={action}
            onChange={setAction}
            options={(['view', 'edit'] as const).map((value) => ({
              value,
              label: t(`access_action.${value}`),
            }))}
            data-testid="access-check-action"
          />
          <Segmented<ExplainSource>
            value={source}
            onChange={setSource}
            options={(['any', 'no_sign_in'] as const).map((value) => ({
              value,
              label: t(`access_explain_source.${value}`),
            }))}
          />
        </Flex>
        {person === null ? null : found.isError ? (
          // A refusal, a gone record or person, or a server error: in words (lane B, #844).
          <Alert
            type="error"
            showIcon
            message={describeError(found.error, t).title}
            data-testid="access-check-error"
          />
        ) : found.data === undefined ? (
          <Spin />
        ) : (
          <Verdict data={found.data} entity={ENTITY[type]} />
        )}
      </Flex>
    </Drawer>
  );
}

export function Verdict({ data, entity }: { data: RecordAccess; entity: string }) {
  const t = useLabel();
  const reasonText =
    data.reason === null
      ? null
      : data.refused_at === 'view' && data.action === 'edit'
        ? t('access_explain.refused_at_view', { reason: t(`access_explain.reason.${data.reason}`) })
        : t(`access_explain.reason.${data.reason}`);
  return (
    <Flex vertical gap={12} data-testid="access-check-verdict">
      <Alert
        type={data.allowed ? 'success' : 'warning'}
        showIcon
        message={
          data.allowed
            ? t(`access_explain.allowed.${data.action}`)
            : t(`access_explain.refused.${data.action}`)
        }
        description={reasonText}
        data-testid={data.allowed ? 'access-check-allowed' : 'access-check-refused'}
      />
      {data.blocked !== null && (
        <Typography.Text type="secondary">{t(`access_blocked.${data.blocked}`)}</Typography.Text>
      )}
      {data.is_tenant_admin ? (
        <Typography.Text>{t('access_explain.tenant_admin')}</Typography.Text>
      ) : (
        <Flex vertical gap={8} data-testid="access-check-grants">
          <Typography.Text strong>
            {t('access_explain.grants_of', { permission: t(`permission.${data.permission}`) })}
          </Typography.Text>
          {data.grants.length === 0 ? (
            <Typography.Text type="secondary">
              {t('access_explain.no_grant_of', { permission: t(`permission.${data.permission}`) })}
            </Typography.Text>
          ) : (
            data.grants.map((g, index) => (
              <Flex key={index} vertical gap={2}>
                <Typography.Text>
                  {g.admits ? '✓ ' : '✗ '}
                  {t(g.admits ? 'access_explain.reaches' : 'access_explain.does_not_reach')}
                </Typography.Text>
                <GrantReach scope={g.scope} condition={g.condition ?? null} />
                <OriginChips origins={g.origins} />
              </Flex>
            ))
          )}
          {data.dropped.map((d, index) => (
            <Typography.Text key={`d${String(index)}`} type="secondary">
              {t(`scope.${d.scope}`)} · {t(`access_dropped.${d.reason}`)}
            </Typography.Text>
          ))}
        </Flex>
      )}
      {data.stage_rule !== null && (
        <Flex vertical gap={2} data-testid="access-check-stage">
          <Typography.Text strong>{t('access_explain.stage_rule')}</Typography.Text>
          <Typography.Text type="secondary">
            {data.stage_rule.met_by === null
              ? t('access_explain.stage_not_met')
              : t(`access_rule_met.${data.stage_rule.met_by}`)}
          </Typography.Text>
          <StageNames rule={data.stage_rule} />
        </Flex>
      )}
      {data.narrowed && (
        <Typography.Text type="secondary">{t('access_explain.narrowed_here')}</Typography.Text>
      )}
      <Flex vertical gap={4}>
        <Typography.Text strong>{t('access_explain.fields_title')}</Typography.Text>
        <FieldList fields={data.fields} unnamed={data.unnamed_fields} entity={entity} />
      </Flex>
    </Flex>
  );
}

function StageNames({ rule }: { rule: NonNullable<RecordAccess['stage_rule']> }) {
  const t = useLabel();
  const parts = [
    ...rule.groups,
    ...rule.people,
    ...rule.permissions.map((p) => t(`permission.${p}`)),
  ];
  if (parts.length === 0) return null;
  return (
    <Flex gap={4} wrap>
      {parts.map((part, index) => (
        <Typography.Text key={index} code>
          {part}
        </Typography.Text>
      ))}
    </Flex>
  );
}
