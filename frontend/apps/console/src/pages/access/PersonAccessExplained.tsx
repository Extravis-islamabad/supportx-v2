import { Alert, Collapse, Flex, Segmented, Spin, Typography } from 'antd';
import { useState } from 'react';

import {
  usePermissionCatalogue,
  useUserAccessExplained,
  type AccessExplained,
  type ExplainSource,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { describeError, useLabel } from '@supportx/ui';

import { FieldList, GrantReach, OriginChips } from './explainedParts';

/**
 * ADM-024 (C), on a person's Access tab: why they hold what they hold (REQ-ADM-024), from the
 * very compile the API decides with ((A)'s endpoint). For admins with `roles.manage` (the caller
 * mounts it only then). Live: its query sits under `access`, which a role, group or membership
 * change refreshes.
 */
export function PersonAccessExplained({ userId }: { userId: string }) {
  const t = useLabel();
  const [source, setSource] = useState<ExplainSource>('any');
  const found = useUserAccessExplained(userId, source);
  return (
    <section aria-label={t('access_explain.person_title')} data-testid="access-explained">
      <Typography.Title level={5}>{t('access_explain.person_title')}</Typography.Title>
      <Segmented<ExplainSource>
        value={source}
        onChange={setSource}
        options={(['any', 'no_sign_in'] as const).map((value) => ({
          value,
          label: t(`access_explain_source.${value}`),
        }))}
        style={{ marginBottom: 8 }}
        data-testid="access-explained-source"
      />
      {found.isError ? (
        // A refusal (403: a vendor support account), a gone person (404) or a server error says
        // so in words, never a spinner for ever (lane B's #844 review).
        <Alert
          type="error"
          showIcon
          message={describeError(found.error, t).title}
          data-testid="access-explained-error"
        />
      ) : found.data === undefined ? (
        <Spin />
      ) : (
        <Explained data={found.data} />
      )}
    </section>
  );
}

function Explained({ data }: { data: AccessExplained }) {
  const t = useLabel();
  const list = useListFormat();
  const catalogue = usePermissionCatalogue();
  if (data.blocked !== null) {
    return (
      <Alert
        type="warning"
        showIcon
        message={t(`access_blocked.${data.blocked}`)}
        data-testid="access-explained-blocked"
      />
    );
  }
  if (data.is_tenant_admin) {
    // Lane B's #834 note: a tenant admin holds every permission, never "an empty list".
    return (
      <Typography.Text data-testid="access-explained-admin">
        {t('access_explain.tenant_admin')}
      </Typography.Text>
    );
  }
  const moduleOf = new Map((catalogue.data ?? []).map((p) => [p.key, p.module]));
  const byModule = new Map<string, AccessExplained['grants']>();
  for (const grant of data.grants) {
    const module = moduleOf.get(grant.permission) ?? grant.permission.split('.')[0] ?? '';
    byModule.set(module, [...(byModule.get(module) ?? []), grant]);
  }
  return (
    <Flex vertical gap={12}>
      {data.grants.length === 0 ? (
        <Typography.Text type="secondary">{t('access_explain.no_grants')}</Typography.Text>
      ) : (
        <Collapse
          size="small"
          data-testid="access-explained-grants"
          items={[...byModule.entries()].map(([module, grants]) => ({
            key: module,
            label: `${t(`permission_module.${module}`)} (${String(grants.length)})`,
            children: (
              <Flex vertical gap={8}>
                {grants.map((g) => (
                  <Flex
                    key={`${g.permission}.${g.scope}.${JSON.stringify(g.condition)}`}
                    vertical
                    gap={2}
                  >
                    <Typography.Text strong>{t(`permission.${g.permission}`)}</Typography.Text>
                    <GrantReach scope={g.scope} condition={g.condition ?? null} />
                    <OriginChips origins={g.origins} />
                  </Flex>
                ))}
              </Flex>
            ),
          }))}
        />
      )}
      {data.dropped.length > 0 && (
        <Flex vertical gap={4} data-testid="access-explained-dropped">
          <Typography.Text strong>{t('access_explain.not_counted')}</Typography.Text>
          {data.dropped.map((d, index) => (
            <Flex key={index} vertical gap={2}>
              <Typography.Text>
                {t(`permission.${d.permission}`)} · {t(`scope.${d.scope}`)}
              </Typography.Text>
              <Typography.Text type="secondary">
                {d.reason === 'covered' && d.covered_by_scope !== null
                  ? t('access_explain.covered_by', { scope: t(`scope.${d.covered_by_scope}`) })
                  : t(`access_dropped.${d.reason}`)}
              </Typography.Text>
              <OriginChips origins={d.origins} />
            </Flex>
          ))}
        </Flex>
      )}
      <Flex vertical gap={4}>
        <Typography.Text strong>{t('access_explain.fields_title')}</Typography.Text>
        <FieldList fields={data.fields} unnamed={0} />
      </Flex>
      {data.narrowed_resources.length > 0 && (
        <Typography.Text type="secondary" data-testid="access-explained-narrowed">
          {t('access_explain.narrowed', {
            resources: list(data.narrowed_resources.map((r) => t(`resource_access_resource.${r}`))),
          })}
        </Typography.Text>
      )}
    </Flex>
  );
}
