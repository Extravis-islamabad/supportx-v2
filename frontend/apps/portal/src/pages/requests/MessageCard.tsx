import { Avatar, Card, Flex, Typography, theme } from 'antd';

import { initials, RichTextView, useDateTime, useLabel } from '@supportx/ui';

/** One entry of a portal conversation, as each conversation read gives it. */
export interface PortalMessage {
  id: string;
  body: string;
  by_you: boolean;
  author_name?: string | null;
  created_at: string;
}

/**
 * R-11 (Haider 12-17): a portal conversation entry as the console shows one: a card with the
 * author's initials, name and time over the message. The requester's own messages are tinted so
 * a reader tells the two sides apart at a glance.
 */
export function MessageCard({ entry }: { entry: PortalMessage }) {
  const t = useLabel();
  const { format, relative } = useDateTime();
  const { token } = theme.useToken();
  const author = entry.by_you
    ? t('portal.conversation.you')
    : (entry.author_name ?? t('portal.conversation.service_desk'));
  return (
    <Card
      size="small"
      data-testid="portal-message"
      data-by-you={entry.by_you ? 'true' : 'false'}
      style={{
        background: entry.by_you ? token.colorPrimaryBg : token.colorBgContainer,
        borderColor: entry.by_you ? token.colorPrimaryBorder : token.colorBorderSecondary,
      }}
    >
      <Flex gap={8} align="center" wrap style={{ marginBottom: 4 }}>
        <Avatar size="small" style={{ background: token.colorPrimary }} aria-hidden>
          {initials(author)}
        </Avatar>
        <Typography.Text strong>
          <bdi dir="auto">{author}</bdi>
        </Typography.Text>
        <Typography.Text type="secondary">
          <time dateTime={entry.created_at} title={format(entry.created_at)}>
            {relative(entry.created_at)}
          </time>
        </Typography.Text>
      </Flex>
      <RichTextView html={entry.body} />
    </Card>
  );
}
