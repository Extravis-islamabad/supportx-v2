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
  oneLine = false,
}: {
  icon: ReactNode;
  children: ReactNode;
  testId?: string;
  /**
   * One line, ending in "…" with the whole value on hover (A-12, Haider 12-17: a site's name
   * such as "Islamabad / headquarters" never wraps); a long path (a category) may still wrap.
   */
  oneLine?: boolean;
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
      <bdi
        title={oneLine && typeof children === 'string' ? children : undefined}
        style={
          oneLine
            ? { minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }
            : { minWidth: 0, overflowWrap: 'anywhere' }
        }
      >
        {children}
      </bdi>
    </Flex>
  );
}
