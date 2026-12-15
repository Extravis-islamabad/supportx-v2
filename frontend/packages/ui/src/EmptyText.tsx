import { InboxOutlined } from '@ant-design/icons';
import { Flex, Typography } from 'antd';
import type { ReactNode } from 'react';

/**
 * The text of an empty table or list (`locale={{ emptyText: <EmptyText>…</EmptyText> }}`).
 *
 * A plain string there takes Ant Design's "disabled" colour, about 2:1 on white: below WCAG AA
 * (axe, found by WP-018 on the incidents and announcements tables). Secondary text passes in
 * every theme. A small inbox icon above it says "empty" at a glance (Haider's polish, 12-16);
 * it is decoration, so the text alone is what is read.
 */
export function EmptyText({ children }: { children: ReactNode }) {
  return (
    <Flex vertical align="center" gap={4} style={{ padding: '8px 0' }}>
      <InboxOutlined aria-hidden style={{ fontSize: 24, opacity: 0.45 }} />
      <Typography.Text type="secondary" data-testid="empty-text">
        {children}
      </Typography.Text>
    </Flex>
  );
}
