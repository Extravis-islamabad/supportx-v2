import { BellFilled, BellOutlined, NotificationOutlined } from '@ant-design/icons';
import { Alert, Button, Flex, Typography } from 'antd';

import { useFollowAnnouncement } from '@supportx/api-client';
import { useLabels } from '@supportx/labels';
import { EmptyState, useAppearance, useLicence, useLiveAnnouncementFeed } from '@supportx/ui';

const ALERT_TYPE = { info: 'info', warning: 'warning', critical: 'error' } as const;

/**
 * The announcements live for this person (REQ-PRT-009): on the home page and on their own page.
 * They appear and end on time with no reload; following one tells the person of its updates.
 */
export function AnnouncementsList({ level }: { level: 1 | 2 }) {
  const t = useLabels();
  const { intlLocale } = useAppearance();
  const licence = useLicence();
  const feed = useLiveAnnouncementFeed(licence.has('incident'));
  const follow = useFollowAnnouncement();
  const items = feed.data?.items ?? [];
  const format = new Intl.DateTimeFormat(intlLocale, { dateStyle: 'medium', timeStyle: 'short' });
  return (
    <section aria-labelledby="announcements-heading" data-testid="portal-announcements">
      <Typography.Title level={level} id="announcements-heading">
        {t('announcements.title')}
      </Typography.Title>
      {items.length === 0 ? (
        <EmptyState
          icon={<NotificationOutlined />}
          title={t('announcements.none_live')}
          hint={t('announcements.none_live_hint')}
          testId="portal-announcements-empty"
        />
      ) : (
        <Flex vertical gap={12}>
          {items.map((item) => (
            <Alert
              key={item.id}
              type={ALERT_TYPE[item.severity]}
              showIcon
              data-testid={`portal-announcement-${item.id}`}
              message={
                <Typography.Text strong>
                  {t(`announcement_severity.${item.severity}`)}: {item.title}
                </Typography.Text>
              }
              description={
                <>
                  <Typography.Paragraph style={{ whiteSpace: 'pre-line', marginBottom: 4 }}>
                    {item.body}
                  </Typography.Paragraph>
                  <Flex gap={12} align="center" wrap>
                    {item.published_at !== null && (
                      <Typography.Text type="secondary">
                        {t('announcements.published_on', {
                          time: format.format(new Date(item.published_at)),
                        })}
                      </Typography.Text>
                    )}
                    {/* Follow: hear when it is updated or ends (WP-032 D7, REQ-PRT-009 AC3). */}
                    <Button
                      size="small"
                      aria-pressed={item.following}
                      icon={item.following ? <BellFilled /> : <BellOutlined />}
                      onClick={() => {
                        follow.mutate({ id: item.id, on: !item.following });
                      }}
                      data-testid={`portal-announcement-follow-${item.id}`}
                    >
                      {t(item.following ? 'announcements.following' : 'announcements.follow')}
                    </Button>
                  </Flex>
                </>
              }
            />
          ))}
        </Flex>
      )}
    </section>
  );
}
