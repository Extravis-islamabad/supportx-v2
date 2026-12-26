import { useListFormat } from '@supportx/labels';
import { PlusOutlined } from '@ant-design/icons';
import { Button, Checkbox, Empty, Flex, Input, Select, Space, Spin, Typography } from 'antd';
import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import {
  queryKeys,
  resourceAccessKeys,
  usePersonResourceAccess,
  useRoleAssignment,
  useRoles,
  useUnitMutations,
  useUnits,
  useUserAccess,
  type UnitKind,
  type UserDetail,
} from '@supportx/api-client';
import { refreshList, useRealtimeUser, useRecordChannel } from '@supportx/realtime';
import {
  Drawer,
  FormProblem,
  PresenceAvatars,
  useAccess,
  useFormProblem,
  useLabel,
} from '@supportx/ui';

import { PersonAccessExplained } from '../access/PersonAccessExplained';
import { useRuleChoices } from './resourceAccessChoices';
import { RuleSummary } from './RuleSummary';
import { roleName } from './roleName';

export interface UserAccessDrawerProps {
  user: UserDetail | undefined;
  onClose: () => void;
}

/**
 * One user's roles, sites and support groups (WP-016). Editable with users.manage (roles),
 * sites.manage / groups.manage (memberships); read-only otherwise. The server refuses anything
 * the editor may not grant (privilege escalation, last tenant admin) with a translated message.
 */
export function UserAccessDrawer({ user, onClose }: UserAccessDrawerProps) {
  const t = useLabel();
  return (
    <Drawer
      open={user !== undefined}
      onClose={onClose}
      width={480}
      title={user === undefined ? undefined : t('access.title', { name: user.display_name })}
      destroyOnHidden
    >
      {user === undefined ? <Spin /> : <UserAccessPanel user={user} />}
    </Drawer>
  );
}

/** The roles, sites and groups of one user (also the person drawer's Access tab, WP-021). */
export function UserAccessPanel({ user }: { user: UserDetail }) {
  const access = useUserAccess(user.id);
  // Live (WP-011): roles or memberships changed by another admin show at once; and who else
  // has this user open.
  const queryClient = useQueryClient();
  const viewers = useRecordChannel(
    'users',
    user.id,
    (message) => {
      if (message.covered === true) return;
      refreshList(queryClient, queryKeys.access.user(user.id));
      refreshList(queryClient, resourceAccessKeys.person(user.id));
    },
    { covers: [queryKeys.access.user(user.id), resourceAccessKeys.person(user.id)] },
  );
  const { can } = useAccess();
  const self = useRealtimeUser();
  if (access.data === undefined) return <Spin />;
  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }} data-testid="user-access">
      <PresenceAvatars viewers={viewers} selfUserId={self} />
      <RolesSection
        userId={user.id}
        roleIds={access.data.role_ids}
        throughGroups={access.data.group_roles ?? []}
      />
      <UnitsSection kind="sites" userId={user.id} memberOf={access.data.site_ids} />
      <UnitsSection kind="groups" userId={user.id} memberOf={access.data.group_ids} />
      {can('roles.manage') && <RecordsSection userId={user.id} />}
      {/* ADM-024 (C): why they hold what they hold, from the compile the API uses. */}
      {can('roles.manage') && <PersonAccessExplained userId={user.id} />}
    </Space>
  );
}

/**
 * ADR-053: which assets and CIs this person sees, from their own compiled access (the server's
 * same compile): per resource, as their roles' scope allows or narrowed by the listed rules.
 */
function RecordsSection({ userId }: { userId: string }) {
  const t = useLabel();
  const found = usePersonResourceAccess(userId);
  const choices = useRuleChoices();
  if (found.data === undefined) return null;
  const { narrowed, tenant_admin: admin } = found.data;
  return (
    <section aria-label={t('resource_access.person_title')} data-testid="user-records">
      <Typography.Title level={5}>{t('resource_access.person_title')}</Typography.Title>
      {admin ? (
        <Typography.Text type="secondary">{t('resource_access.person_admin')}</Typography.Text>
      ) : (
        <Space direction="vertical" style={{ width: '100%' }}>
          {(['ci', 'asset'] as const).map((resource) => {
            const one = narrowed[resource];
            return (
              <div key={resource} data-testid={`user-records-${resource}`}>
                <Typography.Text strong>
                  {t(`resource_access_resource.${resource}`)}
                </Typography.Text>
                <br />
                {one === undefined ? (
                  <Typography.Text type="secondary">
                    {t('resource_access.person_not_narrowed')}
                  </Typography.Text>
                ) : (
                  <Flex gap={4} wrap>
                    {one.whole_scope_roles > 0 && (
                      <Typography.Text type="secondary">
                        {t('resource_access.person_whole_scope_roles', {
                          count: one.whole_scope_roles,
                        })}
                      </Typography.Text>
                    )}
                    {one.rules.map((rule, index) => (
                      <RuleSummary
                        key={index}
                        resource={resource}
                        criteria={rule}
                        choices={choices}
                      />
                    ))}
                  </Flex>
                )}
              </div>
            );
          })}
        </Space>
      )}
    </section>
  );
}

function RolesSection({
  userId,
  roleIds,
  throughGroups,
}: {
  userId: string;
  roleIds: string[];
  /** Roles held through a support group (WP-042): each grant's source is shown. */
  throughGroups: { role_id: string; group_id: string }[];
}) {
  const t = useLabel();
  const { can } = useAccess();
  const roles = useRoles(can('roles.view'));
  const list = useListFormat();
  const groups = useUnits('groups', throughGroups.length > 0);
  const groupName = new Map((groups.data ?? []).map((g) => [g.id, g.name]));
  const sources = (roleId: string) =>
    throughGroups
      .filter((link) => link.role_id === roleId)
      .map((link) => groupName.get(link.group_id) ?? '…');
  const { assign, remove } = useRoleAssignment();
  const editable = can('users.manage');
  const busy = assign.isPending || remove.isPending;
  return (
    <section aria-labelledby="access-roles">
      <Typography.Title level={4} id="access-roles">
        {t('access.roles')}
      </Typography.Title>
      {roles.data === undefined ? (
        <Spin size="small" />
      ) : (
        <Flex vertical gap={8}>
          {roles.data.map((role) => (
            <Checkbox
              key={role.id}
              data-testid={`role-checkbox-${role.key}`}
              checked={roleIds.includes(role.id)}
              disabled={!editable || busy}
              onChange={(event) => {
                const variables = { userId, roleId: role.id };
                if (event.target.checked) assign.mutate(variables);
                else remove.mutate(variables);
              }}
            >
              {roleName(role, t)}
              {sources(role.id).length > 0 && (
                <Typography.Text
                  type="secondary"
                  style={{ marginInlineStart: 8, fontSize: 12 }}
                  data-testid={`role-through-${role.key}`}
                >
                  {t('access.through_groups', { groups: list(sources(role.id)) })}
                </Typography.Text>
              )}
            </Checkbox>
          ))}
        </Flex>
      )}
    </section>
  );
}

function UnitsSection({
  kind,
  userId,
  memberOf,
}: {
  kind: UnitKind;
  userId: string;
  memberOf: string[];
}) {
  const t = useLabel();
  const { can } = useAccess();
  const units = useUnits(kind, can(`${kind}.view`));
  const { create, membership } = useUnitMutations(kind);
  const [name, setName] = useState('');
  // A refused new group or site (a name taken, a limit) is shown under its field (QA WP-029 BUG-02).
  const problem = useFormProblem();
  const editable = can(`${kind}.manage`);
  const titleId = `access-${kind}`;
  return (
    <section aria-labelledby={titleId}>
      <Typography.Title level={4} id={titleId}>
        {t(`access.${kind}`)}
      </Typography.Title>
      {units.data === undefined ? (
        <Spin size="small" />
      ) : units.data.length === 0 && !editable ? (
        <Empty description={t('access.none')} image={Empty.PRESENTED_IMAGE_SIMPLE} />
      ) : (
        <Select
          mode="multiple"
          aria-labelledby={titleId}
          data-testid={`access-${kind}-select`}
          style={{ width: '100%' }}
          value={memberOf}
          disabled={!editable || membership.isPending}
          placeholder={t('access.none')}
          options={units.data.map((unit) => ({ value: unit.id, label: unit.name }))}
          onSelect={(unitId: string) => {
            membership.mutate({ unitId, userId, member: true });
          }}
          onDeselect={(unitId: string) => {
            membership.mutate({ unitId, userId, member: false });
          }}
        />
      )}
      {editable && (
        <Space.Compact style={{ width: '100%', marginTop: 8 }}>
          <Input
            aria-label={t(`access.new_${kind}`)}
            placeholder={t(`access.new_${kind}`)}
            value={name}
            onChange={(event) => {
              setName(event.target.value);
            }}
          />
          <Button
            icon={<PlusOutlined />}
            disabled={name.trim() === ''}
            loading={create.isPending}
            onClick={() => {
              problem.clear();
              create.mutate(name.trim(), {
                onSuccess: (unit) => {
                  setName('');
                  membership.mutate({ unitId: unit.id, userId, member: true });
                },
                onError: problem.show,
              });
            }}
          >
            {t('actions.add')}
          </Button>
        </Space.Compact>
      )}
      {problem.error !== null && (
        <div style={{ marginTop: 8 }}>
          <FormProblem problem={problem} />
        </div>
      )}
    </section>
  );
}
