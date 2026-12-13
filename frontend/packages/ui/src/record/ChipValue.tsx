import { Flex, theme } from 'antd';
import type { ReactNode } from 'react';

/**
 * A value with the icon of its kind (QA 12-12 panel pattern): a site, a department, a group, a
 * category, a catalogue item. The icon is decoration (aria-hidden) in the secondary text colour;
 * the words are the value, isolated so a name in another script keeps its order (RTL).
 */
export function ChipValue({
  icon,
  children,
  testId,
}: {
  icon: ReactNode;
  children: ReactNode;
  testId?: string;
}) {
  const { token } = theme.useToken();
  return (
    <Flex align="flex-start" gap={6} style={{ minWidth: 0 }} data-testid={testId}>
      {/* On the first line's height, so a value that wraps keeps its icon beside line one. */}
      <span
        aria-hidden
        style={{
          color: token.colorTextSecondary,
          display: 'inline-flex',
          alignItems: 'center',
          height: '1.5715em',
          flex: 'none',
        }}
      >
        {icon}
      </span>
      <bdi style={{ minWidth: 0, overflowWrap: 'anywhere' }}>{children}</bdi>
    </Flex>
  );
}
