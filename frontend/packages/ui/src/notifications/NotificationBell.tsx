import { BellOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import {
  App as AntApp,
  Badge,
  Button,
  Empty,
  List,
  Space,
  Switch,
  Tooltip,
  Typography,
} from 'antd';
import { useEffect, useMemo, useRef, useState } from 'react';

import {
  queryKeys,
  useMarkNotificationsRead,
  useNotificationPreferences,
  useNotifications,
  useSaveNotificationPreferences,
  type NotificationEntry,
} from '@supportx/api-client';
import { usePersonalChannel, useTenantChannel } from '@supportx/realtime';
import { useLabel } from '../appearance';
import { useDateTime } from '../dates/format';
import { Drawer } from '../Drawer';
import { reportError } from '../errors/reporter';

const LIVE_TOAST = 'notification-live';

export interface NotificationBellProps {
  /**
   * Open an entry's record in this app (its router). The server stores the path each person
   * opens: the console's for staff with full access, the record's portal path for a requester
   * (notifications engine, REQ-PRT-024), so both apps share one bell (R-02).
   */
  onOpen: (link: string) => void;
}

/**
 * The notification centre (WP-023, REQ-INC-131): a bell with the unread count in the header and
 * a drawer with your entries grouped by day, newest first. Opening one opens its record and
 * marks it read; "Mark all read" clears the badge; do-not-disturb stops pop-ups and non-urgent
 * e-mail (entries still land here). Everything updates live from your personal channel: a new
 * entry raises the badge at once, reading on another device lowers it.
 */
export function NotificationBell({ onOpen }: NotificationBellProps) {
  const t = useLabel();
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const centre = useNotifications();
  const preferences = useNotificationPreferences();
  const savePreferences = useSaveNotificationPreferences();
  const markRead = useMarkNotificationsRead();
  const { formatDay, relative, zone } = useDateTime();
  const items = useMemo(
    () => centre.data?.pages.flatMap((page) => page.items) ?? [],
    [centre.data],
  );
  const unread = centre.data?.pages[0]?.unread ?? 0;
  const quiet = preferences.data?.do_not_disturb ?? false;

  usePersonalChannel(
    (event) => {
      if (event.type === 'notifications.created' || event.type === 'notifications.read') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.notifications.centre });
      } else if (event.type === 'notifications.preferences_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.notifications.preferences });
      }
    },
    { covers: [queryKeys.notifications.centre, queryKeys.notifications.preferences] },
  );
  // WP-056 S2a: the retention job removed old entries (counts only): the list and badge refetch.
  useTenantChannel(
    (event) => {
      if (event.type === 'notifications.purged') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.notifications.centre });
      }
    },
    { covers: [queryKeys.notifications.centre] },
  );

  // A pop-up for an entry that arrived while you were here (never the ones already there).
  const newest = items[0]?.id;
  const seen = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (newest === undefined) return;
    const first = seen.current === undefined;
    if (!first && newest !== seen.current && !quiet && !open) {
      const entry = items[0];
      // One at a time (QA10V-15: three SLA notices stacked over the page's banner and title);
      // the newest replaces the last, and the drawer keeps them all.
      if (entry && !entry.read) void message.info({ content: entry.title, key: LIVE_TOAST });
    }
    seen.current = newest;
  }, [newest, items, quiet, open, message]);

  const dayOf = useMemo(
    () => new Intl.DateTimeFormat('en-CA', { timeZone: zone, dateStyle: 'short' }),
    [zone],
  );
  const days = useMemo(() => {
    const groups = new Map<string, NotificationEntry[]>();
    for (const entry of items) {
      const day = dayOf.format(new Date(entry.created_at));
      groups.set(day, [...(groups.get(day) ?? []), entry]);
    }
    return [...groups.entries()];
  }, [items, dayOf]);

  const openEntry = (entry: NotificationEntry) => {
    if (!entry.read) markRead.mutate([entry.id], { onError: reportError });
    setOpen(false);
    onOpen(entry.link);
  };

  return (
    <>
      {/* Every icon button says what it does on hover (D-147 global fix 2). */}
      <Tooltip title={t('notifications.open', { count: unread })}>
        {/* Readable at a glance (Haider, 2026-11-10): full-size badge, clear of the icon. */}
        <Badge count={unread} overflowCount={99} offset={[-2, 2]}>
          <Button
            type="text"
            icon={<BellOutlined />}
            aria-label={t('notifications.open', { count: unread })}
            onClick={() => {
              setOpen(true);
            }}
            data-testid="notifications-bell"
          />
        </Badge>
      </Tooltip>
      <Drawer
        open={open}
        onClose={() => {
          setOpen(false);
        }}
        title={t('notifications.title')}
        // Never wider than a phone's screen (QA10V-28 was found at 390 px).
        width="min(420px, 100vw)"
        data-testid="notifications-drawer"
        extra={
          <Button
            size="small"
            disabled={unread === 0}
            loading={markRead.isPending}
            onClick={() => {
              markRead.mutate(undefined, { onError: reportError });
            }}
            data-testid="notifications-read-all"
          >
            {t('notifications.read_all')}
          </Button>
        }
      >
        <Space direction="vertical" style={{ width: '100%' }} size="middle">
          <Space>
            <Switch
              checked={quiet}
              loading={preferences.isPending || savePreferences.isPending}
              disabled={preferences.data === undefined}
              aria-label={t('notifications.do_not_disturb')}
              onChange={(on) => {
                const current = preferences.data;
                if (current === undefined) return;
                savePreferences.mutate(
                  {
                    off: current.choices
                      .filter((c) => !c.on && !c.locked)
                      .map((c) => ({ category: c.category, channel: c.channel })),
                    doNotDisturb: on,
                    version: current.version,
                  },
                  { onError: reportError },
                );
              }}
              data-testid="notifications-dnd"
            />
            <Typography.Text>{t('notifications.do_not_disturb')}</Typography.Text>
          </Space>
          {items.length === 0 && !centre.isPending ? (
            <Empty description={t('notifications.empty')} data-testid="notifications-empty" />
          ) : (
            days.map(([day, entries]) => (
              <div key={day}>
                <Typography.Title level={5} style={{ marginTop: 0 }}>
                  {formatDay(day)}
                </Typography.Title>
                <List
                  dataSource={entries}
                  rowKey="id"
                  renderItem={(entry) => (
                    <List.Item
                      onClick={() => {
                        openEntry(entry);
                      }}
                      style={{ cursor: 'pointer' }}
                      data-testid="notification-item"
                      data-read={entry.read ? 'true' : 'false'}
                    >
                      <List.Item.Meta
                        avatar={entry.read ? undefined : <Badge status="processing" />}
                        title={
                          <Typography.Text
                            strong={!entry.read}
                            // The whole title when it is cut (QA10V-27).
                            ellipsis={{ tooltip: entry.title }}
                          >
                            <a
                              href={entry.link}
                              onClick={(event) => {
                                event.preventDefault();
                              }}
                            >
                              {entry.title}
                            </a>
                          </Typography.Text>
                        }
                        // Secondary text, not the list's description colour: that is 45% white,
                        // about 4:1 on the dark drawer (QA10V-28, axe color-contrast).
                        description={
                          <Typography.Text type="secondary">
                            {relative(entry.created_at)}
                          </Typography.Text>
                        }
                      />
                    </List.Item>
                  )}
                />
              </div>
            ))
          )}
          {centre.hasNextPage && (
            <Button
              block
              loading={centre.isFetchingNextPage}
              onClick={() => void centre.fetchNextPage()}
              data-testid="notifications-more"
            >
              {t('notifications.more')}
            </Button>
          )}
        </Space>
      </Drawer>
    </>
  );
}
