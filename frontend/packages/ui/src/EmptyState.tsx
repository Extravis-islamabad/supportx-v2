import { Flex, Typography, theme } from 'antd';
import type { ReactNode } from 'react';

/**
 * An empty page or list that says what would be here and what to do (Haider's portal polish,
 * 12-16): an icon in a soft circle, one line, an optional hint and one action. The line is
 * body text, never the "disabled" grey (WCAG AA, as EmptyText); the icon is decoration.
 */
export function EmptyState({
  icon,
  title,
  hint,
  action,
  testId = 'empty-state',
}: {
  icon: ReactNode;
  title: ReactNode;
  hint?: ReactNode;
  action?: ReactNode;
  testId?: string;
}) {
  const { token } = theme.useToken();
  return (
    <Flex
      vertical
      align="center"
      gap={8}
      style={{ padding: '24px 16px', textAlign: 'center' }}
      data-testid={testId}
    >
      <span
        aria-hidden
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          width: 48,
          height: 48,
          borderRadius: '50%',
          background: token.colorFillTertiary,
          color: token.colorTextSecondary,
          fontSize: 22,
        }}
      >
        {icon}
      </span>
      <Typography.Text strong data-testid={`${testId}-title`}>
        {title}
      </Typography.Text>
      {hint !== undefined && (
        <Typography.Text type="secondary" style={{ maxWidth: 420 }}>
          {hint}
        </Typography.Text>
      )}
      {action !== undefined && <div style={{ marginTop: 4 }}>{action}</div>}
    </Flex>
  );
}
