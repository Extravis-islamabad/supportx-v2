import { Flex, theme } from 'antd';
import type { ReactNode } from 'react';

/**
 * A level on a short scale, as bars and its words (QA 12-12 panel pattern: impact, urgency).
 * The bars are decoration (aria-hidden): the words carry the value, so colour is never the only
 * signal. Filled bars use the brand colour (at least 3:1 on the card, WCAG 1.4.11) and grow from
 * the start side, so they mirror in right-to-left.
 */
export function LevelMeter({
  level,
  of,
  children,
  testId,
}: {
  /** 1 to `of`; 0 or less shows no filled bar. */
  level: number;
  of: number;
  children: ReactNode;
  testId?: string;
}) {
  const { token } = theme.useToken();
  const bars = Array.from({ length: of }, (_, i) => i < level);
  return (
    <Flex align="center" gap={8} data-testid={testId} data-level={level}>
      <Flex align="flex-end" gap={2} aria-hidden style={{ flex: 'none' }}>
        {bars.map((filled, i) => (
          <span
            key={i}
            data-filled={filled}
            style={{
              display: 'inline-block',
              width: 4,
              height: 6 + i * 3,
              borderRadius: 1,
              background: filled ? token.colorPrimary : token.colorFillSecondary,
            }}
          />
        ))}
      </Flex>
      <bdi>{children}</bdi>
    </Flex>
  );
}
