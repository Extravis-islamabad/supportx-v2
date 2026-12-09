import { useQueryClient } from '@tanstack/react-query';
import { Alert, App as AntApp, Card, Flex, Select, Skeleton, Typography } from 'antd';
import { useState } from 'react';

import {
  ApiError,
  GROUP_SUBSCRIPTIONS_CHANGED,
  queryKeys,
  useGroupSubscriptions,
  useSaveGroupSubscriptions,
  type NotificationGroupEvent,
} from '@supportx/api-client';
import { useTenantChannel } from '@supportx/realtime';
import { FormProblem, useAccess, useFormProblem, useLabel, WriteButton } from '@supportx/ui';

// WP-056 S2c (REQ-NTF-026): a support group's own notifications, shown in the group's drawer in
// Admin › Organisation (lane B's screen, mounted there for an existing group). Its own save and
// version, apart from the group's form; hidden from people who may not manage notifications.

type Audience = 'members' | 'head';
const OFF = 'off';

export function GroupNotificationsSection({ groupId }: { groupId: string }) {
  const { can } = useAccess();
  if (!can('notifications.manage')) return null;
  return <GroupNotifications groupId={groupId} key={groupId} />;
}

function GroupNotifications({ groupId }: { groupId: string }) {
  const t = useLabel();
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const query = useGroupSubscriptions(groupId);
  const save = useSaveGroupSubscriptions();
  const problem = useFormProblem();
  // What this person changed since it loaded; the rest follows the server (live, rule c).
  const [draft, setDraft] = useState<Record<string, Audience | null>>({});
  useTenantChannel(
    (event) => {
      if (event.type === GROUP_SUBSCRIPTIONS_CHANGED && event.ids.includes(groupId)) {
        void queryClient.invalidateQueries({
          queryKey: queryKeys.notifications.groupSubscriptions(groupId),
        });
      }
    },
    { covers: [queryKeys.notifications.groupSubscriptions(groupId)] },
  );
  if (query.error instanceof ApiError && query.error.status === 403) return null;
  const data = query.data;
  if (data === undefined) return <Skeleton active paragraph={{ rows: 2 }} />;
  const chosen = (row: NotificationGroupEvent): Audience | null =>
    row.event_code in draft ? (draft[row.event_code] ?? null) : (row.audience ?? null);

  return (
    <Card
      size="small"
      title={t('group_notifications.title')}
      style={{ marginTop: 24 }}
      data-testid="group-notifications"
    >
      <Flex vertical gap={12}>
        <Typography.Text type="secondary">{t('group_notifications.help')}</Typography.Text>
        <FormProblem problem={problem} />
        {data.events.map((row) => (
          <Flex vertical gap={4} key={row.event_code}>
            <Typography.Text strong>{t(`notification_event.${row.event_code}`)}</Typography.Text>
            <Select<string>
              value={row.turned_off ? OFF : (chosen(row) ?? OFF)}
              disabled={row.turned_off}
              aria-label={t(`notification_event.${row.event_code}`)}
              style={{ maxWidth: 280 }}
              options={[OFF, 'members', 'head'].map((value) => ({
                value,
                label: t(`group_notifications.audience.${value}`),
              }))}
              onChange={(value) => {
                setDraft({
                  ...draft,
                  [row.event_code]: value === OFF ? null : (value as Audience),
                });
              }}
              data-testid={`group-notification-${row.event_code}`}
            />
            {row.turned_off && (
              <Alert
                type="info"
                showIcon
                message={t('group_notifications.turned_off')}
                data-testid={`group-notification-off-${row.event_code}`}
              />
            )}
            {!row.turned_off && row.event_code.endsWith('.updated_in_group') && (
              <Typography.Text type="secondary">
                {t('group_notifications.updated_warning')}
              </Typography.Text>
            )}
          </Flex>
        ))}
        <Flex>
          <WriteButton
            type="primary"
            loading={save.isPending}
            disabled={Object.keys(draft).length === 0}
            onClick={() => {
              problem.clear();
              const events = Object.fromEntries(
                data.events.map((row) => [row.event_code, chosen(row)]),
              );
              save.mutate(
                { groupId, events, version: data.version },
                {
                  onSuccess: () => {
                    setDraft({});
                    void message.success(t('group_notifications.saved'));
                  },
                  onError: problem.show,
                },
              );
            }}
            data-testid="group-notifications-save"
          >
            {t('group_notifications.save')}
          </WriteButton>
        </Flex>
      </Flex>
    </Card>
  );
}
